"""Frame sources: image files, screen recordings and (behind its gate) the live screen."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np

IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".bmp")
VIDEO_TYPES = (".mp4", ".mkv", ".avi", ".mov", ".wmv")


def image_files(folder: Path) -> list[Path]:
    """Return the image files of a folder in name order."""
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_TYPES and p.is_file())


def recording_frames(path: Path, *, per_second: float = 5.0) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (seconds from the start, frame) of a recording, about `per_second` times a second."""
    video = cv2.VideoCapture(str(path))
    try:
        if not video.isOpened():
            raise ValueError(f"The recording cannot be opened: {path.name}")
        rate = video.get(cv2.CAP_PROP_FPS) or 30.0
        step = max(1, round(rate / per_second))
        index = 0
        while True:
            if not video.grab():
                break
            if index % step == 0:
                ok, frame = video.retrieve()
                if ok:
                    yield index / rate, frame
            index += 1
    finally:
        video.release()


class ScreenGrabber:
    """Reads one rectangle of the screen. Only `ObservationService.start_capture('live')` may lead here."""

    def __init__(self) -> None:
        import mss

        self._mss = mss.MSS()

    def monitor_size(self) -> tuple[int, int]:
        """Return the primary monitor's size in pixels."""
        monitor = self._mss.monitors[1]
        return int(monitor["width"]), int(monitor["height"])

    def grab(self, x: int, y: int, width: int, height: int) -> np.ndarray:
        """Return the pixels of a rectangle as a BGR image."""
        shot = self._mss.grab({"left": x, "top": y, "width": width, "height": height})
        return np.asarray(shot)[:, :, :3].copy()

    def close(self) -> None:
        """Release the screen handle."""
        self._mss.close()
