# Testing & Validation Guide — ROB RUN Intelligence

## 1. Environment Setup (Windows 10, Python 3.13.9, `uv`)

Virtual environment and cache live outside OneDrive on `M:` to prevent sync locks and preserve `C:` disk space:

```powershell
$env:UV_CACHE_DIR = "M:\uv-cache"
$env:UV_PROJECT_ENVIRONMENT = "M:\venvs\rob-run-intelligence"
uv sync --python 3.13
```

*(Note: Phase 2 spike packages `mss`, `rapidocr`, `onnxruntime`, `opencv-python-headless` are currently installed in `M:\venvs\rob-run-intelligence` via `uv pip install` and not yet pinned in `pyproject.toml` pending Phase 2 integration approval.)*

## 2. Automated Test Command & Observed Result

```powershell
$env:UV_CACHE_DIR = "M:\uv-cache"
$env:UV_PROJECT_ENVIRONMENT = "M:\venvs\rob-run-intelligence"
uv run --no-sync pytest -v
```

- **Last Observed Result**: **26 passed in 2.62s** (`0` failed, `0` skipped) on commit `ea6a17e`.
  - `tests/test_wheels.py` (10): European/American defaults, custom clockwise order, `0`/`00` parity = `ZERO`, probability validation.
  - `tests/test_rules.py` (4): `GameRuleConfig`, `SectorDefinition` validation.
  - `tests/test_storage.py` (3): Alembic empty-DB upgrade, SQLite `WAL` + `foreign_keys=ON`, rollback & hot backup.
  - `tests/test_sessions.py` (3): Lifecycle state machine, invalid transitions, audit events, manual spin recording.
  - `tests/test_phase2_spikes.py` (5): Capture region bounds, OCR normalization, `00` rule rejection, manual correction preserving raw OCR, duplicate vs. legitimate repeat spin.
  - `tests/test_phase2_e2e.py` (1): Synthetic PNG -> `RapidOCR` -> `ObservationValidator` -> Phase 1 SQLite WAL persistence.

## 3. Verified vs. Unverified Behavior

| Area | Status | Notes |
| :--- | :--- | :--- |
| Domain, Storage, Sessions | **VERIFIED** | Unit + integration tests pass; missing `downgrade`, unique-seq, and `RESTRICT` delete tests noted in `HANDOFF.md`. |
| OCR Pipeline (Synthetic) | **VERIFIED (Synthetic)** | 114-image synthetic badge A/B benchmark in `docs/phase2/OCR_VALIDATION.md`. |
| OCR Pipeline (Real Game UI) | **UNVERIFIED** | Requires real offline screenshots from Product Owner. |
| Live `mss` Screen Capture | **BLOCKED (Headless)** | `BitBlt` fails with `WinError 5` in non-interactive shell; must be run interactively by user. |
