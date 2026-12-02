"""Round detection, acceptance rules, review queue and capture permission (M5a, no OCR needed)."""

import numpy as np
import pytest
from sqlalchemy.exc import IntegrityError

from rob_run.capture import permission
from rob_run.capture.permission import CaptureNotPermitted, record_permission
from rob_run.domain.models import InvalidSessionTransitionError, UnresolvedSlotError
from rob_run.domain.wheels import GameRuleConfig
from rob_run.evidence.service import EvidenceService
from rob_run.validation import acceptance as acc
from rob_run.validation.acceptance import decide
from rob_run.validation.review import PNG, ObservationService
from rob_run.validation.round_state import (
    CHANGED,
    CLEAR,
    IMAGE,
    OUTAGE,
    RESULT,
    UNCONFIRMED,
    Candidate,
    Reading,
    RoundDetector,
)

EU = GameRuleConfig.default_european()
COLOUR = dict(zip(EU.labels, EU.colours))
STEP = 0.2


def shown(label, n, start, confidence=0.97):
    return [Reading(start + i * STEP, True, label, confidence, COLOUR.get(label), raw_text=label) for i in range(n)]


def gone(n, start):
    return [Reading(start + i * STEP, False) for i in range(n)]


def run(detector, readings):
    return [event for reading in readings for event in detector.feed(reading)]


# --- round detection -------------------------------------------------------------------------


def noisy_frames(rng, hidden):
    """500 frames of one result with unreadable frames, misreads and frames where it is hidden."""
    frames = shown("17", 5, 0.0)
    for i in range(5, 500):
        at, roll = i * STEP, rng.random()
        if roll < hidden:  # cursor or overlay hides the badge
            frames.append(Reading(at, False))
        elif roll < hidden + 0.05:  # glare: visible but unreadable
            frames.append(Reading(at, True, None, 0.0, "black"))
        elif roll < hidden + 0.10:  # a single misread
            frames.append(Reading(at, True, str(rng.integers(0, 37)), 0.5, "red"))
        else:
            frames.append(Reading(at, True, "17", float(rng.uniform(0.9, 1.0)), "black", raw_text="17"))
    return frames


def longest_hidden_run(frames):
    longest = run_length = 0
    for frame in frames:
        run_length = 0 if frame.present else run_length + 1
        longest = max(longest, run_length)
    return longest


@pytest.mark.parametrize("seed", range(20))
def test_one_result_over_500_noisy_frames_is_one_round(seed):
    frames = noisy_frames(np.random.default_rng(seed), hidden=0.02)
    if longest_hidden_run(frames) >= 3:
        pytest.skip("covered by the hidden-badge test below")
    events = run(RoundDetector(), frames)
    assert [(e.kind, e.label, e.suspected_duplicate) for e in events] == [(RESULT, "17", False)]


def test_a_badge_hidden_for_three_frames_never_becomes_a_second_record(ledger, tmp_path):
    """Three hidden frames count as a clear (R7), so the same number is seen again: held, not recorded."""
    observation = ObservationService(ledger.factory, ledger.sessions)
    seen_again = 0
    for seed in range(20):
        frames = noisy_frames(np.random.default_rng(100 + seed), hidden=0.15)
        sid = ledger.start(f"s{seed}").id
        capture = validated_capture(observation, sid, "recording")
        events = run(RoundDetector(), frames)
        assert (events[0].kind, events[0].suspected_duplicate) == (RESULT, False)
        for event in events[1:]:  # seen again, or seen too briefly to confirm: both go to the user
            assert event.kind == UNCONFIRMED or (event.kind == RESULT and event.suspected_duplicate)
        for event in events:
            observation.submit(capture, event)
        assert ledger.sessions.current_labels(sid) == ["17"]  # exactly one record
        assert len(observation.queue(sid)) == len(events) - 1
        seen_again += len(events) - 1
    assert seen_again > 0  # the case really occurred


def test_the_same_number_twice_with_a_cleared_badge_is_two_rounds():
    detector = RoundDetector()
    events = run(detector, shown("5", 10, 0) + gone(100, 2) + shown("5", 10, 22) + gone(5, 24))
    assert [(e.kind, e.label, e.suspected_duplicate) for e in events] == [(RESULT, "5", False)] * 2
    assert detector.state == CLEAR and detector.badge_clear


def test_the_same_number_again_after_a_brief_clear_is_a_suspected_duplicate():
    events = run(RoundDetector(), shown("5", 10, 0) + gone(4, 2) + shown("5", 10, 2.8))
    assert [e.suspected_duplicate for e in events] == [False, True]


def test_label_change_without_a_clear_is_reported_for_review():
    events = run(RoundDetector(), shown("5", 10, 0) + shown("9", 10, 2))
    assert [(e.kind, e.label) for e in events] == [(RESULT, "5"), (CHANGED, "9")]


def test_a_badge_that_came_and_went_unread_is_never_dropped_silently():
    unreadable = [Reading(i * STEP, True, None, 0.0, "red") for i in range(4)]
    (event,) = run(RoundDetector(), unreadable + gone(3, 0.8))
    assert event.kind == UNCONFIRMED and event.label is None
    assert run(RoundDetector(), [Reading(0, True, "3", 0.9, "red")] + gone(3, 0.2)) == []  # one-frame noise


def test_confirmation_needs_three_frames_spanning_600_ms():
    fast = [Reading(i * 0.05, True, "8", 0.99, "black") for i in range(12)]  # 0.55 s in total
    assert run(RoundDetector(), fast) == []
    assert len(run(RoundDetector(), shown("8", 2, 0))) == 0
    assert len(run(RoundDetector(), shown("8", 4, 0))) == 1


def test_an_outage_is_reported_and_the_badge_after_it_is_not_trusted():
    detector = RoundDetector()
    events = run(detector, shown("5", 10, 0) + gone(5, 2) + shown("9", 10, 60) + gone(5, 62) + shown("1", 10, 63))
    assert [(e.kind, e.label) for e in events] == [(RESULT, "5"), (OUTAGE, None), (RESULT, "1")]
    assert events[1].first_at == pytest.approx(2.8) and events[1].last_at == 60


def test_outage_threshold_follows_the_round_length():
    detector = RoundDetector()
    assert detector.outage_after == 10.0
    for i in range(6):
        run(detector, shown(str(i), 5, i * 60.0) + gone(295, i * 60.0 + 1))
    assert detector.half_round == pytest.approx(30.0) and detector.outage_after == pytest.approx(30.0)


def test_frames_must_be_in_time_order():
    detector = RoundDetector()
    detector.feed(Reading(5.0, False))
    with pytest.raises(ValueError):
        detector.feed(Reading(4.0, False))


# --- acceptance ------------------------------------------------------------------------------


def candidate(label="17", kind=RESULT, confidence=0.97, colours=None, templates=(), frames=3, **extra):
    colours = (COLOUR[label],) * 3 if colours is None else colours
    return Candidate(kind, label, confidence, colours, templates, frames, 0.0, 0.6, raw_text=label, **extra)


@pytest.mark.parametrize(
    ("item", "auto", "expected"),
    [
        (candidate(), True, None),
        (candidate(), False, acc.CONFIRMATION_REQUIRED),
        (candidate(confidence=1.0, colours=("red", "black", "black")), True, acc.COLOUR_CONFLICT),
        (candidate(kind=CHANGED, colours=("red",)), True, acc.COLOUR_CONFLICT),
        (candidate(confidence=0.89), True, acc.UNCERTAIN_OCR),
        (candidate(colours=()), True, acc.UNCERTAIN_OCR),
        (candidate(templates=("17", "11")), True, acc.UNCERTAIN_OCR),
        (candidate(frames=2), True, acc.UNCERTAIN_OCR),
        (candidate(label="00", colours=("green",)), True, acc.UNCERTAIN_OCR),
        (Candidate(UNCONFIRMED, None, 0.0, ("red",), (), 4, 0, 1), True, acc.MISSED_TRANSITION),
        (candidate(kind=CHANGED), True, acc.MISSED_TRANSITION),
        (candidate(suspected_duplicate=True), True, acc.SUSPECTED_DUPLICATE),
        (candidate(kind=IMAGE, frames=1), True, acc.CONFIRMATION_REQUIRED),
        (Candidate(OUTAGE, None, 0.0, (), (), 0, 0, 30), True, acc.CAPTURE_OUTAGE),
    ],
)
def test_acceptance_rules(item, auto, expected):
    assert decide(item, EU, auto_accept=auto) == expected


# --- observation ledger and review -----------------------------------------------------------


@pytest.fixture()
def obs(ledger, tmp_path):
    return ObservationService(ledger.factory, ledger.sessions, tmp_path / "evidence")


def validated_capture(obs, session_id, kind="folder"):
    profile = obs.save_roi_profile("badge", "Unspecified", {"x": 1})
    obs.record_validation(profile, images=300, accepted=280, false_accepts=0, correct=300, dataset_sha256="d")
    return obs.start_capture(session_id, kind, roi_profile_id=profile)


def test_without_validation_every_reading_needs_confirmation(ledger, obs):
    sid = ledger.start().id
    capture = obs.start_capture(sid, "folder")
    assert not obs.auto_accept_enabled(capture)
    sent = obs.submit(capture, candidate("17"), crop_png=PNG + b"17")
    assert (sent.reason, sent.outcome_id) == (acc.CONFIRMATION_REQUIRED, None)
    assert ledger.sessions.current_labels(sid) == [] and obs.waiting(sid) == 1
    for blocked in (
        lambda: ledger.predictions.generate(sid),
        lambda: ledger.sessions.record_manual_spin(sid, "1"),
        lambda: ledger.sessions.record_missed(sid, "x"),
        lambda: ledger.sessions.reserve_slot(sid, "manual"),
        lambda: ledger.sessions.close_session(sid),
    ):
        with pytest.raises(UnresolvedSlotError):
            blocked()
    ledger.reopen()  # a restart changes nothing
    obs = ObservationService(ledger.factory, ledger.sessions)
    (item,) = obs.queue(sid)
    assert (item.label, item.reason, item.crop is not None) == ("17", acc.CONFIRMATION_REQUIRED, True)
    obs.confirm(item.id, "17", author="tester")
    assert ledger.rows("SELECT label, source, raw_observation_id FROM spin_outcomes") == [("17", "manual_review", item.id)]
    assert obs.queue(sid) == [] and obs.waiting(sid) == 0
    ledger.predictions.generate(sid)


def test_a_correction_keeps_the_original_reading(ledger, obs):
    sid = ledger.start().id
    sent = obs.submit(obs.start_capture(sid, "folder"), candidate("17", confidence=0.4))
    assert sent.reason == acc.UNCERTAIN_OCR
    obs.confirm(sent.observation_id, "11", author="tester")
    assert ledger.sessions.current_labels(sid) == ["11"]
    assert ledger.rows("SELECT raw_ocr_text, confidence, review_status FROM raw_observations") == [("17", 0.4, "pending")]
    assert ledger.rows("SELECT action, label, author FROM review_events") == [("CORRECTED", "11", "tester")]


def test_results_are_recorded_in_the_order_they_were_observed(ledger, obs):
    sid = ledger.start().id
    capture = obs.start_capture(sid, "recording")
    a, b, c = (obs.submit(capture, candidate(label)).observation_id for label in ("1", "2", "3"))
    obs.confirm(c, "3", author="t")
    obs.confirm(b, "2", author="t")
    assert ledger.sessions.current_labels(sid) == [] and obs.waiting(sid) == 3
    assert [i.id for i in obs.queue(sid)] == [a]
    obs.confirm(a, "1", author="t")
    assert ledger.sessions.current_labels(sid) == ["1", "2", "3"]
    assert ledger.rows("SELECT o.sequence_index, o.raw_observation_id FROM spin_outcomes o ORDER BY 1") == [
        (1, a), (2, b), (3, c)]


def test_a_validated_profile_records_by_itself_and_waits_behind_open_items(ledger, obs):
    sid = ledger.start().id
    capture = validated_capture(obs, sid)
    first = obs.submit(capture, candidate("17"))
    assert first.reason is None and first.outcome_id is not None
    doubtful = obs.submit(capture, candidate("4", colours=("red",) * 3))
    assert doubtful.reason == acc.COLOUR_CONFLICT  # never accepted automatically
    later = obs.submit(capture, candidate("9"))
    assert (later.reason, later.outcome_id) == (None, None)
    assert [i.id for i in obs.queue(sid)] == [doubtful.observation_id]
    obs.confirm(doubtful.observation_id, "4", author="t")
    assert ledger.rows("SELECT label, source FROM spin_outcomes ORDER BY sequence_index") == [
        ("17", "ocr_auto"), ("4", "manual_review"), ("9", "ocr_auto")]


@pytest.mark.parametrize(("images", "false_accepts"), [(299, 0), (300, 1)])
def test_auto_accept_needs_300_unseen_images_without_a_false_accept(ledger, obs, images, false_accepts):
    sid = ledger.start().id
    profile = obs.save_roi_profile("badge", "Unspecified", {"x": 1})
    obs.record_validation(profile, images=images, accepted=200, false_accepts=false_accepts, correct=250, dataset_sha256="d")
    capture = obs.start_capture(sid, "folder", roi_profile_id=profile)
    assert obs.submit(capture, candidate("17")).reason == acc.CONFIRMATION_REQUIRED


def test_a_later_failed_validation_switches_auto_accept_off(ledger, obs):
    sid = ledger.start().id
    capture = validated_capture(obs, sid)
    profile = ledger.rows("SELECT roi_profile_id FROM capture_sessions")[0][0]
    obs.record_validation(profile, images=400, accepted=380, false_accepts=2, correct=390, dataset_sha256="e")
    assert not obs.auto_accept_enabled(capture)
    assert obs.submit(capture, candidate("17")).reason == acc.CONFIRMATION_REQUIRED


def test_the_database_itself_refuses_unvalidated_automatic_results(ledger, obs):
    sid = ledger.start().id
    with pytest.raises(IntegrityError, match="300 unseen images"):
        ledger.sessions.record_outcome(sid, "17", source="ocr_auto")
    assert ledger.sessions.current_labels(sid) == []


def test_a_suspected_duplicate_takes_no_slot_until_confirmed(ledger, obs):
    sid = ledger.start().id
    capture = validated_capture(obs, sid)
    obs.submit(capture, candidate("17"))
    again = obs.submit(capture, candidate("17", suspected_duplicate=True))
    assert again.reason == acc.SUSPECTED_DUPLICATE
    assert ledger.rows("SELECT count(*) FROM spin_slots") == [(1,)]
    obs.dismiss(again.observation_id, author="t")
    assert ledger.sessions.current_labels(sid) == ["17"] and obs.waiting(sid) == 0
    real = obs.submit(capture, candidate("17", suspected_duplicate=True))
    obs.confirm(real.observation_id, "17", author="t")
    assert ledger.sessions.current_labels(sid) == ["17", "17"]


@pytest.mark.parametrize(("missed", "kinds", "status"), [(None, ["GAP"], "TARGET_GAP"), (2, ["MISSED"] * 2, "TARGET_MISSED"), (0, [], "PENDING")])
def test_an_outage_asks_how_many_spins_were_missed(ledger, obs, missed, kinds, status):
    sid = ledger.start().id
    capture = obs.start_capture(sid, "recording")
    prediction = ledger.predictions.generate(sid)
    sent = obs.submit(capture, Candidate(OUTAGE, None, 0.0, (), (), 0, 10.0, 70.0))
    assert sent.reason == acc.CAPTURE_OUTAGE
    with pytest.raises(ValueError):
        obs.confirm(sent.observation_id, "1", author="t")  # an outage is not a result
    obs.answer_outage(sent.observation_id, missed, author="t")
    assert [r[0] for r in ledger.rows("SELECT kind FROM slot_resolutions ORDER BY id")] == kinds
    assert ledger.predictions.get(prediction.id).status == status
    assert obs.waiting(sid) == 0


def test_single_images_are_always_confirmed_and_repeats_are_flagged(ledger, obs, tmp_path):
    sid = ledger.start().id
    capture = validated_capture(obs, sid, "image")
    crop = PNG + b"badge 17"
    first = obs.submit(capture, candidate("17", kind=IMAGE, frames=1), crop_png=crop)
    assert first.reason == acc.CONFIRMATION_REQUIRED
    assert obs.submit(capture, candidate("17", kind=IMAGE, frames=1), crop_png=crop).reason == acc.SUSPECTED_DUPLICATE
    (file,) = (tmp_path / "evidence").iterdir()
    assert file.read_bytes() == crop and file.stem == ledger.rows("SELECT crop_sha256 FROM raw_observations")[0][0]
    with pytest.raises(ValueError):
        obs.submit(capture, candidate("17", kind=IMAGE), crop_png=b"MZ not an image")


def test_queue_shows_the_most_serious_reason_first_then_the_oldest(ledger, obs):
    sid = ledger.start().id
    capture = obs.start_capture(sid, "recording")
    sent = [
        obs.submit(capture, item).observation_id
        for item in (
            candidate("1"),
            candidate("2", suspected_duplicate=True),
            candidate("3", confidence=0.2),
            candidate("4", kind=CHANGED),
            candidate("5", colours=("green",)),
            candidate("6", confidence=0.2),
        )
    ]
    assert [i.id for i in obs.queue(sid)] == [sent[4], sent[3], sent[2], sent[5], sent[1], sent[0]]


def test_review_rules(ledger, obs):
    sid = ledger.start().id
    capture = obs.start_capture(sid, "folder")
    one = obs.submit(capture, candidate("1")).observation_id
    with pytest.raises(ValueError):
        obs.confirm(one, "37", author="t")
    with pytest.raises(ValueError):
        obs.answer_outage(one, 1, author="t")
    with pytest.raises(ValueError):
        obs.confirm(one, "1", author=" ")
    ledger.sessions.pause_session(sid)
    with pytest.raises(InvalidSessionTransitionError):
        obs.confirm(one, "1", author="t")
    ledger.sessions.resume_session(sid, missed=0)
    obs.confirm(one, "1", author="t")
    with pytest.raises(ValueError, match="already"):
        obs.mark_missed(one, author="t")
    two = obs.submit(capture, candidate("2")).observation_id
    obs.mark_missed(two, author="t")
    assert ledger.rows("SELECT kind FROM slot_resolutions ORDER BY id") == [("OUTCOME",), ("MISSED",)]


def test_a_pause_behind_open_results_keeps_its_place(ledger, obs):
    sid = ledger.start().id
    capture = obs.start_capture(sid, "recording")
    one = obs.submit(capture, candidate("1")).observation_id
    ledger.sessions.pause_session(sid)
    ledger.sessions.resume_session(sid)  # unknown number of missed spins
    assert ledger.rows("SELECT count(*) FROM spin_slots") == [(0,)]
    two = obs.submit(capture, candidate("2")).observation_id
    obs.confirm(two, "2", author="t")
    obs.confirm(one, "1", author="t")
    assert ledger.rows("SELECT kind FROM slot_resolutions ORDER BY id") == [("OUTCOME",), ("GAP",), ("OUTCOME",)]
    assert ledger.sessions.current_labels(sid) == ["1", "2"]


def test_open_observations_block_the_evidence_verdict_inputs(ledger, obs):
    sid = ledger.start().id
    obs.submit(obs.start_capture(sid, "folder"), candidate("1"))
    assert isinstance(EvidenceService(ledger.factory).verdicts(), dict)
    count = ledger.rows(
        "SELECT count(*) FROM raw_observations o WHERE o.capture_session_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM observation_slots l WHERE l.observation_id = o.id)"
    )
    assert count == [(1,)]


# --- capture permission ----------------------------------------------------------------------


def test_live_capture_is_switched_off_in_this_version(ledger, obs):
    sid = ledger.start().id
    record_permission(ledger.factory, "Unspecified", granted=True, basis="written consent", confirmed_by="owner")
    assert permission.LIVE_CAPTURE_AVAILABLE is False
    with pytest.raises(CaptureNotPermitted, match="switched off"):
        obs.start_capture(sid, "live")
    for kind in ("image", "folder", "recording"):
        obs.start_capture(sid, kind)  # never need permission


def test_live_capture_needs_a_recorded_permission(ledger, obs, monkeypatch):
    monkeypatch.setattr(permission, "LIVE_CAPTURE_AVAILABLE", True)
    sid = ledger.start().id
    with pytest.raises(CaptureNotPermitted, match="not been confirmed"):
        obs.start_capture(sid, "live")
    with pytest.raises(IntegrityError, match="not permitted"):  # the database refuses it as well
        with ledger.engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO capture_sessions (session_id, source_kind, description, created_at) "
                f"VALUES ({sid}, 'live', '', '2026-01-01 00:00:00.000000')"
            )
    record_permission(ledger.factory, "Another game", granted=True, basis="b", confirmed_by="owner")
    with pytest.raises(CaptureNotPermitted):
        obs.start_capture(sid, "live")
    record_permission(ledger.factory, "Unspecified", granted=True, basis="terms section 4", confirmed_by="owner")
    obs.start_capture(sid, "live")
    record_permission(ledger.factory, "Unspecified", granted=False, basis="withdrawn", confirmed_by="owner")
    with pytest.raises(CaptureNotPermitted):
        obs.start_capture(sid, "live")
    assert ledger.rows("SELECT granted, confirmed_by FROM capture_permissions WHERE game_name = 'Unspecified'") == [
        (1, "owner"), (0, "owner")]


# --- detector and ledger together ------------------------------------------------------------


def recorded_sequence(truth, rng):
    """Frames of a recording and the time each round's badge left the screen."""
    frames, ends, at = [], [], 0.0
    for label in truth:
        for _ in range(int(rng.integers(8, 20))):
            roll = rng.random()
            if roll < 0.04:
                frames.append(Reading(at, False))
            elif roll < 0.08:
                frames.append(Reading(at, True, None, 0.0, COLOUR[label]))
            else:
                frames.append(Reading(at, True, label, float(rng.uniform(0.92, 1.0)), COLOUR[label], raw_text=label))
            at += STEP
        ends.append(at)
        for _ in range(int(rng.integers(60, 90))):
            frames.append(Reading(at, False))
            at += STEP
    return frames, ends


@pytest.mark.parametrize("validated", [True, False])
def test_recorded_sequences_lose_and_duplicate_no_round(ledger, obs, validated):
    """Every round is reported exactly once: recorded by itself, or put before the user."""
    rng = np.random.default_rng(7)
    truth = [str(v) for v in rng.integers(0, 37, 300)]
    truth[10] = truth[11] = truth[12] = "23"  # repeats are real rounds
    sid = ledger.start().id
    capture = validated_capture(obs, sid, "recording") if validated else obs.start_capture(sid, "recording")
    detector = RoundDetector()
    frames, ends = recorded_sequence(truth, rng)
    rounds, reviewed = [], 0
    for reading in frames:
        for event in detector.feed(reading):
            index = int(np.searchsorted(ends, event.first_at, side="right"))
            rounds.append(index)
            sent = obs.submit(capture, event)
            if sent.reason is not None:
                reviewed += 1
                assert sent.reason in (acc.CONFIRMATION_REQUIRED, acc.MISSED_TRANSITION)
                obs.confirm(sent.observation_id, truth[index], author="t")  # the user reads the crop
    assert rounds == list(range(len(truth)))  # none lost, none twice
    assert ledger.sessions.current_labels(sid) == truth
    assert obs.waiting(sid) == 0
    if validated:
        assert reviewed < 0.05 * len(truth)  # only badges too noisy to confirm reach the user
    else:
        assert reviewed == len(truth)
