"""Automated tests for Phase 3 Statistical Analysis Engine."""

from datetime import datetime, timezone

import numpy as np
import pytest

from rob_run.domain.models import SpinOutcome
from rob_run.domain.wheels import GameRuleConfig, SectorDefinition, classify_parity
from rob_run.stats import SampleSizeStatus, analyze_outcomes, dirichlet_posterior


def _make_outcomes(labels: list[str], source: str = "synthetic_test") -> list[SpinOutcome]:
    now = datetime(2026, 12, 2, 20, 45, 0, tzinfo=timezone.utc)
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


def test_known_counts_parity_and_empty_sectors() -> None:
    # 10 spins: 2 zeros ("0", "00"), 5 odd, 3 even
    cfg = GameRuleConfig.default_american()
    labels = ["0", "00", "1", "3", "5", "7", "9", "2", "4", "6"]
    report = analyze_outcomes(
        _make_outcomes(labels, source="manual"),
        cfg,
        rolling_window_size=5,
        monte_carlo_simulations=500,
    )

    assert report.total_spins == 10
    assert report.data_sources == ("manual",)
    assert report.sample_size_status is SampleSizeStatus.INSUFFICIENT_DATA
    assert report.parity.odd_count == 5
    assert report.parity.even_count == 3
    assert report.parity.zero_count == 2
    assert np.isclose(report.parity.odd_proportion_non_zero, 5 / 8)
    assert np.isclose(report.parity.zero_proportion_all, 2 / 10)
    assert report.sectors == ()  # No sectors configured -> never invented
    assert len(report.rolling_window) == 6  # 10 - 5 + 1
    assert not report.numbers.fairness.asymptotic_valid


def test_configured_sectors_and_mixed_source_warning() -> None:
    cfg = GameRuleConfig.default_european().model_copy(
        update={
            "sectors": (
                SectorDefinition(name="ZeroNeighbors", labels=("0", "32", "26")),
                SectorDefinition(name="TiersSample", labels=("27", "13", "36")),
            )
        }
    )
    outcomes = _make_outcomes(["0", "32", "1"], source="manual") + _make_outcomes(
        ["27", "26"], source="synthetic_test"
    )
    report = analyze_outcomes(outcomes, cfg, monte_carlo_simulations=200)

    assert len(report.sectors) == 2
    s_zero = report.sectors[0]
    assert s_zero.name == "ZeroNeighbors"
    assert s_zero.observed_count == 3
    assert np.isclose(s_zero.theoretical_proportion, 3 / 37)
    assert any("mixes synthetic_test" in lim for lim in report.limitations)


def test_fair_european_wheel_not_flagged_as_biased() -> None:
    cfg = GameRuleConfig.default_european()
    rng = np.random.default_rng(123)
    draws = rng.choice(cfg.labels, size=1000, replace=True).tolist()
    report = analyze_outcomes(_make_outcomes(draws), cfg, monte_carlo_simulations=1000, rng_seed=123)

    assert report.sample_size_status is SampleSizeStatus.STATISTICALLY_POWERED
    assert report.numbers.fairness.asymptotic_valid
    assert report.numbers.entropy_ratio > 0.97
    # On a fair RNG sample, FDR-adjusted p-values should not falsely claim bias at alpha=0.01
    assert all(p > 0.01 for p in report.fdr_adjusted_p_values.values())


def test_biased_wheel_detected_by_chi_square_and_fdr() -> None:
    cfg = GameRuleConfig.default_european()
    rng = np.random.default_rng(7)
    probs = np.full(37, 0.85 / 36.0)
    probs[0] = 0.15  # Strong planted bias on pocket "0" (vs 1/37 ≈ 0.027)
    draws = rng.choice(cfg.labels, size=1000, replace=True, p=probs).tolist()

    report = analyze_outcomes(_make_outcomes(draws), cfg, monte_carlo_simulations=1000, rng_seed=7)
    assert report.numbers.fairness.p_value < 0.001
    assert report.numbers.monte_carlo_p_value < 0.01
    assert report.numbers.max_count.familywise_p_value < 0.01
    assert report.fdr_adjusted_p_values["global_number_mc"] < 0.01


def test_dirichlet_posterior_and_invalid_inputs() -> None:
    post = dirichlet_posterior(np.array([10, 0, 0]), prior_strength=1.0, level=0.95)
    assert np.isclose(sum(post.posterior_means), 1.0)
    assert post.posterior_means[0] > post.posterior_means[1]

    with pytest.raises(ValueError, match="At least one SpinOutcome"):
        analyze_outcomes([], GameRuleConfig.default_european())

    with pytest.raises(ValueError, match="invalid"):
        analyze_outcomes(_make_outcomes(["00"]), GameRuleConfig.default_european())
