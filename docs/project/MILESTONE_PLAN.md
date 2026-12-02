# ROB RUN Intelligence — Complete Implementation Blueprint

**Status (2026-12-02)**: approved. The Product Owner authorized M1–M9 without per-milestone stops; new packages still need approval. Progress per milestone is in `PROGRESS.md`.

Evidence labels: **[V]** verified by running or reading code; **[D]** design choice; **[A]** assumption to confirm at the milestone named. Every number under "target" is a goal to be measured, not a result.

Contents: 1 Summary · 2 Current status · 3 Architecture · 4 Data · 5 Milestones · 6 Decisions · 7 Sequence · 8 Testing · 9 Targets · 10 Risks · 11 Release · 12 Definition of Done · 13 External conditions

---

## 1. Executive summary

A local, offline Windows 10 desktop application that:

1. Records roulette results by manual entry, offline screenshots or CSV import, and by read-only screen capture **only where permission is confirmed**.
2. Keeps raw evidence, corrections, missed spins and predictions in an append-only SQLite ledger.
3. Saves a prediction (Odd/Even/Zero, wheel sectors, all numbers) before the next spin, then scores it against exactly that spin.
4. Learns across sessions for one wheel identity, with versioned models and user-controlled promotion.
5. Backtests, simulates fair and biased wheels, and detects drift.
6. Shows `NO STATISTICALLY SUPPORTED EDGE` unless every condition of the evidence gate (R13) holds.

A fair wheel has nothing to learn. The expected normal outcome is the "no edge" message, and the product is successful when it says so correctly. It never places bets, touches the game process or promises a result.

---

## 2. Verified current status

| Area | State |
| :--- | :--- |
| Git | [V] Branch `phase3-m0-fixes` at `67d2d67`; local `main` `a00ac27`; `origin/main` `f31ecbc`. Nothing pushed. Planning docs are uncommitted. `docs.rar` is deleted deliberately and that deletion is uncommitted |
| Tests | [V] 52 pass in `M:\venvs\rob-run-intelligence` (22 Phase 1, 24 Phase 3, 6 Phase 2 spike). 46 pass from a clean `uv.lock` environment. No Qt, prediction, backtest or capture tests exist |
| Phase 1 | [V] Domain, SQLite WAL storage, one migration, session lifecycle |
| Phase 2 | [V] Prototypes only, in `prototypes/phase2/`. Nothing in `src/` |
| Phase 3 | [V] `stats/bias.py`, `stats/engine.py`; five M0 corrections done |
| Phases 4–7 | [V] Not started. `model_versions`, `predictions`, `evaluations` tables exist without services |
| Images | [V] 4 real 1920×1080 settled results (0, 13, 22, 36); wheel order matches `EUROPEAN_CLOCKWISE_ORDER`; badge near (960, 163); badge colour matches number colour. No transitions, repeats, other resolutions; 33 numbers absent |
| Runtime data | [V] No `%LOCALAPPDATA%\RobRunIntelligence` folder existed when checked, so no user database needs migrating yet |
| Packages | [V] Every package named in this plan resolves together as Windows wheels for Python 3.13 (resolver check, nothing installed). Import and behaviour are checked when each is added |

### 2.1 Conflicts and limitations found

| # | Finding | Fixed in |
| :-- | :--- | :-- |
| L1 | [V] `predictions` / `evaluations` accept duplicates, wrong-spin evaluation, UPDATE and DELETE. `ARCHITECTURE.md` claimed leakage was enforced | M2 |
| L2 | [V] Append-only triggers are bypassed by `INSERT OR REPLACE` unless `PRAGMA recursive_triggers=ON` | M2 |
| L3 | [V] `create_session` creates a new `rule_configs` row each time, so history cannot be grouped by wheel | M2 |
| L4 | [V] Timestamps lose their timezone on reload | M2 |
| L5 | [V] Migrations fail if the database path contains `%` | M2 |
| L6 | [V] `raw_observations` is deleted with its session (`CASCADE`); outcome evidence link is `SET NULL`; `record_outcome` cannot set it | M2 |
| L7 | [V] The sequence allocator is `max + 1`, so a missed spin shifts every later target | M2 |
| L8 | [V] `default_european()` has no sectors | M2 |
| L9 | [V] `analyze_outcomes` treats its input as one unbroken sequence and only warns when synthetic and real data mix | M3 |
| L10 | [V] Observation spike: 19 records from 20 near-identical frames, and two records after one overlay | M5 |
| L11 | [V] `test_phase2_e2e.py` calls its PNGs real but renders them, writes rows around the services, and relies on byte-identical frames | M5 |
| L12 | [V] `opencv-python` and `opencv-python-headless` are both installed. `rapidocr` needs only headless; `opencv-python` was requested separately | M5 |
| L13 | [V] `backup_sqlite_db` does not close its connections explicitly; there is no restore | M8 |
| L14 | [V] The in-repository `.venv` is stale and must not be used | documented |
| L15 | [V] Full screenshots show other people's chat names | M1 rule |

---

## 3. Architecture

### 3.1 Components

| Package (`src/rob_run/`) | Responsibility | Must not |
| :--- | :--- | :--- |
| `domain` (exists) | Wheels, sectors, sessions, outcomes, value types | import storage, Qt |
| `storage` (exists) | Engine, ORM, migrations, repositories, backup, restore, integrity | hold business rules |
| `sessions` (exists) | Lifecycle, slots, missed spins, corrections, recovery | call models |
| `stats` (exists) | Descriptive and fairness statistics | predict |
| `prediction` | Predictors, prediction service, scoring metrics | read past a watermark |
| `evidence` | Evidence gate, e-process, effect and integrity checks | change predictions |
| `backtesting` | Walk-forward, replay, simulators, reports | write to the live ledger |
| `learning` | Registry, training, champion/challenger, drift, state | promote without confirmation |
| `capture` | ROI, DPI, monitors, frame source (live or folder) | OCR; start without permission |
| `ocr` | Preprocess, recognise, colour vote, template vote | write to the database |
| `validation` | Round state machine, acceptance rules, review queue | bypass `sessions` |
| `importing` | CSV and screenshot-folder import | create live predictions |
| `ui` | PySide6 screens and workers | contain business logic |
| `runtime` | Startup, single instance, recovery, logging, settings, diagnostics | – |

### 3.2 Flow

```text
manual / CSV / folder / live frames
   -> round state machine -> slot reserved (sequence fixed)
        -> accepted ----------------> outcome (append-only)
        -> doubtful -> review queue -> outcome | missed
outcome committed -> score the prediction for that slot (same transaction)
                  -> update statistics, learning state, evidence
                  -> user or auto-generate: prediction for next slot (saved, immutable)
```

### 3.3 Concurrency

- UI thread: widgets only.
- One writer thread owns all database writes (`BEGIN IMMEDIATE`, `busy_timeout` 5 s). Readers use WAL snapshots.
- Capture and OCR: one worker each, bounded queue of 4 frames; overflow drops frames and counts them.
- Training and backtests: separate process (`spawn`, `freeze_support`), cancellable, results returned and written by the writer thread.

---

## 4. Database and data lifecycle

### 4.1 Connection settings

`journal_mode=WAL`, `foreign_keys=ON`, `recursive_triggers=ON` (L2), `synchronous=FULL` (a prediction must survive power loss; measured 0.37 ms per commit on this machine [V]).

### 4.2 Migrations

| Revision | Milestone | Content |
| :--- | :-- | :--- |
| `0002_ledger` | M2 | `wheel_identities`; `sessions.wheel_identity_id`; `spin_slots`; `slot_resolutions`; `outcome_corrections`; `prediction_sets`; `predictions.prediction_set_id`; `prediction_status_events`; `evaluation_revisions`; evidence links changed to `RESTRICT`; unique keys; append-only triggers |
| `0003_backtests` | M3 | `backtest_runs`, `backtest_metrics`, `evidence_snapshots` |
| `0005_observation` (order changed, D-23) | M5 | Observation columns: crop hash, frame times, votes, ROI id, reason code; `roi_profiles`; `review_events`; `capture_sessions` |
| `0004_learning` (order changed, D-23) | M7 | `training_runs`, `model_artifacts`, `champion_events`, `shadow_comparisons`, `drift_events`, `learning_checkpoints` |

Rules:
- Back up automatically before every upgrade; refuse to start if the backup fails.
- Backfill: one slot per existing outcome; one "legacy" wheel identity per distinct configuration fingerprint.
- Downgrade refuses when it would discard rows. Production rollback means restoring the pre-upgrade backup.
- Batch table rebuilds drop triggers in SQLite, so each such migration recreates them and a test lists them afterwards.

### 4.3 Key tables

- **wheel_identities**: name, game, fingerprint (labels, colours, clockwise order), `predecessor_id`. Game version is stored per session.
- **spin_slots**: `(session_id, sequence_index)` unique, reserved_at, origin. Every observed or declared round takes exactly one slot.
- **slot_resolutions**: one per slot: `OUTCOME`, `MISSED` or `GAP` (an unknown number of missed spins). A gap takes a slot so that a voided prediction's target index is never reused.
- **spin_outcomes**: as today; `sequence_index` must equal its slot.
- **outcome_corrections**: outcome, old label, new label, reason, author, time, evidence. The current label is the latest correction.
- **prediction_sets**: session, wheel, model version, target sequence index, watermark (last slot resolution id, last correction id; the last outcome id is stored too), history hash, sample size, baseline, timing assurance, evidence status, limitations, predicted_at. Unique on (session, target index, model version, role), where role is `OFFICIAL` or `SHADOW`.
- **predictions**: one row per target (`NUMBER_DISTRIBUTION`, `ODD_EVEN`, `WHEEL_SECTOR`).
- **prediction_status_events**: `TARGET_MISSED`, `TARGET_GAP`, `SESSION_ENDED`. No event and no evaluation means `PENDING`.
- **evaluations**: one original per prediction; **evaluation_revisions** hold later corrected scores.

### 4.4 Lifecycle rules

| Data | Create | Change | Delete |
| :--- | :--- | :--- | :--- |
| Observations, slots, outcomes, predictions, evaluations, audit | Append | Never; add a correction, event or revision | Never by the application |
| Sessions | Create | Status and timestamps only | Never |
| Evidence crops | Badge crop only, PNG, SHA-256 stored | Never | Only by explicit user export-and-purge; hash and row stay |
| Model artifacts | Write once, SHA-256 verified on load | Never | Never while referenced |
| Backups | Automatic and manual | Never | Automatic ones rotate; manual ones never |

---

## 5. Milestones

Conventions for every milestone:
- Tests run with `uv run --no-sync pytest` in `M:\venvs\rob-run-intelligence`. All earlier tests must pass.
- New rules are tested against an independent oracle: enumeration, hand derivation, closed form or simulation.
- Demonstration means evidence the Product Owner can see, recorded in `PROGRESS.md` and `TESTING.md`.
- Effort is in focused days, estimated, excluding Product Owner time. Total for M1–M9: about **31–39 days**.

### M0 — Phase 3 corrections (accepted)

- **Objective**: correct statistics before anything depends on them.
- **Tasks**: done: Monte Carlo ties, exact runs test, circular dependence, full-cover sectors, reachable-pocket entropy.
- **Files**: `stats/{bias,engine}.py`, `tests/test_stats.py`, `docs/project/{ARCHITECTURE,DECISIONS,TESTING}.md`.
- **Dependencies**: none.
- **Database**: none.
- **Tests**: 15 `test_m0_*` (7 failed on the old code, 8 guard unchanged behaviour).
- **Acceptance**: 52 pass (met); accepted with the full-project authorization.
- **Performance and reliability**: exact runs test took 0.12 s for 500,000 spins [V].
- **Risks**: circular measure is lag-1 and descriptive. It stays descriptive (R15).
- **Demonstrate**: before/after test output. Done.

### M1 — Screenshot and capture feasibility (1–1.5 days)

- **Objective**: decide recognition method and parameters from real images; prove the capture mechanism without touching the game.
- **Tasks**:
  1. Crop badge images from supplied screenshots; store crops only, with labels and a train/held-out split by round.
  2. Compare recognition-only OCR, full OCR and template matching; measure the colour vote.
  3. Run `capture_spike.py` interactively against a local test window; measure latency at 100%, 125%, 150% scale.
  4. Derive the badge signal (present/absent, fade, pulse) from recordings if supplied.
- **Files**: `prototypes/phase2/real_screens_eval.py`, `tests/fixtures/badges/*.png`, `docs/phase2/{OCR_VALIDATION,SCREEN_CAPTURE_SPIKE}.md`.
- **Dependencies**: M0 sign-off; images from section 13. No packages.
- **Database**: none.
- **Tests**: crop labels agree with wheel colours; evaluation script reproduces its table; no full-frame image is tracked by Git.
- **Acceptance**: a confusion table with counts and confidence intervals; capture latency measured; every missing number listed. If images are not supplied, M1 closes as "insufficient images" and M5 stays in assisted mode.
- **Performance and reliability**: target recognition ≤ 100 ms p95 on the target CPU; capture ≤ 15 ms p95.
- **Risks**: too few images (assisted mode); semi-transparent badge (colour vote uses border and fill).
- **Demonstrate**: the tables, and the test-window capture log.

### M2 — Ledger, wheel identity and first predictors (4–5 days)

- **Objective**: trustworthy prediction lifecycle, headless, with Uniform and Dirichlet models.
- **Tasks**:
  1. Migration `0002`; connection settings; UTC timestamp type; `%` escaping; evidence `RESTRICT`.
  2. Wheel identity service and fingerprint; default sectors.
  3. Slot allocator, missed spins, gaps, corrections; `record_outcome` carries evidence and scores in the same transaction.
  4. Predictor contract; `UniformBaseline`; `DirichletShrinkage` (R10).
  5. Prediction service with watermark reads, history hash, immutability, status events.
  6. Metrics: accuracy, log loss, Brier, top-K hit rate, and precision/recall where a class decision exists.
- **Files**: `storage/{database,orm,repositories}.py`, `storage/migrations/versions/0002_ledger.py`, `domain/{wheels,models}.py`, `sessions/{service,slots,corrections}.py`, `prediction/{__init__,contracts,predictors,service,metrics}.py`; `tests/test_{migrations,wheel_identity,sectors,slots,corrections,prediction_predictors,prediction_ledger,prediction_leakage}.py`.
- **Dependencies**: M0; migration approval. No packages.
- **Database**: `0002_ledger`.
- **Tests**:
  - Probabilities finite, non-negative, sum to 1; Dirichlet matches hand-computed fractions; sectors and parity equal sums of the number distribution.
  - Leakage: changing, adding or correcting anything after the watermark leaves the recomputed prediction and history hash identical.
  - Triggers block UPDATE, DELETE and REPLACE on every append-only table.
  - Wrong session, wrong slot, double evaluation and late generation are rejected.
  - Missed spin, gap, closed session and crash-between-steps produce the specified status, never a shifted target.
  - Correction leaves all original rows byte-identical and adds one revision.
  - Two sessions on one wheel share history; two wheels never do; synthetic data never enters real history.
  - Existing Phase 1 database upgrades with all rows preserved.
- **Acceptance**: product workflow steps 2–3, 6–8 and 10–14 pass headless with manual entry (screen, capture and UI steps come later).
- **Performance and reliability**: record + score + predict ≤ 100 ms p95 at 100,000 outcomes; kill at any step loses no committed row.
- **Risks**: trigger loss in table rebuilds (trigger-inventory test); scope (split into M2a schema/slots, M2b predictions, if needed for review).
- **Demonstrate**: scripted session with a missed spin, a correction and a restart; leakage suite output.

### M3 — Backtesting, simulators and evidence gate (3–4 days)

- **Objective**: prove honesty on fair data and sensitivity on biased data.
- **Tasks**: fair, biased, sector-biased and changing-wheel simulators; expanding and sliding walk-forward; replay; all M2 metrics plus calibration bins, each beside its baseline; block bootstrap; e-process and evidence gate (R13); report objects; `analyze_outcomes` guard so gaps and sessions are never joined (L9).
- **Files**: `backtesting/{__init__,simulators,walk_forward,replay,report}.py`, `evidence/{__init__,eprocess,effect,integrity,gate}.py`, `stats/engine.py` (segment-aware wrapper only), `0003_backtests.py`, `tests/test_{simulators,walk_forward,evidence_gate,stats_segments}.py`.
- **Dependencies**: M2. No packages.
- **Database**: `0003_backtests`.
- **Tests**: replay equals the live ledger exactly; e-process matches hand-computed products; at least 2,000 fair simulations of 10,000 spins give gate passes no higher than 1% plus sampling error; biased wheels detected at the planned sizes (R13 table); failing each condition alone blocks the verdict; a simulated recogniser that drops one number does not produce a verdict.
- **Acceptance**: all above; every backtest is labelled exploratory and cannot set the verdict.
- **Performance and reliability**: 10,000-spin Dirichlet walk-forward ≤ 10 s; cancellable within 2 s.
- **Risks**: simulation time (vectorised; slow suite marked separately).
- **Demonstrate**: fair and biased result tables with intervals.

### M4 — Desktop MVP (4–5 days)

- **Objective**: a usable application with manual entry and import.
- **Tasks**: startup, single-instance lock, recovery dialog, settings, logging; main window; Dashboard, Live Session, Manual Entry, Import, Prediction Center, Prediction History; background workers; automatic backups.
- **Files**: `app.py`, `runtime/{bootstrap,instance,recovery,logging,settings}.py`, `ui/{main_window,workers,models}.py`, `ui/screens/{dashboard,live_session,manual_entry,import_data,prediction_center,prediction_history}.py`, `importing/{csv_import,image_folder}.py`, `tests/ui/*`, `tests/test_{recovery,import}.py`, `pyproject.toml`.
- **Dependencies**: M2, M3; approval of `PySide6-Essentials` (not the full `PySide6`, which also pulls WebEngine), `pyqtgraph`, `pytest-qt` (dev). [A] `pyqtgraph` works with Essentials only; confirmed first, otherwise use `PySide6`.
- **Database**: none.
- **Tests**: offscreen UI tests for start, generate, record, score, missed spin, correction, close with pending prediction, restart; import is idempotent by file hash and never makes live predictions; second instance refuses to start; the UI cannot generate once the result for that slot is entered.
- **Acceptance**: Product Owner completes 20 manual spins, one missed spin, one correction and a restart; Prediction Center shows every field required by the brief, including difference from baseline and the "no edge" message.
- **Performance and reliability**: start ≤ 5 s; no UI stall over 100 ms during a backtest.
- **Risks**: high-DPI layout (test 100–150%).
- **Demonstrate**: Product Owner walkthrough and UI test output.

### M5 — Observation: capture, OCR, review (5–6 days)

M5a works entirely offline. M5b needs the external permission.

- **Objective**: reviewable automatic observation; live capture only behind its gate.
- **Tasks**:
  - **M5a**: ROI profiles; folder and recording frame sources; OCR engine and preprocessing; colour and template votes; round state machine (R7); acceptance rules (R8); review queue (R9) and hold rule (R6); ROI and Review screens; `mss` backend tested on a local test window.
  - **M5b**: enable the live source in the UI once permission is recorded (R18); supervised live trial.
- **Files**: `capture/{sources,region,mss_backend,permission}.py`, `ocr/{engine,preprocess,rapid,template,colour}.py`, `validation/{round_state,acceptance,review}.py`, `ui/screens/{roi_config,review_queue}.py`, `0004_observation.py`, `tests/test_{regions,ocr_real,round_state,acceptance,review,permission}.py`, rewritten `tests/test_phase2_e2e.py`, `pyproject.toml`.
- **Dependencies**: M1, M2, M4; approval of `mss`, `rapidocr`, `onnxruntime`, `opencv-python-headless` (only this OpenCV package, L12), `psutil`.
- **Database**: `0004_observation`.
- **Tests**: the same result over 500 noisy frames gives one record; overlay, cursor and flicker give none extra; two identical numbers with a cleared badge give two; label change without clearing goes to review; capture outage opens a gap item; each reason code triggers and sorts; colour conflict never auto-accepts; original reading survives correction; capture refuses to start without permission; held-out accuracy.
- **Acceptance**: M5a: zero duplicate or lost rounds over recorded sequences; accuracy, false acceptance, rejection and latency reported on held-out images with confidence bounds. Auto-accept stays off until at least 300 held-out images show zero false accepts (upper 95% bound about 1%); until then every reading is confirmed by the user. M5b: 100 supervised live rounds match the user's own record.
- **Performance and reliability**: 5 frames/s; frame-to-candidate ≤ 300 ms p95; application ≤ 15% of total CPU and ≤ 700 MB while capturing.
- **Risks**: badge never clears between rounds [A] (second motion ROI, else assisted mode); game update (ROI self-check at session start).
- **Demonstrate**: measurement report; recorded-sequence replay; later, the live trial log.

### M6 — Advanced predictors and calibration (2–3 days)

- **Objective**: EWMA, regularised logistic regression and calibration, all within the same contract.
- **Tasks**: implement R11; temperature calibration; leakage-safe feature builder that never crosses a gap or session.
- **Files**: `prediction/{ewma,logistic,features,calibration}.py`, `tests/test_{ewma,logistic,features,calibration}.py`, `pyproject.toml`.
- **Dependencies**: M3. `scikit-learn` was not needed (D-20).
- **Database**: none.
- **Tests**: EWMA against hand calculation; feature values at a watermark unchanged by later data; below minimum sample every model returns the baseline; calibration uses earlier folds only; fair-wheel null simulation per model.
- **Acceptance**: no model exceeds the 1% gate rate on fair data; results reported even when no model beats Dirichlet.
- **Performance and reliability**: logistic fit at 20,000 spins ≤ 60 s in the worker process.
- **Risks**: overfitting (strong regularisation, baseline mixing).
- **Demonstrate**: comparison table on fair, biased and changing wheels.

### M7 — Learning, registry, Champion/Challenger, drift (4 days)

- **Objective**: persistent, reversible, user-controlled learning.
- **Tasks**: registry and artifacts; training runs; learning checkpoints; shadow predictions; comparisons, promotion, rollback (R12); drift (R14); adapt MIT `sequential.py` with attribution.
- **Files**: `learning/{registry,training,state,shadow,champion,drift}.py`, `0005_learning.py`, `THIRD_PARTY_NOTICES.md`, `docs/project/THIRD_PARTY.md`, `tests/test_{registry,training,learning_state,champion,drift}.py`.
- **Dependencies**: M3, M6. No packages.
- **Database**: `0005_learning`.
- **Tests**: restored state equals recomputed state; corrupted checkpoint is rebuilt; altered artifact is refused; promotion refused without confirmation, before the horizon, on a second look, or without gain; rollback restores the previous champion and changes no history; drift false alarms calibrated on fair simulations.
- **Acceptance**: all above; champion history is fully reconstructable from events.
- **Performance and reliability**: incremental update ≤ 20 ms; rebuild of 100,000 outcomes ≤ 30 s.
- **Risks**: pickled artifacts across versions (R12: store library versions, refuse on mismatch, retrain).
- **Demonstrate**: scripted promote, rollback and restart with audit trail.

### M8 — Complete interface and data management (5–6 days)

- **Objective**: all 14 required screens.
- **Tasks**: Statistical Lab, Backtesting Lab, Model Training, Champion/Challenger, Data Management (backup, restore, export, integrity check), Settings, diagnostics bundle; charts with PyQtGraph; keyboard and high-contrast review.
- **Files**: `ui/screens/{stats_lab,backtest_lab,training,champion,data_management,settings}.py`, `ui/widgets/charts.py`, `storage/{backup,restore,integrity}.py`, `runtime/diagnostics.py`, `tests/ui/*`, `tests/test_{backup_restore,integrity,diagnostics}.py`.
- **Dependencies**: M5a, M7. No packages.
- **Database**: none.
- **Tests**: one interaction test per screen; restore round trip; corrupt, newer-schema and wrong-file restores refused with the current database untouched; diagnostics bundle contains no images, names or paths outside the app folder.
- **Acceptance**: every required screen usable; every long task cancellable.
- **Performance and reliability**: charts with 100,000 points redraw ≤ 200 ms; UI stall ≤ 100 ms.
- **Risks**: size (review after the first three screens).
- **Demonstrate**: Product Owner checklist for all 14 screens.

### M9 — Integration, packaging and release (3–4 days)

- **Objective**: an offline build that installs and runs on a clean Windows 10 account.
- **Tasks**: end-to-end and recovery suites; 8-hour soak test; PyInstaller build; licences; user and recovery guides; release checklist.
- **Files**: `packaging/{rob_run.spec,build.ps1,verify.ps1}`, `docs/user/{INSTALL,USER_GUIDE,RECOVERY}.md`, `THIRD_PARTY_NOTICES.md`, `tests/e2e/*`, `pyproject.toml`.
- **Dependencies**: M8; approval of `pyinstaller` (dev). M5b is not required.
- **Database**: upgrade tested from every earlier revision.
- **Tests**: all 15 workflow steps (steps 4–5 and 11 from recorded frames if live capture is not permitted); kill during write, migration and training; disk full; read-only folder; clock moved back; network disabled.
- **Acceptance**: section 12.
- **Performance and reliability**: section 9.
- **Risks**: antivirus or SmartScreen warnings (section 13).
- **Demonstrate**: clean-account run log, soak report, signed-off checklist.

---

## 6. Decision register

### 6.1 Product Owner decisions (final)

| # | Decision |
| :-- | :--- |
| P1 | Sectors: Voisins du Zéro, Tiers du Cylindre, Orphelins; configurable |
| P2 | Missed spins are explicit; never skip silently or misalign |
| P3 | Corrections are append-only with provenance |
| P4 | Learning persists across sessions, keyed by stable wheel identity |
| P5 | An edge needs corrected significance, meaningful effect, adequate sample and out-of-sample validation |
| P6 | Review priorities: uncertain OCR, number/colour disagreement, duplicate frames, suspected missed transitions |
| P7 | No production live capture until permission is confirmed |
| P8 | `docs.rar` and `docs.zip` were deleted deliberately; leave them |
| P9 | Wheel identity changes only with physical configuration, pocket order or number mapping. A game update alone never does; versions are recorded separately and valid learning is kept |

### 6.2 Resolved by this plan (apply when the plan is approved)

**R1 — Prediction lifecycle.** Status is derived, never edited: `PENDING`, `EVALUATED`, `TARGET_MISSED`, `TARGET_GAP`, `SESSION_ENDED`. Closing a session with a pending prediction asks for confirmation, then appends `SESSION_ENDED`. Pausing keeps it pending. The row is never deleted, and unresolved predictions are counted on screen but not scored. *Why*: a closed session can never receive the outcome, and leaving it open invites a match to the wrong spin. This is the one case where "remains PENDING until its outcome arrives" cannot hold literally; the row itself is untouched.

**R2 — Prediction-to-outcome matching.** The target is (session, sequence index) fixed at creation. Scoring happens only when that slot resolves to an outcome, in the same transaction. One `OFFICIAL` set per slot; shadow sets are separate.

**R3 — Generating before the outcome.** Refused when the target slot is reserved, any earlier slot is unresolved, or a badge is visible or being confirmed. Each set records `CAPTURE_VERIFIED` or `SELF_REPORTED` timing, because manual entry cannot prove the user had not seen the result. The evidence verdict is shown with its timing class; a `SELF_REPORTED` verdict is labelled as such.

**R4 — Wheel identity and game versions (Product Owner rule P9).** An identity is a user-named wheel plus a fingerprint of its physical configuration: labels, number-to-colour mapping and clockwise pocket order (independent of which pocket is listed first; direction matters). Changing any of these creates a new identity linked by `predecessor_id`. A software or game update alone does **not**: the game version is recorded per session, a version change is an audit event that asks the user to confirm the wheel is unchanged, and learning continues. Baseline probabilities and sector layouts are not part of the identity. If behaviour really changes, drift detection (R14) reports it; history is never discarded.

**R5 — Missed spins and gaps.** A known miss takes a slot marked `MISSED`. An unknown number creates a gap. Crash recovery, capture outage longer than half the median round (minimum 10 s), and resuming from pause open a "were spins missed?" prompt; with no answer the safe default is a gap. Sequence features, runs and lag tests never cross a gap or session. Count-based models may use data from both sides.

**R6 — Results arriving during review.** Each new result still reserves its slot in order, so nothing is lost. Outcomes commit strictly in slot order; later ones wait. No prediction is generated while a slot is unresolved. The user may mark the blocking slot missed.

**R7 — Round detection.** States: `CLEAR` → `CANDIDATE` → `CONFIRMED` → `WAIT_CLEAR` → `CLEAR`. Confirm after 3 consecutive agreeing readings spanning at least 600 ms. Re-arm only after the badge is absent for 3 frames. Frame hashes are never used to decide identity. A label change without a clear goes to review. Defaults are tuned on M1 recordings. If the badge never clears, a wheel-motion ROI supplies the round signal; failing that, the user confirms each round.

**R8 — Acceptance.** Auto-accept needs all of: label valid for the wheel; OCR confidence ≥ 0.90; template vote agrees when a template exists; badge colour equals the label's colour; 3-frame agreement; auto-accept enabled by the M5 gate. Thresholds are set on the training split only. Any number/colour disagreement goes to review regardless of confidence.

**R9 — Review queue.** Priority order: colour conflict, suspected missed transition, uncertain OCR, suspected duplicate. Within a priority, oldest slot first. Items show the crop, all votes and neighbours. Every action is an append-only event. "Suspected duplicate" never reserves a second slot until confirmed.

**R10 — Dirichlet defaults.** Prior centred on the wheel baseline with total concentration 1,850 (50 pseudo-spins per pocket on 37). *Why*: planning simulations (section 6.3) showed weaker priors lose to the baseline for thousands of spins and stronger ones react slowly. Sensitivity shown in the lab; the default is versioned.

**R11 — Other models.** EWMA: half-life 200 spins, same prior. Logistic: multinomial, L2, features limited to sine/cosine of the last three pocket positions inside a segment, chosen C by earlier folds only. Every model mixes in 1% baseline so log loss stays finite. Below 2,000 spins on the wheel, EWMA and logistic return the baseline. Calibration: one temperature parameter, from 3,000 out-of-sample predictions.

**R12 — Versioning, promotion, rollback.** Immutable versions with parameters, code version, library versions, training watermark and SHA-256. One champion per wheel identity; all three targets come from its number distribution. At most 3 challengers. A challenger is registered in advance for one comparison over 2,000 shadow spins, looked at once: paired block-bootstrap (block 50) one-sided p ≤ 0.01 with Holm adjustment across concurrent challengers, mean gain ≥ 0.0005 nats, and calibration no worse. Promotion compares two models and does not imply an edge over the baseline (R13). Promotion needs user confirmation and an audit event. Rollback to any earlier version is always available, with confirmation and a reason; history is untouched. Retraining triggers: 250 new outcomes, drift, or the user. Training never promotes. Artifacts are loaded only after hash and library-version checks.

**R13 — Evidence gate.** `STATISTICALLY SUPPORTED EDGE (wheel, target)` requires all of:
1. *Corrected significance*: the e-value of the official, prospectively saved forecasts against the baseline (product of predicted / baseline probability of each outcome), adjusted by e-BH across all registered wheel-target pairs at 0.01. For a single pair that means an e-value of at least 100; with three targets on one wheel, at least 300 unless more than one target qualifies. *Why*: it stays valid however often the user looks, and e-BH needs no independence between targets.
2. *Effect*: mean gain ≥ 0.002 nats per spin, with a block-bootstrap 95% lower bound above 0.
3. *Sample*: at least 2,000 evaluated official predictions over at least 5 sessions.
4. *Out of sample*: only forecasts saved before their outcomes; gain positive in the most recent 500. Backtests never count.
5. *Observation integrity*: missed spins ≤ 0.5% of slots, no unresolved review items, no drift alarm, no correction that flips the result. *Why*: a reader that misses one number imitates a biased wheel. With 0.5% missing, all on one number, the imitation is about 0.0005 nats, well under the effect floor; at 1% it is about 0.0021, above it.

Anything else shows `NO STATISTICALLY SUPPORTED EDGE`, with which conditions failed. The verdict is withdrawn as soon as a condition fails. It is never described as a guarantee.

**R14 — Drift.** CUSUM on score difference and on sector counts, calibrated by simulation to one false alarm per 5,000 fair spins per wheel. An alarm suspends the verdict and suggests training; it changes no model.

**R15 — Multiple testing.** Statistical Lab: one family per report, BY default, BH optional (D-09). Evidence: e-BH (R13). Promotion: Holm (R12). Circular dependence stays descriptive without a p-value.

**R16 — Leakage.** Watermark = last slot resolution id and last correction id (D-15); resolutions include outcomes, missed spins and gaps. Reads go through one repository method that takes a watermark; predictors receive data, never a database handle. History uses labels as corrected *at that time*. The history hash is stored and rechecked in replay. Imported data become available only from their import.

**R17 — Training history.** All real outcomes of the wheel up to the watermark, across sessions, in event order. `synthetic_test` is excluded. The learning state is a cache: a checkpoint plus hash, rebuilt from the ledger if missing or wrong.

**R18 — Capture permission.** A per-game setting, default "not confirmed", that records who confirmed, when and on what basis. Without it the live source cannot start. Folder, recording, CSV and manual sources always work.

**R19 — Integrity and recovery.** At startup: lock, `quick_check`, schema version, trigger inventory, pending-slot scan. Weekly and before backup: `integrity_check` and `foreign_key_check`. A failed check opens read-only mode with restore options; the damaged file is kept.

**R20 — Startup and shutdown.** Start: single instance → checks → backup if upgrading → migrate → recover. An `ACTIVE` session found at start becomes `PAUSED` with the R5 prompt. Shutdown: stop capture, finish the current write, pause the session, checkpoint WAL, release the lock. A forced kill relies on WAL.

**R21 — Backup and restore.** Automatic daily and before every upgrade or restore, keeping 14; manual backups kept forever. Online backup API, verified by `integrity_check` and hash. Restore validates the file in a separate location, backs up the current database, swaps, and rolls back on failure. Evidence crops and artifacts are included as a ZIP.

**R22 — Logging and diagnostics.** Rotating local logs (5 × 5 MB), no images or personal names. A diagnostics ZIP is made only on request. No telemetry.

**R23 — Evidence images.** Only the badge ROI is stored, never full screens. One crop per slot plus review frames. Warn at 2 GB.

**R24 — Sectors.** Defaults below. A layout that partitions the wheel is shown as a distribution; any other layout as separate probabilities with overlaps marked. Rankings use ratio to baseline because sector sizes differ. Changing a layout creates a new version and leaves saved predictions alone.

| Sector | Pockets in wheel order |
| :--- | :--- |
| Voisins du Zéro (17) | 22 18 29 7 28 12 35 3 26 0 32 15 19 4 21 2 25 |
| Tiers du Cylindre (12) | 27 13 36 11 30 8 23 10 5 24 16 33 |
| Orphelins (8, two arcs) | 1 20 14 31 9 and 17 34 6 |

**R25 — Corrections after scoring.** The original evaluation stays. A revision is added and is used by current metrics; both views are selectable. The evidence record shows the verdict with and without corrections.

**R26 — Storage engine.** SQLite only. PostgreSQL is not a release target: triggers and recovery are SQLite-specific, and the app is single-user.

**R27 — Packaging.** One-folder PyInstaller build in a ZIP (section 11). No installer program is required.

**R28 — Git.** One local `implementation` branch with one commit per accepted milestone (Product Owner, 2026-12-02). No push, no merge into `main`, no history rewriting.

### 6.3 Planning simulation behind R10 and R13

[V] 10,000 spins, 37 pockets, Dirichlet against uniform, e-value threshold 100; 1,500 fair and 300 biased runs per cell; exploratory, scratch only. Share that had reached the threshold by each point (effect, sample, integrity and multi-target conditions not applied):

| Wheel | Concentration | 1,000 | 2,000 | 5,000 | 10,000 |
| :--- | --: | --: | --: | --: | --: |
| Fair | 1,850 | 0.0% | 0.5% | 0.7% | 0.8% |
| One pocket × 1.5 | 1,850 | 1.3% | 10.7% | 46.3% | 80.0% |
| One pocket × 2 | 1,850 | 36.3% | 88.0% | 100% | 100% |
| 12-pocket sector × 1.2 | 1,850 | 15.0% | 71.0% | 99.7% | 100% |
| One pocket × 1.5 | 370 | 4.0% | 4.3% | 5.7% | 8.7% |
| One pocket × 1.5 | 7,400 | 0.0% | 2.3% | 55.7% | 96.7% |

M3 repeats this with the complete gate.

---

## 7. Sequence

```text
M0 sign-off
 ├─ M1 (images, capture mechanism) ───────────────┐
 └─ M2 ─ M3 ─┬─ M4 ─────────────── M5a (needs M1) ─┐
             └─ M6 ─ M7 ───────────────────────────┴─ M8 ─ M9
M5b (live capture): any time after M5a, once permission is confirmed
```

Recommended order for one developer: **M1 and M2 → M3 → M4 → M5a → M6 → M7 → M8 → M9**, with M5b whenever its gate opens.

Independent work: M1 beside M2; M6 beside M4 after M3; user documentation from M4 onward. The longest dependent chains are M2 → M3 → M4 → M5a → M8 → M9 and M2 → M3 → M6 → M7 → M8 → M9.

Product milestones: usable manual app after **M4**; assisted observation after **M5a**; complete learning after **M7**; release after **M9**.

---

## 8. Testing and acceptance strategy

| Layer | What it proves | Oracle |
| :--- | :--- | :--- |
| Unit | Formulas and rules | Enumeration, hand derivation, rational arithmetic |
| Property | Invariants for random wheels, gaps, corrections | Conservation, sums, ordering |
| Leakage | Nothing after the watermark matters | Perturb the future, compare bytes |
| Statistical | Error rates | Seeded simulation with stated intervals |
| Migration | Data survives upgrades | Row counts and hashes before and after |
| Storage safety | Append-only, crash safety | Direct SQL attempts, process kill |
| Observation | One round, one record | Recorded and generated frame sequences with known truth |
| OCR | Real accuracy | Held-out images split by round; synthetic reported separately |
| UI | Workflows | `pytest-qt`, offscreen |
| End to end | 15 workflow steps | Scripted run compared with an independent record |
| Release | Clean machine | Checklist |

Rules:
- A regression test must fail on the defective code first.
- Slow suites (simulation, soak) are marked and run at every milestone end.
- No live game or network in automated tests.
- Fixtures contain badge crops only.
- Any skipped test is listed in `TESTING.md` with its reason.

---

## 9. Performance and reliability targets

Reference machine: i7-11800H, 32 GB RAM, Windows 10 19045. All to be measured in M9; none is achieved yet except where stated.

| Item | Target |
| :--- | :--- |
| Start to usable (100,000 outcomes) | ≤ 5 s |
| Record + score + predict | ≤ 100 ms p95 |
| UI stall | ≤ 100 ms |
| Capture / recognition | ≤ 15 ms / ≤ 100 ms p95 |
| Frame to candidate | ≤ 300 ms p95 |
| Capturing: CPU / memory | ≤ 15% total / ≤ 700 MB |
| Idle: CPU / memory | ≤ 1% / ≤ 400 MB |
| 10,000-spin walk-forward (Dirichlet) | ≤ 10 s |
| Backup of 500 MB | ≤ 30 s |
| Soak | 8 h, no crash, memory growth ≤ 50 MB |
| Committed rows lost on kill | 0 |
| Predictions scored against the wrong slot | 0 |
| Unpacked build size | ≤ 800 MB |

---

## 10. Risk register

| Risk | Likelihood | Impact | Mitigation |
| :--- | :-- | :-- | :--- |
| Wheel is fair, no edge ever | High | Expected | Honest message is a success criterion |
| Capture not permitted | Unknown | High for automation | R18; manual, CSV and folder sources; M9 does not need M5b |
| Too few real images | High | Medium | Assisted mode; M1 closes with a list |
| Badge behaves differently between rounds | Medium | High | R7 fallbacks |
| Selective recognition imitates bias | Medium | High | R13 condition 5, M3 simulation |
| Leakage | Low | Critical | R16, byte-comparison tests |
| Misaligned targets | Medium | Critical | Slots, R2, R5, R6 |
| Table rebuild drops triggers | Medium | High | Trigger inventory in tests and at startup |
| Game update | High | Medium | Version recorded and confirmed (R4), drift detection, ROI self-check |
| Overfitting | High | Medium | R11, R12, fair-wheel nulls |
| Repeated looking | High | Medium | e-values; single registered looks |
| OneDrive locks | Medium | Medium | Data and environment stay outside OneDrive |
| Low disk on C: (about 14 GB free) | Medium | Medium | Environment on M:; size warnings |
| Scope growth | High | Medium | Milestone gates; review points in M2 and M8 |
| Antivirus or SmartScreen | Medium | Low | Section 11, documented |
| Privacy of on-screen names | Medium | Medium | R23, crops only |

---

## 11. Packaging and release

1. PyInstaller one-folder, windowed build with `multiprocessing.freeze_support`; built on M: from `uv.lock`.
2. Include Alembic migrations as data, the three ONNX models (already inside the `rapidocr` wheel [V], so no download), Qt platform plugins.
3. Exclude Qt WebEngine, tests, prototypes, GPU providers.
4. Licences: `THIRD_PARTY_NOTICES.md` plus full texts. PySide6 is LGPLv3: one-folder keeps its libraries replaceable and the notice states where. PyInstaller's bootloader exception covers distribution.
5. Deliver `RobRunIntelligence-<version>-win64.zip` and a SHA-256 file. Installation is unzip and run; data stays in `%LOCALAPPDATA%\RobRunIntelligence\`, so replacing the folder is an upgrade and deleting it keeps data.
6. Versioning: semantic; the app refuses a newer schema.
7. Release checklist: clean account, offline, upgrade from the previous release, backup/restore, checksum, notices, user guide.
8. Unsigned: code signing costs money, so SmartScreen may warn. Documented for the user.

---

## 12. Definition of Done

- [ ] M0–M4, M5a and M6–M9 accepted; M5b accepted, or recorded as blocked by section 13 with the fallback demonstrated.
- [ ] The 15 workflow steps pass end to end; results match an independent record.
- [ ] Zero wrong-slot scores and zero lost committed rows in every reliability suite.
- [ ] Leakage, append-only, migration, recovery and restore suites pass.
- [ ] Fair-wheel gate rate within its limit; planned biases detected.
- [ ] OCR accuracy and false acceptance reported on held-out real images, or assisted mode shown as the active mode.
- [ ] All 14 screens accepted by the Product Owner.
- [ ] `NO STATISTICALLY SUPPORTED EDGE` shown whenever R13 fails; no text promises results.
- [ ] Learning state survives restart and equals a rebuild from the ledger.
- [ ] Section 9 targets measured; misses listed and accepted by the Product Owner.
- [ ] Clean Windows 10 account runs the build offline; $0 cost; notices complete.
- [ ] User guide, recovery guide and project documents match the release.

---

## 13. External conditions that cannot be decided technically

| # | Condition | Gate | Fallback meanwhile |
| :-- | :--- | :--- | :--- |
| X1 | Permission to capture the game's screen | M5b only | All other sources; M9 can ship |
| X2 | Real images: the 33 missing numbers, two full-round recordings, a repeated number, another resolution and scale, overlays, and at least 300 held-out images for auto-accept | M1 completeness; auto-accept | Assisted mode |
| X3 | Product Owner sign-offs and package approvals | Each milestone | Work waits |
| X4 | Authority to commit, merge and push | Any Git publication | Local branch |
| X5 | Product Owner time for hands-on tests | M4, M5b, M8, M9 | Automated evidence only, milestone stays open |
| X6 | Real spins for evidence (2,000 at minimum, more for small effects) | Verdict only | "No edge"; simulation still proves the software |
| X7 | A clean Windows 10 account or machine | M9 | None; needed for release |
| X8 | Windows SmartScreen reputation of an unsigned build | User experience | Documented steps |
