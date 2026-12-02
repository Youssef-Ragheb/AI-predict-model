"""Automated tests for Phase 3 Statistical Analysis Engine (known-answer & non-uniform)."""

from datetime import datetime, timezone
from fractions import Fraction
from itertools import combinations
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
from rob_run.stats.engine import _circular_lag1_correlation, _compute_independence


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


def test_asymptotic_adequacy_uses_expected_counts_not_n_lt_30() -> None:
    cfg = GameRuleConfig(
        name="TwoPocket",
        wheel_kind=WheelKind.CUSTOM,
        labels=("1", "2"),
        colours=("red", "black"),
        clockwise_order=("1", "2"),
    )
    # N=20 (<30) with 0.5/0.5 -> expected=10 >= 5 -> ASYMPTOTIC_CHI_SQUARE_VALID
    rep_valid = analyze_outcomes(_make_outcomes(["1"] * 11 + ["2"] * 9), cfg, monte_carlo_simulations=100)
    assert rep_valid.asymptotic_adequacy is AsymptoticAdequacy.ASYMPTOTIC_CHI_SQUARE_VALID
    assert rep_valid.numbers.fairness.asymptotic_valid

    # N=8 with 0.5/0.5 -> expected=4 < 5 -> EXPLORATORY_SMALL_EXPECTED
    rep_small = analyze_outcomes(_make_outcomes(["1"] * 4 + ["2"] * 4), cfg, monte_carlo_simulations=100)
    assert rep_small.asymptotic_adequacy is AsymptoticAdequacy.EXPLORATORY_SMALL_EXPECTED
    assert not rep_small.numbers.fairness.asymptotic_valid


def test_structural_zero_probabilities_handling() -> None:
    wheel = WheelSpec(
        kind=WheelKind.CUSTOM,
        labels=("A", "B", "Z"),
        colours=("red", "black", "green"),
        clockwise_order=("A", "B", "Z"),
        probabilities=np.array([0.5, 0.5, 0.0]),
    )
    # 1 & 3 & 4: Zero-prob category with zero observed count -> excluded, dof = 2 - 1 = 1
    res = chi_square_fairness(np.array([12, 8, 0]), wheel)
    assert np.isclose(res.statistic, 0.8)
    assert res.degrees_of_freedom == 1
    assert res.expected_counts == (10.0, 10.0, 0.0)
    assert res.pearson_residuals[2] == 0.0
    assert res.asymptotic_valid

    mc_p = monte_carlo_global_pvalue(np.array([12, 8, 0]), wheel, 200, np.random.default_rng(1))
    assert 0.0 < mc_p <= 1.0 and math.isfinite(mc_p)

    max_res = max_count_test(np.array([12, 8, 0]), wheel, 200, np.random.default_rng(1))
    assert math.isfinite(max_res.bonferroni_p_value) and math.isfinite(max_res.familywise_p_value)

    # 2: Zero-prob category with positive observed count -> raises ValueError
    with pytest.raises(ValueError, match="zero-probability"):
        chi_square_fairness(np.array([10, 9, 1]), wheel)
    with pytest.raises(ValueError, match="zero-probability"):
        monte_carlo_global_pvalue(np.array([10, 9, 1]), wheel, 100, np.random.default_rng(1))
    with pytest.raises(ValueError, match="zero-probability"):
        max_count_test(np.array([10, 9, 1]), wheel, 100, np.random.default_rng(1))


def test_by_fdr_default_and_overlapping_sectors() -> None:
    cfg = GameRuleConfig.default_european().model_copy(
        update={
            "sectors": (
                SectorDefinition(name="OverlapA", labels=("0", "32", "15")),
                SectorDefinition(name="OverlapB", labels=("0", "32", "26")),
            )
        }
    )
    outcomes = _make_outcomes(["0", "32", "1"] * 12, source="manual")
    rep_by = analyze_outcomes(outcomes, cfg, monte_carlo_simulations=200)
    rep_bh = analyze_outcomes(outcomes, cfg, monte_carlo_simulations=200, fdr_method="bh")

    assert rep_by.fdr_method == "by"
    assert rep_bh.fdr_method == "bh"
    assert rep_by.raw_p_values == rep_bh.raw_p_values
    # BY is more conservative (>= BH) under arbitrary/overlapping dependence
    for key in rep_by.raw_p_values:
        assert rep_by.fdr_adjusted_p_values[key] >= rep_bh.fdr_adjusted_p_values[key] - 1e-12
        assert rep_by.fdr_adjusted_p_values[key] >= rep_by.raw_p_values[key] - 1e-12


# --- M0 regressions: oracles are exhaustive enumeration or hand-derived probabilities ---


def _exact_chi_square_p(counts: tuple[int, ...], probs: tuple[Fraction, ...]) -> float:
    """Exact multinomial chi-square p-value by enumerating every outcome in rational arithmetic."""
    n = sum(counts)

    def stat(c: tuple[int, ...]) -> Fraction:
        return sum((Fraction(x) - n * p) ** 2 / (n * p) for x, p in zip(c, probs))

    def compositions(total: int, parts: int):
        if parts == 1:
            yield (total,)
            return
        for first in range(total + 1):
            for rest in compositions(total - first, parts - 1):
                yield (first, *rest)

    observed = stat(counts)
    p_value = Fraction(0)
    for c in compositions(n, len(probs)):
        if stat(c) >= observed:
            weight = Fraction(math.factorial(n))
            for x, p in zip(c, probs):
                weight *= p**x / math.factorial(x)
            p_value += weight
    return float(p_value)


def test_m0_monte_carlo_ties_hand_derived_on_european_wheel() -> None:
    wheel = GameRuleConfig.default_european().to_wheel_spec()
    for first, second in ((0, 1), (5, 30), (17, 36)):
        single = np.zeros(37, dtype=np.int64)
        single[first] = 1
        pair = single.copy()
        pair[second] = 1
        # One spin, or two distinct pockets: no result is less extreme, so p is exactly 1.
        assert monte_carlo_global_pvalue(single, wheel, 500, np.random.default_rng(3)) == 1.0
        assert monte_carlo_global_pvalue(pair, wheel, 500, np.random.default_rng(3)) == 1.0

    # Ten distinct pockets is the least extreme result possible at N=10.
    for start in range(0, 27, 3):
        spread = np.zeros(37, dtype=np.int64)
        spread[start : start + 10] = 1
        assert monte_carlo_global_pvalue(spread, wheel, 500, np.random.default_rng(start)) == 1.0


@pytest.mark.parametrize(
    ("counts", "probs"),
    [
        ((3, 2, 1), (Fraction(1, 3),) * 3),
        ((1, 2, 3, 1), (Fraction(1, 10), Fraction(1, 10), Fraction(3, 10), Fraction(1, 2))),
        ((0, 2, 2, 3), (Fraction(1, 7), Fraction(1, 7), Fraction(2, 7), Fraction(3, 7))),
    ],
)
def test_m0_monte_carlo_matches_exact_enumeration(
    counts: tuple[int, ...], probs: tuple[Fraction, ...]
) -> None:
    k = len(probs)
    wheel = WheelSpec(
        kind=WheelKind.CUSTOM,
        labels=tuple(str(i + 1) for i in range(k)),
        colours=("red",) * k,
        clockwise_order=tuple(str(i + 1) for i in range(k)),
        probabilities=np.array([float(p) for p in probs]),
    )
    sims = 40_000
    exact = _exact_chi_square_p(counts, probs)
    estimate = monte_carlo_global_pvalue(np.array(counts), wheel, sims, np.random.default_rng(11))
    assert abs(estimate - exact) < 5.0 * math.sqrt(exact * (1 - exact) / sims) + 2.0 / sims


def _runs_p(bits: list[int]) -> float:
    wheel = GameRuleConfig.default_european().to_wheel_spec()
    report = _compute_independence(["1" if b else "2" for b in bits], wheel)
    assert report.runs_p_value is not None
    return report.runs_p_value


def test_m0_runs_test_matches_exhaustive_permutations() -> None:
    def run_count(bits: tuple[int, ...]) -> int:
        return 1 + sum(a != b for a, b in zip(bits, bits[1:]))

    for n, ones in ((10, 1), (10, 2), (10, 5), (11, 3), (12, 11), (12, 6)):
        by_runs: dict[int, list[tuple[int, ...]]] = {}
        for chosen in combinations(range(n), ones):
            bits = tuple(1 if i in chosen else 0 for i in range(n))
            by_runs.setdefault(run_count(bits), []).append(bits)
        total = sum(len(v) for v in by_runs.values())
        for arrangements in by_runs.values():
            extreme = sum(len(v) for v in by_runs.values() if len(v) <= len(arrangements))
            assert math.isclose(_runs_p(list(arrangements[0])), extreme / total, rel_tol=1e-9)


def test_m0_runs_test_extreme_imbalance_hand_derived() -> None:
    # A single minority outcome gives 2 runs at either end (2 of n positions), else 3 runs.
    for n in (10, 20, 49, 50, 60, 400):
        middle = [1] * n
        middle[n // 2] = 0
        assert math.isclose(_runs_p(middle), 1.0, rel_tol=1e-9)
        for edge in (0, n - 1):
            at_edge = [1] * n
            at_edge[edge] = 0
            assert math.isclose(_runs_p(at_edge), 2.0 / n, rel_tol=1e-9)
            assert math.isclose(_runs_p([1 - b for b in at_edge]), 2.0 / n, rel_tol=1e-9)


def test_m0_runs_test_zeros_excluded_and_large_sample() -> None:
    wheel = GameRuleConfig.default_european().to_wheel_spec()
    plain = ["1", "2", "2", "1", "4", "3", "6", "5", "5", "8", "7", "2"]
    with_zeros = ["0", *plain[:4], "0", "0", *plain[4:], "0"]
    assert (
        _compute_independence(plain, wheel).runs_p_value
        == _compute_independence(with_zeros, wheel).runs_p_value
    )
    big = np.random.default_rng(2).integers(0, 2, 20_000).tolist()
    assert 0.0 <= _runs_p(big) <= 1.0
    assert _runs_p(sorted(big)) < 1e-12


def _pocket_angles(pockets: np.ndarray) -> np.ndarray:
    return 2.0 * np.pi * (np.asarray(pockets) % 37) / 37.0


def test_m0_circular_dependence_detected_at_every_pocket_shift() -> None:
    # 500 spins, each = previous + fixed shift with +/-2 pockets of noise.
    rng = np.random.default_rng(20)
    for shift in range(37):
        steps = shift + rng.integers(-2, 3, 500)
        value = _circular_lag1_correlation(_pocket_angles(np.cumsum(steps)))
        assert value is not None and value > 0.8, shift


def test_m0_circular_reflection_is_negative_and_exact_shift_is_one() -> None:
    rng = np.random.default_rng(21)
    exact = _circular_lag1_correlation(_pocket_angles(np.arange(370) * 9))
    assert exact is not None and math.isclose(exact, 1.0, abs_tol=1e-9)
    for centre in (0, 7, 18):
        pockets = [int(rng.integers(0, 37))]
        for _ in range(3000):
            pockets.append(centre - pockets[-1] + int(rng.integers(-2, 3)))
        value = _circular_lag1_correlation(_pocket_angles(np.array(pockets)))
        assert value is not None and value < -0.8, centre


def test_m0_circular_null_is_small_for_uniform_and_biased_independent_spins() -> None:
    rng = np.random.default_rng(22)
    biased = np.exp(2.0 * np.cos(2.0 * np.pi * np.arange(37) / 37.0))
    single = np.full(37, 0.6 / 36.0)
    single[4] = 0.4
    for probs in (np.full(37, 1 / 37), biased / biased.sum(), single):
        values = [
            _circular_lag1_correlation(_pocket_angles(rng.choice(37, 500, p=probs)))
            for _ in range(200)
        ]
        assert max(abs(v) for v in values) < 0.25
        assert abs(float(np.mean(values))) < 0.02


def test_m0_circular_rotation_invariance_and_degenerate_inputs() -> None:
    pockets = np.random.default_rng(23).choice(37, 300)
    base = _circular_lag1_correlation(_pocket_angles(pockets))
    for offset in (1, 9, 18):
        moved = _circular_lag1_correlation(_pocket_angles(pockets + offset))
        assert math.isclose(base, moved, abs_tol=1e-9)
    assert _circular_lag1_correlation(_pocket_angles(np.full(20, 5))) is None
    assert _circular_lag1_correlation(_pocket_angles(np.array([1, 2]))) is None
    # Perfect alternation between opposite points is perfect dependence, not zero.
    alternating = _circular_lag1_correlation(np.array([0.0, np.pi] * 20))
    assert alternating is not None and math.isclose(abs(alternating), 1.0, abs_tol=1e-9)


def test_m0_full_cover_sectors_under_non_uniform_probabilities() -> None:
    base = GameRuleConfig.default_european()
    rng = np.random.default_rng(24)
    outcomes = _make_outcomes(["1", "2", "3", "17"])
    for trial in range(150):
        raw = rng.dirichlet(np.full(37, 0.5 if trial % 2 else 5.0))
        if trial % 3 == 0:
            raw[0] = 0.0
        probs = raw / raw.sum()
        cfg = base.model_copy(
            update={
                "probabilities": tuple(float(p) for p in probs),
                "sectors": (
                    SectorDefinition(name="All", labels=base.labels),
                    SectorDefinition(name="Reversed", labels=tuple(reversed(base.labels))),
                    SectorDefinition(name="NoZero", labels=base.labels[1:]),
                ),
            }
        )
        report = analyze_outcomes(outcomes, cfg, monte_carlo_simulations=10)
        by_name = {s.name: s for s in report.sectors}
        certain = ["All", "Reversed"] + (["NoZero"] if trial % 3 == 0 else [])
        for name in certain:
            # A certain event: probability exactly 1, expected exactly N, no evidence of bias.
            assert by_name[name].theoretical_proportion == 1.0
            assert by_name[name].expected_count == 4.0
            assert by_name[name].observed_count == 4
            assert by_name[name].binomial_p_value == 1.0
        if trial % 3 != 0:
            assert math.isclose(
                by_name["NoZero"].theoretical_proportion, 1.0 - float(probs[0]), abs_tol=1e-12
            )


def test_m0_partial_sector_probability_is_not_rounded_up() -> None:
    cfg = GameRuleConfig.default_european().model_copy(
        update={"sectors": (SectorDefinition(name="Three", labels=("0", "32", "15")),)}
    )
    report = analyze_outcomes(_make_outcomes(["1"] * 5), cfg, monte_carlo_simulations=10)
    assert math.isclose(report.sectors[0].theoretical_proportion, 3 / 37, rel_tol=1e-12)
    assert math.isclose(report.sectors[0].binomial_p_value, 1.0, rel_tol=1e-9)


def test_m0_max_entropy_uses_reachable_pockets_only() -> None:
    base = GameRuleConfig.default_european()

    def numbers_for(probs: np.ndarray, labels: list[str]):
        cfg = base.model_copy(update={"probabilities": tuple(float(p) for p in probs)})
        return analyze_outcomes(_make_outcomes(labels), cfg, monte_carlo_simulations=10).numbers

    # 36 reachable pockets each seen once: entropy is maximal, so the ratio is exactly 1.
    no_zero = np.full(37, 1 / 36)
    no_zero[0] = 0.0
    numbers = numbers_for(no_zero, list(base.labels[1:]))
    assert math.isclose(numbers.max_entropy, math.log(36), rel_tol=1e-12)
    assert math.isclose(numbers.entropy_ratio, 1.0, rel_tol=1e-12)

    # Non-uniform support of 4 pockets: the bound depends on support size, not the prior.
    four = np.zeros(37)
    four[[1, 2, 3, 4]] = (0.7, 0.1, 0.1, 0.1)
    numbers = numbers_for(four, ["1", "1", "2", "2"])
    assert math.isclose(numbers.max_entropy, math.log(4), rel_tol=1e-12)
    assert math.isclose(numbers.entropy_ratio, 0.5, rel_tol=1e-12)

    # One reachable pocket: no uncertainty is possible.
    one = np.zeros(37)
    one[7] = 1.0
    numbers = numbers_for(one, ["7"] * 5)
    assert numbers.max_entropy == 0.0
    assert numbers.entropy_ratio == 1.0

    # No structural zeros: unchanged.
    numbers = numbers_for(np.full(37, 1 / 37), list(base.labels))
    assert math.isclose(numbers.max_entropy, math.log(37), rel_tol=1e-12)


def test_m0_fdr_family_membership_is_unchanged() -> None:
    cfg = GameRuleConfig.default_european().model_copy(
        update={"sectors": (SectorDefinition(name="A", labels=("0", "32")),)}
    )
    rng = np.random.default_rng(25)
    report = analyze_outcomes(
        _make_outcomes(rng.choice(cfg.labels, 100).tolist()), cfg, monte_carlo_simulations=100
    )
    assert list(report.raw_p_values) == [
        "global_number_mc",
        "odd_vs_even_binomial",
        "odd_even_runs",
        "sector:A",
    ]
    assert report.raw_p_values["odd_even_runs"] == report.independence.runs_p_value
    # Independent BY step-up on the raw values: p_(i) * m * H_m / i, cumulative minimum.
    ordered = sorted(report.raw_p_values.items(), key=lambda kv: kv[1])
    m = len(ordered)
    harmonic = sum(1 / i for i in range(1, m + 1))
    running = 1.0
    for rank in range(m, 0, -1):
        name, p = ordered[rank - 1]
        running = min(running, p * m * harmonic / rank)
        assert math.isclose(report.fdr_adjusted_p_values[name], running, rel_tol=1e-12)
