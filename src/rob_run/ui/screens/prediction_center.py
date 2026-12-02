"""Prediction Center: the forecast for the next spin, beside the theoretical baseline."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout

from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, percent
from rob_run.ui.screens.dashboard import TARGET_NAMES


class PredictionCenter(Screen):
    """Generate and read the current prediction."""

    title = "Prediction Center"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.verdict = note()
        self.verdict.setObjectName("verdict")
        self.layout_.addWidget(self.verdict)
        row = QHBoxLayout()
        row.addWidget(button("Save the prediction for the next spin", self.generate))
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.header = note()
        self.layout_.addWidget(self.header)
        self.tables = {}
        for target, name in TARGET_NAMES.items():
            self.layout_.addWidget(note(name))
            table = make_table(["Outcome", "Probability", "Baseline", "Difference", "Ratio to baseline"])
            self.tables[target] = table
            self.layout_.addWidget(table)
        self.limits = note()
        self.layout_.addWidget(self.limits)

    def generate(self) -> None:
        self.state.predict(self)

    def refresh(self) -> None:
        self.verdict.setText(self.state.verdict())
        predictions = self.state.context.predictions
        sets = predictions.list_for_session(self.state.session_id) if self.state.session_id and predictions else []
        official = [s for s in sets if s.role == "OFFICIAL"]
        if not official:
            self.header.setText(NO_SESSION if self.state.session_id is None else "No prediction has been saved in this session yet.")
            for table in self.tables.values():
                fill_table(table, [])
            self.limits.setText("")
            return
        current = official[-1]
        self.header.setText(
            f"Prediction {current.id} for spin {current.target_sequence_index} — status {current.status}. "
            f"Model: {current.model_name}. Learned from {current.sample_size} earlier results of this wheel. "
            f"Saved {current.predicted_at:%Y-%m-%d %H:%M:%S} UTC. Timing: {current.timing}. "
            f"Evidence when saved: {current.evidence_status}."
        )
        for target, table in self.tables.items():
            probabilities = current.probabilities.get(target, {})
            baseline = current.baselines.get(target, {})
            ranked = sorted(probabilities, key=lambda k: probabilities[k] / baseline[k] if baseline.get(k) else 0, reverse=True)
            fill_table(
                table,
                [
                    [k, percent(probabilities[k]), percent(baseline.get(k)),
                     f"{100 * (probabilities[k] - baseline.get(k, 0)):+.3f} points",
                     f"{probabilities[k] / baseline[k]:.3f}" if baseline.get(k) else ""]
                    for k in ranked[:12]
                ],
            )
        self.limits.setText("Limits of this prediction:\n• " + "\n• ".join(current.limitations))
