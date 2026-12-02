"""Core Phase 3 statistical analysis engine over validated SpinOutcome sequences."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence

import numpy as np
import scipy.stats
from statsmodels.sandbox.stats.runs import runstest_1samp
from statsmodels.stats.proportion import proportion_confint

from rob_run.domain.models import SpinOutcome
from rob_run.domain.wheels import GameRuleConfig, Parity, WheelSpec, classify_parity
from rob_run.stats.bias import (
    FairnessResult,
    MaxCountResult,
    chi_square_fairness,
    max_count_test,
    monte_carlo_global_pvalue,
)


class SampleSizeStatus(str, Enum):
    """Sample-size adequacy tier for statistical interpretation."""

    INSUFFICIENT_DATA = "insufficient_data"
    EXPLORATORY = "exploratory"
    STATISTICALLY_POWERED = "statistically_powered"


@dataclass(frozen=True, slots=True)
class ParityDistributionReport:
    """Odd / Even / Zero counts, Wilson 95% CIs, and exact binomial test."""

    total_spins: int
    odd_count: int
    even_count: int
    zero_count: int
    odd_proportion_all: float
    even_proportion_all: float
    zero_proportion_all: float
    odd_proportion_non_zero: float | None
    odd_non_zero_ci95: tuple[float, float] | None
    zero_ci95: tuple[float, float]
    theoretical_odd_non_zero: float | None
    theoretical_zero: float
    binomial_p_value_odd_vs_even: float | None


@dataclass(frozen=True, slots=True)
class SectorFrequencyItem:
    """Observed vs. theoretical baseline frequency for one configured wheel sector."""

    name: str
    pocket_count: int
    observed_count: int
    expected_count: float
    observed_proportion: float
    theoretical_proportion: float
    ci95: tuple[float, float]
    binomial_p_value: float
    fdr_adjusted_p_value: float | None = None


@dataclass(frozen=True, slots=True)
class NumberFrequencyReport:
    """Per-pocket frequency summary, entropy, global fairness, and max-count test."""

    labels: tuple[str, ...]
    observed_counts: tuple[int, ...]
    expected_counts: tuple[float, ...]
    ci95_bounds: tuple[tuple[float, float], ...]
    shannon_entropy: float
    max_entropy: float
    entropy_ratio: float
    fairness: FairnessResult
    monte_carlo_p_value: float
    max_count: MaxCountResult


@dataclass(frozen=True, slots=True)
class RollingWindowPoint:
    """Rolling-window summary ending at a specific chronological spin index."""

    end_index: int
    window_size: int
    odd_proportion_non_zero: float | None
    zero_proportion: float
    shannon_entropy: float


@dataclass(frozen=True, slots=True)
class IndependenceReport:
    """Sequential independence checks (Wald-Wolfowitz runs test and lag-1 autocorrelation)."""

    runs_z_stat: float | None
    runs_p_value: float | None
    lag1_wheel_autocorr: float | None


@dataclass(frozen=True, slots=True)
class StatisticalAnalysisReport:
    """Complete, scientifically guarded Phase 3 statistical analysis report."""

    total_spins: int
    data_sources: tuple[str, ...]
    sample_size_status: SampleSizeStatus
    parity: ParityDistributionReport
    sectors: tuple[SectorFrequencyItem, ...]
    numbers: NumberFrequencyReport
    independence: IndependenceReport
    rolling_window: tuple[RollingWindowPoint, ...]
    fdr_adjusted_p_values: dict[str, float]
    limitations: tuple[str, ...]


def _wilson_ci(count: int, total: int, alpha: float = 0.05) -> tuple[float, float]:
    lo, hi = proportion_confint(count, total, alpha=alpha, method="wilson")
    return (float(lo), float(hi))


def _compute_parity_report(labels: Sequence[str], wheel: WheelSpec) -> ParityDistributionReport:
    total = len(labels)
    parities = [classify_parity(lbl) for lbl in labels]
    odd_c = sum(1 for p in parities if p is Parity.ODD)
    even_c = sum(1 for p in parities if p is Parity.EVEN)
    zero_c = sum(1 for p in parities if p is Parity.ZERO)
    non_zero = odd_c + even_c

    prob_by_label = dict(zip(wheel.labels, wheel.probabilities))
    theo_odd = sum(prob_by_label[lbl] for lbl in wheel.labels if classify_parity(lbl) is Parity.ODD)
    theo_even = sum(prob_by_label[lbl] for lbl in wheel.labels if classify_parity(lbl) is Parity.EVEN)
    theo_zero = sum(prob_by_label[lbl] for lbl in wheel.labels if classify_parity(lbl) is Parity.ZERO)
    theo_non_zero = theo_odd + theo_even

    theo_odd_nz = (theo_odd / theo_non_zero) if theo_non_zero > 0 else None
    if non_zero > 0 and theo_odd_nz is not None:
        odd_prop_nz = odd_c / non_zero
        odd_ci_nz = _wilson_ci(odd_c, non_zero)
        binom_p = float(scipy.stats.binomtest(odd_c, non_zero, p=theo_odd_nz).pvalue)
    else:
        odd_prop_nz = None
        odd_ci_nz = None
        binom_p = None

    return ParityDistributionReport(
        total_spins=total,
        odd_count=odd_c,
        even_count=even_c,
        zero_count=zero_c,
        odd_proportion_all=odd_c / total,
        even_proportion_all=even_c / total,
        zero_proportion_all=zero_c / total,
        odd_proportion_non_zero=odd_prop_nz,
        odd_non_zero_ci95=odd_ci_nz,
        zero_ci95=_wilson_ci(zero_c, total),
        theoretical_odd_non_zero=theo_odd_nz,
        theoretical_zero=theo_zero,
        binomial_p_value_odd_vs_even=binom_p,
    )


def _compute_sector_reports(
    labels: Sequence[str],
    rule_config: GameRuleConfig,
    wheel: WheelSpec,
) -> tuple[SectorFrequencyItem, ...]:
    if not rule_config.sectors:
        return ()
    total = len(labels)
    prob_by_label = dict(zip(wheel.labels, wheel.probabilities))
    items: list[SectorFrequencyItem] = []
    raw_pvals: list[float] = []
    for sector in rule_config.sectors:
        sector_set = set(sector.labels)
        obs = sum(1 for lbl in labels if lbl in sector_set)
        theo_p = float(sum(prob_by_label[lbl] for lbl in sector.labels))
        pval = float(scipy.stats.binomtest(obs, total, p=theo_p).pvalue)
        raw_pvals.append(pval)
        items.append(
            SectorFrequencyItem(
                name=sector.name,
                pocket_count=len(sector.labels),
                observed_count=obs,
                expected_count=total * theo_p,
                observed_proportion=obs / total,
                theoretical_proportion=theo_p,
                ci95=_wilson_ci(obs, total),
                binomial_p_value=pval,
            )
        )
    adj = scipy.stats.false_discovery_control(raw_pvals, method="bh")
    return tuple(
        SectorFrequencyItem(
            name=it.name,
            pocket_count=it.pocket_count,
            observed_count=it.observed_count,
            expected_count=it.expected_count,
            observed_proportion=it.observed_proportion,
            theoretical_proportion=it.theoretical_proportion,
            ci95=it.ci95,
            binomial_p_value=it.binomial_p_value,
            fdr_adjusted_p_value=float(adj_p),
        )
        for it, adj_p in zip(items, adj)
    )


def _compute_independence(labels: Sequence[str], wheel: WheelSpec) -> IndependenceReport:
    binary_nz = [1 if classify_parity(lbl) is Parity.ODD else 0 for lbl in labels if classify_parity(lbl) is not Parity.ZERO]
    runs_z: float | None = None
    runs_p: float | None = None
    if len(binary_nz) >= 10 and len(set(binary_nz)) == 2:
        z_stat, p_val = runstest_1samp(np.asarray(binary_nz, dtype=float), correction=True)
        if np.isfinite(z_stat) and np.isfinite(p_val):
            runs_z = float(z_stat)
            runs_p = float(p_val)

    lag1: float | None = None
    if len(labels) >= 3:
        indices = np.array([wheel.pocket_index(lbl) for lbl in labels], dtype=float)
        if np.std(indices[:-1]) > 0 and np.std(indices[1:]) > 0:
            corr = float(np.corrcoef(indices[:-1], indices[1:])[0, 1])
            if np.isfinite(corr):
                lag1 = corr
    return IndependenceReport(runs_z_stat=runs_z, runs_p_value=runs_p, lag1_wheel_autocorr=lag1)


def _compute_rolling_window(
    labels: Sequence[str], wheel: WheelSpec, window_size: int
) -> tuple[RollingWindowPoint, ...]:
    if window_size <= 0 or len(labels) < window_size:
        return ()
    label_to_idx = {lbl: i for i, lbl in enumerate(wheel.labels)}
    points: list[RollingWindowPoint] = []
    for end in range(window_size, len(labels) + 1):
        chunk = labels[end - window_size : end]
        parities = [classify_parity(lbl) for lbl in chunk]
        odd_c = sum(1 for p in parities if p is Parity.ODD)
        even_c = sum(1 for p in parities if p is Parity.EVEN)
        zero_c = sum(1 for p in parities if p is Parity.ZERO)
        nz = odd_c + even_c
        counts = np.zeros(len(wheel.labels), dtype=float)
        for lbl in chunk:
            counts[label_to_idx[lbl]] += 1.0
        ent = float(scipy.stats.entropy(counts / window_size))
        points.append(
            RollingWindowPoint(
                end_index=end,
                window_size=window_size,
                odd_proportion_non_zero=(odd_c / nz) if nz > 0 else None,
                zero_proportion=zero_c / window_size,
                shannon_entropy=ent,
            )
        )
    return tuple(points)


def analyze_outcomes(
    outcomes: Sequence[SpinOutcome],
    rule_config: GameRuleConfig,
    *,
    rolling_window_size: int = 20,
    monte_carlo_simulations: int = 2000,
    rng_seed: int = 42,
) -> StatisticalAnalysisReport:
    """Run a scientifically guarded statistical analysis on validated SpinOutcomes."""
    if not outcomes:
        raise ValueError("At least one SpinOutcome is required for statistical analysis.")

    wheel = rule_config.to_wheel_spec()
    labels = [o.label for o in outcomes]
    unknown = set(labels) - set(wheel.labels)
    if unknown:
        raise ValueError(f"Outcomes contain labels invalid for '{rule_config.name}': {sorted(unknown)}")

    sources = tuple(sorted({o.source for o in outcomes}))
    total = len(labels)
    pocket_count = len(wheel.labels)

    if total < 30:
        sample_status = SampleSizeStatus.INSUFFICIENT_DATA
    elif total < 5 * pocket_count:
        sample_status = SampleSizeStatus.EXPLORATORY
    else:
        sample_status = SampleSizeStatus.STATISTICALLY_POWERED

    label_to_pos = {lbl: i for i, lbl in enumerate(wheel.labels)}
    counts = np.zeros(pocket_count, dtype=np.int64)
    for lbl in labels:
        counts[label_to_pos[lbl]] += 1

    fairness = chi_square_fairness(counts, wheel)
    rng = np.random.default_rng(rng_seed)
    mc_p = monte_carlo_global_pvalue(counts, wheel, monte_carlo_simulations, rng)
    max_cnt = max_count_test(counts, wheel, monte_carlo_simulations, rng)

    probs_emp = counts / total
    ent = float(scipy.stats.entropy(probs_emp))
    max_ent = float(np.log(pocket_count))
    ci_bounds = tuple(_wilson_ci(int(c), total) for c in counts)
    number_report = NumberFrequencyReport(
        labels=wheel.labels,
        observed_counts=tuple(int(c) for c in counts),
        expected_counts=fairness.expected_counts,
        ci95_bounds=ci_bounds,
        shannon_entropy=ent,
        max_entropy=max_ent,
        entropy_ratio=(ent / max_ent) if max_ent > 0 else 1.0,
        fairness=fairness,
        monte_carlo_p_value=mc_p,
        max_count=max_cnt,
    )

    parity_report = _compute_parity_report(labels, wheel)
    sector_reports = _compute_sector_reports(labels, rule_config, wheel)
    independence = _compute_independence(labels, wheel)
    rolling = _compute_rolling_window(labels, wheel, rolling_window_size)

    test_pvals: dict[str, float] = {"global_number_mc": mc_p}
    if parity_report.binomial_p_value_odd_vs_even is not None:
        test_pvals["odd_vs_even_binomial"] = parity_report.binomial_p_value_odd_vs_even
    if independence.runs_p_value is not None:
        test_pvals["odd_even_runs"] = independence.runs_p_value
    for sec in sector_reports:
        test_pvals[f"sector:{sec.name}"] = sec.binomial_p_value

    adj_vals = scipy.stats.false_discovery_control(list(test_pvals.values()), method="bh")
    fdr_map = {k: float(v) for k, v in zip(test_pvals.keys(), adj_vals)}

    limitations: list[str] = [
        "Statistical tests evaluate consistency with the configured theoretical baseline; low p-values do not automatically establish future predictability."
    ]
    if sample_status is not SampleSizeStatus.STATISTICALLY_POWERED:
        limitations.append(
            f"Sample size (N={total}) is below {5 * pocket_count} spins; per-pocket asymptotic chi-square assumptions are not met."
        )
    if "synthetic_test" in sources and len(sources) > 1:
        limitations.append("WARNING: Dataset mixes synthetic_test data with other observation sources.")
    if not rule_config.sectors:
        limitations.append("No wheel sectors configured in GameRuleConfig; sector analysis omitted.")

    return StatisticalAnalysisReport(
        total_spins=total,
        data_sources=sources,
        sample_size_status=sample_status,
        parity=parity_report,
        sectors=sector_reports,
        numbers=number_report,
        independence=independence,
        rolling_window=rolling,
        fdr_adjusted_p_values=fdr_map,
        limitations=tuple(limitations),
    )
