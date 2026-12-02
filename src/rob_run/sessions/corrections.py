"""Append-only outcome corrections."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from rob_run.storage.orm import OutcomeCorrectionRow, SpinOutcomeRow


def current_label(db: OrmSession, outcome: SpinOutcomeRow) -> str:
    """Return the label after the latest correction."""
    corrected = db.scalar(
        select(OutcomeCorrectionRow.new_label)
        .where(OutcomeCorrectionRow.outcome_id == outcome.id)
        .order_by(OutcomeCorrectionRow.id.desc())
        .limit(1)
    )
    return corrected if corrected is not None else outcome.label


def append_correction(
    db: OrmSession,
    outcome: SpinOutcomeRow,
    new_label: str,
    *,
    reason: str,
    author: str,
    raw_observation_id: int | None = None,
) -> OutcomeCorrectionRow:
    """Append a correction; the outcome row itself never changes."""
    old_label = current_label(db, outcome)
    if new_label == old_label:
        raise ValueError(f"Outcome {outcome.id} already has label '{new_label}'.")
    if not reason.strip():
        raise ValueError("A correction needs a reason.")
    if not author.strip():
        raise ValueError("A correction needs an author.")
    row = OutcomeCorrectionRow(
        outcome_id=outcome.id,
        old_label=old_label,
        new_label=new_label,
        reason=reason.strip(),
        author=author.strip(),
        raw_observation_id=raw_observation_id,
    )
    db.add(row)
    db.flush()
    return row
