"""Exponentially weighted counts with the same baseline-centred prior (decision R11)."""

from __future__ import annotations

from typing import Any

import numpy as np

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.contracts import Predictor

BASELINE_MIX = 0.01
MIN_SPINS = 2000


def mix_with_baseline(p: np.ndarray, baseline: np.ndarray, share: float = BASELINE_MIX) -> np.ndarray:
    """Mix in some baseline so that no possible outcome gets probability zero."""
    return (1.0 - share) * p + share * baseline


class Ewma(Predictor):
    """Recent spins count more: each spin's weight halves every `half_life` spins."""

    name = "ewma"
    version = "1"

    def __init__(
        self,
        wheel: WheelSpec,
        half_life: float = 200.0,
        concentration: float = 1850.0,
        min_spins: int = MIN_SPINS,
    ) -> None:
        super().__init__(wheel)
        if not (np.isfinite(half_life) and half_life > 0 and np.isfinite(concentration) and concentration > 0):
            raise ValueError("half_life and concentration must be finite and positive.")
        self.half_life = float(half_life)
        self.concentration = float(concentration)
        self.min_spins = int(min_spins)
        self.decay = 0.5 ** (1.0 / self.half_life)
        self.counts = np.zeros(len(wheel.labels))
        self.spins = 0

    @property
    def params(self) -> dict[str, Any]:
        return {"half_life": self.half_life, "concentration": self.concentration, "min_spins": self.min_spins}

    def observe(self, index: int) -> None:
        self.counts *= self.decay
        self.counts[index] += 1.0
        self.spins += 1

    def state(self) -> dict[str, Any]:
        return {"counts": self.counts.tolist(), "spins": self.spins}

    def restore(self, state: dict[str, Any]) -> None:
        counts = np.array(state["counts"], dtype=float)
        if counts.shape != self.counts.shape or not np.all(np.isfinite(counts)) or np.any(counts < 0):
            raise ValueError("Invalid EWMA state.")
        self.counts, self.spins = counts, int(state["spins"])

    def distribution(self) -> np.ndarray:
        base = np.asarray(self.wheel.probabilities)
        if self.spins < self.min_spins:
            return base.copy()
        alpha = self.concentration * base + self.counts
        return mix_with_baseline(alpha / alpha.sum(), base)
