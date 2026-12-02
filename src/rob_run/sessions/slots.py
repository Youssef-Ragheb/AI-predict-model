"""Spin slots: every observed or declared round takes exactly one sequence index."""

from __future__ import annotations

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session as OrmSession

from rob_run.domain.models import UnresolvedSlotError
from rob_run.storage.orm import (
    EvaluationRow,
    PredictionRow,
    PredictionSetRow,
    PredictionStatusEventRow,
    SlotResolutionRow,
    SpinSlotRow,
)


def next_sequence_index(db: OrmSession, session_id: int) -> int:
    """Return the sequence index the next reserved slot will get."""
    last = db.scalar(select(func.max(SpinSlotRow.sequence_index)).where(SpinSlotRow.session_id == session_id))
    return 1 if last is None else int(last) + 1


def unresolved_slots(db: OrmSession, session_id: int) -> list[SpinSlotRow]:
    """Return reserved slots without a resolution, oldest first.

    Slots resolve in order (enforced by a trigger), so if the last one is resolved all are.
    """
    last = db.execute(
        select(SpinSlotRow.id, SlotResolutionRow.id)
        .outerjoin(SlotResolutionRow, SlotResolutionRow.slot_id == SpinSlotRow.id)
        .where(SpinSlotRow.session_id == session_id)
        .order_by(SpinSlotRow.sequence_index.desc())
        .limit(1)
    ).first()
    if last is None or last[1] is not None:
        return []
    return list(
        db.scalars(
            select(SpinSlotRow)
            .outerjoin(SlotResolutionRow, SlotResolutionRow.slot_id == SpinSlotRow.id)
            .where(SpinSlotRow.session_id == session_id, SlotResolutionRow.id.is_(None))
            .order_by(SpinSlotRow.sequence_index)
        )
    )


def reserve(db: OrmSession, session_id: int, origin: str) -> SpinSlotRow:
    """Reserve the next slot of a session."""
    slot = SpinSlotRow(
        session_id=session_id, sequence_index=next_sequence_index(db, session_id), origin=origin
    )
    db.add(slot)
    db.flush()
    return slot


def slot_to_resolve(db: OrmSession, session_id: int, sequence_index: int | None, origin: str) -> SpinSlotRow:
    """Return the slot to resolve: the oldest open one, or a new one if none is open.

    Slots resolve strictly in order, so a result can never jump over an open spin.
    """
    pending = unresolved_slots(db, session_id)
    if sequence_index is None:
        if pending:
            raise UnresolvedSlotError(
                f"Spin {pending[0].sequence_index} must be resolved before a new one is recorded."
            )
        return reserve(db, session_id, origin)
    if not pending or pending[0].sequence_index != sequence_index:
        expected = pending[0].sequence_index if pending else "none"
        raise UnresolvedSlotError(f"Spin {sequence_index} is not the next open spin (next open: {expected}).")
    return pending[0]


def resolve(
    db: OrmSession, slot: SpinSlotRow, kind: str, *, outcome_id: int | None = None, reason: str | None = None
) -> SlotResolutionRow:
    """Append the resolution of a slot."""
    row = SlotResolutionRow(slot_id=slot.id, kind=kind, outcome_id=outcome_id, reason=reason)
    db.add(row)
    db.flush()
    return row


def pending_prediction_sets(
    db: OrmSession, session_id: int, sequence_index: int | None = None
) -> list[PredictionSetRow]:
    """Return prediction sets that are neither evaluated nor ended by an event."""
    evaluated = exists(
        select(EvaluationRow.id)
        .join(PredictionRow, PredictionRow.id == EvaluationRow.prediction_id)
        .where(PredictionRow.prediction_set_id == PredictionSetRow.id)
    )
    stmt = (
        select(PredictionSetRow)
        .outerjoin(
            PredictionStatusEventRow, PredictionStatusEventRow.prediction_set_id == PredictionSetRow.id
        )
        .where(
            PredictionSetRow.session_id == session_id,
            PredictionStatusEventRow.id.is_(None),
            ~evaluated,
        )
        .order_by(PredictionSetRow.id)
    )
    if sequence_index is not None:
        stmt = stmt.where(PredictionSetRow.target_sequence_index == sequence_index)
    return list(db.scalars(stmt))


def end_predictions(
    db: OrmSession, session_id: int, status: str, reason: str | None, sequence_index: int | None = None
) -> int:
    """Append a terminal status event to every pending prediction set; return how many."""
    pending = pending_prediction_sets(db, session_id, sequence_index)
    for item in pending:
        db.add(PredictionStatusEventRow(prediction_set_id=item.id, status=status, reason=reason))
    db.flush()
    return len(pending)
