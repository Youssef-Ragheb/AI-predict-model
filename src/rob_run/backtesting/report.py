"""Backtest report: every metric beside its baseline. Always exploratory."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from rob_run.backtesting.walk_forward import WalkForwardResult
from rob_run.domain.wheels import GameRuleConfig, Parity, classify_parity, sectors_partition
from rob_run.evidence.effect import mean_interval
from rob_run.prediction.metrics import MIN_PROBABILITY, ClassMetrics, classification_report
from rob_run.prediction.scoring import NUMBER, ODD_EVEN, SECTOR

EXPLORATORY = "EXPLORATORY: a backtest can never set the evidence verdict"


@dataclass(frozen=True, slots=True)
class CalibrationBin:
    """Mean forecast and observed frequency of one probability range."""

    count: int
    mean_predicted: float
    observed: float


@dataclass(frozen=True, slots=True)
class TargetReport:
    """Scores of one target and of its baseline on the same spins."""

    spins: int
    log_loss: float
    baseline_log_loss: float
    brier: float
    baseline_brier: float
    gain: float
    gain_interval: tuple[float, float]
    top_k: dict[int, float]
    baseline_top_k: dict[int, float]
    calibration: tuple[CalibrationBin, ...]
    classes: dict[str, ClassMetrics]


@dataclass(frozen=True, slots=True)
class BacktestReport:
    """Result of one walk-forward run."""

    label: str
    targets: dict[str, TargetReport]


def target_matrices(config: GameRuleConfig) -> dict[str, tuple[tuple[str, ...], np.ndarray]]:
    """Return class names and the (labels x classes) membership matrix of each scorable target."""
    size = len(config.labels)
    parity = np.array([[classify_parity(label) is p for p in Parity] for label in config.labels], dtype=float)
    result = {
        NUMBER: (config.labels, np.eye(size)),
        ODD_EVEN: (tuple(p.value for p in Parity), parity),
    }
    if sectors_partition(config):
        matrix = np.array([[label in s.labels for s in config.sectors] for label in config.labels], dtype=float)
        result[SECTOR] = (tuple(s.name for s in config.sectors), matrix)
    return result


def _top_k(p: np.ndarray, actual: np.ndarray, k: int) -> float:
    own = p[np.arange(len(actual)), actual][:, None]
    above, tied = (p > own).sum(axis=1), (p == own).sum(axis=1)
    return float(np.clip((k - above) / tied, 0.0, 1.0).mean())


def calibration_bins(p: np.ndarray, actual: np.ndarray, bins: int = 10) -> tuple[CalibrationBin, ...]:
    """Group every forecast class probability by size and compare with how often it happened."""
    hit = np.zeros_like(p)
    hit[np.arange(len(actual)), actual] = 1.0
    values, hits = p.ravel(), hit.ravel()
    edges = np.unique(np.quantile(values, np.linspace(0, 1, bins + 1)))
    which = np.clip(np.searchsorted(edges, values, side="right") - 1, 0, max(len(edges) - 2, 0))
    return tuple(
        CalibrationBin(int(m.sum()), float(values[m].mean()), float(hits[m].mean()))
        for m in (which == i for i in range(max(len(edges) - 1, 1)))
        if m.any()
    )


def log_gains(p: np.ndarray, base: np.ndarray, actual: np.ndarray) -> np.ndarray:
    """Return log(predicted / baseline) of each outcome."""
    rows = np.arange(len(actual))
    return np.log(np.maximum(p[rows, actual], MIN_PROBABILITY)) - np.log(np.maximum(base[actual], MIN_PROBABILITY))


def build_report(result: WalkForwardResult, config: GameRuleConfig) -> BacktestReport:
    """Score a walk-forward run on every target."""
    if not len(result.actual):
        raise ValueError("No spin was scored.")
    baseline = np.asarray(config.to_wheel_spec().probabilities)
    targets = {}
    for name, (classes, matrix) in target_matrices(config).items():
        p, base = result.probabilities @ matrix, baseline @ matrix
        actual = matrix[result.actual].argmax(axis=1)
        rows = np.arange(len(actual))
        hit = np.zeros_like(p)
        hit[rows, actual] = 1.0
        tiled = np.broadcast_to(base, p.shape)
        gains = log_gains(p, base, actual)
        loss = -np.log(np.maximum(p[rows, actual], MIN_PROBABILITY))
        ks = (1, 3, 5) if name == NUMBER else (1,)
        targets[name] = TargetReport(
            spins=len(actual),
            log_loss=float(loss.mean()),
            baseline_log_loss=float((loss + gains).mean()),
            brier=float(((p - hit) ** 2).sum(axis=1).mean()),
            baseline_brier=float(((tiled - hit) ** 2).sum(axis=1).mean()),
            gain=float(gains.mean()),
            gain_interval=mean_interval(gains),
            top_k={k: _top_k(p, actual, k) for k in ks},
            baseline_top_k={k: _top_k(tiled, actual, k) for k in ks},
            calibration=calibration_bins(p, actual),
            classes=classification_report(
                [classes[i] for i in actual], [classes[i] for i in p.argmax(axis=1)], classes
            ),
        )
    return BacktestReport(EXPLORATORY, targets)
