"""Summaries of sessions, forecasts and models, read from the ledger."""

from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.models import SpinOutcome
from rob_run.domain.wheels import classify_parity
from rob_run.storage.orm import (
    ChampionEventRow,
    ComparisonResultRow,
    ModelVersionRow,
    OutcomeCorrectionRow,
    SessionRow,
    ShadowComparisonRow,
    SpinOutcomeRow,
    TrainingRunRow,
    WheelIdentityRow,
)
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

Factory = sessionmaker[OrmSession]


@dataclass(frozen=True, slots=True)
class SessionInfo:
    """One session with its wheel and counts."""

    id: int
    name: str
    status: str
    wheel_identity_id: int | None
    wheel_name: str
    game_name: str
    results: int
    missed: int
    created_at: str


def sessions_overview(factory: Factory) -> list[SessionInfo]:
    """Return every session, newest first."""
    sql = text(
        """
        SELECT s.id, s.name, s.status, s.wheel_identity_id, COALESCE(w.name, ''), COALESCE(w.game_name, ''),
               (SELECT COUNT(*) FROM spin_outcomes o WHERE o.session_id = s.id),
               (SELECT COUNT(*) FROM spin_slots sl JOIN slot_resolutions r ON r.slot_id = sl.id
                WHERE sl.session_id = s.id AND r.kind <> 'OUTCOME'),
               s.created_at
        FROM sessions s LEFT JOIN wheel_identities w ON w.id = s.wheel_identity_id
        ORDER BY s.id DESC
        """
    )
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        return [SessionInfo(*row[:8], str(row[8])[:19]) for row in uow.db.execute(sql)]


@dataclass(frozen=True, slots=True)
class TargetPerformance:
    """Scores of the official forecasts for one target, beside the baseline on the same spins."""

    target: str
    evaluated: int
    hit_rate: float
    baseline_hit_rate: float | None
    log_loss: float
    baseline_log_loss: float
    brier: float
    baseline_brier: float

    @property
    def mean_gain(self) -> float:
        """Mean log-score gain over the baseline, in nats per spin (above zero is better)."""
        return self.baseline_log_loss - self.log_loss


_CURRENT = """LEFT JOIN evaluation_revisions rev
       ON rev.id = (SELECT MAX(r.id) FROM evaluation_revisions r WHERE r.evaluation_id = e.id)"""

_FILTER = """ps.role = 'OFFICIAL'
      AND (:wheel IS NULL OR ps.wheel_identity_id = :wheel)
      AND (:session IS NULL OR ps.session_id = :session)
      AND (:session IS NOT NULL OR o.source <> 'synthetic_test')"""


def performance(
    factory: Factory, *, wheel_identity_id: int | None = None, session_id: int | None = None
) -> dict[str, TargetPerformance]:
    """Return the scores per target, with corrections applied. Simulated spins count only per session."""
    sql = text(
        f"""
        SELECT p.target_type, COUNT(*),
               AVG(COALESCE(json_extract(COALESCE(rev.details_json, e.details_json), '$.top_k."1"'),
                            COALESCE(rev.is_hit, e.is_hit))),
               AVG(json_extract(COALESCE(rev.details_json, e.details_json), '$.baseline_top_k."1"')),
               AVG(COALESCE(rev.log_loss, e.log_loss)),
               AVG(COALESCE(rev.baseline_log_loss, e.baseline_log_loss)),
               AVG(COALESCE(rev.brier_score, e.brier_score)),
               AVG(COALESCE(rev.baseline_brier, e.baseline_brier))
        FROM evaluations e
        JOIN predictions p ON p.id = e.prediction_id
        JOIN prediction_sets ps ON ps.id = p.prediction_set_id
        JOIN spin_outcomes o ON o.id = e.actual_outcome_id
        {_CURRENT}
        WHERE {_FILTER}
        GROUP BY p.target_type
        """
    )
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        rows = uow.db.execute(sql, {"wheel": wheel_identity_id, "session": session_id})
        return {row[0]: TargetPerformance(*row) for row in rows}


def gain_series(
    factory: Factory, target: str, *, wheel_identity_id: int | None = None, session_id: int | None = None
) -> np.ndarray:
    """Return the log-score gain of each official forecast of a target, in order."""
    sql = text(
        f"""
        SELECT COALESCE(rev.baseline_log_loss, e.baseline_log_loss) - COALESCE(rev.log_loss, e.log_loss)
        FROM evaluations e
        JOIN predictions p ON p.id = e.prediction_id
        JOIN prediction_sets ps ON ps.id = p.prediction_set_id
        JOIN spin_outcomes o ON o.id = e.actual_outcome_id
        {_CURRENT}
        WHERE p.target_type = :target AND {_FILTER}
        ORDER BY e.id
        """
    )
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        rows = uow.db.execute(sql, {"target": target, "wheel": wheel_identity_id, "session": session_id})
        return np.array([row[0] for row in rows], dtype=float)


def prediction_counts(factory: Factory, session_id: int) -> dict[str, int]:
    """Return how many official predictions of a session have each status."""
    sql = text(
        """
        SELECT CASE WHEN ev.status IS NOT NULL THEN ev.status
                    WHEN EXISTS (SELECT 1 FROM predictions p JOIN evaluations e ON e.prediction_id = p.id
                                 WHERE p.prediction_set_id = ps.id) THEN 'EVALUATED'
                    ELSE 'PENDING' END AS status, COUNT(*)
        FROM prediction_sets ps LEFT JOIN prediction_status_events ev ON ev.prediction_set_id = ps.id
        WHERE ps.session_id = :session AND ps.role = 'OFFICIAL' GROUP BY 1
        """
    )
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        return {status: count for status, count in uow.db.execute(sql, {"session": session_id})}


@dataclass(frozen=True, slots=True)
class PredictionInfo:
    """One saved forecast and, if it was scored, how its number forecast did."""

    id: int
    spin: int
    model: str
    role: str
    status: str
    timing: str
    result: str | None
    hit: bool | None
    gain: float | None


def prediction_history(factory: Factory, session_id: int, *, limit: int = 500) -> list[PredictionInfo]:
    """Return the forecasts of a session, newest first, with corrections applied."""
    sql = text(
        f"""
        SELECT ps.id, ps.target_sequence_index, m.name, ps.role,
               CASE WHEN ev.status IS NOT NULL THEN ev.status
                    WHEN e.id IS NOT NULL THEN 'EVALUATED' ELSE 'PENDING' END,
               ps.timing,
               COALESCE((SELECT c.new_label FROM outcome_corrections c WHERE c.outcome_id = o.id
                         ORDER BY c.id DESC LIMIT 1), o.label),
               COALESCE(rev.is_hit, e.is_hit),
               COALESCE(rev.baseline_log_loss, e.baseline_log_loss) - COALESCE(rev.log_loss, e.log_loss)
        FROM prediction_sets ps
        JOIN model_versions m ON m.id = ps.model_version_id
        LEFT JOIN prediction_status_events ev ON ev.prediction_set_id = ps.id
        LEFT JOIN predictions p ON p.prediction_set_id = ps.id AND p.target_type = 'NUMBER_DISTRIBUTION'
        LEFT JOIN evaluations e ON e.prediction_id = p.id
        {_CURRENT}
        LEFT JOIN spin_outcomes o ON o.id = e.actual_outcome_id
        WHERE ps.session_id = :session ORDER BY ps.id DESC LIMIT :limit
        """
    )
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        rows = uow.db.execute(sql, {"session": session_id, "limit": limit})
        return [
            PredictionInfo(r[0], r[1], r[2], r[3], r[4], r[5], r[6], None if r[7] is None else bool(r[7]), r[8])
            for r in rows
        ]


@dataclass(frozen=True, slots=True)
class SlotInfo:
    """One spin of a session as it stands now."""

    sequence_index: int
    kind: str  # OUTCOME, MISSED, GAP or OPEN
    label: str | None
    source: str | None
    outcome_id: int | None
    corrected: bool


def session_slots(factory: Factory, session_id: int, *, limit: int | None = None) -> list[SlotInfo]:
    """Return the spins of a session, newest first, with corrections applied."""
    sql = text(
        """
        SELECT sl.sequence_index, COALESCE(r.kind, 'OPEN'),
               COALESCE((SELECT c.new_label FROM outcome_corrections c WHERE c.outcome_id = o.id
                         ORDER BY c.id DESC LIMIT 1), o.label),
               o.source, o.id,
               EXISTS (SELECT 1 FROM outcome_corrections c WHERE c.outcome_id = o.id)
        FROM spin_slots sl
        LEFT JOIN slot_resolutions r ON r.slot_id = sl.id
        LEFT JOIN spin_outcomes o ON o.id = r.outcome_id
        WHERE sl.session_id = :session ORDER BY sl.sequence_index DESC LIMIT :limit
        """
    )
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        rows = uow.db.execute(sql, {"session": session_id, "limit": -1 if limit is None else limit})
        return [SlotInfo(r[0], r[1], r[2], r[3], r[4], bool(r[5])) for r in rows]


def outcomes_for_analysis(
    factory: Factory, *, session_id: int | None = None, wheel_identity_id: int | None = None
) -> list[SpinOutcome]:
    """Return real outcomes with corrected labels, in session and sequence order.

    Simulated results are left out unless a single session is asked for.
    """
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        stmt = select(SpinOutcomeRow).order_by(SpinOutcomeRow.session_id, SpinOutcomeRow.sequence_index)
        if session_id is not None:
            stmt = stmt.where(SpinOutcomeRow.session_id == session_id)
        else:
            stmt = stmt.join(SessionRow, SessionRow.id == SpinOutcomeRow.session_id).where(
                SessionRow.wheel_identity_id == wheel_identity_id, SpinOutcomeRow.source != "synthetic_test"
            )
        rows = list(uow.db.scalars(stmt))
        ids = [row.id for row in rows]
        latest: dict[int, str] = {}
        for start in range(0, len(ids), 500):
            for outcome_id, label in uow.db.execute(
                select(OutcomeCorrectionRow.outcome_id, OutcomeCorrectionRow.new_label)
                .where(OutcomeCorrectionRow.outcome_id.in_(ids[start : start + 500]))
                .order_by(OutcomeCorrectionRow.id)
            ):
                latest[outcome_id] = label
        result = []
        for row in rows:
            outcome = uow.spin_outcomes._to_domain(row)
            label = latest.get(row.id)
            if label is not None and label != outcome.label:
                outcome = replace(outcome, label=label, parity=classify_parity(label).value)
            result.append(outcome)
        return result


def export_session_csv(factory: Factory, session_id: int, path: Path) -> int:
    """Write a session as CSV (oldest first) in the format the importer reads; return the row count."""
    slots = list(reversed(session_slots(factory, session_id)))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sequence", "result", "source", "corrected"])
        for slot in slots:
            if slot.kind == "OPEN":
                continue
            value = slot.label if slot.kind == "OUTCOME" else slot.kind
            writer.writerow([slot.sequence_index, value, slot.source or "", "yes" if slot.corrected else ""])
    return len(slots)


@dataclass(frozen=True, slots=True)
class WheelInfo:
    """A physical wheel."""

    id: int
    name: str
    game_name: str


def wheels(factory: Factory) -> list[WheelInfo]:
    """Return every wheel identity."""
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        rows = uow.db.scalars(select(WheelIdentityRow).order_by(WheelIdentityRow.id))
        return [WheelInfo(r.id, r.name, r.game_name) for r in rows]


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """A registered model version."""

    id: int
    name: str
    version: str
    trained: bool  # made by a training run on this computer
    created_at: datetime


def model_versions(factory: Factory) -> list[ModelInfo]:
    """Return every model version, newest first."""
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        trained = set(uow.db.scalars(select(TrainingRunRow.model_version_id)))
        rows = uow.db.scalars(select(ModelVersionRow).order_by(ModelVersionRow.id.desc()))
        return [ModelInfo(r.id, r.name, r.version_tag, r.id in trained, r.created_at) for r in rows]


@dataclass(frozen=True, slots=True)
class ChampionEvent:
    """A promotion or rollback."""

    action: str
    model_version_id: int
    model_name: str
    reason: str
    confirmed_by: str
    created_at: datetime


def champion_history(factory: Factory, wheel_identity_id: int) -> list[ChampionEvent]:
    """Return the promotions and rollbacks of a wheel, newest first."""
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        rows = uow.db.execute(
            select(ChampionEventRow, ModelVersionRow.name)
            .join(ModelVersionRow, ModelVersionRow.id == ChampionEventRow.model_version_id)
            .where(ChampionEventRow.wheel_identity_id == wheel_identity_id)
            .order_by(ChampionEventRow.id.desc())
        )
        return [
            ChampionEvent(e.action, e.model_version_id, name, e.reason, e.confirmed_by, e.created_at) for e, name in rows
        ]


@dataclass(frozen=True, slots=True)
class ComparisonInfo:
    """A challenger's comparison and, once looked at, its result."""

    id: int
    challenger_id: int
    challenger_name: str
    horizon: int
    looked: bool
    passed: bool | None
    promoted: bool


def comparisons(factory: Factory, wheel_identity_id: int) -> list[ComparisonInfo]:
    """Return every comparison of a wheel, newest first."""
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        rows = uow.db.execute(
            select(ShadowComparisonRow, ModelVersionRow.name, ComparisonResultRow.passed)
            .join(ModelVersionRow, ModelVersionRow.id == ShadowComparisonRow.challenger_id)
            .outerjoin(ComparisonResultRow, ComparisonResultRow.comparison_id == ShadowComparisonRow.id)
            .where(ShadowComparisonRow.wheel_identity_id == wheel_identity_id)
            .order_by(ShadowComparisonRow.id.desc())
        ).all()
        promoted = set(
            uow.db.scalars(
                select(ChampionEventRow.comparison_id).where(
                    ChampionEventRow.wheel_identity_id == wheel_identity_id, ChampionEventRow.action == "PROMOTED"
                )
            )
        )
        return [
            ComparisonInfo(c.id, c.challenger_id, name, c.horizon, passed is not None, passed, c.id in promoted)
            for c, name, passed in rows
        ]
