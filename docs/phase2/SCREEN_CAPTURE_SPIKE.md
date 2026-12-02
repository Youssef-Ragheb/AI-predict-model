# Phase 2 Step 1 — Screen Capture Spike (`mss`)

**Spike Script**: `prototypes/phase2/capture_spike.py`  
**Dependency**: `mss==10.2.0` (`numpy==2.5.5`)  
**OS**: Windows 10 Pro (64-bit), Python 3.13.9

---

## 1. Verification Status Breakdown

| Capability | Status | Evidence |
| :--- | :--- | :--- |
| **DPI Awareness (`per_monitor_v1`)** | **VERIFIED** | `ctypes.windll.shcore.SetProcessDpiAwareness(2)` succeeded. |
| **Monitor Enumeration** | **VERIFIED** | `mss.MSS().monitors` detected `1` primary monitor (`1920x1080`, `Generic PnP Monitor`). |
| **ROI Bounds Validation** | **VERIFIED** | `validate_capture_region` tested in `tests/test_phase2_spikes.py` (passes). |
| **Actual Screenshot Capture (`BitBlt`)** | **NOT VERIFIED / BLOCKED** | `sct.grab(roi)` raised `mss.exception.ScreenShotError: Windows graphics function failed: BitBlt: Access is denied.` (`WinError 5` in headless/non-interactive agent shell). |
| **Interactive Capture Latency** | **NOT MEASURED** | Blocked by `WinError 5`; no live screenshots were saved or timed. |

- **API Deprecation Note**: `mss.mss()` is deprecated in `mss==10.2.0` in favor of `mss.MSS()`.

## 2. Architectural & Safety Implications

1. **Interactive Desktop Requirement**: Live `mss` GDI capture requires an unlocked, interactive Windows desktop session. Successful live capture has **not** been demonstrated yet.
2. **Graceful Error Handling**: `MssCaptureBackend` must catch `mss.ScreenShotError` (e.g., locked workstation `Win+L` or UAC) and pause capture cleanly.
3. **Offline First**: Phase 2 must support offline screenshot/folder import as a primary input path alongside optional live ROI capture.

## 3. Runnable Command (Run in Interactive Windows 10 Session)

```powershell
$env:PYTHONPATH = "src"
M:\venvs\rob-run-intelligence\Scripts\python.exe prototypes\phase2\capture_spike.py
```
