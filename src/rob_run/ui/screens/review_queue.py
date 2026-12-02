"""Review Queue: detected results that need you, most serious reason first."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit

from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, selected_key
from rob_run.validation import acceptance as acc

REASONS = {
    acc.COLOUR_CONFLICT: "The badge colour does not fit the number read",
    acc.CAPTURE_OUTAGE: "The source was interrupted: spins may have been missed",
    acc.MISSED_TRANSITION: "A badge changed or left without a confirmed reading",
    acc.UNCERTAIN_OCR: "The number could not be read with confidence",
    acc.SUSPECTED_DUPLICATE: "Possibly the same result seen again",
    acc.CONFIRMATION_REQUIRED: "Reading needs your confirmation",
}


class ReviewQueue(Screen):
    """Confirm, correct or dismiss what the observation found."""

    title = "Review Queue"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.summary = note()
        self.layout_.addWidget(self.summary)
        self.table = make_table(["Id", "Why", "Read as", "Confidence", "Colours seen", "Frames"])
        self.table.itemSelectionChanged.connect(self._show)
        self.layout_.addWidget(self.table)
        self.crop = QLabel()
        self.crop.setMinimumSize(200, 200)
        self.crop.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label = QLineEdit()
        self.label.setPlaceholderText("number shown")
        self.label.setMaximumWidth(140)
        self.label.returnPressed.connect(self.confirm)
        row = QHBoxLayout()
        row.addWidget(self.crop)
        row.addWidget(self.label)
        row.addWidget(button("Confirm this number (Enter)", self.confirm))
        row.addWidget(button("Result unreadable: missed spin", self.missed))
        row.addWidget(button("Not a new result", self.dismiss))
        row.addStretch(1)
        self.layout_.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(note("For an interruption:"))
        row.addWidget(button("No spin was missed", lambda: self.outage(0)))
        row.addWidget(button("A known number was missed…", lambda: self.outage(-1)))
        row.addWidget(button("I do not know (gap)", lambda: self.outage(None)))
        row.addStretch(1)
        self.layout_.addLayout(row)
        self._items: dict[int, object] = {}

    def refresh(self) -> None:
        observation, session_id = self.state.observation, self.state.session_id
        if observation is None or session_id is None:
            self.summary.setText(NO_SESSION)
            fill_table(self.table, [])
            return
        items = observation.queue(session_id)
        self._items = {item.id: item for item in items}
        waiting = observation.waiting(session_id)
        self.summary.setText(
            f"{len(items)} items need you; {waiting} detected results are not recorded yet. Results are recorded in the "
            "order they were seen, so an answered item waits until every earlier one is answered. No prediction is "
            "saved while anything waits here."
        )
        fill_table(
            self.table,
            [
                [i.id, REASONS.get(i.reason, i.reason), i.label, i.confidence,
                 ", ".join(sorted(set(i.details.get("colours") or []))), i.details.get("frames")]
                for i in items
            ],
        )
        if items:
            self.table.selectRow(0)
        else:
            self.crop.setPixmap(QPixmap())
            self.label.clear()

    def _show(self) -> None:
        item = self._items.get(selected_key(self.table))
        self.crop.setPixmap(QPixmap())
        if item is None:
            return
        self.label.setText(item.label or "")
        self.label.selectAll()
        if item.crop:
            picture = QPixmap(str(self.state.context.paths.evidence / item.crop))
            if not picture.isNull():
                self.crop.setPixmap(picture.scaled(200, 200, Qt.AspectRatioMode.KeepAspectRatio))

    def _act(self, action, *args, **kwargs) -> None:
        key = selected_key(self.table)
        if key is None:
            dialogs.warn(self, "Select an item first.")
            return
        self.state.attempt(self, action, key, *args, author=self.state.context.settings.user_name, **kwargs)
        self.state.notify()

    def confirm(self) -> None:
        text = self.label.text().strip()
        if not text:
            dialogs.warn(self, "Type the number the badge shows.")
            return
        self._act(self.state.observation.confirm, text)

    def missed(self) -> None:
        self._act(self.state.observation.mark_missed)

    def dismiss(self) -> None:
        self._act(self.state.observation.dismiss)

    def outage(self, missed: int | None) -> None:
        if missed == -1:
            missed = dialogs.ask_int(self, "Interruption", "How many spins were missed?", 1, 1, 1000)
            if missed is None:
                return
        self._act(self.state.observation.answer_outage, missed)
