"""Champion / Challenger: which model forecasts, fair comparisons, promotion, rollback and drift."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QHBoxLayout

from rob_run.prediction.predictors import PREDICTORS
from rob_run.reporting import queries
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, selected_key


class Champion(Screen):
    """Model governance for the current wheel. Every change needs your confirmation and can be undone."""

    title = "Champion / Challenger"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.status = note()
        self.layout_.addWidget(self.status)
        self.candidates = QComboBox()
        row = QHBoxLayout()
        row.addWidget(self.candidates, 1)
        row.addWidget(button("Register as challenger", self.register))
        self.layout_.addLayout(row)
        self.layout_.addWidget(note(
            "A challenger forecasts silently beside the champion for 2,000 spins. The comparison can be looked at "
            "once. Winning it shows the challenger forecasts better than the champion; it does not show an edge "
            "over the theoretical wheel."
        ))
        self.comparisons = make_table(["Id", "Challenger", "Shadow spins", "Needed", "Looked at", "Passed", "Promoted"])
        self.layout_.addWidget(self.comparisons)
        row = QHBoxLayout()
        row.addWidget(button("Look at the selected comparison (once)", self.look))
        row.addWidget(button("Promote the selected challenger…", self.promote))
        row.addWidget(button("Roll back to an earlier champion…", self.rollback))
        row.addWidget(button("Acknowledge drift alarm…", self.reset_drift))
        self.layout_.addLayout(row)
        self.history = make_table(["Action", "Model id", "Model", "Reason", "Confirmed by", "When"])
        self.layout_.addWidget(self.history)

    def refresh(self) -> None:
        context, wheel = self.state.context, self.state.wheel_id()
        if wheel is None or context.factory is None or context.learning is None:
            self.status.setText(NO_SESSION)
            return
        learning, factory = context.learning, context.factory
        champion = learning.champion(wheel)  # registers the default model for a new wheel
        versions = {m.id: m for m in queries.model_versions(factory)}
        drift = self.state.attempt(self, learning.check_drift, wheel)
        name = versions[champion].name if champion in versions else "default model"
        self.status.setText(
            f"Champion: {name} (version {champion}). "
            + ("DRIFT ALARM: the wheel's recent results differ from what the model expects. No edge can be claimed "
               "until it is acknowledged, and retraining is suggested." if drift and drift.active else "No drift alarm.")
        )
        chosen = self.candidates.currentText()
        self.candidates.clear()
        for model_name in sorted(PREDICTORS):
            self.candidates.addItem(f"Built-in: {model_name}", ("name", model_name))
        for model in versions.values():
            if model.trained and model.id != champion:
                self.candidates.addItem(f"Trained version {model.id}: {model.name}", ("id", model.id))
        self.candidates.setCurrentIndex(max(0, self.candidates.findText(chosen)))
        rows = []
        for item in queries.comparisons(factory, wheel):
            done, horizon = learning.progress(item.id) if not item.looked else (item.horizon, item.horizon)
            rows.append([item.id, item.challenger_name, done, horizon, item.looked, item.passed, item.promoted])
        fill_table(self.comparisons, rows)
        fill_table(
            self.history,
            [
                [e.action, e.model_version_id, e.model_name, e.reason, e.confirmed_by, f"{e.created_at:%Y-%m-%d %H:%M}"]
                for e in queries.champion_history(factory, wheel)
            ],
        )

    def _wheel(self) -> int | None:
        wheel = self.state.wheel_id()
        if wheel is None:
            dialogs.warn(self, NO_SESSION)
        return wheel

    def register(self) -> None:
        wheel, choice, learning = self._wheel(), self.candidates.currentData(), self.state.context.learning
        if wheel is None or choice is None:
            return
        kind, value = choice
        version = value if kind == "id" else self.state.attempt(self, learning.version_for, wheel, value)
        if version is not None:
            self.state.attempt(self, learning.register_challenger, wheel, version)
        self.state.notify()

    def look(self) -> None:
        key = selected_key(self.comparisons)
        if key is None:
            dialogs.warn(self, "Select a comparison first.")
            return
        outcome = self.state.attempt(self, self.state.context.learning.look, key)
        if outcome is not None:
            dialogs.info(
                self,
                f"{'PASSED' if outcome.passed else 'NOT PASSED'} over {outcome.spins} spins.\n"
                f"Mean gain over the champion: {outcome.mean_gain:+.5f} nats per spin (p = {outcome.p_value:.4f}, "
                f"needed ≤ {outcome.alpha:.4f}).\n" + "\n".join(outcome.reasons),
            )
        self.state.notify()

    def promote(self) -> None:
        key = selected_key(self.comparisons)
        if key is None:
            dialogs.warn(self, "Select a comparison first.")
            return
        if not dialogs.ask(self, "Make this challenger the model that forecasts for this wheel? You can roll back later."):
            return
        self.state.attempt(
            self, self.state.context.learning.promote, key,
            confirmed_by=self.state.context.settings.user_name, confirm=True,
        )
        self.state.notify()

    def rollback(self) -> None:
        wheel = self._wheel()
        if wheel is None:
            return
        earlier = sorted({e.model_version_id for e in queries.champion_history(self.state.context.factory, wheel)})
        default = self.state.context.learning.version_for(wheel, "dirichlet_shrinkage")
        options = [str(v) for v in sorted({*earlier, default})]
        choice = dialogs.ask_choice(self, "Roll back", "Return to model version:", options)
        reason = dialogs.ask_text(self, "Roll back", "Reason:") if choice else None
        if choice is None or reason is None:
            return
        self.state.attempt(
            self, self.state.context.learning.rollback, wheel, int(choice), reason=reason,
            confirmed_by=self.state.context.settings.user_name, confirm=True,
        )
        self.state.notify()

    def reset_drift(self) -> None:
        wheel = self._wheel()
        reason = dialogs.ask_text(self, "Drift alarm", "What did you check, or why is it acknowledged?") if wheel else None
        if wheel is None or reason is None:
            return
        self.state.attempt(
            self, self.state.context.learning.reset_drift, wheel, reason=reason,
            confirmed_by=self.state.context.settings.user_name,
        )
        self.state.notify()
