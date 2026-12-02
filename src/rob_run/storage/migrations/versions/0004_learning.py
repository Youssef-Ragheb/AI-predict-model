"""Training runs, artifacts, champion/challenger, drift and learning checkpoints.

Revision ID: 0004_learning
Revises: 0003_backtests
Create Date: 2026-12-02
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "0004_learning"
down_revision: str | None = "0003_backtests"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None

TABLES = (
    "training_runs",
    "model_artifacts",
    "shadow_comparisons",
    "comparison_results",
    "champion_events",
    "drift_events",
    "learning_checkpoints",
)


def _id() -> sa.Column:
    return sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True)


def _fk(name: str, target: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Integer(), sa.ForeignKey(f"{target}.id", ondelete="RESTRICT"), nullable=nullable)


def _created() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)


def upgrade() -> None:
    op.create_table(
        "training_runs",
        _id(),
        _fk("wheel_identity_id", "wheel_identities"),
        sa.Column("model_name", sa.String(128), nullable=False),
        _fk("model_version_id", "model_versions", nullable=True),
        sa.Column("cutoff_resolution_id", sa.Integer(), nullable=False),
        sa.Column("cutoff_correction_id", sa.Integer(), nullable=False),
        sa.Column("history_hash", sa.String(64), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(256), nullable=False),
        sa.Column("summary_json", sa.JSON(), nullable=False),
        _created(),
    )
    op.create_table(
        "model_artifacts",
        _id(),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("payload", sa.Text(), nullable=False),
        _created(),
    )
    op.create_table(
        "shadow_comparisons",
        _id(),
        _fk("wheel_identity_id", "wheel_identities"),
        _fk("challenger_id", "model_versions"),
        _fk("champion_id", "model_versions"),
        sa.Column("horizon", sa.Integer(), nullable=False),
        sa.Column("after_prediction_set_id", sa.Integer(), nullable=False),
        _created(),
        sa.CheckConstraint("challenger_id <> champion_id", name="ck_comparison_distinct"),
    )
    op.create_table(
        "comparison_results",
        _id(),
        sa.Column(
            "comparison_id",
            sa.Integer(),
            sa.ForeignKey("shadow_comparisons.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        _created(),
    )
    op.create_table(
        "champion_events",
        _id(),
        _fk("wheel_identity_id", "wheel_identities"),
        _fk("model_version_id", "model_versions"),
        sa.Column("action", sa.String(16), nullable=False),
        _fk("comparison_id", "shadow_comparisons", nullable=True),
        sa.Column("reason", sa.String(256), nullable=False),
        sa.Column("confirmed_by", sa.String(64), nullable=False),
        _created(),
        sa.CheckConstraint("action IN ('INITIAL','PROMOTED','ROLLED_BACK')", name="ck_champion_action"),
    )
    op.create_table(
        "drift_events",
        _id(),
        _fk("wheel_identity_id", "wheel_identities"),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("resolution_id", sa.Integer(), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        _created(),
        sa.CheckConstraint("kind IN ('ALARM','RESET')", name="ck_drift_kind"),
    )
    op.create_table(
        "learning_checkpoints",
        _id(),
        _fk("wheel_identity_id", "wheel_identities"),
        sa.Column("model_key_sha256", sa.String(64), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        _created(),
    )
    for table in TABLES:
        for verb in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{verb.lower()} BEFORE {verb} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
            )
    # A promotion needs a comparison that passed for exactly this challenger and wheel.
    op.execute(
        "CREATE TRIGGER champion_promotion_passed BEFORE INSERT ON champion_events "
        "WHEN NEW.action = 'PROMOTED' AND NOT EXISTS (SELECT 1 FROM shadow_comparisons c "
        "JOIN comparison_results r ON r.comparison_id = c.id WHERE c.id = NEW.comparison_id "
        "AND r.passed = 1 AND c.challenger_id = NEW.model_version_id "
        "AND c.wheel_identity_id = NEW.wheel_identity_id) "
        "BEGIN SELECT RAISE(ABORT, 'promotion needs a passed comparison'); END"
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError(f"Downgrade would discard rows in {table}; restore a backup instead.")
    for table in reversed(TABLES):
        op.drop_table(table)
