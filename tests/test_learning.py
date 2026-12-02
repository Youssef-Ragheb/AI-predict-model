"""Checkpoints, registry, training, champion/challenger, rollback and drift."""

import json
import math

import numpy as np
import pytest
from sqlalchemy.exc import IntegrityError

from rob_run.backtesting.replay import replay_session
from rob_run.backtesting.simulators import sector_probabilities, simulate
from rob_run.domain.models import ConfirmationRequired
from rob_run.domain.wheels import GameRuleConfig, WheelKind, make_fair_wheel
from rob_run.evidence.service import EvidenceService
from rob_run.learning import champion as champion_module
from rob_run.learning import registry as registry_module
from rob_run.learning import training as training_module
from rob_run.learning.champion import ALPHA, PromotionRefused, compare
from rob_run.learning.drift import THRESHOLD, DriftMonitor, arc_matrix, simulate_run_lengths
from rob_run.learning.registry import ArtifactRefused, load_model, register
from rob_run.learning.service import LearningService
from rob_run.learning.training import (
    NotEnoughData,
    read_training_data,
    save_training,
    train_calibration,
    train_logistic,
    training_due,
)
from rob_run.prediction.ewma import Ewma
from rob_run.prediction.logistic import MultinomialLogistic
from rob_run.prediction.predictors import DirichletShrinkage, UniformBaseline
from rob_run.prediction.service import PredictionService
from rob_run.storage.orm import ModelVersionRow
from rob_run.storage.repositories import SqlAlchemyUnitOfWork

EU = GameRuleConfig.default_european()
WHEEL = make_fair_wheel(WheelKind.EUROPEAN)


@pytest.fixture()
def learning(ledger):
    return LearningService(ledger.factory, ledger.predictions)


def _record(ledger, session, labels):
    for label in labels:
        ledger.sessions.record_manual_spin(session.id, str(label))


def _bulk(ledger, session, labels):
    """Insert many real spins quickly (same rows the service would write)."""
    stamp = "2026-01-01 00:00:00.000000"
    with ledger.engine.begin() as conn:
        first = ledger.sessions.open_slots(session.id) or None
        assert first is None
        for i, label in enumerate(labels, start=1):
            parity = "zero" if label == 0 else "odd" if label % 2 else "even"
            slot = conn.exec_driver_sql(
                f"INSERT INTO spin_slots (session_id, sequence_index, origin, reserved_at) VALUES ({session.id},{i},'manual','{stamp}')"
            ).lastrowid
            out = conn.exec_driver_sql(
                f"INSERT INTO spin_outcomes (session_id, sequence_index, label, parity, source, recorded_at) "
                f"VALUES ({session.id},{i},'{label}','{parity}','manual','{stamp}')"
            ).lastrowid
            conn.exec_driver_sql(
                f"INSERT INTO slot_resolutions (slot_id, kind, outcome_id, created_at) VALUES ({slot},'OUTCOME',{out},'{stamp}')"
            )


# --- checkpoints -------------------------------------------------------------


@pytest.mark.parametrize("factory", [DirichletShrinkage, lambda w: Ewma(w, min_spins=0), UniformBaseline])
def test_restored_state_equals_recomputed_state(ledger, factory):
    s = ledger.start()
    _record(ledger, s, [1, 2, 3, 4, 5])
    ledger.predictions.generate(s.id, predictor=factory, role="SHADOW")
    assert ledger.predictions.save_checkpoints() == 1
    ledger.sessions.record_missed(s.id, "m")
    _record(ledger, s, [6, 7])
    ledger.reopen()
    restored = ledger.predictions.generate(s.id, predictor=factory, role="SHADOW")
    with ledger.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER learning_checkpoints_no_delete")
        conn.exec_driver_sql("DELETE FROM learning_checkpoints")
    _record(ledger, s, [8])
    ledger.reopen()
    ledger.sessions.record_missed(s.id, "m")
    rebuilt = ledger.predictions.generate(s.id, predictor=factory)
    assert restored.sample_size == 7 and rebuilt.sample_size == 8
    assert replay_session(ledger.factory, s.id).mismatches == ()


@pytest.mark.parametrize(
    "damage",
    ["payload = payload || ' '", "payload = '{}'", "sha256 = 'x'", "payload = replace(payload, '\"counts\": [', '\"counts\": [9')"],
)
def test_corrupted_checkpoint_is_rebuilt(ledger, damage):
    s = ledger.start()
    _record(ledger, s, [1, 2, 3])
    ledger.predictions.generate(s.id, role="SHADOW")
    ledger.predictions.save_checkpoints()
    with ledger.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER learning_checkpoints_no_update")
        conn.exec_driver_sql(f"UPDATE learning_checkpoints SET {damage}")
    ledger.reopen()
    p = ledger.predictions.generate(s.id)
    assert p.sample_size == 3
    assert replay_session(ledger.factory, s.id).mismatches == ()


def test_checkpoint_with_valid_hash_but_bad_state_is_rebuilt(ledger):
    import hashlib

    s = ledger.start()
    _record(ledger, s, [1, 2, 3])
    ledger.predictions.generate(s.id, role="SHADOW")
    ledger.predictions.save_checkpoints()
    data = json.loads(ledger.rows("SELECT payload FROM learning_checkpoints")[0][0])
    data["state"]["counts"] = [1, 2]
    payload = json.dumps(data, sort_keys=True)
    with ledger.engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO learning_checkpoints (wheel_identity_id, model_key_sha256, payload, sha256, created_at) "
            "SELECT wheel_identity_id, model_key_sha256, ?, ?, created_at FROM learning_checkpoints",
            (payload, hashlib.sha256(payload.encode()).hexdigest()),
        )
    ledger.reopen()
    ledger.predictions.generate(s.id)
    assert replay_session(ledger.factory, s.id).mismatches == ()


def test_correction_after_checkpoint_forces_a_rebuild(ledger):
    s = ledger.start()
    o = ledger.sessions.record_manual_spin(s.id, "1")
    ledger.predictions.generate(s.id, role="SHADOW")
    ledger.predictions.save_checkpoints()
    ledger.sessions.correct_outcome(o.id, "2", reason="r", author="a")
    ledger.reopen()
    ledger.predictions.generate(s.id)
    assert replay_session(ledger.factory, s.id).mismatches == ()


# --- registry and training ---------------------------------------------------


def _trained(ledger, n=2500):
    s = ledger.start()
    _bulk(ledger, s, np.random.default_rng(0).integers(0, 37, n))
    data = read_training_data(ledger.factory, s.wheel_identity_id)
    return s, data, save_training(ledger.factory, data, train_logistic(data), "test")


def _load(ledger, version):
    with SqlAlchemyUnitOfWork(ledger.factory, read_only=True) as uow:
        return load_model(uow.db, uow.db.get(ModelVersionRow, version), WHEEL)


def test_trained_model_round_trip_and_frozen_weights(ledger):
    s, data, version = _trained(ledger)
    model = _load(ledger, version)
    expected = MultinomialLogistic(WHEEL, weights=np.array(train_logistic(data)["weights"]))
    for m in (model, expected):
        m.observe_many([1, 2, 3] * 700)
    assert model.frozen and np.array_equal(model.distribution(), expected.distribution())
    assert save_training(ledger.factory, data, train_logistic(data), "again") == version  # same data, same version
    assert ledger.rows("SELECT count(*) FROM training_runs") == [(2,)]


def test_training_never_promotes(ledger, learning):
    s, _, version = _trained(ledger)
    assert learning.champion(s.wheel_identity_id) != version
    assert ledger.rows("SELECT action FROM champion_events") == [("INITIAL",)]


def test_altered_or_foreign_artifact_is_refused(ledger, monkeypatch):
    _, _, version = _trained(ledger)
    with monkeypatch.context() as m:
        m.setattr(registry_module, "library_versions", lambda: {"numpy": "0", "scipy": "0"})
        with pytest.raises(ArtifactRefused, match="retrain"):
            _load(ledger, version)
    with ledger.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER model_artifacts_no_update")
        conn.exec_driver_sql("UPDATE model_artifacts SET payload = payload || ' '")
    with pytest.raises(ArtifactRefused, match="hash"):
        _load(ledger, version)
    with ledger.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER model_artifacts_no_delete")
        conn.exec_driver_sql("DELETE FROM model_artifacts")
    with pytest.raises(ArtifactRefused, match="missing"):
        _load(ledger, version)


def test_artifact_for_another_layout_is_refused(ledger):
    _, _, version = _trained(ledger)
    with SqlAlchemyUnitOfWork(ledger.factory, read_only=True) as uow:
        row = uow.db.get(ModelVersionRow, version)
        other = make_fair_wheel(WheelKind.EUROPEAN, clockwise_order=WHEEL.clockwise_order[::-1])
        with pytest.raises(ArtifactRefused, match="layout"):
            load_model(uow.db, row, other)


def test_training_needs_enough_data_and_reason(ledger):
    s = ledger.start()
    _bulk(ledger, s, np.random.default_rng(1).integers(0, 37, 100))
    data = read_training_data(ledger.factory, s.wheel_identity_id)
    for train in (train_logistic, train_calibration):
        with pytest.raises(NotEnoughData):
            train(data)
    assert training_due(ledger.factory, s.wheel_identity_id) is None


def test_training_due_rules(ledger):
    s, _, _ = _trained(ledger)
    wheel = s.wheel_identity_id
    assert training_due(ledger.factory, wheel) is None
    assert training_due(ledger.factory, wheel, drift=True) == "drift alarm"
    _record(ledger, s, [1] * 249)
    assert training_due(ledger.factory, wheel) is None
    _record(ledger, s, [1])
    assert training_due(ledger.factory, wheel) == "250 new spins"


def test_calibration_training_stores_a_fixed_strength(ledger):
    s = ledger.start()
    _bulk(ledger, s, np.random.default_rng(2).integers(0, 37, 3200))
    data = read_training_data(ledger.factory, s.wheel_identity_id)
    trained = train_calibration(data)
    version = save_training(ledger.factory, data, trained, "test")
    model = _load(ledger, version)
    assert model.fixed and model.strength == trained["strength"]
    p = ledger.predictions.generate(s.id, predictor=lambda w: _load(ledger, version))
    assert p.model_name == "temperature_calibrated" and p.model_version_id == version


# --- champion and challengers ------------------------------------------------


@pytest.fixture()
def short_horizon(monkeypatch):
    monkeypatch.setattr(champion_module, "HORIZON", 60)


def _challenge(ledger, learning, session, predictor, horizon=60):
    with SqlAlchemyUnitOfWork(ledger.factory) as uow:
        version = register(uow.db, predictor).id
        row = champion_module.register_challenger(uow.db, session.wheel_identity_id, version, horizon)
        uow.commit()
        return version, row.id


def _play(ledger, learning, session, labels):
    for label in labels:
        learning.generate(session.id)
        ledger.sessions.record_manual_spin(session.id, str(label))


def test_promotion_rollback_and_restart_with_audit_trail(ledger, learning, short_horizon):
    s = ledger.start()
    wheel = s.wheel_identity_id
    first = learning.champion(wheel)
    version, comparison = _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 100.0))
    _play(ledger, learning, s, [17] * 59)
    with pytest.raises(PromotionRefused, match="59 of 60"):  # before the horizon
        learning.look(comparison)
    with pytest.raises(PromotionRefused, match="not been completed"):
        learning.promote(comparison, confirmed_by="user", confirm=True)
    _play(ledger, learning, s, [17])
    outcome = learning.look(comparison)
    assert outcome.spins == 60 and outcome.passed, outcome.reasons
    with pytest.raises(PromotionRefused, match="already"):  # a second look
        learning.look(comparison)
    with pytest.raises(ConfirmationRequired):
        learning.promote(comparison, confirmed_by="user")
    with pytest.raises(ConfirmationRequired):
        learning.promote(comparison, confirmed_by=" ", confirm=True)
    assert learning.champion(wheel) == first
    assert learning.promote(comparison, confirmed_by="user", confirm=True) == version

    history = {t: ledger.rows(f"SELECT * FROM {t}") for t in ("predictions", "evaluations", "spin_outcomes")}
    with pytest.raises(ConfirmationRequired):
        learning.rollback(wheel, first, reason="worse", confirmed_by="user")
    for bad in (version, 999):
        with pytest.raises(PromotionRefused):
            learning.rollback(wheel, bad, reason="x", confirmed_by="user", confirm=True)
    assert learning.rollback(wheel, first, reason="worse", confirmed_by="user", confirm=True) == first
    assert {t: ledger.rows(f"SELECT * FROM {t}") for t in history} == history

    ledger.reopen()
    again = LearningService(ledger.factory, ledger.predictions)
    assert again.champion(wheel) == first
    assert ledger.rows("SELECT action, model_version_id FROM champion_events ORDER BY id") == [
        ("INITIAL", first), ("PROMOTED", version), ("ROLLED_BACK", first)
    ]
    actions = [r[0] for r in ledger.rows("SELECT action FROM audit_events WHERE entity_type = 'champion_event'")]
    assert actions == ["champion_promoted", "champion_rolled_back"]
    assert again.generate(s.id).model_version_id == first


def test_challenger_without_gain_cannot_be_promoted(ledger, learning, short_horizon):
    s = ledger.start()
    _, comparison = _challenge(ledger, learning, s, UniformBaseline(WHEEL))
    _play(ledger, learning, s, [17] * 60)  # the champion learns this, the uniform challenger cannot
    outcome = learning.look(comparison)
    assert not outcome.passed
    with pytest.raises(PromotionRefused, match="did not pass"):
        learning.promote(comparison, confirmed_by="user", confirm=True)
    with pytest.raises(IntegrityError, match="passed comparison"):  # not even directly
        with ledger.engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO champion_events (wheel_identity_id, model_version_id, action, comparison_id, reason, "
                f"confirmed_by, created_at) SELECT wheel_identity_id, challenger_id, 'PROMOTED', id, 'x', 'x', created_at "
                f"FROM shadow_comparisons WHERE id = {comparison}"
            )


def test_comparison_is_void_if_the_champion_changed(ledger, learning, short_horizon):
    s = ledger.start()
    _, winner = _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 100.0))
    _, other = _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 200.0))
    _play(ledger, learning, s, [17] * 60)
    learning.look(winner)
    learning.promote(winner, confirmed_by="user", confirm=True)
    outcome = learning.look(other)
    assert not outcome.passed and "champion changed" in outcome.reasons[0]


def test_challenger_registration_rules(ledger, learning):
    s = ledger.start()
    wheel = s.wheel_identity_id
    with pytest.raises(PromotionRefused, match="itself"):
        learning.register_challenger(wheel, learning.champion(wheel))
    with pytest.raises(LookupError):
        learning.register_challenger(wheel, 999)
    for c in (100.0, 200.0, 300.0):
        _, comparison = _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, c), horizon=2000)
    with pytest.raises(PromotionRefused, match="At most"):
        _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 400.0), horizon=2000)
    with pytest.raises(PromotionRefused, match="at least"):
        _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 400.0), horizon=1999)
    assert learning.progress(comparison) == (0, 2000)


def test_concurrent_challengers_share_the_error_rate(ledger, learning, short_horizon):
    s = ledger.start()
    _, a = _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 100.0))
    _, b = _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 200.0))
    _, c = _challenge(ledger, learning, s, UniformBaseline(WHEEL))
    _play(ledger, learning, s, [17] * 60)
    assert learning.look(c).alpha == pytest.approx(ALPHA / 3)  # fails: still counts
    assert learning.look(a).alpha == pytest.approx(ALPHA / 3)  # passes: no longer counts
    assert learning.look(b).alpha == pytest.approx(ALPHA / 2)


def test_earlier_spins_never_count_in_a_comparison(ledger, learning, short_horizon):
    s = ledger.start()
    _play(ledger, learning, s, [17] * 10)
    _, comparison = _challenge(ledger, learning, s, DirichletShrinkage(WHEEL, 100.0))
    assert learning.progress(comparison)[0] == 0
    _play(ledger, learning, s, [17] * 5)
    assert learning.progress(comparison)[0] == 5


def test_comparison_false_positive_rate_is_small():
    """Champion and challenger are equally good (both learn noise): passes should be rare."""
    passed = 0
    for seed in range(200):
        rng = np.random.default_rng(seed)
        actual = rng.integers(0, 37, 2000)
        noise = rng.normal(0, 0.1, size=(2, 37))
        p = np.exp(noise - np.log(np.exp(noise).sum(axis=1, keepdims=True)))
        a, b = (np.tile(x, (2000, 1)) for x in p)
        passed += compare(a, b, actual, ALPHA).passed
    # the two fixed forecasts differ by luck, so this is the rate under a symmetric null
    assert passed / 200 <= 0.01 + 3 * math.sqrt(0.01 * 0.99 / 200) + 0.02


# --- drift -------------------------------------------------------------------


def test_arcs_split_the_wheel():
    m = arc_matrix(WHEEL)
    assert m.sum() == 37 and np.all(m.sum(axis=1) == 1) and list(m.sum(axis=0)) == [13, 12, 12]


def test_monitor_matches_the_vectorised_simulation():
    """Same spins through both implementations give the same alarm time."""
    p = sector_probabilities(WHEEL, [x for x, r in zip(WHEEL.labels, arc_matrix(WHEEL)[:, 0]) if r], 1.6)
    for seed in (1, 2, 3):
        expected = simulate_run_lengths(p, WHEEL, THRESHOLD, 1, 3000, seed)[0]
        rng = np.random.default_rng(seed)
        monitor = DriftMonitor(WHEEL)
        cumulative = np.cumsum(p)
        for t in range(1, 3001):
            x = min(int(np.searchsorted(cumulative, rng.random(1), side="right")[0]), 36)
            monitor.learn(WHEEL.labels[x], t)
            if monitor.alarm:
                break
        assert monitor.alarm["resolution_id"] == expected


def test_false_alarm_rate_is_about_one_per_5000_spins():
    f = simulate_run_lengths(WHEEL.probabilities, WHEEL, THRESHOLD, 300, 20_000, 99)  # not the calibration seed
    mean_run = f.clip(max=20_000).sum() / (f <= 20_000).sum()
    assert 4000 <= mean_run <= 6500, mean_run


def test_a_changed_wheel_raises_an_alarm():
    arc = [x for x, r in zip(WHEEL.labels, arc_matrix(WHEEL)[:, 1]) if r]
    p = sector_probabilities(WHEEL, arc, 1.3)
    detected = 0
    for seed in range(20):
        rng = np.random.default_rng(seed)
        monitor = DriftMonitor(WHEEL)
        spins = np.concatenate([simulate(WHEEL.probabilities, 1000, rng), simulate(p, 2000, rng)])
        for t, x in enumerate(spins, start=1):
            monitor.learn(WHEEL.labels[x], t)
        detected += monitor.alarm is not None and monitor.alarm["resolution_id"] > 1000
    assert detected >= 18


def test_alarm_is_recorded_once_suspends_the_verdict_and_can_be_reset(ledger, learning, monkeypatch):
    import rob_run.learning.service as service_module

    monkeypatch.setattr(service_module, "DriftMonitor", lambda w, **k: DriftMonitor(w, threshold=10.0, **k))
    s = ledger.start()
    wheel = s.wheel_identity_id
    _record(ledger, s, [17] * 5)
    assert not learning.check_drift(wheel).active
    _record(ledger, s, [17] * 10)
    assert learning.check_drift(wheel).active
    assert learning.check_drift(wheel).active
    assert ledger.rows("SELECT kind FROM drift_events") == [("ALARM",)]
    assert learning.drift_alarms() == frozenset({wheel})
    ledger.predictions.generate(s.id)
    verdicts = EvidenceService(ledger.factory).verdicts(learning.drift_alarms())
    assert all("a drift alarm is active" in v.failed for v in verdicts.values())
    before = ledger.rows("SELECT * FROM model_versions")
    with pytest.raises(ValueError):
        learning.reset_drift(wheel, reason="", confirmed_by="u")
    learning.reset_drift(wheel, reason="checked the wheel", confirmed_by="user")
    assert not learning.check_drift(wheel).active
    assert learning.drift_alarms() == frozenset()
    assert ledger.rows("SELECT * FROM model_versions") == before


# --- performance -------------------------------------------------------------


def test_incremental_update_is_fast(ledger):
    import time

    s = ledger.start()
    _bulk(ledger, s, np.random.default_rng(4).integers(0, 37, 3000))
    service = PredictionService(ledger.factory)
    service.generate(s.id, role="SHADOW")
    with SqlAlchemyUnitOfWork(ledger.factory, read_only=True) as uow:
        from rob_run.prediction.history import current_watermark

        times = []
        for label in range(20):
            ledger.sessions.record_manual_spin(s.id, str(label))
        config = uow.rule_configs.get(s.rule_config_id)
        mark = current_watermark(uow.db)
        for _ in range(20):
            start = time.perf_counter()
            service._state(uow.db, s.wheel_identity_id, config, DirichletShrinkage, mark)
            times.append(time.perf_counter() - start)
    assert np.percentile(times, 95) <= 0.020
    assert training_module.RETRAIN_AFTER == 250
