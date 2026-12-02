"""Round detection from a stream of badge readings (decision R7).

One shown result is one round, however many frames show it. Image hashes are never used to tell
rounds apart: a round ends only when the badge is seen to disappear.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from statistics import median

CLEAR, CANDIDATE, WAIT_CLEAR = "CLEAR", "CANDIDATE", "WAIT_CLEAR"
RESULT, CHANGED, UNCONFIRMED, OUTAGE, IMAGE = "RESULT", "CHANGED_WITHOUT_CLEAR", "UNCONFIRMED", "OUTAGE", "IMAGE"


@dataclass(frozen=True, slots=True)
class Reading:
    """What one frame showed. `label` is None when a badge is visible but cannot be read."""

    at: float  # seconds on the source's own clock
    present: bool
    label: str | None = None
    confidence: float = 0.0
    colour: str | None = None
    template: str | None = None
    raw_text: str | None = None


@dataclass(frozen=True, slots=True)
class Candidate:
    """Something the detector reports once: a result, or a reason to ask the user."""

    kind: str
    label: str | None
    confidence: float  # the lowest among the agreeing frames
    colours: tuple[str, ...]
    templates: tuple[str, ...]
    frames: int
    first_at: float
    last_at: float
    raw_text: str | None = None
    suspected_duplicate: bool = False


class RoundDetector:
    """CLEAR -> CANDIDATE -> (confirmed) WAIT_CLEAR -> CLEAR."""

    def __init__(
        self,
        *,
        confirm_frames: int = 3,
        confirm_span: float = 0.6,
        clear_frames: int = 3,
        min_outage: float = 10.0,
        min_round: float = 10.0,
    ) -> None:
        if confirm_frames < 2 or clear_frames < 1:
            raise ValueError("confirm_frames must be at least 2 and clear_frames at least 1.")
        self.confirm_frames, self.confirm_span, self.clear_frames = confirm_frames, confirm_span, clear_frames
        self.min_outage, self.min_round = min_outage, min_round
        self.state = CLEAR
        self._last_at: float | None = None
        self._streak: list[Reading] = []  # consecutive agreeing frames
        self._seen: list[Reading] = []  # every frame with a badge since the last clear
        self._absent = 0
        self._shown: str | None = None  # label confirmed for the badge now on screen
        self._previous: str | None = None  # the last result
        self._last_present: float | None = None
        self._longest_absence = 0.0  # longest unbroken time without a badge since the last result
        self._confirmed_at: deque[float] = deque(maxlen=51)

    @property
    def half_round(self) -> float | None:
        """Half the median time between results, once five rounds were seen."""
        times = list(self._confirmed_at)
        if len(times) < 6:
            return None
        return 0.5 * median(b - a for a, b in zip(times, times[1:]))

    @property
    def outage_after(self) -> float:
        """Silence longer than this may hide a round (decision R5)."""
        return max(self.min_outage, self.half_round or 0.0)

    @property
    def badge_clear(self) -> bool:
        """No result is on screen or being confirmed, so a prediction can be timed as verified."""
        return self.state == CLEAR and self._last_at is not None

    def feed(self, reading: Reading) -> list[Candidate]:
        """Take the next frame and return what, if anything, it completes."""
        events: list[Candidate] = []
        if self._last_at is not None:
            if reading.at < self._last_at:
                raise ValueError("Frames must arrive in time order.")
            if reading.at - self._last_at > self.outage_after:
                events.append(Candidate(OUTAGE, None, 0.0, (), (), 0, self._last_at, reading.at))
                # What is on screen now may be old or new: wait until it has gone.
                self.state, self._shown, self._streak, self._seen, self._absent = WAIT_CLEAR, None, [], [], 0
        self._last_at = reading.at
        if reading.present:
            if self._last_present is not None:
                self._longest_absence = max(self._longest_absence, reading.at - self._last_present)
            self._last_present = reading.at
        if self.state == CLEAR:
            if reading.present:
                self.state, self._absent, self._seen = CANDIDATE, 0, []
                self._streak = []
                self._extend(reading, events)
        elif self.state == CANDIDATE:
            if reading.present:
                self._absent = 0
                self._extend(reading, events)
            else:
                self._absent += 1
                self._streak = []
                if self._absent >= self.clear_frames:
                    if len(self._seen) >= 2:  # a badge came and went unread: never drop it silently
                        events.append(self._summary(UNCONFIRMED, self._seen, agree=False))
                    self.state = CLEAR
        elif reading.present:
            self._absent = 0
            if self._shown is None or reading.label is None or reading.label == self._shown:
                self._streak = []
            else:
                self._grow(reading)
                if self._confirmed():
                    events.append(self._summary(CHANGED, self._streak))
                    self._shown = self._previous = reading.label
                    self._confirmed_at.append(reading.at)
                    self._streak, self._longest_absence = [], 0.0
        else:
            self._absent += 1
            self._streak = []
            if self._absent >= self.clear_frames:
                self.state = CLEAR
        return events

    def _grow(self, reading: Reading) -> None:
        if reading.label is None or (self._streak and self._streak[0].label != reading.label):
            self._streak = []
        if reading.label is not None:
            self._streak.append(reading)

    def _confirmed(self) -> bool:
        streak = self._streak
        return len(streak) >= self.confirm_frames and streak[-1].at - streak[0].at >= self.confirm_span

    def _extend(self, reading: Reading, events: list[Candidate]) -> None:
        self._seen.append(reading)
        self._grow(reading)
        if not self._confirmed():
            return
        label = reading.label
        assert label is not None
        # The same number is a new round only if the table was seen empty for one long stretch;
        # a badge that was merely hidden now and then is the old result seen again.
        window = max(self.min_round, self.half_round or 0.0)
        duplicate = self._previous == label and self._longest_absence < window
        events.append(self._summary(RESULT, self._streak, duplicate=duplicate))
        self.state, self._shown, self._previous = WAIT_CLEAR, label, label
        self._confirmed_at.append(reading.at)
        self._streak, self._seen, self._absent, self._longest_absence = [], [], 0, 0.0

    @staticmethod
    def _summary(kind: str, frames: list[Reading], *, agree: bool = True, duplicate: bool = False) -> Candidate:
        read = [f for f in frames if f.label is not None]
        best = max(read, key=lambda f: f.confidence, default=None)
        return Candidate(
            kind=kind,
            label=frames[0].label if agree else (best.label if best else None),
            confidence=min(f.confidence for f in frames) if agree else (best.confidence if best else 0.0),
            colours=tuple(f.colour for f in frames if f.colour),
            templates=tuple(f.template for f in frames if f.template),
            frames=len(frames),
            first_at=frames[0].at,
            last_at=frames[-1].at,
            raw_text=(frames[-1] if agree else best or frames[-1]).raw_text,
            suspected_duplicate=duplicate,
        )
