# Testing & Validation Guide — ROB RUN Intelligence

## 1. Environment & Reproducibility Status

> [!NOTE]
> **Since 2026-12-03 (D-28)** every dependency is declared in `pyproject.toml` and `uv.lock`: `uv sync` alone reproduces the environment, and `uv run --no-sync pytest -q` runs all tests. Step 2 below is no longer needed and the OpenCV conflict is gone. UI tests set `QT_QPA_PLATFORM=offscreen` themselves. The paragraphs below describe the earlier state.

> [!WARNING]
> **Dependency Reproducibility (historical)**: `pyproject.toml` and `uv.lock` declared Phase 1 + Phase 3 dependencies (`alembic`, `numpy`, `pydantic`, `SQLAlchemy`, `scipy`, `statsmodels`, `pytest`). A fresh `uv sync --python 3.13` reproduces the **46 Phase 1 + Phase 3 tests** (`test_wheels`, `test_rules`, `test_storage`, `test_sessions`, `test_stats`). Reproducing all **52 tests** (including the 6 Phase 2 spike tests) requires the additional `uv pip install` step below until Phase 2 integration is approved.

Virtual environment and cache live outside OneDrive on `M:` to prevent sync locks and conserve `C:` disk space:

```powershell
$env:UV_CACHE_DIR = "M:\uv-cache"
$env:UV_PROJECT_ENVIRONMENT = "M:\venvs\rob-run-intelligence"

# 1. Reproduces Phase 1 + Phase 3 (46 tests). `uv sync` removes the spike packages, so run step 2 again after it:
uv sync --python 3.13
uv run --no-sync pytest tests/test_rules.py tests/test_sessions.py tests/test_storage.py tests/test_wheels.py tests/test_stats.py -v

# 2. Additional spike packages required to reproduce all 52 tests (Phase 1 + 2 + 3):
uv pip install --python M:\venvs\rob-run-intelligence\Scripts\python.exe mss rapidocr onnxruntime opencv-python-headless
uv run --no-sync pytest -v
```

> [!IMPORTANT]
> `M:\venvs\rob-run-intelligence` is the only valid environment. The `.venv` folder inside the repository is a stale Phase 1 leftover without `scipy`; do not use it, and set both variables above in every new shell so `uv` does not recreate or pick it up.
>
> **Known issue (assigned to M5)**: the spike environment holds both `opencv-python` and `opencv-python-headless`, which overwrite each other. `rapidocr` requires only the headless package; `opencv-python` was requested separately. Phase 3 does not import OpenCV, so M0 left it unchanged.

## 2. Observed Test Results

- **Command**: `uv run --no-sync pytest -v` (in `M:\venvs\rob-run-intelligence`)
- **Result**: **52 passed** (2026-12-02, after the M0 fixes) (`0` failed, `0` skipped):
  - **Phase 1 (22 tests — reproducible via `uv sync`)**: `test_wheels.py` (10), `test_rules.py` (4), `test_storage.py` (5), `test_sessions.py` (3).
  - **Phase 3 (24 tests — reproducible via `uv sync`)**: `test_stats.py` (15 M0 regressions named `test_m0_*`, plus 9: independent known-answer Pearson chi-square, MC floor, binomial, Wilson CI, Dirichlet, BH/BY FDR without double adjustment, runs test + circular boundary correlation, non-uniform wheel adequacy & union-bound max-count, fair vs biased wheel, `N<30` removal regression, structural zero-probability handling, overlapping-sector BY default).
  - **Phase 2 Spikes (6 tests — require spike packages)**: `test_phase2_spikes.py` (5), `test_phase2_e2e.py` (1).

## 3. Verified vs. Unverified Behavior

| Area | Status | Evidence / Notes |
| :--- | :--- | :--- |
| Domain, Storage, Sessions | **VERIFIED** | 22 tests pass, including `downgrade`, unique-sequence and `RESTRICT` delete tests. |
| OCR Pipeline (Synthetic 114-image A/B) | **REPORTED (Synthetic)** | `%TEMP%\rob_run_ocr_dataset\ocr_ab_results.json`; `295.21 ms` mean CPU latency exceeds `<50 ms` target. |
| OCR Pipeline (Real Game UI) | **UNVERIFIED** | 4 real screenshots read exploratorily (see `PROGRESS.md`); no held-out set, 33 of 37 numbers missing. |
| Capture DPI, Monitor Enum, ROI Bounds | **VERIFIED** | `per_monitor_v1`, `1` monitor (`1920x1080`), `validate_capture_region` tested. |
| Actual `mss` Screenshot Capture (`BitBlt`) | **VERIFIED on a local test window, 100% scale** | `capture_window_test.py`; earlier headless runs failed with `WinError 5`. |
| Interactive Capture Latency | **MEASURED at 100% scale** | p95 7.7-11.9 ms over 4 runs of 300. 125% and 150% not measured. |

## 4. Results by milestone (implementation branch)

| Milestone | Command | Result |
| :--- | :--- | :--- |
| M1 | `python -m pytest -q` | 56 passed (52 + 4 in `test_badge_fixtures.py`). Two badge tests skip themselves if OpenCV is missing and one if RapidOCR is missing; none skipped here. |
| M2 | `python -m pytest -q` | 122 passed, 0 skipped: 56 earlier + 22 migration, 7 wheel identity, 9 slot/correction, 28 prediction (leakage, immutability, process kill). Earlier tests unchanged. |
| M2 speed | scratch benchmark, 100,000 scored spins in one session | record + score + predict p50 41.8, p95 48.4, max 73.4 ms (target p95 100). First prediction after start: 513 ms. |
| M3 | `python -m pytest -q` | 167 passed, 0 skipped (88.7 s): 122 earlier + 3 new append-only tables + 17 backtesting + 25 evidence gate. `tests/test_migrations.py` gained three tables; no test was weakened. |
| M3 fair wheels | `test_fair_wheels_pass_the_full_gate_at_most_one_percent` | 0 of 2,000 fair wheels passed the full gate (10,000 spins, checked every 250). Limit 1% plus sampling error. |
| M3 biased wheels | `test_biased_wheels_are_detected`, 100 runs each, 10,000 spins | Pocket x 2: 100/100. Sector x 1.2: 100/100. Both at a median of 2,000 spins, the gate's minimum sample. |
| M3 weak bias | `test_weak_bias_matches_the_planned_e_value_table` | Pocket x 1.5: e-value alone 80% (plan: 80.0%); **complete gate only 15/100**. An earlier draft asserted a guessed 40% and failed; the assertion now checks the planned figure and prints the gate rate. |
| M6 | `python -m pytest -q tests/test_advanced_models.py` | 21 passed: EWMA against hand calculation, features unchanged by later data and never crossing a gap or session, every model equal to the baseline below its minimum sample, calibration fitted on earlier forecasts only. |
| M6 fair wheels | `python tests/model_null_report.py 1000` (about 30 min, 4 processes) | EWMA 0/1,000, logistic 0/1,000, calibrated EWMA 0/1,000 fair wheels passed the full gate (10,000 spins each). Limit 1%. |
| M6 comparison | same run, 24 wheels per cell, mean gain over the uniform forecast in nats per spin (number target) | Fair: Dirichlet -0.00176, EWMA -0.00039, logistic -0.00034, calibrated EWMA -0.00011. Pocket x 2: +0.00770, +0.00219, +0.00385, +0.00286. Sector x 1.2: +0.00586, +0.00150, +0.00220, +0.00172. Changing wheel: +0.00324, +0.00196, +0.00086, +0.00244. **No new model beats Dirichlet on a biased wheel**; the new models lose less on a fair one. |
| M6 speed | scratch benchmark, 20,000 spins | Logistic: 9.1 s in total including every refit (target: one fit within 60 s); slowest single refit 0.7 s. Update plus forecast p95: EWMA 0.007 ms, calibrated EWMA 0.12 ms, logistic 0.14 ms. |
| M7 | `python -m pytest -q tests/test_learning.py` | 29 passed: restored state equals recomputed state; a corrupted checkpoint is rebuilt; an altered artifact is refused; promotion refused without confirmation, before the horizon, on a second look, or without gain; rollback restores the earlier champion and changes no history; drift false alarms calibrated on fair simulations. |
| M7 speed | scratch benchmark, 100,000 outcomes in one session | Rebuild from the ledger 0.85 s (target 30 s). Record + score + predict p50 54.5, p95 67.8, max 80.3 ms (target p95 100). |
| Groundwork for M8 | `python -m pytest -q tests/test_runtime.py` | 31 passed: single instance, forced kill, upgrade with safety backup, failed upgrade, damaged database kept, restore round trip, five kinds of bad backup refused with the database untouched, failure during the swap, rotation of 14 automatic backups, settings, diagnostics without paths or results, CSV import. |
| Groundwork for M5a | `python -m pytest -q tests/test_observation.py tests/test_phase2_e2e.py` | 65 passed: round detection (20 noise seeds, hidden badge, repeats, change without clear, outage), 14 acceptance rules, review order, validation gate, permission gate, 300-round recorded sequences with zero lost or duplicated rounds. All frames here are simulated readings or synthetic images; **no real image was read**. |
| All | `python -m pytest -q` (2026-12-03) | **325 passed, 0 skipped** (231 s). `tests/test_phase2_e2e.py` was rewritten as planned for M5: the old version wrote `ocr_auto` rows straight into the tables, which the database now refuses. `tests/test_migrations.py` gained the new tables and triggers. No test was weakened. |
| OCR pipeline | `python -m pytest -q tests/test_ocr_pipeline.py` | 13 passed: the four real training crops read with their colour; empty tables are not badges; the model loads from disk with the network blocked; frames to ledger with confirmation; screenshot import; recording frames; validation counts only unseen, distinct, labelled images; 300 drawn images without a false accept switch unattended reading on. **Drawn images are not real evidence**; the real 300-image validation is the Product Owner's. |
| Interface (M4, M8, M5a screens) | `python -m pytest -q tests/test_ui.py` | 23 passed, offscreen: all 14 screens open; predict, record, score; second prediction refused; automatic prediction; missed spin; correction keeps the original; close with a pending prediction; restart pauses and resume asks; ROI screen reads, saves, validates; screenshots wait for confirmation and block predictions; a recording plays into the Review Queue; live capture stays off even with a recorded permission; CSV import and Statistical Lab; backtest stored as exploratory; training needs data, can be cancelled, never promotes; challenger in shadow, early look and promotion refused; backup, restore, check, export, diagnostics; unusable database leaves only restore; second copy refuses to start; settings. |
| All | `python -m pytest -q` (2026-12-03) | **361 passed, 0 skipped** (306 s). No test was weakened. |
| Packaged build | `packaging\build.ps1` | PyInstaller 6.22.3 one-folder build: 474 MB, 1515 files, at `M:\rob-run-build\dist\RobRunIntelligence`. `RobRunIntelligence.exe --self-test`: **PASSED** on the development machine (database created, 14 screens opened, 3 forecasts saved and scored, drawn badge read, backup verified, clean shutdown). Launched for real with its data folder redirected: window after 4.7 s on first start, 251 MB idle, a second copy shows a message and exits with code 1, Insert hides and shows the window, closing exits with code 0. |
| Interface speed | scratch benchmark, 100,000 scored outcomes in one session, offscreen | **Not completed.** The run was stopped after 8 minutes without output, so at least one screen is far too slow at this size; which one is not yet known. Start to usable (target 5 s) and UI stall (target 100 ms) are therefore **unmeasured at scale**. With a few hundred results every screen responds at once. |

## 5. M9: what was and was not checked (2026-12-03)

| Item (plan sections 9 and 12) | Status |
| :--- | :--- |
| Packaged program starts and passes its self-test on the development machine | **Checked** |
| Runs on a clean Windows 10 account or machine | **Not checked** (needs the Product Owner, X7) |
| Network disabled | **Checked for the OCR model load** (test blocks sockets); the program contains no network call of its own |
| Upgrade from every earlier revision; failed upgrade; kill during write | **Checked** (`test_migrations.py`, `test_runtime.py`, `test_prediction.py`) |
| Kill during migration or training; disk full; read-only folder; clock moved back | **Not checked** |
| 8-hour soak, memory growth | **Not checked** |
| Capture latency, CPU and memory while capturing | **Not checked** (live capture is off) |
| Display scale 125% and 150% | **Not checked** |
| OCR accuracy on real, unseen images; real "no badge" frames | **Not checked** (4 training crops only) |
| All 15 workflow steps | Steps with manual entry, screenshots, recordings, CSV: **checked by the UI tests**; live steps: **not checked** |
