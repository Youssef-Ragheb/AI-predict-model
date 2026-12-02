"""Observation: capture sessions, ROI profiles, review, permission and OCR validation.

Revision ID: 0005_observation
Revises: 0004_learning
Create Date: 2026-12-02
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "0005_observation"
down_revision: str | None = "0004_learning"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None

TABLES = (
    "roi_profiles",
    "capture_sessions",
    "observation_slots",
    "review_events",
    "capture_permissions",
    "ocr_validation_runs",
)
COLUMNS = ("capture_session_id", "crop_sha256", "reason_code", "details_json")

# An observation is open until it has a slot or was dismissed. Rows from before this revision
# have no capture session and are never open.
OPEN = """o.capture_session_id IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM observation_slots l WHERE l.observation_id = o.id)
    AND NOT EXISTS (SELECT 1 FROM review_events e WHERE e.observation_id = o.id
                    AND e.action IN ('NOT_A_RESULT', 'NO_MISS'))"""

GUARDS = {
    # Decision R3: no prediction while a detected result waits for review.
    "prediction_sets_no_open_observation": (
        "prediction_sets",
        f"EXISTS (SELECT 1 FROM raw_observations o WHERE o.session_id = NEW.session_id AND {OPEN})",
        "a detected result still needs review",
    ),
    # Decision R6: results commit in the order they were observed.
    "observation_slots_in_order": (
        "observation_slots",
        f"""EXISTS (SELECT 1 FROM raw_observations o, raw_observations mine
            WHERE mine.id = NEW.observation_id AND o.session_id = mine.session_id
              AND o.id < mine.id AND {OPEN})""",
        "an earlier observation is still open",
    ),
    # A result may not overtake an open observation, whatever its source.
    "spin_slots_behind_observations": (
        "spin_slots",
        f"""NEW.origin <> 'observation' AND EXISTS (
            SELECT 1 FROM raw_observations o WHERE o.session_id = NEW.session_id AND {OPEN})""",
        "a detected result must be reviewed first",
    ),
    # Unattended OCR needs a passed validation of at least 300 unseen images for its ROI profile.
    "ocr_auto_needs_validation": (
        "spin_outcomes",
        """NEW.source = 'ocr_auto' AND NOT EXISTS (
            SELECT 1 FROM raw_observations o
            JOIN capture_sessions c ON c.id = o.capture_session_id
            JOIN ocr_validation_runs v ON v.roi_profile_id = c.roi_profile_id
            WHERE o.id = NEW.raw_observation_id AND v.images >= 300 AND v.false_accepts = 0
              AND v.id = (SELECT MAX(id) FROM ocr_validation_runs WHERE roi_profile_id = c.roi_profile_id))""",
        "automatic OCR results need a passed validation of 300 unseen images",
    ),
    # Decision R18: the live source needs a recorded permission for its game.
    "live_capture_needs_permission": (
        "capture_sessions",
        """NEW.source_kind = 'live' AND COALESCE((
            SELECT p.granted FROM capture_permissions p
            JOIN sessions s ON s.id = NEW.session_id
            JOIN wheel_identities w ON w.id = s.wheel_identity_id
            WHERE p.game_name = w.game_name ORDER BY p.id DESC LIMIT 1), 0) = 0""",
        "live capture is not permitted for this game",
    ),
}


def _id() -> sa.Column:
    return sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True)


def _fk(name: str, target: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Integer(), sa.ForeignKey(f"{target}.id", ondelete="RESTRICT"), nullable=nullable)


def _created() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)


def upgrade() -> None:
    op.create_table(
        "roi_profiles",
        _id(),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("game_name", sa.String(128), nullable=False),
        sa.Column("params_json", sa.JSON(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        _created(),
    )
    op.create_table(
        "capture_sessions",
        _id(),
        _fk("session_id", "sessions"),
        _fk("roi_profile_id", "roi_profiles", nullable=True),
        sa.Column("source_kind", sa.String(16), nullable=False),
        sa.Column("description", sa.String(256), nullable=False),
        _created(),
        sa.CheckConstraint("source_kind IN ('image','folder','recording','live')", name="ck_capture_source"),
    )
    op.execute(
        "ALTER TABLE raw_observations ADD COLUMN capture_session_id INTEGER "
        "REFERENCES capture_sessions (id) ON DELETE RESTRICT"
    )
    op.add_column("raw_observations", sa.Column("crop_sha256", sa.String(64), nullable=True))
    op.add_column("raw_observations", sa.Column("reason_code", sa.String(32), nullable=True))
    op.add_column("raw_observations", sa.Column("details_json", sa.JSON(), nullable=True))
    op.create_index("ix_raw_observations_session", "raw_observations", ["session_id", "id"])
    op.create_table(
        "observation_slots",
        _id(),
        _fk("observation_id", "raw_observations"),
        _fk("slot_id", "spin_slots"),
        _created(),
        sa.UniqueConstraint("slot_id", name="uq_observation_slot"),
    )
    op.create_index("ix_observation_slots_observation", "observation_slots", ["observation_id"])
    op.create_table(
        "review_events",
        _id(),
        _fk("observation_id", "raw_observations"),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("label", sa.String(8), nullable=True),
        sa.Column("count", sa.Integer(), nullable=True),
        sa.Column("author", sa.String(64), nullable=False),
        sa.Column("reason", sa.String(256), nullable=True),
        _created(),
        sa.UniqueConstraint("observation_id", name="uq_review_observation"),
        sa.CheckConstraint(
            "action IN ('CONFIRMED','CORRECTED','MISSED','NOT_A_RESULT','NO_MISS','MISSED_N','GAP')",
            name="ck_review_action",
        ),
        sa.CheckConstraint("(action IN ('CONFIRMED','CORRECTED')) = (label IS NOT NULL)", name="ck_review_label"),
        sa.CheckConstraint("(action = 'MISSED_N') = (count IS NOT NULL)", name="ck_review_count"),
    )
    op.create_table(
        "capture_permissions",
        _id(),
        sa.Column("game_name", sa.String(128), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("basis", sa.String(512), nullable=False),
        sa.Column("confirmed_by", sa.String(64), nullable=False),
        _created(),
    )
    op.create_table(
        "ocr_validation_runs",
        _id(),
        _fk("roi_profile_id", "roi_profiles"),
        sa.Column("images", sa.Integer(), nullable=False),
        sa.Column("accepted", sa.Integer(), nullable=False),
        sa.Column("false_accepts", sa.Integer(), nullable=False),
        sa.Column("correct", sa.Integer(), nullable=False),
        sa.Column("dataset_sha256", sa.String(64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        _created(),
    )
    for table in TABLES:
        for verb in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{verb.lower()} BEFORE {verb} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
            )
    for name, (table, condition, message) in GUARDS.items():
        op.execute(
            f"CREATE TRIGGER {name} BEFORE INSERT ON {table} WHEN {condition} "
            f"BEGIN SELECT RAISE(ABORT, '{message}'); END"
        )


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        if bind.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError(f"Downgrade would discard rows in {table}; restore a backup instead.")
    for name in GUARDS:
        op.execute(f"DROP TRIGGER {name}")
    for table in TABLES:
        for verb in ("update", "delete"):
            op.execute(f"DROP TRIGGER {table}_no_{verb}")
    op.drop_index("ix_raw_observations_session", "raw_observations")
    with op.batch_alter_table("raw_observations") as batch:  # rebuilds the table without its triggers
        for column in COLUMNS:
            batch.drop_column(column)
    for verb in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER raw_observations_no_{verb.lower()} BEFORE {verb} ON raw_observations "
            "BEGIN SELECT RAISE(ABORT, 'raw_observations is append-only'); END"
        )
    for table in reversed(TABLES):
        op.drop_table(table)
