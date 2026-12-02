"""Prediction engine: predictors, immutable predictions, scoring and metrics.

Import `rob_run.prediction.service` directly; it depends on `rob_run.sessions`, which in turn
uses the scoring module of this package.
"""

from .contracts import Predictor
from .predictors import DirichletShrinkage, UniformBaseline

__all__ = ["DirichletShrinkage", "Predictor", "UniformBaseline"]
