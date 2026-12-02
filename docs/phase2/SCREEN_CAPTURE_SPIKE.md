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
| **Actual Screenshot Capture (`BitBlt`), headless shell, before M1** | **BLOCKED there; see section 4** | `sct.grab(roi)` raised `mss.exception.ScreenShotError: Windows graphics function failed: BitBlt: Access is denied.` (`WinError 5` in headless/non-interactive agent shell). |
| **Interactive Capture Latency, before M1** | **Not measured there; see section 4** | Blocked by `WinError 5`; no live screenshots were saved or timed. |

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

## 4. M1 result (2026-12-02): capture verified on a local test window

`python prototypes/phase2/capture_window_test.py` shows a small colour window, captures only that rectangle and saves nothing. The game was never captured.

| Run (300 captures each, 100% scale, one 1920x1080 monitor) | Pixels correct | p50 | p95 |
| :--- | :--- | --: | --: |
| 1 | yes | 6.90 ms | 11.89 ms |
| 2 | not printed | 6.84 ms | 8.62 ms |
| 3 | not printed | 6.80 ms | 8.56 ms |
| 4 | not printed | 6.86 ms | 7.74 ms |

All runs are inside the 15 ms p95 target. **Not measured**: 125% and 150% scale (the user must switch Windows scaling), more than one monitor.
