"""Predictor contract. Predictors receive outcomes in order and never a database handle."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np

from rob_run.domain.wheels import WheelSpec


class Predictor(ABC):
    """Online predictor over pocket labels (index = position in `wheel.labels`)."""

    name: str
    version: str

    def __init__(self, wheel: WheelSpec) -> None:
        self.wheel = wheel
        self.index = {label: i for i, label in enumerate(wheel.labels)}

    @property
    @abstractmethod
    def params(self) -> dict[str, Any]:
        """Parameters that define this model version."""

    @abstractmethod
    def observe(self, index: int) -> None:
        """Learn one outcome."""

    @abstractmethod
    def distribution(self) -> np.ndarray:
        """Return P(next outcome) for every label."""

    def boundary(self) -> None:
        """Note that the sequence is broken (missed spin, gap or new session)."""

    def learn(self, label: str, resolution_id: int) -> None:
        """Learn one outcome by label (used when following the ledger)."""
        self.observe(self.index[label])

    def state(self) -> dict[str, Any] | None:
        """Return a JSON-safe state for a checkpoint, or None if the model must be rebuilt."""
        return None

    def restore(self, state: dict[str, Any]) -> None:
        """Restore a state returned by `state`."""
        raise NotImplementedError

    def observe_many(self, indices: Sequence[int] | np.ndarray) -> None:
        """Learn consecutive outcomes."""
        for i in indices:
            self.observe(int(i))

    def fit(self, segments: Iterable[Sequence[str]]) -> Predictor:
        """Learn unbroken segments in order, with a boundary after each."""
        for segment in segments:
            self.observe_many([self.index[label] for label in segment])
            self.boundary()
        return self
