"""Core Phase 3 statistical analysis engine over validated SpinOutcome sequences."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
import math
from typing import Literal, Sequence

import numpy as np
import scipy.special
import scipy.stats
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


class AsymptoticAdequacy(str, Enum):
    """Sample-size adequacy for asymptotic chi-square approximation (NOT statistical power)."""

    INSUFFICIENT_DATA = "insufficient_data"
    EXPLORATORY_SMALL_EXPECTED = "exploratory_small_expected"
    ASYMPTOTIC_CHI_SQUARE_VALID = "asymptotic_chi_square_valid"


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
    """Sequential independence checks.

    ``runs_p_value`` is the exact conditional two-sided Wald-Wolfowitz p-value;
    ``runs_z_stat`` is the descriptive normal score (continuity-corrected below 50 spins).
    ``lag1_circular_wheel_corr`` is descriptive only and has no p-value.
    """

    runs_z_stat: float | None
    runs_p_value: float | None
    lag1_circular_wheel_corr: float | None


@dataclass(frozen=True, slots=True)
class StatisticalAnalysisReport:
    """Complete, scientifically guarded Phase 3 statistical analysis report."""

    total_spins: int
    data_sources: tuple[str, ...]
    asymptotic_adequacy: AsymptoticAdequacy
    parity: ParityDistributionReport
    sectors: tuple[SectorFrequencyItem, ...]
    numbers: NumberFrequencyReport
    independence: IndependenceReport
    rolling_window: tuple[RollingWindowPoint, ...]
    fdr_method: str
    raw_p_values: dict[str, float]
    fdr_adjusted_p_values: dict[str, float]
    hypothesis_family_description: str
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


def _compute_sector_items_raw(
    labels: Sequence[str],
    rule_config: GameRuleConfig,
    wheel: WheelSpec,
) -> list[SectorFrequencyItem]:
    if not rule_config.sectors:
        return []
    total = len(labels)
    prob_by_label = dict(zip(wheel.labels, wheel.probabilities))
    items: list[SectorFrequencyItem] = []
    for sector in rule_config.sectors:
        sector_set = set(sector.labels)
        obs = sum(1 for lbl in labels if lbl in sector_set)
        theo_p = min(1.0, math.fsum(prob_by_label[lbl] for lbl in sector.labels))
        if all(lbl in sector_set or prob_by_label[lbl] == 0.0 for lbl in wheel.labels):
            theo_p = 1.0  # covers every reachable pocket: certain by definition
        pval = float(scipy.stats.binomtest(obs, total, p=theo_p).pvalue)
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
    return items


def _circular_lag1_correlation(angles: np.ndarray) -> float | None:
    """Signed lag-1 circular dependence in [-1, 1], invariant to the wheel start index.

    Uses centred complex correlations of the unit vectors exp(i*angle), so no mean direction
    is needed (it is undefined on a near-uniform wheel). Positive values mean the next spin
    follows the previous one at some fixed pocket shift; negative values mean it mirrors it.
    """
    if angles.size < 3:
        return None
    x = np.exp(1j * angles[:-1])
    y = np.exp(1j * angles[1:])
    x = x - x.mean()
    y = y - y.mean()
    denom = float(np.sqrt(np.sum(np.abs(x) ** 2) * np.sum(np.abs(y) ** 2)))
    if denom <= 1e-12:
        return None
    rotation = float(np.abs(np.sum(np.conj(x) * y)) / denom)
    reflection = float(np.abs(np.sum(x * y)) / denom)
    return min(rotation, 1.0) if rotation >= reflection else -min(reflection, 1.0)


def _runs_test(binary: Sequence[int]) -> tuple[float, float]:
    """Return (z, p): descriptive normal score and exact two-sided conditional runs p-value.

    The exact null distribution of the run count, given the two totals, is summed over every
    count no more likely than the observed one. The normal approximation fails badly when one
    outcome is rare, so it is never used for the p-value.
    """
    n = len(binary)
    n1 = sum(binary)
    n0 = n - n1
    observed = 1 + sum(a != b for a, b in zip(binary, binary[1:]))

    mean = 2.0 * n1 * n0 / n + 1.0
    variance = (mean - 1.0) * (mean - 2.0) / (n - 1.0)
    deviation = observed - mean
    if n < 50:
        deviation = math.copysign(max(abs(deviation) - 0.5, 0.0), deviation)
    z_stat = deviation / math.sqrt(variance)

    def log_choose(total: int, k: np.ndarray) -> np.ndarray:
        return (
            scipy.special.gammaln(total + 1)
            - scipy.special.gammaln(k + 1)
            - scipy.special.gammaln(total - k + 1)
        )

    small = min(n1, n0)
    k = np.arange(1, small + 1)
    even_log = math.log(2.0) + log_choose(n1 - 1, k - 1) + log_choose(n0 - 1, k - 1)
    runs = [2 * k]
    logs = [even_log]
    for larger, other in ((n1, n0), (n0, n1)):
        # 2k+1 runs: k+1 blocks of one outcome around k blocks of the other.
        odd_k = np.arange(1, min(larger - 1, other) + 1)
        runs.append(2 * odd_k + 1)
        logs.append(log_choose(larger - 1, odd_k) + log_choose(other - 1, odd_k - 1))
    log_total = log_choose(n, np.array([n1]))[0]
    pmf = np.zeros(2 * small + 2)
    for run_counts, log_weights in zip(runs, logs):
        np.add.at(pmf, run_counts, np.exp(log_weights - log_total))
    p_value = float(np.sum(pmf[pmf <= pmf[observed] * (1.0 + 1e-7)]))
    return z_stat, min(1.0, p_value)


def _segment_bounds(outcomes: Sequence[SpinOutcome]) -> list[tuple[int, int]]:
    """Return [start, end) ranges of unbroken runs: same session, consecutive sequence indices."""
    cuts = [0]
    for i in range(1, len(outcomes)):
        a, b = outcomes[i - 1], outcomes[i]
        if a.session_id != b.session_id or b.sequence_index != a.sequence_index + 1:
            cuts.append(i)
    cuts.append(len(outcomes))
    return list(zip(cuts, cuts[1:]))


def _compute_independence(labels: Sequence[str], wheel: WheelSpec) -> IndependenceReport:
    binary_nz = [
        1 if classify_parity(lbl) is Parity.ODD else 0
        for lbl in labels
        if classify_parity(lbl) is not Parity.ZERO
    ]
    runs_z: float | None = None
    runs_p: float | None = None
    if len(binary_nz) >= 10 and len(set(binary_nz)) == 2:
        runs_z, runs_p = _runs_test(binary_nz)

    pocket_count = len(wheel.clockwise_order)
    angles = np.array(
        [2.0 * np.pi * wheel.pocket_index(lbl) / pocket_count for lbl in labels],
        dtype=float,
    )
    circ_corr = _circular_lag1_correlation(angles)
    return IndependenceReport(
        runs_z_stat=runs_z,
        runs_p_value=runs_p,
        lag1_circular_wheel_corr=circ_corr,
    )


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
    fdr_method: Literal["by", "bh"] = "by",
) -> StatisticalAnalysisReport:
    """Run a scientifically guarded statistical analysis on validated SpinOutcomes.

    Counts pool every outcome. Order-dependent statistics never cross a session, missed spin or
    gap: independence uses the longest unbroken run and rolling windows stay inside runs.
    """
    if not outcomes:
        raise ValueError("At least one SpinOutcome is required for statistical analysis.")
    if fdr_method not in {"by", "bh"}:
        raise ValueError("fdr_method must be 'by' (Benjamini-Yekutieli) or 'bh' (Benjamini-Hochberg).")

    wheel = rule_config.to_wheel_spec()
    labels = [o.label for o in outcomes]
    unknown = set(labels) - set(wheel.labels)
    if unknown:
        raise ValueError(f"Outcomes contain labels invalid for '{rule_config.name}': {sorted(unknown)}")

    sources = tuple(sorted({o.source for o in outcomes}))
    if "synthetic_test" in sources and len(sources) > 1:
        raise ValueError("Synthetic and real outcomes must be analysed separately.")
    bounds = _segment_bounds(outcomes)
    total = len(labels)
    pocket_count = len(wheel.labels)

    label_to_pos = {lbl: i for i, lbl in enumerate(wheel.labels)}
    counts = np.zeros(pocket_count, dtype=np.int64)
    for lbl in labels:
        counts[label_to_pos[lbl]] += 1

    fairness = chi_square_fairness(counts, wheel)
    if fairness.degrees_of_freedom == 0:
        adequacy = AsymptoticAdequacy.INSUFFICIENT_DATA
    elif not fairness.asymptotic_valid:
        adequacy = AsymptoticAdequacy.EXPLORATORY_SMALL_EXPECTED
    else:
        adequacy = AsymptoticAdequacy.ASYMPTOTIC_CHI_SQUARE_VALID

    rng = np.random.default_rng(rng_seed)
    mc_p = monte_carlo_global_pvalue(counts, wheel, monte_carlo_simulations, rng)
    max_cnt = max_count_test(counts, wheel, monte_carlo_simulations, rng)

    probs_emp = counts / total
    ent = float(scipy.stats.entropy(probs_emp))
    max_ent = float(np.log(np.count_nonzero(wheel.probabilities > 0.0)))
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
    raw_sectors = _compute_sector_items_raw(labels, rule_config, wheel)
    longest = max(bounds, key=lambda b: b[1] - b[0])
    independence = _compute_independence(labels[longest[0] : longest[1]], wheel)
    rolling = tuple(
        replace(point, end_index=start + point.end_index)
        for start, end in bounds
        for point in _compute_rolling_window(labels[start:end], wheel, rolling_window_size)
    )

    # Single FDR family across all global & configured-sector tests (no double adjustment).
    # Default is Benjamini-Yekutieli ('by') because tests share the same spin sample and
    # sector hypotheses may overlap (arbitrary dependence).
    raw_pvals: dict[str, float] = {"global_number_mc": mc_p}
    if parity_report.binomial_p_value_odd_vs_even is not None:
        raw_pvals["odd_vs_even_binomial"] = parity_report.binomial_p_value_odd_vs_even
    if independence.runs_p_value is not None:
        raw_pvals["odd_even_runs"] = independence.runs_p_value
    for sec in raw_sectors:
        raw_pvals[f"sector:{sec.name}"] = sec.binomial_p_value

    adj_vals = scipy.stats.false_discovery_control(list(raw_pvals.values()), method=fdr_method)
    fdr_map = {k: float(v) for k, v in zip(raw_pvals.keys(), adj_vals)}

    sector_reports = tuple(
        SectorFrequencyItem(
            name=sec.name,
            pocket_count=sec.pocket_count,
            observed_count=sec.observed_count,
            expected_count=sec.expected_count,
            observed_proportion=sec.observed_proportion,
            theoretical_proportion=sec.theoretical_proportion,
            ci95=sec.ci95,
            binomial_p_value=sec.binomial_p_value,
            fdr_adjusted_p_value=fdr_map[f"sector:{sec.name}"],
        )
        for sec in raw_sectors
    )

    active_expected = [e for e, p in zip(fairness.expected_counts, wheel.probabilities) if p > 0.0]
    min_active_expected = min(active_expected) if active_expected else 0.0

    limitations: list[str] = [
        "Statistical tests evaluate consistency with the configured theoretical baseline; low p-values do not automatically establish future predictability.",
        "Asymptotic chi-square validity (all positive-probability expected counts >= 5) is NOT a statistical power calculation; power requires specifying an effect size and alpha.",
    ]
    if fdr_method == "bh":
        limitations.append(
            "Benjamini-Hochberg ('bh') assumes independence or PRDS; for overlapping sectors or tests on the same spin sample, prefer 'by' (Benjamini-Yekutieli)."
        )
    if adequacy is AsymptoticAdequacy.INSUFFICIENT_DATA:
        limitations.append("Fewer than two positive-probability categories exist; chi-square goodness-of-fit is degenerate.")
    elif adequacy is AsymptoticAdequacy.EXPLORATORY_SMALL_EXPECTED:
        limitations.append(
            f"At N={total}, minimum positive-probability expected count is {min_active_expected:.2f} (< 5.0); rely on the Monte Carlo global p-value rather than asymptotic chi-square."
        )
    if len(bounds) > 1:
        limitations.append(
            f"The data has {len(bounds)} unbroken runs; runs and lag-1 statistics use only the longest "
            f"({longest[1] - longest[0]} spins)."
        )
    if not rule_config.sectors:
        limitations.append("No wheel sectors configured in GameRuleConfig; sector analysis omitted.")

    return StatisticalAnalysisReport(
        total_spins=total,
        data_sources=sources,
        asymptotic_adequacy=adequacy,
        parity=parity_report,
        sectors=sector_reports,
        numbers=number_report,
        independence=independence,
        rolling_window=rolling,
        fdr_method=fdr_method,
        raw_p_values=raw_pvals,
        fdr_adjusted_p_values=fdr_map,
        hypothesis_family_description=(
            f"Single {fdr_method.upper()} FDR family over: global_number_mc, "
            "odd_vs_even_binomial (if defined), odd_even_runs (if defined), "
            "and each configured sector binomial test."
        ),
        limitations=tuple(limitations),
    )
