"""Vectorised Dirichlet forecasts plus the complete evidence gate (shared by tests and reports)."""

from __future__ import annotations

import math

import numpy as np

from rob_run.backtesting.report import target_matrices
from rob_run.domain.wheels import GameRuleConfig
from rob_run.evidence.gate import ALPHA, PairEvidence, judge
from rob_run.evidence.integrity import Integrity
from rob_run.prediction.predictors import DEFAULT_CONCENTRATION

CONFIG = GameRuleConfig.default_european()
MATRICES = target_matrices(CONFIG)
BASE = np.full(37, 1 / 37)
NAMES = tuple(MATRICES)


def gain_paths(spins: np.ndarray, concentration: float = DEFAULT_CONCENTRATION) -> np.ndarray:
    """Return gains[target, run, spin] of one-step-ahead Dirichlet forecasts."""
    runs, n = spins.shape
    counts = np.zeros((runs, 37))
    rows = np.arange(runs)
    gains = np.empty((len(NAMES), runs, n), dtype=np.float32)
    class_of = [MATRICES[t][1].argmax(axis=1) for t in NAMES]
    for i in range(n):
        x = spins[:, i]
        alpha = concentration * BASE + counts
        total = concentration + i
        for t, name in enumerate(NAMES):
            matrix = MATRICES[name][1]
            members = matrix[:, class_of[t][x]].T  # pockets in the class that happened
            gains[t, :, i] = np.log((alpha * members).sum(axis=1) / total / (members @ BASE))
        counts[rows, x] += 1
    return gains


def first_pass(gains: np.ndarray, *, step: int = 250, sessions: int = 20, integrity: Integrity | None = None) -> dict:
    """Run the full gate on one run at every checkpoint; return the first pass point or None."""
    integrity = integrity or Integrity(10_000, 0, 0)
    n = gains.shape[1]
    log_e = np.cumsum(gains, axis=1, dtype=float)
    threshold = math.log(1 / ALPHA)  # e-BH can never reject below log(1/alpha)
    for at in range(step, n + 1, step):
        if log_e[:, at - 1].max() < threshold:
            continue
        pairs = {
            name: PairEvidence(gains[t, :at], gains[t, :at], sessions, 0, integrity) for t, name in enumerate(NAMES)
        }
        passed = [name for name, v in judge(pairs).items() if v.supported]
        if passed:
            return {"at": at, "targets": passed}
    return {"at": None, "targets": []}
