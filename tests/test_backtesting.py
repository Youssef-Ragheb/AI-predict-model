"""Simulators, walk-forward, reports, replay and the segment guard of the statistics engine."""

from dataclasses import replace
import math

import numpy as np
import pytest

from rob_run.backtesting.replay import replay_session
from rob_run.backtesting.report import EXPLORATORY, build_report, calibration_bins
from rob_run.backtesting.runs import list_runs, save_report
from rob_run.backtesting.simulators import (
    biased_probabilities,
    fair_probabilities,
    sector_probabilities,
    simulate,
    simulate_changing,
)
from rob_run.backtesting.walk_forward import Cancelled, walk_forward
from rob_run.domain.wheels import GameRuleConfig, SectorDefinition
from rob_run.prediction.contracts import Predictor
from rob_run.prediction.predictors import DirichletShrinkage, UniformBaseline
from rob_run.stats import analyze_outcomes
from test_stats import _make_outcomes

EU = GameRuleConfig.default_european()
WHEEL = EU.to_wheel_spec()


class Recorder(Predictor):
    """Records everything it is shown, to prove what a forecast could have known."""

    name, version = "recorder", "1"
    log: list = []

    def __init__(self, wheel):
        super().__init__(wheel)
        self.seen = []
        Recorder.log.append(self)
        self.at_forecast = []

    @property
    def params(self):
        return {}

    def observe(self, index):
        self.seen.append(index)

    def boundary(self):
        self.seen.append("|")

    def distribution(self):
        self.at_forecast.append(list(self.seen))
        return np.full(37, 1 / 37)


# --- simulators --------------------------------------------------------------


def test_simulated_probabilities_by_hand():
    assert np.allclose(fair_probabilities(WHEEL), 1 / 37)
    p = biased_probabilities(WHEEL, {"17": 1.5})
    i = WHEEL.labels.index("17")
    assert p[i] == pytest.approx(1.5 / 37) and p.sum() == pytest.approx(1.0)
    assert np.allclose(np.delete(p, i), (1 - 1.5 / 37) / 36)
    sector = EU.sectors[1].labels
    q = sector_probabilities(WHEEL, sector, 1.2)
    assert sum(q[WHEEL.labels.index(x)] for x in sector) == pytest.approx(12 * 1.2 / 37)
    for bad in ({"17": 40.0}, {"17": -1.0}, {"99": 1.0}):
        with pytest.raises(ValueError):
            biased_probabilities(WHEEL, bad)


def test_simulation_is_seeded_and_changes_at_the_right_spin():
    only = np.eye(37)
    x = simulate_changing(only[3], only[5], 10, 4, np.random.default_rng(0))
    assert list(x) == [3] * 4 + [5] * 6
    p = biased_probabilities(WHEEL, {"0": 2.0})
    a, b = (simulate(p, 100_000, np.random.default_rng(1)) for _ in range(2))
    assert np.array_equal(a, b)
    share = (a == 0).mean()
    assert abs(share - 2 / 37) < 4 * math.sqrt(2 / 37 * 35 / 37 / 100_000)


# --- walk-forward ------------------------------------------------------------


def test_expanding_forecast_sees_exactly_the_past():
    Recorder.log.clear()
    walk_forward([[1, 2, 3], [4, 5]], WHEEL, Recorder)
    assert Recorder.log[0].at_forecast == [[], [1], [1, 2], [1, 2, 3, "|"], [1, 2, 3, "|", 4]]


def test_sliding_window_sees_only_the_last_spins_and_keeps_boundaries():
    Recorder.log.clear()
    walk_forward([[1, 2, 3], [4, 5]], WHEEL, Recorder, window=2)
    last_views = [r.at_forecast[-1] for r in Recorder.log if r.at_forecast]
    assert last_views == [[], [1], [1, 2], [2, 3, "|"], [3, "|", 4]]


def test_changing_the_future_never_changes_past_forecasts():
    x = simulate(fair_probabilities(WHEEL), 400, np.random.default_rng(2))
    y = x.copy()
    y[250:] = (y[250:] + 7) % 37
    for window in (None, 60):
        a = walk_forward([x], WHEEL, DirichletShrinkage, window=window, refit_every=10)
        b = walk_forward([y], WHEEL, DirichletShrinkage, window=window, refit_every=10)
        assert np.array_equal(a.probabilities[:251], b.probabilities[:251])
        assert not np.array_equal(a.probabilities[251:], b.probabilities[251:])


def test_warmup_is_learned_but_not_scored():
    x = list(range(10))
    full = walk_forward([x], WHEEL, DirichletShrinkage)
    part = walk_forward([x], WHEEL, DirichletShrinkage, warmup=4)
    assert np.array_equal(part.probabilities, full.probabilities[4:]) and list(part.actual) == x[4:]


def test_cancel_stops_the_run():
    with pytest.raises(Cancelled):
        walk_forward([[1] * 1000], WHEEL, UniformBaseline, should_cancel=lambda: True)
    for kwargs in ({"warmup": -1}, {"window": 0}, {"refit_every": 0}):
        with pytest.raises(ValueError):
            walk_forward([[1]], WHEEL, UniformBaseline, **kwargs)


def test_ten_thousand_spins_run_within_ten_seconds():
    import time

    x = simulate(fair_probabilities(WHEEL), 10_000, np.random.default_rng(3))
    start = time.perf_counter()
    walk_forward([x], WHEEL, DirichletShrinkage)
    assert time.perf_counter() - start < 10


# --- report ------------------------------------------------------------------


def test_uniform_report_equals_its_baseline_exactly():
    x = simulate(fair_probabilities(WHEEL), 500, np.random.default_rng(4))
    report = build_report(walk_forward([x], WHEEL, UniformBaseline), EU)
    assert report.label == EXPLORATORY
    for target in report.targets.values():
        assert target.gain == 0 and target.gain_interval == (0, 0)
        assert target.brier == target.baseline_brier and target.top_k == target.baseline_top_k
    numbers = report.targets["NUMBER_DISTRIBUTION"]
    assert numbers.log_loss == pytest.approx(math.log(37))
    assert numbers.brier == pytest.approx(36 / 37)
    assert numbers.top_k[5] == pytest.approx(5 / 37)


def test_report_matches_direct_calculation():
    x = [5, 5, 0, 12]
    r = walk_forward([x], WHEEL, lambda w: DirichletShrinkage(w, 37.0))
    expected = [1 / 37, 2 / 38, 1 / 39, 1 / 40]  # (1 + earlier hits) / (37 + spins seen)
    t = build_report(r, EU).targets["NUMBER_DISTRIBUTION"]
    assert t.log_loss == pytest.approx(-np.mean(np.log(expected)))
    assert t.gain == pytest.approx(np.mean(np.log(np.array(expected) * 37)))


def test_calibration_bins_by_hand():
    p = np.array([[0.8, 0.2], [0.8, 0.2], [0.2, 0.8], [0.2, 0.8]])
    bins = calibration_bins(p, np.array([0, 1, 1, 1]), bins=2)
    assert [(b.count, pytest.approx(b.mean_predicted), b.observed) for b in bins] == [(4, 0.2, 0.25), (4, 0.8, 0.75)]


def test_overlapping_sectors_are_left_out_of_reports():
    sectors = (SectorDefinition(name="a", labels=("0", "1")), SectorDefinition(name="b", labels=("1", "2")))
    config = EU.model_copy(update={"sectors": sectors})
    report = build_report(walk_forward([[1, 2]], WHEEL, UniformBaseline), config)
    assert set(report.targets) == {"NUMBER_DISTRIBUTION", "ODD_EVEN"}


def test_saved_backtest_round_trip(ledger):
    report = build_report(walk_forward([[1, 2, 3]], WHEEL, DirichletShrinkage), EU)
    run_id = save_report(ledger.factory, kind="walk_forward", model_name="d", config={"n": 3}, report=report)
    ((run, metrics),) = list_runs(ledger.factory)
    assert run.id == run_id and run.label == EXPLORATORY
    gain = next(m for m in metrics if m.metric == "gain" and m.target_type == "NUMBER_DISTRIBUTION")
    assert gain.value == report.targets["NUMBER_DISTRIBUTION"].gain


# --- replay ------------------------------------------------------------------


def _live_session(ledger):
    rng = np.random.default_rng(5)
    s = ledger.start()
    for i in range(25):
        ledger.predictions.generate(s.id)
        ledger.predictions.generate(s.id, predictor=UniformBaseline, role="SHADOW")
        if i % 7 == 3:
            ledger.sessions.record_missed(s.id, "m")
        else:
            o = ledger.sessions.record_manual_spin(s.id, str(rng.integers(0, 37)))
            if i % 5 == 0:
                ledger.sessions.correct_outcome(o.id, str((int(o.label) + 1) % 37), reason="r", author="a")
    return s


def test_replay_equals_the_live_ledger_exactly(ledger):
    s = _live_session(ledger)
    report = replay_session(ledger.factory, s.id)
    assert report.checked == 50 and report.mismatches == ()


def test_replay_detects_a_tampered_ledger(ledger):
    s = _live_session(ledger)
    with ledger.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER spin_outcomes_no_update")
        conn.exec_driver_sql("UPDATE spin_outcomes SET label = '36' WHERE id = 2")
    assert replay_session(ledger.factory, s.id).mismatches


# --- statistics guard (L9) ---------------------------------------------------


def test_order_statistics_never_cross_a_gap_or_session():
    labels = [str(x) for x in np.random.default_rng(6).integers(0, 37, 90)]
    outcomes = _make_outcomes(labels)
    broken = [replace(o, sequence_index=o.sequence_index + (5 if i >= 60 else 0)) for i, o in enumerate(outcomes)]
    sessions = [replace(o, session_id=1 if i < 60 else 2) for i, o in enumerate(outcomes)]
    alone = analyze_outcomes(outcomes[:60], EU, monte_carlo_simulations=200)
    for data in (broken, sessions):
        report = analyze_outcomes(data, EU, monte_carlo_simulations=200)
        assert report.independence == alone.independence
        assert report.total_spins == 90
        assert [p.end_index for p in report.rolling_window] == list(range(20, 61)) + list(range(80, 91))
        assert any("2 unbroken runs" in x for x in report.limitations)
    whole = analyze_outcomes(outcomes, EU, monte_carlo_simulations=200)
    assert whole.independence != alone.independence
    assert not any("unbroken runs" in x for x in whole.limitations)


def test_synthetic_and_real_data_cannot_be_mixed():
    mixed = _make_outcomes(["1"] * 10) + _make_outcomes(["2"] * 10, source="manual")
    with pytest.raises(ValueError, match="separately"):
        analyze_outcomes(mixed, EU)
