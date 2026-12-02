"""Whether a detected result may be recorded without a person (decision R8).

Thresholds were set on training images only. Auto-acceptance itself is switched on per ROI profile
by a validation run on at least 300 unseen images with no false accept; until then every result
is confirmed by the user.
"""

from __future__ import annotations

from rob_run.domain.wheels import GameRuleConfig
from rob_run.validation.round_state import CHANGED, IMAGE, OUTAGE, RESULT, UNCONFIRMED, Candidate

MIN_CONFIDENCE = 0.90
MIN_FRAMES = 3
VALIDATION_IMAGES = 300

COLOUR_CONFLICT = "COLOUR_CONFLICT"
CAPTURE_OUTAGE = "CAPTURE_OUTAGE"
MISSED_TRANSITION = "MISSED_TRANSITION"
UNCERTAIN_OCR = "UNCERTAIN_OCR"
SUSPECTED_DUPLICATE = "SUSPECTED_DUPLICATE"
CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"

# Review order (decision R9); a smaller number is shown first.
PRIORITY = {
    COLOUR_CONFLICT: 0,
    CAPTURE_OUTAGE: 1,
    MISSED_TRANSITION: 1,
    UNCERTAIN_OCR: 2,
    SUSPECTED_DUPLICATE: 3,
    CONFIRMATION_REQUIRED: 4,
}


def decide(candidate: Candidate, config: GameRuleConfig, *, auto_accept: bool) -> str | None:
    """Return why a person must look at this candidate, or None if it may be recorded as read."""
    if candidate.kind == OUTAGE:
        return CAPTURE_OUTAGE
    label = candidate.label
    valid = label is not None and label in config.labels
    if valid:
        expected = dict(zip(config.labels, config.colours))[label]
        if any(colour != expected for colour in candidate.colours):
            return COLOUR_CONFLICT  # whatever the confidence
    if candidate.kind in (CHANGED, UNCONFIRMED):
        return MISSED_TRANSITION
    if (
        not valid
        or candidate.confidence < MIN_CONFIDENCE
        or not candidate.colours
        or any(template != label for template in candidate.templates)
        or (candidate.kind == RESULT and candidate.frames < MIN_FRAMES)
    ):
        return UNCERTAIN_OCR
    if candidate.suspected_duplicate:
        return SUSPECTED_DUPLICATE
    if candidate.kind == IMAGE or not auto_accept:
        return CONFIRMATION_REQUIRED  # a single image cannot show that the round is new
    return None
