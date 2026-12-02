"""One-parameter temperature calibration fitted on earlier out-of-sample forecasts only."""

from __future__ import annotations

from collections import deque
from typing import Any

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import logsumexp

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.contracts import Predictor

MIN_FORECASTS = 3000
KEEP = 5000
REFIT_EVERY = 500


def apply_temperature(log_ratio: np.ndarray, baseline: np.ndarray, strength: float) -> np.ndarray:
    """Scale the log ratio to the baseline: 0 gives the baseline, 1 the model unchanged."""
    logits = np.log(np.maximum(baseline, 1e-12)) + strength * log_ratio
    return np.exp(logits - logsumexp(logits, axis=-1, keepdims=True))


def fit_strength(log_ratios: np.ndarray, actual: np.ndarray, baseline: np.ndarray) -> float:
    """Return the inverse temperature in [0, 3] with the lowest log loss."""
    log_base = np.log(np.maximum(baseline, 1e-12))
    rows = np.arange(len(actual))

    def loss(strength: float) -> float:
        logits = log_base + strength * log_ratios
        return float(-(logits[rows, actual] - logsumexp(logits, axis=1)).mean())

    if not np.any(log_ratios):
        return 1.0  # the model has always equalled the baseline
    return float(minimize_scalar(loss, bounds=(0.0, 3.0), method="bounded", options={"xatol": 1e-4}).x)


class TemperatureCalibrated(Predictor):
    """Wraps another predictor and rescales its departure from the baseline."""

    name = "temperature_calibrated"
    version = "1"

    def __init__(
        self,
        wheel: WheelSpec,
        inner: str = "ewma",
        inner_params: dict[str, Any] | None = None,
        min_forecasts: int = MIN_FORECASTS,
        fixed_strength: float | None = None,
    ) -> None:
        super().__init__(wheel)
        if fixed_strength is not None and not 0.0 <= fixed_strength <= 3.0:
            raise ValueError("fixed_strength must lie in [0, 3].")
        from rob_run.prediction.predictors import build_inner  # predictors registers this class

        self.inner_name = inner
        self.inner = build_inner(inner, inner_params or {}, wheel)
        self.min_forecasts = int(min_forecasts)
        self.base = np.array(wheel.probabilities, dtype=float)
        self.ratios: deque[np.ndarray] = deque(maxlen=KEEP)
        self.actual: deque[int] = deque(maxlen=KEEP)
        self.forecasts = 0
        self.fixed = fixed_strength is not None
        self.strength = 1.0 if fixed_strength is None else float(fixed_strength)

    @property
    def params(self) -> dict[str, Any]:
        return {
            "inner": self.inner_name,
            "inner_params": self.inner.params,
            "min_forecasts": self.min_forecasts,
            "fixed_strength": self.strength if self.fixed else None,
        }

    def _log_ratio(self) -> np.ndarray:
        return np.log(np.maximum(self.inner.distribution(), 1e-12)) - np.log(np.maximum(self.base, 1e-12))

    def observe(self, index: int) -> None:
        if self.fixed:
            self.forecasts += 1
            self.inner.observe(index)
            return
        # the forecast is taken before the inner model learns the outcome
        self.ratios.append(self._log_ratio())
        self.actual.append(index)
        self.forecasts += 1
        self.inner.observe(index)
        if self.forecasts >= self.min_forecasts and (self.forecasts - self.min_forecasts) % REFIT_EVERY == 0:
            self.strength = fit_strength(np.array(self.ratios), np.array(self.actual), self.base)

    def boundary(self) -> None:
        self.inner.boundary()

    def distribution(self) -> np.ndarray:
        if self.forecasts < self.min_forecasts:
            return np.asarray(self.inner.distribution(), dtype=float)
        return apply_temperature(self._log_ratio(), self.base, self.strength)
