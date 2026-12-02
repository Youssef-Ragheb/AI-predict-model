"""Settings: preferences, and what this version can and cannot do with the screen."""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLineEdit, QSpinBox

import rob_run
from rob_run.capture import permission
from rob_run.runtime.settings import Settings, save_settings
from rob_run.storage.repositories import SqlAlchemyUnitOfWork
from rob_run.ui import dialogs
from rob_run.ui.common import Screen, button, note

FDR = {"by": "Benjamini-Yekutieli (stricter, default)", "bh": "Benjamini-Hochberg"}


class SettingsScreen(Screen):
    """Preferences. Nothing here can switch on capture of a game."""

    title = "Settings"

    def __init__(self, state) -> None:
        super().__init__(state)
        form = QFormLayout()
        self.user_name = QLineEdit()
        self.default_game = QLineEdit()
        self.high_contrast = QCheckBox("High-contrast colours")
        self.rolling_window = QSpinBox()
        self.rolling_window.setRange(10, 5000)
        self.fdr = QComboBox()
        for key, label in FDR.items():
            self.fdr.addItem(label, key)
        self.auto_generate = QCheckBox("During live capture, save a forecast automatically when the badge has gone")
        form.addRow("Your name (stored with corrections and confirmations)", self.user_name)
        form.addRow("Default game name", self.default_game)
        form.addRow("", self.high_contrast)
        form.addRow("Rolling window of the Statistical Lab (spins)", self.rolling_window)
        form.addRow("Adjustment for many tests", self.fdr)
        form.addRow("", self.auto_generate)
        self.toggle_key = QCheckBox("The Insert key shows and hides this window, also while another program is in front")
        form.addRow("", self.toggle_key)
        self.layout_.addLayout(form)
        self.layout_.addWidget(button("Save settings", self.save))
        self.capture = note()
        self.layout_.addWidget(self.capture)
        self.layout_.addWidget(note(
            f"ROB RUN Intelligence {rob_run.__version__}. This program only looks at pictures of the screen and at what "
            "you type. It never reads the game's memory or network traffic, never sends input to the game and never "
            "places bets. All data stays on this computer. A roulette wheel that works as designed cannot be "
            "predicted; the program reports an advantage only if saved forecasts prove one."
        ))
        self.layout_.addStretch(1)
        self._loaded = False

    def refresh(self) -> None:
        context = self.state.context
        if not self._loaded:
            settings = context.settings
            self.user_name.setText(settings.user_name)
            self.default_game.setText(settings.default_game)
            self.high_contrast.setChecked(settings.high_contrast)
            self.rolling_window.setValue(settings.rolling_window)
            self.fdr.setCurrentIndex(max(0, self.fdr.findData(settings.fdr_method)))
            self.auto_generate.setChecked(settings.auto_generate)
            self.toggle_key.setChecked(settings.toggle_key)
            self._loaded = True
        lines = []
        if not permission.LIVE_CAPTURE_AVAILABLE:
            lines.append(
                "Live capture is switched off in this version. It is switched on only after the game's owner or rules "
                "are confirmed to permit capturing the screen. Recordings, screenshots, CSV files and manual entry "
                "do not need it."
            )
        if context.factory is not None:
            with SqlAlchemyUnitOfWork(context.factory, read_only=True) as uow:
                stated = permission.current_permission(uow.db, context.settings.default_game)
            if stated is None:
                lines.append(f"No capture permission is recorded for “{context.settings.default_game}”.")
            else:
                lines.append(
                    f"Recorded for “{stated.game_name}”: capture {'permitted' if stated.granted else 'not permitted'} "
                    f"({stated.basis}; {stated.confirmed_by}, {stated.created_at:%Y-%m-%d})."
                )
        self.capture.setText("\n".join(lines))

    def save(self) -> None:
        context = self.state.context
        try:
            settings = Settings(
                user_name=self.user_name.text().strip(),
                default_game=self.default_game.text().strip(),
                high_contrast=self.high_contrast.isChecked(),
                rolling_window=self.rolling_window.value(),
                fdr_method=self.fdr.currentData(),
                auto_generate=self.auto_generate.isChecked(),
                toggle_key=self.toggle_key.isChecked(),
            )
        except ValueError:
            dialogs.warn(self, "Your name and the game name must not be empty (at most 64 and 128 characters).")
            return
        try:
            save_settings(context.paths.settings, settings)
        except OSError as exc:
            dialogs.warn(self, f"The settings could not be saved: {exc}")
            return
        context.settings = settings
        self.state.restyle.emit()
        self.state.notify()
