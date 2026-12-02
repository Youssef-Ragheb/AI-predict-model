"""Startup, recovery, backup, restore, settings, diagnostics and CSV import."""

from datetime import datetime, timedelta, timezone
import json
import sqlite3
import subprocess
import sys
import zipfile

import pytest

from rob_run.domain.models import SessionStatus
from rob_run.domain.wheels import GameRuleConfig
from rob_run.importing.csv_import import ImportRefused, import_csv
from rob_run.runtime import bootstrap
from rob_run.runtime.diagnostics import write_bundle
from rob_run.runtime.instance import AlreadyRunning, InstanceLock
from rob_run.runtime.paths import AppPaths
from rob_run.runtime.settings import Settings, load_settings, save_settings
from rob_run.storage import backup as backup_module
from rob_run.storage.backup import RestoreRefused, auto_backup_due, create_backup, list_backups, restore_backup
from rob_run.storage.database import DatabaseConfig, run_migrations
from rob_run.storage.integrity import HEAD, REVISIONS, check_database, expected_triggers, schema_version

EUROPEAN = GameRuleConfig.default_european()
PAST = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture()
def paths(tmp_path):
    return AppPaths(tmp_path / "app 100% #1")


def session_with(context, labels):
    session = context.sessions.create_session("S", EUROPEAN)
    context.sessions.start_session(session.id)
    for label in labels:
        context.sessions.record_manual_spin(session.id, label)
    return session.id


def restore(paths, info):
    return restore_backup(info.path, paths.database, paths.backups, evidence=paths.evidence)


def test_trigger_inventory_matches_the_real_schema(tmp_path):
    path = tmp_path / "x.db"
    run_migrations(DatabaseConfig.for_sqlite_path(path))
    con = sqlite3.connect(path)
    found = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    con.close()
    assert found == expected_triggers()
    assert schema_version(path) == HEAD == REVISIONS[-1]
    assert check_database(path, full=True) == []


def test_missing_trigger_and_newer_schema_are_reported(tmp_path):
    path = tmp_path / "x.db"
    run_migrations(DatabaseConfig.for_sqlite_path(path))
    con = sqlite3.connect(path)
    con.execute("DROP TRIGGER spin_outcomes_no_update")
    con.commit()
    assert "spin_outcomes_no_update" in check_database(path)[0]
    con.execute("UPDATE alembic_version SET version_num = '9999'")
    con.commit()
    con.close()
    assert "newer version" in check_database(path)[0]


def test_start_pauses_active_sessions_and_shutdown_releases_the_lock(paths):
    context = bootstrap.start(paths)
    sid = session_with(context, ["1", "2"])
    with pytest.raises(AlreadyRunning):
        bootstrap.start(paths)
    bootstrap.shutdown(context)
    assert not paths.database.with_name("rob_run.db-wal").exists()
    again = bootstrap.start(paths)
    assert again.sessions.get_session(sid).status is SessionStatus.PAUSED
    assert again.recovered_sessions == []  # shutdown had already paused it
    bootstrap.shutdown(again)


KILLED = """
import os, sys
from pathlib import Path
from rob_run.domain.wheels import GameRuleConfig
from rob_run.runtime import bootstrap
from rob_run.runtime.paths import AppPaths
c = bootstrap.start(AppPaths(Path(sys.argv[1])))
s = c.sessions.create_session("S", GameRuleConfig.default_european())
c.sessions.start_session(s.id)
for label in ("1", "2", "3"):
    c.sessions.record_manual_spin(s.id, label)
c.predictions.generate(s.id)
os._exit(9)
"""


def test_forced_kill_keeps_results_and_the_pending_prediction(paths):
    done = subprocess.run([sys.executable, "-c", KILLED, str(paths.root)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 9, done.stderr
    context = bootstrap.start(paths)
    (sid,) = context.recovered_sessions
    assert context.sessions.current_labels(sid) == ["1", "2", "3"]
    (pending,) = context.predictions.list_for_session(sid)
    assert pending.status == "PENDING"
    context.sessions.resume_session(sid)  # unknown number of missed spins
    (ended,) = context.predictions.list_for_session(sid)
    assert ended.status == "TARGET_GAP"
    bootstrap.shutdown(context)


def test_resume_records_what_happened_meanwhile(ledger):
    sid = ledger.start().id
    ledger.sessions.record_manual_spin(sid, "1")
    ledger.sessions.pause_session(sid)
    ledger.sessions.resume_session(sid, missed=0)
    assert ledger.sessions.record_manual_spin(sid, "2").sequence_index == 2
    ledger.sessions.pause_session(sid)
    ledger.sessions.resume_session(sid, missed=2)
    assert ledger.sessions.record_manual_spin(sid, "3").sequence_index == 5
    ledger.sessions.reserve_slot(sid, "review")
    ledger.sessions.pause_session(sid)
    ledger.sessions.resume_session(sid)
    assert ledger.sessions.open_slots(sid) == [6, 7]  # the gap waits behind the open spin
    with pytest.raises(ValueError):
        ledger.sessions.resume_session(sid, missed=-1)


def test_lock_is_released_when_its_process_ends(paths):
    code = (
        "import os,sys;from pathlib import Path;from rob_run.runtime.instance import InstanceLock;"
        "InstanceLock(Path(sys.argv[1])).acquire();os._exit(1)"
    )
    subprocess.run([sys.executable, "-c", code, str(paths.lock)], timeout=60)
    lock = InstanceLock(paths.lock)
    lock.acquire()
    lock.release()


def test_upgrade_makes_a_safety_backup_first(paths):
    paths.create()
    run_migrations(DatabaseConfig.for_sqlite_path(paths.database), "0002_ledger")
    context = bootstrap.start(paths)
    assert context.usable and schema_version(paths.database) == HEAD
    safety = [b for b in list_backups(paths.backups) if b.kind == "safety"]
    assert [b.schema for b in safety] == ["0002_ledger"]
    bootstrap.shutdown(context)


def test_failed_upgrade_leads_to_the_restore_screen(paths, monkeypatch):
    def fail(*_args):
        raise RuntimeError("boom")

    monkeypatch.setattr(bootstrap, "run_migrations", fail)
    context = bootstrap.start(paths)
    assert not context.usable and context.sessions is None
    bootstrap.shutdown(context)


def test_damaged_database_is_kept_and_can_be_replaced(paths):
    context = bootstrap.start(paths)
    sid = session_with(context, ["7"])
    info = create_backup(paths.database, paths.backups, kind="manual", evidence=paths.evidence)
    bootstrap.shutdown(context)
    garbage = b"not a database" * 1000
    paths.database.write_bytes(garbage)
    broken = bootstrap.start(paths)
    assert not broken.usable and broken.sessions is None
    assert paths.database.read_bytes() == garbage  # never touched
    kept = restore(paths, info)
    assert (kept / "rob_run.db").read_bytes() == garbage
    bootstrap.open_database(broken)
    assert broken.usable and broken.sessions.current_labels(sid) == ["7"]
    bootstrap.shutdown(broken)


def test_backup_includes_evidence_and_restore_returns_to_it(paths):
    context = bootstrap.start(paths)
    sid = session_with(context, ["7"])
    (paths.evidence / "a.png").write_bytes(b"crop")
    info = create_backup(paths.database, paths.backups, kind="manual", evidence=paths.evidence)
    context.sessions.record_manual_spin(sid, "8")
    (paths.evidence / "a.png").unlink()
    bootstrap.shutdown(context)
    assert restore(paths, info) is None
    assert (paths.evidence / "a.png").read_bytes() == b"crop"
    context = bootstrap.start(paths)
    assert context.sessions.current_labels(sid) == ["7"]
    assert any(b.kind == "safety" for b in list_backups(paths.backups))
    bootstrap.shutdown(context)


def test_restore_upgrades_an_old_backup(paths):
    paths.create()
    run_migrations(DatabaseConfig.for_sqlite_path(paths.database), "0003_backtests")
    info = create_backup(paths.database, paths.backups, kind="manual")
    restore(paths, info)
    assert schema_version(paths.database) == HEAD and check_database(paths.database, full=True) == []


@pytest.mark.parametrize("damage", ["truncated", "changed", "extra", "traversal", "not_zip"])
def test_bad_backups_are_refused_and_change_nothing(paths, damage):
    context = bootstrap.start(paths)
    session_with(context, ["7"])
    info = create_backup(paths.database, paths.backups, kind="manual")
    bootstrap.shutdown(context)
    before = paths.database.read_bytes()
    if damage == "truncated":
        info.path.write_bytes(info.path.read_bytes()[:500])
    elif damage == "not_zip":
        info.path.write_bytes(b"hello")
    elif damage == "changed":
        with zipfile.ZipFile(info.path) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        with zipfile.ZipFile(info.path, "w") as z:
            for n, data in parts.items():
                z.writestr(n, data + b"x" if n == "database.db" else data)
    else:
        with zipfile.ZipFile(info.path, "a") as z:
            z.writestr("run.exe" if damage == "extra" else "evidence/../../x.png", b"x")
    with pytest.raises(RestoreRefused):
        restore(paths, info)
    assert paths.database.read_bytes() == before


def test_failure_during_the_swap_puts_the_database_back(paths, monkeypatch):
    context = bootstrap.start(paths)
    sid = session_with(context, ["7"])
    info = create_backup(paths.database, paths.backups, kind="manual")
    context.sessions.record_manual_spin(sid, "8")
    bootstrap.shutdown(context)
    real = check_database
    monkeypatch.setattr(
        backup_module, "check_database",
        lambda path, full=False: real(path, full=full) if full else ["simulated failure"],
    )
    with pytest.raises(RestoreRefused):
        restore(paths, info)
    monkeypatch.undo()
    context = bootstrap.start(paths)
    assert context.sessions.current_labels(sid) == ["7", "8"]
    bootstrap.shutdown(context)


def test_automatic_backups_rotate_but_manual_ones_stay(paths):
    paths.create()
    run_migrations(DatabaseConfig.for_sqlite_path(paths.database))
    create_backup(paths.database, paths.backups, kind="manual")
    for _ in range(backup_module.KEEP_AUTOMATIC + 2):
        create_backup(paths.database, paths.backups, kind="auto")
    kinds = [b.kind for b in list_backups(paths.backups)]
    assert kinds.count("auto") == backup_module.KEEP_AUTOMATIC and kinds.count("manual") == 1
    now = datetime.now(timezone.utc)
    assert not auto_backup_due(paths.backups, now)
    assert auto_backup_due(paths.backups, now + timedelta(days=1, minutes=1))
    assert auto_backup_due(paths.backups, now - timedelta(days=1))  # the clock went back


def test_settings_survive_and_bad_files_fall_back(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(path, Settings(user_name="A", rolling_window=50))
    assert load_settings(path) == (Settings(user_name="A", rolling_window=50), None)
    path.write_text("{broken", encoding="utf-8")
    settings, message = load_settings(path)
    assert settings == Settings() and message


def test_diagnostics_hold_no_paths_or_results(paths, tmp_path):
    context = bootstrap.start(paths)
    session_with(context, ["7"])
    bootstrap.LOGGER.error("failed at %s", paths.database)
    bootstrap.LOGGER.error(r'File "C:\Users\Somebody\x.py"')
    target = write_bundle(paths, tmp_path / "d.zip")
    bootstrap.shutdown(context)
    with zipfile.ZipFile(target) as z:
        everything = "".join(z.read(n).decode() for n in z.namelist())
        info = json.loads(z.read("diagnostics.json"))
    assert "Somebody" not in everything and str(paths.root) not in everything
    assert info["rows"]["spin_outcomes"] == 1 and info["problems"] == []


def write_csv(tmp_path, text, name="x.csv"):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return path


def test_import_makes_one_closed_session_without_predictions(ledger, tmp_path):
    path = write_csv(tmp_path, "\ufeffTime,Result\r\n1,7\r\n2,MISSED\r\n3,gap\r\n4,0\r\n")
    sid = import_csv(ledger.factory, path, EUROPEAN, name="old", event_started_at=PAST)
    assert ledger.sessions.get_session(sid).status is SessionStatus.CLOSED
    assert ledger.sessions.current_labels(sid) == ["7", "0"]
    assert ledger.rows("SELECT kind FROM slot_resolutions ORDER BY slot_id") == [
        ("OUTCOME",), ("MISSED",), ("GAP",), ("OUTCOME",)]
    assert ledger.rows("SELECT DISTINCT source FROM spin_outcomes") == [("imported_historical",)]
    assert ledger.rows("SELECT count(*) FROM prediction_sets") == [(0,)]
    with pytest.raises(ImportRefused, match="already"):
        import_csv(ledger.factory, path, EUROPEAN, name="again", event_started_at=PAST)


def test_imported_history_is_learned_but_never_scored(ledger, tmp_path):
    path = write_csv(tmp_path, "result\n" + "17\n" * 40)
    import_csv(ledger.factory, path, EUROPEAN, name="old", event_started_at=PAST)
    sid = ledger.start().id
    assert ledger.predictions.generate(sid).sample_size == 40
    assert ledger.rows("SELECT count(*) FROM evaluations") == [(0,)]


@pytest.mark.parametrize(
    "content", ["", "other\n1\n", "result\n", "result\n37\n", "result\n1\nx\n", "result,result\n1,1\n", "result\n00\n"]
)
def test_bad_files_store_nothing(ledger, tmp_path, content):
    with pytest.raises(ImportRefused):
        import_csv(ledger.factory, write_csv(tmp_path, content), EUROPEAN, name="x", event_started_at=PAST)
    assert ledger.rows("SELECT count(*) FROM sessions") == [(0,)]


def test_import_refuses_live_sources_and_impossible_times(ledger, tmp_path):
    path = write_csv(tmp_path, "result\n1\n")
    for kwargs in (
        {"event_started_at": PAST, "source": "manual"},
        {"event_started_at": PAST.replace(tzinfo=None)},
        {"event_started_at": datetime.now(timezone.utc) + timedelta(days=1)},
    ):
        with pytest.raises(ImportRefused):
            import_csv(ledger.factory, path, EUROPEAN, name="x", **kwargs)


def test_large_import_is_fast(ledger, tmp_path):
    path = write_csv(tmp_path, "result\n" + "\n".join(str(i % 37) for i in range(10_000)))
    sid = import_csv(ledger.factory, path, EUROPEAN, name="big", event_started_at=PAST)
    assert len(ledger.sessions.current_labels(sid)) == 10_000
