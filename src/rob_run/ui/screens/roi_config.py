"""ROI: where the result badge is on the screen, checked on your own screenshot and validated."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLabel, QLineEdit, QSpinBox

from rob_run.capture.pipeline import validate_folder
from rob_run.capture.sources import image_files
from rob_run.ocr.reader import RoiProfile, load_image
from rob_run.ui import dialogs
from rob_run.ui.common import Screen, button, fill_table, make_table, note, selected_key
from rob_run.validation.acceptance import VALIDATION_IMAGES


def to_pixmap(image: np.ndarray, size: int) -> QPixmap:
    """Return a BGR image as a pixmap scaled to fit a square."""
    rgb = np.ascontiguousarray(image[:, :, ::-1])
    picture = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.shape[1] * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(picture).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio)


class RoiConfig(Screen):
    """Set and test the badge rectangle."""

    title = "ROI (badge position)"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.layout_.addWidget(note(
            "1. Load one of your own full-screen screenshots that shows a result badge. 2. Adjust the rectangle until "
            "the preview shows the whole badge and the reading is right. 3. Save it under a name. "
            "The default rectangle fits the game at 1920 x 1080 and 100% display scale."
        ))
        self.frame: np.ndarray | None = None
        self.boxes: dict[str, QSpinBox] = {}
        default = RoiProfile()
        form = QFormLayout()
        for key, label in (("x", "Left"), ("y", "Top"), ("width", "Width"), ("height", "Height")):
            box = QSpinBox()
            box.setRange(0, 10_000)
            box.setValue(getattr(default, key))
            box.valueChanged.connect(self.preview)
            self.boxes[key] = box
            form.addRow(label, box)
        self.name = QLineEdit("Badge")
        form.addRow("Name of this position", self.name)
        self.picture = QLabel("No screenshot loaded")
        self.picture.setMinimumSize(220, 220)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reading = note()
        row = QHBoxLayout()
        row.addLayout(form)
        row.addWidget(self.picture)
        row.addWidget(self.reading, 1)
        self.layout_.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(button("Load a screenshot…", self.load))
        row.addWidget(button("Save this position", self.save))
        row.addWidget(button("Validate the selected position on a folder…", self.validate))
        self.layout_.addLayout(row)
        self.profiles = make_table(["Id", "Name", "Game", "Rectangle", "Screen", "Unseen images", "Wrongly accepted", "Reads without confirmation"])
        self.layout_.addWidget(self.profiles)
        self.layout_.addWidget(note(
            f"Validation: put at least {VALIDATION_IMAGES} screenshots the position was never tuned on into one folder, "
            "each named with its true number first, for example “17 black.png” or “17 black 2.png”. If not one of "
            "them is read wrongly and accepted, readings from recordings and live capture are recorded without your "
            "confirmation. One wrong accepted reading switches that off again."
        ))

    def profile(self) -> RoiProfile:
        """Return the rectangle as typed, for the loaded screenshot's size."""
        size = {} if self.frame is None else {"frame_width": self.frame.shape[1], "frame_height": self.frame.shape[0]}
        return RoiProfile(**{key: box.value() for key, box in self.boxes.items()}, **size)

    def load(self) -> None:
        path = dialogs.pick_file(self, "Screenshot", "Images (*.png *.jpg *.jpeg *.bmp)")
        if path is None:
            return
        frame = load_image(path)
        if frame is None:
            dialogs.warn(self, "This file is not an image.")
            return
        self.frame = frame
        self.preview()

    def preview(self) -> None:
        if self.frame is None:
            return
        profile = self.profile()
        try:
            profile.check()
            badge = profile.crop(self.frame)
        except ValueError as exc:
            self.picture.setPixmap(QPixmap())
            self.reading.setText(str(exc))
            return
        self.picture.setPixmap(to_pixmap(badge, 220))
        reading = self.state.reader.read(badge, 0.0, profile)
        if reading.present:
            self.reading.setText(
                f"Screenshot: {self.frame.shape[1]} x {self.frame.shape[0]}.\nBadge found.\n"
                f"Number read: {reading.label or 'not readable'} (raw text “{reading.raw_text or ''}”).\n"
                f"Confidence: {reading.confidence:.3f}.\nBadge colour: {reading.colour}."
            )
        else:
            self.reading.setText(
                f"Screenshot: {self.frame.shape[1]} x {self.frame.shape[0]}.\nNo badge is recognised in this rectangle."
            )

    def save(self) -> None:
        observation = self.state.observation
        if observation is None:
            return
        profile = self.profile()
        try:
            profile.check()
        except ValueError as exc:
            dialogs.warn(self, str(exc))
            return
        game = self.state.context.settings.default_game
        saved = self.state.attempt(self, observation.save_roi_profile, self.name.text(), game, profile.to_params())
        if saved is not None:
            self.state.notify()

    def validate(self) -> None:
        observation, profile_id, config = self.state.observation, selected_key(self.profiles), self.state.config()
        if observation is None or profile_id is None:
            dialogs.warn(self, "Select a saved position in the list first.")
            return
        if config is None:
            dialogs.warn(self, "Choose a session first, so the wheel's numbers are known.")
            return
        folder = dialogs.pick_folder(self, "Folder with labelled, unseen screenshots")
        if folder is None:
            return
        profile = RoiProfile.from_params(observation.roi_profile(profile_id))
        result = self.state.attempt(
            self, validate_folder, observation, self.state.reader, profile, profile_id, image_files(folder), config
        )
        if result is None:
            return
        dialogs.info(
            self,
            f"Images counted: {result.images}. Read correctly: {result.correct}. Would be accepted: {result.accepted}. "
            f"Wrongly accepted: {result.false_accepts}. Left out: {len(result.skipped)}.\n\n"
            + ("Passed: readings from this position are now recorded without confirmation."
               if result.passed else
               f"Not passed: it needs at least {VALIDATION_IMAGES} counted images and no wrongly accepted one. "
               "Every reading still needs your confirmation.")
            + ("\n\nLeft out:\n" + "\n".join(result.skipped[:10]) if result.skipped else ""),
        )
        self.state.notify()

    def refresh(self) -> None:
        observation = self.state.observation
        rows = []
        if observation:
            for profile_id, name, game in observation.roi_profiles():
                params = observation.roi_profile(profile_id)
                run = observation.latest_validation(profile_id)
                rows.append([
                    profile_id, name, game,
                    f"{params.get('x')}, {params.get('y')}, {params.get('width')} x {params.get('height')}",
                    f"{params.get('frame_width')} x {params.get('frame_height')}",
                    run[0] if run else "not validated", run[1] if run else "",
                    "yes" if run and run[2] else "no, you confirm each reading",
                ])
        fill_table(self.profiles, rows)
