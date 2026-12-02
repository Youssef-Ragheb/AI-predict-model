"""CSV import: one file becomes one closed historical session, all or nothing."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path

from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.models import SessionStatus
from rob_run.domain.wheels import GameRuleConfig, classify_parity
from rob_run.sessions.service import SessionService
from rob_run.storage.orm import AuditEventRow, SessionRow, SpinOutcomeRow, SpinSlotRow, utc_now
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

BREAKS = {"MISSED", "GAP"}
MAX_BYTES = 50_000_000


class ImportRefused(ValueError):
    """Raised when a file cannot be imported; nothing was stored."""


@dataclass(frozen=True, slots=True)
class ParsedFile:
    """Validated content of a CSV file."""

    sha256: str
    values: tuple[str, ...]

    @property
    def spins(self) -> int:
        """Number of results (without missed spins and gaps)."""
        return sum(v not in BREAKS for v in self.values)


def parse_csv(path: Path, config: GameRuleConfig) -> ParsedFile:
    """Read a CSV with a `result` column: a pocket label, MISSED or GAP, oldest first."""
    if path.stat().st_size > MAX_BYTES:
        raise ImportRefused("The file is larger than 50 MB.")
    raw = path.read_bytes()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportRefused("The file is not UTF-8 text.") from exc
    reader = csv.DictReader(io.StringIO(content, newline=""))
    columns = [c.strip().lower() for c in reader.fieldnames or []]
    if columns.count("result") != 1:
        raise ImportRefused("The file needs exactly one column named 'result'.")
    reader.fieldnames = columns
    values, errors = [], []
    try:
        for row in reader:
            value = (row["result"] or "").strip()
            value = value.upper() if value.upper() in BREAKS else value
            if value not in BREAKS and value not in config.labels:
                errors.append(f"line {reader.line_num}: '{value[:20]}'")
            values.append(value)
    except csv.Error as exc:
        raise ImportRefused(f"The file is not valid CSV: {exc}") from exc
    if errors:
        raise ImportRefused(f"{len(errors)} invalid results, first: " + ", ".join(errors[:5]))
    if not values:
        raise ImportRefused("The file has no results.")
    return ParsedFile(hashlib.sha256(raw).hexdigest(), tuple(values))


def import_csv(
    factory: sessionmaker[OrmSession],
    path: Path,
    config: GameRuleConfig,
    *,
    name: str,
    event_started_at: datetime,
    wheel_name: str | None = None,
    game_name: str = "Unspecified",
    source: str = "imported_historical",
) -> int:
    """Import a file once and return its session id. A file with the same hash is refused."""
    if source not in {"imported_historical", "synthetic_test"}:
        raise ImportRefused("Imported results must be historical or synthetic.")
    if event_started_at.tzinfo is None:
        raise ImportRefused("The start time needs a timezone.")
    if event_started_at > utc_now():
        raise ImportRefused("The start time lies in the future.")
    parsed = parse_csv(path, config)
    with SqlAlchemyUnitOfWork(factory) as uow:
        db = uow.db
        for payload in db.scalars(select(AuditEventRow.payload_json).where(AuditEventRow.action == "file_imported")):
            if payload.get("sha256") == parsed.sha256:
                raise ImportRefused(f"This file was already imported as session {payload.get('session_id')}.")
        wheel = SessionService.wheel_identity(uow, config, (wheel_name or config.name).strip(), game_name.strip())
        config_id, _ = uow.rule_configs.create(config)
        session = uow.sessions.create(
            name=name.strip() or path.stem,
            rule_config_id=config_id,
            wheel_identity_id=wheel.id,
            event_started_at=event_started_at,
        )
        now = utc_now()
        indexed = list(enumerate(parsed.values, start=1))
        db.execute(
            insert(SpinSlotRow),
            [{"session_id": session.id, "sequence_index": i, "origin": "import", "reserved_at": now} for i, _ in indexed],
        )
        outcomes = [
            {
                "session_id": session.id,
                "sequence_index": i,
                "label": v,
                "parity": classify_parity(v).value,
                "source": source,
                "recorded_at": now,
            }
            for i, v in indexed
            if v not in BREAKS
        ]
        if outcomes:
            db.execute(insert(SpinOutcomeRow), outcomes)
        stamp = now.astimezone(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="microseconds")
        breaks = {i: v for i, v in indexed if v in BREAKS}
        slots = db.execute(
            select(SpinSlotRow.id, SpinSlotRow.sequence_index, SpinOutcomeRow.id)
            .outerjoin(
                SpinOutcomeRow,
                (SpinOutcomeRow.session_id == SpinSlotRow.session_id)
                & (SpinOutcomeRow.sequence_index == SpinSlotRow.sequence_index),
            )
            .where(SpinSlotRow.session_id == session.id)
            .order_by(SpinSlotRow.sequence_index)
        ).all()
        db.execute(
            text(
                "INSERT INTO slot_resolutions (slot_id, kind, outcome_id, reason, created_at) "
                "VALUES (:slot, :kind, :outcome, :reason, :stamp)"
            ),
            [
                {
                    "slot": slot,
                    "kind": breaks.get(i, "OUTCOME"),
                    "outcome": outcome,
                    "reason": "import" if i in breaks else None,
                    "stamp": stamp,
                }
                for slot, i, outcome in slots
            ],
        )
        row = db.get(SessionRow, session.id)
        assert row is not None
        row.status, row.started_at, row.closed_at = SessionStatus.CLOSED.value, now, now
        uow.audit_events.append(
            "session", session.id, "file_imported",
            {"sha256": parsed.sha256, "session_id": session.id, "spins": parsed.spins, "source": source},
        )
        uow.commit()
        return session.id
