"""Effect size with a moving-block bootstrap interval."""

from __future__ import annotations

import numpy as np

BLOCK = 50
RESAMPLES = 2000


def block_bootstrap_means(
    values: np.ndarray, *, block: int = BLOCK, resamples: int = RESAMPLES, seed: int = 0
) -> np.ndarray:
    """Return bootstrap means of a series, resampled in circular blocks to keep short dependence."""
    values = np.asarray(values, dtype=float)
    n = len(values)
    if n == 0:
        raise ValueError("At least one value is required.")
    block = min(block, n)
    count = -(-n // block)
    # Block sums from prefix sums of the circular series: exact for full blocks, cheap for long series.
    prefix = np.concatenate([[0.0], np.cumsum(np.concatenate([values, values[:block]]))])
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(resamples, count))
    sums = prefix[starts + block] - prefix[starts]
    last = n - block * (count - 1)  # the final block is cut so that every resample has n values
    sums[:, -1] = prefix[starts[:, -1] + last] - prefix[starts[:, -1]]
    return sums.sum(axis=1) / n


def mean_interval(values: np.ndarray, level: float = 0.95, **kwargs: int) -> tuple[float, float]:
    """Return a two-sided percentile bootstrap interval for the mean."""
    means = block_bootstrap_means(values, **kwargs)
    tail = (1.0 - level) / 2.0
    low, high = np.quantile(means, [tail, 1.0 - tail])
    return float(low), float(high)
