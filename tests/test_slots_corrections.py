"""Slots, missed spins, gaps, held results and append-only corrections."""

import pytest
from sqlalchemy.exc import IntegrityError

from rob_run.domain.models import ConfirmationRequired, InvalidSessionTransitionError, UnresolvedSlotError


def _status(ledger, set_id):
    return ledger.predictions.get(set_id).status


def test_missed_spin_keeps_later_indices_aligned(ledger):
    s = ledger.start()
    ledger.sessions.record_manual_spin(s.id, "1")
    first = ledger.predictions.generate(s.id)
    assert first.target_sequence_index == 2
    assert ledger.sessions.record_missed(s.id, "looked away") == 2
    assert _status(ledger, first.id) == "TARGET_MISSED"
    second = ledger.predictions.generate(s.id)
    outcome = ledger.sessions.record_manual_spin(s.id, "5")
    assert second.target_sequence_index == outcome.sequence_index == 3
    assert _status(ledger, second.id) == "EVALUATED"
    assert ledger.predictions.evaluations(first.id) == {}


def test_gap_voids_prediction_and_never_reuses_its_target(ledger):
    s = ledger.start()
    p = ledger.predictions.generate(s.id)
    ledger.sessions.declare_gap(s.id, "capture outage")
    assert _status(ledger, p.id) == "TARGET_GAP"
    assert ledger.sessions.record_manual_spin(s.id, "5").sequence_index == 2


def test_results_are_held_in_slot_order(ledger):
    s = ledger.start()
    assert ledger.sessions.reserve_slot(s.id, "ocr") == 1
    assert ledger.sessions.reserve_slot(s.id, "ocr") == 2
    with pytest.raises(UnresolvedSlotError):
        ledger.sessions.record_outcome(s.id, "5", sequence_index=2)
    with pytest.raises(UnresolvedSlotError):
        ledger.sessions.record_manual_spin(s.id, "5")
    with pytest.raises(UnresolvedSlotError):
        ledger.predictions.generate(s.id)
    with pytest.raises(UnresolvedSlotError):
        ledger.sessions.close_session(s.id)
    ledger.sessions.record_missed(s.id, "unreadable", sequence_index=1)
    assert ledger.sessions.open_slots(s.id) == [2]
    assert ledger.sessions.record_outcome(s.id, "5", sequence_index=2, source="manual_review").sequence_index == 2
    with pytest.raises(UnresolvedSlotError):
        ledger.sessions.record_outcome(s.id, "6", sequence_index=2)
    ledger.sessions.close_session(s.id)


def test_closing_with_pending_prediction_needs_confirmation(ledger):
    s = ledger.start()
    p = ledger.predictions.generate(s.id)
    with pytest.raises(ConfirmationRequired):
        ledger.sessions.close_session(s.id)
    ledger.sessions.pause_session(s.id)
    assert _status(ledger, p.id) == "PENDING"
    ledger.sessions.close_session(s.id, end_pending=True)
    assert _status(ledger, p.id) == "SESSION_ENDED"
    with pytest.raises(InvalidSessionTransitionError):
        ledger.sessions.record_manual_spin(s.id, "1")


def test_failed_recording_leaves_no_slot_behind(ledger):
    s = ledger.start()
    with pytest.raises(ValueError):
        ledger.sessions.record_manual_spin(s.id, "99")
    with pytest.raises(ValueError):
        ledger.sessions.record_outcome(s.id, "9", raw_observation_id=12345)
    assert ledger.rows("SELECT * FROM spin_slots") == []
    with pytest.raises(ValueError):
        ledger.sessions.record_missed(s.id, "  ")


def test_crash_between_steps_rolls_back_the_whole_outcome(ledger, monkeypatch):
    s = ledger.start()
    p = ledger.predictions.generate(s.id)
    import rob_run.sessions.service as module

    def boom(*args, **kwargs):
        raise RuntimeError("crash")

    with monkeypatch.context() as m:
        m.setattr(module, "score_outcome", boom)
        with pytest.raises(RuntimeError):
            ledger.sessions.record_manual_spin(s.id, "7")
    assert ledger.rows("SELECT * FROM spin_slots") == ledger.rows("SELECT * FROM spin_outcomes") == []
    assert _status(ledger, p.id) == "PENDING"
    ledger.reopen()
    assert ledger.sessions.record_manual_spin(s.id, "7").sequence_index == 1
    assert _status(ledger, p.id) == "EVALUATED"


def test_correction_keeps_originals_and_adds_one_revision_per_target(ledger):
    s = ledger.start()
    p = ledger.predictions.generate(s.id)
    o = ledger.sessions.record_manual_spin(s.id, "7")
    tables = ("spin_outcomes", "predictions", "prediction_sets", "evaluations", "slot_resolutions")
    before = {t: ledger.rows(f"SELECT * FROM {t}") for t in tables}
    ledger.sessions.correct_outcome(o.id, "8", reason="misread", author="user")
    assert {t: ledger.rows(f"SELECT * FROM {t}") for t in tables} == before
    assert ledger.rows("SELECT count(*) FROM evaluation_revisions") == [(3,)]
    assert ledger.sessions.current_labels(s.id) == ["8"]
    assert [x.label for x in ledger.sessions.list_spins(s.id)] == ["7"]
    revised = ledger.rows(
        "SELECT r.log_loss FROM evaluation_revisions r JOIN evaluations e ON e.id = r.evaluation_id "
        "JOIN predictions p ON p.id = e.prediction_id WHERE p.target_type = 'NUMBER_DISTRIBUTION'"
    )[0][0]
    import math

    assert revised == pytest.approx(-math.log(p.probabilities["NUMBER_DISTRIBUTION"]["8"]))
    with pytest.raises(ValueError, match="already"):
        ledger.sessions.correct_outcome(o.id, "8", reason="again", author="user")
    ledger.sessions.correct_outcome(o.id, "7", reason="was right", author="user")
    assert ledger.sessions.current_labels(s.id) == ["7"]
    assert ledger.rows("SELECT old_label, new_label FROM outcome_corrections ORDER BY id") == [("7", "8"), ("8", "7")]


def test_correction_needs_reason_author_and_valid_label(ledger):
    s = ledger.start()
    o = ledger.sessions.record_manual_spin(s.id, "7")
    for label, reason, author in (("99", "x", "y"), ("8", " ", "y"), ("8", "x", " ")):
        with pytest.raises(ValueError):
            ledger.sessions.correct_outcome(o.id, label, reason=reason, author=author)
    assert ledger.rows("SELECT * FROM outcome_corrections") == []


def test_database_rejects_resolution_of_another_slot(ledger):
    s = ledger.start()
    o = ledger.sessions.record_manual_spin(s.id, "7")
    ledger.sessions.reserve_slot(s.id, "ocr")
    with pytest.raises(IntegrityError, match="outcome does not match slot"):
        with ledger.engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO slot_resolutions (slot_id, kind, outcome_id, created_at) "
                f"VALUES (2, 'OUTCOME', {o.id}, '2026-01-01 00:00:00.000000')"
            )
