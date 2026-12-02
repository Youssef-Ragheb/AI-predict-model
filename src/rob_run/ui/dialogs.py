"""Every modal question in one place, so tests can answer for the user."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QWidget


def info(parent: QWidget | None, text: str) -> None:
    """Show a message."""
    QMessageBox.information(parent, "ROB RUN Intelligence", text)


def warn(parent: QWidget | None, text: str) -> None:
    """Show a problem."""
    QMessageBox.warning(parent, "ROB RUN Intelligence", text)


def ask(parent: QWidget | None, text: str) -> bool:
    """Ask a yes/no question; No is the default."""
    answer = QMessageBox.question(
        parent, "ROB RUN Intelligence", text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes


def ask_text(parent: QWidget | None, title: str, label: str, default: str = "") -> str | None:
    """Ask for a line of text; None if cancelled or empty."""
    text, ok = QInputDialog.getText(parent, title, label, text=default)
    return text.strip() if ok and text.strip() else None


def ask_int(parent: QWidget | None, title: str, label: str, value: int, low: int, high: int) -> int | None:
    """Ask for a whole number; None if cancelled."""
    number, ok = QInputDialog.getInt(parent, title, label, value, low, high)
    return number if ok else None


def ask_choice(parent: QWidget | None, title: str, label: str, items: list[str]) -> str | None:
    """Ask the user to pick one item; None if cancelled."""
    item, ok = QInputDialog.getItem(parent, title, label, items, 0, False)
    return item if ok else None


def pick_file(parent: QWidget | None, title: str, pattern: str) -> Path | None:
    """Ask for an existing file."""
    name, _ = QFileDialog.getOpenFileName(parent, title, "", pattern)
    return Path(name) if name else None


def pick_folder(parent: QWidget | None, title: str) -> Path | None:
    """Ask for an existing folder."""
    name = QFileDialog.getExistingDirectory(parent, title)
    return Path(name) if name else None


def save_file(parent: QWidget | None, title: str, default: str, pattern: str) -> Path | None:
    """Ask where to save a file."""
    name, _ = QFileDialog.getSaveFileName(parent, title, default, pattern)
    return Path(name) if name else None
