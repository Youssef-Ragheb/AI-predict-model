"""Seeded wheel simulators. Their output is synthetic and never enters the live ledger."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

import numpy as np

from rob_run.domain.wheels import WheelSpec


def fair_probabilities(wheel: WheelSpec) -> np.ndarray:
    """Return the wheel's own baseline."""
    return np.array(wheel.probabilities, dtype=float)


def biased_probabilities(wheel: WheelSpec, factors: Mapping[str, float]) -> np.ndarray:
    """Multiply the probability of some pockets and take the difference evenly from the others."""
    unknown = set(factors) - set(wheel.labels)
    if unknown:
        raise ValueError(f"Unknown pocket labels: {sorted(unknown)}")
    p = np.array(wheel.probabilities, dtype=float)
    chosen = np.array([label in factors for label in wheel.labels])
    p[chosen] *= [factors[label] for label in wheel.labels if label in factors]
    rest = 1.0 - p[chosen].sum()
    if np.any(p[chosen] < 0) or rest < 0 or not np.any(~chosen):
        raise ValueError("Bias factors do not leave a valid distribution.")
    p[~chosen] *= rest / p[~chosen].sum()
    return p


def sector_probabilities(wheel: WheelSpec, sector: Iterable[str], factor: float) -> np.ndarray:
    """Multiply the probability of every pocket in a sector by one factor."""
    return biased_probabilities(wheel, {label: factor for label in sector})


def simulate(probabilities: np.ndarray, spins: int, rng: np.random.Generator) -> np.ndarray:
    """Return label indices of independent spins."""
    if spins < 0:
        raise ValueError("spins must not be negative.")
    return rng.choice(len(probabilities), size=spins, p=probabilities)


def simulate_changing(
    before: np.ndarray, after: np.ndarray, spins: int, change_at: int, rng: np.random.Generator
) -> np.ndarray:
    """Return spins whose distribution changes once."""
    if not 0 <= change_at <= spins:
        raise ValueError("change_at must lie inside the simulation.")
    return np.concatenate([simulate(before, change_at, rng), simulate(after, spins - change_at, rng)])
