"""Automated tests for Phase 3 Statistical Analysis Engine (known-answer & non-uniform)."""

from datetime import datetime, timezone
import math

import numpy as np
import pytest
import scipy.stats

from rob_run.domain.models import SpinOutcome
from rob_run.domain.wheels import (
    GameRuleConfig,
    SectorDefinition,
    WheelKind,
    WheelSpec,
    classify_parity,
)
from rob_run.stats import (
    AsymptoticAdequacy,
    analyze_outcomes,
    chi_square_fairness,
    dirichlet_posterior,
    max_count_test,
    monte_carlo_global_pvalue,
)
from rob_run.stats.engine import _circular_lag1_correlation


def _make_outcomes(labels: list[str], source: str = "synthetic_test") -> list[SpinOutcome]:
    now = datetime(2026, 12, 2, 21, 0, 0, tzinfo=timezone.utc)
    return [
        SpinOutcome(
            id=i + 1,
            session_id=1,
            sequence_index=i + 1,
            label=lbl,
            parity=classify_parity(lbl).value,
            source=source,
            recorded_at=now,
        )
        for i, lbl in enumerate(labels)
    ]


def test_known_answer_pearson_chi_square_and_mc_floor() -> None:
    wheel = WheelSpec(
        kind=WheelKind.CUSTOM,
        labels=("1", "2"),
        colours=("red", "black"),
        clockwise_order=("1", "2"),
        probabilities=np.array([0.5, 0.5]),
    )
    res = chi_square_fairness(np.array([12, 8]), wheel)
    # Hand-calculated: (12-10)^2/10 + (8-10)^2/10 = 0.8, df=1
    assert np.isclose(res.statistic, 0.8)
    assert res.degrees_of_freedom == 1
    assert np.isclose(res.p_value, math.erfc(math.sqrt(0.8 / 2.0)), atol=1e-6)
    assert res.asymptotic_valid

    mc_p = monte_carlo_global_pvalue(np.array([10, 0]), wheel, 99, np.random.default_rng(1))
    assert mc_p >= 1.0 / 100.0
    assert mc_p <= 1.0


def test_known_answer_binomial_wilson_and_dirichlet() -> None:
    # 4 odd ("1"), 0 even ("2"), N=4 -> exact two-sided binomial p = 2 * (0.5^4) = 0.125
    cfg = GameRuleConfig(
        name="TwoPocket",
        wheel_kind=WheelKind.CUSTOM,
        labels=("1", "2"),
        colours=("red", "black"),
        clockwise_order=("1", "2"),
    )
    rep = analyze_outcomes(_make_outcomes(["1", "1", "1", "1"]), cfg, monte_carlo_simulations=100)
    assert np.isclose(rep.parity.binomial_p_value_odd_vs_even, 0.125)

    # Wilson 95% CI for 50/100: [0.40383, 0.59617]
    rep_100 = analyze_outcomes(
        _make_outcomes(["1"] * 50 + ["2"] * 50), cfg, monte_carlo_simulations=100
    )
    lo, hi = rep_100.parity.odd_non_zero_ci95
    assert np.isclose(lo, 0.40383, atol=1e-4)
    assert np.isclose(hi, 0.59617, atol=1e-4)

    # Dirichlet posterior: counts=(3, 1), prior_strength=1.0 -> (4/6, 2/6)
    post = dirichlet_posterior(np.array([3, 1]), prior_strength=1.0, level=0.95)
    assert np.isclose(post.posterior_means[0], 2.0 / 3.0)
    assert np.isclose(post.posterior_means[1], 1.0 / 3.0)


def test_known_answer_bh_fdr_and_no_double_adjustment() -> None:
    # Known BH example: raw [0.01, 0.04, 0.03] -> adjusted [0.03, 0.04, 0.04]
    adj = scipy.stats.false_discovery_control([0.01, 0.04, 0.03], method="bh")
    assert np.allclose(adj, [0.03, 0.04, 0.04])

    cfg = GameRuleConfig.default_european().model_copy(
        update={
            "sectors": (
                SectorDefinition(name="ZeroNeighbors", labels=("0", "32", "26")),
                SectorDefinition(name="TiersSample", labels=("27", "13", "36")),
            )
        }
    )
    outcomes = _make_outcomes(["0", "32", "1"] * 12, source="manual")
    report = analyze_outcomes(outcomes, cfg, monte_carlo_simulations=200)
    for sec in report.sectors:
        assert report.raw_p_values[f"sector:{sec.name}"] == sec.binomial_p_value
        assert report.fdr_adjusted_p_values[f"sector:{sec.name}"] == sec.fdr_adjusted_p_value


def test_runs_test_and_circular_boundary_dependence() -> None:
    # Strictly alternating Odd/Even (20 spins) -> extreme number of runs, p < 0.001
    cfg = GameRuleConfig.default_european()
    alt_labels = ["1", "2"] * 10
    rep = analyze_outcomes(_make_outcomes(alt_labels), cfg, monte_carlo_simulations=100)
    assert rep.independence.runs_p_value is not None
    assert rep.independence.runs_p_value < 0.001

    # Circular lag-1 correlation across boundary (26 -> 0 -> 32 on European wheel)
    # Must be invariant to rotating the wheel start index
    boundary_seq = ["26", "0", "32", "15"] * 5
    rep_std = analyze_outcomes(_make_outcomes(boundary_seq), cfg, monte_carlo_simulations=100)
    rotated_order = cfg.clockwise_order[5:] + cfg.clockwise_order[:5]
    cfg_rot = cfg.model_copy(update={"clockwise_order": rotated_order})
    rep_rot = analyze_outcomes(_make_outcomes(boundary_seq), cfg_rot, monte_carlo_simulations=100)
    assert rep_std.independence.lag1_circular_wheel_corr is not None
    assert np.isclose(
        rep_std.independence.lag1_circular_wheel_corr,
        rep_rot.independence.lag1_circular_wheel_corr,
        atol=1e-10,
    )

    # Constant angle has undefined circular correlation -> None
    assert _circular_lag1_correlation(np.zeros(10)) is None


def test_non_uniform_wheel_adequacy_and_max_count_union_bound() -> None:
    # Non-uniform 37-pocket wheel where pocket "0" has p=0.001 -> at N=200 (> 5*37),
    # expected count for "0" is 0.2 < 5, so asymptotic chi-square is NOT valid!
    base = GameRuleConfig.default_european()
    probs = np.full(37, 0.999 / 36.0)
    probs[0] = 0.001
    non_unif = base.model_copy(update={"probabilities": tuple(float(p) for p in probs)})
    draws = ["1"] * 200
    rep = analyze_outcomes(_make_outcomes(draws), non_unif, monte_carlo_simulations=200)
    assert rep.asymptotic_adequacy is AsymptoticAdequacy.EXPLORATORY_SMALL_EXPECTED
    assert not rep.numbers.fairness.asymptotic_valid

    # Non-uniform max-count union bound: sum_i P(X_i >= observed_max | p_i)
    w4 = WheelSpec(
        kind=WheelKind.CUSTOM,
        labels=("A", "B", "C", "D"),
        colours=("red", "black", "red", "black"),
        clockwise_order=("A", "B", "C", "D"),
        probabilities=np.array([0.7, 0.1, 0.1, 0.1]),
    )
    counts = np.array([10, 5, 0, 0])
    mc = max_count_test(counts, w4, simulations=2000, rng=np.random.default_rng(42))
    expected_union = min(1.0, float(np.sum(scipy.stats.binom.sf(9, 15, w4.probabilities))))
    assert np.isclose(mc.bonferroni_p_value, expected_union)
    assert mc.familywise_p_value <= mc.bonferroni_p_value + 0.05


def test_fair_vs_biased_european_wheel() -> None:
    cfg = GameRuleConfig.default_european()
    rng_fair = np.random.default_rng(123)
    fair_draws = rng_fair.choice(cfg.labels, size=1000, replace=True).tolist()
    rep_fair = analyze_outcomes(_make_outcomes(fair_draws), cfg, monte_carlo_simulations=1000, rng_seed=123)
    assert rep_fair.asymptotic_adequacy is AsymptoticAdequacy.ASYMPTOTIC_CHI_SQUARE_VALID
    assert rep_fair.numbers.entropy_ratio > 0.97
    assert all(p > 0.01 for p in rep_fair.fdr_adjusted_p_values.values())

    rng_bias = np.random.default_rng(7)
    probs = np.full(37, 0.85 / 36.0)
    probs[0] = 0.15
    bias_draws = rng_bias.choice(cfg.labels, size=1000, replace=True, p=probs).tolist()
    rep_bias = analyze_outcomes(_make_outcomes(bias_draws), cfg, monte_carlo_simulations=1000, rng_seed=7)
    assert rep_bias.numbers.fairness.p_value < 0.001
    assert rep_bias.fdr_adjusted_p_values["global_number_mc"] < 0.01
