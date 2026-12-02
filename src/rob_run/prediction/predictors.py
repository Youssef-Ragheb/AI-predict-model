"""Uniform baseline and Dirichlet shrinkage predictors."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.calibration import TemperatureCalibrated
from rob_run.prediction.contracts import Predictor
from rob_run.prediction.ewma import Ewma
from rob_run.prediction.logistic import MultinomialLogistic

DEFAULT_CONCENTRATION = 1850.0  # decision R10


class UniformBaseline(Predictor):
    """The wheel's theoretical prior; it never learns."""

    name = "uniform_baseline"
    version = "1"

    @property
    def params(self) -> dict[str, Any]:
        return {}

    def observe(self, index: int) -> None:
        """Ignore the outcome."""

    def state(self) -> dict[str, Any]:
        return {}

    def restore(self, state: dict[str, Any]) -> None:
        """Nothing to restore."""

    def distribution(self) -> np.ndarray:
        return np.array(self.wheel.probabilities, dtype=float)


class DirichletShrinkage(Predictor):
    """Posterior mean of a Dirichlet prior centred on the wheel baseline."""

    name = "dirichlet_shrinkage"
    version = "1"

    def __init__(self, wheel: WheelSpec, concentration: float = DEFAULT_CONCENTRATION) -> None:
        super().__init__(wheel)
        if not np.isfinite(concentration) or concentration <= 0:
            raise ValueError("concentration must be finite and positive.")
        self.concentration = float(concentration)
        self.counts = np.zeros(len(wheel.labels), dtype=np.int64)

    @property
    def params(self) -> dict[str, Any]:
        return {"concentration": self.concentration}

    def observe(self, index: int) -> None:
        self.counts[index] += 1

    def observe_many(self, indices: Sequence[int] | np.ndarray) -> None:
        self.counts += np.bincount(
            np.asarray(indices, dtype=np.int64), minlength=len(self.counts)
        )

    def state(self) -> dict[str, Any]:
        return {"counts": self.counts.tolist()}

    def restore(self, state: dict[str, Any]) -> None:
        counts = np.array(state["counts"], dtype=np.int64)
        if counts.shape != self.counts.shape or np.any(counts < 0):
            raise ValueError("Invalid Dirichlet state.")
        self.counts = counts

    def distribution(self) -> np.ndarray:
        alpha = self.concentration * self.wheel.probabilities + self.counts
        return alpha / alpha.sum()


PREDICTORS: dict[str, type[Predictor]] = {
    c.name: c
    for c in (UniformBaseline, DirichletShrinkage, Ewma, MultinomialLogistic, TemperatureCalibrated)
}


def build_inner(name: str, params: dict[str, Any], wheel: WheelSpec) -> Predictor:
    """Build the current version of a predictor by name."""
    cls = PREDICTORS.get(name)
    if cls is None:
        raise LookupError(f"Unknown model '{name}'.")
    return cls(wheel, **params)


def build_predictor(name: str, version: str, params: dict[str, Any], wheel: WheelSpec) -> Predictor:
    """Rebuild a predictor from its stored version (trained weights are added by the registry)."""
    cls = PREDICTORS.get(name)
    if cls is None or cls.version != version:
        raise LookupError(f"Unknown model '{name}' version '{version}'.")
    return cls(wheel, **params)
