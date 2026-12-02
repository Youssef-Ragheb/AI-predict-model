"""Stores backtest results in their own append-only tables."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession, sessionmaker

from rob_run.backtesting.report import BacktestReport
from rob_run.storage.orm import BacktestMetricRow, BacktestRunRow
from rob_run.storage.repositories import SqlAlchemyUnitOfWork


def save_report(
    factory: sessionmaker[OrmSession], *, kind: str, model_name: str, config: dict[str, Any], report: BacktestReport
) -> int:
    """Append one finished backtest and return its id."""
    with SqlAlchemyUnitOfWork(factory) as uow:
        run = BacktestRunRow(kind=kind, model_name=model_name, label=report.label, config_json=config)
        uow.db.add(run)
        uow.db.flush()
        for target, t in report.targets.items():
            rows: list[tuple[str, float, float | None, tuple[float, float] | None]] = [
                ("log_loss", t.log_loss, t.baseline_log_loss, None),
                ("brier", t.brier, t.baseline_brier, None),
                ("gain", t.gain, 0.0, t.gain_interval),
            ]
            rows += [(f"top_{k}", v, t.baseline_top_k[k], None) for k, v in t.top_k.items()]
            for metric, value, baseline, interval in rows:
                uow.db.add(
                    BacktestMetricRow(
                        run_id=run.id,
                        target_type=target,
                        metric=metric,
                        spins=t.spins,
                        value=value,
                        baseline=baseline,
                        low=interval[0] if interval else None,
                        high=interval[1] if interval else None,
                    )
                )
        uow.commit()
        return run.id


def list_runs(factory: sessionmaker[OrmSession]) -> list[tuple[BacktestRunRow, list[BacktestMetricRow]]]:
    """Return every stored backtest, newest first."""
    with SqlAlchemyUnitOfWork(factory, read_only=True) as uow:
        runs = list(uow.db.scalars(select(BacktestRunRow).order_by(BacktestRunRow.id.desc())))
        return [
            (run, list(uow.db.scalars(select(BacktestMetricRow).where(BacktestMetricRow.run_id == run.id))))
            for run in runs
        ]
