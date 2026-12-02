"""Shared widgets and helpers of the screens."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
import threading
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

NO_SESSION = "Choose or create a session on the Live Session screen first."
POCKET_COLOURS = {"red": "#b3261e", "black": "#1f1f1f", "green": "#1b7a2f"}


class Screen(QWidget):
    """One page of the main window."""

    title = ""

    def __init__(self, state: Any) -> None:
        super().__init__()
        self.state = state
        self.layout_ = QVBoxLayout(self)
        heading = QLabel(self.title)
        heading.setObjectName("heading")
        self.layout_.addWidget(heading)

    def refresh(self) -> None:
        """Reload what the page shows."""


def button(text: str, slot: Callable[[], Any], tip: str = "") -> QPushButton:
    """Return a button wired to a slot."""
    item = QPushButton(text)
    item.clicked.connect(lambda _checked=False: slot())
    if tip:
        item.setToolTip(tip)
    return item


def note(text: str = "") -> QLabel:
    """Return a wrapping, selectable label."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def make_table(headers: Sequence[str]) -> QTableWidget:
    """Return a read-only table that selects whole rows."""
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(list(headers))
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    return table


def fill_table(table: QTableWidget, rows: Iterable[Sequence[Any]]) -> None:
    """Replace the rows of a table. The first cell keeps the row's own first value as user data."""
    rows = list(rows)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = QTableWidgetItem(fmt(value))
            item.setToolTip(item.text())  # long cells are cut off; the tip shows all of it
            if c == 0:
                item.setData(Qt.ItemDataRole.UserRole, value)
            table.setItem(r, c, item)


def selected_key(table: QTableWidget) -> Any:
    """Return the first value of the selected row, or None."""
    row = table.currentRow()
    item = table.item(row, 0) if row >= 0 else None
    return item.data(Qt.ItemDataRole.UserRole) if item else None


def table_text(table: QTableWidget) -> list[list[str]]:
    """Return what a table shows (used by tests)."""
    return [
        [table.item(r, c).text() if table.item(r, c) else "" for c in range(table.columnCount())]
        for r in range(table.rowCount())
    ]


def fmt(value: Any) -> str:
    """Format a cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def percent(value: float | None) -> str:
    """Format a share."""
    return "" if value is None else f"{100 * value:.2f}%"


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(object)


class Task(QRunnable):
    """A calculation outside the interface thread. It must not touch widgets or shared services."""

    def __init__(self, work: Callable[[Callable[[], bool]], Any]) -> None:
        super().__init__()
        self._work = work
        self._cancel = threading.Event()
        self.signals = _Signals()

    def cancel(self) -> None:
        """Ask the calculation to stop."""
        self._cancel.set()

    def run(self) -> None:
        """Run the work and report its result or its error."""
        try:
            result = self._work(self._cancel.is_set)
        except BaseException as exc:  # noqa: BLE001 - reported to the screen
            self.signals.failed.emit(exc)
        else:
            self.signals.done.emit(result)


def start_task(
    work: Callable[[Callable[[], bool]], Any], done: Callable[[Any], None], failed: Callable[[BaseException], None]
) -> Task:
    """Run `work(should_cancel)` in the background; `done` or `failed` is called in the interface thread."""
    task = Task(work)
    task.setAutoDelete(False)  # the screen keeps it, so its signals outlive the run
    task.signals.done.connect(done)
    task.signals.failed.connect(failed)
    QThreadPool.globalInstance().start(task)
    return task
