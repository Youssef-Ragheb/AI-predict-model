"""Prediction History: every saved prediction of the session and how it was scored."""

from __future__ import annotations

from rob_run.reporting import queries
from rob_run.ui.common import NO_SESSION, Screen, fill_table, make_table, note, percent
from rob_run.ui.screens.dashboard import TARGET_NAMES


class PredictionHistory(Screen):
    """Saved predictions; nothing here can be edited."""

    title = "Prediction History"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.summary = note()
        self.layout_.addWidget(self.summary)
        self.scores = make_table(["Target", "Scored", "Hit rate", "By chance", "Gain per spin"])
        self.scores.setMaximumHeight(140)
        self.layout_.addWidget(self.scores)
        self.table = make_table(["Id", "Spin", "Model", "Role", "Status", "Timing", "Result", "Number hit", "Gain (number)"])
        self.layout_.addWidget(self.table)

    def refresh(self) -> None:
        factory, session_id = self.state.context.factory, self.state.session_id
        if session_id is None or factory is None:
            self.summary.setText(NO_SESSION)
            fill_table(self.table, [])
            fill_table(self.scores, [])
            return
        counts = queries.prediction_counts(factory, session_id)
        self.summary.setText(
            "Official predictions in this session: " + (", ".join(f"{v} {k}" for k, v in sorted(counts.items())) or "none")
            + ". A prediction whose spin was missed, or whose session ended, is counted but never scored."
        )
        fill_table(
            self.scores,
            [
                [TARGET_NAMES.get(t, t), p.evaluated, percent(p.hit_rate), percent(p.baseline_hit_rate), f"{p.mean_gain:+.5f}"]
                for t, p in sorted(queries.performance(factory, session_id=session_id).items())
            ],
        )
        fill_table(
            self.table,
            [
                [r.id, r.spin, r.model, r.role, r.status, r.timing, r.result,
                 r.hit, "" if r.gain is None else f"{r.gain:+.4f}"]
                for r in queries.prediction_history(factory, session_id, limit=500)
            ],
        )
