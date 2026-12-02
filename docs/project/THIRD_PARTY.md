# Third-Party Dependencies & Open-Source Reuse — ROB RUN Intelligence

For full repository audits and license files, see `THIRD_PARTY_NOTICES.md` and `docs/research/`.

---

## 1. Selectively Reused / Adapted Source Code (Not Installed as Package)

`Theoneee001/Roulette-Analytics-Lab` (`https://github.com/Theoneee001/Roulette-Analytics-Lab`, commit `288497a426f43fa4d114d55c9350be481e287c73`, MIT License, `Copyright (c) 2026 Jialiang Gong`) was **not** installed as a dependency (it pins Python `<3.13` and Streamlit). Only selected modules are adapted:

| Source File | Target / Phase | Status |
| :--- | :--- | :--- |
| `src/roulette_lab/wheels.py` | `src/rob_run/domain/wheels.py` (Phase 1) | **Adapted** (extended with clockwise order, sectors, `0`/`00` parity). |
| `src/roulette_lab/statistics.py` | `src/rob_run/stats/bias.py` (Phase 3) | **Adapted** (chi-square, Monte Carlo p-value, max-count test, Dirichlet posterior, spin simulator). |
| `src/roulette_lab/sequential.py` | Phase 5 | **Not used** (D-22: drift detection is our own code). |

## 2. Installed Dependencies (Zero-Cost, Windows 10 + Python 3.13 Verified)

- **Phase 1 + Phase 3 (Declared in `pyproject.toml` & `uv.lock`)**:
  - `SQLAlchemy==2.1.9` (MIT), `alembic==1.20.1` (MIT), `pydantic==2.14.4` (MIT), `numpy==2.5.5` (BSD-3-Clause), `scipy==1.18.1` (BSD-3-Clause), `statsmodels==0.15.0` (BSD-3-Clause), `pandas==3.1.2` (BSD-3-Clause, pulled by `statsmodels`), `pytest==9.2.0` (MIT).
- **Phase 2 Spikes (Installed in `M:\venvs\rob-run-intelligence` via `uv pip install`; NOT yet in `pyproject.toml`)**:
  - `mss==10.2.0` (MIT), `rapidocr==3.10.0` (Apache-2.0 for code and all default ONNX models per `MODEL_LICENSES.md`), `onnxruntime==1.32.0` (MIT), `opencv-python-headless==5.1.0.95` (Apache-2.0).
- **Planned Phases 3–7**: `scipy`, `statsmodels`, `scikit-learn`, `pandas`, `joblib`, `PySide6` (LGPLv3), `pyqtgraph` (MIT), `pyinstaller` (GPLv2 w/ distribution exception).

## 3. Explicitly Rejected Repositories

- `alfetunes/RouletteStatisticalAnalyzer`: **No `LICENSE` file** (all rights reserved) + JS web app.
- `lovettchris/wincam`: `opencv-contrib-python` conflict + LGPL FFmpeg bundling.
- `PaddlePaddle/PaddleOCR`: Heavy `paddlepaddle` framework (superseded by `RapidOCR`).
