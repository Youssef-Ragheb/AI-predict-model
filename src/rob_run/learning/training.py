"""Training runs. Training reads up to a watermark, stores a new version and never promotes it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.backtesting.walk_forward import walk_forward
from rob_run.domain.wheels import GameRuleConfig
from rob_run.learning.registry import register, save_artifact
from rob_run.prediction.calibration import MIN_FORECASTS, TemperatureCalibrated, fit_strength
from rob_run.prediction.ewma import MIN_SPINS
from rob_run.prediction.features import pocket_angles, training_rows
from rob_run.prediction.history import Watermark, current_watermark, read_history
from rob_run.prediction.logistic import MultinomialLogistic, choose_and_fit
from rob_run.prediction.predictors import build_inner
from rob_run.storage.orm import SessionRow, TrainingRunRow
from rob_run.storage.repositories import RuleConfigRepository, SqlAlchemyUnitOfWork

RETRAIN_AFTER = 250


class NotEnoughData(ValueError):
    """Raised when a wheel has too few spins to train a model."""


@dataclass(frozen=True, slots=True)
class TrainingData:
    """Everything a training calculation may see."""

    wheel_identity_id: int
    config: GameRuleConfig
    segments: tuple[tuple[str, ...], ...]
    watermark: Watermark
    history_hash: str
    sample_size: int


def wheel_config(db: OrmSession, wheel_identity_id: int) -> GameRuleConfig:
    """Return the rule configuration of the wheel's newest session."""
    config_id = db.scalar(
        select(SessionRow.rule_config_id)
        .where(SessionRow.wheel_identity_id == wheel_identity_id)
        .order_by(SessionRow.id.desc())
        .limit(1)
    )
    config = None if config_id is None else RuleConfigRepository(db).get(config_id)
    if config is None:
        raise LookupError(f"Wheel {wheel_identity_id} has no session.")
    return config


def read_training_data(factory: sessionmaker[OrmSession], wheel_identity_id: int) -> TrainingData:
    """Read the real history of a wheel up to now."""
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        config = wheel_config(uow.db, wheel_identity_id)
        watermark = current_watermark(uow.db)
        history = read_history(uow.db, wheel_identity_id, watermark, target_session_id=-1)
        return TrainingData(
            wheel_identity_id, config, history.segments, watermark, history.history_hash, history.sample_size
        )


def train_logistic(data: TrainingData) -> dict[str, Any]:
    """Fit logistic weights (pure calculation, safe to run in another process)."""
    if data.sample_size < MIN_SPINS:
        raise NotEnoughData(f"{data.sample_size} spins; logistic training needs {MIN_SPINS}.")
    wheel = data.config.to_wheel_spec()
    index = {label: i for i, label in enumerate(wheel.labels)}
    x, y = training_rows([[index[v] for v in s] for s in data.segments], pocket_angles(wheel))
    if len(y) < MIN_SPINS // 2:
        raise NotEnoughData("Too few unbroken runs to learn sequences.")
    weights, l2 = choose_and_fit(x, y, np.asarray(wheel.probabilities))
    return {
        "model": "logistic",
        "weights": weights.tolist(),
        "l2": l2,
        "rows": len(y),
        "labels": list(wheel.labels),
        "clockwise_order": list(wheel.clockwise_order),
    }


def train_calibration(
    data: TrainingData, inner: str = "ewma", should_cancel: Callable[[], bool] | None = None
) -> dict[str, Any]:
    """Fit a fixed temperature on walk-forward (out-of-sample) forecasts of the history."""
    if data.sample_size < MIN_FORECASTS:
        raise NotEnoughData(f"{data.sample_size} spins; calibration needs {MIN_FORECASTS}.")
    wheel = data.config.to_wheel_spec()
    index = {label: i for i, label in enumerate(wheel.labels)}
    result = walk_forward(
        [[index[v] for v in s] for s in data.segments],
        wheel,
        lambda w: build_inner(inner, {}, w),
        should_cancel=should_cancel,
    )
    base = np.asarray(wheel.probabilities)
    ratios = np.log(np.maximum(result.probabilities, 1e-12)) - np.log(np.maximum(base, 1e-12))
    return {"model": "temperature_calibrated", "inner": inner, "strength": fit_strength(ratios, result.actual, base)}


def save_training(factory: sessionmaker[OrmSession], data: TrainingData, trained: dict[str, Any], reason: str) -> int:
    """Store a finished training run as a new model version and return the version id."""
    if not reason.strip():
        raise ValueError("A training run needs a reason.")
    wheel = data.config.to_wheel_spec()
    with SqlAlchemyUnitOfWork(factory) as uow:
        if trained["model"] == "logistic":
            content = {k: trained[k] for k in ("weights", "labels", "clockwise_order")}
            digest = save_artifact(uow.db, {**content, "history_hash": data.history_hash})
            predictor: Any = MultinomialLogistic(
                wheel, artifact_sha256=digest, weights=np.array(trained["weights"], dtype=float)
            )
            summary = {"l2": trained["l2"], "rows": trained["rows"]}
        else:
            predictor = TemperatureCalibrated(wheel, inner=trained["inner"], fixed_strength=trained["strength"])
            summary = {"inner": trained["inner"], "strength": trained["strength"]}
        version = register(uow.db, predictor)
        run = TrainingRunRow(
            wheel_identity_id=data.wheel_identity_id,
            model_name=predictor.name,
            model_version_id=version.id,
            cutoff_resolution_id=data.watermark.resolution_id,
            cutoff_correction_id=data.watermark.correction_id,
            history_hash=data.history_hash,
            sample_size=data.sample_size,
            reason=reason.strip(),
            summary_json=summary,
        )
        uow.db.add(run)
        uow.db.flush()
        uow.audit_events.append(
            "training_run", run.id, "model_trained", {"model_version_id": version.id, "reason": reason.strip()}
        )
        uow.commit()
        return version.id


def training_due(factory: sessionmaker[OrmSession], wheel_identity_id: int, *, drift: bool = False) -> str | None:
    """Return why retraining is suggested, or None."""
    data = read_training_data(factory, wheel_identity_id)
    if data.sample_size < MIN_SPINS:
        return None
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        last = uow.db.scalar(
            select(func.max(TrainingRunRow.sample_size)).where(TrainingRunRow.wheel_identity_id == wheel_identity_id)
        )
    if drift:
        return "drift alarm"
    if last is None:
        return "never trained"
    if data.sample_size - last >= RETRAIN_AFTER:
        return f"{data.sample_size - last} new spins"
    return None
