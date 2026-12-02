"""Uniform baseline and Dirichlet shrinkage predictors."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.contracts import Predictor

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

    def distribution(self) -> np.ndarray:
        alpha = self.concentration * self.wheel.probabilities + self.counts
        return alpha / alpha.sum()


PREDICTORS: dict[str, type[Predictor]] = {c.name: c for c in (UniformBaseline, DirichletShrinkage)}


def build_predictor(name: str, version: str, params: dict[str, Any], wheel: WheelSpec) -> Predictor:
    """Rebuild a predictor from its stored version."""
    cls = PREDICTORS.get(name)
    if cls is None or cls.version != version:
        raise LookupError(f"Unknown model '{name}' version '{version}'.")
    return cls(wheel, **params)
