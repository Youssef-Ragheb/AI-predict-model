"""Dashboard: where the current session and wheel stand, with the evidence verdict."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg

from rob_run.evidence.gate import NO_EDGE
from rob_run.evidence.service import key_for
from rob_run.prediction.scoring import NUMBER
from rob_run.reporting import queries
from rob_run.ui.common import NO_SESSION, Screen, fill_table, make_table, note, percent

TARGET_NAMES = {"NUMBER_DISTRIBUTION": "Number", "ODD_EVEN": "Odd / even / zero", "WHEEL_SECTOR": "Wheel sector"}


class Dashboard(Screen):
    """Summary of the current session and its wheel."""

    title = "Dashboard"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.verdict = note()
        self.verdict.setObjectName("verdict")
        self.summary = note()
        self.evidence = make_table(["Target", "Verdict", "Timing", "Scored", "Sessions", "Mean gain", "95% interval", "What is missing"])
        self.performance = make_table(["Target", "Scored", "Hit rate", "By chance", "Log loss", "Baseline", "Gain per spin"])
        self.chart = pg.PlotWidget(title="Cumulative gain over the baseline (number forecasts, real spins)")
        self.chart.setLabel("bottom", "scored spin")
        self.chart.setLabel("left", "nats")
        self.chart.getAxis("left").enableAutoSIPrefix(False)
        self.chart.addLine(y=0)
        self.curve = self.chart.plot(pen=pg.mkPen(width=2))
        for widget in (
            self.verdict, self.summary, note("Evidence for this wheel (official forecasts saved before the result):"),
            self.evidence, note("Accuracy of this wheel's forecasts beside the theoretical baseline:"),
            self.performance, self.chart,
        ):
            self.layout_.addWidget(widget)

    def refresh(self) -> None:
        state, context = self.state, self.state.context
        session = state.session()
        self.verdict.setText(state.verdict())
        if session is None or context.factory is None:
            self.summary.setText(NO_SESSION)
            fill_table(self.evidence, [])
            fill_table(self.performance, [])
            self.curve.setData([])
            return
        wheel = session.wheel_identity_id
        info = next(s for s in queries.sessions_overview(context.factory) if s.id == session.id)
        counts = queries.prediction_counts(context.factory, session.id)
        waiting = state.observation.waiting(session.id) if state.observation else 0
        drift = context.learning.drift_alarms() if context.learning else frozenset()
        self.summary.setText(
            f"Session “{info.name}” ({info.status}) on wheel “{info.wheel_name}” of {info.game_name}. "
            f"Results: {info.results}. Missed spins or gaps: {info.missed}. "
            f"Predictions: {counts.get('EVALUATED', 0)} scored, {counts.get('PENDING', 0)} pending, "
            f"{sum(v for k, v in counts.items() if k not in ('EVALUATED', 'PENDING'))} ended unscored. "
            f"Waiting for review: {waiting}. Drift alarm: {'ACTIVE' if wheel in drift else 'none'}."
        )
        verdicts = context.evidence.verdicts(drift) if context.evidence else {}
        rows = []
        for target, name in TARGET_NAMES.items():
            verdict = verdicts.get(key_for(wheel, target)) if wheel is not None else None
            if verdict is None:
                continue
            interval = verdict.gain_interval
            rows.append([
                name, verdict.status if verdict.supported else NO_EDGE, verdict.timing, verdict.evaluated,
                verdict.sessions, verdict.mean_gain,
                "" if interval is None else f"{interval[0]:+.4f} to {interval[1]:+.4f}",
                "; ".join(verdict.failed),
            ])
        fill_table(self.evidence, rows)
        scores = queries.performance(context.factory, wheel_identity_id=wheel)
        fill_table(
            self.performance,
            [
                [TARGET_NAMES.get(t, t), p.evaluated, percent(p.hit_rate), percent(p.baseline_hit_rate),
                 p.log_loss, p.baseline_log_loss, f"{p.mean_gain:+.5f}"]
                for t, p in sorted(scores.items())
            ],
        )
        gains = queries.gain_series(context.factory, NUMBER, wheel_identity_id=wheel)
        self.curve.setData(np.cumsum(gains) if len(gains) else [])
