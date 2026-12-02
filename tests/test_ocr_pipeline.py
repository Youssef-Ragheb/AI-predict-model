"""Badge reader, frame sources and the frame-to-ledger pipeline.

Real images here are the four training crops only; everything else is drawn by the test.
"""

import json
from pathlib import Path
import socket

import cv2
import numpy as np
import pytest

from rob_run.capture.pipeline import TRAINING_CROPS, ObservationPipeline, pixel_hash, truth_from_name, validate_folder
from rob_run.capture.sources import image_files, recording_frames
from rob_run.domain.wheels import GameRuleConfig
from rob_run.ocr.reader import BadgeReader, RoiProfile, colour_vote, encode_png, load_image
from rob_run.validation import acceptance as acc
from rob_run.validation.review import ObservationService

FIXTURES = Path(__file__).parent / "fixtures" / "badges"
ROWS = json.loads((FIXTURES / "labels.json").read_text(encoding="utf-8"))
EU = GameRuleConfig.default_european()
COLOUR = dict(zip(EU.labels, EU.colours))
FILL = {"red": (40, 40, 235), "black": (30, 30, 30), "green": (40, 160, 40)}
PROFILE = RoiProfile()


@pytest.fixture(scope="module")
def reader():
    return BadgeReader()


def drawn_badge(label):
    """A badge in the style of the game's: coloured fill, white number in the middle."""
    badge = np.full((110, 110, 3), FILL[COLOUR[label]], np.uint8)
    (width, height), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 1.2, 3)
    cv2.putText(badge, label, ((110 - width) // 2, (110 + height) // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3, cv2.LINE_AA)
    return badge


def screen(badge=None):
    """A 1920 x 1080 frame with a plain table and, if given, a badge at the profile's place."""
    frame = np.full((1080, 1920, 3), (60, 150, 220), np.uint8)
    if badge is not None:
        frame[PROFILE.y : PROFILE.y + 110, PROFILE.x : PROFILE.x + 110] = badge
    return frame


@pytest.mark.parametrize("row", ROWS, ids=lambda r: r["label"])
def test_training_crops_are_read_with_their_colour(reader, row):
    badge = load_image(FIXTURES / row["file"])
    reading = reader.read(badge, 0.0, PROFILE)
    assert (reading.present, reading.label, reading.colour) == (True, row["label"], row["colour"])
    assert reading.confidence >= acc.MIN_CONFIDENCE
    assert pixel_hash(badge) in TRAINING_CROPS


def test_an_empty_table_is_not_a_badge(reader):
    for fill in ((60, 150, 220), (20, 20, 20), (255, 255, 255), (40, 40, 235)):
        assert not reader.read(np.full((110, 110, 3), fill, np.uint8), 0.0, PROFILE).present
    half = load_image(FIXTURES / "badge_13.png").copy()
    half[:, 40:] = (60, 150, 220)  # badge sliding in: only one of four colour patches is on it
    assert colour_vote(half, PROFILE) is None


def test_the_model_is_loaded_from_disk_without_any_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    reading = BadgeReader().read(load_image(FIXTURES / "badge_22.png"), 0.0, PROFILE)
    assert reading.label == "22"


def test_profile_round_trip_and_checks():
    profile = RoiProfile(x=10, y=20, width=64, height=64, frame_width=1280, frame_height=720)
    assert RoiProfile.from_params({**profile.to_params(), "unknown": 1}) == profile
    with pytest.raises(ValueError):
        RoiProfile.from_params({**profile.to_params(), "x": 1250})
    with pytest.raises(ValueError, match="1920 x 1080"):
        profile.crop(screen())


def test_frames_to_ledger_with_confirmation(ledger, reader, tmp_path):
    service = ObservationService(ledger.factory, ledger.sessions, tmp_path / "evidence")
    sid = ledger.start().id
    pipeline = ObservationPipeline(service, reader, PROFILE, service.start_capture(sid, "recording"))
    truth = ["17", "4", "4", "0", "32"]
    at, sent = 0.0, []
    for label in truth:
        for _ in range(6):
            sent += pipeline.process_frame(screen(drawn_badge(label)), at)
            at += 0.25
        for _ in range(60):
            sent += pipeline.process_frame(screen(), at)
            at += 0.25
    assert pipeline.detector.badge_clear
    assert [s.reason for s in sent] == [acc.CONFIRMATION_REQUIRED] * len(truth)
    items = service.queue(sid)
    assert [i.label for i in items] == truth
    for item in items:
        service.confirm(item.id, item.label, author="tester")
    assert ledger.sessions.current_labels(sid) == truth
    crops = list((tmp_path / "evidence").iterdir())
    assert len(crops) == 4  # the two badges showing 4 are the same picture
    assert load_image(crops[0]).shape == (110, 110, 3)  # only the badge is kept, never the screen


def test_screenshot_import_skips_empty_tables_and_flags_repeats(ledger, reader, tmp_path):
    service = ObservationService(ledger.factory, ledger.sessions, tmp_path / "evidence")
    sid = ledger.start().id
    pipeline = ObservationPipeline(service, reader, PROFILE, service.start_capture(sid, "image"))
    assert pipeline.import_image(screen()) is None
    first = pipeline.import_image(screen(drawn_badge("9")))
    again = pipeline.import_image(screen(drawn_badge("9")))
    assert (first.reason, again.reason) == (acc.CONFIRMATION_REQUIRED, acc.SUSPECTED_DUPLICATE)
    assert ledger.sessions.current_labels(sid) == []


def test_recording_source_gives_timed_frames(tmp_path):
    path = tmp_path / "rec.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (320, 240))
    if not writer.isOpened():
        pytest.skip("this OpenCV build cannot write a test video")
    for i in range(40):
        writer.write(np.full((240, 320, 3), i * 5, np.uint8))
    writer.release()
    frames = list(recording_frames(path, per_second=5.0))
    assert [round(at, 2) for at, _ in frames] == [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8]
    assert frames[0][1].shape == (240, 320, 3)
    with pytest.raises(ValueError):
        list(recording_frames(tmp_path / "missing.mp4"))


def write_screens(folder, labels, start=0):
    folder.mkdir(exist_ok=True)
    for i, label in enumerate(labels, start=start):
        badge = drawn_badge(label)
        badge[0, 0] = (i % 256, i // 256, 7)  # every screenshot is a different picture
        (folder / f"{label} {COLOUR[label]} {i}.png").write_bytes(encode_png(screen(badge)))


def test_validation_counts_only_unseen_distinct_labelled_images(ledger, reader, tmp_path):
    service = ObservationService(ledger.factory, ledger.sessions)
    profile_id = service.save_roi_profile("badge", "Unspecified", PROFILE.to_params())
    folder = tmp_path / "set"
    write_screens(folder, ["17", "4", "0", "32", "11"])
    (folder / "17 black copy.png").write_bytes((folder / "17 black 0.png").read_bytes())  # repeated badge
    (folder / "holiday.png").write_bytes(encode_png(screen()))  # no number in the name
    training = load_image(FIXTURES / "badge_13.png")
    (folder / "13 black.png").write_bytes(encode_png(screen(training)))  # a training image
    (folder / "8 black wrong.png").write_bytes(encode_png(screen(drawn_badge("21"))))  # the reader will say 21
    result = validate_folder(service, reader, PROFILE, profile_id, image_files(folder), EU)
    assert (result.images, result.correct, len(result.skipped)) == (6, 5, 3)
    assert result.false_accepts == 1 and not result.passed  # a confident wrong reading is counted
    sid = ledger.start().id
    assert not service.auto_accept_enabled(service.start_capture(sid, "folder", roi_profile_id=profile_id))


def test_300_unseen_images_without_a_false_accept_switch_auto_accept_on(ledger, reader, tmp_path):
    service = ObservationService(ledger.factory, ledger.sessions)
    profile_id = service.save_roi_profile("badge", "Unspecified", PROFILE.to_params())
    labels = [str(i % 37) for i in range(300)]
    write_screens(tmp_path / "set", labels)
    result = validate_folder(service, reader, PROFILE, profile_id, image_files(tmp_path / "set"), EU)
    assert result.images == 300 and result.false_accepts == 0 and result.passed, result
    sid = ledger.start().id
    capture = service.start_capture(sid, "recording", roi_profile_id=profile_id)
    assert service.auto_accept_enabled(capture)
    pipeline = ObservationPipeline(service, reader, PROFILE, capture)
    sent, at = [], 0.0
    for _ in range(6):
        sent += pipeline.process_frame(screen(drawn_badge("17")), at)
        at += 0.25
    assert [(s.reason, s.outcome_id is not None) for s in sent] == [(None, True)]
    assert ledger.rows("SELECT label, source FROM spin_outcomes") == [("17", "ocr_auto")]


def test_truth_from_name():
    assert [truth_from_name(Path(n)) for n in ("17 black.png", "0 green 2.png", "x.png", "123.png")] == ["17", "0", None, None]
