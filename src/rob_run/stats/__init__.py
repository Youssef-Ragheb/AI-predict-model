"""Phase 3 Statistical Analysis Engine for ROB RUN Intelligence."""

from .bias import (
    FairnessResult,
    MaxCountResult,
    PosteriorEstimate,
    chi_square_fairness,
    dirichlet_posterior,
    max_count_test,
    monte_carlo_global_pvalue,
    simulate_spin_counts,
)
from .engine import (
    IndependenceReport,
    NumberFrequencyReport,
    ParityDistributionReport,
    RollingWindowPoint,
    SampleSizeStatus,
    SectorFrequencyItem,
    StatisticalAnalysisReport,
    analyze_outcomes,
)

__all__ = [
    "FairnessResult",
    "IndependenceReport",
    "MaxCountResult",
    "NumberFrequencyReport",
    "ParityDistributionReport",
    "PosteriorEstimate",
    "RollingWindowPoint",
    "SampleSizeStatus",
    "SectorFrequencyItem",
    "StatisticalAnalysisReport",
    "analyze_outcomes",
    "chi_square_fairness",
    "dirichlet_posterior",
    "max_count_test",
    "monte_carlo_global_pvalue",
    "simulate_spin_counts",
]
