"""Startup and shutdown (decisions R19 and R20)."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import Engine
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.domain.models import SessionStatus
from rob_run.evidence.service import EvidenceService
from rob_run.learning.service import LearningService
from rob_run.prediction.service import PredictionService
from rob_run.runtime.instance import InstanceLock
from rob_run.runtime.logs import LOGGER, close_logging, configure_logging
from rob_run.runtime.paths import AppPaths
from rob_run.runtime.settings import Settings, load_settings
from rob_run.sessions.service import SessionService
from rob_run.storage.backup import auto_backup_due, create_backup
from rob_run.storage.database import DatabaseConfig, create_db_engine, create_session_factory, run_migrations
from rob_run.storage.integrity import HEAD, check_database, schema_version
from rob_run.storage.repositories import SqlAlchemyUnitOfWork


@dataclass
class AppContext:
    """Everything the user interface needs. `problems` is set when only restore is possible."""

    paths: AppPaths
    settings: Settings
    lock: InstanceLock
    engine: Engine | None = None
    factory: sessionmaker[OrmSession] | None = None
    sessions: SessionService | None = None
    predictions: PredictionService | None = None
    learning: LearningService | None = None
    evidence: EvidenceService | None = None
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    recovered_sessions: list[int] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        """Return whether the database passed its checks."""
        return not self.problems


def start(paths: AppPaths | None = None) -> AppContext:
    """Lock, check, back up, migrate and recover. Raises AlreadyRunning if another instance runs."""
    paths = paths or AppPaths.default()
    paths.create()
    lock = InstanceLock(paths.lock)
    lock.acquire()
    try:
        configure_logging(paths.logs)
        settings, message = load_settings(paths.settings)
        context = AppContext(paths, settings, lock)
        if message:
            context.warnings.append(message)
        open_database(context)
        return context
    except BaseException:
        LOGGER.exception("Startup failed")
        close_logging()
        lock.release()
        raise


def open_database(context: AppContext) -> None:
    """Check, upgrade and open the database, or record why it cannot be used."""
    path = context.paths.database
    context.problems = []
    if path.exists():
        context.problems = check_database(path)
        if context.problems:
            LOGGER.error("Database check failed: %s", "; ".join(context.problems))
            return
        if schema_version(path) != HEAD:
            try:
                create_backup(path, context.paths.backups, kind="safety", evidence=context.paths.evidence)
            except (OSError, RuntimeError) as exc:
                context.problems = [f"The backup before the upgrade failed, so nothing was changed: {exc}"]
                return
    config = DatabaseConfig.for_sqlite_path(path)
    try:
        run_migrations(config)
    except Exception as exc:  # any failure must lead to the restore screen, not to a crash
        LOGGER.exception("Upgrade failed")
        context.problems = [f"The database upgrade failed: {type(exc).__name__}"]
        return
    context.engine = create_db_engine(config)
    context.factory = create_session_factory(context.engine)
    context.sessions = SessionService(context.factory)
    context.predictions = PredictionService(context.factory)
    context.learning = LearningService(context.factory, context.predictions)
    context.evidence = EvidenceService(context.factory)
    context.recovered_sessions = recover_sessions(context.factory, context.sessions)
    if auto_backup_due(context.paths.backups):
        try:
            create_backup(path, context.paths.backups, kind="auto", evidence=context.paths.evidence)
        except OSError as exc:
            context.warnings.append(f"The daily backup failed: {exc}")
            LOGGER.error("Daily backup failed: %s", exc)
        except RuntimeError as exc:  # the full integrity check of the copy failed
            LOGGER.error("Daily backup failed: %s", exc)
            close_database(context)
            context.problems = [str(exc)]
            return
    LOGGER.info("Started; schema %s, recovered sessions %d", HEAD, len(context.recovered_sessions))


def recover_sessions(factory: sessionmaker[OrmSession], sessions: SessionService) -> list[int]:
    """Pause sessions that were active when the program ended; resuming asks about missed spins."""
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        active = [s.id for s in uow.sessions.list_all() if s.status is SessionStatus.ACTIVE]
    for session_id in active:
        sessions.pause_session(session_id)
    return active


def close_database(context: AppContext) -> None:
    """Close every connection (also before a restore)."""
    if context.engine is not None:
        context.engine.dispose()
    context.engine = context.factory = None
    context.sessions = context.predictions = context.learning = context.evidence = None


def shutdown(context: AppContext) -> None:
    """Pause sessions, save learning state, checkpoint the log and release the lock."""
    try:
        if context.engine is not None and context.sessions and context.predictions and context.factory:
            recover_sessions(context.factory, context.sessions)
            context.predictions.save_checkpoints()
            with context.engine.connect() as connection:
                raw = connection.connection.dbapi_connection
                connection.rollback()
                raw.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        LOGGER.info("Stopped")
    finally:
        close_database(context)
        close_logging()
        context.lock.release()
