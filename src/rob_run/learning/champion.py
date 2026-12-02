"""Champion and challengers (decision R12). Only the user promotes or rolls back."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session as OrmSession

from rob_run.backtesting.report import calibration_bins
from rob_run.domain.models import ConfirmationRequired
from rob_run.evidence.effect import RESAMPLES, block_bootstrap_means
from rob_run.learning.registry import register
from rob_run.learning.training import wheel_config
from rob_run.prediction.predictors import DirichletShrinkage
from rob_run.storage.orm import (
    AuditEventRow,
    ChampionEventRow,
    ComparisonResultRow,
    ModelVersionRow,
    PredictionSetRow,
    ShadowComparisonRow,
)

HORIZON = 2000
MAX_CHALLENGERS = 3
ALPHA = 0.01
MIN_GAIN = 0.0005
CALIBRATION_TOLERANCE = 0.002  # sampling noise of the calibration error at the horizon


class PromotionRefused(ValueError):
    """Raised when a promotion or rollback rule is not met."""


@dataclass(frozen=True, slots=True)
class ComparisonOutcome:
    """The single look at a comparison."""

    passed: bool
    spins: int
    mean_gain: float
    p_value: float
    alpha: float
    challenger_calibration: float
    champion_calibration: float
    reasons: tuple[str, ...]


def champion_id(db: OrmSession, wheel_identity_id: int) -> int:
    """Return the champion's model version; a new wheel starts with the default Dirichlet."""
    current = db.scalar(
        select(ChampionEventRow.model_version_id)
        .where(ChampionEventRow.wheel_identity_id == wheel_identity_id)
        .order_by(ChampionEventRow.id.desc())
        .limit(1)
    )
    if current is not None:
        return current
    version = register(db, DirichletShrinkage(wheel_config(db, wheel_identity_id).to_wheel_spec()))
    db.add(
        ChampionEventRow(
            wheel_identity_id=wheel_identity_id,
            model_version_id=version.id,
            action="INITIAL",
            reason="default model",
            confirmed_by="system",
        )
    )
    db.flush()
    return version.id


def active_comparisons(db: OrmSession, wheel_identity_id: int) -> list[ShadowComparisonRow]:
    """Return registered comparisons that have not been looked at."""
    return list(
        db.scalars(
            select(ShadowComparisonRow)
            .outerjoin(ComparisonResultRow, ComparisonResultRow.comparison_id == ShadowComparisonRow.id)
            .where(ShadowComparisonRow.wheel_identity_id == wheel_identity_id, ComparisonResultRow.id.is_(None))
            .order_by(ShadowComparisonRow.id)
        )
    )


def register_challenger(
    db: OrmSession, wheel_identity_id: int, model_version_id: int, horizon: int = HORIZON
) -> ShadowComparisonRow:
    """Register a challenger for one comparison over future spins."""
    if horizon < HORIZON:
        raise PromotionRefused(f"A comparison needs at least {HORIZON} shadow spins.")
    if db.get(ModelVersionRow, model_version_id) is None:
        raise LookupError(f"Model version {model_version_id} not found.")
    current = champion_id(db, wheel_identity_id)
    active = active_comparisons(db, wheel_identity_id)
    if model_version_id == current:
        raise PromotionRefused("The champion cannot challenge itself.")
    if len(active) >= MAX_CHALLENGERS:
        raise PromotionRefused(f"At most {MAX_CHALLENGERS} challengers can run at once.")
    if any(c.challenger_id == model_version_id for c in active):
        raise PromotionRefused("This model is already a challenger.")
    row = ShadowComparisonRow(
        wheel_identity_id=wheel_identity_id,
        challenger_id=model_version_id,
        champion_id=current,
        horizon=horizon,
        after_prediction_set_id=db.scalar(select(PredictionSetRow.id).order_by(PredictionSetRow.id.desc()).limit(1)) or 0,
    )
    db.add(row)
    db.flush()
    return row


_PAIRS = text(
    """
    SELECT a.session_id, a.target_sequence_index,
           pa.probabilities_json, pb.probabilities_json,
           COALESCE((SELECT json_extract(r.details_json, '$.label') FROM evaluation_revisions r
                     WHERE r.evaluation_id = ea.id ORDER BY r.id DESC LIMIT 1),
                    json_extract(ea.details_json, '$.label'))
    FROM prediction_sets a
    JOIN prediction_sets b ON b.session_id = a.session_id
      AND b.target_sequence_index = a.target_sequence_index
      AND b.role = 'SHADOW' AND b.model_version_id = :challenger AND b.id > :after
    JOIN predictions pa ON pa.prediction_set_id = a.id AND pa.target_type = 'NUMBER_DISTRIBUTION'
    JOIN predictions pb ON pb.prediction_set_id = b.id AND pb.target_type = 'NUMBER_DISTRIBUTION'
    JOIN evaluations ea ON ea.prediction_id = pa.id
    JOIN evaluations eb ON eb.prediction_id = pb.id
    JOIN spin_outcomes o ON o.id = ea.actual_outcome_id
    WHERE a.wheel_identity_id = :wheel AND a.role = 'OFFICIAL' AND a.model_version_id = :champion
      AND a.id > :after AND o.source NOT IN ('synthetic_test', 'imported_historical')
    ORDER BY ea.id LIMIT :horizon
    """
)


def paired_forecasts(
    db: OrmSession, comparison: ShadowComparisonRow
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return champion and challenger probabilities and the outcome, for the same spins."""
    import json

    rows = db.execute(
        _PAIRS,
        {
            "challenger": comparison.challenger_id,
            "champion": comparison.champion_id,
            "wheel": comparison.wheel_identity_id,
            "after": comparison.after_prediction_set_id,
            "horizon": comparison.horizon,
        },
    ).all()
    if not rows:
        return np.empty((0, 1)), np.empty((0, 1)), np.empty(0, dtype=np.int64)
    labels = list(json.loads(rows[0][2]))
    index = {label: i for i, label in enumerate(labels)}
    a = np.array([[json.loads(r[2])[k] for k in labels] for r in rows])
    b = np.array([[json.loads(r[3])[k] for k in labels] for r in rows])
    return a, b, np.array([index[r[4]] for r in rows])


def calibration_error(p: np.ndarray, actual: np.ndarray) -> float:
    """Return the mean absolute gap between forecast and observed frequency over all bins."""
    bins = calibration_bins(p, actual)
    total = sum(b.count for b in bins)
    return math.fsum(b.count * abs(b.mean_predicted - b.observed) for b in bins) / total


def compare(champion: np.ndarray, challenger: np.ndarray, actual: np.ndarray, alpha: float) -> ComparisonOutcome:
    """Apply the promotion rules to paired forecasts."""
    rows = np.arange(len(actual))
    gains = np.log(np.maximum(challenger[rows, actual], 1e-12)) - np.log(np.maximum(champion[rows, actual], 1e-12))
    mean = float(gains.mean())
    means = block_bootstrap_means(gains)
    # one-sided: how often a series with no gain would reach this mean
    p_value = float((1 + np.count_nonzero(means - mean >= mean)) / (RESAMPLES + 1))
    ours, theirs = calibration_error(challenger, actual), calibration_error(champion, actual)
    reasons = []
    if p_value > alpha:
        reasons.append(f"p = {p_value:.4f} is above {alpha:.4f}")
    if mean < MIN_GAIN:
        reasons.append(f"mean gain {mean:+.5f} is below {MIN_GAIN}")
    if ours > theirs + CALIBRATION_TOLERANCE:
        reasons.append("calibration is worse than the champion's")
    return ComparisonOutcome(not reasons, len(actual), mean, p_value, alpha, ours, theirs, tuple(reasons))


def look(db: OrmSession, comparison_id: int) -> ComparisonOutcome:
    """Take the single look at a comparison once its horizon is reached."""
    comparison = db.get(ShadowComparisonRow, comparison_id)
    if comparison is None:
        raise LookupError(f"Comparison {comparison_id} not found.")
    if db.scalar(select(ComparisonResultRow.id).where(ComparisonResultRow.comparison_id == comparison_id)):
        raise PromotionRefused("This comparison has already been looked at.")
    if champion_id(db, comparison.wheel_identity_id) != comparison.champion_id:
        outcome = ComparisonOutcome(False, 0, 0.0, 1.0, 0.0, 0.0, 0.0, ("the champion changed during the comparison",))
    else:
        a, b, actual = paired_forecasts(db, comparison)
        if len(actual) < comparison.horizon:
            raise PromotionRefused(f"{len(actual)} of {comparison.horizon} shadow spins are available.")
        outcome = compare(a, b, actual, ALPHA / _family(db, comparison))
    db.add(
        ComparisonResultRow(
            comparison_id=comparison_id,
            passed=outcome.passed,
            details_json={name: getattr(outcome, name) for name in outcome.__slots__ if name != "reasons"}
            | {"reasons": list(outcome.reasons)},
        )
    )
    db.flush()
    return outcome


def _family(db: OrmSession, comparison: ShadowComparisonRow) -> int:
    """Return the Holm divisor: overlapping comparisons that have not already passed.

    Comparisons finish at different times, so this is the sequential form of Holm: each look uses
    alpha divided by the number of concurrent hypotheses not yet rejected.
    """
    overlapping = 0
    ours = comparison.created_at
    for other, result in db.execute(
        select(ShadowComparisonRow, ComparisonResultRow)
        .outerjoin(ComparisonResultRow, ComparisonResultRow.comparison_id == ShadowComparisonRow.id)
        .where(ShadowComparisonRow.wheel_identity_id == comparison.wheel_identity_id)
    ):
        if other.id == comparison.id:
            overlapping += 1
        elif result is None or (result.created_at >= ours and not result.passed):
            overlapping += 1
    return overlapping


def promote(db: OrmSession, comparison_id: int, *, confirmed_by: str, confirm: bool) -> ChampionEventRow:
    """Promote the challenger of a passed comparison, with user confirmation."""
    comparison = db.get(ShadowComparisonRow, comparison_id)
    result = db.scalar(select(ComparisonResultRow).where(ComparisonResultRow.comparison_id == comparison_id))
    if comparison is None or result is None:
        raise PromotionRefused("The comparison has not been completed.")
    if not result.passed:
        raise PromotionRefused("The challenger did not pass: " + "; ".join(result.details_json["reasons"]))
    if champion_id(db, comparison.wheel_identity_id) != comparison.champion_id:
        raise PromotionRefused("The champion has changed since the comparison.")
    if not confirm or not confirmed_by.strip():
        raise ConfirmationRequired("Promotion needs explicit confirmation.")
    return _append(
        db, comparison.wheel_identity_id, comparison.challenger_id, "PROMOTED", "comparison passed",
        confirmed_by, comparison_id,
    )


def rollback(
    db: OrmSession, wheel_identity_id: int, model_version_id: int, *, reason: str, confirmed_by: str, confirm: bool
) -> ChampionEventRow:
    """Return to a model that was champion before. History is untouched."""
    current = champion_id(db, wheel_identity_id)
    earlier = set(
        db.scalars(
            select(ChampionEventRow.model_version_id).where(ChampionEventRow.wheel_identity_id == wheel_identity_id)
        )
    )
    if model_version_id == current or model_version_id not in earlier:
        raise PromotionRefused("Rollback needs an earlier champion of this wheel.")
    if not reason.strip():
        raise PromotionRefused("Rollback needs a reason.")
    if not confirm or not confirmed_by.strip():
        raise ConfirmationRequired("Rollback needs explicit confirmation.")
    return _append(db, wheel_identity_id, model_version_id, "ROLLED_BACK", reason.strip(), confirmed_by, None)


def _append(
    db: OrmSession, wheel: int, model: int, action: str, reason: str, confirmed_by: str, comparison: int | None
) -> ChampionEventRow:
    row = ChampionEventRow(
        wheel_identity_id=wheel,
        model_version_id=model,
        action=action,
        comparison_id=comparison,
        reason=reason,
        confirmed_by=confirmed_by.strip(),
    )
    db.add(row)
    db.flush()
    db.add(
        AuditEventRow(
            entity_type="champion_event",
            entity_id=row.id,
            action=f"champion_{action.lower()}",
            payload_json={"wheel_identity_id": wheel, "model_version_id": model, "reason": reason},
        )
    )
    db.flush()
    return row
