"""Manual Entry: type results, missed spins and gaps, and correct a recorded result."""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QPushButton

from rob_run.reporting import queries
from rob_run.runtime.settings import save_settings
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, POCKET_COLOURS, Screen, button, fill_table, make_table, note, selected_key


class ManualEntry(Screen):
    """A number pad for the current session."""

    title = "Manual Entry"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.hint = note()
        self.layout_.addWidget(self.hint)
        self.pad = QGridLayout()
        self.layout_.addLayout(self.pad)
        self.buttons: dict[str, QPushButton] = {}
        self._labels: tuple[str, ...] = ()
        self.auto = QCheckBox("Save a prediction for the next spin automatically after each result")
        self.auto.setChecked(state.context.settings.auto_generate)
        self.auto.toggled.connect(self._set_auto)
        row = QHBoxLayout()
        row.addWidget(button("Missed spin", self.missed, "A spin happened but its result is not known."))
        row.addWidget(button("Gap (unknown number missed)", self.gap))
        row.addWidget(button("Correct selected result…", self.correct))
        self.layout_.addLayout(row)
        self.layout_.addWidget(self.auto)
        self.recent = make_table(["Spin", "Kind", "Result", "Source", "Corrected"])
        self.layout_.addWidget(self.recent)
        self._outcomes: dict[int, int | None] = {}

    def _set_auto(self, value: bool) -> None:
        settings = self.state.context.settings
        settings.auto_generate = value
        save_settings(self.state.context.paths.settings, settings)

    def _build_pad(self, config) -> None:
        if config.labels == self._labels:
            return
        while self.pad.count():
            self.pad.takeAt(0).widget().deleteLater()
        self.buttons.clear()
        self._labels = config.labels
        colours = dict(zip(config.labels, config.colours))
        ordered = sorted(config.labels, key=lambda v: (v != "0", v != "00", int(v)))
        for index, label in enumerate(ordered):
            item = QPushButton(label)
            item.setMinimumHeight(38)
            item.setStyleSheet(
                f"background-color: {POCKET_COLOURS.get(colours[label], '#444')}; color: white; font-weight: bold;"
            )
            item.clicked.connect(lambda _checked=False, value=label: self.record(value))
            self.pad.addWidget(item, index // 10, index % 10)
            self.buttons[label] = item

    def refresh(self) -> None:
        session, config = self.state.session(), self.state.config()
        if session is None or config is None:
            self.hint.setText(NO_SESSION)
            fill_table(self.recent, [])
            return
        self._build_pad(config)
        self.hint.setText(
            f"Session “{session.name}” is {session.status.value}. Results typed here are marked as entered by hand."
        )
        slots = queries.session_slots(self.state.context.factory, session.id, limit=50)
        self._outcomes = {s.sequence_index: s.outcome_id for s in slots}
        fill_table(self.recent, [[s.sequence_index, s.kind, s.label, s.source, s.corrected] for s in slots])

    def _after(self, done: object) -> None:
        if done is not None and self.auto.isChecked():
            self.state.predict(self)
        self.state.notify()

    def record(self, label: str) -> None:
        if self.state.session_id is None:
            dialogs.warn(self, NO_SESSION)
            return
        sessions = self.state.context.sessions
        self._after(self.state.attempt(self, sessions.record_manual_spin, self.state.session_id, label))

    def missed(self) -> None:
        if self.state.session_id is not None:
            sessions = self.state.context.sessions
            self._after(self.state.attempt(self, sessions.record_missed, self.state.session_id, "missed, entered by hand"))

    def gap(self) -> None:
        if self.state.session_id is not None:
            sessions = self.state.context.sessions
            self._after(self.state.attempt(self, sessions.declare_gap, self.state.session_id, "gap, entered by hand"))

    def correct(self) -> None:
        outcome_id = self._outcomes.get(selected_key(self.recent))
        if outcome_id is None:
            dialogs.warn(self, "Select a recorded result in the list first.")
            return
        label = dialogs.ask_text(self, "Correct a result", "The right result:")
        reason = dialogs.ask_text(self, "Correct a result", "Reason:", "typing error") if label else None
        if label is None or reason is None:
            return
        self.state.attempt(
            self, self.state.context.sessions.correct_outcome, outcome_id, label, reason=reason,
            author=self.state.context.settings.user_name,
        )
        self.state.notify()
