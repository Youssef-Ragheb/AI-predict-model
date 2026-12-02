"""Observation integrity: conditions that could make a fair wheel look biased."""

from __future__ import annotations

from dataclasses import dataclass

MAX_MISSED_SHARE = 0.005


@dataclass(frozen=True, slots=True)
class Integrity:
    """Counts of one wheel's real slots and open problems."""

    slots: int
    missed: int  # missed spins and gaps
    open_items: int  # unresolved slots and review items
    drift_alarm: bool = False

    @property
    def missed_share(self) -> float:
        """Share of slots without a result (a gap counts as at least one spin)."""
        return self.missed / self.slots if self.slots else 0.0

    def failures(self) -> list[str]:
        """Return the failed integrity conditions."""
        failed = []
        if self.missed_share > MAX_MISSED_SHARE:
            failed.append(f"missed spins are {self.missed_share:.2%} of slots (limit {MAX_MISSED_SHARE:.1%})")
        if self.open_items:
            failed.append(f"{self.open_items} spins still need review")
        if self.drift_alarm:
            failed.append("a drift alarm is active")
        return failed
