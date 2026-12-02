"""Core domain entities and session lifecycle state definitions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any


class SessionStatus(str, Enum):
    """Allowed lifecycle states for a recording session."""

    CREATED = "created"
    ACTIVE = "active"
    PAUSED = "paused"
    CLOSED = "closed"


ALLOWED_SESSION_TRANSITIONS: dict[SessionStatus, frozenset[SessionStatus]] = {
    SessionStatus.CREATED: frozenset({SessionStatus.ACTIVE, SessionStatus.CLOSED}),
    SessionStatus.ACTIVE: frozenset({SessionStatus.PAUSED, SessionStatus.CLOSED}),
    SessionStatus.PAUSED: frozenset({SessionStatus.ACTIVE, SessionStatus.CLOSED}),
    SessionStatus.CLOSED: frozenset(),
}


class InvalidSessionTransitionError(ValueError):
    """Raised when an invalid session lifecycle transition is attempted."""


class UnresolvedSlotError(ValueError):
    """Raised when an earlier spin of the session has not been resolved yet."""


class ConfirmationRequired(ValueError):
    """Raised when an action needs explicit confirmation from the user."""


@dataclass(frozen=True, slots=True)
class Session:
    """Domain representation of a persisted roulette observation session."""

    id: int
    name: str
    rule_config_id: int
    status: SessionStatus
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    paused_at: datetime | None = None
    closed_at: datetime | None = None
    wheel_identity_id: int | None = None
    game_version: str | None = None


@dataclass(frozen=True, slots=True)
class SpinOutcome:
    """Immutable validated roulette spin outcome."""

    id: int
    session_id: int
    sequence_index: int
    label: str
    parity: str
    source: str
    recorded_at: datetime
    raw_observation_id: int | None = None


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """Immutable audit trail entry."""

    id: int
    entity_type: str
    entity_id: int
    action: str
    payload: dict[str, Any]
    created_at: datetime
