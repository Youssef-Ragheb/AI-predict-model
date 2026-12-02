"""Model Training: fit a new model version from the wheel's real history. Training never promotes."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout

from rob_run.backtesting.walk_forward import Cancelled
from rob_run.learning.training import read_training_data, save_training, train_calibration, train_logistic, training_due
from rob_run.reporting import queries
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, start_task


class Training(Screen):
    """Create trained model versions for the current wheel."""

    title = "Model Training"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.layout_.addWidget(note(
            "The current model learns from every recorded result by itself; nothing needs to be started for that. "
            "Here you can fit an additional model on the wheel's history. A trained model changes nothing until you "
            "register it as a challenger and it wins its comparison (Champion / Challenger)."
        ))
        self.status = note()
        self.layout_.addWidget(self.status)
        row = QHBoxLayout()
        self.buttons = [
            button("Train logistic model", lambda: self.train("logistic")),
            button("Train calibrated EWMA", lambda: self.train("calibration")),
        ]
        self.cancel_button = button("Cancel", self.cancel)
        self.cancel_button.setEnabled(False)
        for item in (*self.buttons, self.cancel_button):
            row.addWidget(item)
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.versions = make_table(["Id", "Model", "Version", "Trained here", "Created"])
        self.layout_.addWidget(self.versions)
        self._task = None

    def refresh(self) -> None:
        factory, wheel = self.state.context.factory, self.state.wheel_id()
        if factory is None:
            return
        if wheel is None:
            self.status.setText(NO_SESSION)
        elif self._task is None:
            drift = wheel in self.state.context.learning.drift_alarms()
            size = read_training_data(factory, wheel).sample_size
            due = training_due(factory, wheel, drift=drift)
            self.status.setText(
                f"This wheel has {size} real results. " + (f"Training is suggested: {due}." if due else "No training is due.")
            )
        fill_table(
            self.versions,
            [[m.id, m.name, m.version, m.trained, f"{m.created_at:%Y-%m-%d %H:%M}"] for m in queries.model_versions(factory)],
        )

    def train(self, kind: str) -> None:
        factory, wheel = self.state.context.factory, self.state.wheel_id()
        if factory is None or wheel is None:
            dialogs.warn(self, NO_SESSION)
            return
        data = read_training_data(factory, wheel)

        def work(should_cancel):
            if kind == "logistic":
                return train_logistic(data)
            return train_calibration(data, should_cancel=should_cancel)

        for item in self.buttons:
            item.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText(f"Training on {data.sample_size} results…")
        self._task = start_task(work, lambda trained: self._done(data, trained), self._failed)

    def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()

    def _finish(self) -> None:
        self._task = None
        for item in self.buttons:
            item.setEnabled(True)
        self.cancel_button.setEnabled(False)

    def _failed(self, error: BaseException) -> None:
        self._finish()
        self.refresh()
        if not isinstance(error, Cancelled):
            dialogs.warn(self, str(error))

    def _done(self, data, trained) -> None:
        self._finish()
        version = self.state.attempt(
            self, save_training, self.state.context.factory, data, trained,
            f"requested by {self.state.context.settings.user_name}",
        )
        if version is not None:
            dialogs.info(self, f"Stored as model version {version}. It is not in use until it is promoted.")
        self.state.notify()
