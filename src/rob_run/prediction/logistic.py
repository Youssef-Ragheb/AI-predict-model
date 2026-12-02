"""Regularised multinomial logistic regression on sequence features (decision R11).

Fitted with SciPy, which is already a dependency, so scikit-learn is not needed.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from scipy.optimize import minimize
from scipy.special import logsumexp

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.contracts import Predictor
from rob_run.prediction.ewma import MIN_SPINS, mix_with_baseline
from rob_run.prediction.features import LAGS, lag_features, pocket_angles, training_rows

L2_GRID = (10.0, 100.0, 1000.0)


def _loss(
    flat: np.ndarray, x: np.ndarray, y: np.ndarray, offset: np.ndarray, l2: float
) -> tuple[float, np.ndarray]:
    weights = flat.reshape(len(offset), x.shape[1])
    logits = x @ weights.T + offset
    log_p = logits - logsumexp(logits, axis=1, keepdims=True)
    residual = np.exp(log_p)
    residual[np.arange(len(y)), y] -= 1.0
    loss = -log_p[np.arange(len(y)), y].sum() + 0.5 * l2 * (weights**2).sum()
    return float(loss), (residual.T @ x + l2 * weights).ravel()


def _with_intercept(x: np.ndarray) -> np.ndarray:
    return np.column_stack([np.ones(len(x)), x])


def fit_weights(x: np.ndarray, y: np.ndarray, baseline: np.ndarray, l2: float) -> np.ndarray:
    """Fit weights around the baseline: zero weights give exactly the baseline."""
    offset = np.log(np.maximum(baseline, 1e-12))
    design = _with_intercept(x)
    start = np.zeros(len(baseline) * design.shape[1])
    result = minimize(_loss, start, args=(design, y, offset, l2), jac=True, method="L-BFGS-B", options={"maxiter": 200})
    return result.x.reshape(len(baseline), design.shape[1])


def weighted_distribution(x: np.ndarray, weights: np.ndarray, baseline: np.ndarray) -> np.ndarray:
    """Return probabilities for feature rows."""
    logits = _with_intercept(np.atleast_2d(x)) @ weights.T + np.log(np.maximum(baseline, 1e-12))
    return np.exp(logits - logsumexp(logits, axis=1, keepdims=True))


def choose_and_fit(
    x: np.ndarray, y: np.ndarray, baseline: np.ndarray, grid: Sequence[float] = L2_GRID
) -> tuple[np.ndarray, float]:
    """Choose L2 on the last fifth of the rows after training on the rest, then fit all rows."""
    cut = int(len(y) * 0.8)
    scores = []
    for l2 in grid:
        p = weighted_distribution(x[cut:], fit_weights(x[:cut], y[:cut], baseline, l2), baseline)
        scores.append(float(np.log(p[np.arange(len(p)), y[cut:]]).mean()))
    best = grid[int(np.argmax(scores))]
    return fit_weights(x, y, baseline, best), best


class MultinomialLogistic(Predictor):
    """Predicts from the last three pockets of the current run.

    With `weights` the model is frozen (a trained artifact). Without, it refits itself on its own
    past every `refit_every` spins, which is what walk-forward tests use.
    """

    name = "logistic"
    version = "1"

    def __init__(
        self,
        wheel: WheelSpec,
        min_spins: int = MIN_SPINS,
        refit_every: int = 1000,
        artifact_sha256: str | None = None,
        weights: np.ndarray | None = None,
    ) -> None:
        super().__init__(wheel)
        if refit_every < 1:
            raise ValueError("refit_every must be positive.")
        size = (len(wheel.labels), 2 * LAGS + 1)
        if weights is not None and (np.shape(weights) != size or not np.all(np.isfinite(weights))):
            raise ValueError("Invalid logistic weights.")
        self.min_spins, self.refit_every = int(min_spins), int(refit_every)
        self.artifact_sha256 = artifact_sha256
        self.frozen = weights is not None
        self.weights = None if weights is None else np.array(weights, dtype=float)
        self.angles = pocket_angles(wheel)
        self.segments: list[list[int]] = [[]]
        self.recent: list[int] = []
        self.spins = 0

    @property
    def params(self) -> dict[str, Any]:
        return {
            "min_spins": self.min_spins,
            "refit_every": self.refit_every,
            "artifact_sha256": self.artifact_sha256,
        }

    def observe(self, index: int) -> None:
        self.recent = (self.recent + [index])[-LAGS:]
        self.spins += 1
        if self.frozen:
            return
        self.segments[-1].append(index)
        if self.spins >= self.min_spins and (self.spins - self.min_spins) % self.refit_every == 0:
            x, y = training_rows(self.segments, self.angles)
            self.weights = choose_and_fit(x, y, np.asarray(self.wheel.probabilities))[0]

    def boundary(self) -> None:
        self.recent = []
        if not self.frozen and self.segments[-1]:
            self.segments.append([])

    def distribution(self) -> np.ndarray:
        base = np.array(self.wheel.probabilities, dtype=float)
        x = lag_features(self.recent, self.angles)
        if x is None or self.weights is None or self.spins < self.min_spins:
            return base
        return mix_with_baseline(weighted_distribution(x, self.weights, base)[0], base)
