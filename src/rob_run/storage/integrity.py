"""Database checks: file integrity, schema version and the safety triggers."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

REVISIONS = ("0001_initial_schema", "0002_ledger", "0003_backtests", "0004_learning", "0005_observation")
HEAD = REVISIONS[-1]

APPEND_ONLY = (
    "audit_events", "backtest_metrics", "backtest_runs", "capture_permissions", "capture_sessions",
    "champion_events", "comparison_results", "drift_events", "evaluation_revisions", "evaluations",
    "evidence_snapshots", "learning_checkpoints", "model_artifacts", "model_versions", "observation_slots",
    "ocr_validation_runs", "outcome_corrections", "prediction_sets", "prediction_status_events", "predictions",
    "raw_observations", "review_events", "roi_profiles", "rule_configs", "shadow_comparisons", "slot_resolutions",
    "spin_outcomes", "spin_slots", "training_runs", "wheel_identities",
)
GUARDS = (
    "champion_promotion_passed", "evaluation_revisions_match", "evaluations_match_target",
    "live_capture_needs_permission", "observation_slots_in_order", "ocr_auto_needs_validation",
    "prediction_sets_before_outcome", "prediction_sets_no_open_observation", "predictions_before_outcome",
    "slot_resolutions_in_order", "slot_resolutions_match", "spin_slots_behind_observations",
    "spin_slots_contiguous", "status_events_not_evaluated",
)


def expected_triggers() -> frozenset[str]:
    """Return every trigger the current schema must have."""
    return frozenset(GUARDS) | {f"{t}_no_{v}" for t in APPEND_ONLY for v in ("update", "delete")}


def _open_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def schema_version(path: Path) -> str | None:
    """Return the Alembic revision of a database file, or None if it has none."""
    with closing(_open_read_only(path)) as con:
        try:
            row = con.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.OperationalError:
            return None
        return row[0] if row else None


def check_database(path: Path, *, full: bool = False) -> list[str]:
    """Return the problems found in a database file (empty when it is sound)."""
    if not path.exists():
        return ["The database file does not exist."]
    try:
        with closing(_open_read_only(path)) as con:
            pragma = "integrity_check" if full else "quick_check"
            problems = [r[0] for r in con.execute(f"PRAGMA {pragma}(10)") if r[0] != "ok"]
            if full:
                broken = con.execute("PRAGMA foreign_key_check").fetchmany(5)
                problems += [f"Broken reference in {r[0]} row {r[1]}." for r in broken]
            triggers = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    except sqlite3.DatabaseError as exc:
        return [f"The database cannot be read: {exc}"]
    version = schema_version(path)
    if version is None:
        problems.append("The file is not a ROB RUN database.")
    elif version not in REVISIONS:
        problems.append(f"The database was made by a newer version ({version}).")
    elif version == HEAD:
        missing = sorted(expected_triggers() - triggers)
        if missing:
            problems.append("Safety triggers are missing: " + ", ".join(missing))
    return problems
