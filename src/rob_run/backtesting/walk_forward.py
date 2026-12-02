"""Walk-forward evaluation: every forecast is made before its outcome is learned."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from rob_run.domain.wheels import WheelSpec
from rob_run.prediction.contracts import Predictor

PredictorFactory = Callable[[WheelSpec], Predictor]


class Cancelled(RuntimeError):
    """Raised when the user cancels a long calculation."""


@dataclass(frozen=True, slots=True)
class WalkForwardResult:
    """Out-of-sample forecasts, one row per scored spin, and the label index that followed."""

    probabilities: np.ndarray
    actual: np.ndarray
    segment: np.ndarray


def walk_forward(
    segments: Sequence[Sequence[int] | np.ndarray],
    wheel: WheelSpec,
    factory: PredictorFactory,
    *,
    warmup: int = 0,
    window: int | None = None,
    refit_every: int = 1,
    should_cancel: Callable[[], bool] | None = None,
) -> WalkForwardResult:
    """Forecast each spin from earlier ones only.

    `window=None` expands; otherwise the model is refitted every `refit_every` spins on the last
    `window` spins. Segments are unbroken runs; a boundary is announced between them.
    """
    if warmup < 0 or refit_every < 1 or (window is not None and window < 1):
        raise ValueError("warmup, window and refit_every must be valid sizes.")
    predictor = factory(wheel)
    past: list[tuple[int, int]] = []  # (segment, index); only needed for sliding windows
    forecasts: list[np.ndarray] = []
    actual: list[int] = []
    segment_of: list[int] = []
    seen = since_fit = 0
    for number, segment in enumerate(segments):
        for value in segment:
            index = int(value)
            if should_cancel is not None and seen % 64 == 0 and should_cancel():
                raise Cancelled("Backtest cancelled.")
            if window is not None and since_fit >= refit_every:
                predictor = _refit(past[-window:], number, wheel, factory)
                since_fit = 0
            if seen >= warmup:
                forecasts.append(np.array(predictor.distribution(), dtype=float))
                actual.append(index)
                segment_of.append(number)
            predictor.observe(index)
            if window is not None:
                past.append((number, index))
                since_fit += 1
            seen += 1
        predictor.boundary()
    size = len(wheel.labels)
    return WalkForwardResult(
        probabilities=np.array(forecasts).reshape(-1, size),
        actual=np.array(actual, dtype=np.int64),
        segment=np.array(segment_of, dtype=np.int64),
    )


def _refit(
    recent: list[tuple[int, int]], current_segment: int, wheel: WheelSpec, factory: PredictorFactory
) -> Predictor:
    predictor = factory(wheel)
    previous: int | None = None
    for number, index in recent:
        if previous is not None and number != previous:
            predictor.boundary()
        predictor.observe(index)
        previous = number
    if previous is not None and previous != current_segment:
        predictor.boundary()
    return predictor
