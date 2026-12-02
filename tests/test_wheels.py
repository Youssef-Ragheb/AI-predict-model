"""Tests for wheel specifications, clockwise pocket ordering, and parity."""

import numpy as np
import pytest

from rob_run.domain.wheels import (
    AMERICAN_CLOCKWISE_ORDER,
    EUROPEAN_CLOCKWISE_ORDER,
    Parity,
    WheelKind,
    WheelSpec,
    classify_parity,
    make_biased_wheel,
    make_fair_wheel,
    validate_probability_vector,
)


def test_european_wheel_defaults() -> None:
    wheel = make_fair_wheel(WheelKind.EUROPEAN)
    assert len(wheel.labels) == 37
    assert wheel.clockwise_order == EUROPEAN_CLOCKWISE_ORDER
    assert np.isclose(wheel.probabilities.sum(), 1.0)
    assert wheel.pocket_index("0") == 0
    assert wheel.pocket_index("32") == 1
    assert wheel.pockets[0].parity is Parity.ZERO
    assert wheel.pockets[0].colour == "green"


def test_american_wheel_defaults() -> None:
    wheel = make_fair_wheel(WheelKind.AMERICAN)
    assert len(wheel.labels) == 38
    assert "00" in wheel.labels
    assert wheel.clockwise_order == AMERICAN_CLOCKWISE_ORDER
    assert np.isclose(wheel.probabilities.sum(), 1.0)
    double_zero_idx = wheel.pocket_index("00")
    assert wheel.pockets[double_zero_idx].parity is Parity.ZERO
    assert wheel.pockets[double_zero_idx].colour == "green"


def test_custom_clockwise_order_is_supported() -> None:
    reversed_order = tuple(reversed(EUROPEAN_CLOCKWISE_ORDER))
    wheel = make_fair_wheel(WheelKind.EUROPEAN, clockwise_order=reversed_order)
    assert wheel.clockwise_order == reversed_order
    assert wheel.pocket_index("26") == 0


def test_zero_and_double_zero_never_odd_or_even() -> None:
    assert classify_parity("0") is Parity.ZERO
    assert classify_parity("00") is Parity.ZERO
    assert classify_parity("1") is Parity.ODD
    assert classify_parity("2") is Parity.EVEN
    assert classify_parity("35") is Parity.ODD
    assert classify_parity("36") is Parity.EVEN


@pytest.mark.parametrize("bad_label", ["abc", "", "1.5"])
def test_invalid_parity_label_raises(bad_label: str) -> None:
    with pytest.raises(ValueError):
        classify_parity(bad_label)


def test_invalid_clockwise_order_rejected() -> None:
    bad_order = ("0",) * 37
    with pytest.raises(ValueError, match="permutation"):
        make_fair_wheel(WheelKind.EUROPEAN, clockwise_order=bad_order)


def test_probability_vector_validation() -> None:
    with pytest.raises(ValueError, match="sum to one"):
        validate_probability_vector([0.5, 0.4], 2)
    with pytest.raises(ValueError, match="non-negative"):
        validate_probability_vector([1.2, -0.2], 2)
    with pytest.raises(ValueError, match="Expected 3"):
        validate_probability_vector([0.5, 0.5], 3)


def test_biased_wheel_validation() -> None:
    probs = np.zeros(37, dtype=float)
    probs[0] = 1.0
    wheel = make_biased_wheel(WheelKind.EUROPEAN, probs)
    assert wheel.probabilities[0] == 1.0
    with pytest.raises(ValueError):
        WheelSpec(
            kind=WheelKind.CUSTOM,
            labels=("0", "1"),
            colours=("green",),
            clockwise_order=("0", "1"),
            probabilities=np.array([0.5, 0.5]),
        )
