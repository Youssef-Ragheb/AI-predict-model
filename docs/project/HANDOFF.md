# HANDOFF — Authoritative Current-State Checkpoint

**Last Updated**: 2026-12-03  
**Current Phase**: full implementation M1-M9 authorized by the Product Owner; M0, M2, M3, M6 and M7 accepted, M1 closed (insufficient images). Packages approved and installed (2026-12-03). **M4, M5a, M8 and M9 are built and pass their automated tests but are NOT accepted and NOT committed**: each has acceptance steps only the Product Owner can do (section 2). M5b (live capture) stays off  
**Remote Repository**: `https://github.com/Youssef-Ragheb/AI-predict-model.git` (`origin/main`)  
**Last Verified Commit**: `92a5866` (M6 and M7) on local branch `implementation`; everything since is uncommitted working-tree changes. The branch is based on `d8806f5` (`origin/phase3-m0-fixes`). Local `main` is `a00ac27`, `origin/main` is `f31ecbc`. `implementation` is not pushed.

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

1. **Product Owner walkthrough** (M4 and M8 acceptance): start `M:\rob-run-build\dist\RobRunIntelligence\RobRunIntelligence.exe`; 20 manual spins, one missed spin, one correction, a restart; open all 14 screens (`docs/user/USER_GUIDE.md`). Then say whether to commit.
2. **Product Owner, real images** (M5a acceptance): at least 300 labelled screenshots that the badge position was never tuned on, and two recordings (`docs/user/PHYSICAL_TESTS.md`). Until they pass on the ROI screen, every reading needs confirmation. No real image has been read by the finished pipeline except the four training crops.
3. **Product Owner, clean Windows 10 account** (M9 acceptance): copy the program folder, run the self-test and the walkthrough (`docs/user/INSTALL.md`). The build was self-tested only on the development machine.
4. **Product Owner, capture permission** (M5b): state explicitly that capturing the game is permitted and on what basis. Only then may `LIVE_CAPTURE_AVAILABLE` be set and the live path be tested (100 supervised rounds).
5. **Not done in M9** (`TESTING.md` section 5): 8-hour soak, disk-full, read-only folder, clock moved back, kill during migration or training, 125% and 150% display scale, capture CPU and memory.
6. Schema head is `0005_observation`; 361 tests pass (`TESTING.md`). Dependencies are in `pyproject.toml` and `uv.lock`; `uv sync` reproduces the environment.

## 3. What the Next Agent Must NOT Do Yet

- **Do NOT** push, merge into `main`, or install a further package without Product Owner approval.
- **Do NOT** commit M4, M5a, M8 or M9 until the Product Owner's acceptance steps pass or the Product Owner says to commit.
- **Do NOT** restore or recreate `docs.rar` / `docs.zip`.
- **Do NOT** enable production live capture until permission is confirmed (`capture/permission.py`: `LIVE_CAPTURE_AVAILABLE` stays `False`).
- **Do NOT** let an OCR reading be recorded without the user's confirmation until 300 unseen real images show zero false accepts.
- **Do NOT** claim live screen capture or real-world OCR accuracy is verified.
- **Do NOT** mix `synthetic_test` outcomes with real observations.

## Interface, observation pipeline and packaging (2026-12-03): built, automated tests pass, acceptance open
- **Packages**: approved by the Product Owner on 2026-12-03 ("yes make it work and download them"); installed and locked (D-28). `opencv-python` removed, which ends the OpenCV conflict (L12).
- **M4 + M8**: `app.py`, `ui/` with all 14 screens, `reporting/queries.py`. Offscreen tests drive every screen (23 tests in `tests/test_ui.py`).
- **M5a**: `ocr/reader.py`, `capture/{sources,pipeline}.py`, ROI and Review Queue screens, screenshot-folder and recording sources. Live source exists but cannot start (`LIVE_CAPTURE_AVAILABLE = False` plus the database trigger).
- **M9**: `packaging/` (PyInstaller one-folder build, 474 MB, 1515 files), `--self-test`, `docs/user/{INSTALL,USER_GUIDE,RECOVERY}.md`, licence table in `THIRD_PARTY_NOTICES.md`.
- **Found while testing**: the Champion screen named a new wheel's model "default model" (fixed); a trained calibrated model was not offered as a challenger (fixed, `ModelInfo.trained` now comes from training runs).
- **Limits**: see `TESTING.md` section 5. The verdict for hand-entered forecasts is labelled `SELF_REPORTED`; with live capture off, every forecast in this build is self-reported.

## 2026-12-03, later the same day
- **ROB RUN's EULA forbids automated recording** (D-33): M5b is closed for this game unless Kefir approves in writing. Recommend manual entry.
- **Insert key** hides and shows the window (D-34); tested on the packaged program.
- **Committed and pushed** `implementation` at the Product Owner's request (D-35). The acceptance steps in section 2 are still open; the line above saying "NOT committed" is superseded.
- **Open defect**: the interface was not measurable with 100,000 results (`TESTING.md` section 4, "Interface speed"). Find the slow screen before anyone relies on large histories.
