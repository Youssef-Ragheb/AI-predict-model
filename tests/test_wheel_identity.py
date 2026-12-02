"""Wheel identity follows the physical wheel only (P9, R4); default sectors (R24)."""

import pytest

from rob_run.domain.models import ConfirmationRequired
from rob_run.domain.wheels import (
    EUROPEAN_CLOCKWISE_ORDER,
    GameRuleConfig,
    SectorDefinition,
    sectors_partition,
    wheel_fingerprint,
)

EU = GameRuleConfig.default_european()


def _changed(**kwargs):
    return EU.model_copy(update=kwargs)


def test_fingerprint_ignores_everything_but_the_physical_wheel():
    order = EU.clockwise_order
    same = [
        _changed(name="Other name"),
        _changed(clockwise_order=order[10:] + order[:10]),
        _changed(labels=EU.labels[::-1], colours=EU.colours[::-1]),
        _changed(sectors=()),
        _changed(probabilities=tuple([0.02] * 36 + [0.28])),
    ]
    assert {wheel_fingerprint(c) for c in same} == {wheel_fingerprint(EU)}


def test_fingerprint_changes_with_order_direction_colour_or_labels():
    order = EU.clockwise_order
    swapped = (order[1], order[0]) + order[2:]
    colours = ("black",) + EU.colours[1:]
    different = [
        _changed(clockwise_order=swapped),
        _changed(clockwise_order=order[::-1]),
        _changed(colours=colours),
        GameRuleConfig.default_american(),
    ]
    prints = {wheel_fingerprint(c) for c in different}
    assert len(prints) == 4 and wheel_fingerprint(EU) not in prints


def test_game_update_keeps_identity_after_confirmation(ledger):
    a = ledger.sessions.create_session("a", EU, game_name="G", game_version="1.0")
    with pytest.raises(ConfirmationRequired):
        ledger.sessions.create_session("b", EU, game_name="G", game_version="1.1")
    b = ledger.sessions.create_session("b", EU, game_name="G", game_version="1.1", wheel_unchanged_confirmed=True)
    c = ledger.sessions.create_session("c", EU, game_name="G", game_version="1.1")
    assert a.wheel_identity_id == b.wheel_identity_id == c.wheel_identity_id
    assert [s.game_version for s in (a, b, c)] == ["1.0", "1.1", "1.1"]
    audit = ledger.rows("SELECT payload_json FROM audit_events WHERE action = 'game_version_changed'")
    assert len(audit) == 1


def test_physical_change_creates_linked_identity(ledger):
    a = ledger.sessions.create_session("a", EU, wheel_name="W")
    order = EU.clockwise_order
    b = ledger.sessions.create_session("b", _changed(clockwise_order=order[::-1]), wheel_name="W")
    back = ledger.sessions.create_session("c", EU, wheel_name="W")
    assert b.wheel_identity_id != a.wheel_identity_id == back.wheel_identity_id
    assert ledger.rows(f"SELECT predecessor_id FROM wheel_identities WHERE id = {b.wheel_identity_id}") == [
        (a.wheel_identity_id,)
    ]


def test_same_layout_with_other_wheel_name_is_another_wheel(ledger):
    a = ledger.sessions.create_session("a", EU, wheel_name="W1")
    b = ledger.sessions.create_session("b", EU, wheel_name="W2")
    assert a.wheel_identity_id != b.wheel_identity_id


def test_default_sectors_partition_the_wheel_and_are_arcs():
    assert [len(s.labels) for s in EU.sectors] == [17, 12, 8]
    assert sectors_partition(EU)
    ring = EUROPEAN_CLOCKWISE_ORDER * 2
    for sector, arcs in zip(EU.sectors, ([17], [12], [5, 3])):
        start = 0
        for length in arcs:
            arc = sector.labels[start : start + length]
            assert any(ring[i : i + length] == arc for i in range(37)), sector.name
            start += length


def test_overlapping_or_partial_sectors_are_not_a_partition():
    assert not sectors_partition(_changed(sectors=(SectorDefinition(name="a", labels=("0", "1")),)))
    two = (SectorDefinition(name="a", labels=EU.labels), SectorDefinition(name="b", labels=("0",)))
    assert not sectors_partition(_changed(sectors=two))
    assert not sectors_partition(_changed(sectors=()))
