"""EWMA, logistic regression, features and calibration."""

import math

import numpy as np
import pytest

from gate_simulation import BASE, first_pass
from rob_run.backtesting.report import build_report, target_matrices
from rob_run.backtesting.simulators import biased_probabilities, simulate, simulate_changing
from rob_run.backtesting.walk_forward import walk_forward
from rob_run.domain.wheels import GameRuleConfig
from rob_run.prediction.calibration import TemperatureCalibrated, apply_temperature, fit_strength
from rob_run.prediction.ewma import Ewma
from rob_run.prediction.features import lag_features, pocket_angles, training_rows
from rob_run.prediction.logistic import MultinomialLogistic, _loss, choose_and_fit, fit_weights, weighted_distribution
from rob_run.prediction.predictors import DirichletShrinkage, build_predictor

EU = GameRuleConfig.default_european()
WHEEL = EU.to_wheel_spec()


# --- EWMA --------------------------------------------------------------------


def test_ewma_by_hand():
    model = Ewma(WHEEL, half_life=1.0, concentration=37.0, min_spins=0)
    for i in (5, 5, 7):
        model.observe(i)
    # weights: 5 -> 0.25 + 0.5, 7 -> 1; prior one pseudo-spin per pocket
    total = 37 + 1.75
    raw = np.ones(37)
    raw[5] += 0.75
    raw[7] += 1.0
    assert np.allclose(model.distribution(), 0.99 * raw / total + 0.01 / 37)


def test_ewma_returns_baseline_below_minimum_and_validates():
    model = Ewma(WHEEL)
    model.observe_many([3] * 1999)
    assert np.allclose(model.distribution(), 1 / 37)
    model.observe(3)
    assert model.distribution()[3] > 1 / 37
    for bad in ({"half_life": 0}, {"half_life": math.nan}, {"concentration": -1}):
        with pytest.raises(ValueError):
            Ewma(WHEEL, **bad)


# --- features ----------------------------------------------------------------


def test_features_by_hand():
    angles = pocket_angles(WHEEL)
    assert angles[WHEEL.labels.index("0")] == 0
    assert angles[WHEEL.labels.index("32")] == pytest.approx(2 * math.pi / 37)
    recent = [1, 2, 3, 4]
    expected = [math.sin(angles[i]) for i in (4, 3, 2)] + [math.cos(angles[i]) for i in (4, 3, 2)]
    assert np.allclose(lag_features(recent, angles), expected)
    assert lag_features([1, 2], angles) is None


def test_training_rows_never_cross_a_segment():
    angles = pocket_angles(WHEEL)
    segments = [[1, 2, 3, 4, 5], [6, 7], [8, 9, 10, 11]]
    x, y = training_rows(segments, angles)
    assert list(y) == [4, 5, 11]
    for row, recent in zip(x, ([1, 2, 3], [2, 3, 4], [8, 9, 10])):
        assert np.allclose(row, lag_features(recent, angles))
    assert training_rows([[1]], angles)[0].shape == (0, 6)


# --- logistic ----------------------------------------------------------------


def test_logistic_gradient_matches_finite_differences():
    rng = np.random.default_rng(0)
    x, y = np.column_stack([np.ones(30), rng.normal(size=(30, 2))]), rng.integers(0, 4, 30)
    offset, w = np.log(np.full(4, 0.25)), rng.normal(size=12)
    _, grad = _loss(w, x, y, offset, 0.7)
    for i in range(12):
        step = np.zeros(12)
        step[i] = 1e-6
        numeric = (_loss(w + step, x, y, offset, 0.7)[0] - _loss(w - step, x, y, offset, 0.7)[0]) / 2e-6
        assert grad[i] == pytest.approx(numeric, abs=1e-5)


def test_logistic_recovers_known_probabilities_and_shrinks_to_baseline():
    rng = np.random.default_rng(1)
    x = np.zeros((20_000, 6))  # intercept only: the fit must reproduce the class frequencies
    p = np.array([0.5, 0.3, 0.2])
    y = rng.choice(3, size=len(x), p=p)
    base = np.full(3, 1 / 3)
    fitted = weighted_distribution(x[:1], fit_weights(x, y, base, 1e-3), base)[0]
    assert np.allclose(fitted, np.bincount(y) / len(y), atol=1e-3)
    strong = weighted_distribution(x[:1], fit_weights(x, y, base, 1e9), base)[0]
    assert np.allclose(strong, base, atol=1e-3)


def test_regularisation_is_chosen_without_the_last_rows_of_training_data():
    rng = np.random.default_rng(2)
    x, y = rng.normal(size=(2000, 6)), rng.integers(0, 37, 2000)
    _, best = choose_and_fit(x, y, BASE)
    assert best == 1000.0  # pure noise: the strongest penalty generalises best


def test_logistic_uses_only_the_current_run_and_returns_baseline_when_short():
    weights = np.random.default_rng(3).normal(size=(37, 7))
    model = MultinomialLogistic(WHEEL, min_spins=0, weights=weights)
    model.observe_many([1, 2, 3])
    p = model.distribution()
    assert p.sum() == pytest.approx(1) and not np.allclose(p, 1 / 37)
    model.boundary()
    assert np.allclose(model.distribution(), 1 / 37)
    model.observe_many([9, 2])
    assert np.allclose(model.distribution(), 1 / 37)
    model.observe(3)
    other = MultinomialLogistic(WHEEL, min_spins=0, weights=weights)
    other.observe_many([9, 2, 3])
    assert np.array_equal(model.distribution(), other.distribution())
    with pytest.raises(ValueError):
        MultinomialLogistic(WHEEL, weights=np.zeros((2, 2)))


def test_logistic_learns_a_real_sequence_dependence():
    """Synthetic wheel: half of all spins land nine pockets after the previous one."""
    rng = np.random.default_rng(4)
    order = [WHEEL.labels.index(x) for x in WHEEL.clockwise_order]
    position, spins = 0, []
    for _ in range(6000):
        position = (position + 9) % 37 if rng.random() < 0.5 else int(rng.integers(37))
        spins.append(order[position])
    result = walk_forward([spins], WHEEL, MultinomialLogistic, warmup=2000)
    assert build_report(result, EU).targets["NUMBER_DISTRIBUTION"].gain_interval[0] > 0.05
    shrink = walk_forward([spins], WHEEL, DirichletShrinkage, warmup=2000)
    assert build_report(shrink, EU).targets["NUMBER_DISTRIBUTION"].gain < 0.01


def test_logistic_fit_on_20000_spins_is_fast_enough():
    import time

    x, y = training_rows([np.random.default_rng(5).integers(0, 37, 20_000)], pocket_angles(WHEEL))
    start = time.perf_counter()
    choose_and_fit(x, y, BASE)
    assert time.perf_counter() - start < 60


# --- calibration -------------------------------------------------------------


def test_temperature_endpoints():
    ratio = np.log(np.array([0.5, 0.3, 0.2]) * 3)
    base = np.full(3, 1 / 3)
    assert np.allclose(apply_temperature(ratio, base, 1.0), [0.5, 0.3, 0.2])
    assert np.allclose(apply_temperature(ratio, base, 0.0), base)


def test_temperature_recovers_known_overconfidence():
    rng = np.random.default_rng(6)
    base = np.full(5, 0.2)
    true_ratio = rng.normal(0, 0.8, size=(20_000, 5))
    p = apply_temperature(true_ratio, base, 1.0)
    actual = (rng.random(len(p))[:, None] > p.cumsum(axis=1)).sum(axis=1)
    assert fit_strength(2 * true_ratio, actual, base) == pytest.approx(0.5, abs=0.03)
    assert fit_strength(np.zeros((10, 5)), np.zeros(10, dtype=int), base) == 1.0


def test_calibration_uses_earlier_forecasts_only():
    x = simulate(biased_probabilities(WHEEL, {"17": 1.5}), 4200, np.random.default_rng(7))
    y = x.copy()
    y[3600:] = (y[3600:] + 11) % 37
    a = walk_forward([x], WHEEL, TemperatureCalibrated).probabilities
    b = walk_forward([y], WHEEL, TemperatureCalibrated).probabilities
    assert np.array_equal(a[:3601], b[:3601]) and not np.array_equal(a[3601:], b[3601:])


def test_calibration_starts_only_after_enough_forecasts():
    model = TemperatureCalibrated(WHEEL, min_forecasts=3000)
    inner = Ewma(WHEEL)
    x = simulate(BASE, 2999, np.random.default_rng(8))
    for i in x:
        model.observe(int(i))
        inner.observe(int(i))
    assert np.array_equal(model.distribution(), inner.distribution()) and model.strength == 1.0
    model.observe(0)
    assert model.strength != 1.0


# --- contract and nulls ------------------------------------------------------

MODELS = {
    "ewma": lambda w: Ewma(w),
    "logistic": lambda w: MultinomialLogistic(w),
    "calibrated_ewma": lambda w: TemperatureCalibrated(w),
}


@pytest.mark.parametrize("name", MODELS)
def test_models_obey_the_contract(name):
    rng = np.random.default_rng(9)
    x = rng.integers(0, 37, 3300)
    segments = [x[:1500], x[1500:1502], x[1502:]]
    full = walk_forward(segments, WHEEL, MODELS[name])
    p = full.probabilities
    assert np.all(np.isfinite(p)) and np.all(p > 0) and np.allclose(p.sum(axis=1), 1, atol=1e-12)
    assert np.allclose(p[:2000], 1 / 37)  # below the minimum sample every model is the baseline
    cut = walk_forward([x[:1500], x[1500:1502], x[1502:2600]], WHEEL, MODELS[name])
    assert np.array_equal(cut.probabilities, p[:2600])
    model = MODELS[name](WHEEL)
    rebuilt = build_predictor(model.name, model.version, model.params, WHEEL)
    assert rebuilt.params == model.params


def _gains(result):
    rows = []
    for classes, matrix in target_matrices(EU).values():
        q, b = result.probabilities @ matrix, np.asarray(WHEEL.probabilities) @ matrix
        actual = matrix[result.actual].argmax(axis=1)
        rows.append(np.log(q[np.arange(len(q)), actual] / b[actual]))
    return np.array(rows)


@pytest.mark.parametrize("name", MODELS)
def test_fair_wheel_null_per_model(name):
    """Sanity check on 10 fair wheels; the large run is recorded in TESTING.md."""
    for seed in range(10):
        x = simulate(BASE, 6000, np.random.default_rng(1000 + seed))
        assert first_pass(_gains(walk_forward([x], WHEEL, MODELS[name])))["at"] is None


def test_ewma_follows_a_changing_wheel_better_than_dirichlet():
    before, after = biased_probabilities(WHEEL, {"17": 3.0}), biased_probabilities(WHEEL, {"4": 3.0})
    x = simulate_changing(before, after, 12_000, 6000, np.random.default_rng(10))
    gains = {}
    for name, factory in (("ewma", Ewma), ("dirichlet", DirichletShrinkage)):
        r = walk_forward([x], WHEEL, factory)
        gains[name] = _gains(r)[0][6000:7000].mean()
    assert gains["ewma"] > gains["dirichlet"]
