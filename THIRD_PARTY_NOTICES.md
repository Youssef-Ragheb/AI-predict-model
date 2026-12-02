# Third-Party Notices

This project adapts selected MIT-licensed source code from the following open-source project:

## Roulette-Analytics-Lab
- **Repository**: https://github.com/Theoneee001/Roulette-Analytics-Lab
- **Commit**: `288497a426f43fa4d114d55c9350be481e287c73`
- **Adapted Files**:
  - `src/roulette_lab/wheels.py` -> `src/rob_run/domain/wheels.py`
  - `src/roulette_lab/statistics.py` -> `src/rob_run/stats/bias.py`
- **License**: MIT License

```text
MIT License

Copyright (c) 2026 Jialiang Gong

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

# Components bundled in the packaged Windows program

The folder `RobRunIntelligence\_internal` contains the following open-source components,
unmodified. The full licence text of each is in its `*.dist-info` folder inside `_internal`
(file `LICENSE`, `licenses\…` or `METADATA`). Versions are those in `uv.lock`.

| Component | Version | Licence |
| :--- | :--- | :--- |
| Python (CPython runtime) | 3.13.9 | PSF-2.0 |
| PySide6-Essentials, shiboken6 (Qt 6) | 6.12.1 | LGPL-3.0-only (see note 1) |
| pyqtgraph | 0.14.0 | MIT |
| numpy | 2.5.5 | BSD-3-Clause and others listed in its licence file |
| scipy | 1.18.1 | BSD-3-Clause |
| statsmodels | 0.15.0 | BSD-3-Clause |
| pandas | 3.1.2 | BSD-3-Clause |
| patsy | 1.0.3 | BSD-2-Clause |
| formulaic, interface_meta, narwhals | 1.2.2, 2.0.1, 2.30.0 | MIT |
| SQLAlchemy | 2.1.9 | MIT |
| alembic, Mako | 1.20.1, 1.4.3 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| pydantic, pydantic_core, annotated-types, typing-inspection | 2.14.4, 2.50.5, 0.8.0, 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| mss | 10.2.0 | MIT |
| rapidocr (code and the bundled PP-OCR ONNX models) | 3.10.0 | Apache-2.0 |
| onnxruntime | 1.32.0 | MIT |
| flatbuffers | 25.12.19 | Apache-2.0 |
| protobuf | 7.36.2 | BSD-3-Clause |
| opencv-python-headless (OpenCV) | 5.1.0.95 | Apache-2.0 |
| pillow | 13.0.0 | MIT-CMU |
| shapely | 2.2.0 | BSD-3-Clause |
| pyclipper | 1.4.0 | MIT |
| omegaconf | 2.4.0 | BSD-3-Clause |
| PyYAML, colorlog, six | 6.0.4, 6.12.0, 1.17.0 | MIT |
| tqdm | 4.70.1 | MPL-2.0 and MIT |
| requests | 2.34.2 | Apache-2.0 |
| urllib3, charset-normalizer | 2.8.0, 3.5.3 | MIT |
| idna | 3.20 | BSD-3-Clause |
| certifi | 2026.11.20 | MPL-2.0 |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| tzdata | 2026.6 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 or BSD-2-Clause |
| wrapt | 2.5.2 | BSD-2-Clause |
| PyInstaller bootloader | 6.22.3 | GPL-2.0-or-later with the bootloader exception, which permits distributing the built program under any licence |

Notes

1. Qt and PySide6 are used under the LGPL-3.0. They are shipped as separate, unmodified
   library files in `_internal\PySide6` and `_internal\shiboken6`, so you may replace them with
   your own builds of the same version. Their source code is available from
   https://download.qt.io/official_releases/QtForPython/ and https://code.qt.io/.
2. `requests`, `urllib3`, `certifi`, `idna`, `charset-normalizer` and `tqdm` are present only
   because `rapidocr` imports them. This program makes no network connection: the OCR models are
   shipped in the folder and are never downloaded (covered by an automated test that blocks the
   network).
3. Licences in this table are taken from each package's own metadata as installed on
   2026-12-03.
