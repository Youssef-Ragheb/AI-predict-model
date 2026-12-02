"""Connects learning to the live session: champion forecasts, shadows and drift."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.learning import champion
from rob_run.learning.drift import DriftMonitor
from rob_run.learning.registry import load_model
from rob_run.learning.training import wheel_config
from rob_run.learning.registry import register
from rob_run.prediction.history import Followed, current_watermark, last_wheel_correction
from rob_run.prediction.predictors import PREDICTORS
from rob_run.prediction.service import NO_EDGE, PredictionService, PredictionSet
from rob_run.storage.orm import DriftEventRow, ModelVersionRow, ShadowComparisonRow
from rob_run.storage.repositories import SqlAlchemyUnitOfWork


@dataclass(frozen=True, slots=True)
class DriftStatus:
    """Whether a drift alarm is active for a wheel, and why."""

    active: bool
    details: dict


class LearningService:
    """Generates official and shadow forecasts and watches for drift."""

    def __init__(self, session_factory: sessionmaker[OrmSession], predictions: PredictionService) -> None:
        self._factory = session_factory
        self._predictions = predictions
        self._drift: dict[int, tuple[int, Followed]] = {}

    # --- forecasts -----------------------------------------------------------

    def generate(
        self, session_id: int, *, timing: str = "SELF_REPORTED", result_visible: bool = False,
        evidence_status: str = NO_EDGE,
    ) -> PredictionSet:
        """Save the champion's official forecast and a shadow forecast per active challenger."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            session = uow.sessions.get(session_id)
            if session is None or session.wheel_identity_id is None:
                raise LookupError(f"Session {session_id} not found.")
            wheel = session.wheel_identity_id
            official = champion.champion_id(uow.db, wheel)
            challengers = [c.challenger_id for c in champion.active_comparisons(uow.db, wheel)]
            uow.commit()
        result = self._predictions.generate(
            session_id, predictor=self._factory_for(official), timing=timing, result_visible=result_visible,
            evidence_status=evidence_status,
        )
        for model_id in challengers:
            self._predictions.generate(
                session_id, predictor=self._factory_for(model_id), role="SHADOW", timing=timing
            )
        return result

    def _factory_for(self, model_version_id: int):
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            row = uow.db.get(ModelVersionRow, model_version_id)
            assert row is not None

        def build(wheel):
            with SqlAlchemyUnitOfWork(self._factory, read_only=True) as inner:
                return load_model(inner.db, row, wheel)

        return build

    # --- champion and challengers -------------------------------------------

    def champion(self, wheel_identity_id: int) -> int:
        """Return the champion's model version id."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            result = champion.champion_id(uow.db, wheel_identity_id)
            uow.commit()
            return result

    def version_for(self, wheel_identity_id: int, model_name: str) -> int:
        """Return the version id of a built-in model with its default settings, registering it once."""
        cls = PREDICTORS.get(model_name)
        if cls is None:
            raise LookupError(f"Unknown model '{model_name}'.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            wheel = wheel_config(uow.db, wheel_identity_id).to_wheel_spec()
            result = register(uow.db, cls(wheel)).id
            uow.commit()
            return result

    def register_challenger(self, wheel_identity_id: int, model_version_id: int) -> int:
        """Register a challenger and return the comparison id."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            result = champion.register_challenger(uow.db, wheel_identity_id, model_version_id).id
            uow.commit()
            return result

    def progress(self, comparison_id: int) -> tuple[int, int]:
        """Return (paired spins so far, horizon) without looking at the scores."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            row = uow.db.get(ShadowComparisonRow, comparison_id)
            if row is None:
                raise LookupError(f"Comparison {comparison_id} not found.")
            return len(champion.paired_forecasts(uow.db, row)[2]), row.horizon

    def look(self, comparison_id: int) -> champion.ComparisonOutcome:
        """Take the single look at a comparison."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            result = champion.look(uow.db, comparison_id)
            uow.commit()
            return result

    def promote(self, comparison_id: int, *, confirmed_by: str, confirm: bool = False) -> int:
        """Promote a passed challenger; returns the new champion's version id."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            result = champion.promote(uow.db, comparison_id, confirmed_by=confirmed_by, confirm=confirm).model_version_id
            uow.commit()
            return result

    def rollback(
        self, wheel_identity_id: int, model_version_id: int, *, reason: str, confirmed_by: str, confirm: bool = False
    ) -> int:
        """Return to an earlier champion."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            result = champion.rollback(
                uow.db, wheel_identity_id, model_version_id, reason=reason, confirmed_by=confirmed_by, confirm=confirm
            ).model_version_id
            uow.commit()
            return result

    # --- drift ---------------------------------------------------------------

    def check_drift(self, wheel_identity_id: int) -> DriftStatus:
        """Update the drift charts; record a new alarm once."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            db = uow.db
            last = db.scalar(
                select(DriftEventRow)
                .where(DriftEventRow.wheel_identity_id == wheel_identity_id)
                .order_by(DriftEventRow.id.desc())
                .limit(1)
            )
            if last is not None and last.kind == "ALARM":
                return DriftStatus(True, last.details_json)
            since = last.resolution_id if last is not None else 0
            watermark = current_watermark(db)
            correction = last_wheel_correction(db, wheel_identity_id, watermark)
            wheel = wheel_config(db, wheel_identity_id).to_wheel_spec()
            ignored, state = self._drift.pop(wheel_identity_id, (since, None))
            if not (
                state is not None
                and ignored == since
                and state.can_continue(watermark, correction)
                and state.advance(db, wheel_identity_id, watermark)
            ):
                state = Followed(DriftMonitor(wheel, ignore_until=since), correction_id=correction)
                state.advance(db, wheel_identity_id, watermark)
            self._drift[wheel_identity_id] = (since, state)
            alarm = state.learner.alarm
            if alarm is None:
                return DriftStatus(False, {})
            db.add(
                DriftEventRow(
                    wheel_identity_id=wheel_identity_id,
                    kind="ALARM",
                    resolution_id=alarm["resolution_id"],
                    details_json=alarm,
                )
            )
            uow.audit_events.append("wheel_identity", wheel_identity_id, "drift_alarm", alarm)
            uow.commit()
            return DriftStatus(True, alarm)

    def reset_drift(self, wheel_identity_id: int, *, reason: str, confirmed_by: str) -> None:
        """Acknowledge an alarm; charts start again from now and nothing else changes."""
        if not reason.strip() or not confirmed_by.strip():
            raise ValueError("A reason and a name are required.")
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            details = {"reason": reason.strip(), "confirmed_by": confirmed_by.strip()}
            uow.db.add(
                DriftEventRow(
                    wheel_identity_id=wheel_identity_id,
                    kind="RESET",
                    resolution_id=current_watermark(uow.db).resolution_id,
                    details_json=details,
                )
            )
            uow.audit_events.append("wheel_identity", wheel_identity_id, "drift_reset", details)
            uow.commit()

    def drift_alarms(self) -> frozenset[int]:
        """Return the wheels whose latest drift event is an alarm."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            latest = {
                row.wheel_identity_id: row.kind
                for row in uow.db.scalars(select(DriftEventRow).order_by(DriftEventRow.id))
            }
        return frozenset(wheel for wheel, kind in latest.items() if kind == "ALARM")
