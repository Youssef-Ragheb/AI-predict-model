# Project Brief — ROB RUN Intelligence

## 1. Purpose & Problem Statement

**ROB RUN Intelligence** is a local-first Windows 10 desktop application for external, read-only roulette observation, persistent historical logging, statistical distribution analysis, and rigorous out-of-sample prediction evaluation.

It investigates whether historical roulette observations contain any measurable predictive information beyond a fair, independent uniform process—and reports results with strict scientific honesty.

## 2. Intended User Experience

1. User configures or selects a roulette rule profile (`GameRuleConfig`: European, American, or custom wheel layout and sectors) and starts a recording session.
2. Outcomes enter via **manual entry**, **offline screenshot import**, or optional **read-only ROI screen capture** (`mss`).
3. `RapidOCR` extracts displayed numbers; low-confidence or invalid reads route to a **Human Review Queue** where raw evidence is preserved alongside manual corrections.
4. Validated outcomes persist to a local SQLite (`WAL`) database.
5. Later phases add statistical diagnostics (Odd/Even, wheel sectors, number frequencies, independence), calibrated probability-distribution predictors, walk-forward backtesting, and a PySide6 desktop dashboard.

## 3. Functional Scope

- Configurable roulette rules, clockwise wheel pocket ordering, and named sectors (`0`/`00` explicitly excluded from Odd/Even).
- Session lifecycle management (`CREATED -> ACTIVE -> PAUSED -> CLOSED`) with audit trail.
- External observation, OCR normalization, stability/duplicate filtering, and manual review.
- Statistical bias/independence testing with multiple-testing correction (FDR).
- Multi-target probability-distribution prediction (`ODD_EVEN`, `WHEEL_SECTOR`, `NUMBER_DISTRIBUTION`) with zero temporal leakage.
- Walk-forward backtesting, probability calibration, and Champion/Challenger governance.

## 4. Non-Functional Requirements

- **OS & Runtime**: Windows 10 Pro 64-bit, Python 3.13.9.
- **Budget**: $0.00 (100% free, open-source, offline-capable).
- **Data Integrity**: Append-only spin/prediction/evaluation ledgers; raw OCR evidence never overwritten.
- **Safety**: Strictly external and read-only; zero game memory/process/network/input interaction.

## 5. Success Criteria & Explicit Non-Goals

- **Success**: Reproducible environment, 100% leakage-free evaluation, honest null-hypothesis reporting on fair random data, and reliable human-in-the-loop observation capture.
- **Non-Goals**: Automated betting, game interaction/botting, guaranteeing predictive edge on fair RNG, or paid cloud APIs.
