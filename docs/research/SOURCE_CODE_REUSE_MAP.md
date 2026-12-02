# Source Code Reuse Map — ROB RUN Intelligence

**Audit Reference**: `Theoneee001/Roulette-Analytics-Lab` @ commit `288497a426f43fa4d114d55c9350be481e287c73` (MIT License, `Copyright (c) 2026 Jialiang Gong`).

---

## 1. Source Code & Library Reuse Table

| Component | Repository / Package | Source File / Module | Reusable Functions / Classes | License | Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Wheel & Pocket Spec** | `Theoneee001/Roulette-Analytics-Lab` | `src/roulette_lab/wheels.py` | `WheelKind`, `Pocket`, `WheelSpec`, `validate_probability_vector`, `make_fair_wheel`, `make_biased_wheel`, `_RED_NUMBERS` | MIT | **Adapt** (add physical clockwise pocket ordering, custom sector mapping, Odd/Even parity). |
| **Fairness & Dirichlet Stats** | `Theoneee001/Roulette-Analytics-Lab` | `src/roulette_lab/statistics.py` | `FairnessResult`, `MaxCountResult`, `PosteriorEstimate`, `chi_square_fairness`, `monte_carlo_global_pvalue`, `max_count_test`, `dirichlet_posterior`, `simulate_spin_counts` | MIT | **Adapt** (extract pure NumPy/SciPy functions; decouple from Streamlit). |
| **Sequential / Drift** | `Theoneee001/Roulette-Analytics-Lab` | `src/roulette_lab/sequential.py` | `SequentialEvidence`, `CUSUMResult`, `likelihood_ratio_path`, Page-style CUSUM | MIT | **Reuse / Adapt** in Phase 5 (`learning/` drift & sequential evidence). |
| **Hypothesis & CI Math** | `scipy` (`1.18.1`) | `scipy.stats` | `chisquare`, `binomtest`, `entropy`, `false_discovery_control`, `proportion_confint` (or Wilson formula / `statsmodels`) | BSD-3-Clause | **Install & Import** (do not copy). |
| **Runs / Autocorrelation** | `statsmodels` (`0.15.0`) / `numpy` | `statsmodels.sandbox.stats.runs`, `numpy.corrcoef` | `runstest_1samp`, lag autocorrelation | BSD-3-Clause | **Install & Import** (do not reimplement). |
| **Calibration & Scoring** | `scikit-learn` (`1.9.1`) | `sklearn.metrics`, `sklearn.calibration` | `log_loss`, `brier_score_loss`, `calibration_curve`, `CalibratedClassifierCV` | BSD-3-Clause | **Install & Import** (do not copy). |
| **Screen Capture** | `BoboTiG/python-mss` (`10.2.0`) | `mss` | `mss.mss().grab(monitor)` | MIT | **Install & Import** behind `CaptureBackend`. |
| **OCR Inference** | `RapidAI/RapidOCR` (`3.10.0`) | `rapidocr` | `RapidOCR` | Apache-2.0 | **Install & Import** behind `OcrEngine`. |
| **ROI & Preprocessing** | `opencv-python` (`5.1.0.95`) | `cv2` | `cvtColor`, `resize`, `createCLAHE`, `absdiff` | Apache-2.0 | **Install & Import**. |
| **DB, Migrations, Config** | `SQLAlchemy`, `alembic`, `pydantic` | `sqlalchemy`, `alembic`, `pydantic` | ORM `DeclarativeBase`, `Session`, migrations, `BaseModel` | MIT | **Install & Import**. |
| **UI & Plotting** | `PySide6`, `pyqtgraph` | `PySide6`, `pyqtgraph` | `QMainWindow`, `QThreadPool`, `PlotWidget` | LGPLv3 / MIT | **Install & Import**. |

---

## 2. Explicit Three-Category Separation

### Category 1: Install and Use as a Dependency (No Source Copying)
- `PySide6`, `pyqtgraph`, `SQLAlchemy`, `alembic`, `pydantic`, `numpy`, `pandas`, `scipy`, `statsmodels`, `scikit-learn`, `joblib`, `opencv-python`, `mss`, `rapidocr`, `onnxruntime`, `pytest`.

### Category 2: Reuse / Adapt Source Code with Attribution (MIT)
- `Theoneee001/Roulette-Analytics-Lab` (`288497a426f43fa4d114d55c9350be481e287c73`):
  - `wheels.py` (~146 lines) -> base pocket/probability validation.
  - `statistics.py` (selected pure functions from 375 lines) -> chi-square, Monte Carlo p-value, selection-aware max-count test, Dirichlet posterior, spin count simulator.
  - `sequential.py` (153 lines) -> likelihood-ratio path & Page-style CUSUM for Phase 5 drift detection.

### Category 3: Implement Specifically for ROB RUN Intelligence
- Configurable `GameRuleConfig` (arbitrary symbol sets, clockwise wheel pocket order, named `SectorDefinition`s, `0`/`00` parity exclusion).
- Session lifecycle (`CREATED -> ACTIVE -> PAUSED -> CLOSED`) and immutable rule/ROI snapshots.
- SQLite (`WAL` mode) append-only ledger (`spin_outcomes`, `predictions`, `evaluations`, `model_versions`, `audit_events`) + Alembic migrations.
- `mss` + OpenCV stability-triggered ROI capture, `RapidOCR` wrapper, temporal deduplication, and Human Review Queue.
- Zero-leakage temporal prediction guard (`cutoff_outcome_id`), walk-forward backtester, and Champion/Challenger promotion gates.
