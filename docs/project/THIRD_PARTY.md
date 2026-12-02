# Third-Party Dependencies & Open-Source Reuse — ROB RUN Intelligence

For full repository audits and license files, see `THIRD_PARTY_NOTICES.md` and `docs/research/`.

---

## 1. Selectively Reused / Adapted Source Code

| Source Repository | Commit | File | License | Status |
| :--- | :--- | :--- | :--- | :--- |
| `Theoneee001/Roulette-Analytics-Lab` | `288497a426f43fa4d114d55c9350be481e287c73` | `src/roulette_lab/wheels.py` -> `src/rob_run/domain/wheels.py` | MIT (`Copyright (c) 2026 Jialiang Gong`) | **Adapted in Phase 1** (extended with clockwise order, sectors, `0`/`00` parity). |
| `Theoneee001/Roulette-Analytics-Lab` | `288497a426f43fa4d114d55c9350be481e287c73` | `src/roulette_lab/statistics.py` | MIT | **Deferred to Phase 3**. |
| `Theoneee001/Roulette-Analytics-Lab` | `288497a426f43fa4d114d55c9350be481e287c73` | `src/roulette_lab/sequential.py` | MIT | **Deferred to Phase 5**. |

## 2. Installed Dependencies (Zero-Cost, Windows 10 + Python 3.13 Verified)

- **Phase 1 (`pyproject.toml` / `uv.lock`)**:
  - `SQLAlchemy==2.1.9` (MIT), `alembic==1.20.1` (MIT), `pydantic==2.14.4` (MIT), `numpy==2.5.5` (BSD-3-Clause), `pytest==9.2.0` (MIT).
- **Phase 2 Spikes (installed in `M:\venvs\rob-run-intelligence`)**:
  - `mss==10.2.0` (MIT), `rapidocr==3.10.0` (Apache-2.0 for code and all default ONNX models per `MODEL_LICENSES.md`), `onnxruntime==1.32.0` (MIT), `opencv-python-headless==5.1.0.95` (Apache-2.0).
- **Planned Phases 3–7**: `scipy`, `statsmodels`, `scikit-learn`, `pandas`, `joblib`, `PySide6` (LGPLv3), `pyqtgraph` (MIT), `pyinstaller` (GPLv2 w/ distribution exception).

## 3. Explicitly Rejected Repositories

- `alfetunes/RouletteStatisticalAnalyzer`: **No `LICENSE` file** (all rights reserved) + JS web app.
- `lovettchris/wincam`: `opencv-contrib-python` conflict + LGPL FFmpeg bundling.
- `PaddlePaddle/PaddleOCR`: Heavy `paddlepaddle` framework (superseded by `RapidOCR`).
