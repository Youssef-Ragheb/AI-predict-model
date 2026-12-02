# Phase 1 Implementation Plan — Foundation & Data Integrity

**Goal**: Deliver the minimal, fully tested core domain, session management, SQLite (`WAL`) persistence, and manual spin entry foundation before adding screen capture/OCR (Phase 2) or statistical/ML engines (Phases 3–5).

---

## 1. Environment & Project Setup
- Initialize Git repository (`main` branch) and `.gitignore` (excluding `.venv/`, `*.db*`, `__pycache__/`, `data/`).
- Create `pyproject.toml` targeting `requires-python = ">=3.13,<3.14"` using `uv` (with venv/cache placed outside OneDrive or on `M:\`).
- Phase 1 dependencies only: `pydantic`, `SQLAlchemy`, `alembic`, `numpy`, `pytest`. (Defer `PySide6`, `mss`, `rapidocr`, `scipy`, `scikit-learn` to Phases 2–4 to keep Phase 1 fast and minimal.)

## 2. Minimal Phase 1 Modules (`src/rob_run/`)
1. **`domain/`**:
   - `wheels.py`: Adapted from `Roulette-Analytics-Lab` (`wheels.py`) + standard European/American clockwise pocket sequences, `SectorDefinition`, `Parity` (`ODD`, `EVEN`, `ZERO`), and `GameRuleConfig` (Pydantic).
   - `models.py`: Domain dataclasses/DTOs for `Session`, `SpinOutcome`, `AuditEvent`.
2. **`storage/`**:
   - `database.py`: Dialect-agnostic SQLAlchemy 2.x engine factory defaulting to SQLite (`%LOCALAPPDATA%\RobRunIntelligence\data\rob_run.db`) with `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA foreign_keys=ON`.
   - `orm.py`: Initial tables (`rule_configs`, `sessions`, `spin_outcomes`, `audit_events`) using standard SQL types compatible with both SQLite and PostgreSQL.
   - `alembic/`: Initial migration `0001_initial_schema.py`.
   - `repositories.py`: Clean Repository + Unit-of-Work interfaces (append-only `spin_outcomes`; corrections recorded as `audit_events`).
3. **`sessions/`**:
   - `service.py`: Session lifecycle (`CREATED -> ACTIVE -> PAUSED -> CLOSED`), rule-config binding, and validated manual spin recording.

## 3. Phase 1 Automated Verification (`tests/`)
- `test_wheels.py`: European (37) & American (38) pocket counts, `0`/`00` parity = `ZERO`, clockwise neighbor/sector mapping, probability sum = 1.0.
- `test_rules.py`: `GameRuleConfig` validation rejecting invalid/duplicate symbols or out-of-range sectors.
- `test_storage.py`: SQLite WAL mode + foreign keys active, Alembic upgrade/downgrade on temp DB, append-only spin persistence + audit trail on correction.
- `test_sessions.py`: Session state transitions and manual entry validation.

## 4. Definition of Done for Phase 1
- `pytest` passes 100% on Python 3.13.
- Clean Alembic migration from empty DB.
- Zero OneDrive-locked DB files (runtime DB path defaults to `%LOCALAPPDATA%`).
