# Testing & Validation Guide — ROB RUN Intelligence

## 1. Environment & Reproducibility Status

> [!WARNING]
> **Dependency Reproducibility**: `pyproject.toml` and `uv.lock` declare Phase 1 + Phase 3 dependencies (`alembic`, `numpy`, `pydantic`, `SQLAlchemy`, `scipy`, `statsmodels`, `pytest`). A fresh `uv sync --python 3.13` reproduces the **46 Phase 1 + Phase 3 tests** (`test_wheels`, `test_rules`, `test_storage`, `test_sessions`, `test_stats`). Reproducing all **52 tests** (including the 6 Phase 2 spike tests) requires the additional `uv pip install` step below until Phase 2 integration is approved.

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
