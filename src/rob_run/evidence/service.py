"""Reads the live ledger and judges it with the evidence gate."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.evidence.gate import NO_EDGE, PairEvidence, Verdict, judge
from rob_run.evidence.integrity import Integrity
from rob_run.sessions.observations import OPEN_SQL
from rob_run.storage.orm import EvidenceSnapshotRow
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

TARGETS = ("NUMBER_DISTRIBUTION", "ODD_EVEN", "WHEEL_SECTOR")

_EVALUATIONS = text(
    """
    SELECT ps.wheel_identity_id, p.target_type, ps.session_id, ps.timing,
           e.baseline_log_loss - e.log_loss,
           COALESCE((SELECT r.baseline_log_loss - r.log_loss FROM evaluation_revisions r
                     WHERE r.evaluation_id = e.id ORDER BY r.id DESC LIMIT 1),
                    e.baseline_log_loss - e.log_loss),
           json_type(e.details_json, '$.actual')
    FROM evaluations e
    JOIN predictions p ON p.id = e.prediction_id
    JOIN prediction_sets ps ON ps.id = p.prediction_set_id
    JOIN spin_outcomes o ON o.id = e.actual_outcome_id
    WHERE ps.role = 'OFFICIAL' AND o.source NOT IN ('synthetic_test', 'imported_historical')
    ORDER BY e.id
    """
)

_SLOTS = text(
    """
    SELECT s.wheel_identity_id, COUNT(*), SUM(r.kind IN ('MISSED', 'GAP')), SUM(r.id IS NULL)
    FROM spin_slots sl
    JOIN sessions s ON s.id = sl.session_id
    LEFT JOIN slot_resolutions r ON r.slot_id = sl.id
    LEFT JOIN spin_outcomes o ON o.id = r.outcome_id
    WHERE COALESCE(o.source, '') NOT IN ('synthetic_test', 'imported_historical')
    GROUP BY s.wheel_identity_id
    """
)

_OPEN_OBSERVATIONS = text(
    "SELECT s.wheel_identity_id, COUNT(*) FROM raw_observations o JOIN sessions s ON s.id = o.session_id "
    f"WHERE {OPEN_SQL} GROUP BY s.wheel_identity_id"
)

_REGISTERED = text(
    "SELECT DISTINCT ps.wheel_identity_id, p.target_type FROM prediction_sets ps "
    "JOIN predictions p ON p.prediction_set_id = ps.id WHERE ps.role = 'OFFICIAL'"
)


@dataclass
class _Pair:
    current: list[float] = field(default_factory=list)
    original: list[float] = field(default_factory=list)
    sessions: set[int] = field(default_factory=set)
    self_reported: int = 0
    eligible: bool = True


def key_for(wheel_identity_id: int, target: str) -> str:
    """Return the name of a wheel-target pair."""
    return f"{wheel_identity_id}:{target}"


class EvidenceService:
    """Evaluates official forecasts. Backtests and shadow forecasts are never read here."""

    def __init__(self, session_factory: sessionmaker[OrmSession]) -> None:
        self._factory = session_factory

    def verdicts(self, drift_alarms: frozenset[int] = frozenset()) -> dict[str, Verdict]:
        """Judge every wheel-target pair that has ever had an official prediction."""
        with SqlAlchemyUnitOfWork(self._factory, read_only=True) as uow:
            db = uow.db
            pairs: dict[tuple[int, str], _Pair] = {
                (wheel, target): _Pair() for wheel, target in db.execute(_REGISTERED)
            }
            for wheel, target, session, timing, original, current, kind in db.execute(_EVALUATIONS):
                pair = pairs[(wheel, target)]
                pair.current.append(current)
                pair.original.append(original)
                pair.sessions.add(session)
                pair.self_reported += timing == "SELF_REPORTED"
                if kind == "array":  # overlapping sectors are scored as separate memberships
                    pair.eligible = False
            waiting = {wheel: count for wheel, count in db.execute(_OPEN_OBSERVATIONS)}
            integrity = {
                wheel: Integrity(slots, missed or 0, (open_ or 0) + waiting.pop(wheel, 0), wheel in drift_alarms)
                for wheel, slots, missed, open_ in db.execute(_SLOTS)
            }
            integrity.update({wheel: Integrity(0, 0, count, wheel in drift_alarms) for wheel, count in waiting.items()})
        return judge(
            {
                key_for(wheel, target): PairEvidence(
                    gains=np.array(p.current),
                    original_gains=np.array(p.original),
                    sessions=len(p.sessions),
                    self_reported=p.self_reported,
                    integrity=integrity.get(wheel, Integrity(0, 0, 0, wheel in drift_alarms)),
                    eligible=p.eligible,
                )
                for (wheel, target), p in pairs.items()
            }
        )

    def verdict_text(self, wheel_identity_id: int, drift_alarms: frozenset[int] = frozenset()) -> str:
        """Return the status line for a wheel: the edge text only if some target passes."""
        verdicts = self.verdicts(drift_alarms)
        for target in TARGETS:
            verdict = verdicts.get(key_for(wheel_identity_id, target))
            if verdict is not None and verdict.supported:
                return f"{verdict.status} ({target}, {verdict.timing})"
        return NO_EDGE

    def snapshot(self, drift_alarms: frozenset[int] = frozenset()) -> dict[str, Verdict]:
        """Judge and append the result to the ledger, so verdict changes can be audited."""
        verdicts = self.verdicts(drift_alarms)
        with SqlAlchemyUnitOfWork(self._factory) as uow:
            for key, v in verdicts.items():
                wheel, target = key.split(":", 1)
                uow.db.add(
                    EvidenceSnapshotRow(
                        wheel_identity_id=int(wheel),
                        target_type=target,
                        status=v.status,
                        timing=v.timing,
                        evaluated=v.evaluated,
                        log_e=v.log_e,
                        mean_gain=v.mean_gain,
                        details_json={
                            "failed": list(v.failed),
                            "interval": v.gain_interval,
                            "recent_gain": v.recent_gain,
                            "sessions": v.sessions,
                        },
                    )
                )
            uow.commit()
        return verdicts
