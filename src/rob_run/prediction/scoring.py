"""Targets derived from the number distribution, and scoring inside the outcome transaction."""

from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from rob_run.domain.wheels import GameRuleConfig, Parity, classify_parity, sectors_partition
from rob_run.prediction.metrics import Score, score_distribution, score_memberships
from rob_run.storage.orm import (
    EvaluationRevisionRow,
    EvaluationRow,
    OutcomeCorrectionRow,
    PredictionRow,
    SpinOutcomeRow,
)

NUMBER = "NUMBER_DISTRIBUTION"
ODD_EVEN = "ODD_EVEN"
SECTOR = "WHEEL_SECTOR"


def derive_targets(
    numbers: Mapping[str, float], config: GameRuleConfig
) -> dict[str, dict[str, float]]:
    """Sum the number distribution into Odd/Even/Zero and wheel sectors."""
    parity = {
        p.value: math.fsum(q for label, q in numbers.items() if classify_parity(label) is p) for p in Parity
    }
    targets = {NUMBER: dict(numbers), ODD_EVEN: parity}
    if config.sectors:
        targets[SECTOR] = {
            s.name: math.fsum(numbers[label] for label in s.labels) for s in config.sectors
        }
    return targets


def _score(
    target: str, probabilities: Mapping[str, float], label: str, config: GameRuleConfig
) -> tuple[Score, Any]:
    if target == NUMBER:
        return score_distribution(probabilities, label), label
    if target == ODD_EVEN:
        parity = classify_parity(label).value
        return score_distribution(probabilities, parity, ks=(1,)), parity
    members = config.sectors_for_label(label)
    if sectors_partition(config):
        return score_distribution(probabilities, members[0], ks=(1,)), members[0]
    return score_memberships(probabilities, frozenset(members)), list(members)


def _score_fields(prediction: PredictionRow, label: str, config: GameRuleConfig) -> dict[str, Any]:
    if prediction.baseline_json is None:
        raise ValueError(f"Prediction {prediction.id} has no stored baseline.")
    model, actual = _score(prediction.target_type, prediction.probabilities_json, label, config)
    base, _ = _score(prediction.target_type, prediction.baseline_json, label, config)
    return {
        "log_loss": model.log_loss,
        "brier_score": model.brier,
        "is_hit": model.is_hit,
        "baseline_log_loss": base.log_loss,
        "baseline_brier": base.brier,
        "details_json": {
            "actual": actual,
            "label": label,
            "top_k": {str(k): v for k, v in model.top_k.items()},
            "baseline_top_k": {str(k): v for k, v in base.top_k.items()},
        },
    }


def score_outcome(
    db: OrmSession, outcome: SpinOutcomeRow, set_ids: list[int], config: GameRuleConfig
) -> int:
    """Append one evaluation per prediction in the given sets; return how many were written."""
    if not set_ids:
        return 0
    rows = list(db.scalars(select(PredictionRow).where(PredictionRow.prediction_set_id.in_(set_ids))))
    for prediction in rows:
        db.add(
            EvaluationRow(
                prediction_id=prediction.id,
                actual_outcome_id=outcome.id,
                **_score_fields(prediction, outcome.label, config),
            )
        )
    db.flush()
    return len(rows)


def revise_evaluations(db: OrmSession, correction: OutcomeCorrectionRow, config: GameRuleConfig) -> int:
    """Append corrected scores for every evaluation of a corrected outcome."""
    rows = db.execute(
        select(EvaluationRow, PredictionRow)
        .join(PredictionRow, PredictionRow.id == EvaluationRow.prediction_id)
        .where(EvaluationRow.actual_outcome_id == correction.outcome_id)
    ).all()
    for evaluation, prediction in rows:
        db.add(
            EvaluationRevisionRow(
                evaluation_id=evaluation.id,
                correction_id=correction.id,
                **_score_fields(prediction, correction.new_label, config),
            )
        )
    db.flush()
    return len(rows)
