"""Data Management: backups, restore, integrity check, export and the diagnostics file."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout

from rob_run.reporting import queries
from rob_run.runtime import bootstrap
from rob_run.runtime.diagnostics import write_bundle
from rob_run.runtime.logs import LOGGER
from rob_run.storage.backup import create_backup, list_backups, restore_backup
from rob_run.storage.integrity import check_database
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, selected_key


class DataManagement(Screen):
    """Everything about the stored data. It also works when the database cannot be opened."""

    title = "Data Management"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.status = note()
        self.layout_.addWidget(self.status)
        row = QHBoxLayout()
        for text, slot in (
            ("Back up now", self.backup), ("Restore the selected backup…", self.restore),
            ("Restore from a file…", self.restore_file), ("Check the database", self.check),
        ):
            row.addWidget(button(text, slot))
        self.layout_.addLayout(row)
        self.backups = make_table(["File", "Kind", "Created (UTC)", "Data version", "Size (MB)"])
        self.layout_.addWidget(self.backups)
        self.layout_.addWidget(note(
            "A backup is one ZIP file with the database and the badge pictures. One is made automatically each day "
            "and before every upgrade or restore. A restore first backs up the current data, so it can be undone. "
            "Copy backups to another drive to protect them from a disk failure."
        ))
        row = QHBoxLayout()
        for text, slot in (
            ("Export the current session as CSV…", self.export),
            ("Write a diagnostics file…", self.diagnostics),
            ("Open the data folder", self.open_folder),
        ):
            row.addWidget(button(text, slot))
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.layout_.addWidget(note(
            "The diagnostics file holds versions, counts and logs, with your user folder name removed. It contains "
            "no results, pictures or names, and it is never sent anywhere by this program."
        ))

    def refresh(self) -> None:
        context = self.state.context
        paths = context.paths
        if context.usable:
            text = f"The database is in use: {paths.database}"
        else:
            text = (
                "THE DATABASE CANNOT BE USED:\n• " + "\n• ".join(context.problems)
                + "\n\nNothing was changed. Restore a backup below; the unusable file is kept."
            )
        if context.warnings:
            text += "\n" + "\n".join(context.warnings)
        self.status.setText(text)
        fill_table(
            self.backups,
            [
                [str(b.path), b.kind, f"{b.created_at:%Y-%m-%d %H:%M}", b.schema, f"{b.path.stat().st_size / 1e6:.2f}"]
                for b in list_backups(paths.backups)
            ],
        )
        for row in range(self.backups.rowCount()):  # show the name; the full path stays as key and tip
            item = self.backups.item(row, 0)
            item.setText(Path(item.text()).name)

    def backup(self) -> None:
        context = self.state.context
        if not context.usable:
            dialogs.warn(self, "The database cannot be backed up while it is unusable.")
            return
        made = self.state.attempt(
            self, create_backup, context.paths.database, context.paths.backups, kind="manual",
            evidence=context.paths.evidence,
        )
        if made is not None:
            dialogs.info(self, f"Backup written and verified:\n{made.path}")
        self.refresh()

    def restore(self) -> None:
        key = selected_key(self.backups)
        if key is None:
            dialogs.warn(self, "Select a backup first.")
            return
        self._restore(key)

    def restore_file(self) -> None:
        path = dialogs.pick_file(self, "Backup file", "Backups (*.zip)")
        if path is not None:
            self._restore(str(path))

    def _restore(self, archive: str) -> None:
        context = self.state.context
        if not dialogs.ask(
            self,
            f"Replace all current data with this backup?\n{archive}\n\nThe current data is backed up first.",
        ):
            return
        self.state.stop_sources.emit()
        bootstrap.close_database(context)
        kept = None
        try:
            kept = restore_backup(Path(archive), context.paths.database, context.paths.backups, evidence=context.paths.evidence)
            message = "The backup was restored."
        except Exception as exc:  # noqa: BLE001 - the current database is untouched
            LOGGER.error("Restore refused: %s", type(exc).__name__)
            message = f"Nothing was restored: {exc}"
        bootstrap.open_database(context)
        self.state.attach()
        if kept is not None:
            message += f"\nThe previous, damaged database is kept in:\n{kept}"
        dialogs.info(self, message)
        self.state.notify()

    def check(self) -> None:
        path = self.state.context.paths.database
        problems = check_database(path, full=True)
        if problems:
            dialogs.warn(self, "Problems found:\n• " + "\n• ".join(problems))
        else:
            dialogs.info(self, "The full check found no problems: structure, references and protection rules are intact.")

    def export(self) -> None:
        factory, session = self.state.context.factory, self.state.session()
        if factory is None or session is None:
            dialogs.warn(self, NO_SESSION)
            return
        path = dialogs.save_file(self, "Export", f"session-{session.id}.csv", "CSV (*.csv)")
        if path is None:
            return
        count = self.state.attempt(self, queries.export_session_csv, factory, session.id, path)
        if count is not None:
            dialogs.info(self, f"{count} spins written to\n{path}")

    def diagnostics(self) -> None:
        default = f"rob-run-diagnostics-{datetime.now():%Y%m%d-%H%M}.zip"
        path = dialogs.save_file(self, "Diagnostics file", default, "ZIP (*.zip)")
        if path is None:
            return
        if self.state.attempt(self, write_bundle, self.state.context.paths, path) is not None:
            dialogs.info(self, f"Written to\n{path}")

    def open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.state.context.paths.root)))
