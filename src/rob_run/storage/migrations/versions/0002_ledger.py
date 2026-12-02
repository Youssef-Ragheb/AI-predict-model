"""Append-only ledger: wheel identities, slots, corrections, prediction sets, triggers.

Revision ID: 0002_ledger
Revises: 0001_initial_schema
Create Date: 2026-12-02
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json

from alembic import op
import sqlalchemy as sa

revision: str = "0002_ledger"
down_revision: str | None = "0001_initial_schema"
branch_labels: tuple[str, ...] | None = None
depends_on: str | None = None

APPEND_ONLY = (
    "rule_configs",
    "wheel_identities",
    "raw_observations",
    "spin_slots",
    "spin_outcomes",
    "slot_resolutions",
    "outcome_corrections",
    "model_versions",
    "prediction_sets",
    "predictions",
    "prediction_status_events",
    "evaluations",
    "evaluation_revisions",
    "audit_events",
)

GUARDS = {
    "slot_resolutions_match": (
        "slot_resolutions",
        """NEW.kind = 'OUTCOME' AND NOT EXISTS (
            SELECT 1 FROM spin_slots s JOIN spin_outcomes o ON o.id = NEW.outcome_id
            WHERE s.id = NEW.slot_id AND s.session_id = o.session_id
              AND s.sequence_index = o.sequence_index)""",
        "outcome does not match slot",
    ),
    # Slots resolve in order, so "the last slot is resolved" means "all slots are resolved".
    "slot_resolutions_in_order": (
        "slot_resolutions",
        """EXISTS (SELECT 1 FROM spin_slots s
              JOIN spin_slots prev ON prev.session_id = s.session_id
               AND prev.sequence_index = (SELECT MAX(x.sequence_index) FROM spin_slots x
                   WHERE x.session_id = s.session_id AND x.sequence_index < s.sequence_index)
              LEFT JOIN slot_resolutions r ON r.slot_id = prev.id
              WHERE s.id = NEW.slot_id AND r.id IS NULL)""",
        "an earlier slot is still open",
    ),
    "spin_slots_contiguous": (
        "spin_slots",
        """NEW.sequence_index <> 1 + COALESCE((SELECT MAX(s.sequence_index)
              FROM spin_slots s WHERE s.session_id = NEW.session_id), 0)""",
        "slots must be reserved in order",
    ),
    "prediction_sets_before_outcome": (
        "prediction_sets",
        """EXISTS (SELECT 1 FROM spin_slots s WHERE s.session_id = NEW.session_id
              AND s.sequence_index >= NEW.target_sequence_index)
           OR NEW.target_sequence_index <> 1 + COALESCE((SELECT MAX(s.sequence_index)
              FROM spin_slots s WHERE s.session_id = NEW.session_id), 0)
           OR EXISTS (SELECT 1 FROM spin_slots s LEFT JOIN slot_resolutions r ON r.slot_id = s.id
              WHERE s.session_id = NEW.session_id AND r.id IS NULL
                AND s.sequence_index = NEW.target_sequence_index - 1)""",
        "prediction target is not the next open spin",
    ),
    "predictions_before_outcome": (
        "predictions",
        """EXISTS (SELECT 1 FROM prediction_sets p JOIN spin_slots s
              ON s.session_id = p.session_id AND s.sequence_index >= p.target_sequence_index
              WHERE p.id = NEW.prediction_set_id)""",
        "prediction target already reserved",
    ),
    "evaluations_match_target": (
        "evaluations",
        """NOT EXISTS (SELECT 1 FROM predictions p
              JOIN prediction_sets ps ON ps.id = p.prediction_set_id
              JOIN spin_outcomes o ON o.id = NEW.actual_outcome_id
              WHERE p.id = NEW.prediction_id AND o.session_id = ps.session_id
                AND o.sequence_index = ps.target_sequence_index)
           OR EXISTS (SELECT 1 FROM predictions p JOIN prediction_status_events e
              ON e.prediction_set_id = p.prediction_set_id WHERE p.id = NEW.prediction_id)""",
        "evaluation does not match prediction target",
    ),
    "status_events_not_evaluated": (
        "prediction_status_events",
        """EXISTS (SELECT 1 FROM predictions p JOIN evaluations e ON e.prediction_id = p.id
              WHERE p.prediction_set_id = NEW.prediction_set_id)""",
        "prediction already evaluated",
    ),
    "evaluation_revisions_match": (
        "evaluation_revisions",
        """NOT EXISTS (SELECT 1 FROM evaluations e JOIN outcome_corrections c
              ON c.outcome_id = e.actual_outcome_id
              WHERE e.id = NEW.evaluation_id AND c.id = NEW.correction_id)""",
        "revision does not match correction",
    ),
}


def _create_triggers() -> None:
    for table in APPEND_ONLY:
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


def _drop_triggers() -> None:
    for table in APPEND_ONLY:
        for verb in ("update", "delete"):
            op.execute(f"DROP TRIGGER IF EXISTS {table}_no_{verb}")
    for name in GUARDS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")


def _now() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)


def _fingerprint(config: dict) -> str:
    """Frozen copy of rob_run.domain.wheels.wheel_fingerprint for this revision."""
    order = list(config["clockwise_order"])
    colours = dict(zip(config["labels"], config["colours"]))
    start = order.index(min(order))
    ring = [[label, colours[label]] for label in order[start:] + order[:start]]
    return hashlib.sha256(json.dumps(ring, separators=(",", ":")).encode()).hexdigest()


def _rebuild(name: str, columns: list, copy: str, *constraints: sa.Constraint) -> None:
    op.create_table(f"{name}_new", *columns, *constraints)
    op.execute(f"INSERT INTO {name}_new ({copy}) SELECT {copy} FROM {name}")
    op.drop_table(name)
    op.rename_table(f"{name}_new", name)


def _rebuild_evidence(observation_rule: str, outcome_rule: str) -> None:
    _rebuild(
        "raw_observations",
        [
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("session_id", sa.Integer(), sa.ForeignKey("sessions.id", ondelete=observation_rule), nullable=False),
            sa.Column("source_type", sa.String(32), nullable=False),
            sa.Column("image_path", sa.String(512), nullable=True),
            sa.Column("raw_ocr_text", sa.String(64), nullable=True),
            sa.Column("confidence", sa.Float(), nullable=True),
            sa.Column("review_status", sa.String(32), nullable=False),
            sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        ],
        "id, session_id, source_type, image_path, raw_ocr_text, confidence, review_status, captured_at",
    )
    _rebuild(
        "spin_outcomes",
        [
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("session_id", sa.Integer(), sa.ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column(
                "raw_observation_id",
                sa.Integer(),
                sa.ForeignKey("raw_observations.id", ondelete=outcome_rule),
                nullable=True,
            ),
            sa.Column("sequence_index", sa.Integer(), nullable=False),
            sa.Column("label", sa.String(8), nullable=False),
            sa.Column("parity", sa.String(8), nullable=False),
            sa.Column("source", sa.String(32), nullable=False),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        ],
        "id, session_id, raw_observation_id, sequence_index, label, parity, source, recorded_at",
        sa.UniqueConstraint("session_id", "sequence_index", name="uq_session_sequence"),
    )


def _backfill() -> None:
    bind = op.get_bind()
    stamp = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="microseconds")
    identity: dict[str, int] = {}
    rows = bind.execute(
        sa.text("SELECT s.id, c.config_json FROM sessions s JOIN rule_configs c ON c.id = s.rule_config_id ORDER BY s.id")
    ).fetchall()
    for session_id, raw in rows:
        config = json.loads(raw)
        print_ = _fingerprint(config)
        if print_ not in identity:
            bind.execute(
                sa.text(
                    "INSERT INTO wheel_identities (name, game_name, fingerprint, predecessor_id, created_at) "
                    "VALUES (:n, 'Unspecified', :f, NULL, :t)"
                ),
                {"n": f"legacy {config['wheel_kind']} {print_[:8]}", "f": print_, "t": stamp},
            )
            identity[print_] = bind.execute(sa.text("SELECT last_insert_rowid()")).scalar_one()
        bind.execute(
            sa.text("UPDATE sessions SET wheel_identity_id = :w WHERE id = :s"),
            {"w": identity[print_], "s": session_id},
        )
    op.execute(
        "INSERT INTO spin_slots (session_id, sequence_index, origin, reserved_at) "
        "SELECT session_id, sequence_index, 'backfill', recorded_at FROM spin_outcomes ORDER BY id"
    )
    op.execute(
        "INSERT INTO slot_resolutions (slot_id, kind, outcome_id, reason, created_at) "
        "SELECT s.id, 'OUTCOME', o.id, NULL, o.recorded_at FROM spin_outcomes o JOIN spin_slots s "
        "ON s.session_id = o.session_id AND s.sequence_index = o.sequence_index ORDER BY o.id"
    )


def upgrade() -> None:
    op.create_table(
        "wheel_identities",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("game_name", sa.String(128), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("predecessor_id", sa.Integer(), sa.ForeignKey("wheel_identities.id", ondelete="RESTRICT")),
        _now(),
        sa.UniqueConstraint("game_name", "name", "fingerprint", name="uq_wheel_identity"),
    )
    # Alembic cannot add a column with a foreign key on SQLite; plain SQL can.
    op.execute(
        "ALTER TABLE sessions ADD COLUMN wheel_identity_id INTEGER "
        "REFERENCES wheel_identities (id) ON DELETE RESTRICT"
    )
    op.add_column("sessions", sa.Column("game_version", sa.String(64), nullable=True))
    op.add_column("sessions", sa.Column("event_started_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_sessions_wheel", "sessions", ["wheel_identity_id"])

    _rebuild_evidence("RESTRICT", "RESTRICT")

    op.create_table(
        "spin_slots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("session_id", "sequence_index", name="uq_slot_sequence"),
    )
    op.create_table(
        "slot_resolutions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("slot_id", sa.Integer(), sa.ForeignKey("spin_slots.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("outcome_id", sa.Integer(), sa.ForeignKey("spin_outcomes.id", ondelete="RESTRICT"), unique=True),
        sa.Column("reason", sa.String(256)),
        _now(),
        sa.CheckConstraint("kind IN ('OUTCOME','MISSED','GAP')", name="ck_resolution_kind"),
        sa.CheckConstraint("(kind = 'OUTCOME') = (outcome_id IS NOT NULL)", name="ck_resolution_outcome"),
    )
    op.create_table(
        "outcome_corrections",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("outcome_id", sa.Integer(), sa.ForeignKey("spin_outcomes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("old_label", sa.String(8), nullable=False),
        sa.Column("new_label", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(256), nullable=False),
        sa.Column("author", sa.String(64), nullable=False),
        sa.Column("raw_observation_id", sa.Integer(), sa.ForeignKey("raw_observations.id", ondelete="RESTRICT")),
        _now(),
    )
    op.create_index("ix_corrections_outcome", "outcome_corrections", ["outcome_id"])
    op.create_table(
        "prediction_sets",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("wheel_identity_id", sa.Integer(), sa.ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("model_version_id", sa.Integer(), sa.ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("target_sequence_index", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("cutoff_resolution_id", sa.Integer(), sa.ForeignKey("slot_resolutions.id", ondelete="RESTRICT")),
        sa.Column("cutoff_outcome_id", sa.Integer(), sa.ForeignKey("spin_outcomes.id", ondelete="RESTRICT")),
        sa.Column("cutoff_correction_id", sa.Integer(), sa.ForeignKey("outcome_corrections.id", ondelete="RESTRICT")),
        sa.Column("history_hash", sa.String(64), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=False),
        sa.Column("timing", sa.String(32), nullable=False),
        sa.Column("evidence_status", sa.String(64), nullable=False),
        sa.Column("limitations_json", sa.JSON(), nullable=False),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("session_id", "target_sequence_index", "model_version_id", "role", name="uq_prediction_set"),
        sa.CheckConstraint("role IN ('OFFICIAL','SHADOW')", name="ck_prediction_role"),
        sa.CheckConstraint("timing IN ('CAPTURE_VERIFIED','SELF_REPORTED')", name="ck_prediction_timing"),
    )
    op.create_index(
        "uq_official_per_slot",
        "prediction_sets",
        ["session_id", "target_sequence_index"],
        unique=True,
        sqlite_where=sa.text("role = 'OFFICIAL'"),
    )
    op.execute(
        "ALTER TABLE predictions ADD COLUMN prediction_set_id INTEGER "
        "REFERENCES prediction_sets (id) ON DELETE RESTRICT"
    )
    op.add_column("predictions", sa.Column("baseline_json", sa.JSON(), nullable=True))
    op.create_index("uq_prediction_target", "predictions", ["prediction_set_id", "target_type"], unique=True)
    op.create_table(
        "prediction_status_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("prediction_set_id", sa.Integer(), sa.ForeignKey("prediction_sets.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(256)),
        _now(),
        sa.CheckConstraint("status IN ('TARGET_MISSED','TARGET_GAP','SESSION_ENDED')", name="ck_prediction_status"),
    )
    for name in ("baseline_log_loss", "baseline_brier"):
        op.add_column("evaluations", sa.Column(name, sa.Float(), nullable=True))
    op.add_column("evaluations", sa.Column("details_json", sa.JSON(), nullable=True))
    op.create_index("ix_evaluations_outcome", "evaluations", ["actual_outcome_id"])
    op.create_table(
        "evaluation_revisions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("evaluation_id", sa.Integer(), sa.ForeignKey("evaluations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("correction_id", sa.Integer(), sa.ForeignKey("outcome_corrections.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("log_loss", sa.Float(), nullable=False),
        sa.Column("brier_score", sa.Float(), nullable=False),
        sa.Column("is_hit", sa.Boolean(), nullable=False),
        sa.Column("baseline_log_loss", sa.Float(), nullable=False),
        sa.Column("baseline_brier", sa.Float(), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        _now(),
        sa.UniqueConstraint("evaluation_id", "correction_id", name="uq_evaluation_revision"),
    )
    _backfill()
    _create_triggers()
    broken = op.get_bind().execute(sa.text("PRAGMA foreign_key_check")).fetchall()
    if broken:
        raise RuntimeError(f"foreign key check failed after migration: {broken[:5]}")


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "wheel_identities", "spin_slots", "slot_resolutions", "outcome_corrections",
        "prediction_sets", "prediction_status_events", "evaluation_revisions",
    ):
        if bind.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError(f"Downgrade would discard rows in {table}; restore a backup instead.")
    _drop_triggers()
    op.drop_table("evaluation_revisions")
    op.drop_index("ix_evaluations_outcome", "evaluations")
    for name in ("details_json", "baseline_brier", "baseline_log_loss"):
        op.drop_column("evaluations", name)
    op.drop_table("prediction_status_events")
    op.drop_index("uq_prediction_target", "predictions")
    op.drop_column("predictions", "baseline_json")
    with op.batch_alter_table("predictions") as batch:
        batch.drop_column("prediction_set_id")
    op.drop_table("prediction_sets")
    op.drop_table("outcome_corrections")
    op.drop_table("slot_resolutions")
    op.drop_table("spin_slots")
    _rebuild_evidence("CASCADE", "SET NULL")
    op.drop_index("ix_sessions_wheel", "sessions")
    with op.batch_alter_table("sessions") as batch:
        for name in ("event_started_at", "game_version", "wheel_identity_id"):
            batch.drop_column(name)
    op.drop_table("wheel_identities")
