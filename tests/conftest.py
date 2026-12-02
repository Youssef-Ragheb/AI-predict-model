"""Shared fixtures: a migrated throwaway database and the services on it."""

from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from rob_run.domain.wheels import GameRuleConfig
from rob_run.prediction.service import PredictionService
from rob_run.sessions.service import SessionService
from rob_run.storage.database import DatabaseConfig, create_db_engine, create_session_factory, run_migrations


@dataclass
class Ledger:
    path: Path
    engine: Engine
    factory: sessionmaker
    sessions: SessionService
    predictions: PredictionService

    def start(self, name="S", config=None, **kwargs):
        session = self.sessions.create_session(name, config or GameRuleConfig.default_european(), **kwargs)
        self.sessions.start_session(session.id)
        return session

    def rows(self, sql):
        with self.engine.connect() as conn:
            return [tuple(r) for r in conn.exec_driver_sql(sql).fetchall()]

    def reopen(self):
        """Simulate an application restart."""
        self.engine.dispose()
        self.engine = create_db_engine(DatabaseConfig.for_sqlite_path(self.path))
        self.factory = create_session_factory(self.engine)
        self.sessions = SessionService(self.factory)
        self.predictions = PredictionService(self.factory)


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "ledger.db"
    cfg = DatabaseConfig.for_sqlite_path(path)
    run_migrations(cfg)
    engine = create_db_engine(cfg)
    factory = create_session_factory(engine)
    item = Ledger(path, engine, factory, SessionService(factory), PredictionService(factory))
    yield item
    item.engine.dispose()
