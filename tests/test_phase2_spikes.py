"""Automated tests for Phase 2 capture validation, OCR normalization, and observation pipeline."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import numpy as np
import pytest

# Allow importing isolated Phase 2 prototypes without polluting src/rob_run
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prototypes" / "phase2"))

from capture_spike import validate_capture_region  # noqa: E402
from observation_spike import ObservationValidator  # noqa: E402
from ocr_spike import normalize_ocr_candidate  # noqa: E402
from rob_run.domain.wheels import GameRuleConfig  # noqa: E402


def test_capture_region_validation() -> None:
    bounds = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    ok = validate_capture_region(100, 100, 200, 200, bounds)
    assert ok.to_mss_dict() == {"left": 100, "top": 100, "width": 200, "height": 200}

    with pytest.raises(ValueError, match="positive"):
        validate_capture_region(0, 0, 0, 100, bounds)
    with pytest.raises(ValueError, match="positive"):
        validate_capture_region(0, 0, 100, -5, bounds)
    with pytest.raises(ValueError, match="exceeds monitor bounds"):
        validate_capture_region(1800, 100, 200, 200, bounds)


def test_ocr_output_normalization() -> None:
    assert normalize_ocr_candidate(" 17 ") == "17"
    assert normalize_ocr_candidate("00") == "00"
    assert normalize_ocr_candidate("0") == "0"
    assert normalize_ocr_candidate("") is None
    assert normalize_ocr_candidate(None) is None
    assert normalize_ocr_candidate("O0") is None
    assert normalize_ocr_candidate("1B") is None


def test_european_vs_american_double_zero_validation() -> None:
    t0 = datetime(2026, 12, 2, 20, 0, 0, tzinfo=timezone.utc)
    f = np.full((16, 16, 3), 50, dtype=np.uint8)

    eu_val = ObservationValidator(GameRuleConfig.default_european())
    eu_val.process_frame(0, f, "00", "00", 0.95, t0)  # settle
    r_eu = eu_val.process_frame(1, f, "00", "00", 0.95, t0 + timedelta(seconds=1))
    assert r_eu.status == "REJECTED_AMBIGUOUS"

    am_val = ObservationValidator(GameRuleConfig.default_american())
    am_val.process_frame(0, f, "00", "00", 0.95, t0)  # settle
    r_am = am_val.process_frame(1, f, "00", "00", 0.95, t0 + timedelta(seconds=1))
    assert r_am.status == "VALIDATED"
    assert r_am.validated_label == "00"


def test_confidence_rejection_and_manual_correction_preserves_raw() -> None:
    t0 = datetime(2026, 12, 2, 20, 0, 0, tzinfo=timezone.utc)
    f = np.full((16, 16, 3), 10, dtype=np.uint8)
    val = ObservationValidator(GameRuleConfig.default_european(), confidence_threshold=0.80)

    val.process_frame(0, f, "O", None, 0.55, t0)
    rejected = val.process_frame(1, f, "O", None, 0.55, t0 + timedelta(seconds=1))
    assert rejected.status == "REJECTED_AMBIGUOUS"

    corrected = val.apply_manual_correction(rejected, "0", "ambiguous_zero")
    assert corrected.status == "MANUALLY_CORRECTED"
    assert corrected.validated_label == "0"
    assert corrected.raw_ocr_text == "O"
    assert corrected.correction_metadata["original_raw_ocr"] == "O"
    assert corrected.correction_metadata["corrected_to"] == "0"

    with pytest.raises(ValueError, match="not valid"):
        val.apply_manual_correction(rejected, "00", "invalid_for_european")


def test_stability_duplicate_and_legitimate_repeat_number() -> None:
    t0 = datetime(2026, 12, 2, 20, 0, 0, tzinfo=timezone.utc)
    f1 = np.full((16, 16, 3), 17, dtype=np.uint8)
    f_spin = np.full((16, 16, 3), 200, dtype=np.uint8)
    f2 = np.full((16, 16, 3), 18, dtype=np.uint8)

    val = ObservationValidator(GameRuleConfig.default_european())
    assert val.process_frame(0, f1, "17", "17", 0.95, t0).status == "IGNORED_UNSTABLE"
    assert val.process_frame(1, f1, "17", "17", 0.95, t0 + timedelta(seconds=1)).status == "VALIDATED"
    assert val.process_frame(2, f1, "17", "17", 0.95, t0 + timedelta(seconds=2)).status == "IGNORED_DUPLICATE"
    assert val.process_frame(3, f_spin, "8", "8", 0.40, t0 + timedelta(seconds=3)).status == "IGNORED_UNSTABLE"
    assert val.process_frame(4, f2, "17", "17", 0.96, t0 + timedelta(seconds=10)).status == "IGNORED_UNSTABLE"
    legit_repeat = val.process_frame(5, f2, "17", "17", 0.96, t0 + timedelta(seconds=11))
    assert legit_repeat.status == "VALIDATED"
    assert legit_repeat.validated_label == "17"
