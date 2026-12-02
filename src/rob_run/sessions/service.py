"""Application service for session lifecycle, audit events, and manual spin entry."""

from __future__ import annotations

from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.models import (
    ALLOWED_SESSION_TRANSITIONS,
    AuditEvent,
    InvalidSessionTransitionError,
    Session,
    SessionStatus,
    SpinOutcome,
)
from rob_run.domain.wheels import GameRuleConfig, classify_parity
from rob_run.storage.orm import utc_now
from rob_run.storage.repositories import SqlAlchemyUnitOfWork


class SessionService:
    """Manages session creation, lifecycle transitions, and validated manual spin entry."""

    def __init__(self, session_factory: sessionmaker[OrmSession]) -> None:
        self._factory = session_factory

    def create_session(self, name: str, rule_config: GameRuleConfig) -> Session:
        """Create a new session bound to a validated rule configuration snapshot."""
        if not name.strip():
            raise ValueError("Session name must not be empty.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            config_id, _ = uow.rule_configs.create(rule_config)
            session = uow.sessions.create(name=name.strip(), rule_config_id=config_id)
            uow.audit_events.append(
                entity_type="session",
                entity_id=session.id,
                action="session_created",
                payload={
                    "name": session.name,
                    "rule_config_id": config_id,
                    "wheel_kind": rule_config.wheel_kind.value,
                },
            )
            uow.commit()
            return session

    def transition_session(self, session_id: int, target_status: SessionStatus) -> Session:
        """Transition a session to a new lifecycle state, enforcing valid transitions."""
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
                payload={"from": current.status.value, "to": target_status.value},
            )
            uow.commit()
            return updated

    def start_session(self, session_id: int) -> Session:
        """Transition a CREATED or PAUSED session to ACTIVE."""
        return self.transition_session(session_id, SessionStatus.ACTIVE)

    def pause_session(self, session_id: int) -> Session:
        """Transition an ACTIVE session to PAUSED."""
        return self.transition_session(session_id, SessionStatus.PAUSED)

    def close_session(self, session_id: int) -> Session:
        """Transition a session to CLOSED (terminal)."""
        return self.transition_session(session_id, SessionStatus.CLOSED)

    def record_manual_spin(self, session_id: int, label: str) -> SpinOutcome:
        """Validate and append a manual spin outcome to an ACTIVE session."""
        return self.record_outcome(session_id, label, source="manual")

    def record_outcome(
        self, session_id: int, label: str, *, source: str = "manual"
    ) -> SpinOutcome:
        """Validate and append a spin outcome with an explicit provenance source."""
        allowed_sources = {
            "manual",
            "imported_historical",
            "ocr_auto",
            "manual_review",
            "synthetic_test",
        }
        if source not in allowed_sources:
            raise ValueError(f"Unsupported outcome source '{source}'.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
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
            if label not in rule_config.labels:
                raise ValueError(
                    f"Spin label '{label}' is not valid for rule config '{rule_config.name}'."
                )

            parity = classify_parity(label).value
            outcome = uow.spin_outcomes.append(
                session_id=session_id,
                label=label,
                parity=parity,
                source=source,
            )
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
            uow.commit()
            return outcome

    def get_session(self, session_id: int) -> Session | None:
        """Retrieve a historical session by ID."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            return uow.sessions.get(session_id)

    def list_sessions(self) -> list[Session]:
        """List all historical sessions."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            return uow.sessions.list_all()

    def list_spins(self, session_id: int) -> list[SpinOutcome]:
        """Retrieve all recorded spin outcomes for a session."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            return uow.spin_outcomes.list_for_session(session_id)

    def list_audit_events(self, session_id: int) -> list[AuditEvent]:
        """Retrieve all audit events for a session."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            return uow.audit_events.list_for_entity("session", session_id)
