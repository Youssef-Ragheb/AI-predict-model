# HANDOFF — Authoritative Current-State Checkpoint

**Last Updated**: 2026-12-02  
**Current Phase**: full implementation M1-M9 authorized by the Product Owner; M0, M2, M3, M6 and M7 accepted, M1 closed (insufficient images). Package-free parts of M5a and M8 are built and tested. **Blocked on package approval (X3)** for M4, the rest of M5a and M8, and M9 (`MILESTONE_PLAN.md`)  
**Remote Repository**: `https://github.com/Youssef-Ragheb/AI-predict-model.git` (`origin/main`)  
**Last Verified Commit**: the latest milestone commit on local branch `implementation`, based on `d8806f5` (`origin/phase3-m0-fixes`). Local `main` is `a00ac27`, `origin/main` is `f31ecbc`. `implementation` is not pushed.

---

## 1. Exact Status Breakdown

- **VERIFIED (Supported by Committed Code & Test Output)**:
  - **Phase 1**: `domain/`, `storage/` (including `downgrade_migrations`, `UniqueConstraint`, `ondelete="RESTRICT"`), `sessions/` (`record_outcome` with explicit provenance source), **22 / 22** Phase 1 tests pass.
  - **Phase 3**: `src/rob_run/stats/` (`bias.py` adapted from MIT `Roulette-Analytics-Lab` with union-bound max-count & structural-zero support filtering; `engine.py` with expected-frequency `AsymptoticAdequacy`, single-pass **BY** default / optional **BH** FDR separating `raw_p_values` and `fdr_adjusted_p_values`, centred-complex lag-1 circular dependence, Wilson CIs, rolling window, exact runs test) + **24 / 24** Phase 3 tests pass (`tests/test_stats.py`).
  - **Phase 1 + Phase 3 (`46` tests)** are reproducible via `uv sync --python 3.13` (checked in a clean environment from `uv.lock`).
  - **Phase 2 Spikes**: **6 / 6** tests pass (**52 / 52** total) when Phase 2 spike packages are installed (`TESTING.md`).
- **REPORTED (Ephemeral Benchmark Artifact)**:
  - `RapidOCR` 114-image **synthetic** A/B benchmark (`docs/phase2/OCR_VALIDATION.md`), `295.21 ms` mean CPU latency (exceeds `<50 ms` target).
- **NOT VERIFIED / BLOCKED (Remaining Phase 2 Issues — Non-Blocking for Phase 3, Required Before Final Release)**:
  - Capture at 125% and 150% scale (100% verified on a test window in M1).
  - Real game screenshots: 4 supplied (`Roullet images/`: 0, 13, 22, 36; git-ignored by `*.png`). Exploratory read of hand-picked crops only; 33 numbers, transitions and repeats missing. Real-world OCR accuracy remains `UNVERIFIED`.
  - Phase 3 limitations: circular dependence is lag-1 only and has no p-value; runs and circular checks treat the supplied outcomes as one continuous sequence, so callers must not join sessions or gaps; the runs test drops zeros.
  - The observation spike records one result repeatedly under pixel noise (M5).
  - Phase 2 spike packages (`mss`, `rapidocr`, `onnxruntime`, `opencv-python-headless`) not yet in `pyproject.toml` / `uv.lock`.
- **PLANNED**:
  - Phase 2 Part B (full capture/OCR integration), Phase 4 (Prediction Engine), Phase 5 (Backtesting & Continuous Learning), Phase 6 (PySide6 UI), Phase 7 (QA & Release).

## 2. Exact Next Actions (In Order)

1. **Product Owner**: approve or reject the packages in `docs/project/PACKAGE_REQUEST.md`.
2. After approval: M4 (screens), rest of M5a (OCR engine, frame sources, ROI and review screens), M8, M9.
3. **User input**: real images and recordings (X2), capture test at 125% and 150% scale.
4. Schema head is `0005_observation`; 325 tests pass (`TESTING.md`).

## 3. What the Next Agent Must NOT Do Yet

- **Do NOT** push, merge into `main`, or install a package without Product Owner approval.
- **Do NOT** restore or recreate `docs.rar` / `docs.zip`.
- **Do NOT** enable production live capture until permission is confirmed (`capture/permission.py`: `LIVE_CAPTURE_AVAILABLE` stays `False`).
- **Do NOT** let an OCR reading be recorded without the user's confirmation until 300 unseen real images show zero false accepts.
- **Do NOT** claim live screen capture or real-world OCR accuracy is verified.
- **Do NOT** mix `synthetic_test` outcomes with real observations.
