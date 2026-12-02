"""Tests for session lifecycle transitions, audit events, and manual spin recording."""

from pathlib import Path

import pytest

from rob_run.domain.models import InvalidSessionTransitionError, SessionStatus
from rob_run.domain.wheels import GameRuleConfig
from rob_run.sessions.service import SessionService
from rob_run.storage.database import (
    DatabaseConfig,
    create_db_engine,
    create_session_factory,
    run_migrations,
)


@pytest.fixture()
def session_service(tmp_path: Path) -> SessionService:
    db_path = tmp_path / "sessions.db"
    cfg = DatabaseConfig.for_sqlite_path(db_path)
    run_migrations(cfg)
    engine = create_db_engine(cfg)
    factory = create_session_factory(engine)
    yield SessionService(factory)
    engine.dispose()


def test_session_lifecycle_and_audit_events(session_service: SessionService) -> None:
    created = session_service.create_session("Session 1", GameRuleConfig.default_european())
    assert created.status is SessionStatus.CREATED
    assert created.started_at is None

    active = session_service.start_session(created.id)
    assert active.status is SessionStatus.ACTIVE
    assert active.started_at is not None

    paused = session_service.pause_session(created.id)
    assert paused.status is SessionStatus.PAUSED
    assert paused.paused_at is not None

    resumed = session_service.start_session(created.id)
    assert resumed.status is SessionStatus.ACTIVE

    closed = session_service.close_session(created.id)
    assert closed.status is SessionStatus.CLOSED
    assert closed.closed_at is not None

    events = session_service.list_audit_events(created.id)
    actions = [e.action for e in events]
    assert actions == [
        "session_created",
        "session_status_changed",
        "session_status_changed",
        "session_status_changed",
        "session_status_changed",
    ]
    assert len(session_service.list_sessions()) == 1
    assert session_service.get_session(created.id) is not None


def test_invalid_session_transitions(session_service: SessionService) -> None:
    s = session_service.create_session("Invalid Transitions", GameRuleConfig.default_american())

    with pytest.raises(InvalidSessionTransitionError):
        session_service.pause_session(s.id)

    session_service.close_session(s.id)
    with pytest.raises(InvalidSessionTransitionError):
        session_service.start_session(s.id)


def test_manual_spin_recording_and_validation(session_service: SessionService) -> None:
    s = session_service.create_session("Spins", GameRuleConfig.default_american())

    with pytest.raises(InvalidSessionTransitionError):
        session_service.record_manual_spin(s.id, "0")

    session_service.start_session(s.id)
    o1 = session_service.record_manual_spin(s.id, "00")
    o2 = session_service.record_manual_spin(s.id, "17")
    o3 = session_service.record_manual_spin(s.id, "24")

    assert [o1.sequence_index, o2.sequence_index, o3.sequence_index] == [1, 2, 3]
    assert [o1.parity, o2.parity, o3.parity] == ["zero", "odd", "even"]

    with pytest.raises(ValueError, match="not valid"):
        session_service.record_manual_spin(s.id, "99")

    stored = session_service.list_spins(s.id)
    assert [x.label for x in stored] == ["00", "17", "24"]
