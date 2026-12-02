"""Long run behind the M6 acceptance: python tests/model_null_report.py [fair wheels per model].

Prints the share of fair wheels that pass the full gate per model, then mean gains on fair, biased
and changing wheels. Not collected by pytest because it takes minutes.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sys

for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[variable] = "1"
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).resolve().parents[1] / "src")]

import numpy as np  # noqa: E402

from gate_simulation import BASE, first_pass  # noqa: E402
from rob_run.backtesting.simulators import (  # noqa: E402
    biased_probabilities,
    sector_probabilities,
    simulate,
    simulate_changing,
)
from rob_run.backtesting.walk_forward import walk_forward  # noqa: E402
from test_advanced_models import EU, MODELS, WHEEL, _gains  # noqa: E402
from rob_run.prediction.predictors import DirichletShrinkage  # noqa: E402

ALL = {"dirichlet": DirichletShrinkage, **MODELS}
SPINS = 10_000


def fair(job: tuple[str, int]) -> bool:
    name, seed = job
    x = simulate(BASE, SPINS, np.random.default_rng([11, seed]))
    return first_pass(_gains(walk_forward([x], WHEEL, ALL[name])))["at"] is not None


def wheel(kind: str, rng: np.random.Generator) -> np.ndarray:
    one, other = (biased_probabilities(WHEEL, {k: 2.0}) for k in ("17", "4"))
    if kind == "changing":
        return simulate_changing(one, other, SPINS, SPINS // 2, rng)
    p = {"fair": BASE, "pocket x2": one, "sector x1.2": sector_probabilities(WHEEL, EU.sectors[1].labels, 1.2)}[kind]
    return simulate(p, SPINS, rng)


def gain(job: tuple[str, str, int]) -> float:
    name, kind, seed = job
    x = wheel(kind, np.random.default_rng([12, seed]))
    return float(_gains(walk_forward([x], WHEEL, ALL[name]))[0].mean())


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    with ProcessPoolExecutor(max_workers=4) as pool:
        for name in MODELS:
            passed = sum(pool.map(fair, [(name, s) for s in range(n)], chunksize=10))
            print(f"{name}: {passed}/{n} fair wheels passed the full gate", flush=True)
        for kind in ("fair", "pocket x2", "sector x1.2", "changing"):
            row = [np.mean(list(pool.map(gain, [(m, kind, s) for s in range(24)]))) for m in ALL]
            print(f"{kind:12s} " + " ".join(f"{m}={g:+.5f}" for m, g in zip(ALL, row)), flush=True)
