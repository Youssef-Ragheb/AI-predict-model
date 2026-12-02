"""Import: historical results from a CSV file, and screenshots from a folder."""

from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import QApplication, QComboBox, QDateTimeEdit, QFormLayout, QGroupBox, QLineEdit, QVBoxLayout

from rob_run.capture.pipeline import ObservationPipeline
from rob_run.capture.sources import image_files
from rob_run.domain.wheels import GameRuleConfig
from rob_run.importing.csv_import import import_csv
from rob_run.ocr.reader import RoiProfile, load_image
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, note


class ImportData(Screen):
    """Bring in results that were recorded elsewhere."""

    title = "Import"

    def __init__(self, state) -> None:
        super().__init__(state)
        box = QGroupBox("Historical results from a CSV file")
        form = QFormLayout(box)
        self.name = QLineEdit("Imported history")
        self.wheel_kind = QComboBox()
        self.wheel_kind.addItems(["European (0-36)", "American (0, 00, 1-36)"])
        self.wheel_name = QLineEdit("Main wheel")
        self.game = QLineEdit(state.context.settings.default_game)
        self.started = QDateTimeEdit(QDateTime.currentDateTime().addDays(-1))
        self.started.setCalendarPopup(True)
        for label, widget in (
            ("Session name", self.name), ("Wheel type", self.wheel_kind), ("Wheel or table", self.wheel_name),
            ("Game", self.game), ("When the results began (your local time)", self.started),
        ):
            form.addRow(label, widget)
        form.addRow(note(
            "The file needs one column named “result”, oldest first: a number, MISSED for one missed spin, or GAP "
            "for an unknown number of missed spins. The file becomes one closed session marked as imported. "
            "Imported results train the models but are never scored as predictions."
        ))
        form.addRow(button("Choose a CSV file and import…", self.import_file))
        self.layout_.addWidget(box)

        box = QGroupBox("Screenshots from a folder")
        inner = QVBoxLayout(box)
        self.profiles = QComboBox()
        inner.addWidget(self.profiles)
        inner.addWidget(note(
            "Each screenshot that shows a result badge becomes one item in the Review Queue of the current session, "
            "in file-name order. Nothing is recorded until you confirm it. Only the small badge crop is kept."
        ))
        inner.addWidget(button("Choose a folder and read the screenshots…", self.import_folder))
        self.progress = note()
        inner.addWidget(self.progress)
        self.layout_.addWidget(box)
        self.layout_.addStretch(1)

    def refresh(self) -> None:
        self.profiles.clear()
        if self.state.observation:
            for profile_id, name, game in self.state.observation.roi_profiles():
                self.profiles.addItem(f"{name} ({game})", profile_id)

    def import_file(self) -> None:
        path = dialogs.pick_file(self, "CSV file", "CSV files (*.csv);;All files (*)")
        if path is None:
            return
        european = self.wheel_kind.currentIndex() == 0
        config = GameRuleConfig.default_european() if european else GameRuleConfig.default_american()
        started = datetime.fromtimestamp(self.started.dateTime().toSecsSinceEpoch(), tz=timezone.utc)
        session_id = self.state.attempt(
            self, import_csv, self.state.context.factory, path, config,
            name=self.name.text(), event_started_at=started,
            wheel_name=self.wheel_name.text() or None, game_name=self.game.text() or "Unspecified",
        )
        if session_id is not None:
            dialogs.info(self, f"Imported as session {session_id}.")
            self.state.notify()

    def import_folder(self) -> None:
        observation, profile_id = self.state.observation, self.profiles.currentData()
        if self.state.session_id is None or observation is None:
            dialogs.warn(self, NO_SESSION)
            return
        if profile_id is None:
            dialogs.warn(self, "Save a badge position on the ROI screen first.")
            return
        folder = dialogs.pick_folder(self, "Folder with screenshots")
        if folder is None:
            return
        profile = self.state.attempt(self, lambda: RoiProfile.from_params(observation.roi_profile(profile_id)))
        capture = profile and self.state.attempt(
            self, observation.start_capture, self.state.session_id, "image", roi_profile_id=profile_id,
            description=folder.name,
        )
        if capture is None:
            return
        pipeline = ObservationPipeline(observation, self.state.reader, profile, capture)
        files = image_files(folder)
        queued = empty = unreadable = 0
        self.setEnabled(False)
        try:
            for index, path in enumerate(files, start=1):
                frame = load_image(path)
                try:
                    sent = None if frame is None else pipeline.import_image(frame)
                except ValueError:
                    frame, sent = None, None
                if frame is None:
                    unreadable += 1
                elif sent is None:
                    empty += 1
                else:
                    queued += 1
                self.progress.setText(f"{index} of {len(files)} files read…")
                QApplication.processEvents()
        except Exception as exc:  # noqa: BLE001
            dialogs.warn(self, f"Reading stopped: {exc}")
        finally:
            self.setEnabled(True)
        self.progress.setText(
            f"{queued} results wait in the Review Queue. {empty} screenshots showed no badge. "
            f"{unreadable} files were not usable (not an image, or another screen size than the badge position)."
        )
        self.state.notify()
