# ROB RUN Intelligence — Coding Agent Instructions

This file is the canonical entry point for all AI coding agents and developers working in this repository.

---

## 1. Mandatory Startup Protocol

Before writing code or planning new work, every agent MUST:

1. Read `AGENTS.md` (this file).
2. Read `GEMINI.md` (if running as Antigravity / Gemini).
3. Read `docs/project/PROJECT_BRIEF.md`.
4. Read `docs/project/ROADMAP.md`.
5. Read `docs/project/HANDOFF.md` (the single authoritative current-state checkpoint).
6. Read `docs/project/ARCHITECTURE.md` and `docs/project/DECISIONS.md`.
7. Inspect `git status`, `git log --oneline -n 5`, and `git remote -v`.
8. Compare actual repository files against `HANDOFF.md` and report any discrepancy before continuing.
9. Ask the Product Owner for clarification if any required decision or approval is missing.

Do **not** rely on previous chat history, temporary terminal logs, or private agent memory.

---

## 2. Hard Architecture & Safety Boundaries

- **External, Read-Only Observation Only**: Never implement game memory reading, DLL injection, process hooking, anti-cheat bypass, network interception, automated betting, or automated game input.
- **Game Rules Compliance**: Never assume live screen capture is permitted by a target game; always support offline screenshot import and manual entry.
- **Zero-Cost & Local-First**: $0 budget; free/open-source dependencies only; no paid APIs or cloud services.
- **Platform & Runtime**: Windows 10 Pro (64-bit), Python 3.13.9, `uv` environment at `M:\venvs\rob-run-intelligence` (outside OneDrive), runtime DB under `%LOCALAPPDATA%\RobRunIntelligence\`.
- **Zero Data Leakage & Scientific Honesty**: Never train or evaluate a prediction model using future outcome data. Always compare against the theoretical uniform prior; never claim predictive advantage without out-of-sample statistical evidence.
- **No Unapproved Dependencies or Schema Changes**: Justify new packages and database migrations before applying them.

---

## 3. Phase Approval & Ownership Rules

- **Product Owner** (human owner): Owns requirements, hands-on testing, and explicit phase approvals.
- **Technical Lead / Reviewer**: Reviews architecture and code before phase progression.
- **AI Agent**: Acts as implementation engineer for **only the currently approved phase**.
- **Stop Rule**: Never start the next phase automatically. Stop at phase boundaries and wait for explicit approval.

---

## 4. Mandatory Memory Update Protocol

At the end of every meaningful work session, update:
- `docs/project/HANDOFF.md` (exact state, verified commit, test results, next actions, prohibitions)
- `docs/project/PROGRESS.md` (chronological milestones, evidence, blockers)
- `docs/project/DECISIONS.md` (new technical decisions)
- `docs/project/ROADMAP.md` (phase status changes)
- `docs/project/TESTING.md` (new commands and verified vs. unverified results)

Record **evidence** (exact commands, file paths, and observed counts). Never store credentials, tokens, personal screenshots, or local database files in the repository.
