"""From frames to stored observations: crop, read, detect the round, hand over to review."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

import numpy as np

from rob_run.domain.wheels import GameRuleConfig
from rob_run.ocr.reader import BadgeReader, RoiProfile, encode_png, load_image
from rob_run.validation.acceptance import MIN_FRAMES, VALIDATION_IMAGES, decide
from rob_run.validation.review import ObservationService, Submitted
from rob_run.validation.round_state import IMAGE, OUTAGE, RESULT, Candidate, Reading, RoundDetector

# Pixel hashes of the four badge crops the positions and thresholds were chosen on
# (tests/fixtures/badges). They can never count as unseen images.
TRAINING_CROPS = frozenset(
    {
        "e6eda46731966abb4ca55c1d3503e774bf318ab9471c1fc550c788c1eb4ba94b",
        "f5789e6806faf2f7b07d65977af9184fa6b36c78b9a3d506446bb31cac9fc102",
        "9f0d81f790ad43c088b2b312acb296df700080ddd8898160cdb74550ab4d46ec",
        "18350cf4e6c09a4ffe8d692746e59b332d2d0fc93d7805ca71be9ad30810dcab",
    }
)


def pixel_hash(image: np.ndarray) -> str:
    """Hash the pixels of an image, whatever file format it came from."""
    return hashlib.sha256(np.ascontiguousarray(image).tobytes() + str(image.shape).encode()).hexdigest()


class ObservationPipeline:
    """Feeds one capture session. Not thread-safe: use it from one thread."""

    def __init__(
        self,
        service: ObservationService,
        reader: BadgeReader,
        profile: RoiProfile,
        capture_session_id: int,
        detector: RoundDetector | None = None,
    ) -> None:
        self._service, self._reader, self._profile = service, reader, profile
        self._capture = capture_session_id
        self.detector = detector or RoundDetector()
        self._last_badge: np.ndarray | None = None
        self.last_reading: Reading | None = None

    def process_frame(self, frame: np.ndarray, at: float) -> list[Submitted]:
        """Handle the next frame of a recording or of the screen."""
        return self.process_badge(self._profile.crop(frame), at)

    def process_badge(self, badge: np.ndarray, at: float) -> list[Submitted]:
        """Handle the next badge crop."""
        reading = self._reader.read(badge, at, self._profile)
        self.last_reading = reading
        if reading.present:
            self._last_badge = badge.copy()
        sent = []
        for candidate in self.detector.feed(reading):
            crop = None if candidate.kind == OUTAGE or self._last_badge is None else encode_png(self._last_badge)
            sent.append(self._service.submit(self._capture, candidate, crop_png=crop))
        return sent

    def import_image(self, frame: np.ndarray) -> Submitted | None:
        """Handle one separate screenshot; None if it shows no badge."""
        badge = self._profile.crop(frame)
        reading = self._reader.read(badge, 0.0, self._profile)
        self.last_reading = reading
        if not reading.present:
            return None
        candidate = Candidate(
            IMAGE, reading.label, reading.confidence, (reading.colour,) if reading.colour else (), (), 1, 0.0, 0.0,
            raw_text=reading.raw_text,
        )
        return self._service.submit(self._capture, candidate, crop_png=encode_png(badge))


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Outcome of reading a set of labelled images."""

    run_id: int
    images: int
    accepted: int
    false_accepts: int
    correct: int
    skipped: tuple[str, ...]

    @property
    def passed(self) -> bool:
        """Return whether this run allows reading without confirmation."""
        return self.images >= VALIDATION_IMAGES and self.false_accepts == 0


def truth_from_name(path: Path) -> str | None:
    """Return the number a file name starts with ('17 black 2.png' -> '17')."""
    first = path.stem.split()[0] if path.stem.split() else ""
    return first if first.isdigit() and len(first) <= 2 else None


def validate_folder(
    service: ObservationService,
    reader: BadgeReader,
    profile: RoiProfile,
    roi_profile_id: int,
    files: list[Path],
    config: GameRuleConfig,
) -> ValidationResult:
    """Read labelled screenshots and store how many would have been accepted, and how many wrongly.

    A file counts only if its name gives a valid number, it is not a training image and its badge
    was not already in this set. Each image is judged as if three frames had agreed on it.
    """
    seen: set[str] = set()
    skipped: list[str] = []
    accepted = false_accepts = correct = 0
    for path in files:
        truth = truth_from_name(path)
        frame = load_image(path)
        if truth is None or truth not in config.labels or frame is None:
            skipped.append(f"{path.name}: no valid number in the name, or not an image")
            continue
        try:
            badge = profile.crop(frame)
        except ValueError as exc:
            skipped.append(f"{path.name}: {exc}")
            continue
        digest = pixel_hash(badge)
        if digest in TRAINING_CROPS or digest in seen:
            skipped.append(f"{path.name}: training image or repeated badge")
            continue
        seen.add(digest)
        reading = reader.read(badge, 0.0, profile)
        correct += reading.label == truth
        candidate = Candidate(
            RESULT, reading.label, reading.confidence, (reading.colour,) * MIN_FRAMES if reading.colour else (), (),
            MIN_FRAMES, 0.0, 0.6,
        )
        would_accept = reading.present and decide(candidate, config, auto_accept=True) is None
        accepted += would_accept
        false_accepts += would_accept and reading.label != truth
    dataset = hashlib.sha256("".join(sorted(seen)).encode()).hexdigest()
    run_id = service.record_validation(
        roi_profile_id,
        images=len(seen),
        accepted=accepted,
        false_accepts=false_accepts,
        correct=correct,
        dataset_sha256=dataset,
        details={"skipped": len(skipped), "profile": profile.to_params()},
    )
    return ValidationResult(run_id, len(seen), accepted, false_accepts, correct, tuple(skipped))
