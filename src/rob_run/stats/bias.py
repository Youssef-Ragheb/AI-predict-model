"""Fairness and selection-aware bias analyses for roulette spin counts.

Adapted from Roulette-Analytics-Lab:
  https://github.com/Theoneee001/Roulette-Analytics-Lab
  Commit: 288497a426f43fa4d114d55c9350be481e287c73
  Copyright (c) 2026 Jialiang Gong — MIT License.
"""

from __future__ import annotations

from dataclasses import dataclass
from numbers import Integral, Real

import numpy as np
from numpy.typing import ArrayLike, NDArray
import scipy.stats

from rob_run.domain.wheels import WheelSpec


@dataclass(frozen=True, slots=True)
class FairnessResult:
    """Pearson chi-square goodness-of-fit result under the configured wheel prior."""

    statistic: float
    p_value: float
    degrees_of_freedom: int
    expected_counts: tuple[float, ...]
    pearson_residuals: tuple[float, ...]
    cramers_v: float
    asymptotic_valid: bool
    warning: str | None


@dataclass(frozen=True, slots=True)
class MaxCountResult:
    """Post-selection-aware test of the largest observed pocket count."""

    observed_max: int
    naive_p_value: float
    bonferroni_p_value: float
    familywise_p_value: float
    simulations: int


@dataclass(frozen=True, slots=True)
class PosteriorEstimate:
    """Marginal summaries from a symmetric Dirichlet posterior."""

    posterior_means: tuple[float, ...]
    lower_bounds: tuple[float, ...]
    upper_bounds: tuple[float, ...]
    prior_strength: float
    level: float


def _validated_wheel(wheel: WheelSpec) -> WheelSpec:
    if not isinstance(wheel, WheelSpec):
        raise TypeError("wheel must be a WheelSpec.")
    return wheel


def _validated_counts(counts: ArrayLike, pocket_count: int | None = None) -> NDArray[np.int64]:
    values = np.asarray(counts)
    if values.ndim != 1:
        raise ValueError("Counts must be a one-dimensional integer array.")
    if pocket_count is not None and values.shape != (pocket_count,):
        raise ValueError(f"Expected counts for exactly {pocket_count} pockets.")
    if values.size == 0 or not np.issubdtype(values.dtype, np.integer) or np.any(values < 0):
        raise ValueError("Counts must be a non-empty array of non-negative integers.")
    if values.sum(dtype=np.int64) <= 0:
        raise ValueError("Counts must have a positive total.")
    return values.astype(np.int64, copy=False)


def _validated_simulations(simulations: int) -> int:
    if isinstance(simulations, bool) or not isinstance(simulations, Integral) or simulations <= 0:
        raise ValueError("simulations must be a positive integer.")
    return int(simulations)


def _validated_rng(rng: np.random.Generator) -> np.random.Generator:
    if not isinstance(rng, np.random.Generator):
        raise TypeError("rng must be a numpy.random.Generator.")
    return rng


def _active_support_mask(values: NDArray[np.int64], wheel: WheelSpec) -> NDArray[np.bool_]:
    """Validate zero-probability categories and return mask of positive-probability pockets."""
    support_mask = wheel.probabilities > 0.0
    if np.any(values[~support_mask] > 0):
        bad_labels = [lbl for lbl, count, ok in zip(wheel.labels, values, support_mask) if not ok and count > 0]
        raise ValueError(
            f"Observed positive counts in zero-probability pocket(s): {bad_labels}"
        )
    return support_mask


def chi_square_fairness(counts: ArrayLike, wheel: WheelSpec) -> FairnessResult:
    """Test whether pocket counts fit the configured wheel probability baseline."""
    wheel = _validated_wheel(wheel)
    values = _validated_counts(counts, len(wheel.labels))
    support_mask = _active_support_mask(values, wheel)
    support_count = int(np.count_nonzero(support_mask))
    total = int(values.sum())
    expected = total * wheel.probabilities

    if support_count < 2:
        return FairnessResult(
            statistic=0.0,
            p_value=1.0,
            degrees_of_freedom=0,
            expected_counts=tuple(float(v) for v in expected),
            pearson_residuals=tuple(0.0 for _ in wheel.labels),
            cramers_v=0.0,
            asymptotic_valid=False,
            warning="Fewer than two positive-probability pockets; chi-square test is degenerate.",
        )

    active_values = values[support_mask]
    active_expected = expected[support_mask]
    chi_square = scipy.stats.chisquare(active_values, active_expected)
    residuals = np.zeros(len(wheel.labels), dtype=float)
    residuals[support_mask] = (active_values - active_expected) / np.sqrt(active_expected)
    dof = support_count - 1
    asymptotic_valid = bool(np.all(active_expected >= 5.0))
    warning = (
        None
        if asymptotic_valid
        else "Expected counts below five in positive-probability pockets make the asymptotic chi-square p-value unreliable; use the Monte Carlo global p-value."
    )
    return FairnessResult(
        statistic=float(chi_square.statistic),
        p_value=float(chi_square.pvalue),
        degrees_of_freedom=dof,
        expected_counts=tuple(float(v) for v in expected),
        pearson_residuals=tuple(float(v) for v in residuals),
        cramers_v=float(np.sqrt(chi_square.statistic / (total * dof))),
        asymptotic_valid=asymptotic_valid,
        warning=warning,
    )


def monte_carlo_global_pvalue(
    counts: ArrayLike,
    wheel: WheelSpec,
    simulations: int,
    rng: np.random.Generator,
) -> float:
    """Estimate the global chi-square p-value via Monte Carlo with add-one correction."""
    wheel = _validated_wheel(wheel)
    values = _validated_counts(counts, len(wheel.labels))
    support_mask = _active_support_mask(values, wheel)
    simulations = _validated_simulations(simulations)
    rng = _validated_rng(rng)
    if int(np.count_nonzero(support_mask)) < 2:
        return 1.0
    total = int(values.sum())
    active_values = values[support_mask]
    active_expected = total * wheel.probabilities[support_mask]
    observed_statistic = float(np.sum((active_values - active_expected) ** 2 / active_expected))
    samples = rng.multinomial(total, wheel.probabilities, size=simulations)[:, support_mask]
    simulated_statistics = np.sum((samples - active_expected) ** 2 / active_expected, axis=1)
    # Equal statistics can differ by rounding when summed in a different pocket order;
    # without a tolerance those ties are dropped and the p-value is biased low.
    tie_floor = observed_statistic - 1e-9 * max(1.0, observed_statistic)
    return float((1 + np.count_nonzero(simulated_statistics >= tie_floor)) / (simulations + 1))


def max_count_test(
    counts: ArrayLike,
    wheel: WheelSpec,
    simulations: int,
    rng: np.random.Generator,
) -> MaxCountResult:
    """Correct a hottest-pocket test for selecting that pocket after observing data."""
    wheel = _validated_wheel(wheel)
    values = _validated_counts(counts, len(wheel.labels))
    _ = _active_support_mask(values, wheel)
    simulations = _validated_simulations(simulations)
    rng = _validated_rng(rng)
    total = int(values.sum())
    observed_max = int(values.max())
    max_idx = int(np.argmax(values))
    naive_p_value = float(scipy.stats.binom.sf(observed_max - 1, total, float(wheel.probabilities[max_idx])))
    # Valid union-bound (Bonferroni) for both uniform and non-uniform wheels:
    # sum_{i=1..K} P(X_i >= observed_max | p_i)
    union_bound_p = float(
        min(
            1.0,
            np.sum(scipy.stats.binom.sf(observed_max - 1, total, wheel.probabilities)),
        )
    )
    simulated_maxima = rng.multinomial(total, wheel.probabilities, size=simulations).max(axis=1)
    familywise_p_value = float((1 + np.count_nonzero(simulated_maxima >= observed_max)) / (simulations + 1))
    return MaxCountResult(
        observed_max=observed_max,
        naive_p_value=naive_p_value,
        bonferroni_p_value=union_bound_p,
        familywise_p_value=familywise_p_value,
        simulations=simulations,
    )


def dirichlet_posterior(counts: ArrayLike, prior_strength: float, level: float) -> PosteriorEstimate:
    """Return marginal Beta credible intervals for a symmetric Dirichlet posterior."""
    values = _validated_counts(counts)
    if isinstance(prior_strength, bool) or not isinstance(prior_strength, Real) or prior_strength <= 0:
        raise ValueError("prior_strength must be a finite positive number.")
    if isinstance(level, bool) or not isinstance(level, Real) or not 0.0 < float(level) < 1.0:
        raise ValueError("level must be strictly between 0 and 1.")
    prior_strength = float(prior_strength)
    level = float(level)

    posterior_params = values.astype(float) + prior_strength
    total_conc = float(posterior_params.sum())
    posterior_means = posterior_params / total_conc
    if values.size == 1:
        lower_bounds = np.ones(1, dtype=float)
        upper_bounds = np.ones(1, dtype=float)
    else:
        lower_bounds, upper_bounds = scipy.stats.beta.interval(
            level, posterior_params, total_conc - posterior_params
        )
    return PosteriorEstimate(
        posterior_means=tuple(float(v) for v in posterior_means),
        lower_bounds=tuple(float(v) for v in lower_bounds),
        upper_bounds=tuple(float(v) for v in upper_bounds),
        prior_strength=prior_strength,
        level=level,
    )


def simulate_spin_counts(wheel: WheelSpec, spins: int, rng: np.random.Generator) -> NDArray[np.int64]:
    """Simulate one spin-count vector from ``wheel`` with an explicit generator."""
    wheel = _validated_wheel(wheel)
    if isinstance(spins, bool) or not isinstance(spins, Integral) or spins <= 0:
        raise ValueError("spins must be a positive integer.")
    rng = _validated_rng(rng)
    return rng.multinomial(int(spins), wheel.probabilities).astype(np.int64, copy=False)
