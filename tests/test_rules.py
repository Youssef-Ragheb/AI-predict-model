"""Tests for GameRuleConfig and SectorDefinition validation."""

import pytest
from pydantic import ValidationError

from rob_run.domain.wheels import GameRuleConfig, SectorDefinition, WheelKind


def test_default_rule_configs() -> None:
    eu = GameRuleConfig.default_european()
    am = GameRuleConfig.default_american()
    assert len(eu.to_wheel_spec().pockets) == 37
    assert len(am.to_wheel_spec().pockets) == 38


def test_sector_definitions_and_lookup() -> None:
    cfg = GameRuleConfig.default_european().model_copy(
        update={
            "sectors": (
                SectorDefinition(name="Tiers", labels=("27", "13", "36", "11", "30", "8")),
                SectorDefinition(name="Zero", labels=("0", "32", "26")),
            )
        }
    )
    assert cfg.sectors_for_label("0") == ("Zero",)
    assert cfg.sectors_for_label("27") == ("Tiers",)
    assert cfg.sectors_for_label("1") == ()


def test_invalid_sector_labels_rejected() -> None:
    base = GameRuleConfig.default_european()
    with pytest.raises(ValidationError, match="unknown labels"):
        GameRuleConfig(
            name="Bad Sector",
            wheel_kind=WheelKind.EUROPEAN,
            labels=base.labels,
            colours=base.colours,
            clockwise_order=base.clockwise_order,
            sectors=(SectorDefinition(name="Invalid", labels=("00",)),),
        )


def test_duplicate_sector_names_rejected() -> None:
    base = GameRuleConfig.default_european()
    with pytest.raises(ValidationError, match="unique"):
        GameRuleConfig(
            name="Dup Sector",
            wheel_kind=WheelKind.EUROPEAN,
            labels=base.labels,
            colours=base.colours,
            clockwise_order=base.clockwise_order,
            sectors=(
                SectorDefinition(name="A", labels=("0",)),
                SectorDefinition(name="A", labels=("1",)),
            ),
        )
