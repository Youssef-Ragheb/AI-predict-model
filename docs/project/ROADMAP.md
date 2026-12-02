# Project Roadmap — ROB RUN Intelligence

Status legend:
- **VERIFIED**: Directly supported by source code, test output, or reproducible evidence in the repo.
- **REPORTED**: Stated by an agent/spike, pending independent or real-world verification.
- **PLANNED**: Approved in roadmap, not yet implemented.
- **BLOCKED**: Cannot proceed until a dependency, test, or decision is resolved.

---

## Seven-Phase Plan

| Phase | Name | Scope & Key Deliverables | Status | Approval Gate |
| :---: | :--- | :--- | :--- | :--- |
| **1** | **Foundation & Data Integrity** | Git, `uv` Python 3.13 env, `GameRuleConfig`, `WheelSpec`, `Parity`, SQLite `WAL` + SQLAlchemy + Alembic (`0001_initial_schema`), `SessionService`, unit/migration tests. | **VERIFIED** (`20` Phase 1 tests passing; `alembic upgrade/downgrade` verified) | Approved & closed out (`534f5d0`, `d01ee0c`) |
| **2** | **Data Collection & Observation** | **Part A (Spikes)**: `mss` capture spike, `RapidOCR` A/B benchmark, `ObservationValidator` spike, 6 Phase 2 tests.<br>**Part B (Integration)**: Production `capture/`, `ocr/`, `validation/` modules + real-screenshot calibration + interactive `mss` test. | **IN PROGRESS** (Spikes & `6` Phase 2 tests **VERIFIED** in `ea6a17e`; real-world interactive `mss` & real game screenshots **PENDING/BLOCKED** in headless shell) | **Current Gate**: Awaiting Product Owner review of Phase 2 spikes before full integration |
| **3** | **Statistical Analysis Engine** | Binomial, Chi-square/Monte Carlo (`statistics.py` reuse), Runs/autocorrelation, Entropy, Benjamini-Hochberg FDR, synthetic fair-wheel tests. | **PLANNED** | Requires Phase 2 sign-off |
| **4** | **Prediction Engine** | Multi-target probability distributions (`ODD_EVEN`, `WHEEL_SECTOR`, `NUMBER_DISTRIBUTION`), Uniform & Dirichlet baselines, `scikit-learn` calibration, leakage-guarded `predictions`/`evaluations`. | **PLANNED** | Requires Phase 3 sign-off |
| **5** | **Backtesting & Continuous Learning** | Walk-forward backtester, synthetic fair-wheel simulator, Champion/Challenger promotion gates, drift detection (`sequential.py` reuse). | **PLANNED** | Requires Phase 4 sign-off |
| **6** | **Desktop UI & Dashboard** | `PySide6` + `PyQtGraph` desktop app: Session/ROI monitor, Human Review Queue, Stats diagnostics, Calibration & Backtest Lab. | **PLANNED** | Requires Phase 5 sign-off |
| **7** | **Integration, QA & Windows Release** | End-to-end QA, Windows 10 packaging (`pyinstaller`), user guide, final release checklist. | **PLANNED** | Requires Phase 6 sign-off |
