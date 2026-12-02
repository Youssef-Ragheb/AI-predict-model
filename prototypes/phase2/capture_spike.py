"""Phase 2 Step 1 Spike: Windows 10 DPI-aware ROI screen capture using mss."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import json
from pathlib import Path
import tempfile
import time

import mss
import mss.tools
import numpy as np


@dataclass(frozen=True, slots=True)
class CaptureRegion:
    """Validated screen capture bounding box."""

    left: int
    top: int
    width: int
    height: int

    def to_mss_dict(self) -> dict[str, int]:
        return {"left": self.left, "top": self.top, "width": self.width, "height": self.height}


def validate_capture_region(
    left: int,
    top: int,
    width: int,
    height: int,
    monitor_bounds: dict[str, int] | None = None,
) -> CaptureRegion:
    """Validate ROI coordinates and optional monitor containment."""
    if width <= 0 or height <= 0:
        raise ValueError("Capture region width and height must be positive.")
    if monitor_bounds is not None:
        m_left = monitor_bounds["left"]
        m_top = monitor_bounds["top"]
        m_right = m_left + monitor_bounds["width"]
        m_bottom = m_top + monitor_bounds["height"]
        if left < m_left or top < m_top or (left + width) > m_right or (top + height) > m_bottom:
            raise ValueError("Capture region exceeds monitor bounds.")
    return CaptureRegion(left=left, top=top, width=width, height=height)


def _enable_per_monitor_dpi_awareness() -> str:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return "per_monitor_v1"
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
            return "system_aware"
        except Exception:
            return "unaware"


def run_capture_spike(
    left: int = 100,
    top: int = 100,
    width: int = 200,
    height: int = 200,
    iterations: int = 50,
) -> dict[str, object]:
    dpi_mode = _enable_per_monitor_dpi_awareness()
    out_dir = Path(tempfile.gettempdir()) / "rob_run_capture_spike"
    out_dir.mkdir(parents=True, exist_ok=True)

    latencies_ms: list[float] = []

    try:
        with mss.MSS() as sct:
            monitors = sct.monitors
            primary = monitors[1] if len(monitors) > 1 else monitors[0]
            region = validate_capture_region(left, top, width, height, primary)
            roi = region.to_mss_dict()

            _ = sct.grab(roi)
            last_shot = None
            for idx in range(iterations):
                t0 = time.perf_counter()
                shot = sct.grab(roi)
                arr = np.asarray(shot)
                t1 = time.perf_counter()
                latencies_ms.append((t1 - t0) * 1000.0)
                if idx in (0, iterations - 1):
                    mss.tools.to_png(shot.rgb, shot.size, output=str(out_dir / f"roi_sample_{idx}.png"))
                last_shot = arr
    except mss.ScreenShotError as exc:
        return {
            "dpi_mode": dpi_mode,
            "monitors_detected": len(monitors) - 1 if "monitors" in locals() else None,
            "primary_monitor": monitors[1] if "monitors" in locals() and len(monitors) > 1 else None,
            "roi": {"left": left, "top": top, "width": width, "height": height},
            "status": "BLOCKED_NON_INTERACTIVE_SESSION",
            "error": str(exc),
        }

    arr_lat = np.asarray(latencies_ms, dtype=float)
    return {
        "dpi_mode": dpi_mode,
        "monitors_detected": len(monitors) - 1,
        "primary_monitor": primary,
        "roi": roi,
        "captured_shape": list(last_shot.shape) if last_shot is not None else None,
        "iterations": iterations,
        "latency_ms": {
            "mean": round(float(arr_lat.mean()), 3),
            "p50": round(float(np.percentile(arr_lat, 50)), 3),
            "p95": round(float(np.percentile(arr_lat, 95)), 3),
            "p99": round(float(np.percentile(arr_lat, 99)), 3),
        },
        "sample_output_dir": str(out_dir),
    }


if __name__ == "__main__":
    print(json.dumps(run_capture_spike(), indent=2))
