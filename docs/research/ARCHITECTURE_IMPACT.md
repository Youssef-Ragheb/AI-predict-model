# Architecture Impact Assessment — ROB RUN Intelligence

This document records the concrete adjustments to the Phase 0 architecture resulting from the open-source repository audit and local environment verification.

---

## 1. OCR Package & Model Provenance
- **Impact**: Replace the legacy `rapidocr-onnxruntime` (`1.4.4`, capped at `<3.13`) with **`rapidocr` (`3.10.0`) + `onnxruntime` (`1.32.0`)**.
- **Architectural Benefit**: Native Python 3.13 support, CPU-only inference (~100–200 MB footprint vs. multi-GB PaddlePaddle or PyTorch/EasyOCR), and explicit `Apache-2.0` licensing for both code and default ONNX model weights (`MODEL_LICENSES.md`).
- **Interface**: Keep OCR behind an `OcrEngine` protocol so a template-matching or fallback recognizer can be plugged in if small isolated digits (`0`, `00`, `7`) need extra precision.

## 2. Screen Capture Backend & Hybrid GPU Safety
- **Impact**: Standardize on **`mss` (`10.2.0`)** as the primary `CaptureBackend` implementation, with `ra1nty/DXcam` (`0.3.0`) kept strictly as an optional future fallback (not installed in Phase 1).
- **Architectural Benefit**: Eliminates `opencv-contrib-python` conflicts (`wincam`), avoids LGPL FFmpeg bundling, and avoids hybrid Intel+NVIDIA DXGI adapter-selection quirks during 1–5 FPS ROI polling.

## 3. Storage Layer Modularity (SQLite Default, PostgreSQL-Ready)
- **Impact**: Keep **SQLite (`WAL` mode)** as the default zero-config persistence engine, stored outside OneDrive (`%LOCALAPPDATA%\RobRunIntelligence\data\`).
- **Architectural Benefit**: Avoids coupling a single-user desktop app to the local `PostgreSQL 16.12` service while preserving a clean upgrade path via dialect-agnostic **SQLAlchemy 2.x + Alembic** models and a Repository/Unit-of-Work boundary.

## 4. Domain Rules & Statistical Honesty
- **Impact**: Do not depend on `Theoneee001/Roulette-Analytics-Lab` (Streamlit app, pinned `<3.13`) or `alfetunes/RouletteStatisticalAnalyzer` (unlicensed JS app).
- **Architectural Benefit**: Build a clean, PySide6-native domain and statistical engine in `src/rob_run/` with configurable `GameRuleConfig`, mandatory Uniform Prior baselines, Benjamini-Hochberg FDR correction, and synthetic fair-wheel `pytest` validation.

## 5. Disk & Virtual Environment Placement
- **Impact**: `C:` has `14.14 GB` free while `M:` has `139.90 GB` free, and the project folder is inside `OneDrive\Desktop`.
- **Architectural Benefit**: Configure `uv` virtual environments/caches outside OneDrive (or on `M:\`) and exclude runtime DBs/artifacts from OneDrive sync.
