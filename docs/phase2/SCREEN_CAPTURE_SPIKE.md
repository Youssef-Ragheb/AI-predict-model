# Phase 2 Step 1 — Screen Capture Spike (`mss`)

**Spike Script**: `prototypes/phase2/capture_spike.py`  
**Dependency**: `mss==10.2.0` (`numpy==2.5.5`)  
**OS**: Windows 10 Pro (64-bit), Python 3.13.9

---

## 1. Observed Behavior & Results

- **DPI Awareness**: `ctypes.windll.shcore.SetProcessDpiAwareness(2)` (`per_monitor_v1`) succeeded.
- **Monitor Enumeration**: `mss.MSS().monitors` detected `1` primary monitor (`1920x1080`, `Generic PnP Monitor`).
- **Capture Execution in Non-Interactive Shell**:
  - `sct.grab(roi)` raised `mss.exception.ScreenShotError: Windows graphics function failed: BitBlt: Access is denied.`
  - **Root Cause**: Windows GDI `BitBlt` cannot read the desktop framebuffer from a non-interactive / locked / background-agent session (`WinError 5`).
- **API Deprecation Note**: `mss.mss()` is deprecated in `mss==10.2.0` in favor of `mss.MSS()`.

## 2. Architectural & Safety Implications

1. **Interactive Desktop Requirement**: Live `mss` capture works only when launched inside an unlocked, interactive Windows desktop session (which the PySide6 desktop app will have when started by the user).
2. **Graceful Error Handling**: `MssCaptureBackend` must catch `mss.ScreenShotError` (e.g., if the user locks their workstation `Win+L` or enters UAC) and pause capture cleanly rather than crashing.
3. **Offline First**: Because live capture depends on interactive session state and game-specific capture rules, Phase 2 must support **offline screenshot / folder import** as a first-class input path alongside live ROI capture.
4. **Latency Benchmark Pending Interactive Run**: Because `BitBlt` was blocked in the headless shell, actual millisecond capture latency must be verified by running `capture_spike.py` in the user's interactive Windows session.

## 3. Runnable Command

```powershell
$env:PYTHONPATH = "src"
M:\venvs\rob-run-intelligence\Scripts\python.exe prototypes\phase2\capture_spike.py
```
