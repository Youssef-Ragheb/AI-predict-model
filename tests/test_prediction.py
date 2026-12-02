"""Predictors, metrics, the prediction ledger and leakage."""

from fractions import Fraction
import math
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

import numpy as np
import pytest
from sqlalchemy.exc import IntegrityError

from rob_run.domain.models import InvalidSessionTransitionError
from rob_run.domain.wheels import GameRuleConfig, SectorDefinition, WheelKind, classify_parity, make_biased_wheel, make_fair_wheel
from rob_run.prediction.history import current_watermark, read_history
from rob_run.prediction.metrics import classification_report, score_distribution, score_memberships, top_k_credit
from rob_run.prediction.predictors import DirichletShrinkage, UniformBaseline
from rob_run.prediction.scoring import derive_targets
from rob_run.prediction.service import NO_EDGE, PredictionRefused, PredictionService
from rob_run.sessions.service import SessionService
from rob_run.storage.database import DatabaseConfig, create_db_engine, create_session_factory
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

EU = GameRuleConfig.default_european()


# --- predictors --------------------------------------------------------------


def test_dirichlet_matches_exact_fractions():
    wheel = make_fair_wheel(WheelKind.EUROPEAN)
    spins = ["7", "7", "0", "36", "7"]
    p = DirichletShrinkage(wheel).fit([spins[:3], spins[3:]]).distribution()
    for i, label in enumerate(wheel.labels):
        exact = (Fraction(1850, 37) + spins.count(label)) / Fraction(1850 + 5)
        assert p[i] == pytest.approx(float(exact), abs=1e-15)


def test_dirichlet_prior_follows_a_non_uniform_wheel():
    prior = np.arange(1, 38) / np.arange(1, 38).sum()
    wheel = make_biased_wheel(WheelKind.EUROPEAN, prior)
    assert np.allclose(DirichletShrinkage(wheel).distribution(), prior)
    assert np.allclose(UniformBaseline(wheel).fit([["1"] * 50]).distribution(), prior)


def test_dirichlet_online_equals_batch_and_ignores_order():
    rng = np.random.default_rng(1)
    wheel = make_fair_wheel(WheelKind.EUROPEAN)
    spins = [wheel.labels[i] for i in rng.integers(0, 37, 500)]
    one = DirichletShrinkage(wheel)
    for label in spins:
        one.observe(one.index[label])
    assert np.array_equal(one.distribution(), DirichletShrinkage(wheel).fit([spins[::-1]]).distribution())


@pytest.mark.parametrize("bad", [0, -1, math.inf, math.nan])
def test_dirichlet_rejects_bad_concentration(bad):
    with pytest.raises(ValueError):
        DirichletShrinkage(make_fair_wheel(WheelKind.EUROPEAN), bad)


def test_targets_equal_sums_of_numbers():
    rng = np.random.default_rng(2)
    p = rng.dirichlet(np.ones(37))
    numbers = dict(zip(EU.labels, map(float, p)))
    targets = derive_targets(numbers, EU)
    assert targets["ODD_EVEN"]["zero"] == pytest.approx(numbers["0"])
    odd = sum(numbers[str(n)] for n in range(1, 37, 2))
    assert targets["ODD_EVEN"]["odd"] == pytest.approx(odd)
    for sector in EU.sectors:
        assert targets["WHEEL_SECTOR"][sector.name] == pytest.approx(sum(numbers[x] for x in sector.labels))
    for name in ("NUMBER_DISTRIBUTION", "ODD_EVEN", "WHEEL_SECTOR"):
        assert sum(targets[name].values()) == pytest.approx(1.0, abs=1e-12)


def test_american_wheel_counts_both_zeros():
    us = GameRuleConfig.default_american()
    targets = derive_targets({label: 1 / 38 for label in us.labels}, us)
    assert targets["ODD_EVEN"] == pytest.approx({"odd": 18 / 38, "even": 18 / 38, "zero": 2 / 38})
    assert "WHEEL_SECTOR" not in targets


# --- metrics -----------------------------------------------------------------


def test_scores_by_hand():
    score = score_distribution({"a": 0.5, "b": 0.3, "c": 0.2}, "b")
    assert score.log_loss == pytest.approx(-math.log(0.3))
    assert score.brier == pytest.approx(0.25 + 0.49 + 0.04)
    assert not score.is_hit and score.top_k[1] == 0 and score.top_k[3] == 1
    with pytest.raises(ValueError):
        score_distribution({"a": 1.0}, "z")


def test_top_k_splits_ties_evenly():
    uniform = {str(i): 1 / 37 for i in range(37)}
    for k in (1, 3, 5):
        assert top_k_credit(uniform, "20", k) == pytest.approx(k / 37)
        assert sum(top_k_credit(uniform, x, k) for x in uniform) == pytest.approx(k)
    p = {"a": 0.4, "b": 0.3, "c": 0.3}
    assert [top_k_credit(p, x, 2) for x in "abc"] == [1, 0.5, 0.5]


def test_overlapping_sectors_are_scored_separately():
    score = score_memberships({"x": 0.8, "y": 0.4}, frozenset({"x"}))
    assert score.log_loss == pytest.approx(-(math.log(0.8) + math.log(0.6)) / 2)
    assert score.brier == pytest.approx((0.04 + 0.16) / 2)
    assert score.is_hit


def test_precision_and_recall_by_hand():
    report = classification_report(["o", "o", "e", "z"], ["o", "e", "e", "o"], ["o", "e", "z"])
    assert (report["o"].precision, report["o"].recall) == (0.5, 0.5)
    assert (report["e"].precision, report["e"].recall) == (0.5, 1.0)
    assert (report["z"].precision, report["z"].recall) == (None, 0.0)


# --- ledger ------------------------------------------------------------------


def test_prediction_is_saved_then_scored_against_its_spin(ledger):
    s = ledger.start()
    for label in ("7", "8", "0"):
        ledger.sessions.record_manual_spin(s.id, label)
    p = ledger.predictions.generate(s.id)
    assert (p.status, p.target_sequence_index, p.sample_size, p.evidence_status) == ("PENDING", 4, 3, NO_EDGE)
    assert p.timing == "SELF_REPORTED" and any("cannot prove" in x for x in p.limitations)
    for values in p.probabilities.values():
        assert sum(values.values()) == pytest.approx(1.0, abs=1e-12)
        assert all(math.isfinite(v) and v >= 0 for v in values.values())
    o = ledger.sessions.record_manual_spin(s.id, "26")
    scores = ledger.predictions.evaluations(p.id)
    assert set(scores) == {"NUMBER_DISTRIBUTION", "ODD_EVEN", "WHEEL_SECTOR"}
    for target, actual in (("NUMBER_DISTRIBUTION", "26"), ("ODD_EVEN", "even"), ("WHEEL_SECTOR", "Voisins du Zéro")):
        row = scores[target]
        assert row["outcome_id"] == o.id
        assert row["details"]["actual"] == actual
        assert row["log_loss"] == pytest.approx(-math.log(p.probabilities[target][actual]))
        assert row["baseline_log_loss"] == pytest.approx(-math.log(p.baselines[target][actual]))


def test_generation_is_refused_when_it_would_not_be_a_forecast(ledger):
    s = ledger.start()
    with pytest.raises(PredictionRefused):
        ledger.predictions.generate(s.id, result_visible=True)
    ledger.predictions.generate(s.id)
    with pytest.raises(PredictionRefused, match="already"):
        ledger.predictions.generate(s.id)
    ledger.predictions.generate(s.id, predictor=UniformBaseline, role="SHADOW")
    ledger.sessions.pause_session(s.id)
    with pytest.raises(InvalidSessionTransitionError):
        ledger.predictions.generate(s.id)
    with pytest.raises(LookupError):
        ledger.predictions.generate(999)


def test_shadow_and_official_are_both_scored(ledger):
    s = ledger.start()
    a = ledger.predictions.generate(s.id)
    b = ledger.predictions.generate(s.id, predictor=UniformBaseline, role="SHADOW")
    ledger.sessions.record_manual_spin(s.id, "3")
    assert {ledger.predictions.get(x.id).status for x in (a, b)} == {"EVALUATED"}


def test_database_rejects_late_wrong_and_double_rows(ledger):
    s = ledger.start()
    other = ledger.start("other")
    p = ledger.predictions.generate(s.id)
    foreign = ledger.sessions.record_manual_spin(other.id, "1")
    ledger.predictions.get(p.id)
    prediction_id = ledger.rows(f"SELECT id FROM predictions WHERE prediction_set_id = {p.id}")[0][0]
    stamp = "'2026-01-01 00:00:00.000000'"
    evaluation = (
        "INSERT INTO evaluations (prediction_id, actual_outcome_id, log_loss, brier_score, is_hit, evaluated_at) "
        f"VALUES ({prediction_id}, {{}}, 1, 1, 0, {stamp})"
    )

    def refused(sql, match):
        with pytest.raises(IntegrityError, match=match):
            with ledger.engine.begin() as conn:
                conn.exec_driver_sql(sql)

    refused(evaluation.format(foreign.id), "does not match prediction target")  # wrong session
    first = ledger.sessions.record_manual_spin(s.id, "5")
    second = ledger.sessions.record_manual_spin(s.id, "6")
    refused(evaluation.format(second.id), "does not match prediction target")  # wrong slot
    refused(evaluation.format(first.id), "UNIQUE")  # double
    copy_set = (
        "INSERT INTO prediction_sets (session_id, wheel_identity_id, model_version_id, target_sequence_index, role, "
        "history_hash, sample_size, timing, evidence_status, limitations_json, predicted_at) "
        "SELECT session_id, wheel_identity_id, model_version_id, {}, 'SHADOW', history_hash, sample_size, timing, "
        f"evidence_status, limitations_json, predicted_at FROM prediction_sets WHERE id = {p.id}"
    )
    for target in (1, 2, 4, 99):  # past spins and spins beyond the next one
        refused(copy_set.format(target), "not the next open spin")
    refused(
        "INSERT INTO predictions (session_id, model_version_id, target_type, probabilities_json, entropy, "
        "predicted_at, prediction_set_id) SELECT session_id, model_version_id, 'LATE', probabilities_json, entropy, "
        f"predicted_at, prediction_set_id FROM predictions WHERE id = {prediction_id}",
        "already reserved",
    )
    refused(
        "INSERT INTO prediction_status_events (prediction_set_id, status, created_at) "
        f"VALUES ({p.id}, 'TARGET_MISSED', {stamp})",
        "already evaluated",
    )


def test_missed_target_can_never_be_scored(ledger):
    s = ledger.start()
    p = ledger.predictions.generate(s.id)
    ledger.sessions.record_missed(s.id, "x")
    o = ledger.sessions.record_manual_spin(s.id, "5")
    prediction_id = ledger.rows(f"SELECT id FROM predictions WHERE prediction_set_id = {p.id}")[0][0]
    with pytest.raises(IntegrityError):
        with ledger.engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO evaluations (prediction_id, actual_outcome_id, log_loss, brier_score, is_hit, "
                f"evaluated_at) VALUES ({prediction_id}, {o.id}, 1, 1, 0, '2026-01-01 00:00:00.000000')"
            )


def test_overlapping_sector_layout_is_stored_and_scored(ledger):
    sectors = (
        SectorDefinition(name="Top", labels=("0", "32", "15")),
        SectorDefinition(name="Also top", labels=("32", "15", "19")),
    )
    s = ledger.start(config=EU.model_copy(update={"sectors": sectors}))
    p = ledger.predictions.generate(s.id)
    assert p.probabilities["WHEEL_SECTOR"] == pytest.approx({"Top": 3 / 37, "Also top": 3 / 37})
    ledger.sessions.record_manual_spin(s.id, "0")
    assert ledger.predictions.evaluations(p.id)["WHEEL_SECTOR"]["details"]["actual"] == ["Top"]


# --- history and leakage -----------------------------------------------------


def _history(ledger, wheel_id, watermark, session_id):
    with SqlAlchemyUnitOfWork(ledger.factory, read_only=True) as uow:
        return read_history(uow.db, wheel_id, watermark, session_id)


def _recompute(ledger, p):
    h = _history(ledger, p.wheel_identity_id, p.watermark, p.session_id)
    dist = DirichletShrinkage(EU.to_wheel_spec()).fit(h.segments).distribution()
    return h.history_hash, h.sample_size, dict(zip(EU.labels, map(float, dist)))


def test_nothing_after_the_watermark_changes_a_prediction(ledger):
    rng = np.random.default_rng(3)
    s = ledger.start()
    outcomes = [ledger.sessions.record_manual_spin(s.id, str(n)) for n in rng.integers(0, 37, 30)]
    ledger.sessions.correct_outcome(outcomes[3].id, str((int(outcomes[3].label) + 1) % 37), reason="r", author="a")
    ledger.sessions.record_missed(s.id, "m")
    p = ledger.predictions.generate(s.id)
    expected = (p.history_hash, p.sample_size, p.probabilities["NUMBER_DISTRIBUTION"])
    assert _recompute(ledger, p) == expected
    # future: outcomes, a correction of an old spin, a gap, another session, an earlier-dated import
    for n in rng.integers(0, 37, 20):
        ledger.sessions.record_manual_spin(s.id, str(n))
    ledger.sessions.correct_outcome(outcomes[0].id, str((int(outcomes[0].label) + 5) % 37), reason="r", author="a")
    ledger.sessions.declare_gap(s.id, "g")
    from datetime import datetime, timezone

    old = ledger.start("import", event_started_at=datetime(2020, 1, 1, tzinfo=timezone.utc))
    ledger.sessions.record_outcome(old.id, "4", source="imported_historical")
    assert old.wheel_identity_id == p.wheel_identity_id
    assert _recompute(ledger, p) == expected
    # and the future does matter for the next prediction
    assert ledger.predictions.generate(s.id).history_hash != p.history_hash


def test_incremental_state_equals_a_fresh_rebuild(ledger):
    """Random mix of spins, misses, gaps, corrections, sessions and imports."""
    from datetime import datetime, timedelta, timezone

    rng = np.random.default_rng(4)
    active = [ledger.start("a"), ledger.start("b")]
    recorded = []
    for step in range(150):
        s = active[int(rng.integers(len(active)))]
        action = rng.random()
        if action < 0.60:
            recorded.append(ledger.sessions.record_manual_spin(s.id, str(rng.integers(0, 37))))
        elif action < 0.67:
            ledger.sessions.record_missed(s.id, "m")
        elif action < 0.72:
            ledger.sessions.declare_gap(s.id, "g")
        elif action < 0.78 and recorded:
            o = recorded[int(rng.integers(len(recorded)))]
            label = ledger.rows(
                f"SELECT COALESCE((SELECT new_label FROM outcome_corrections WHERE outcome_id={o.id} "
                f"ORDER BY id DESC LIMIT 1), '{o.label}')"
            )[0][0]
            ledger.sessions.correct_outcome(o.id, str((int(label) + 1) % 37), reason="r", author="a")
        elif action < 0.80:
            when = datetime(2020, 1, 1, tzinfo=timezone.utc) + timedelta(days=int(rng.integers(1000)))
            active.append(ledger.start("import", event_started_at=when))
        if ledger.predictions.list_for_session(s.id) and ledger.predictions.list_for_session(s.id)[-1].status == "PENDING":
            continue
        p = ledger.predictions.generate(s.id)
        assert _recompute(ledger, p) == (p.history_hash, p.sample_size, p.probabilities["NUMBER_DISTRIBUTION"]), step


def test_wheels_share_history_only_with_themselves(ledger):
    a1 = ledger.start("a1", wheel_name="A")
    a2 = ledger.start("a2", wheel_name="A")
    b = ledger.start("b", wheel_name="B")
    for label in ("1", "2", "3"):
        ledger.sessions.record_manual_spin(a1.id, label)
    assert ledger.predictions.generate(a2.id).sample_size == 3
    assert ledger.predictions.generate(b.id).sample_size == 0


def test_synthetic_spins_never_enter_real_history(ledger):
    s = ledger.start()
    ledger.sessions.record_manual_spin(s.id, "1")
    ledger.sessions.record_outcome(s.id, "2", source="synthetic_test")
    ledger.sessions.record_manual_spin(s.id, "3")
    with SqlAlchemyUnitOfWork(ledger.factory, read_only=True) as uow:
        h = read_history(uow.db, s.wheel_identity_id, current_watermark(uow.db), s.id)
    assert h.segments == (("1",), ("3",)) and h.sample_size == 2


def test_segments_break_at_missed_gap_and_session(ledger):
    a = ledger.start("a")
    b = ledger.start("b")
    for label in ("1", "2"):
        ledger.sessions.record_manual_spin(a.id, label)
    ledger.sessions.record_missed(a.id, "m")
    ledger.sessions.record_manual_spin(a.id, "3")
    ledger.sessions.declare_gap(a.id, "g")
    ledger.sessions.record_missed(a.id, "m")
    ledger.sessions.record_manual_spin(a.id, "4")
    ledger.sessions.record_manual_spin(b.id, "5")
    with SqlAlchemyUnitOfWork(ledger.factory, read_only=True) as uow:
        w = current_watermark(uow.db)
        h = read_history(uow.db, a.wheel_identity_id, w, b.id)
        assert h.segments == (("1", "2"), ("3",), ("4",), ("5",)) and not h.ends_broken
        assert read_history(uow.db, a.wheel_identity_id, w, a.id).ends_broken


def test_restart_continues_with_identical_state(ledger):
    s = ledger.start()
    for label in ("1", "2", "3"):
        ledger.sessions.record_manual_spin(s.id, label)
    before = ledger.predictions.generate(s.id, role="SHADOW")
    ledger.reopen()
    after = ledger.predictions.generate(s.id)
    assert (after.history_hash, after.probabilities) == (before.history_hash, before.probabilities)
    assert ledger.predictions.get(before.id).status == "PENDING"
    ledger.sessions.record_manual_spin(s.id, "9")
    assert ledger.predictions.get(before.id).status == "EVALUATED"


# --- durability --------------------------------------------------------------

WORKER = """
import sys
from pathlib import Path
from rob_run.prediction.service import PredictionService
from rob_run.sessions.service import SessionService
from rob_run.storage.database import DatabaseConfig, create_db_engine, create_session_factory
factory = create_session_factory(create_db_engine(DatabaseConfig.for_sqlite_path(Path(sys.argv[1]))))
sessions, predictions = SessionService(factory), PredictionService(factory)
sid = int(sys.argv[2])
i = 0
while True:
    p = predictions.generate(sid)
    print("P", p.id, flush=True)
    o = sessions.record_manual_spin(sid, str(i % 37))
    print("O", o.id, flush=True)
    i += 1
"""


def test_kill_loses_no_committed_row_and_leaves_no_half_step(ledger):
    s = ledger.start()
    ledger.engine.dispose()
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    reported = []
    # The delay counts from the worker's first committed step, not from process start: importing the
    # models takes about 2 s, so a fixed delay from start could kill the worker before it did any work.
    for delay in (0.2, 0.35, 0.6):
        # after a kill a prediction may be pending: finish it so the worker can continue
        if ledger.rows("SELECT count(*) FROM prediction_sets")[0][0] != ledger.rows("SELECT count(*) FROM spin_outcomes")[0][0]:
            reported.append(("O", ledger.sessions.record_manual_spin(s.id, "0").id))
        proc = subprocess.Popen(
            [sys.executable, "-c", WORKER, str(ledger.path), str(s.id)], stdout=subprocess.PIPE, text=True, env=env
        )
        first = proc.stdout.readline()
        time.sleep(delay)
        proc.send_signal(signal.SIGTERM)  # TerminateProcess on Windows: no cleanup code runs
        out = first + proc.communicate()[0]
        reported += [(x.split()[0], int(x.split()[1])) for x in out.splitlines() if len(x.split()) == 2]
    con = sqlite3.connect(ledger.path)
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    sets = {r[0] for r in con.execute("SELECT id FROM prediction_sets")}
    outcomes = {r[0] for r in con.execute("SELECT id FROM spin_outcomes")}
    assert len(reported) > 10
    assert {i for kind, i in reported if kind == "P"} <= sets
    assert {i for kind, i in reported if kind == "O"} <= outcomes
    # every slot resolved, every outcome scored on three targets, every set complete
    assert con.execute("SELECT count(*) FROM spin_slots").fetchone() == con.execute(
        "SELECT count(*) FROM slot_resolutions").fetchone()
    assert con.execute("SELECT count(*) FROM evaluations").fetchone()[0] == 3 * len(outcomes)
    assert con.execute("SELECT count(*) FROM predictions").fetchone()[0] == 3 * len(sets)
    assert len(sets) - len(outcomes) in (0, 1)
    con.close()


def test_scripted_session_with_missed_spin_correction_and_restart(ledger):
    """M2 acceptance: workflow steps 2-3, 6-8 and 10-14, checked against an independent record."""
    s = ledger.start("Acceptance", wheel_name="Table 1", game_name="Game", game_version="1")
    plan = ["17", None, "0", "8", "8", "32", None, "5"]
    record = {}
    for i, label in enumerate(plan, start=1):
        p = ledger.predictions.generate(s.id)
        assert p.target_sequence_index == i
        if label is None:
            ledger.sessions.record_missed(s.id, "not seen")
            record[p.id] = "TARGET_MISSED"
        else:
            ledger.sessions.record_manual_spin(s.id, label)
            record[p.id] = label
        if i == 4:
            ledger.reopen()
    spins = ledger.sessions.list_spins(s.id)
    ledger.sessions.correct_outcome(spins[0].id, "18", reason="typed wrong", author="user")
    ledger.reopen()
    for set_id, expected in record.items():
        p = ledger.predictions.get(set_id)
        if expected == "TARGET_MISSED":
            assert p.status == expected
        else:
            assert p.status == "EVALUATED"
            details = ledger.predictions.evaluations(set_id)["NUMBER_DISTRIBUTION"]["details"]
            assert details["actual"] == expected
    assert ledger.sessions.current_labels(s.id) == ["18", "0", "8", "8", "32", "5"]
    assert [classify_parity(x).value for x in ("0", "8")] == ["zero", "even"]
    assert [x.sequence_index for x in spins] == [1, 3, 4, 5, 6, 8]


def test_services_do_not_share_state_between_databases(tmp_path):
    from rob_run.storage.database import run_migrations

    factories = []
    engines = []
    for name in ("a.db", "b.db"):
        cfg = DatabaseConfig.for_sqlite_path(tmp_path / name)
        run_migrations(cfg)
        engines.append(create_db_engine(cfg))
        factories.append(create_session_factory(engines[-1]))
    for factory, n in zip(factories, (5, 0)):
        svc = SessionService(factory)
        s = svc.create_session("x", EU)
        svc.start_session(s.id)
        for _ in range(n):
            svc.record_manual_spin(s.id, "1")
        assert PredictionService(factory).generate(s.id).sample_size == n
    for engine in engines:
        engine.dispose()
