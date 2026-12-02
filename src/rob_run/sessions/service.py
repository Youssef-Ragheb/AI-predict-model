"""Application service for session lifecycle, audit events, and manual spin entry."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.models import (
    ALLOWED_SESSION_TRANSITIONS,
    AuditEvent,
    ConfirmationRequired,
    InvalidSessionTransitionError,
    Session,
    SessionStatus,
    SpinOutcome,
    UnresolvedSlotError,
)
from rob_run.domain.wheels import GameRuleConfig, classify_parity, wheel_fingerprint
from rob_run.prediction.scoring import revise_evaluations, score_outcome
from rob_run.sessions import corrections, observations, slots
from rob_run.storage.orm import (
    ObservationSlotRow,
    OutcomeCorrectionRow,
    RawObservationRow,
    ReviewEventRow,
    SessionRow,
    SpinOutcomeRow,
    SpinSlotRow,
    WheelIdentityRow,
    utc_now,
)
from rob_run.storage.repositories import SqlAlchemyUnitOfWork


class SessionService:
    """Manages session creation, lifecycle transitions, and validated manual spin entry."""

    def __init__(self, session_factory: sessionmaker[OrmSession]) -> None:
        self._factory = session_factory

    def create_session(
        self,
        name: str,
        rule_config: GameRuleConfig,
        *,
        wheel_name: str | None = None,
        game_name: str = "Unspecified",
        game_version: str | None = None,
        event_started_at: datetime | None = None,
        wheel_unchanged_confirmed: bool = False,
    ) -> Session:
        """Create a session bound to a rule snapshot and a wheel identity.

        The wheel identity depends only on the physical wheel. A new game version keeps the
        identity, but the user must confirm that the wheel itself is unchanged.
        """
        if not name.strip():
            raise ValueError("Session name must not be empty.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            wheel = self.wheel_identity(uow, rule_config, (wheel_name or rule_config.name).strip(), game_name.strip())
            self._check_game_version(uow, wheel, game_version, wheel_unchanged_confirmed)
            config_id, _ = uow.rule_configs.create(rule_config)
            session = uow.sessions.create(
                name=name.strip(),
                rule_config_id=config_id,
                wheel_identity_id=wheel.id,
                game_version=game_version,
                event_started_at=event_started_at,
            )
            uow.audit_events.append(
                entity_type="session",
                entity_id=session.id,
                action="session_created",
                payload={
                    "name": session.name,
                    "rule_config_id": config_id,
                    "wheel_kind": rule_config.wheel_kind.value,
                    "wheel_identity_id": wheel.id,
                    "game_version": game_version,
                },
            )
            uow.commit()
            return session

    @staticmethod
    def wheel_identity(
        uow: SqlAlchemyUnitOfWork, config: GameRuleConfig, wheel_name: str, game_name: str
    ) -> WheelIdentityRow:
        """Return the identity of a physical wheel, creating it the first time."""
        if not wheel_name or not game_name:
            raise ValueError("Wheel and game names must not be empty.")
        fingerprint = wheel_fingerprint(config)
        same_name = list(
            uow.db.scalars(
                select(WheelIdentityRow)
                .where(WheelIdentityRow.game_name == game_name, WheelIdentityRow.name == wheel_name)
                .order_by(WheelIdentityRow.id)
            )
        )
        for row in same_name:
            if row.fingerprint == fingerprint:
                return row
        row = WheelIdentityRow(
            name=wheel_name,
            game_name=game_name,
            fingerprint=fingerprint,
            predecessor_id=same_name[-1].id if same_name else None,
        )
        uow.db.add(row)
        uow.db.flush()
        uow.audit_events.append(
            "wheel_identity", row.id, "wheel_identity_created",
            {"fingerprint": fingerprint, "predecessor_id": row.predecessor_id},
        )
        return row

    @staticmethod
    def _check_game_version(
        uow: SqlAlchemyUnitOfWork, wheel: WheelIdentityRow, version: str | None, confirmed: bool
    ) -> None:
        if version is None:
            return
        previous = uow.db.scalar(
            select(SessionRow.game_version)
            .where(SessionRow.wheel_identity_id == wheel.id, SessionRow.game_version.is_not(None))
            .order_by(SessionRow.id.desc())
            .limit(1)
        )
        if previous is None or previous == version:
            return
        if not confirmed:
            raise ConfirmationRequired(
                f"Game version changed from '{previous}' to '{version}'. Confirm that the wheel "
                "layout, pocket order and number mapping are unchanged."
            )
        uow.audit_events.append(
            "wheel_identity", wheel.id, "game_version_changed", {"from": previous, "to": version}
        )

    def transition_session(
        self, session_id: int, target_status: SessionStatus, *, end_pending: bool = False
    ) -> Session:
        """Transition a session to a new lifecycle state, enforcing valid transitions.

        Closing needs every spin resolved, and `end_pending` if a prediction is still pending.
        """
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            current = uow.sessions.get(session_id)
            if current is None:
                raise LookupError(f"Session {session_id} not found.")

            allowed = ALLOWED_SESSION_TRANSITIONS[current.status]
            if target_status not in allowed:
                raise InvalidSessionTransitionError(
                    f"Cannot transition session {session_id} from "
                    f"'{current.status.value}' to '{target_status.value}'."
                )

            payload: dict[str, object] = {"from": current.status.value, "to": target_status.value}
            if target_status is SessionStatus.CLOSED:
                if slots.unresolved_slots(uow.db, session_id) or observations.open_observations(
                    uow.db, session_id, limit=1
                ):
                    raise UnresolvedSlotError("Resolve or mark as missed every open spin before closing.")
                if slots.pending_prediction_sets(uow.db, session_id):
                    if not end_pending:
                        raise ConfirmationRequired("A prediction is still pending; closing ends it unscored.")
                    payload["ended_predictions"] = slots.end_predictions(
                        uow.db, session_id, "SESSION_ENDED", "session closed"
                    )

            now = utc_now()
            updated = uow.sessions.update_status(
                session_id,
                target_status,
                updated_at=now,
                started_at=now if target_status is SessionStatus.ACTIVE and current.started_at is None else None,
                paused_at=now if target_status is SessionStatus.PAUSED else None,
                closed_at=now if target_status is SessionStatus.CLOSED else None,
            )
            uow.audit_events.append(
                entity_type="session",
                entity_id=session_id,
                action="session_status_changed",
                payload=payload,
            )
            uow.commit()
            return updated

    def start_session(self, session_id: int) -> Session:
        """Transition a CREATED or PAUSED session to ACTIVE."""
        return self.transition_session(session_id, SessionStatus.ACTIVE)

    def pause_session(self, session_id: int) -> Session:
        """Transition an ACTIVE session to PAUSED."""
        return self.transition_session(session_id, SessionStatus.PAUSED)

    def resume_session(self, session_id: int, *, missed: int | None = None) -> Session:
        """Resume a paused session and say how many spins were missed meanwhile.

        `missed=None` means unknown, which is recorded as a gap (the safe default). If an earlier
        spin is still open, the gap waits as an open slot behind it.
        """
        if missed is not None and not 0 <= missed <= 1000:
            raise ValueError("missed must lie between 0 and 1000.")
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            current = uow.sessions.get(session_id)
        if current is None:
            raise LookupError(f"Session {session_id} not found.")
        if current.status is not SessionStatus.PAUSED:
            raise InvalidSessionTransitionError(f"Session {session_id} is not paused.")
        resumed = self.start_session(session_id)
        if missed != 0 and self._queue_break(session_id, missed):
            return resumed
        waiting = bool(self.open_slots(session_id))
        for _ in range(1 if missed is None else missed):
            if waiting:
                self.reserve_slot(session_id, "pause")
            elif missed is None:
                self.declare_gap(session_id, "pause or restart, unknown number of spins")
            else:
                self.record_missed(session_id, "missed during pause or restart")
        return resumed

    def _queue_break(self, session_id: int, missed: int | None) -> bool:
        """Put a pause's missed spins behind the results that still wait for review."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            waiting = observations.open_observations(uow.db, session_id)
            if not waiting:
                return False
            row = RawObservationRow(
                session_id=session_id,
                source_type="outage",
                review_status="reviewed",
                capture_session_id=waiting[-1].capture_session_id,
                reason_code="CAPTURE_OUTAGE",
                details_json={"kind": "OUTAGE", "cause": "pause or restart"},
            )
            uow.db.add(row)
            uow.db.flush()
            uow.db.add(
                ReviewEventRow(
                    observation_id=row.id,
                    action="GAP" if missed is None else "MISSED_N",
                    count=missed,
                    author="system",
                    reason="pause or restart",
                )
            )
            uow.commit()
            return True

    def advance_in(self, uow: SqlAlchemyUnitOfWork, session_id: int) -> int:
        """Commit reviewed and accepted observations, strictly in the order they were observed."""
        done = 0
        for observation in observations.open_observations(uow.db, session_id):
            event = uow.db.scalar(select(ReviewEventRow).where(ReviewEventRow.observation_id == observation.id))
            if event is None and observation.reason_code is not None:
                break  # this one needs a person; everything behind it waits (decision R6)
            self._commit_observation(uow, observation, event)
            done += 1
        return done

    def _commit_observation(
        self, uow: SqlAlchemyUnitOfWork, observation: RawObservationRow, event: ReviewEventRow | None
    ) -> None:
        session_id = observation.session_id
        if event is None or event.action in ("CONFIRMED", "CORRECTED"):
            label = observation.raw_ocr_text if event is None else event.label
            assert label is not None
            outcome = self.record_in(
                uow, session_id, label,
                source="ocr_auto" if event is None else "manual_review",
                raw_observation_id=observation.id,
                origin="observation",
            )
            indices = [outcome.sequence_index]
        else:
            reason = event.reason or "declared in review"
            kind, status = ("GAP", "TARGET_GAP") if event.action == "GAP" else ("MISSED", "TARGET_MISSED")
            indices = [
                self.resolve_in(uow, session_id, kind, status, reason, None, origin="observation")
                for _ in range(event.count if event.action == "MISSED_N" and event.count is not None else 1)
            ]
        for index in indices:
            slot_id = uow.db.scalar(
                select(SpinSlotRow.id).where(SpinSlotRow.session_id == session_id, SpinSlotRow.sequence_index == index)
            )
            uow.db.add(ObservationSlotRow(observation_id=observation.id, slot_id=slot_id))
            uow.db.flush()

    def close_session(self, session_id: int, *, end_pending: bool = False) -> Session:
        """Transition a session to CLOSED (terminal)."""
        return self.transition_session(session_id, SessionStatus.CLOSED, end_pending=end_pending)

    def record_manual_spin(self, session_id: int, label: str) -> SpinOutcome:
        """Validate and append a manual spin outcome to an ACTIVE session."""
        return self.record_outcome(session_id, label, source="manual")

    def record_outcome(
        self,
        session_id: int,
        label: str,
        *,
        source: str = "manual",
        raw_observation_id: int | None = None,
        sequence_index: int | None = None,
        recorded_at: datetime | None = None,
    ) -> SpinOutcome:
        """Append a validated outcome and score its predictions in the same transaction.

        Without `sequence_index` a new slot is taken; with it, the oldest open slot is resolved.
        """
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            outcome = self.record_in(
                uow, session_id, label,
                source=source,
                raw_observation_id=raw_observation_id,
                sequence_index=sequence_index,
                recorded_at=recorded_at,
            )
            uow.commit()
            return outcome

    def record_in(
        self,
        uow: SqlAlchemyUnitOfWork,
        session_id: int,
        label: str,
        *,
        source: str,
        raw_observation_id: int | None = None,
        sequence_index: int | None = None,
        recorded_at: datetime | None = None,
        origin: str | None = None,
    ) -> SpinOutcome:
        """Append an outcome inside the caller's transaction."""
        allowed_sources = {
            "manual",
            "imported_historical",
            "ocr_auto",
            "manual_review",
            "synthetic_test",
        }
        if source not in allowed_sources:
            raise ValueError(f"Unsupported outcome source '{source}'.")
        rule_config = self._active_rules(uow, session_id)
        self._check_label(rule_config, label)
        self._check_observation(uow, session_id, raw_observation_id)
        self._check_no_open_observation(uow, session_id, origin)
        slot = slots.slot_to_resolve(uow.db, session_id, sequence_index, origin or source)
        outcome = uow.spin_outcomes.append(
            session_id=session_id,
            label=label,
            parity=classify_parity(label).value,
            source=source,
            sequence_index=slot.sequence_index,
            raw_observation_id=raw_observation_id,
            recorded_at=recorded_at,
        )
        slots.resolve(uow.db, slot, "OUTCOME", outcome_id=outcome.id)
        row = uow.db.get(SpinOutcomeRow, outcome.id)
        pending = slots.pending_prediction_sets(uow.db, session_id, slot.sequence_index)
        score_outcome(uow.db, row, [p.id for p in pending], rule_config)
        uow.audit_events.append(
            entity_type="session",
            entity_id=session_id,
            action="spin_recorded",
            payload={
                "outcome_id": outcome.id,
                "sequence_index": outcome.sequence_index,
                "label": label,
                "source": source,
            },
        )
        return outcome

    @staticmethod
    def _check_no_open_observation(uow: SqlAlchemyUnitOfWork, session_id: int, origin: str | None) -> None:
        if origin != "observation" and observations.open_observations(uow.db, session_id, limit=1):
            raise UnresolvedSlotError("A detected result must be reviewed before another spin is recorded.")

    @staticmethod
    def _active_rules(uow: SqlAlchemyUnitOfWork, session_id: int) -> GameRuleConfig:
        session = uow.sessions.get(session_id)
        if session is None:
            raise LookupError(f"Session {session_id} not found.")
        if session.status is not SessionStatus.ACTIVE:
            raise InvalidSessionTransitionError(
                f"Cannot record spin when session {session_id} is '{session.status.value}'."
            )
        rule_config = uow.rule_configs.get(session.rule_config_id)
        if rule_config is None:
            raise LookupError(f"RuleConfig {session.rule_config_id} not found.")
        return rule_config

    @staticmethod
    def _check_label(rule_config: GameRuleConfig, label: str) -> None:
        if label not in rule_config.labels:
            raise ValueError(f"Spin label '{label}' is not valid for rule config '{rule_config.name}'.")

    @staticmethod
    def _check_observation(uow: SqlAlchemyUnitOfWork, session_id: int, observation_id: int | None) -> None:
        if observation_id is None:
            return
        observation = uow.db.get(RawObservationRow, observation_id)
        if observation is None or observation.session_id != session_id:
            raise ValueError(f"Observation {observation_id} does not belong to session {session_id}.")

    def reserve_slot(self, session_id: int, origin: str) -> int:
        """Reserve the next spin before its result is known for certain; return its sequence index."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            self._active_rules(uow, session_id)
            self._check_no_open_observation(uow, session_id, origin)
            slot = slots.reserve(uow.db, session_id, origin)
            uow.audit_events.append(
                "session", session_id, "slot_reserved", {"sequence_index": slot.sequence_index, "origin": origin}
            )
            uow.commit()
            return slot.sequence_index

    def record_missed(self, session_id: int, reason: str, *, sequence_index: int | None = None) -> int:
        """Declare one spin as missed; a prediction for it ends as TARGET_MISSED."""
        return self._resolve_without_outcome(session_id, "MISSED", "TARGET_MISSED", reason, sequence_index)

    def declare_gap(self, session_id: int, reason: str, *, sequence_index: int | None = None) -> int:
        """Declare an unknown number of missed spins; a pending prediction ends as TARGET_GAP."""
        return self._resolve_without_outcome(session_id, "GAP", "TARGET_GAP", reason, sequence_index)

    def _resolve_without_outcome(
        self, session_id: int, kind: str, status: str, reason: str, sequence_index: int | None
    ) -> int:
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            index = self.resolve_in(uow, session_id, kind, status, reason, sequence_index)
            uow.commit()
            return index

    def resolve_in(
        self,
        uow: SqlAlchemyUnitOfWork,
        session_id: int,
        kind: str,
        status: str,
        reason: str,
        sequence_index: int | None,
        *,
        origin: str = "declared",
    ) -> int:
        """Resolve a slot as missed or as a gap inside the caller's transaction."""
        if not reason.strip():
            raise ValueError("A reason is required.")
        self._active_rules(uow, session_id)
        self._check_no_open_observation(uow, session_id, origin)
        slot = slots.slot_to_resolve(uow.db, session_id, sequence_index, origin)
        slots.resolve(uow.db, slot, kind, reason=reason.strip())
        slots.end_predictions(uow.db, session_id, status, reason.strip(), slot.sequence_index)
        uow.audit_events.append(
            "session", session_id, f"spin_{kind.lower()}",
            {"sequence_index": slot.sequence_index, "reason": reason.strip()},
        )
        return slot.sequence_index

    def open_slots(self, session_id: int) -> list[int]:
        """Return the sequence indices that still need a resolution."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            return [s.sequence_index for s in slots.unresolved_slots(uow.db, session_id)]

    def correct_outcome(
        self,
        outcome_id: int,
        new_label: str,
        *,
        reason: str,
        author: str,
        raw_observation_id: int | None = None,
    ) -> int:
        """Append a correction and revised scores; nothing recorded before changes."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            outcome = uow.db.get(SpinOutcomeRow, outcome_id)
            if outcome is None:
                raise LookupError(f"Outcome {outcome_id} not found.")
            session = uow.sessions.get(outcome.session_id)
            assert session is not None
            rule_config = uow.rule_configs.get(session.rule_config_id)
            assert rule_config is not None
            self._check_label(rule_config, new_label)
            self._check_observation(uow, outcome.session_id, raw_observation_id)
            row = corrections.append_correction(
                uow.db, outcome, new_label, reason=reason, author=author, raw_observation_id=raw_observation_id
            )
            revise_evaluations(uow.db, row, rule_config)
            uow.audit_events.append(
                "spin_outcome", outcome_id, "outcome_corrected",
                {"correction_id": row.id, "from": row.old_label, "to": new_label, "author": row.author},
            )
            uow.commit()
            return row.id

    def current_labels(self, session_id: int) -> list[str]:
        """Return the labels of a session with corrections applied."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            rows = uow.db.execute(
                select(OutcomeCorrectionRow.outcome_id, OutcomeCorrectionRow.new_label)
                .join(SpinOutcomeRow, SpinOutcomeRow.id == OutcomeCorrectionRow.outcome_id)
                .where(SpinOutcomeRow.session_id == session_id)
                .order_by(OutcomeCorrectionRow.id)
            )
            latest = {outcome_id: label for outcome_id, label in rows}
            return [latest.get(o.id, o.label) for o in uow.spin_outcomes.list_for_session(session_id)]

    def get_session(self, session_id: int) -> Session | None:
        """Retrieve a historical session by ID."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            return uow.sessions.get(session_id)

    def list_sessions(self) -> list[Session]:
        """List all historical sessions."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            return uow.sessions.list_all()

    def list_spins(self, session_id: int) -> list[SpinOutcome]:
        """Retrieve all recorded spin outcomes for a session."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            return uow.spin_outcomes.list_for_session(session_id)

    def list_audit_events(self, session_id: int) -> list[AuditEvent]:
        """Retrieve all audit events for a session."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            return uow.audit_events.list_for_entity("session", session_id)
