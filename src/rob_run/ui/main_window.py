"""The main window: a list of screens on the left, the evidence line on top."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from rob_run.evidence.gate import NO_EDGE
from rob_run.runtime.logs import LOGGER
from rob_run.ui import dialogs
from rob_run.ui.common import Screen
from rob_run.ui.hotkey import ToggleKey
from rob_run.ui.screens.backtest_lab import BacktestLab
from rob_run.ui.screens.champion import Champion
from rob_run.ui.screens.dashboard import Dashboard
from rob_run.ui.screens.data_management import DataManagement
from rob_run.ui.screens.import_data import ImportData
from rob_run.ui.screens.live_session import LiveSession
from rob_run.ui.screens.manual_entry import ManualEntry
from rob_run.ui.screens.prediction_center import PredictionCenter
from rob_run.ui.screens.prediction_history import PredictionHistory
from rob_run.ui.screens.review_queue import ReviewQueue
from rob_run.ui.screens.roi_config import RoiConfig
from rob_run.ui.screens.settings import SettingsScreen
from rob_run.ui.screens.stats_lab import StatsLab
from rob_run.ui.screens.training import Training
from rob_run.ui.state import AppState

SCREENS: tuple[type[Screen], ...] = (
    Dashboard, LiveSession, ManualEntry, ReviewQueue, PredictionCenter, PredictionHistory, StatsLab, BacktestLab,
    Training, Champion, RoiConfig, ImportData, DataManagement, SettingsScreen,
)
WITHOUT_DATABASE = (DataManagement, SettingsScreen)

STYLE = """
QLabel#heading { font-size: 18px; font-weight: bold; padding: 4px 0; }
QLabel#banner { font-size: 14px; font-weight: bold; padding: 8px; background: #3a3a3a; color: #ffffff; }
QLabel#banner[edge="true"] { background: #1b5e20; }
QLabel#banner[problem="true"] { background: #8c1d18; }
QLabel#verdict { font-size: 15px; font-weight: bold; }
QListWidget { font-size: 13px; }
QListWidget::item { padding: 6px; }
"""
HIGH_CONTRAST = STYLE + """
QWidget { background: #000000; color: #ffffff; font-size: 14px; }
QPushButton { border: 2px solid #ffffff; padding: 6px; }
QPushButton:disabled { color: #9a9a9a; border-color: #9a9a9a; }
QLineEdit, QSpinBox, QComboBox, QTableWidget, QDateTimeEdit { border: 1px solid #ffffff; }
QHeaderView::section { background: #000000; color: #ffff00; border: 1px solid #ffffff; }
QTableWidget::item:selected, QListWidget::item:selected { background: #ffff00; color: #000000; }
QLabel#banner { background: #000000; color: #ffff00; border: 2px solid #ffff00; }
"""


class MainWindow(QMainWindow):
    """Shows one screen at a time and keeps the visible one up to date."""

    closed = Signal()

    def __init__(self, state: AppState) -> None:
        super().__init__()
        self.state = state
        self.setWindowTitle("ROB RUN Intelligence")
        self.resize(1280, 860)
        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.menu = QListWidget()
        self.menu.setFixedWidth(210)
        self.pages = QStackedWidget()
        self.screens: list[Screen] = []
        for cls in SCREENS:
            screen = cls(state)
            self.screens.append(screen)
            self.pages.addWidget(screen)
            self.menu.addItem(cls.title)
        body = QHBoxLayout()
        body.addWidget(self.menu)
        body.addWidget(self.pages, 1)
        central = QWidget()
        outer = QVBoxLayout(central)
        self.toggle_key = ToggleKey(self.toggle_visible)
        self.hide_button = QPushButton()
        self.hide_button.clicked.connect(lambda _checked=False: self.toggle_visible())
        top = QHBoxLayout()
        top.addWidget(self.banner, 1)
        top.addWidget(self.hide_button)
        outer.addLayout(top)
        outer.addLayout(body, 1)
        self.setCentralWidget(central)
        self.menu.currentRowChanged.connect(self._show)
        state.changed.connect(self.update_view)
        state.restyle.connect(self.apply_style)
        state.restyle.connect(self.apply_toggle_key)
        state.stop_sources.connect(self.screen(LiveSession).stop_source)
        self.apply_style()
        self.apply_toggle_key()
        self.menu.setCurrentRow(0 if state.context.usable else SCREENS.index(DataManagement))
        self.update_view()

    def screen(self, cls: type[Screen]) -> Screen:
        """Return the screen of a class."""
        return self.screens[SCREENS.index(cls)]

    def show_screen(self, cls: type[Screen]) -> Screen:
        """Switch to a screen and return it."""
        self.menu.setCurrentRow(SCREENS.index(cls))
        return self.screen(cls)

    def apply_style(self) -> None:
        self.setStyleSheet(HIGH_CONTRAST if self.state.context.settings.high_contrast else STYLE)

    def apply_toggle_key(self) -> None:
        """Claim or release the Insert key as the setting says."""
        if self.state.context.settings.toggle_key:
            self.toggle_key.register()
        else:
            self.toggle_key.release()
        if self.toggle_key.active:
            self.hide_button.setText("Hide (Insert)")
            self.hide_button.setToolTip("Hides this window. Press Insert to bring it back, from any program.")
        else:
            self.hide_button.setText("Minimise")
            self.hide_button.setToolTip("The Insert key is off or used by another program, so the window is only minimised.")

    def toggle_visible(self) -> None:
        """Hide the window, or bring it back to the front. Without the key it is only minimised."""
        if self.isVisible() and not self.isMinimized():
            if self.toggle_key.active:
                self.hide()
            else:
                self.showMinimized()
        else:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def _show(self, row: int) -> None:
        if row < 0:
            return
        usable = self.state.context.usable
        if not usable and SCREENS[row] not in WITHOUT_DATABASE:
            self.menu.setCurrentRow(SCREENS.index(DataManagement))
            return
        self.pages.setCurrentIndex(row)
        self._refresh(self.screens[row])

    def _refresh(self, screen: Screen) -> None:
        try:
            screen.refresh()
        except Exception as exc:  # noqa: BLE001 - one broken view must not close the program
            LOGGER.exception("Refreshing %s failed", type(screen).__name__)
            dialogs.warn(self, f"This screen could not be updated: {exc}")

    def update_view(self) -> None:
        """Refresh the banner, the menu and the visible screen."""
        context = self.state.context
        usable = context.usable
        for row, cls in enumerate(SCREENS):
            item = self.menu.item(row)
            enabled = Qt.ItemFlag.ItemIsEnabled
            item.setFlags(item.flags() | enabled if usable or cls in WITHOUT_DATABASE else item.flags() & ~enabled)
        if not usable:
            text, edge, problem = "The database cannot be used. Restore a backup on the Data Management screen.", False, True
            if SCREENS[self.menu.currentRow()] not in WITHOUT_DATABASE:
                self.menu.setCurrentRow(SCREENS.index(DataManagement))
        else:
            text = self.state.verdict()
            edge, problem = text != NO_EDGE, False
            session = self.state.session()
            waiting = self.state.observation.waiting(session.id) if session and self.state.observation else 0
            text += "   |   " + (f"Session: {session.name} ({session.status.value})" if session else "No session")
            if waiting:
                text += f"   |   {waiting} detected results wait in the Review Queue"
        self.banner.setText(text)
        self.banner.setProperty("edge", edge)
        self.banner.setProperty("problem", problem)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        current = self.pages.currentWidget()
        if isinstance(current, Screen):
            self._refresh(current)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt name
        self.toggle_key.release()
        self.state.stop_sources.emit()
        QThreadPool.globalInstance().waitForDone(5000)
        super().closeEvent(event)
        self.closed.emit()
