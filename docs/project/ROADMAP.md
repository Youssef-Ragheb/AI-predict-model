# Project Roadmap — ROB RUN Intelligence

Status legend:
- **VERIFIED**: Directly supported by committed source code, test output, or reproducible evidence.
- **REPORTED**: Observed in local/ephemeral spike runs, pending real-world or committed verification.
- **PLANNED**: Approved in roadmap, not yet implemented.
- **BLOCKED / NOT VERIFIED**: Cannot proceed or unverified until an environment/input dependency is resolved.

---

## Seven-Phase Plan

| Phase | Name | Scope & Key Deliverables | Status | Approval Gate |
| :---: | :--- | :--- | :--- | :--- |
| **1** | **Foundation & Data Integrity** | Git, `uv` Python 3.13 env, `GameRuleConfig`, `WheelSpec`, `Parity`, SQLite `WAL` + SQLAlchemy + Alembic (`0001_initial_schema`), `SessionService`, 22 tests. | **VERIFIED** (`22` tests reproducible via `uv sync`; `alembic upgrade/downgrade` verified) | Approved & closed out (`534f5d0`, `d01ee0c`, `225599b`) |
| **2** | **Data Collection & Observation** | **Part A (Spikes)**: `CaptureRegion`/DPI/monitor enum (**VERIFIED**), `ObservationValidator` + `6` Phase 2 tests (**VERIFIED** w/ spike deps), 114-image synthetic OCR A/B (**REPORTED**; `295.21 ms` > `<50 ms` target). Actual `BitBlt` capture (**NOT VERIFIED / BLOCKED**), interactive latency (**NOT MEASURED**), real game UI (**UNVERIFIED**).<br>**Part B (Integration)**: Production `capture/`, `ocr/`, `validation/`, `pyproject.toml` update. | **IN PROGRESS** | **Current Gate**: Awaiting Product Owner interactive test, real screenshots, and review |
| **3** | **Statistical Analysis Engine** | Number frequency, Odd/Even/Zero (`0`/`00` excluded), configurable wheel sectors, rolling window, chi-square/Monte Carlo & union-bound max-count (`bias.py` MIT reuse), Wilson CIs, Runs/circular lag-1 correlation, single-pass BH-FDR, `AsymptoticAdequacy`. | **VERIFIED** (`6` Phase 3 tests + `28` Phase 1+3 tests via `uv sync`) | **Current Gate**: Awaiting Product Owner review before Phase 4 |
| **4** | **Prediction Engine** | Multi-target probability distributions (`ODD_EVEN`, `WHEEL_SECTOR`, `NUMBER_DISTRIBUTION`), Uniform & Dirichlet baselines, `scikit-learn` calibration, leakage-guarded `predictions`/`evaluations`. | **PLANNED** | Requires Phase 3 sign-off |
| **5** | **Backtesting & Continuous Learning** | Walk-forward backtester, synthetic fair-wheel simulator, Champion/Challenger promotion gates, drift detection (`sequential.py` reuse). | **PLANNED** | Requires Phase 4 sign-off |
| **6** | **Desktop UI & Dashboard** | `PySide6` + `PyQtGraph` desktop app: Session/ROI monitor, Human Review Queue, Stats diagnostics, Calibration & Backtest Lab. | **PLANNED** | Requires Phase 5 sign-off |
| **7** | **Integration, QA & Windows Release** | End-to-end QA, Windows 10 packaging (`pyinstaller`), user guide, final release checklist. | **PLANNED** | Requires Phase 6 sign-off |
