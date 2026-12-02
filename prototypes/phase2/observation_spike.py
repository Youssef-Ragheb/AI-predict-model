"""Phase 2 Step 3 Spike: Stability, duplicate vs legitimate repeat, and manual correction."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json

import numpy as np

from rob_run.domain.wheels import GameRuleConfig


@dataclass
class ObservationRecord:
    frame_index: int
    image_digest: str
    raw_ocr_text: str | None
    normalized_candidate: str | None
    confidence: float
    status: str  # IGNORED_UNSTABLE | IGNORED_DUPLICATE | VALIDATED | REJECTED_AMBIGUOUS | MANUALLY_CORRECTED
    validated_label: str | None = None
    correction_metadata: dict[str, str] = field(default_factory=dict)


class ObservationValidator:
    """Stateful prototype validating settled frames, duplicates, and manual overrides."""

    def __init__(
        self,
        rules: GameRuleConfig,
        stability_delta_threshold: float = 1.5,
        confidence_threshold: float = 0.80,
    ) -> None:
        self._valid_labels = set(rules.labels)
        self._stability_delta = stability_delta_threshold
        self._conf_threshold = confidence_threshold
        self._prev_frame: np.ndarray | None = None
        self._last_settled_digest: str | None = None
        self._spin_epoch_changed = True

    @staticmethod
    def frame_digest(frame: np.ndarray) -> str:
        return hashlib.sha256(frame.tobytes()).hexdigest()[:16]

    def process_frame(
        self,
        frame_index: int,
        frame: np.ndarray,
        raw_ocr_text: str | None,
        normalized_candidate: str | None,
        confidence: float,
        captured_at: datetime,
    ) -> ObservationRecord:
        digest = self.frame_digest(frame)
        delta = (
            999.0
            if self._prev_frame is None or self._prev_frame.shape != frame.shape
            else float(np.mean(np.abs(frame.astype(np.int16) - self._prev_frame.astype(np.int16))))
        )
        self._prev_frame = frame

        if delta > self._stability_delta:
            self._spin_epoch_changed = True
            return ObservationRecord(
                frame_index, digest, raw_ocr_text, normalized_candidate, confidence, "IGNORED_UNSTABLE"
            )

        # Duplicate ONLY if the exact settled image repeats without an intervening change
        if not self._spin_epoch_changed and digest == self._last_settled_digest:
            return ObservationRecord(
                frame_index, digest, raw_ocr_text, normalized_candidate, confidence, "IGNORED_DUPLICATE"
            )

        self._spin_epoch_changed = False
        self._last_settled_digest = digest

        if (
            normalized_candidate is not None
            and normalized_candidate in self._valid_labels
            and confidence >= self._conf_threshold
        ):
            return ObservationRecord(
                frame_index,
                digest,
                raw_ocr_text,
                normalized_candidate,
                confidence,
                "VALIDATED",
                validated_label=normalized_candidate,
            )

        return ObservationRecord(
            frame_index, digest, raw_ocr_text, normalized_candidate, confidence, "REJECTED_AMBIGUOUS"
        )

    def apply_manual_correction(
        self, record: ObservationRecord, corrected_label: str, reason: str
    ) -> ObservationRecord:
        """Preserve raw OCR evidence while recording a validated manual correction."""
        if corrected_label not in self._valid_labels:
            raise ValueError(f"'{corrected_label}' is not valid under active GameRuleConfig.")
        return ObservationRecord(
            frame_index=record.frame_index,
            image_digest=record.image_digest,
            raw_ocr_text=record.raw_ocr_text,
            normalized_candidate=record.normalized_candidate,
            confidence=record.confidence,
            status="MANUALLY_CORRECTED",
            validated_label=corrected_label,
            correction_metadata={
                "original_raw_ocr": str(record.raw_ocr_text),
                "corrected_to": corrected_label,
                "reason": reason,
                "corrected_at": datetime.now(timezone.utc).isoformat(),
            },
        )


def run_observation_validation_spike() -> dict[str, object]:
    rules = GameRuleConfig.default_european()
    validator = ObservationValidator(rules)
    t0 = datetime(2026, 12, 2, 20, 0, 0, tzinfo=timezone.utc)

    f_17_a = np.full((32, 32, 3), 17, dtype=np.uint8)
    f_blur = np.full((32, 32, 3), 120, dtype=np.uint8)
    f_17_b = np.full((32, 32, 3), 18, dtype=np.uint8)  # different spin visual context, same number 17!
    f_bad = np.full((32, 32, 3), 99, dtype=np.uint8)
    f_low = np.full((32, 32, 3), 7, dtype=np.uint8)

    stream = [
        (f_17_a, "17", "17", 0.96),   # 0: transition -> IGNORED_UNSTABLE
        (f_17_a, "17", "17", 0.96),   # 1: settled -> VALIDATED ("17")
        (f_17_a, "17", "17", 0.96),   # 2: static repeat -> IGNORED_DUPLICATE
        (f_blur, "8", "8", 0.40),     # 3: spin animation -> IGNORED_UNSTABLE
        (f_17_b, "17", "17", 0.95),   # 4: new spin transition -> IGNORED_UNSTABLE
        (f_17_b, "17", "17", 0.95),   # 5: settled legitimate repeat "17" -> VALIDATED ("17")
        (f_bad, "00", "00", 0.92),    # 6: transition -> IGNORED_UNSTABLE
        (f_bad, "00", "00", 0.92),    # 7: "00" invalid on European -> REJECTED_AMBIGUOUS
        (f_low, "O", None, 0.55),     # 8: transition -> IGNORED_UNSTABLE
        (f_low, "O", None, 0.55),     # 9: ambiguous "O" -> REJECTED_AMBIGUOUS -> manual "0"
    ]

    results = []
    confirmed = []
    for i, (frame, raw, norm, conf) in enumerate(stream):
        rec = validator.process_frame(i, frame, raw, norm, conf, t0 + timedelta(seconds=i * 2))
        if i == 9 and rec.status == "REJECTED_AMBIGUOUS":
            rec = validator.apply_manual_correction(rec, "0", "ocr_misread_zero_as_O")
        if rec.validated_label is not None:
            confirmed.append(rec.validated_label)
        results.append(rec.__dict__)

    return {"confirmed_outcomes": confirmed, "decisions": results}


if __name__ == "__main__":
    print(json.dumps(run_observation_validation_spike(), indent=2))
