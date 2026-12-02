"""Evidence gate (decision R13). Anything short of every condition is "no edge"."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
import math

import numpy as np

from rob_run.evidence.effect import mean_interval
from rob_run.evidence.eprocess import e_bh, log_e_values
from rob_run.evidence.integrity import Integrity

NO_EDGE = "NO STATISTICALLY SUPPORTED EDGE"
EDGE = "STATISTICALLY SUPPORTED EDGE"
ALPHA = 0.01
MIN_GAIN = 0.002
MIN_EVALUATED = 2000
MIN_SESSIONS = 5
RECENT = 500


@dataclass(frozen=True, slots=True)
class PairEvidence:
    """Official, prospectively saved forecasts of one wheel and target.

    Gains are log(predicted / baseline) of each outcome, in order, with labels as corrected now
    (`gains`) and as first recorded (`original_gains`).
    """

    gains: np.ndarray
    original_gains: np.ndarray
    sessions: int
    self_reported: int
    integrity: Integrity
    eligible: bool = True  # False when the target has no valid e-value (overlapping sectors)


@dataclass(frozen=True, slots=True)
class Verdict:
    """Gate result for one wheel and target."""

    status: str
    timing: str
    evaluated: int
    sessions: int
    log_e: float
    mean_gain: float | None
    gain_interval: tuple[float, float] | None
    recent_gain: float | None
    failed: tuple[str, ...]

    @property
    def supported(self) -> bool:
        """Return whether every condition holds."""
        return self.status == EDGE


def _conditions(pair: PairEvidence, gains: np.ndarray) -> tuple[list[str], dict]:
    failed: list[str] = []
    n = len(gains)
    mean = float(gains.mean()) if n else None
    interval = None
    recent = float(gains[-RECENT:].mean()) if n else None
    if n < MIN_EVALUATED:
        failed.append(f"{n} evaluated predictions (need {MIN_EVALUATED})")
    if pair.sessions < MIN_SESSIONS:
        failed.append(f"{pair.sessions} sessions (need {MIN_SESSIONS})")
    if mean is None or mean < MIN_GAIN:
        failed.append(f"mean gain below {MIN_GAIN} nats per spin")
    if n:
        interval = mean_interval(gains)
        if interval[0] <= 0:
            failed.append("the 95% interval of the gain includes zero")
    if recent is None or recent <= 0:
        failed.append(f"no gain in the most recent {RECENT} predictions")
    return failed, {"mean_gain": mean, "gain_interval": interval, "recent_gain": recent}


def _log_e(gains: np.ndarray) -> float:
    return float(log_e_values(gains)[-1]) if len(gains) else 0.0


def judge(pairs: Mapping[str, PairEvidence]) -> dict[str, Verdict]:
    """Judge every registered wheel-target pair together."""
    verdicts = _judge_once(pairs, {k: p.gains for k, p in pairs.items()})
    uncorrected = _judge_once(pairs, {k: p.original_gains for k, p in pairs.items()})
    for key, verdict in verdicts.items():
        if verdict.supported and not uncorrected[key].supported:
            verdicts[key] = replace(
                verdict, status=NO_EDGE, failed=("the result depends on outcome corrections",)
            )
    return verdicts


def _judge_once(pairs: Mapping[str, PairEvidence], gains: Mapping[str, np.ndarray]) -> dict[str, Verdict]:
    log_e = {k: _log_e(gains[k]) for k, p in pairs.items() if p.eligible}
    significant = e_bh(log_e, ALPHA, family_size=len(pairs)) if pairs else set()
    result = {}
    for key, pair in pairs.items():
        failed, numbers = _conditions(pair, gains[key])
        if not pair.eligible:
            failed.insert(0, "overlapping sectors have no valid test against the baseline")
        elif key not in significant:
            failed.insert(0, f"corrected significance not reached (e-value {math.exp(min(log_e[key], 700)):.3g})")
        failed += pair.integrity.failures()
        result[key] = Verdict(
            status=NO_EDGE if failed else EDGE,
            timing="SELF_REPORTED" if pair.self_reported else "CAPTURE_VERIFIED",
            evaluated=len(gains[key]),
            sessions=pair.sessions,
            log_e=log_e.get(key, 0.0),
            failed=tuple(failed),
            **numbers,
        )
    return result
