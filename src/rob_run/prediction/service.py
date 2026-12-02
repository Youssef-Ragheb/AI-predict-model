"""Creates immutable predictions for the next spin, before its outcome exists."""

from __future__ import annotations

from collections.abc import Callable
import copy
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.models import InvalidSessionTransitionError, SessionStatus, UnresolvedSlotError
from rob_run.domain.wheels import GameRuleConfig, WheelSpec
from rob_run.evidence.gate import NO_EDGE
from rob_run.learning.registry import register
from rob_run.prediction.contracts import Predictor
from rob_run.prediction.history import (
    Followed,
    HistoryAccumulator,
    Watermark,
    current_watermark,
    last_wheel_correction,
)
from rob_run.prediction.metrics import entropy
from rob_run.prediction.predictors import DirichletShrinkage
from rob_run.prediction.scoring import derive_targets
from rob_run.sessions.observations import open_observations
from rob_run.sessions.slots import next_sequence_index, unresolved_slots
from rob_run.storage.orm import (
    EvaluationRow,
    LearningCheckpointRow,
    ModelVersionRow,
    PredictionRow,
    PredictionSetRow,
    PredictionStatusEventRow,
)
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

PredictorFactory = Callable[[WheelSpec], Predictor]


class PredictionRefused(ValueError):
    """Raised when a prediction would not be a genuine forecast of the next spin."""


@dataclass(frozen=True, slots=True)
class PredictionSet:
    """A saved prediction set with its derived status."""

    id: int
    session_id: int
    wheel_identity_id: int
    model_version_id: int
    model_name: str
    target_sequence_index: int
    role: str
    status: str
    timing: str
    evidence_status: str
    limitations: tuple[str, ...]
    watermark: Watermark
    history_hash: str
    sample_size: int
    predicted_at: datetime
    probabilities: dict[str, dict[str, float]]
    baselines: dict[str, dict[str, float]]


def limitations_for(sample_size: int, timing: str) -> tuple[str, ...]:
    """Return the caveats shown with every prediction."""
    items = [
        "A fair wheel cannot be predicted; these probabilities normally equal the baseline in expectation.",
        "This is a statistical estimate, not a promise about the next spin.",
    ]
    if sample_size < 2000:
        items.append(f"Only {sample_size} recorded spins for this wheel; differences from the baseline are mostly noise.")
    if timing == "SELF_REPORTED":
        items.append("The program cannot prove that the result was unknown when this was saved.")
    return tuple(items)


class PredictionService:
    """Generates, stores and reads predictions. Holds one in-memory model state per wheel and model."""

    def __init__(
        self, session_factory: sessionmaker[OrmSession], predictor: PredictorFactory = DirichletShrinkage
    ) -> None:
        self._factory = session_factory
        self._predictor = predictor
        self._cache: dict[tuple[int, str], Followed] = {}

    # --- model state ---------------------------------------------------------

    @staticmethod
    def _model_key(predictor: Predictor, config: GameRuleConfig) -> str:
        return json.dumps(
            [predictor.name, predictor.version, predictor.params, config.labels, config.clockwise_order,
             config.probabilities],
            sort_keys=True,
        )

    def _state(
        self, db: OrmSession, wheel_id: int, config: GameRuleConfig, factory: PredictorFactory, watermark: Watermark
    ) -> Followed:
        fresh = factory(config.to_wheel_spec())
        key = (wheel_id, self._model_key(fresh, config))
        correction_id = last_wheel_correction(db, wheel_id, watermark)
        # Removed while it is being updated, so an error cannot leave a half-updated state behind.
        state = self._cache.pop(key, None) or self._load_checkpoint(db, wheel_id, key[1], fresh)
        if not (
            state is not None
            and state.can_continue(watermark, correction_id)
            and state.advance(db, wheel_id, watermark)
        ):
            state = Followed(factory(config.to_wheel_spec()), correction_id=correction_id)
            state.advance(db, wheel_id, watermark)
        self._cache[key] = state
        return state

    def save_checkpoints(self) -> int:
        """Save every in-memory model state, so the next start need not replay the history."""
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            saved = 0
            for (wheel_id, key), state in self._cache.items():
                learned = state.learner.state()
                if learned is None:
                    continue
                payload = json.dumps(
                    {
                        "key": key,
                        "state": learned,
                        "accumulator": state.accumulator.to_dict(),
                        "resolution_id": state.resolution_id,
                        "correction_id": state.correction_id,
                        "last_key": state.last_key,
                    },
                    sort_keys=True,
                )
                uow.db.add(
                    LearningCheckpointRow(
                        wheel_identity_id=wheel_id,
                        model_key_sha256=hashlib.sha256(key.encode()).hexdigest(),
                        payload=payload,
                        sha256=hashlib.sha256(payload.encode()).hexdigest(),
                    )
                )
                saved += 1
            uow.commit()
            return saved

    @staticmethod
    def _load_checkpoint(db: OrmSession, wheel_id: int, key: str, fresh: Predictor) -> Followed | None:
        row = db.scalar(
            select(LearningCheckpointRow)
            .where(
                LearningCheckpointRow.wheel_identity_id == wheel_id,
                LearningCheckpointRow.model_key_sha256 == hashlib.sha256(key.encode()).hexdigest(),
            )
            .order_by(LearningCheckpointRow.id.desc())
            .limit(1)
        )
        if row is None or hashlib.sha256(row.payload.encode()).hexdigest() != row.sha256:
            return None
        try:
            data = json.loads(row.payload)
            if data["key"] != key:
                return None
            fresh.restore(data["state"])
            return Followed(
                learner=fresh,
                accumulator=HistoryAccumulator.from_dict(data["accumulator"]),
                resolution_id=int(data["resolution_id"]),
                correction_id=int(data["correction_id"]),
                last_key=tuple(data["last_key"]) if data["last_key"] else None,
            )
        except (KeyError, TypeError, ValueError, NotImplementedError):
            return None  # a checkpoint is only a cache: rebuild from the ledger

    # --- generation ----------------------------------------------------------

    def generate(
        self,
        session_id: int,
        *,
        predictor: PredictorFactory | None = None,
        role: str = "OFFICIAL",
        timing: str = "SELF_REPORTED",
        result_visible: bool = False,
        evidence_status: str = NO_EDGE,
    ) -> PredictionSet:
        """Save a prediction for the next spin of an active session.

        Refused while a result is visible, a spin is unresolved, or the spin already has an
        official prediction. The database enforces the same rules with triggers.
        """
        if result_visible:
            raise PredictionRefused("A result is visible; wait until it has been recorded.")
        factory = predictor or self._predictor
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            db = uow.db
            session = uow.sessions.get(session_id)
            if session is None:
                raise LookupError(f"Session {session_id} not found.")
            if session.status is not SessionStatus.ACTIVE:
                raise InvalidSessionTransitionError(
                    f"Cannot predict when session {session_id} is '{session.status.value}'."
                )
            if session.wheel_identity_id is None:
                raise PredictionRefused("The session has no wheel identity.")
            if unresolved_slots(db, session_id):
                raise UnresolvedSlotError("Resolve the open spin before predicting the next one.")
            if open_observations(db, session_id, limit=1):
                raise UnresolvedSlotError("A detected result still needs review.")
            config = uow.rule_configs.get(session.rule_config_id)
            assert config is not None
            target = next_sequence_index(db, session_id)
            if role == "OFFICIAL" and db.scalar(
                select(PredictionSetRow.id).where(
                    PredictionSetRow.session_id == session_id,
                    PredictionSetRow.target_sequence_index == target,
                    PredictionSetRow.role == "OFFICIAL",
                )
            ):
                raise PredictionRefused(f"Spin {target} already has an official prediction.")

            watermark = current_watermark(db)
            state = self._state(db, session.wheel_identity_id, config, factory, watermark)
            distribution = self._next_distribution(state, session_id)
            numbers = dict(zip(config.labels, (float(p) for p in distribution)))
            spec = config.to_wheel_spec()
            base_numbers = dict(zip(config.labels, (float(p) for p in spec.probabilities)))
            targets = derive_targets(numbers, config)
            baselines = derive_targets(base_numbers, config)

            model = register(db, state.learner)
            row = PredictionSetRow(
                session_id=session_id,
                wheel_identity_id=session.wheel_identity_id,
                model_version_id=model.id,
                target_sequence_index=target,
                role=role,
                cutoff_resolution_id=watermark.resolution_id or None,
                cutoff_outcome_id=state.accumulator.last_outcome_id,
                cutoff_correction_id=watermark.correction_id or None,
                history_hash=state.accumulator.digest(session_id),
                sample_size=state.accumulator.sample_size,
                timing=timing,
                evidence_status=evidence_status,
                limitations_json=list(limitations_for(state.accumulator.sample_size, timing)),
            )
            db.add(row)
            db.flush()
            for name, probabilities in targets.items():
                db.add(
                    PredictionRow(
                        session_id=session_id,
                        model_version_id=model.id,
                        target_type=name,
                        cutoff_outcome_id=row.cutoff_outcome_id,
                        probabilities_json=probabilities,
                        entropy=entropy(probabilities),
                        prediction_set_id=row.id,
                        baseline_json=baselines[name],
                    )
                )
            db.flush()
            uow.audit_events.append(
                "prediction_set", row.id, "prediction_saved",
                {"session_id": session_id, "target": target, "role": role, "timing": timing},
            )
            result = self._to_domain(db, row)
            uow.commit()
            return result

    @staticmethod
    def _next_distribution(state: Followed, session_id: int) -> np.ndarray:
        predictor = state.learner
        if state.accumulator.ends_broken(session_id):
            predictor = copy.deepcopy(predictor)  # the cached state may still continue unbroken
            predictor.boundary()
        p = np.asarray(predictor.distribution(), dtype=float)
        if not np.all(np.isfinite(p)) or np.any(p < 0) or abs(p.sum() - 1.0) > 1e-9:
            raise RuntimeError(f"{predictor.name} returned an invalid distribution.")
        return p

    # --- reading -------------------------------------------------------------

    @staticmethod
    def _status(db: OrmSession, set_id: int) -> str:
        event = db.scalar(
            select(PredictionStatusEventRow.status).where(PredictionStatusEventRow.prediction_set_id == set_id)
        )
        if event is not None:
            return event
        scored = db.scalar(
            select(EvaluationRow.id)
            .join(PredictionRow, PredictionRow.id == EvaluationRow.prediction_id)
            .where(PredictionRow.prediction_set_id == set_id)
            .limit(1)
        )
        return "EVALUATED" if scored is not None else "PENDING"

    def _to_domain(self, db: OrmSession, row: PredictionSetRow) -> PredictionSet:
        predictions = list(db.scalars(select(PredictionRow).where(PredictionRow.prediction_set_id == row.id)))
        model = db.get(ModelVersionRow, row.model_version_id)
        assert model is not None
        return PredictionSet(
            id=row.id,
            session_id=row.session_id,
            wheel_identity_id=row.wheel_identity_id,
            model_version_id=row.model_version_id,
            model_name=model.name,
            target_sequence_index=row.target_sequence_index,
            role=row.role,
            status=self._status(db, row.id),
            timing=row.timing,
            evidence_status=row.evidence_status,
            limitations=tuple(row.limitations_json),
            watermark=Watermark(row.cutoff_resolution_id or 0, row.cutoff_correction_id or 0),
            history_hash=row.history_hash,
            sample_size=row.sample_size,
            predicted_at=row.predicted_at,
            probabilities={p.target_type: p.probabilities_json for p in predictions},
            baselines={p.target_type: p.baseline_json or {} for p in predictions},
        )

    def get(self, set_id: int) -> PredictionSet | None:
        """Return one prediction set."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            row = uow.db.get(PredictionSetRow, set_id)
            return None if row is None else self._to_domain(uow.db, row)

    def list_for_session(self, session_id: int) -> list[PredictionSet]:
        """Return the prediction sets of a session in creation order."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            rows = uow.db.scalars(
                select(PredictionSetRow).where(PredictionSetRow.session_id == session_id).order_by(PredictionSetRow.id)
            )
            return [self._to_domain(uow.db, row) for row in rows]

    def evaluations(self, set_id: int) -> dict[str, dict[str, Any]]:
        """Return the original evaluation of each target in a set."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            rows = uow.db.execute(
                select(PredictionRow.target_type, EvaluationRow)
                .join(EvaluationRow, EvaluationRow.prediction_id == PredictionRow.id)
                .where(PredictionRow.prediction_set_id == set_id)
            )
            return {
                target: {
                    "log_loss": e.log_loss,
                    "brier": e.brier_score,
                    "is_hit": e.is_hit,
                    "baseline_log_loss": e.baseline_log_loss,
                    "baseline_brier": e.baseline_brier,
                    "details": e.details_json,
                    "outcome_id": e.actual_outcome_id,
                }
                for target, e in rows
            }
