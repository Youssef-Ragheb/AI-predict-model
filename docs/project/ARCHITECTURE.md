# System Architecture — ROB RUN Intelligence

This document describes the **currently implemented** architecture (`src/rob_run/`) and the **validated Phase 2 prototype pipeline** (`prototypes/phase2/`).

---

## 1. Current Implemented Modules (`src/rob_run/`)

### `rob_run.domain` (`wheels.py`, `models.py`)
- **`GameRuleConfig`** (Pydantic): Configurable wheel kind (`EUROPEAN`, `AMERICAN`, `CUSTOM`), pocket labels, colours, explicit `clockwise_order` permutation, `SectorDefinition`s, and optional prior probabilities.
- **`WheelSpec` & `Pocket`**: Immutable wheel specification with physical clockwise index and `Parity` (`ODD`, `EVEN`, `ZERO` — `0` and `00` are strictly `ZERO`).
- **Session & Outcome Entities**: `SessionStatus` (`CREATED`, `ACTIVE`, `PAUSED`, `CLOSED`), `Session`, `SpinOutcome`, `AuditEvent`, `InvalidSessionTransitionError`.

### `rob_run.storage` (`database.py`, `orm.py`, `repositories.py`, `migrations/`)
- **Database Engine**: Dialect-agnostic SQLAlchemy 2.x defaulting to SQLite at `%LOCALAPPDATA%\RobRunIntelligence\data\rob_run.db` (outside OneDrive) with `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA foreign_keys=ON`. Supports hot backups via `backup_sqlite_db()`.
- **Schema (`0001_initial_schema.py`)**:
  - Active in Phase 1: `rule_configs`, `sessions`, `spin_outcomes` (append-only, unique `(session_id, sequence_index)`), `audit_events` (append-only).
  - Placeholders for Phases 2/4/5: `raw_observations`, `model_versions`, `predictions` (with `cutoff_outcome_id` FK), `evaluations`.
- **Repositories**: `SqlAlchemyUnitOfWork` wrapping `RuleConfigRepository`, `SessionRepository`, `SpinOutcomeRepository`, `AuditEventRepository`.

### `rob_run.sessions` (`service.py`)
- **`SessionService`**: Enforces `CREATED -> ACTIVE -> PAUSED -> CLOSED` transitions, records UTC timestamps, writes `AuditEvent`s, and validates spin entries with explicit source provenance (`manual`, `imported_historical`, `ocr_auto`, `manual_review`, `synthetic_test`).

### `rob_run.stats` (`bias.py`, `engine.py`)
- **`bias.py`** *(adapted from MIT `Roulette-Analytics-Lab`)*: `chi_square_fairness`, `monte_carlo_global_pvalue`, `max_count_test` (with valid union-bound for non-uniform wheels), `dirichlet_posterior`, `simulate_spin_counts`.
- **`engine.py`**: `analyze_outcomes` computing number frequencies, Odd/Even/Zero (`0`/`00` excluded), configured wheel-sector frequencies, rolling windows, exact conditional Wald-Wolfowitz runs test, centred-complex lag-1 circular dependence (descriptive, no p-value), Wilson 95% CIs, single-pass Benjamini-Yekutieli (`by` default) / Benjamini-Hochberg (`bh` optional) FDR (`raw_p_values` + `fdr_adjusted_p_values`), expected-frequency `AsymptoticAdequacy`, and scientific `limitations`.

---

## 2. Phase 2 Prototype Pipeline (`prototypes/phase2/`, Not Yet in `src/`)

```text
Screen ROI (mss.MSS) / Offline PNG
        │
        ▼
Stability Check (mean |curr - prev| <= 1.5) ──► IGNORED_UNSTABLE
        │
        ▼
Temporal Deduplication (SHA-256 + spin epoch) ──► IGNORED_DUPLICATE
        │
        ▼
OpenCV Preprocessing (3x bicubic + 24px pad + CLAHE)
        │
        ▼
RapidOCR (ONNX Runtime CPU) ──► normalize_ocr_candidate (digits only)
        │
        ├── Valid in GameRuleConfig & conf >= 0.80 ──► VALIDATED (auto_accepted)
        └── Invalid / Ambiguous / conf < 0.80 ──────► REJECTED_AMBIGUOUS ──► Manual Review (preserves raw OCR)
```

---

## 3. Architectural Boundaries

- Capture/OCR components must never directly mutate database tables or bypass `GameRuleConfig` validation.
- **Enforced since M2** (`0002_ledger`): append-only triggers on 14 tables (UPDATE, DELETE and REPLACE), predictions only for the next open spin, evaluations only against their own target spin, slots reserved and resolved in order. The triggers protect connections opened by the application; `recursive_triggers` must be ON to stop REPLACE.
- Storage uses standard SQL types today. The release target is SQLite only (R26), because append-only triggers and recovery are SQLite-specific.
- The target architecture, data lifecycle and component boundaries are in `MILESTONE_PLAN.md` sections 3 and 4.
