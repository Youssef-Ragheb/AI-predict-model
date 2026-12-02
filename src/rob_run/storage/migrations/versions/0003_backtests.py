"""Backtest runs, their metrics and evidence snapshots.

Revision ID: 0003_backtests
Revises: 0002_ledger
Create Date: 2026-12-02
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "0003_backtests"
down_revision: str | None = "0002_ledger"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None

TABLES = ("backtest_runs", "backtest_metrics", "evidence_snapshots")


def upgrade() -> None:
    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("label", sa.String(128), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "backtest_metrics",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("backtest_runs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("metric", sa.String(32), nullable=False),
        sa.Column("spins", sa.Integer(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("baseline", sa.Float()),
        sa.Column("low", sa.Float()),
        sa.Column("high", sa.Float()),
        sa.UniqueConstraint("run_id", "target_type", "metric", name="uq_backtest_metric"),
    )
    op.create_table(
        "evidence_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("wheel_identity_id", sa.Integer(), sa.ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("timing", sa.String(32), nullable=False),
        sa.Column("evaluated", sa.Integer(), nullable=False),
        sa.Column("log_e", sa.Float(), nullable=False),
        sa.Column("mean_gain", sa.Float()),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for table in TABLES:
        for verb in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{verb.lower()} BEFORE {verb} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
            )


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError(f"Downgrade would discard rows in {table}; restore a backup instead.")
    for table in reversed(TABLES):
        op.drop_table(table)
