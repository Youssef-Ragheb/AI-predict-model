"""Roulette wheel specifications, configurable pocket ordering, parity, and sectors.

Portions adapted from Roulette-Analytics-Lab:
  https://github.com/Theoneee001/Roulette-Analytics-Lab
  Commit: 288497a426f43fa4d114d55c9350be481e287c73
  Copyright (c) 2026 Jialiang Gong — MIT License.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json

import numpy as np
from numpy.typing import ArrayLike
from pydantic import BaseModel, Field, model_validator


class WheelKind(str, Enum):
    """Supported roulette wheel rule families."""

    EUROPEAN = "european"
    AMERICAN = "american"
    CUSTOM = "custom"


class Parity(str, Enum):
    """Odd/Even classification where zero and double-zero are explicitly excluded."""

    ODD = "odd"
    EVEN = "even"
    ZERO = "zero"


EUROPEAN_CLOCKWISE_ORDER: tuple[str, ...] = (
    "0", "32", "15", "19", "4", "21", "2", "25", "17", "34", "6", "27", "13",
    "36", "11", "30", "8", "23", "10", "5", "24", "16", "33", "1", "20", "14",
    "31", "9", "22", "18", "29", "7", "28", "12", "35", "3", "26",
)

AMERICAN_CLOCKWISE_ORDER: tuple[str, ...] = (
    "0", "28", "9", "26", "30", "11", "7", "20", "32", "17", "5", "22", "34",
    "15", "3", "24", "36", "13", "1", "00", "27", "10", "25", "29", "12", "8",
    "19", "31", "18", "6", "21", "33", "16", "4", "23", "35", "14", "2",
)

_RED_NUMBERS: frozenset[str] = frozenset(
    {
        "1", "3", "5", "7", "9", "12", "14", "16", "18",
        "19", "21", "23", "25", "27", "30", "32", "34", "36",
    }
)


# French racetrack sectors in wheel order (decision R24). They partition the wheel.
EUROPEAN_SECTORS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Voisins du Zéro",
        ("22", "18", "29", "7", "28", "12", "35", "3", "26", "0", "32", "15", "19", "4", "21", "2", "25"),
    ),
    ("Tiers du Cylindre", ("27", "13", "36", "11", "30", "8", "23", "10", "5", "24", "16", "33")),
    ("Orphelins", ("1", "20", "14", "31", "9", "17", "34", "6")),
)


def classify_parity(label: str) -> Parity:
    """Classify a pocket label into ODD, EVEN, or ZERO.

    Zero ('0') and double-zero ('00') are never classified as Odd or Even.
    """
    if label in {"0", "00"}:
        return Parity.ZERO
    try:
        num = int(label)
    except ValueError as exc:
        raise ValueError(f"Cannot determine numeric parity for label '{label}'.") from exc
    if num <= 0:
        return Parity.ZERO
    return Parity.EVEN if num % 2 == 0 else Parity.ODD


def validate_probability_vector(probabilities: ArrayLike, size: int) -> np.ndarray:
    """Validate that probabilities form a finite, non-negative vector summing to 1."""
    values = np.asarray(probabilities, dtype=float)
    if values.shape != (size,):
        raise ValueError(f"Expected {size} pocket probabilities.")
    if np.any(~np.isfinite(values)) or np.any(values < 0):
        raise ValueError("Pocket probabilities must be finite and non-negative.")
    if not np.isclose(values.sum(), 1.0, rtol=0.0, atol=1e-12):
        raise ValueError("Pocket probabilities must sum to one.")
    values.setflags(write=False)
    return values


@dataclass(frozen=True, slots=True)
class Pocket:
    """A labelled roulette pocket with display colour, parity, and wheel index."""

    label: str
    colour: str
    parity: Parity
    wheel_index: int


@dataclass(frozen=True, slots=True)
class WheelSpec:
    """Validated specification of a roulette wheel, its clockwise order, and prior."""

    kind: WheelKind
    labels: tuple[str, ...]
    colours: tuple[str, ...]
    clockwise_order: tuple[str, ...]
    probabilities: np.ndarray

    def __post_init__(self) -> None:
        kind = WheelKind(self.kind)
        labels = tuple(self.labels)
        colours = tuple(self.colours)
        clockwise_order = tuple(self.clockwise_order)

        if len(labels) == 0:
            raise ValueError("Wheel must contain at least one pocket.")
        if len(labels) != len(colours):
            raise ValueError("Wheel labels and colours must have the same size.")
        if len(set(labels)) != len(labels):
            raise ValueError("Wheel labels must be unique.")
        if len(clockwise_order) != len(labels) or set(clockwise_order) != set(labels):
            raise ValueError("clockwise_order must be an exact permutation of labels.")

        probabilities = validate_probability_vector(
            np.array(self.probabilities, dtype=float, copy=True), len(labels)
        )
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "labels", labels)
        object.__setattr__(self, "colours", colours)
        object.__setattr__(self, "clockwise_order", clockwise_order)
        object.__setattr__(self, "probabilities", probabilities)

    @property
    def pockets(self) -> tuple[Pocket, ...]:
        """Return pockets ordered by physical clockwise wheel position."""
        colour_by_label = dict(zip(self.labels, self.colours))
        return tuple(
            Pocket(
                label=label,
                colour=colour_by_label[label],
                parity=classify_parity(label),
                wheel_index=idx,
            )
            for idx, label in enumerate(self.clockwise_order)
        )

    def pocket_index(self, label: str) -> int:
        """Return the physical clockwise index of a pocket label."""
        try:
            return self.clockwise_order.index(label)
        except ValueError as exc:
            raise ValueError(f"Unknown pocket label '{label}'.") from exc


def _standard_labels_and_colours(
    kind: WheelKind,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    kind = WheelKind(kind)
    if kind is WheelKind.EUROPEAN:
        labels = ("0",) + tuple(str(n) for n in range(1, 37))
        order = EUROPEAN_CLOCKWISE_ORDER
    elif kind is WheelKind.AMERICAN:
        labels = ("0", "00") + tuple(str(n) for n in range(1, 37))
        order = AMERICAN_CLOCKWISE_ORDER
    else:
        raise ValueError("Use GameRuleConfig for CUSTOM wheel configurations.")

    colours = tuple(
        "green" if lbl in {"0", "00"} else "red" if lbl in _RED_NUMBERS else "black"
        for lbl in labels
    )
    return labels, colours, order


def make_fair_wheel(
    kind: WheelKind,
    clockwise_order: tuple[str, ...] | None = None,
) -> WheelSpec:
    """Create a uniform-prior WheelSpec for European or American roulette."""
    labels, colours, default_order = _standard_labels_and_colours(kind)
    probabilities = np.full(len(labels), 1.0 / len(labels), dtype=float)
    return WheelSpec(
        kind=WheelKind(kind),
        labels=labels,
        colours=colours,
        clockwise_order=clockwise_order if clockwise_order is not None else default_order,
        probabilities=probabilities,
    )


def make_biased_wheel(
    kind: WheelKind,
    probabilities: ArrayLike,
    clockwise_order: tuple[str, ...] | None = None,
) -> WheelSpec:
    """Create a WheelSpec with an explicit non-uniform probability vector."""
    labels, colours, default_order = _standard_labels_and_colours(kind)
    validated = validate_probability_vector(
        np.array(probabilities, dtype=float, copy=True), len(labels)
    )
    return WheelSpec(
        kind=WheelKind(kind),
        labels=labels,
        colours=colours,
        clockwise_order=clockwise_order if clockwise_order is not None else default_order,
        probabilities=validated,
    )


class SectorDefinition(BaseModel):
    """Configurable named wheel sector composed of valid pocket labels."""

    name: str = Field(min_length=1, max_length=64)
    labels: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_labels(self) -> SectorDefinition:
        if len(set(self.labels)) != len(self.labels):
            raise ValueError(f"Sector '{self.name}' contains duplicate labels.")
        return self


class GameRuleConfig(BaseModel):
    """Validated, serializable roulette rule and wheel-sector configuration."""

    name: str = Field(min_length=1, max_length=128)
    wheel_kind: WheelKind
    labels: tuple[str, ...] = Field(min_length=1)
    colours: tuple[str, ...] = Field(min_length=1)
    clockwise_order: tuple[str, ...] = Field(min_length=1)
    sectors: tuple[SectorDefinition, ...] = Field(default=())
    probabilities: tuple[float, ...] | None = None

    @model_validator(mode="after")
    def _validate_configuration(self) -> GameRuleConfig:
        if len(self.labels) != len(self.colours):
            raise ValueError("labels and colours must have the same length.")
        if len(set(self.labels)) != len(self.labels):
            raise ValueError("labels must be unique.")
        if len(self.clockwise_order) != len(self.labels) or set(self.clockwise_order) != set(self.labels):
            raise ValueError("clockwise_order must be an exact permutation of labels.")

        sector_names = [s.name for s in self.sectors]
        if len(set(sector_names)) != len(sector_names):
            raise ValueError("Sector names must be unique.")

        label_set = set(self.labels)
        for sector in self.sectors:
            unknown = set(sector.labels) - label_set
            if unknown:
                raise ValueError(
                    f"Sector '{sector.name}' references unknown labels: {sorted(unknown)}"
                )

        # Validate parity classification is well-defined for all configured labels.
        for lbl in self.labels:
            classify_parity(lbl)

        if self.probabilities is not None:
            validate_probability_vector(self.probabilities, len(self.labels))

        return self

    def to_wheel_spec(self) -> WheelSpec:
        """Convert this rule configuration into an immutable WheelSpec."""
        probs = (
            np.asarray(self.probabilities, dtype=float)
            if self.probabilities is not None
            else np.full(len(self.labels), 1.0 / len(self.labels), dtype=float)
        )
        return WheelSpec(
            kind=self.wheel_kind,
            labels=self.labels,
            colours=self.colours,
            clockwise_order=self.clockwise_order,
            probabilities=probs,
        )

    def sectors_for_label(self, label: str) -> tuple[str, ...]:
        """Return names of all configured sectors containing the given pocket label."""
        if label not in self.labels:
            raise ValueError(f"Unknown pocket label '{label}'.")
        return tuple(s.name for s in self.sectors if label in s.labels)

    @classmethod
    def default_european(cls, name: str = "Standard European") -> GameRuleConfig:
        """Build a standard 37-pocket European rule configuration."""
        labels, colours, order = _standard_labels_and_colours(WheelKind.EUROPEAN)
        return cls(
            name=name,
            wheel_kind=WheelKind.EUROPEAN,
            labels=labels,
            colours=colours,
            clockwise_order=order,
            sectors=tuple(SectorDefinition(name=n, labels=p) for n, p in EUROPEAN_SECTORS),
        )

    @classmethod
    def default_american(cls, name: str = "Standard American") -> GameRuleConfig:
        """Build a standard 38-pocket American rule configuration."""
        labels, colours, order = _standard_labels_and_colours(WheelKind.AMERICAN)
        return cls(
            name=name,
            wheel_kind=WheelKind.AMERICAN,
            labels=labels,
            colours=colours,
            clockwise_order=order,
        )


def wheel_fingerprint(config: GameRuleConfig) -> str:
    """Hash the physical wheel: labels, colours and clockwise order (decision R4).

    Listing the same wheel from another first pocket gives the same hash; reversing it does not.
    """
    order = list(config.clockwise_order)
    colours = dict(zip(config.labels, config.colours))
    start = order.index(min(order))
    ring = [[label, colours[label]] for label in order[start:] + order[:start]]
    return hashlib.sha256(json.dumps(ring, separators=(",", ":")).encode()).hexdigest()


def sectors_partition(config: GameRuleConfig) -> bool:
    """Return whether the sectors cover every pocket exactly once."""
    covered = [label for sector in config.sectors for label in sector.labels]
    return len(covered) == len(config.labels) and set(covered) == set(config.labels)
