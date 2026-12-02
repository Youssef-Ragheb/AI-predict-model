"""Drift detection with CUSUM charts (decision R14). An alarm changes no model."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.predictors import DEFAULT_CONCENTRATION, DirichletShrinkage

ARCS = 3
SLACK = 0.07  # half of a shift of about 0.14 standard deviations (a third of the wheel x 1.2)
THRESHOLD = 39.0  # calibrated by simulation to about one false alarm per 5,000 fair spins


def arc_matrix(wheel: WheelSpec, arcs: int = ARCS) -> np.ndarray:
    """Return (labels x arcs) membership of contiguous arcs that split the wheel."""
    chunks = np.array_split(np.arange(len(wheel.clockwise_order)), arcs)
    arc_of_position = np.concatenate([np.full(len(c), i) for i, c in enumerate(chunks)])
    matrix = np.zeros((len(wheel.labels), arcs))
    for i, label in enumerate(wheel.labels):
        matrix[i, arc_of_position[wheel.pocket_index(label)]] = 1.0
    return matrix


def noise_spread(pockets: int, spins: int | np.ndarray, concentration: float = DEFAULT_CONCENTRATION) -> float:
    """Return the log-ratio spread that a fair wheel's counting noise alone gives the Dirichlet model.

    A model that learned only noise over-promises by about this many standard deviations per spin,
    so the score chart must tolerate it; losing a real learned bias exceeds it.
    """
    return np.sqrt(pockets * spins) / (concentration + spins)


class DriftMonitor:
    """Two-sided charts per wheel arc plus one chart for a model that over-promises.

    The reference is the Dirichlet forecast made before each spin, so a wheel with a stable bias
    becomes normal once it is learned; only a change keeps pushing the charts.
    """

    def __init__(
        self,
        wheel: WheelSpec,
        *,
        ignore_until: int = 0,
        threshold: float = THRESHOLD,
        on_alarm: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.model = DirichletShrinkage(wheel)
        self.matrix = arc_matrix(wheel)
        self.log_base = np.log(np.maximum(wheel.probabilities, 1e-12))
        self.ignore_until = ignore_until
        self.threshold = threshold
        self.charts = np.zeros(2 * self.matrix.shape[1] + 1)
        self.alarm: dict[str, Any] | None = None
        self._on_alarm = on_alarm

    def learn(self, label: str, resolution_id: int) -> None:
        """Update the charts with one outcome, then let the reference learn it."""
        index = self.model.index[label]
        if resolution_id > self.ignore_until and self.alarm is None:
            self._update(index, resolution_id)
        self.model.observe(index)

    def boundary(self) -> None:
        """Counts do not depend on order, so a break changes nothing."""

    def _update(self, index: int, resolution_id: int) -> None:
        p = self.model.distribution()
        arcs = p @ self.matrix
        z = (self.matrix[index] - arcs) / np.sqrt(np.maximum(arcs * (1 - arcs), 1e-12))
        ratio = np.log(np.maximum(p, 1e-12)) - self.log_base
        mean = float(p @ ratio)
        spread = float(np.sqrt(max(p @ (ratio - mean) ** 2, 0.0)))
        score = (ratio[index] - mean) / spread if spread > 1e-6 else 0.0
        seen = int(self.model.counts.sum())
        steps = np.concatenate([z, -z, [-score - noise_spread(len(p), seen)]])
        self.charts = np.maximum(0.0, self.charts + steps - SLACK)
        worst = int(self.charts.argmax())
        if self.charts[worst] > self.threshold:
            arcs_n = self.matrix.shape[1]
            chart = (
                "forecast score"
                if worst == 2 * arcs_n
                else f"arc {worst % arcs_n + 1} {'more' if worst < arcs_n else 'less'} often than expected"
            )
            self.alarm = {
                "chart": chart,
                "statistic": float(self.charts[worst]),
                "threshold": self.threshold,
                "resolution_id": resolution_id,
                "spins": seen + 1,
            }
            if self._on_alarm is not None:
                self._on_alarm(self.alarm)


def simulate_run_lengths(
    probabilities: np.ndarray, wheel: WheelSpec, threshold: float, runs: int, spins: int, seed: int
) -> np.ndarray:
    """Return the first alarm time of many simulated wheels (`spins + 1` if none): same charts, vectorised."""
    rng = np.random.default_rng(seed)
    matrix = arc_matrix(wheel)
    base = np.asarray(wheel.probabilities)
    log_base = np.log(base)
    counts = np.zeros((runs, len(base)))
    charts = np.zeros((runs, 2 * matrix.shape[1] + 1))
    first = np.full(runs, spins + 1)
    rows = np.arange(runs)
    cumulative = np.cumsum(probabilities)
    for t in range(1, spins + 1):
        x = np.minimum(np.searchsorted(cumulative, rng.random(runs), side="right"), len(base) - 1)
        p = 1850.0 * base + counts
        p /= p.sum(axis=1, keepdims=True)
        arcs = p @ matrix
        z = (matrix[x] - arcs) / np.sqrt(arcs * (1 - arcs))
        ratio = np.log(p) - log_base
        mean = (p * ratio).sum(axis=1)
        spread = np.sqrt(np.maximum((p * (ratio - mean[:, None]) ** 2).sum(axis=1), 0))
        score = np.where(spread > 1e-6, (ratio[rows, x] - mean) / np.maximum(spread, 1e-6), 0.0)
        charts = np.maximum(0.0, charts + np.column_stack([z, -z, -score - noise_spread(len(base), t - 1)]) - SLACK)
        hit = (charts.max(axis=1) > threshold) & (first > spins)
        first[hit] = t
        counts[rows, x] += 1
        if np.all(first <= spins):
            break
    return first
