# Extraction Plan — ROB RUN Intelligence

**Target**: Extract only small, self-contained, MIT-licensed mathematical/domain modules from `Theoneee001/Roulette-Analytics-Lab` while installing all general-purpose libraries via `uv`.

---

## 1. Exact Files to Reuse / Adapt

**Source Repository**: `https://github.com/Theoneee001/Roulette-Analytics-Lab`  
**Commit Hash**: `288497a426f43fa4d114d55c9350be481e287c73`  
**License**: `MIT License`, `Copyright (c) 2026 Jialiang Gong` (verified in `LICENSE`, scoped to Python source under `src/`).

1. **`src/roulette_lab/wheels.py`** (146 lines, Phase 1)
   - **Dependencies**: `numpy`, Python stdlib (`dataclasses`, `enum`, `numbers`). Independent of Streamlit.
   - **Adaptation Needed**:
     - Retain `WheelKind`, `Pocket`, `WheelSpec`, `validate_probability_vector`, `make_fair_wheel`, `make_biased_wheel`, `_RED_NUMBERS`.
     - Extend with standard European (37-pocket) and American (38-pocket) **physical clockwise wheel orderings**, configurable `SectorDefinition` mapping, and `Parity` classification (`ODD`, `EVEN`, `ZERO` for `0`/`00`).
     - Integrate with `pydantic` (`GameRuleConfig`) for JSON persistence in `sessions`.
   - **Estimated Effort**: ~1–2 hours (saves ~0.5 day of validation/edge-case boilerplate).

2. **`src/roulette_lab/statistics.py`** (selected pure functions, Phase 3)
   - **Functions**: `chi_square_fairness`, `monte_carlo_global_pvalue`, `max_count_test`, `dirichlet_posterior`, `simulate_spin_counts` (plus supporting dataclasses `FairnessResult`, `MaxCountResult`, `PosteriorEstimate`).
   - **Dependencies**: `numpy`, `scipy.stats`, stdlib. Independent of Streamlit.
   - **Adaptation Needed**: Drop `split_spin_history` / Streamlit helpers if redundant; wire into ROB RUN's `stats/` service alongside `scipy.stats.binomtest`, `scipy.stats.entropy`, `scipy.stats.false_discovery_control`, and `statsmodels` `runstest_1samp`.
   - **Estimated Effort**: ~2 hours (saves ~1.5 days of Monte Carlo + selection-aware bias test implementation and edge-case validation).

3. **`src/roulette_lab/sequential.py`** (153 lines, Phase 5)
   - **Functions/Classes**: `SequentialEvidence`, `CUSUMResult`, `likelihood_ratio_path`, Page-style CUSUM helper.
   - **Dependencies**: `numpy`, stdlib. Independent of Streamlit.
   - **Adaptation Needed**: Adapt binary/CUSUM interface to monitor rolling prediction hit/log-loss drift in `learning/`.
   - **Estimated Effort**: ~1–2 hours (saves ~1 day of numerical overflow-safe e-value/CUSUM implementation).

---

## 2. Required Attribution
Include in `THIRD_PARTY_NOTICES.md` and file-level docstrings of adapted modules:
```text
Adapted from Roulette-Analytics-Lab (https://github.com/Theoneee001/Roulette-Analytics-Lab)
Commit: 288497a426f43fa4d114d55c9350be481e287c73
Copyright (c) 2026 Jialiang Gong — Licensed under the MIT License.
```

---

## 3. Rejected Code & Reasons
- **`Theoneee001/Roulette-Analytics-Lab` (`app.py`, `dashboard.py`, `figures.py`, `io.py`, `bankroll.py`, `bets.py`, `risk.py`)**: Streamlit UI, Plotly figures, and gambling bankroll/betting calculators are outside ROB RUN's PySide6 + non-betting statistical scope.
- **`alfetunes/RouletteStatisticalAnalyzer`**: **Rejected** — no `LICENSE` file; code not inspected or copied.
- **`lovettchris/wincam`, `PaddlePaddle/PaddleOCR`, `ra1nty/DXcam`**: Not copied; `mss` and `rapidocr` are installed as dependencies instead.

---

## 4. Integration Steps (To Execute Only After Phase 1 Approval)
1. Initialize `pyproject.toml` + `uv` venv on Python 3.13.
2. Install Phase 1 dependencies (`pydantic`, `SQLAlchemy`, `alembic`, `numpy`, `pytest`).
3. Adapt `wheels.py` into `src/rob_run/domain/wheels.py` with `THIRD_PARTY_NOTICES.md` attribution.
4. Add unit tests verifying pocket counts, `0`/`00` parity, clockwise wheel order, and custom sectors.
