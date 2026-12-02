"""Replay: recompute saved predictions from their watermark and compare exactly."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.contracts import Predictor
from rob_run.prediction.history import Watermark, read_history
from rob_run.prediction.predictors import build_predictor
from rob_run.prediction.scoring import derive_targets
from rob_run.storage.orm import ModelVersionRow, PredictionRow, PredictionSetRow, SessionRow
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

ModelLoader = Callable[[OrmSession, ModelVersionRow, WheelSpec], Predictor]


def _default_loader(_db: OrmSession, model: ModelVersionRow, wheel: WheelSpec) -> Predictor:
    return build_predictor(model.name, model.version_tag, model.metadata_json["params"], wheel)


@dataclass(frozen=True, slots=True)
class ReplayReport:
    """Result of replaying saved predictions."""

    checked: int
    mismatches: tuple[tuple[int, str], ...]


def replay_session(
    factory: sessionmaker[OrmSession], session_id: int, load_model: ModelLoader = _default_loader
) -> ReplayReport:
    """Rebuild every prediction of a session from data inside its own watermark."""
    mismatches: list[tuple[int, str]] = []
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        db = uow.db
        session = db.get(SessionRow, session_id)
        if session is None:
            raise LookupError(f"Session {session_id} not found.")
        config = uow.rule_configs.get(session.rule_config_id)
        assert config is not None
        wheel = config.to_wheel_spec()
        sets = list(
            db.scalars(
                select(PredictionSetRow).where(PredictionSetRow.session_id == session_id).order_by(PredictionSetRow.id)
            )
        )
        for row in sets:
            history = read_history(
                db,
                row.wheel_identity_id,
                Watermark(row.cutoff_resolution_id or 0, row.cutoff_correction_id or 0),
                session_id,
            )
            if (history.history_hash, history.sample_size) != (row.history_hash, row.sample_size):
                mismatches.append((row.id, "history differs"))
                continue
            model = db.get(ModelVersionRow, row.model_version_id)
            assert model is not None
            predictor = load_model(db, model, wheel)
            for i, segment in enumerate(history.segments):
                if i:
                    predictor.boundary()
                predictor.observe_many([predictor.index[label] for label in segment])
            if history.ends_broken:
                predictor.boundary()
            numbers = dict(zip(config.labels, map(float, predictor.distribution())))
            expected = derive_targets(numbers, config)
            stored = {
                p.target_type: p.probabilities_json
                for p in db.scalars(select(PredictionRow).where(PredictionRow.prediction_set_id == row.id))
            }
            if stored != expected:
                mismatches.append((row.id, "probabilities differ"))
    return ReplayReport(len(sets), tuple(mismatches))
