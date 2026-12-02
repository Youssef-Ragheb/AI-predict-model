"""Backtesting Lab: replay history or simulated wheels through a model. Always exploratory."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QSpinBox

from rob_run.backtesting.report import build_report
from rob_run.backtesting.runs import list_runs, save_report
from rob_run.backtesting.simulators import biased_probabilities, sector_probabilities, simulate, simulate_changing
from rob_run.backtesting.walk_forward import Cancelled, walk_forward
from rob_run.learning.training import read_training_data
from rob_run.prediction.predictors import PREDICTORS
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, percent, start_task
from rob_run.ui.screens.dashboard import TARGET_NAMES

SOURCES = (
    "History of the current wheel",
    "Simulation: fair wheel",
    "Simulation: one pocket twice as likely",
    "Simulation: first sector 1.2 times as likely",
    "Simulation: wheel that changes half-way",
)


class BacktestLab(Screen):
    """Walk-forward tests. Their results never count as evidence of an edge."""

    title = "Backtesting Lab"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.layout_.addWidget(note(
            "EXPLORATORY. Each spin is forecast from earlier spins only. A backtest can show whether a model would "
            "have helped; it cannot set the evidence verdict, and simulated spins never mix with real ones."
        ))
        self.source = QComboBox()
        self.source.addItems(SOURCES)
        self.model = QComboBox()
        self.model.addItems(sorted(PREDICTORS))
        self.model.setCurrentText("dirichlet_shrinkage")
        self.spins = QSpinBox()
        self.spins.setRange(100, 200_000)
        self.spins.setValue(10_000)
        self.spins.setPrefix("simulated spins: ")
        self.run_button = button("Run", self.run)
        self.cancel_button = button("Cancel", self.cancel)
        self.cancel_button.setEnabled(False)
        row = QHBoxLayout()
        for widget in (self.source, self.model, self.spins, self.run_button, self.cancel_button):
            row.addWidget(widget)
        self.layout_.addLayout(row)
        self.status = note()
        self.layout_.addWidget(self.status)
        self.result = make_table(["Target", "Spins", "Log loss", "Baseline", "Gain per spin", "95% interval", "Hit rate", "By chance"])
        self.layout_.addWidget(self.result)
        self.chart = pg.PlotWidget(title="Calibration of number forecasts: forecast probability against how often it happened")
        self.layout_.addWidget(self.chart)
        self.stored = make_table(["Id", "When", "Data", "Model", "Target", "Spins", "Gain per spin", "Low", "High"])
        self.layout_.addWidget(self.stored)
        self._task = None

    def run(self) -> None:
        config, factory, wheel_id = self.state.config(), self.state.context.factory, self.state.wheel_id()
        if config is None or factory is None or wheel_id is None:
            dialogs.warn(self, NO_SESSION)
            return
        wheel, choice, spins = config.to_wheel_spec(), self.source.currentIndex(), self.spins.value()
        index = {label: i for i, label in enumerate(wheel.labels)}
        if choice == 0:
            data = read_training_data(factory, wheel_id)
            segments = [np.array([index[v] for v in segment]) for segment in data.segments]
            kind = "history"
            if sum(len(s) for s in segments) < 2:
                dialogs.warn(self, "This wheel has too few real results for a backtest.")
                return
        else:
            rng = np.random.default_rng()
            base = np.asarray(wheel.probabilities)
            one = biased_probabilities(wheel, {wheel.labels[17 % len(wheel.labels)]: 2.0})
            if choice == 1:
                x = simulate(base, spins, rng)
            elif choice == 2:
                x = simulate(one, spins, rng)
            elif choice == 3:
                if not config.sectors:
                    dialogs.warn(self, "This wheel has no sectors.")
                    return
                x = simulate(sector_probabilities(wheel, config.sectors[0].labels, 1.2), spins, rng)
            else:
                other = biased_probabilities(wheel, {wheel.labels[4]: 2.0})
                x = simulate_changing(one, other, spins, spins // 2, rng)
            segments, kind = [x], "simulation"
        name, source = self.model.currentText(), self.source.currentText()
        factory_ = PREDICTORS[name]

        def work(should_cancel):
            return build_report(walk_forward(segments, wheel, factory_, should_cancel=should_cancel), config)

        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText("Running…")
        self._task = start_task(work, lambda report: self._done(report, kind, name, source), self._failed)

    def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()

    def _finish(self, text: str) -> None:
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.status.setText(text)
        self._task = None

    def _failed(self, error: BaseException) -> None:
        self._finish("Cancelled." if isinstance(error, Cancelled) else "The backtest did not finish.")
        if not isinstance(error, Cancelled):
            dialogs.warn(self, str(error))

    def _done(self, report, kind: str, model: str, source: str) -> None:
        save_report(self.state.context.factory, kind=kind, model_name=model, config={"data": source}, report=report)
        self._finish("Finished and stored. Exploratory result, not evidence.")
        fill_table(
            self.result,
            [
                [TARGET_NAMES.get(target, target), t.spins, t.log_loss, t.baseline_log_loss, f"{t.gain:+.5f}",
                 f"{t.gain_interval[0]:+.5f} to {t.gain_interval[1]:+.5f}",
                 percent(t.top_k.get(1)), percent(t.baseline_top_k.get(1))]
                for target, t in report.targets.items()
            ],
        )
        self.chart.clear()
        numbers = report.targets.get("NUMBER_DISTRIBUTION")
        if numbers is not None:
            bins = [b for b in numbers.calibration if b.count]
            self.chart.plot([b.mean_predicted for b in bins], [b.observed for b in bins], pen=None, symbol="o")
            if bins:
                top = max(max(b.mean_predicted, b.observed) for b in bins)
                self.chart.plot([0, top], [0, top], pen=pg.mkPen("#888", style=pg.QtCore.Qt.PenStyle.DashLine))
        self.refresh()

    def refresh(self) -> None:
        factory = self.state.context.factory
        if factory is None:
            return
        rows = []
        for run, metrics in list_runs(factory)[:30]:
            for metric in metrics:
                if metric.metric == "gain":
                    rows.append([
                        run.id, f"{run.created_at:%Y-%m-%d %H:%M}", run.config_json.get("data", run.kind), run.model_name,
                        TARGET_NAMES.get(metric.target_type, metric.target_type), metric.spins,
                        f"{metric.value:+.5f}", metric.low, metric.high,
                    ])
        fill_table(self.stored, rows)
