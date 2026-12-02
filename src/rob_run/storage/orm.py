"""SQLAlchemy 2.x ORM schema using dialect-agnostic SQL types."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator[datetime]):
    """Store aware datetimes as UTC and return them aware (SQLite drops the timezone)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Timestamps must be timezone-aware.")
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return None if value is None else value.replace(tzinfo=timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ROB RUN ORM models."""


class RuleConfigRow(Base):
    """Persisted roulette rule and wheel-sector configuration."""

    __tablename__ = "rule_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    wheel_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class SessionRow(Base):
    """Recording session with mutable lifecycle state and immutable rule binding."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_config_id: Mapped[int] = mapped_column(
        ForeignKey("rule_configs.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    wheel_identity_id: Mapped[int | None] = mapped_column(
        ForeignKey("wheel_identities.id", ondelete="RESTRICT"), index=False, nullable=True
    )
    game_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class RawObservationRow(Base):
    """Append-only raw observation behind an outcome."""

    __tablename__ = "raw_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    image_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    raw_ocr_text: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_status: Mapped[str] = mapped_column(String(32), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    capture_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("capture_sessions.id", ondelete="RESTRICT"), nullable=True
    )
    crop_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class SpinOutcomeRow(Base):
    """Append-only validated roulette spin outcome."""

    __tablename__ = "spin_outcomes"
    __table_args__ = (UniqueConstraint("session_id", "sequence_index", name="uq_session_sequence"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False
    )
    raw_observation_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_observations.id", ondelete="RESTRICT"), nullable=True
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(8), nullable=False)
    parity: Mapped[str] = mapped_column(String(8), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class ModelVersionRow(Base):
    """Append-only registered model version."""

    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version_tag: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    artifact_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    artifact_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    is_champion: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class PredictionRow(Base):
    """Append-only prediction for one target of a prediction set."""

    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False
    )
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    cutoff_outcome_id: Mapped[int | None] = mapped_column(
        ForeignKey("spin_outcomes.id", ondelete="RESTRICT"), nullable=True
    )
    probabilities_json: Mapped[dict[str, float]] = mapped_column(JSON, nullable=False)
    entropy: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    prediction_set_id: Mapped[int | None] = mapped_column(
        ForeignKey("prediction_sets.id", ondelete="RESTRICT"), nullable=True
    )
    baseline_json: Mapped[dict[str, float] | None] = mapped_column(JSON, nullable=True)


class EvaluationRow(Base):
    """Append-only original evaluation of one prediction."""

    __tablename__ = "evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("predictions.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    actual_outcome_id: Mapped[int] = mapped_column(
        ForeignKey("spin_outcomes.id", ondelete="RESTRICT"), nullable=False
    )
    log_loss: Mapped[float] = mapped_column(Float, nullable=False)
    brier_score: Mapped[float] = mapped_column(Float, nullable=False)
    is_hit: Mapped[bool] = mapped_column(Boolean, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    baseline_log_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_brier: Mapped[float | None] = mapped_column(Float, nullable=True)
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class AuditEventRow(Base):
    """Append-only audit trail for session transitions, corrections, and governance."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class WheelIdentityRow(Base):
    """A physical wheel; learning is shared by every session that uses it."""

    __tablename__ = "wheel_identities"
    __table_args__ = (UniqueConstraint("game_name", "name", "fingerprint", name="uq_wheel_identity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    game_name: Mapped[str] = mapped_column(String(128), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    predecessor_id: Mapped[int | None] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class SpinSlotRow(Base):
    """One observed or declared round; its sequence index never changes."""

    __tablename__ = "spin_slots"
    __table_args__ = (UniqueConstraint("session_id", "sequence_index", name="uq_slot_sequence"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False)
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    reserved_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class SlotResolutionRow(Base):
    """What a slot turned out to be: an outcome, a missed spin or a gap."""

    __tablename__ = "slot_resolutions"
    __table_args__ = (
        CheckConstraint("kind IN ('OUTCOME','MISSED','GAP')", name="ck_resolution_kind"),
        CheckConstraint("(kind = 'OUTCOME') = (outcome_id IS NOT NULL)", name="ck_resolution_outcome"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("spin_slots.id", ondelete="RESTRICT"), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    outcome_id: Mapped[int | None] = mapped_column(ForeignKey("spin_outcomes.id", ondelete="RESTRICT"), unique=True)
    reason: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class OutcomeCorrectionRow(Base):
    """Append-only correction; the latest one gives the current label."""

    __tablename__ = "outcome_corrections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    outcome_id: Mapped[int] = mapped_column(ForeignKey("spin_outcomes.id", ondelete="RESTRICT"), nullable=False)
    old_label: Mapped[str] = mapped_column(String(8), nullable=False)
    new_label: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(256), nullable=False)
    author: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_observation_id: Mapped[int | None] = mapped_column(ForeignKey("raw_observations.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class PredictionSetRow(Base):
    """One immutable forecast for one future slot, with the watermark it was made from."""

    __tablename__ = "prediction_sets"
    __table_args__ = (
        UniqueConstraint("session_id", "target_sequence_index", "model_version_id", "role", name="uq_prediction_set"),
        CheckConstraint("role IN ('OFFICIAL','SHADOW')", name="ck_prediction_role"),
        CheckConstraint("timing IN ('CAPTURE_VERIFIED','SELF_REPORTED')", name="ck_prediction_timing"),
        Index(
            "uq_official_per_slot",
            "session_id",
            "target_sequence_index",
            unique=True,
            sqlite_where=text("role = 'OFFICIAL'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False)
    wheel_identity_id: Mapped[int] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False)
    target_sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    cutoff_resolution_id: Mapped[int | None] = mapped_column(ForeignKey("slot_resolutions.id", ondelete="RESTRICT"))
    cutoff_outcome_id: Mapped[int | None] = mapped_column(ForeignKey("spin_outcomes.id", ondelete="RESTRICT"))
    cutoff_correction_id: Mapped[int | None] = mapped_column(ForeignKey("outcome_corrections.id", ondelete="RESTRICT"))
    history_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    timing: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_status: Mapped[str] = mapped_column(String(64), nullable=False)
    limitations_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class PredictionStatusEventRow(Base):
    """Terminal event for a prediction set that can never be scored."""

    __tablename__ = "prediction_status_events"
    __table_args__ = (
        CheckConstraint("status IN ('TARGET_MISSED','TARGET_GAP','SESSION_ENDED')", name="ck_prediction_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prediction_set_id: Mapped[int] = mapped_column(
        ForeignKey("prediction_sets.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class EvaluationRevisionRow(Base):
    """Scores recomputed after an outcome correction; the original evaluation stays."""

    __tablename__ = "evaluation_revisions"
    __table_args__ = (UniqueConstraint("evaluation_id", "correction_id", name="uq_evaluation_revision"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("evaluations.id", ondelete="RESTRICT"), nullable=False)
    correction_id: Mapped[int] = mapped_column(ForeignKey("outcome_corrections.id", ondelete="RESTRICT"), nullable=False)
    log_loss: Mapped[float] = mapped_column(Float, nullable=False)
    brier_score: Mapped[float] = mapped_column(Float, nullable=False)
    is_hit: Mapped[bool] = mapped_column(Boolean, nullable=False)
    baseline_log_loss: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_brier: Mapped[float] = mapped_column(Float, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class BacktestRunRow(Base):
    """One finished backtest; always exploratory."""

    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class BacktestMetricRow(Base):
    """One metric of a backtest beside its baseline."""

    __tablename__ = "backtest_metrics"
    __table_args__ = (UniqueConstraint("run_id", "target_type", "metric", name="uq_backtest_metric"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("backtest_runs.id", ondelete="RESTRICT"), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    metric: Mapped[str] = mapped_column(String(32), nullable=False)
    spins: Mapped[int] = mapped_column(Integer, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    baseline: Mapped[float | None] = mapped_column(Float)
    low: Mapped[float | None] = mapped_column(Float)
    high: Mapped[float | None] = mapped_column(Float)


class EvidenceSnapshotRow(Base):
    """Append-only record of a gate verdict."""

    __tablename__ = "evidence_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wheel_identity_id: Mapped[int] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    timing: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluated: Mapped[int] = mapped_column(Integer, nullable=False)
    log_e: Mapped[float] = mapped_column(Float, nullable=False)
    mean_gain: Mapped[float | None] = mapped_column(Float)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class TrainingRunRow(Base):
    """One finished training run and the watermark it used."""

    __tablename__ = "training_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wheel_identity_id: Mapped[int] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"))
    cutoff_resolution_id: Mapped[int] = mapped_column(Integer, nullable=False)
    cutoff_correction_id: Mapped[int] = mapped_column(Integer, nullable=False)
    history_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(256), nullable=False)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class ModelArtifactRow(Base):
    """Trained weights as JSON text; verified by hash and library versions on every load."""

    __tablename__ = "model_artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class ShadowComparisonRow(Base):
    """A challenger registered in advance for one comparison with the champion."""

    __tablename__ = "shadow_comparisons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wheel_identity_id: Mapped[int] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False)
    challenger_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False)
    champion_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False)
    horizon: Mapped[int] = mapped_column(Integer, nullable=False)
    after_prediction_set_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class ComparisonResultRow(Base):
    """The only look at a comparison (one row per comparison)."""

    __tablename__ = "comparison_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    comparison_id: Mapped[int] = mapped_column(
        ForeignKey("shadow_comparisons.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class ChampionEventRow(Base):
    """Promotion or rollback; the latest event gives the champion."""

    __tablename__ = "champion_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wheel_identity_id: Mapped[int] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    comparison_id: Mapped[int | None] = mapped_column(ForeignKey("shadow_comparisons.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(String(256), nullable=False)
    confirmed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class DriftEventRow(Base):
    """Drift alarm, or the user's reset of one."""

    __tablename__ = "drift_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wheel_identity_id: Mapped[int] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    resolution_id: Mapped[int] = mapped_column(Integer, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class LearningCheckpointRow(Base):
    """Cached model state; rebuilt from the ledger whenever it does not verify."""

    __tablename__ = "learning_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wheel_identity_id: Mapped[int] = mapped_column(ForeignKey("wheel_identities.id", ondelete="RESTRICT"), nullable=False)
    model_key_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class RoiProfileRow(Base):
    """Where the result badge is on screen; an edit is a new row."""

    __tablename__ = "roi_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    game_name: Mapped[str] = mapped_column(String(128), nullable=False)
    params_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class CaptureSessionRow(Base):
    """One run of a frame source for a session."""

    __tablename__ = "capture_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False)
    roi_profile_id: Mapped[int | None] = mapped_column(ForeignKey("roi_profiles.id", ondelete="RESTRICT"), nullable=True)
    source_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class ObservationSlotRow(Base):
    """The slot (or, for an outage, the slots) an observation was committed to."""

    __tablename__ = "observation_slots"
    __table_args__ = (UniqueConstraint("slot_id", name="uq_observation_slot"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("raw_observations.id", ondelete="RESTRICT"), nullable=False)
    slot_id: Mapped[int] = mapped_column(ForeignKey("spin_slots.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class ReviewEventRow(Base):
    """The user's decision about one observation."""

    __tablename__ = "review_events"
    __table_args__ = (UniqueConstraint("observation_id", name="uq_review_observation"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("raw_observations.id", ondelete="RESTRICT"), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    label: Mapped[str | None] = mapped_column(String(8), nullable=True)
    count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    author: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class CapturePermissionRow(Base):
    """Who confirmed, when and on what basis, that a game may be captured (or may not)."""

    __tablename__ = "capture_permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    game_name: Mapped[str] = mapped_column(String(128), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    basis: Mapped[str] = mapped_column(String(512), nullable=False)
    confirmed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class OcrValidationRunRow(Base):
    """Result of reading a set of unseen, labelled images with one ROI profile."""

    __tablename__ = "ocr_validation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roi_profile_id: Mapped[int] = mapped_column(ForeignKey("roi_profiles.id", ondelete="RESTRICT"), nullable=False)
    images: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted: Mapped[int] = mapped_column(Integer, nullable=False)
    false_accepts: Mapped[int] = mapped_column(Integer, nullable=False)
    correct: Mapped[int] = mapped_column(Integer, nullable=False)
    dataset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
