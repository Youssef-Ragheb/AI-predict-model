"""M1: check mss capture against a local test window (never the game).

Shows a small window with four known colours, captures only that rectangle, compares the
pixels with the known colours and times the capture. No image is saved.
"""

from __future__ import annotations

import ctypes
import json
import time
import tkinter as tk

import mss
import numpy as np

COLOURS = {"#ff0000": (255, 0, 0), "#00a000": (0, 160, 0), "#101010": (16, 16, 16), "#ffffff": (255, 255, 255)}
SIZE = 60


def main(iterations: int = 300) -> dict[str, object]:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{SIZE * 4}x{SIZE}+40+40")
    for i, colour in enumerate(COLOURS):
        tk.Frame(root, bg=colour, width=SIZE, height=SIZE).place(x=i * SIZE, y=0)
    result: dict[str, object] = {"scale_percent": round(ctypes.windll.user32.GetDpiForSystem() / 96 * 100)}
    try:
        end = time.time() + 0.6
        while time.time() < end:
            root.update()
            time.sleep(0.02)
        region = {"left": root.winfo_rootx(), "top": root.winfo_rooty(), "width": SIZE * 4, "height": SIZE}
        with mss.MSS() as sct:
            result["monitors"] = len(sct.monitors) - 1
            times = []
            for _ in range(iterations):
                start = time.perf_counter()
                frame = np.asarray(sct.grab(region))
                times.append((time.perf_counter() - start) * 1000)
                root.update()
        seen = [tuple(int(v) for v in frame[SIZE // 2, i * SIZE + SIZE // 2, 2::-1]) for i in range(4)]
        result.update(
            status="OK" if seen == list(COLOURS.values()) else "COLOUR_MISMATCH",
            seen=seen,
            p50_ms=round(float(np.percentile(times, 50)), 2),
            p95_ms=round(float(np.percentile(times, 95)), 2),
        )
    except mss.ScreenShotError as exc:
        result.update(status="BLOCKED", error=str(exc))
    finally:
        root.destroy()
    return result


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
