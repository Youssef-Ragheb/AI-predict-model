"""The only reader of training history: everything is bounded by a watermark (decision R16)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import hashlib

from sqlalchemy import String, func, select, type_coerce
from sqlalchemy.orm import Session as OrmSession

from rob_run.storage.orm import (
    OutcomeCorrectionRow,
    SessionRow,
    SlotResolutionRow,
    SpinOutcomeRow,
    SpinSlotRow,
)

SYNTHETIC = "synthetic_test"


@dataclass(frozen=True, slots=True)
class Watermark:
    """Last slot resolution and last correction that a prediction may use.

    Resolutions are used rather than outcomes because missed spins and gaps also shape history.
    """

    resolution_id: int
    correction_id: int


@dataclass(frozen=True, slots=True)
class HistoryRow:
    """One resolved slot in event order. `label` is None for a missed spin, gap or synthetic spin."""

    resolution_id: int
    session_id: int
    order_key: tuple[str, int, int]
    outcome_id: int | None
    label: str | None


def current_watermark(db: OrmSession) -> Watermark:
    """Return the watermark of everything committed so far."""
    return Watermark(
        resolution_id=db.scalar(select(func.max(SlotResolutionRow.id))) or 0,
        correction_id=db.scalar(select(func.max(OutcomeCorrectionRow.id))) or 0,
    )


def _wheel_corrections(db: OrmSession, wheel_identity_id: int, watermark: Watermark) -> dict[int, str]:
    stmt = (
        select(OutcomeCorrectionRow.outcome_id, OutcomeCorrectionRow.new_label)
        .join(SpinOutcomeRow, SpinOutcomeRow.id == OutcomeCorrectionRow.outcome_id)
        .join(SessionRow, SessionRow.id == SpinOutcomeRow.session_id)
        .where(
            SessionRow.wheel_identity_id == wheel_identity_id,
            OutcomeCorrectionRow.id <= watermark.correction_id,
        )
        .order_by(OutcomeCorrectionRow.id)
    )
    return {outcome_id: label for outcome_id, label in db.execute(stmt)}


def last_wheel_correction(db: OrmSession, wheel_identity_id: int, watermark: Watermark) -> int:
    """Return the newest correction of this wheel inside the watermark (0 if none)."""
    stmt = (
        select(func.max(OutcomeCorrectionRow.id))
        .join(SpinOutcomeRow, SpinOutcomeRow.id == OutcomeCorrectionRow.outcome_id)
        .join(SessionRow, SessionRow.id == SpinOutcomeRow.session_id)
        .where(
            SessionRow.wheel_identity_id == wheel_identity_id,
            OutcomeCorrectionRow.id <= watermark.correction_id,
        )
    )
    return db.scalar(stmt) or 0


def iter_history(
    db: OrmSession, wheel_identity_id: int, watermark: Watermark, *, after_resolution: int = 0
) -> Iterator[HistoryRow]:
    """Yield resolved slots of a wheel in event order, with labels as corrected at the watermark."""
    corrections = _wheel_corrections(db, wheel_identity_id, watermark)
    started = func.coalesce(SessionRow.event_started_at, SessionRow.started_at, SessionRow.created_at)
    stmt = (
        select(
            SlotResolutionRow.id,
            SessionRow.id,
            type_coerce(started, String),
            SpinSlotRow.sequence_index,
            SpinOutcomeRow.id,
            SpinOutcomeRow.label,
            SpinOutcomeRow.source,
        )
        .join(SpinSlotRow, SpinSlotRow.id == SlotResolutionRow.slot_id)
        .join(SessionRow, SessionRow.id == SpinSlotRow.session_id)
        .outerjoin(SpinOutcomeRow, SpinOutcomeRow.id == SlotResolutionRow.outcome_id)
        .where(
            SessionRow.wheel_identity_id == wheel_identity_id,
            SlotResolutionRow.id > after_resolution,
            SlotResolutionRow.id <= watermark.resolution_id,
        )
        .order_by(started, SessionRow.id, SpinSlotRow.sequence_index)
    )
    for res_id, session_id, start, sequence, outcome_id, label, source in db.execute(stmt):
        usable = outcome_id is not None and source != SYNTHETIC
        yield HistoryRow(
            resolution_id=res_id,
            session_id=session_id,
            order_key=(str(start), session_id, sequence),
            outcome_id=outcome_id if usable else None,
            label=corrections.get(outcome_id, label) if usable else None,
        )


class HistoryAccumulator:
    """Turns history rows into segments and a running hash; also usable incrementally."""

    def __init__(self) -> None:
        self._hash = hashlib.sha256()
        self._broken = False  # a break is pending before the next outcome
        self.sample_size = 0
        self.last_session: int | None = None
        self.last_outcome_id: int | None = None

    def add(self, row: HistoryRow) -> tuple[bool, str | None]:
        """Consume a row. Return (sequence broke before this outcome, label or None)."""
        if self.last_session is not None and row.session_id != self.last_session:
            self._broken = True
        self.last_session = row.session_id
        if row.label is None:
            self._broken = True
            return False, None
        broke = self._broken and self.sample_size > 0
        if broke:
            self._hash.update(b"|")
        self._broken = False
        self._hash.update(f"{row.outcome_id}:{row.label};".encode())
        self.sample_size += 1
        self.last_outcome_id = row.outcome_id
        return broke, row.label

    def ends_broken(self, target_session_id: int) -> bool:
        """Return whether the next spin of the target session follows a break."""
        return self._broken or (self.last_session is not None and self.last_session != target_session_id)

    def digest(self, target_session_id: int) -> str:
        """Return the history hash for a prediction in the target session."""
        final = self._hash.copy()
        if self.sample_size and self.ends_broken(target_session_id):
            final.update(b"|")
        return final.hexdigest()


@dataclass(frozen=True, slots=True)
class History:
    """Training history of one wheel up to a watermark."""

    segments: tuple[tuple[str, ...], ...]
    ends_broken: bool
    sample_size: int
    history_hash: str
    last_outcome_id: int | None


def read_history(
    db: OrmSession, wheel_identity_id: int, watermark: Watermark, target_session_id: int
) -> History:
    """Read real outcomes of a wheel as unbroken segments."""
    acc = HistoryAccumulator()
    segments: list[list[str]] = []
    for row in iter_history(db, wheel_identity_id, watermark):
        broke, label = acc.add(row)
        if label is None:
            continue
        if broke or not segments:
            segments.append([])
        segments[-1].append(label)
    return History(
        segments=tuple(tuple(s) for s in segments),
        ends_broken=acc.ends_broken(target_session_id),
        sample_size=acc.sample_size,
        history_hash=acc.digest(target_session_id),
        last_outcome_id=acc.last_outcome_id,
    )
