# Project Progress Log — ROB RUN Intelligence

---

## Phase 0 — Environment Discovery, Audit & Architecture (Completed)
- **Verified Environment**: Windows 10 Pro (`10.0.19045`), i7-11800H, 31.74 GB RAM, RTX 3060 Laptop GPU, `C:` (14.14 GB free), `M:` (139.90 GB free), Python `3.13.9`/`3.13.2`, `uv 0.9.10`, `Git 2.56.0`, `PostgreSQL 16.12` (running on 5432, not selected as default).
- **Deliverables**: `docs/research/*` (8 architecture, repo audit, reuse, extraction, and Phase 1 planning docs).

## Phase 1 — Foundation & Data Integrity (VERIFIED)
- **Commits**: `534f5d0` (initial commit), `d01ee0c` (Alembic `env.py` fix for `-x sqlalchemy.url` and `DatabaseConfig` fallback).
- **Implemented**: `src/rob_run/domain/` (`wheels.py` adapted from `Theoneee001/Roulette-Analytics-Lab` without installing that repo, `models.py`), `src/rob_run/storage/` (`database.py`, `orm.py`, `repositories.py`, `0001_initial_schema.py`), `src/rob_run/sessions/` (`service.py`), `THIRD_PARTY_NOTICES.md`.
- **Failed Attempt & Resolution**: Initial `alembic upgrade head` CLI failed with `KeyError: 'url'`; resolved in `d01ee0c`.
- **Verified**: `20` Phase 1 `pytest` tests passed (reproducible via `uv sync`); `alembic upgrade head -> downgrade base -> upgrade head` verified on empty SQLite DB.

## Phase 2 — Data Collection & Observation Validation Spikes (IN PROGRESS)
- **Commit**: `ea6a17e` (`Phase 2 validation spikes, automated tests, and hardened .gitignore`), pushed to `origin/main` (`https://github.com/Youssef-Ragheb/AI-predict-model.git`).
- **Completed / Verified**:
  - `prototypes/phase2/capture_spike.py`: DPI awareness (`per_monitor_v1`), monitor enumeration (`1` monitor), `CaptureRegion` validation **VERIFIED**.
  - `prototypes/phase2/observation_spike.py`: 6-stage pipeline distinguishing static duplicates from legitimate repeat numbers + manual correction preserving raw OCR.
  - `tests/test_phase2_spikes.py` (5 tests) + `tests/test_phase2_e2e.py` (1 synthetic PNG -> RapidOCR -> Validator -> SQLite WAL test): **6 / 6** passed (**26 / 26** total).
  - **Failed Attempt & Resolution**: `test_phase2_e2e.py` initially hit `ValueError` on differing frame shapes in `ObservationValidator.process_frame`; fixed by treating shape changes as `delta = 999.0`.
- **Reported (Synthetic Benchmark)**:
  - `prototypes/phase2/ocr_spike.py`: 114-image **synthetic** A/B benchmark (`Raw`: `110/114` accepted-correct, `2` false accepts, `2` rejected; `Preprocessed`: `112/114` accepted-correct, `0` false accepts on synthetic proxy, `2` rejected, `98.25%` coverage, `295.21 ms` mean CPU latency — exceeds `<50 ms` target).
- **Blocked / Unverified**:
  - Actual `mss` screenshot capture (`BitBlt` raised `WinError 5`) and interactive capture latency (**NOT VERIFIED / NOT MEASURED**).
  - Real offline game screenshots (**UNVERIFIED**).
  - Phase 2 spike dependencies are not yet declared in `pyproject.toml` / `uv.lock`.

## Phase 3 — Statistical Analysis Engine (VERIFIED)
- **Dependencies Added (`pyproject.toml` + `uv.lock`)**: `scipy==1.18.1`, `statsmodels==0.15.0` (pulls `pandas==3.1.2`).
- **Incremental Phase 1 Fixes**:
  - Added `downgrade_migrations()` to `src/rob_run/storage/database.py` and 2 missing integrity tests (`test_alembic_downgrade_and_reupgrade`, `test_unique_sequence_index_and_restrict_delete`) to `tests/test_storage.py`.
  - Added `SessionService.record_outcome(..., source=...)` in `src/rob_run/sessions/service.py` for explicit provenance tracking (`manual`, `imported_historical`, `ocr_auto`, `manual_review`, `synthetic_test`).
- **Implemented (`src/rob_run/stats/`)**:
  - `bias.py`: Adapted from MIT `Roulette-Analytics-Lab` (`statistics.py` @ `288497a`) for `chi_square_fairness`, `monte_carlo_global_pvalue`, `max_count_test`, `dirichlet_posterior`, `simulate_spin_counts`.
  - `engine.py`: `analyze_outcomes` computing number frequencies, Odd/Even/Zero (`0`/`00` excluded), configurable wheel-sector frequencies, rolling-window stats, Wald-Wolfowitz runs test + lag-1 autocorrelation, Wilson 95% CIs, Benjamini-Hochberg FDR, sample-size tiers, and scientific limitations.
- **Verified**: `uv run --no-sync pytest -v` passed **34 / 34** tests (`4.46s`, `0` skipped), including Phase 3 review fixes (`AsymptoticAdequacy`, single-pass BH-FDR with `raw_p_values`, circular lag-1 correlation, union-bound max-count for non-uniform wheels, and independent known-answer tests).
