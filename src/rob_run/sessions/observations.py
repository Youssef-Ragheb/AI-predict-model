"""Open observations: detected results that have neither a slot nor a dismissal yet."""

from __future__ import annotations

from sqlalchemy import exists, select
from sqlalchemy.orm import Session as OrmSession

from rob_run.storage.orm import ObservationSlotRow, RawObservationRow, ReviewEventRow

NO_EFFECT = ("NOT_A_RESULT", "NO_MISS")

# The same condition as SQL, for an observation aliased `o` (also used by the schema's triggers).
OPEN_SQL = """o.capture_session_id IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM observation_slots l WHERE l.observation_id = o.id)
    AND NOT EXISTS (SELECT 1 FROM review_events e WHERE e.observation_id = o.id
                    AND e.action IN ('NOT_A_RESULT', 'NO_MISS'))"""


def open_observations(db: OrmSession, session_id: int, *, limit: int | None = None) -> list[RawObservationRow]:
    """Return a session's open observations, oldest first."""
    linked = exists(select(ObservationSlotRow.id).where(ObservationSlotRow.observation_id == RawObservationRow.id))
    dismissed = exists(
        select(ReviewEventRow.id).where(
            ReviewEventRow.observation_id == RawObservationRow.id, ReviewEventRow.action.in_(NO_EFFECT)
        )
    )
    stmt = (
        select(RawObservationRow)
        .where(
            RawObservationRow.session_id == session_id,
            RawObservationRow.capture_session_id.is_not(None),
            ~linked,
            ~dismissed,
        )
        .order_by(RawObservationRow.id)
    )
    return list(db.scalars(stmt.limit(limit) if limit else stmt))


def is_open(db: OrmSession, observation: RawObservationRow) -> bool:
    """Return whether one observation is still open."""
    if observation.capture_session_id is None:
        return False
    if db.scalar(select(ObservationSlotRow.id).where(ObservationSlotRow.observation_id == observation.id).limit(1)):
        return False
    event = db.scalar(select(ReviewEventRow.action).where(ReviewEventRow.observation_id == observation.id))
    return event not in NO_EFFECT
