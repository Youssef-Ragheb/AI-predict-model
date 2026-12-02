"""Repository interfaces and SQLAlchemy Unit of Work."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.models import AuditEvent, Session, SessionStatus, SpinOutcome
from rob_run.domain.wheels import GameRuleConfig
from rob_run.storage.orm import (
    AuditEventRow,
    RuleConfigRow,
    SessionRow,
    SpinOutcomeRow,
    utc_now,
)


class RuleConfigRepository:
    """Persistence operations for GameRuleConfig records."""

    def __init__(self, orm_session: OrmSession) -> None:
        self._db = orm_session

    def create(self, config: GameRuleConfig) -> tuple[int, GameRuleConfig]:
        """Persist a validated GameRuleConfig and return its database ID."""
        row = RuleConfigRow(
            name=config.name,
            wheel_kind=config.wheel_kind.value,
            config_json=config.model_dump(mode="json"),
        )
        self._db.add(row)
        self._db.flush()
        return row.id, config

    def get(self, config_id: int) -> GameRuleConfig | None:
        """Retrieve a GameRuleConfig by ID."""
        row = self._db.get(RuleConfigRow, config_id)
        if row is None:
            return None
        return GameRuleConfig.model_validate(row.config_json)


class SessionRepository:
    """Persistence operations for Session lifecycle records."""

    def __init__(self, orm_session: OrmSession) -> None:
        self._db = orm_session

    @staticmethod
    def _to_domain(row: SessionRow) -> Session:
        return Session(
            id=row.id,
            name=row.name,
            rule_config_id=row.rule_config_id,
            status=SessionStatus(row.status),
            created_at=row.created_at,
            updated_at=row.updated_at,
            started_at=row.started_at,
            paused_at=row.paused_at,
            closed_at=row.closed_at,
            wheel_identity_id=row.wheel_identity_id,
            game_version=row.game_version,
        )

    def create(
        self,
        name: str,
        rule_config_id: int,
        *,
        wheel_identity_id: int | None = None,
        game_version: str | None = None,
        event_started_at: datetime | None = None,
    ) -> Session:
        """Create a new Session in CREATED state."""
        now = utc_now()
        row = SessionRow(
            name=name,
            rule_config_id=rule_config_id,
            status=SessionStatus.CREATED.value,
            created_at=now,
            updated_at=now,
            wheel_identity_id=wheel_identity_id,
            game_version=game_version,
            event_started_at=event_started_at,
        )
        self._db.add(row)
        self._db.flush()
        return self._to_domain(row)

    def get(self, session_id: int) -> Session | None:
        """Retrieve a Session by ID."""
        row = self._db.get(SessionRow, session_id)
        return self._to_domain(row) if row is not None else None

    def list_all(self) -> list[Session]:
        """Return all sessions ordered by creation time descending."""
        stmt = select(SessionRow).order_by(SessionRow.id.desc())
        return [self._to_domain(row) for row in self._db.scalars(stmt)]

    def update_status(
        self,
        session_id: int,
        new_status: SessionStatus,
        *,
        updated_at: datetime,
        started_at: datetime | None = None,
        paused_at: datetime | None = None,
        closed_at: datetime | None = None,
    ) -> Session:
        """Update session status and lifecycle timestamps."""
        row = self._db.get(SessionRow, session_id)
        if row is None:
            raise LookupError(f"Session {session_id} not found.")
        row.status = new_status.value
        row.updated_at = updated_at
        if started_at is not None:
            row.started_at = started_at
        if paused_at is not None:
            row.paused_at = paused_at
        if closed_at is not None:
            row.closed_at = closed_at
        self._db.flush()
        return self._to_domain(row)


class SpinOutcomeRepository:
    """Append-only persistence operations for validated SpinOutcome records."""

    def __init__(self, orm_session: OrmSession) -> None:
        self._db = orm_session

    @staticmethod
    def _to_domain(row: SpinOutcomeRow) -> SpinOutcome:
        return SpinOutcome(
            id=row.id,
            session_id=row.session_id,
            sequence_index=row.sequence_index,
            label=row.label,
            parity=row.parity,
            source=row.source,
            recorded_at=row.recorded_at,
            raw_observation_id=row.raw_observation_id,
        )

    def append(
        self,
        session_id: int,
        label: str,
        parity: str,
        source: str,
        sequence_index: int,
        raw_observation_id: int | None = None,
        recorded_at: datetime | None = None,
    ) -> SpinOutcome:
        """Append a validated spin outcome at its reserved sequence index."""
        row = SpinOutcomeRow(
            session_id=session_id,
            raw_observation_id=raw_observation_id,
            sequence_index=sequence_index,
            label=label,
            parity=parity,
            source=source,
            recorded_at=recorded_at or utc_now(),
        )
        self._db.add(row)
        self._db.flush()
        return self._to_domain(row)

    def list_for_session(self, session_id: int) -> list[SpinOutcome]:
        """Return all spin outcomes for a session in chronological sequence order."""
        stmt = (
            select(SpinOutcomeRow)
            .where(SpinOutcomeRow.session_id == session_id)
            .order_by(SpinOutcomeRow.sequence_index.asc())
        )
        return [self._to_domain(row) for row in self._db.scalars(stmt)]


class AuditEventRepository:
    """Append-only persistence operations for AuditEvent records."""

    def __init__(self, orm_session: OrmSession) -> None:
        self._db = orm_session

    @staticmethod
    def _to_domain(row: AuditEventRow) -> AuditEvent:
        return AuditEvent(
            id=row.id,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            action=row.action,
            payload=row.payload_json,
            created_at=row.created_at,
        )

    def append(
        self,
        entity_type: str,
        entity_id: int,
        action: str,
        payload: dict[str, Any],
    ) -> AuditEvent:
        """Append an immutable audit event."""
        row = AuditEventRow(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            payload_json=payload,
        )
        self._db.add(row)
        self._db.flush()
        return self._to_domain(row)

    def list_for_entity(self, entity_type: str, entity_id: int) -> list[AuditEvent]:
        """Return all audit events for a specific entity ordered chronologically."""
        stmt = (
            select(AuditEventRow)
            .where(
                AuditEventRow.entity_type == entity_type,
                AuditEventRow.entity_id == entity_id,
            )
            .order_by(AuditEventRow.id.asc())
        )
        return [self._to_domain(row) for row in self._db.scalars(stmt)]


class SqlAlchemyUnitOfWork:
    """Transactional Unit of Work managing repositories and commit/rollback."""

    def __init__(self, session_factory: sessionmaker[OrmSession], *, read_only: bool = False) -> None:
        self._factory = session_factory
        self._read_only = read_only
        self._db: OrmSession | None = None
        self.rule_configs: RuleConfigRepository
        self.sessions: SessionRepository
        self.spin_outcomes: SpinOutcomeRepository
        self.audit_events: AuditEventRepository

    def __enter__(self) -> SqlAlchemyUnitOfWork:
        self._db = self._factory()
        if not self._read_only:
            # Take the write lock now: a later upgrade could fail on a stale snapshot.
            self._db.connection(execution_options={"sqlite_immediate": True})
        self.rule_configs = RuleConfigRepository(self._db)
        self.sessions = SessionRepository(self._db)
        self.spin_outcomes = SpinOutcomeRepository(self._db)
        self.audit_events = AuditEventRepository(self._db)
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        if self._db is None:
            return
        try:
            if exc_type is not None:
                self._db.rollback()
        finally:
            self._db.close()
            self._db = None

    @property
    def db(self) -> OrmSession:
        """Return the open ORM session."""
        if self._db is None:
            raise RuntimeError("Unit of work is not open.")
        return self._db

    def commit(self) -> None:
        """Commit the current transaction."""
        if self._db is not None:
            self._db.commit()

    def rollback(self) -> None:
        """Roll back the current transaction."""
        if self._db is not None:
            self._db.rollback()
