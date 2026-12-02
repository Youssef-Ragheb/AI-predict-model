"""Badge reader: is a badge shown, which colour is it, and which number does it carry.

The positions and thresholds were chosen on four training crops only (decision D-14), so every
value is part of the ROI profile and can be changed on the ROI screen. Nothing here decides
whether a reading is accepted; that is `validation.acceptance`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import logging
import re
from typing import Any

import cv2
import numpy as np

from rob_run.validation.round_state import Reading

DIGITS = re.compile(r"[0-9]{1,2}")


@dataclass(frozen=True, slots=True)
class RoiProfile:
    """Where the badge is in a frame, and how to tell that one is shown."""

    x: int = 905
    y: int = 108
    width: int = 110
    height: int = 110
    frame_width: int = 1920
    frame_height: int = 1080
    # Digit box and colour patches as fractions of the badge rectangle.
    digit_box: tuple[float, float, float, float] = (0.227, 0.245, 0.773, 0.764)
    min_white: float = 0.03  # share of near-white pixels a number needs
    max_white: float = 0.60
    dark_value: int = 110  # a patch darker than this is a black badge

    def to_params(self) -> dict[str, Any]:
        """Return a JSON-safe description."""
        return {**asdict(self), "digit_box": list(self.digit_box)}

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> RoiProfile:
        """Rebuild a stored profile; unknown keys are ignored."""
        known = {k: v for k, v in params.items() if k in cls.__dataclass_fields__}
        if "digit_box" in known:
            known["digit_box"] = tuple(float(v) for v in known["digit_box"])
        profile = cls(**known)
        profile.check()
        return profile

    def check(self) -> None:
        """Raise ValueError if the rectangle cannot lie inside its frame."""
        if min(self.width, self.height) < 16:
            raise ValueError("The badge rectangle must be at least 16 pixels wide and high.")
        if self.x < 0 or self.y < 0 or self.x + self.width > self.frame_width or self.y + self.height > self.frame_height:
            raise ValueError("The badge rectangle lies outside the frame.")
        x0, y0, x1, y1 = self.digit_box
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("The digit box must lie inside the badge.")

    def crop(self, frame: np.ndarray) -> np.ndarray:
        """Cut the badge out of a frame of the profile's size."""
        if frame.shape[0] != self.frame_height or frame.shape[1] != self.frame_width:
            raise ValueError(
                f"The frame is {frame.shape[1]} x {frame.shape[0]}, the profile was made for "
                f"{self.frame_width} x {self.frame_height}."
            )
        return frame[self.y : self.y + self.height, self.x : self.x + self.width]


PATCHES = ((0.11, 0.18, 0.46, 0.54), (0.82, 0.89, 0.46, 0.54), (0.46, 0.54, 0.10, 0.17), (0.46, 0.54, 0.84, 0.91))


def colour_vote(badge: np.ndarray, profile: RoiProfile) -> str | None:
    """Return the badge's fill colour if at least three of four edge patches agree."""
    hsv = cv2.cvtColor(badge, cv2.COLOR_BGR2HSV)
    h, w = hsv.shape[:2]
    votes: dict[str, int] = {}
    for x0, x1, y0, y1 in PATCHES:
        patch = hsv[int(h * y0) : max(int(h * y1), int(h * y0) + 1), int(w * x0) : max(int(w * x1), int(w * x0) + 1)]
        hue, saturation, value = np.median(patch.reshape(-1, 3), axis=0)
        if value < profile.dark_value:
            colour = "black"
        elif saturation > 100 and value > 120 and (hue <= 10 or hue >= 170):
            colour = "red"
        elif saturation > 80 and 35 <= hue <= 85:
            colour = "green"
        else:
            continue
        votes[colour] = votes.get(colour, 0) + 1
    best = max(votes, key=lambda c: votes[c], default=None)
    return best if best is not None and votes[best] >= 3 else None


def digit_crop(badge: np.ndarray, profile: RoiProfile) -> np.ndarray:
    """Cut the digits out of a badge."""
    h, w = badge.shape[:2]
    x0, y0, x1, y1 = profile.digit_box
    return badge[int(h * y0) : int(h * y1), int(w * x0) : int(w * x1)]


def white_share(badge: np.ndarray, profile: RoiProfile) -> float:
    """Return the share of near-white pixels in the digit box."""
    hsv = cv2.cvtColor(digit_crop(badge, profile), cv2.COLOR_BGR2HSV)
    return float(((hsv[..., 2] > 200) & (hsv[..., 1] < 70)).mean())


def preprocess(image: np.ndarray) -> np.ndarray:
    """Upscale, pad and even out the contrast (decision D-07)."""
    upscaled = cv2.resize(image, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(upscaled, 24, 24, 24, 24, cv2.BORDER_REPLICATE)
    lightness, a, b = cv2.split(cv2.cvtColor(padded, cv2.COLOR_BGR2LAB))
    lightness = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(lightness)
    return cv2.cvtColor(cv2.merge((lightness, a, b)), cv2.COLOR_LAB2BGR)


def encode_png(image: np.ndarray) -> bytes:
    """Return an image as PNG bytes."""
    ok, data = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("The image could not be encoded.")
    return data.tobytes()


def load_image(path: Any) -> np.ndarray | None:
    """Read an image file (any path Windows allows); None if it is not an image."""
    try:
        return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    except (OSError, ValueError):
        return None


class BadgeReader:
    """Reads badges with a local OCR model. The model is loaded on first use."""

    def __init__(self, engine: Any = None) -> None:
        self._engine = engine

    def _recognise(self, image: np.ndarray) -> tuple[str | None, float]:
        if self._engine is None:
            logging.getLogger("RapidOCR").setLevel(logging.ERROR)
            from rapidocr import RapidOCR

            self._engine = RapidOCR()
        result = self._engine(image, use_det=False, use_cls=False, use_rec=True)
        texts = getattr(result, "txts", None)
        if not texts:
            return None, 0.0
        scores = getattr(result, "scores", None)
        return str(texts[0]), float(scores[0]) if scores else 0.0

    def read(self, badge: np.ndarray, at: float, profile: RoiProfile) -> Reading:
        """Describe one badge crop. Without a badge colour and a number-like shape it is absent."""
        colour = colour_vote(badge, profile)
        if colour is None or not profile.min_white <= white_share(badge, profile) <= profile.max_white:
            return Reading(at, False)
        raw, confidence = self._recognise(preprocess(digit_crop(badge, profile)))
        text = raw.strip() if raw else None
        label = text if text and DIGITS.fullmatch(text) and (text == "0" or not text.startswith("0") or text == "00") else None
        return Reading(at, True, label, confidence if label else 0.0, colour, raw_text=text)
