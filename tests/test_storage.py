"""Tests for SQLite WAL mode, foreign keys, Alembic migrations, rollback, and backup."""

from pathlib import Path
import sqlite3

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from rob_run.domain.wheels import GameRuleConfig, classify_parity
from rob_run.sessions.service import SessionService
from rob_run.storage.database import (
    DatabaseConfig,
    backup_sqlite_db,
    create_db_engine,
    create_session_factory,
    downgrade_migrations,
    run_migrations,
)
from rob_run.storage.orm import SessionRow, SpinOutcomeRow
from rob_run.storage.repositories import SqlAlchemyUnitOfWork


def test_alembic_upgrade_from_empty_db_and_pragmas(tmp_path: Path) -> None:
    db_path = tmp_path / "test_wal.db"
    cfg = DatabaseConfig.for_sqlite_path(db_path)
    run_migrations(cfg)

    engine = create_db_engine(cfg)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        expected = {
            "rule_configs",
            "sessions",
            "raw_observations",
            "spin_outcomes",
            "model_versions",
            "predictions",
            "evaluations",
            "audit_events",
            "alembic_version",
        }
        assert expected.issubset(tables)

        with engine.connect() as conn:
            journal_mode = conn.execute(text("PRAGMA journal_mode;")).scalar_one()
            fk_enabled = conn.execute(text("PRAGMA foreign_keys;")).scalar_one()
            assert str(journal_mode).lower() == "wal"
            assert fk_enabled == 1
    finally:
        engine.dispose()


def test_foreign_key_enforcement(tmp_path: Path) -> None:
    db_path = tmp_path / "test_fk.db"
    cfg = DatabaseConfig.for_sqlite_path(db_path)
    run_migrations(cfg)
    engine = create_db_engine(cfg)
    factory = create_session_factory(engine)
    try:
        with factory() as db:
            db.add(
                SessionRow(
                    name="Orphan",
                    rule_config_id=99999,
                    status="created",
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
    finally:
        engine.dispose()


def test_transaction_rollback_and_hot_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "test_tx.db"
    backup_path = tmp_path / "backups" / "backup.db"
    cfg = DatabaseConfig.for_sqlite_path(db_path)
    run_migrations(cfg)
    engine = create_db_engine(cfg)
    factory = create_session_factory(engine)

    try:
        with pytest.raises(RuntimeError):
            with SqlAlchemyUnitOfWork(factory) as uow:
                uow.rule_configs.create(GameRuleConfig.default_european("RolledBack"))
                raise RuntimeError("Force rollback")

        with SqlAlchemyUnitOfWork(factory) as uow:
            assert uow.rule_configs.get(1) is None
            cfg_id, _ = uow.rule_configs.create(GameRuleConfig.default_european("Committed"))
            uow.commit()
            assert cfg_id == 1

        result_path = backup_sqlite_db(db_path, backup_path)
        assert result_path.exists()
        with sqlite3.connect(result_path) as conn:
            count = conn.execute("SELECT COUNT(*) FROM rule_configs;").fetchone()[0]
            assert count == 1
    finally:
        engine.dispose()


def test_alembic_downgrade_and_reupgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "test_downgrade.db"
    cfg = DatabaseConfig.for_sqlite_path(db_path)
    run_migrations(cfg, "head")
    downgrade_migrations(cfg, "base")
    engine = create_db_engine(cfg)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "sessions" not in tables
    finally:
        engine.dispose()

    run_migrations(cfg, "head")
    engine = create_db_engine(cfg)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"rule_configs", "sessions", "spin_outcomes", "audit_events"}.issubset(tables)
    finally:
        engine.dispose()


def test_unique_sequence_index_and_restrict_delete(tmp_path: Path) -> None:
    db_path = tmp_path / "test_constraints.db"
    cfg = DatabaseConfig.for_sqlite_path(db_path)
    run_migrations(cfg)
    engine = create_db_engine(cfg)
    factory = create_session_factory(engine)
    try:
        svc = SessionService(factory)
        s = svc.create_session("Constraints", GameRuleConfig.default_european())
        svc.start_session(s.id)
        svc.record_manual_spin(s.id, "0")

        # Duplicate (session_id, sequence_index=1) must fail
        with factory() as db:
            db.add(
                SpinOutcomeRow(
                    session_id=s.id,
                    sequence_index=1,
                    label="1",
                    parity=classify_parity("1").value,
                    source="manual",
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

        # Deleting a session with recorded spin_outcomes must fail (ondelete="RESTRICT")
        with factory() as db:
            row = db.get(SessionRow, s.id)
            db.delete(row)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
    finally:
        engine.dispose()
