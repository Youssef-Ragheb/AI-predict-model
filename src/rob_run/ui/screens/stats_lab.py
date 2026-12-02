"""Statistical Lab: does the recorded history look like the theoretical wheel?"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QComboBox, QHBoxLayout

from rob_run.reporting import queries
from rob_run.stats.engine import analyze_outcomes
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, percent, start_task


class StatsLab(Screen):
    """Frequencies, tests and their limits. Descriptive only: it never sets the evidence verdict."""

    title = "Statistical Lab"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.scope = QComboBox()
        self.scope.addItems(["Current session", "Whole wheel (all real sessions)"])
        row = QHBoxLayout()
        row.addWidget(self.scope)
        self.run_button = button("Analyse", self.run)
        row.addWidget(self.run_button)
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.summary = note("Nothing analysed yet.")
        self.layout_.addWidget(self.summary)
        self.chart = pg.PlotWidget(title="Results per number (bars) and expected count (line)")
        self.layout_.addWidget(self.chart)
        self.tests = make_table(["Test", "p-value", "Adjusted for the number of tests"])
        self.layout_.addWidget(self.tests)
        self.sectors = make_table(["Sector", "Pockets", "Seen", "Expected", "Share", "Theory", "95% interval", "Adjusted p"])
        self.layout_.addWidget(self.sectors)
        self.limits = note()
        self.layout_.addWidget(self.limits)
        self.report = None
        self._task = None

    def run(self) -> None:
        session, config, factory = self.state.session(), self.state.config(), self.state.context.factory
        if session is None or config is None or factory is None:
            dialogs.warn(self, NO_SESSION)
            return
        if self.scope.currentIndex() == 0:
            outcomes = queries.outcomes_for_analysis(factory, session_id=session.id)
        else:
            outcomes = queries.outcomes_for_analysis(factory, wheel_identity_id=session.wheel_identity_id)
        if not outcomes:
            dialogs.warn(self, "There are no results to analyse.")
            return
        settings = self.state.context.settings
        self.run_button.setEnabled(False)
        self.summary.setText(f"Analysing {len(outcomes)} results…")
        self._task = start_task(
            lambda _cancel: analyze_outcomes(
                outcomes, config, rolling_window_size=settings.rolling_window, fdr_method=settings.fdr_method
            ),
            self.show_report,
            self._failed,
        )

    def _failed(self, error: BaseException) -> None:
        self.run_button.setEnabled(True)
        self.summary.setText("The analysis did not finish.")
        dialogs.warn(self, str(error))

    def show_report(self, report) -> None:
        self.run_button.setEnabled(True)
        self.report = report
        numbers, parity, independence = report.numbers, report.parity, report.independence
        self.summary.setText(
            f"{report.total_spins} results from: {', '.join(report.data_sources)}. "
            f"Sample: {report.asymptotic_adequacy.name}. "
            f"Odd among non-zero: {percent(parity.odd_proportion_non_zero)}; zero: {percent(parity.zero_proportion_all)}. "
            f"Fairness of all numbers together: chi-square p = {numbers.fairness.p_value:.4f}, "
            f"simulation p = {numbers.monte_carlo_p_value:.4f}. Evenness: {numbers.entropy_ratio:.4f} of the maximum. "
            f"Dependence on the previous pocket (descriptive): "
            f"{'' if independence.lag1_circular_wheel_corr is None else f'{independence.lag1_circular_wheel_corr:.3f}'}."
        )
        self.chart.clear()
        x = np.arange(len(numbers.labels))
        self.chart.addItem(pg.BarGraphItem(x=x, height=list(numbers.observed_counts), width=0.7, brush="#4a7ab5"))
        self.chart.plot(x, list(numbers.expected_counts), pen=pg.mkPen("#d08a00", width=2))
        self.chart.getAxis("bottom").setTicks([[(int(i), label) for i, label in enumerate(numbers.labels)]])
        fill_table(
            self.tests,
            [
                [name, f"{p:.4f}", f"{report.fdr_adjusted_p_values.get(name, float('nan')):.4f}"]
                for name, p in report.raw_p_values.items()
            ],
        )
        fill_table(
            self.sectors,
            [
                [s.name, s.pocket_count, s.observed_count, f"{s.expected_count:.1f}", percent(s.observed_proportion),
                 percent(s.theoretical_proportion), f"{percent(s.ci95[0])} to {percent(s.ci95[1])}",
                 "" if s.fdr_adjusted_p_value is None else f"{s.fdr_adjusted_p_value:.4f}"]
                for s in report.sectors
            ],
        )
        self.limits.setText(
            f"Tests are adjusted together ({report.fdr_method.upper()}): {report.hypothesis_family_description}\n"
            "A small p-value here is a reason to look closer, never proof of a usable advantage. Only forecasts "
            "saved before the result count as evidence (Dashboard).\n• " + "\n• ".join(report.limitations)
        )
