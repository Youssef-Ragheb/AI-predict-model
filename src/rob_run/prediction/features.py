"""Sequence features from the last pockets of one unbroken run."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from rob_run.domain.wheels import WheelSpec

LAGS = 3


def pocket_angles(wheel: WheelSpec) -> np.ndarray:
    """Return the physical angle of every label (index = position in `wheel.labels`)."""
    positions = np.array([wheel.pocket_index(label) for label in wheel.labels], dtype=float)
    return 2.0 * np.pi * positions / len(wheel.labels)


def lag_features(recent: Sequence[int], angles: np.ndarray) -> np.ndarray | None:
    """Return sin/cos of the last three pockets, newest first, or None if the run is too short."""
    if len(recent) < LAGS:
        return None
    a = angles[[int(i) for i in recent[-1 : -LAGS - 1 : -1]]]
    return np.concatenate([np.sin(a), np.cos(a)])


def training_rows(segments: Sequence[Sequence[int]], angles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return features and following outcomes, in order, without crossing a segment."""
    xs: list[np.ndarray] = []
    ys: list[np.ndarray] = []
    for segment in segments:
        s = np.asarray(segment, dtype=np.int64)
        if len(s) <= LAGS:
            continue
        lags = [angles[s[LAGS - k : len(s) - k]] for k in range(1, LAGS + 1)]
        xs.append(np.column_stack([np.sin(a) for a in lags] + [np.cos(a) for a in lags]))
        ys.append(s[LAGS:])
    if not xs:
        return np.empty((0, 2 * LAGS)), np.empty(0, dtype=np.int64)
    return np.concatenate(xs), np.concatenate(ys)
