# GitHub Repository Audit — ROB RUN Intelligence

**Audit Date**: 2026-12-02  
**Target Environment**: Windows 10 Pro (64-bit), Python 3.13 (3.13.9 / 3.13.2 verified), $0 budget, external read-only observation only.

---

## Summary Matrix

| Repository | Latest Release / Push | License (Verified) | Commercial Use | Python 3.13 + Win10 | GPU Required? | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `RapidAI/RapidOCR` | `v3.10.0` (2026-10-08) / pushed 2026-12-01 | `Apache-2.0` (code + `MODEL_LICENSES.md`) | Yes | Yes (`>=3.8,<4`) | No (CPU via ONNX Runtime) | **ADOPT (Primary OCR)** |
| `BoboTiG/python-mss` *(alt)* | `v10.2.0` (2026-04-23) / pushed 2026-12-01 | `MIT` | Yes | Yes (`>=3.9`) | No | **ADOPT (Primary Capture)** |
| `ra1nty/DXcam` | `v0.3.0` (2026-03-12) / pushed 2026-09-23 | `MIT` | Yes | Yes (`3.10–3.14`) | No (uses DXGI/WinRT) | **OPTIONAL FALLBACK** |
| `Theoneee001/Roulette-Analytics-Lab` | No release / pushed 2026-09-20 | `MIT` (code) / author copyright (prose) | Yes (code) | Pinned `>=3.12,<3.13` | No | **REFERENCE ONLY** |
| `lovettchris/wincam` | `v1.0.11` (2025-03-05) / pushed 2026-08-18 | `MIT` + bundled FFmpeg `LGPLv2.1` | Yes (with LGPL notice) | Yes (`>=3.10`) | No (D3D11 Capture) | **REJECT** |
| `PaddlePaddle/PaddleOCR` | `v3.7.0` (2026-06-11) / pushed 2026-09-16 | `Apache-2.0` | Yes | Yes (`>=3.8`) | Optional (heavy PaddlePaddle) | **REJECT (Overkill/Heavy)** |
| `alfetunes/RouletteStatisticalAnalyzer` | No release / pushed 2026-09-13 | **NONE FOUND** (All rights reserved) | **No** | N/A (HTML/JS web app) | No | **REJECT (No License + Wrong Stack)** |

---

## Detailed Repository Audits

### 1. `ra1nty/DXcam`
- **URL**: https://github.com/ra1nty/DXcam
- **Functionality**: High-performance Windows screen capture library using the DXGI Desktop Duplication API, with an optional `winrt` (`Windows.Graphics.Capture`) backend in `v0.3.0`.
- **Maintenance & Freshness**: Actively maintained (`801` stars, `14` open issues). Latest release `v0.3.0` (2026-03-12); last push `2026-09-23`.
- **License**: `MIT` (verified in `LICENSE` and `pyproject.toml`). Commercial use permitted.
- **Platform & Python Compatibility**: Windows 10/11 only; explicitly supports Python `3.10`–`3.14` with `cp313-win_amd64` wheels.
- **CPU/GPU & Footprint**: Lightweight (`comtypes`, `numpy`; optional `opencv-python`, `winrt-*`). Does not require CUDA, though DXGI Desktop Duplication interacts with GPU display adapters.
- **Tests & Docs**: Includes `tests/`, `benchmarks/`, `examples/`, and `README.md`.
- **Known Limitations**: Desktop Duplication API can encounter adapter-selection quirks on hybrid Intel+NVIDIA laptops (like our i7-11800H + RTX 3060) and may throw/stall across fullscreen transitions or protected surfaces. Overkill for 1–5 FPS ROI polling.
- **Integration Mode**: **Optional fallback dependency** behind our `CaptureBackend` protocol if `mss` ever hits a capture edge case.
- **Security / Supply Chain**: Low dependency surface (`comtypes`, `numpy`), MIT, active CI (`cibuildwheel`).

### 2. `Theoneee001/Roulette-Analytics-Lab`
- **URL**: https://github.com/Theoneee001/Roulette-Analytics-Lab
- **Functionality**: Complete Streamlit research application (`app.py`, `src/roulette_lab/`) for roulette probability, selection-aware bias testing, sequential simulation, and bankroll risk analysis.
- **Maintenance & Freshness**: Small single-author project (`1` star, `0` open issues), pushed `2026-09-20`, no tagged releases.
- **License**: `MIT` for Python source (`src/`) as verified in `LICENSE`, while authored narrative/reports remain copyrighted by Jialiang Gong.
- **Platform & Python Compatibility**: Pure Python; `pyproject.toml` pins `requires-python = ">=3.12,<3.13"` (would block direct install on our Python 3.13 without overriding).
- **CPU/GPU & Footprint**: CPU-only, but pulls in `streamlit`, `plotly`, `matplotlib`, `reportlab`, `pypdf`, `ipykernel`—unrelated to a PySide6 desktop app.
- **Tests & Docs**: Has `tests/`, `docs/`, and task reports.
- **Known Limitations**: Web/Streamlit architecture, no OCR or screen capture, no SQLite/SQLAlchemy persistence, no walk-forward ML calibration/drift framework.
- **Integration Mode**: **Reference only** (e.g., inspecting how `wheels.py`, `statistics.py`, and `sequential.py` structure wheel pocket layouts and bias tests). Do not install as a dependency.
- **Security / Supply Chain**: Low-star personal repo with no releases; safer to treat as educational reference.

### 3. `alfetunes/RouletteStatisticalAnalyzer`
- **URL**: https://github.com/alfetunes/RouletteStatisticalAnalyzer
- **Functionality**: 100% client-side HTML/CSS/JavaScript web application (`index.html`, `js/`, `package.json`) for roulette simulation and descriptive statistics.
- **Maintenance & Freshness**: `1` star, pushed `2026-09-13`, no releases.
- **License**: **No `LICENSE` file exists** (`LicenseFile: NONE FOUND`). Under copyright law, all rights are reserved by default.
- **Platform & Python Compatibility**: Not Python (browser JS).
- **Integration Mode**: **Reject completely** — no license permits reuse, and wrong technology stack.

### 4. `lovettchris/wincam`
- **URL**: https://github.com/lovettchris/wincam
- **Functionality**: Windows 10+ (x64) screen capture library using `Direct3D11CaptureFramePool` (Windows Graphics Capture API).
- **Maintenance & Freshness**: `47` stars, `7` open issues, latest release `v1.0.11` (2025-03-05), last push `2026-08-18`.
- **License**: `MIT`, **with notice in `LICENSE`**: *"This software uses libraries from the FFmpeg project under the LGPLv2.1."*
- **Platform & Python Compatibility**: Windows 10/11 x64, `requires-python >=3.10`.
- **Known Limitations / Conflicts**: Hard-depends on `opencv-contrib-python` (which conflicts in the same environment with `opencv-python` if both are installed) and `pywin32`, plus bundles native C++/FFmpeg binaries.
- **Integration Mode**: **Reject** — `mss` is far simpler, pure-Python, and has zero OpenCV package conflicts; `DXcam` is cleaner if D3D11/WinRT capture is ever needed.

### 5. `PaddlePaddle/PaddleOCR`
- **URL**: https://github.com/PaddlePaddle/PaddleOCR
- **Functionality**: Full-featured multilingual OCR & document-parsing toolkit (PDFs, layout analysis, tables, MCP server, LLM bridges).
- **Maintenance & Freshness**: Very active (`93,626` stars, `303` open issues), `v3.7.0` (2026-06-11).
- **License**: `Apache-2.0`. Commercial use permitted.
- **Platform & Python Compatibility**: Windows 10, `requires-python >=3.8` (supports 3.13).
- **CPU/GPU & Footprint**: Requires `paddlepaddle` (`3.3.1`), a heavy deep-learning framework with large disk footprint—ill-suited for our `C:` drive (`14.14 GB` free) when we only need to read 1–2 digit roulette numbers from a cropped ROI.
- **Integration Mode**: **Reject as runtime dependency**; `RapidOCR` runs the same underlying PP-OCR models via lightweight `onnxruntime`.

### 6. `RapidAI/RapidOCR`
- **URL**: https://github.com/RapidAI/RapidOCR
- **Functionality**: Multi-backend OCR inference toolkit running PaddleOCR models via `ONNX Runtime` (default), OpenVINO, or PyTorch.
- **Maintenance & Freshness**: Highly active (`8,694` stars, `35` open issues), `v3.10.0` (2026-10-08), last push `2026-12-01`.
- **License**: `Apache-2.0` for both code (`LICENSE`) and all registered default model weights (`python/MODEL_LICENSES.md` explicitly confirms every model in `default_models.yaml` is `Apache-2.0`).
- **Platform & Python Compatibility**: Windows 10, `requires-python >=3.8,<4` (explicitly supports Python 3.13). *Note: Use package `rapidocr` (`3.10.0`), NOT legacy `rapidocr-onnxruntime` (`1.4.4`, capped `<3.13`).*
- **CPU/GPU & Footprint**: Runs fast on CPU via `onnxruntime` (`1.32.0`), ~100–200 MB total footprint—ideal for our hardware and disk budget.
- **Tests & Docs**: Dedicated `python/tests/`, `demo.py`, and official documentation (`rapidai.github.io/RapidOCRDocs`).
- **Known Limitations**: Small isolated digits (like `0`, `00`, `7`) on low-contrast or stylized roulette badges may need OpenCV upscaling/padding and strict post-OCR domain validation.
- **Integration Mode**: **Adopt as primary OCR engine** behind an `OcrEngine` interface.

### 7. Key Alternative Discovered: `BoboTiG/python-mss`
- **URL**: https://github.com/BoboTiG/python-mss
- **Functionality**: Ultra-fast, pure-Python cross-platform screen capture using Windows GDI (`BitBlt`) via `ctypes`.
- **Maintenance & Freshness**: `1,294` stars, `v10.2.0` (2026-04-23), last push `2026-12-01`.
- **License**: `MIT`.
- **Platform & Python Compatibility**: Windows 10, `requires-python >=3.9`, `py3-none-any`.
- **Why Better**: Zero C++ build dependencies, zero OpenCV conflicts, works reliably on hybrid Intel+NVIDIA laptops, ideal for 1–5 FPS ROI polling. **Adopt as primary capture backend.**
