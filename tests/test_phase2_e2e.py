"""End to end: badge images -> OCR -> round detection -> review -> ledger.

The images are synthetic. Every reading is confirmed by a person, because no ROI profile has
passed the validation on 300 unseen real images.
"""

from pathlib import Path
import sys

import pytest

cv2 = pytest.importorskip("cv2")
rapidocr = pytest.importorskip("rapidocr")

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prototypes" / "phase2"))

from ocr_spike import _render_badge, normalize_ocr_candidate, preprocess_for_ocr  # noqa: E402
from real_screens_eval import colour_vote  # noqa: E402

from rob_run.domain.models import UnresolvedSlotError  # noqa: E402
from rob_run.validation import acceptance as acc  # noqa: E402
from rob_run.validation.review import ObservationService  # noqa: E402
from rob_run.validation.round_state import Reading, RoundDetector  # noqa: E402


def test_end_to_end_images_to_reviewed_ledger(ledger, tmp_path):
    ocr = rapidocr.RapidOCR()
    rng = np.random.default_rng(42)
    unreadable = np.full((64, 80, 3), 30, dtype=np.uint8)
    cv2.putText(unreadable, "?", (25, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (90, 90, 90), 2)
    images = {
        "clean 17": _render_badge("17", "clean", rng),
        "faint 17": _render_badge("17", "low_contrast", rng),
        "00": _render_badge("00", "clean", rng),
        "unreadable": cv2.GaussianBlur(unreadable, (9, 9), 3.0),
    }

    def read(image, at):
        result = ocr(preprocess_for_ocr(image))
        raw = str(result.txts[0]) if result is not None and getattr(result, "txts", None) else None
        confidence = float(result.scores[0]) if raw is not None and getattr(result, "scores", None) else 0.0
        return Reading(at, True, normalize_ocr_candidate(raw), confidence, colour_vote(image), raw_text=raw)

    session_id = ledger.start("E2E").id
    observation = ObservationService(ledger.factory, ledger.sessions, tmp_path / "evidence")
    capture = observation.start_capture(session_id, "folder", description="synthetic badges")
    detector = RoundDetector()
    clock = 0.0
    sent = []

    def feed(reading, name):
        nonlocal clock
        for event in detector.feed(reading):
            ok, png = cv2.imencode(".png", images[name])
            assert ok
            sent.append((name, event, observation.submit(capture, event, crop_png=png.tobytes())))
        clock += 0.25

    def show(name, frames, seconds_empty=15):
        for _ in range(frames):
            feed(read(images[name], clock), name)
        for _ in range(int(seconds_empty / 0.25)):  # an unread badge is reported when it leaves
            feed(Reading(clock, False), name)

    show("clean 17", 40)  # one result however long it stays on screen
    show("faint 17", 8)  # the same number again after an empty table is a new round
    show("00", 8)  # not a pocket of a European wheel
    show("unreadable", 8)

    assert [name for name, _, _ in sent] == ["clean 17", "faint 17", "00", "unreadable"]
    first, second, invalid, unread = (item for _, _, item in sent)
    assert [event.label for _, event, _ in sent[:2]] == ["17", "17"]
    assert not sent[1][1].suspected_duplicate
    assert all(item.outcome_id is None and item.reason is not None for _, _, item in sent)
    assert invalid.reason == acc.UNCERTAIN_OCR and unread.reason == acc.MISSED_TRANSITION
    assert ledger.sessions.current_labels(session_id) == []  # nothing is recorded unconfirmed
    with pytest.raises(UnresolvedSlotError):
        ledger.predictions.generate(session_id)

    observation.confirm(first.observation_id, "17", author="tester")
    observation.confirm(second.observation_id, "17", author="tester")
    observation.dismiss(invalid.observation_id, author="tester", reason="not a pocket of this wheel")
    observation.confirm(unread.observation_id, "3", author="tester")

    assert ledger.rows("SELECT label, source, raw_observation_id FROM spin_outcomes ORDER BY sequence_index") == [
        ("17", "manual_review", first.observation_id),
        ("17", "manual_review", second.observation_id),
        ("3", "manual_review", unread.observation_id),
    ]
    assert ledger.rows("SELECT action, label FROM review_events ORDER BY observation_id") == [
        ("CONFIRMED", "17"), ("CONFIRMED", "17"), ("NOT_A_RESULT", None), ("CORRECTED", "3")]
    originals = ledger.rows("SELECT raw_ocr_text FROM raw_observations ORDER BY id")
    assert originals[3] == (None,) and originals[0] == ("17",)  # the original readings are kept
    crops = {path.name for path in (tmp_path / "evidence").iterdir()}
    assert crops == {row[0] for row in ledger.rows("SELECT image_path FROM raw_observations")}
    ledger.predictions.generate(session_id)  # allowed again once the queue is empty
