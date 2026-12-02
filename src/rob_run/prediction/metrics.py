"""Scores for probability forecasts, each computed the same way for the model and its baseline."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math

# A baseline that gives an observed pocket probability 0 would make log loss infinite.
MIN_PROBABILITY = 1e-12


@dataclass(frozen=True, slots=True)
class Score:
    """Scores of one forecast against one outcome."""

    log_loss: float
    brier: float
    is_hit: bool
    top_k: dict[int, float]


def top_k_credit(probabilities: Mapping[str, float], actual: str, k: int) -> float:
    """Return the chance that `actual` is among the k most likely classes, splitting ties evenly.

    A uniform forecast therefore scores k / n, not 1 or 0 by accident of ordering.
    """
    p = probabilities[actual]
    above = sum(1 for q in probabilities.values() if q > p)
    tied = sum(1 for q in probabilities.values() if q == p)
    return min(1.0, max(0.0, (k - above) / tied))


def score_distribution(
    probabilities: Mapping[str, float], actual: str, ks: Sequence[int] = (1, 3, 5)
) -> Score:
    """Score a distribution over mutually exclusive classes (natural-log loss, summed Brier)."""
    if actual not in probabilities:
        raise ValueError(f"Outcome '{actual}' is not a class of this forecast.")
    brier = math.fsum((q - (1.0 if name == actual else 0.0)) ** 2 for name, q in probabilities.items())
    best = max(probabilities.items(), key=lambda item: item[1])[0]
    return Score(
        log_loss=-math.log(max(probabilities[actual], MIN_PROBABILITY)),
        brier=brier,
        is_hit=best == actual,
        top_k={k: top_k_credit(probabilities, actual, k) for k in ks},
    )


def score_memberships(probabilities: Mapping[str, float], members: frozenset[str]) -> Score:
    """Score separate yes/no probabilities (overlapping sectors); losses are means over sectors."""
    losses, squares = [], []
    for name, q in probabilities.items():
        hit = name in members
        losses.append(-math.log(max(q if hit else 1.0 - q, MIN_PROBABILITY)))
        squares.append((q - (1.0 if hit else 0.0)) ** 2)
    best = max(probabilities.items(), key=lambda item: item[1])[0]
    n = len(probabilities)
    return Score(
        log_loss=math.fsum(losses) / n, brier=math.fsum(squares) / n, is_hit=best in members, top_k={}
    )


def entropy(probabilities: Mapping[str, float]) -> float:
    """Return Shannon entropy in nats."""
    return -math.fsum(p * math.log(p) for p in probabilities.values() if p > 0)


@dataclass(frozen=True, slots=True)
class ClassMetrics:
    """Precision and recall for one class; None where the denominator is zero."""

    support: int
    predicted: int
    correct: int
    precision: float | None
    recall: float | None


def classification_report(
    actual: Sequence[str], predicted: Sequence[str], classes: Sequence[str]
) -> dict[str, ClassMetrics]:
    """Return per-class precision and recall for a forecast with a class decision."""
    if len(actual) != len(predicted):
        raise ValueError("actual and predicted must have the same length.")
    report = {}
    for name in classes:
        support = sum(a == name for a in actual)
        chosen = sum(p == name for p in predicted)
        correct = sum(a == p == name for a, p in zip(actual, predicted))
        report[name] = ClassMetrics(
            support=support,
            predicted=chosen,
            correct=correct,
            precision=correct / chosen if chosen else None,
            recall=correct / support if support else None,
        )
    return report
