"""Migration 0002: data survives, triggers exist and block every change."""

import sqlite3

import pytest
from sqlalchemy.exc import IntegrityError

from rob_run.backtesting import build_report, walk_forward
from rob_run.backtesting.runs import save_report
from rob_run.domain.wheels import GameRuleConfig, WheelKind, make_fair_wheel, wheel_fingerprint
from rob_run.evidence.service import EvidenceService
from rob_run.capture.permission import record_permission
from rob_run.learning.champion import champion_id
from rob_run.learning.registry import register
from rob_run.prediction.predictors import UniformBaseline
from rob_run.storage.database import DatabaseConfig, create_db_engine, downgrade_migrations, run_migrations
from rob_run.storage.orm import (
    Base,
    ComparisonResultRow,
    DriftEventRow,
    ModelArtifactRow,
    ShadowComparisonRow,
    TrainingRunRow,
)
from rob_run.storage.repositories import SqlAlchemyUnitOfWork
from rob_run.validation.review import ObservationService
from rob_run.validation.round_state import Candidate

APPEND_ONLY = {
    "rule_configs", "wheel_identities", "raw_observations", "spin_slots", "spin_outcomes", "slot_resolutions",
    "outcome_corrections", "model_versions", "prediction_sets", "predictions", "prediction_status_events",
    "evaluations", "evaluation_revisions", "audit_events", "backtest_runs", "backtest_metrics",
    "evidence_snapshots", "training_runs", "model_artifacts", "shadow_comparisons", "comparison_results",
    "champion_events", "drift_events", "learning_checkpoints", "roi_profiles", "capture_sessions",
    "observation_slots", "review_events", "capture_permissions", "ocr_validation_runs",
}
STAMP = "2026-01-01 00:00:00.000000"


def _phase1_database(path):
    cfg = DatabaseConfig.for_sqlite_path(path)
    run_migrations(cfg, "0001_initial_schema")
    con = sqlite3.connect(path)
    configs = [
        GameRuleConfig.default_european(),
        GameRuleConfig.default_european("Other"),
        GameRuleConfig.default_american(),
    ]
    for i, rules in enumerate(configs, start=1):
        con.execute(
            "INSERT INTO rule_configs VALUES (?,?,?,?,?)",
            (i, rules.name, rules.wheel_kind.value, rules.model_dump_json(), STAMP),
        )
        con.execute(
            "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",
            (i, f"s{i}", i, "active", STAMP, STAMP, STAMP, None, None),
        )
        con.execute(
            "INSERT INTO raw_observations VALUES (?,?,?,?,?,?,?,?)",
            (i, i, "offline_image", "x.png", "7", 0.9, "auto_accepted", STAMP),
        )
        for seq in (1, 2):
            con.execute(
                "INSERT INTO spin_outcomes VALUES (NULL,?,?,?,?,?,?,?)", (i, i, seq, "7", "odd", "manual", STAMP)
            )
    con.commit()
    con.close()
    return cfg


def _dump(path, table, columns):
    con = sqlite3.connect(path)
    rows = con.execute(f"SELECT {columns} FROM {table} ORDER BY id").fetchall()
    con.close()
    return rows


def _schema(path):
    con = sqlite3.connect(path)
    rows = con.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    con.close()
    return rows


def test_phase1_database_upgrades_with_all_rows(tmp_path):
    path = tmp_path / "old.db"
    cfg = _phase1_database(path)
    columns = {
        "rule_configs": "id,name,wheel_kind,config_json,created_at",
        "sessions": "id,name,rule_config_id,status,created_at,updated_at,started_at,paused_at,closed_at",
        "raw_observations": "id,session_id,source_type,image_path,raw_ocr_text,confidence,review_status,captured_at",
        "spin_outcomes": "id,session_id,raw_observation_id,sequence_index,label,parity,source,recorded_at",
    }
    before = {t: _dump(path, t, c) for t, c in columns.items()}
    run_migrations(cfg)
    assert {t: _dump(path, t, c) for t, c in columns.items()} == before
    # one slot and one resolution per outcome; one identity per distinct physical wheel
    assert len(_dump(path, "spin_slots", "id")) == 6
    assert len(_dump(path, "slot_resolutions", "id")) == 6
    assert [f for _, f in _dump(path, "wheel_identities", "id,fingerprint")] == [
        wheel_fingerprint(GameRuleConfig.default_european()),
        wheel_fingerprint(GameRuleConfig.default_american()),
    ]
    assert [w for (w,) in _dump(path, "sessions", "wheel_identity_id")] == [1, 1, 2]
    con = sqlite3.connect(path)
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    con.close()


def test_downgrade_refuses_to_discard_rows_and_changes_nothing(tmp_path):
    path = tmp_path / "old.db"
    cfg = _phase1_database(path)
    run_migrations(cfg)
    schema, rows = _schema(path), _dump(path, "slot_resolutions", "id,slot_id,kind,outcome_id")
    with pytest.raises(RuntimeError, match="discard rows"):
        downgrade_migrations(cfg, "0001_initial_schema")
    assert _schema(path) == schema
    assert _dump(path, "slot_resolutions", "id,slot_id,kind,outcome_id") == rows


def test_failed_upgrade_rolls_back_completely(tmp_path):
    path = tmp_path / "old.db"
    cfg = _phase1_database(path)
    con = sqlite3.connect(path)
    con.execute("UPDATE rule_configs SET config_json = '[1]' WHERE id = 3")
    con.commit()
    con.close()
    schema = _schema(path)
    with pytest.raises(TypeError):
        run_migrations(cfg)
    assert _schema(path) == schema
    con = sqlite3.connect(path)
    assert con.execute("SELECT version_num FROM alembic_version").fetchall() == [("0001_initial_schema",)]
    con.close()


def test_database_path_with_percent_sign(tmp_path):
    path = tmp_path / "100%25 real" / "a.db"
    cfg = DatabaseConfig.for_sqlite_path(path)
    run_migrations(cfg)
    engine = create_db_engine(cfg)
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM sessions").scalar() == 0
    engine.dispose()
    assert path.exists()


def test_orm_and_migrated_schema_agree(ledger):
    for name, table in Base.metadata.tables.items():
        actual = {r[1] for r in ledger.rows(f"PRAGMA table_info({name})")}
        assert actual == {c.name for c in table.columns}, name


def test_trigger_inventory(ledger):
    names = {r[0] for r in ledger.rows("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    expected = {f"{t}_no_{v}" for t in APPEND_ONLY for v in ("update", "delete")}
    expected |= {
        "slot_resolutions_match", "slot_resolutions_in_order", "spin_slots_contiguous",
        "champion_promotion_passed", "prediction_sets_before_outcome", "predictions_before_outcome",
        "evaluations_match_target", "status_events_not_evaluated", "evaluation_revisions_match",
        "prediction_sets_no_open_observation", "observation_slots_in_order", "spin_slots_behind_observations",
        "ocr_auto_needs_validation", "live_capture_needs_permission",
    }
    assert names == expected


def _fill(ledger):
    """Put at least one row in every append-only table."""
    s = ledger.start()
    ledger.predictions.generate(s.id)
    o = ledger.sessions.record_manual_spin(s.id, "7")
    ledger.sessions.correct_outcome(o.id, "8", reason="misread", author="tester")
    ledger.predictions.generate(s.id)
    ledger.sessions.record_missed(s.id, "looked away")
    EvidenceService(ledger.factory).snapshot()
    wheel = make_fair_wheel(WheelKind.EUROPEAN)
    report = build_report(walk_forward([[1, 2, 3]], wheel, UniformBaseline), GameRuleConfig.default_european())
    save_report(ledger.factory, kind="test", model_name="uniform", config={}, report=report)
    ledger.predictions.save_checkpoints()
    with SqlAlchemyUnitOfWork(ledger.factory) as uow:
        champion = champion_id(uow.db, s.wheel_identity_id)
        challenger = register(uow.db, UniformBaseline(wheel)).id
        uow.db.add(ModelArtifactRow(sha256="x", payload="{}"))
        uow.db.add(TrainingRunRow(
            wheel_identity_id=1, model_name="m", cutoff_resolution_id=0, cutoff_correction_id=0,
            history_hash="h", sample_size=0, reason="r", summary_json={}))
        row = ShadowComparisonRow(
            wheel_identity_id=1, challenger_id=challenger, champion_id=champion, horizon=1, after_prediction_set_id=0)
        uow.db.add(row)
        uow.db.flush()
        uow.db.add(ComparisonResultRow(comparison_id=row.id, passed=False, details_json={}))
        uow.db.add(DriftEventRow(wheel_identity_id=1, kind="RESET", resolution_id=0, details_json={}))
        uow.commit()
    observation = ObservationService(ledger.factory, ledger.sessions)
    profile = observation.save_roi_profile("badge", "Unspecified", {"x": 1})
    observation.record_validation(profile, images=1, accepted=1, false_accepts=0, correct=1, dataset_sha256="d")
    record_permission(ledger.factory, "Unspecified", granted=False, basis="not asked yet", confirmed_by="tester")
    sent = observation.submit(
        observation.start_capture(s.id, "image", roi_profile_id=profile),
        Candidate("IMAGE", "5", 0.99, ("red",), (), 1, 0.0, 0.0),
    )
    observation.confirm(sent.observation_id, "5", author="tester")
    with ledger.engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO raw_observations (session_id, source_type, review_status, captured_at) "
            f"VALUES (1, 'offline_image', 'pending', '{STAMP}')"
        )


@pytest.mark.parametrize("table", sorted(APPEND_ONLY))
def test_append_only_tables_reject_update_delete_and_replace(ledger, table):
    _fill(ledger)
    before = ledger.rows(f"SELECT * FROM {table} ORDER BY id")
    assert before, table
    last = ledger.rows(f"PRAGMA table_info({table})")[-1][1]
    for sql in (
        f"UPDATE {table} SET {last} = {last}",
        f"DELETE FROM {table}",
        f"INSERT OR REPLACE INTO {table} SELECT * FROM {table}",
    ):
        with pytest.raises(IntegrityError):
            with ledger.engine.begin() as conn:
                conn.exec_driver_sql(sql)
    assert ledger.rows(f"SELECT * FROM {table} ORDER BY id") == before


def test_connection_settings(ledger):
    assert ledger.rows("PRAGMA recursive_triggers") == [(1,)]
    assert ledger.rows("PRAGMA synchronous") == [(2,)]
    assert ledger.rows("PRAGMA foreign_keys") == [(1,)]


def test_timestamps_reload_as_utc(ledger):
    s = ledger.start()
    ledger.reopen()
    reloaded = ledger.sessions.get_session(s.id)
    assert reloaded.created_at == s.created_at
    assert reloaded.created_at.utcoffset().total_seconds() == 0
