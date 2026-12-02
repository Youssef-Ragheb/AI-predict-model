# Dependency Shortlist — ROB RUN Intelligence

**Budget**: $0.00 (100% Free & Open Source)  
**Target OS**: Windows 10 Pro (64-bit)  
**Target Python**: Python 3.13 (verified `3.13.9` / `3.13.2` installed)

---

## 1. Recommended Core Stack (Ranked by Functional Area)

| Functional Area | Recommended Package | Verified PyPI Version | License | Alternative(s) | Why Recommended |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Desktop UI** | `PySide6` | `6.12.1` | `LGPLv3` | `PyQt6` (GPL/Commercial) | Official Qt6 bindings, LGPL-friendly, mature `QThreadPool` for non-blocking capture/OCR/ML. |
| **Charting / Plots** | `pyqtgraph` | `0.14.0` | `MIT` | `matplotlib` (`QtAgg`) | Native Qt graphics, high-FPS updates for distributions, calibration curves, and rolling metrics. |
| **Screen Capture** | `mss` | `10.2.0` | `MIT` | `dxcam` (`0.3.0`, MIT) | Pure Python (`ctypes` GDI), zero native conflicts, reliable on hybrid Intel+NVIDIA laptops. |
| **Image Preprocessing** | `opencv-python` | `5.1.0.95` | `Apache-2.0` | `Pillow` (`12.1.1`) | ROI cropping, frame-diff change detection, CLAHE contrast enhancement, upscaling. |
| **OCR Engine** | `rapidocr` + `onnxruntime` | `3.10.0` + `1.32.0` | `Apache-2.0` + `MIT` | `easyocr` (rejected), `pytesseract` (rejected) | CPU-fast ONNX inference, ~100–200 MB footprint, Python 3.13 support, Apache-2.0 weights. |
| **Database & ORM** | `SQLAlchemy` + stdlib `sqlite3` | `2.1.9` + stdlib | `MIT` + Public Domain | `psycopg` + `PostgreSQL 16.12` (optional) | Zero-config ACID persistence (`WAL` mode); dialect-agnostic ORM allows future PostgreSQL switch. |
| **Schema Migrations** | `alembic` | `1.20.1` | `MIT` | Manual SQL scripts | Safe, versioned schema upgrades preserving historical spin & prediction records. |
| **Config & Domain Validation** | `pydantic` | `2.14.4` | `MIT` | `dataclasses` | Strict validation for roulette rules, wheel pocket orders, sector definitions, and ROI configs. |
| **Numerical & Data** | `numpy`, `pandas` | `2.5.5`, `3.1.2` | `BSD-3-Clause` | `polars` | Industry standard for vectorized probability distributions and sequential feature tables. |
| **Statistics** | `scipy` (+ optional `statsmodels`) | `1.18.1` (`0.15.0`) | `BSD-3-Clause` | Custom math | Exact binomial, chi-square, runs/independence tests, Wilson CIs, and entropy. |
| **ML & Calibration** | `scikit-learn` + `joblib` | `1.9.1` + `1.6.0` | `BSD-3-Clause` | `river` (`0.27.0`, BSD-3) | Regularized classifiers, `CalibratedClassifierCV`, log-loss/Brier scoring, deterministic persistence. |
| **Testing** | `pytest` | `9.2.0` | `MIT` | `unittest` | Clean fixtures for leakage guards, synthetic fair-RNG null tests, and DB migrations. |
| **Windows Packaging (Later)** | `pyinstaller` | `6.22.3` | `GPLv2` w/ bootloader exception | `nuitka` (`AGPLv3`) | Standard free Windows `.exe` bundler without AGPL obligations. |

---

## 2. Rejected Candidates & Reasons

| Candidate | Reason for Rejection |
| :--- | :--- |
| `alfetunes/RouletteStatisticalAnalyzer` | **No LICENSE file** (all rights reserved) and HTML/JS web app, not Python. |
| `lovettchris/wincam` | Pulls `opencv-contrib-python` (conflicts with `opencv-python`) + bundles LGPL FFmpeg; `mss` is simpler and cleaner. |
| `PaddlePaddle/PaddleOCR` | Requires full `paddlepaddle` framework (heavy disk/RAM footprint); `RapidOCR` runs the same models via `onnxruntime`. |
| `rapidocr-onnxruntime` (`1.4.4`) | Legacy package capped at `requires_python < 3.13`; superseded by `rapidocr` (`3.10.0`). |
| `easyocr` (`1.7.2`) | Pulls multi-GB `torch` dependency; unnecessary disk cost on `C:` (`14.14 GB` free) for 1–2 digit OCR. |
| `pytesseract` (`0.3.13`) | Requires external Tesseract C++ binary (not installed) and weaker on stylized game UI badges. |
| `PostgreSQL 16.12` *(as default)* | Already installed locally, but unnecessary server/credential/service complexity for a single-user desktop app. Supported as optional backend via SQLAlchemy. |
| `nuitka` (`4.4.1`) | Licensed under `AGPLv3` (copyleft implications vs. PyInstaller's permissive distribution exception). |

---

## 3. Licensing Summary

- **Total Cost**: **$0.00**.
- **No Copyleft Traps**: All core runtime dependencies use permissive licenses (`MIT`, `BSD-3-Clause`, `Apache-2.0`, `Public Domain`) or `LGPLv3` (`PySide6`, dynamically linked).
- **Attribution**: Include `LICENSE` / `NOTICE` attributions for Apache-2.0 (`RapidOCR`, `OpenCV`) and LGPLv3 (`PySide6`) when distributing builds.
