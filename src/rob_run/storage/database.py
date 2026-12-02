"""Dialect-agnostic database engine, SQLite WAL setup, migrations, and backup."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session as OrmSession, sessionmaker


def default_db_path() -> Path:
    """Return the default SQLite database path under %LOCALAPPDATA% (outside OneDrive)."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / "RobRunIntelligence" / "data" / "rob_run.db"


class DatabaseConfig:
    """Database connection configuration supporting SQLite (default) or PostgreSQL."""

    def __init__(self, url: str | None = None) -> None:
        if url is None:
            db_path = default_db_path()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self.url = f"sqlite:///{db_path.as_posix()}"
        else:
            self.url = url

    @classmethod
    def for_sqlite_path(cls, path: Path) -> DatabaseConfig:
        """Create a DatabaseConfig pointing at a specific SQLite file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(url=f"sqlite:///{path.as_posix()}")


def _configure_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()


def create_db_engine(config: DatabaseConfig | None = None) -> Engine:
    """Create a SQLAlchemy Engine with SQLite WAL and foreign-key PRAGMAs enabled."""
    cfg = config or DatabaseConfig()
    engine = create_engine(cfg.url, future=True)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _configure_sqlite_pragmas)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[OrmSession]:
    """Create a SQLAlchemy sessionmaker bound to the given Engine."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def run_migrations(config: DatabaseConfig | None = None, revision: str = "head") -> None:
    """Apply Alembic migrations up to the target revision."""
    cfg = config or DatabaseConfig()
    migrations_dir = Path(__file__).resolve().parent / "migrations"
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(migrations_dir))
    alembic_cfg.set_main_option("sqlalchemy.url", cfg.url)
    command.upgrade(alembic_cfg, revision)


def downgrade_migrations(config: DatabaseConfig | None = None, revision: str = "base") -> None:
    """Revert Alembic migrations down to the target revision."""
    cfg = config or DatabaseConfig()
    migrations_dir = Path(__file__).resolve().parent / "migrations"
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(migrations_dir))
    alembic_cfg.set_main_option("sqlalchemy.url", cfg.url)
    command.downgrade(alembic_cfg, revision)


def backup_sqlite_db(source_path: Path, dest_path: Path) -> Path:
    """Perform a consistent online hot backup of a SQLite database (WAL-safe)."""
    if not source_path.exists():
        raise FileNotFoundError(f"Source database does not exist: {source_path}")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source_path) as src_conn, sqlite3.connect(dest_path) as dst_conn:
        src_conn.backup(dst_conn)
    return dest_path
