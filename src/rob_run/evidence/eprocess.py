"""E-process against the baseline and e-BH across wheel-target pairs."""

from __future__ import annotations

from collections.abc import Mapping
import math

import numpy as np


def log_e_values(gains: np.ndarray) -> np.ndarray:
    """Return the running log e-value: the cumulative sum of log(predicted / baseline).

    Under the baseline each factor has conditional mean 1, so the product is a test martingale and
    stays valid however often it is looked at (Ville's inequality).
    """
    return np.cumsum(np.asarray(gains, dtype=float))


def e_bh(log_e: Mapping[str, float], alpha: float, family_size: int | None = None) -> set[str]:
    """Return the pairs rejected by e-BH at level alpha; valid under any dependence."""
    family = len(log_e) if family_size is None else family_size
    if family < len(log_e):
        raise ValueError("family_size must cover every tested pair.")
    ranked = sorted(log_e, key=lambda key: log_e[key], reverse=True)
    rejected = 0
    for k, key in enumerate(ranked, start=1):
        if log_e[key] >= math.log(family / (alpha * k)):
            rejected = k
    return set(ranked[:rejected])
