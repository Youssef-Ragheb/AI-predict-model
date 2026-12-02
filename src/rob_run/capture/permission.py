"""Permission to capture a game's screen (decision R18).

Images, folders, recordings, CSV files and manual entry never need it. The live source needs a
recorded permission for the game, and this build must have the live source switched on.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.storage.orm import CapturePermissionRow
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

# Milestone M5b: stays False until the Product Owner confirms that capturing the game is allowed.
LIVE_CAPTURE_AVAILABLE = False


class CaptureNotPermitted(PermissionError):
    """Raised when the live source may not start."""


@dataclass(frozen=True, slots=True)
class Permission:
    """The latest statement about one game."""

    game_name: str
    granted: bool
    basis: str
    confirmed_by: str
    created_at: datetime


def current_permission(db: OrmSession, game_name: str) -> Permission | None:
    """Return the latest recorded statement for a game; None means "not confirmed"."""
    row = db.scalar(
        select(CapturePermissionRow)
        .where(CapturePermissionRow.game_name == game_name)
        .order_by(CapturePermissionRow.id.desc())
        .limit(1)
    )
    return row and Permission(row.game_name, row.granted, row.basis, row.confirmed_by, row.created_at)


def require_live_capture(db: OrmSession, game_name: str) -> None:
    """Raise unless the live source may start for this game."""
    if not LIVE_CAPTURE_AVAILABLE:
        raise CaptureNotPermitted("Live capture is switched off in this version.")
    permission = current_permission(db, game_name)
    if permission is None or not permission.granted:
        raise CaptureNotPermitted(f"Capturing '{game_name}' has not been confirmed as permitted.")


def record_permission(
    factory: sessionmaker[OrmSession], game_name: str, *, granted: bool, basis: str, confirmed_by: str
) -> Permission:
    """Record that a game may (or may no longer) be captured, with who says so and why."""
    if not game_name.strip() or not basis.strip() or not confirmed_by.strip():
        raise ValueError("Game, basis and name are required.")
    with SqlAlchemyUnitOfWork(factory) as uow:
        row = CapturePermissionRow(
            game_name=game_name.strip(), granted=granted, basis=basis.strip(), confirmed_by=confirmed_by.strip()
        )
        uow.db.add(row)
        uow.db.flush()
        uow.audit_events.append(
            "capture_permission", row.id, "capture_permission_recorded",
            {"game_name": row.game_name, "granted": granted, "confirmed_by": row.confirmed_by},
        )
        uow.commit()
        return Permission(row.game_name, row.granted, row.basis, row.confirmed_by, row.created_at)
