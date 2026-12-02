# Package approval request (2026-12-03)

**For**: Product Owner. **Status**: **approved in full on 2026-12-03** and carried out (D-28): packages 1-4 and 6 are in `pyproject.toml` and `uv.lock`, package 5 (`opencv-python`) is removed. The text below is the request as it was made.

Everything that can be built without new packages is built and tested (M0-M3, M6, M7, and the package-free parts of M5a and M8). The remaining work needs the packages below. All are free and open source, run offline, and resolve as Windows wheels for Python 3.13 (checked with a dry run on 2026-12-03; nothing was installed).

## 1. What I am asking for

| # | Package (version resolved) | Licence | Why it is needed | Milestone | Shipped in the app |
| :-- | :--- | :--- | :--- | :--- | :--- |
| 1 | `PySide6-Essentials` 6.12.1 (brings `shiboken6`) | LGPLv3 | The desktop interface. The smaller "Essentials" package is asked for instead of full `PySide6`, which also brings a web browser engine we do not use. | M4, M8 | Yes |
| 2 | `pyqtgraph` 0.14.0 | MIT | Charts (frequencies, calibration, backtests, drift). | M4, M8 | Yes |
| 3 | `mss` 10.2.0 | MIT | Reads pixels of a screen region. Already in the environment from the Phase 2 spike; the request is to make it an official dependency. Used only on a local test window until you confirm capture permission. | M5a (test window), M5b | Yes |
| 4 | `rapidocr` 3.10.0 with `onnxruntime` 1.32.0 and `opencv-python-headless` 5.1.0.95 | Apache-2.0, MIT, Apache-2.0 | Reads the number on the badge. Already in the environment from the spike. Bring their own dependencies: `pillow`, `pyclipper`, `pyyaml`, `shapely`, `omegaconf`, `colorlog`, `requests`, `six`, `tqdm`, `protobuf`, `flatbuffers`. | M5a | Yes |
| 5 | Remove `opencv-python` from the environment | - | It conflicts with `opencv-python-headless` (both write the same files). Only the headless one is needed. | M5a | - |
| 6 | `pyinstaller` 6.22.3 (brings `altgraph`, `pefile`, `pywin32-ctypes`, `pyinstaller-hooks-contrib`, `setuptools`) | GPLv2 with an exception that allows distributing the built app | Builds the Windows folder you can run without Python. Development tool only. | M9 | No |

## 2. What I am not asking for

| Planned package | Why it is no longer needed |
| :--- | :--- |
| `scikit-learn`, `joblib` | The logistic model is fitted with SciPy, which is already a dependency (D-20). |
| `psutil` | Windows calls through Python's built-in `ctypes` are enough. |
| `pytest-qt` | Interface tests will use the test tools that come with PySide6. |

## 3. Things you should know before deciding

- **Size**: the OCR packages are the heaviest part: OpenCV 127 MB, ONNX Runtime 49 MB and RapidOCR with its three model files 32 MB as installed here. The Qt package is not installed yet, so its size is not measured; expect the packaged app to be several hundred MB.
- **Offline**: `rapidocr` lists `requests` as a dependency (it can download models). In the spike runs it loaded all three model files from its own folder. I will add a test that OCR works with the network blocked; if it does not, I will stop and tell you.
- **Licences**: the licences above are as recorded in `THIRD_PARTY.md` and the plan. Before release (M9) every shipped package's licence is read from its installed files into `THIRD_PARTY_NOTICES.md`. PySide6 is LGPLv3, which the one-folder build respects because the Qt libraries stay replaceable. The OpenCV wheel includes FFmpeg (LGPL).
- **No effect on the safety rules**: approving `mss` does not enable live capture. That stays off in the code (`LIVE_CAPTURE_AVAILABLE = False`) and in the database until you confirm permission. Approving `rapidocr` does not enable unattended reading: every reading needs your confirmation until 300 unseen real images show zero false accepts.

## 4. What happens after your answer

| Your answer | What I do |
| :--- | :--- |
| Approve all | Add 1-4 to `pyproject.toml`, 6 to the dev group, remove 5, refresh `uv.lock`, then build M4, the rest of M5a, M8 and M9. |
| Approve only 1 and 2 | Build the full manual application (M4, M8): manual entry, CSV import, statistics, predictions, backtests, learning, backup. No screenshot reading. |
| Reject 6 | Everything is built, but the result runs only from source with Python installed, not as a packaged app. |
| Reject all | The project stops at the tested backend; there is no interface. |

Commands that would be run after "approve all" (shown for transparency):

```powershell
uv add --python 3.13 PySide6-Essentials pyqtgraph mss rapidocr onnxruntime opencv-python-headless
uv add --dev pyinstaller
uv pip uninstall --python M:\venvs\rob-run-intelligence\Scripts\python.exe opencv-python
uv sync
```
