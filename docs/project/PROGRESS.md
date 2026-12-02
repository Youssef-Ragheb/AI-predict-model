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

## Phase 3 — Statistical Analysis Engine (M0 corrections done; awaiting sign-off)
- **Dependencies Added (`pyproject.toml` + `uv.lock`)**: `scipy==1.18.1`, `statsmodels==0.15.0` (pulls `pandas==3.1.2`).
- **Incremental Phase 1 Fixes**:
  - Added `downgrade_migrations()` to `src/rob_run/storage/database.py` and 2 missing integrity tests (`test_alembic_downgrade_and_reupgrade`, `test_unique_sequence_index_and_restrict_delete`) to `tests/test_storage.py`.
  - Added `SessionService.record_outcome(..., source=...)` in `src/rob_run/sessions/service.py` for explicit provenance tracking (`manual`, `imported_historical`, `ocr_auto`, `manual_review`, `synthetic_test`).
- **Implemented (`src/rob_run/stats/`)**:
  - `bias.py`: Adapted from MIT `Roulette-Analytics-Lab` (`statistics.py` @ `288497a`) for `chi_square_fairness`, `monte_carlo_global_pvalue`, `max_count_test`, `dirichlet_posterior`, `simulate_spin_counts`.
  - `engine.py`: `analyze_outcomes` computing number frequencies, Odd/Even/Zero (`0`/`00` excluded), configurable wheel-sector frequencies, rolling-window stats, Wald-Wolfowitz runs test + lag-1 autocorrelation, Wilson 95% CIs, Benjamini-Hochberg FDR, sample-size tiers, and scientific limitations.
- **Verified**: `uv run --no-sync pytest -v` passed **37 / 37** tests (`4.27s`, `0` skipped), including all Phase 3 review fixes (`AsymptoticAdequacy` based purely on positive-probability expected frequencies without `N<30` cutoff, structural zero-probability filtering & validation error, default **BY** FDR under arbitrary/overlapping dependence, circular lag-1 correlation, and union-bound max-count).

## Reconciliation & Independent Phase 3 Review — 2026-12-02 (no source changes)
- **Baseline**: `M:\venvs\rob-run-intelligence\Scripts\python.exe -m pytest -q` -> `37 passed`; `uv lock --check --offline` OK. The in-repo `.venv` is stale (no scipy; collection fails).
- **Confirmed by independent re-derivation**: BH and BY adjustment, engine FDR family, Pearson chi-square and dof, Wilson CI, uniform union bound, adequacy boundary (`N=184/185`), structural-zero dof and rejection, Monte Carlo type-I error (`0.055` at 0.05, `N=200`, 1500 runs).
- **Defects reproduced**: Monte Carlo rounding breaks ties (`N=10`: p up to `0.426` too low, type-I `0.034` vs `0.030` exact); `runstest_1samp` gives `p=0.0455` where the corrected value is 1 (19 odd, 1 even); lag-1 circular correlation unstable (strong dependence at shift 9: median `0.10`, 5–95% `[-0.62, 0.63]`); a sector covering all pockets crashed on `67/300` random priors; `max_entropy` ignores structural zeros.
- **Other findings**: observation spike recorded 19 spins from 20 near-identical frames; database accepted duplicate predictions, evaluation against the cutoff spin, and UPDATE/DELETE of ledger rows; timestamps lose timezone on reload; migrations fail when the path contains `%`; both OpenCV packages installed.
- **Real images (exploratory, n=4, ROI chosen from the same images)**: recognition-only OCR on the digit crop read 4/4; on the wider badge crop `0` read as `O` (rejected). Warm latency 11–118 ms recognition-only vs 195–407 ms full pipeline (single run).
- **Added**: `docs/project/MILESTONE_PLAN.md` (proposed).

## M0 — Phase 3 Corrections (2026-12-02)
- **Commit**: `67d2d67` on local branch `phase3-m0-fixes` (includes the earlier uncommitted Phase 3 review fixes). Not pushed.
- **Fixed**: the five defects listed above. Regression tests were written first: 7 failed on the old code, all 15 pass now.
- **Verified**: `uv run --no-sync pytest -v` -> `52 passed` in `M:\venvs\rob-run-intelligence`; `46 passed` in a clean offline environment from `uv.lock` (since removed).
- **Extra checks**: exact runs test type-I error `0.048` / `0.027` / `0.045` / `0.010` at nominal 0.05 (N=60 balanced, N=60 imbalanced, N=200, N=20 imbalanced); independent uniform spins at N=500 give circular values with 95% of magnitudes below `0.085`.
- **Recorded, not fixed (M5)**: conflicting OpenCV packages. **Decided**: P1–P8 in `MILESTONE_PLAN.md`.

## Complete Blueprint (2026-12-02, planning only)
- `MILESTONE_PLAN.md` rewritten as the full plan. No application code changed; no commit; no push.
- **Checked**: 52 tests; all planned packages resolve as Windows wheels for Python 3.13 (nothing installed); SQLite append-only triggers work but need `recursive_triggers=ON` to stop `INSERT OR REPLACE`; evidence-gate simulation (plan section 6.3).
- **Corrected**: the cause of the OpenCV conflict in `TESTING.md`; the leakage-enforcement claim in `ARCHITECTURE.md`.

## M1 - Screenshot and capture feasibility (2026-12-02): closed as "insufficient images"
- **Done**: 4 badge crops (no full screens) with labels and hashes; real-crop evaluation; colour vote; capture test on a local window.
- **Acceptance**: met through the plan's "insufficient images" clause. Counts, intervals, latency and the 33 missing numbers are in `docs/phase2/OCR_VALIDATION.md` section 4.
- **Not done (user input needed)**: held-out images, recordings, 125% and 150% scale. M5 therefore runs in assisted mode.

## M2 - Ledger, wheel identity and first predictors (2026-12-02): accepted
- **Done**: migration `0002_ledger` with backfill; wheel identity and game versions (P9); slots, missed spins, gaps, corrections; immutable prediction sets; scoring in the outcome transaction; uniform and Dirichlet models; metrics.
- **Acceptance**: scripted session with two missed spins, a correction and two restarts matches an independent record. Incremental state equals a rebuild over 150 random steps. Killing the process three times lost no reported row.
- **Found while testing**: SQLAlchemy 2.1 unquotes database paths, so a folder named `100%25` opened the wrong path; fixed by building the URL from its parts.
- **Limits**: manual timing is `SELF_REPORTED`; every prediction shows `NO STATISTICALLY SUPPORTED EDGE` until the M3 gate exists.

## M3 - Backtesting, simulators and evidence gate (2026-12-02): accepted
- **Done**: fair, biased, sector and changing-wheel simulators; expanding and sliding walk-forward; replay; reports beside their baseline; block bootstrap; e-process, e-BH and the five-part gate; `0003_backtests`; segment guard in the statistics engine.
- **Acceptance**: fair rate 0/2,000; planned strong biases detected; each condition alone blocks the verdict; replay equals the ledger exactly and detects tampering; a reader that drops one number is blocked by its declared misses.
- **Limits**: the gate is deliberately strict, so a single pocket at x 1.5 is found in 15% of runs within 10,000 spins. A reader that drops one number **without** declaring the misses cannot be recognised by the gate; M5 must prevent that.

## M6 - Advanced predictors and calibration (2026-12-03): accepted
- **Done**: EWMA, regularised multinomial logistic regression on leakage-safe features, temperature calibration, one predictor registry. No new package (D-20).
- **Acceptance**: 0 of 1,000 fair wheels passed the gate for each model (limit 1%). Comparison on fair, biased and changing wheels is in `TESTING.md`.
- **Result, stated plainly**: none of the new models beats the Dirichlet model on a biased wheel. They are kept as challengers, not as the default.
- **Limits**: a logistic refit takes up to 0.7 s and must run outside the user-interface thread (M4).

## M7 - Learning, registry, Champion/Challenger, drift (2026-12-03): accepted
- **Done**: migration `0004_learning`; model registry and artifacts (D-21); training runs; learning checkpoints with hash, rebuilt from the ledger when wrong; shadow comparisons looked at once; promotion with confirmation; rollback; drift alarms and resets (D-22).
- **Acceptance**: all planned tests pass; champion history is rebuilt from events alone; rebuild of 100,000 outcomes takes 0.85 s.
- **Limits**: promotion compares two models and never implies an edge over the baseline; that remains the evidence gate's job.

## Groundwork for M8 and M5a (2026-12-03): built and tested, milestones still open
- **M8 parts**: startup and shutdown (`runtime/`), single-instance lock, integrity checks, backup and restore (D-27), settings, logs, diagnostics bundle, CSV import, pause/resume with missed-spin prompt. Screens are missing (need PySide6).
- **M5a parts**: migration `0005_observation`; round detector; acceptance rules; observation ledger and review queue (D-24, D-25); validation gate and capture permission (D-26). Missing: OCR engine, frame sources, ROI and review screens (need package approval), and real images.
- **Found by tests**: a badge hidden for three frames produced a second sighting of the same number; it is now always held for review (D-25).

## M4, M5a, M8, M9 (2026-12-03): built and tested automatically; acceptance open; not committed
- **Approval**: the Product Owner approved every package in `PACKAGE_REQUEST.md` and asked for the screens (D-28).
- **Done**: OCR reader and frame sources; observation pipeline with validation on a folder; all 14 screens, main window and entry point; reporting queries; self-test; PyInstaller build; install, user and recovery guides; licence table.
- **Evidence**: `python -m pytest -q` -> 361 passed, 0 skipped (306 s). `packaging\build.ps1` -> build of 474 MB, self-test `RESULT: PASSED`.
- **Failed attempts and fixes**: a new UI test expected the source name `ocr_reviewed`, the ledger's name is `manual_review` (test corrected, code unchanged); the Champion screen read the model list before the default model was registered (fixed); trained calibrated models were not offered as challengers (fixed). A process-kill test (`test_kill_loses_no_committed_row_and_leaves_no_half_step`) failed once in the full run: it killed its worker a fixed 1.5-2.1 s after launch, but importing the models now takes about 2 s. It now waits for the worker's first committed step and then kills it (stricter; 6 of 6 runs passed).
- **Blockers (all external)**: Product Owner walkthrough (M4, M8); 300 unseen real images and recordings (M5a); clean Windows 10 account (M9); capture permission (M5b).
- **Not done**: listed in `TESTING.md` section 5.
