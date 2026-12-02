"""What every screen shares: the services, the current session and one way to report errors."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from rob_run.domain.models import Session, SessionStatus
from rob_run.domain.wheels import GameRuleConfig
from rob_run.evidence.gate import NO_EDGE
from rob_run.ocr.reader import BadgeReader
from rob_run.prediction.service import PredictionSet
from rob_run.runtime.bootstrap import AppContext
from rob_run.runtime.logs import LOGGER
from rob_run.storage.repositories import SqlAlchemyUnitOfWork
from rob_run.ui import dialogs
from rob_run.validation.review import ObservationService

T = TypeVar("T")


class AppState(QObject):
    """Shared state of the main window."""

    changed = Signal()
    stop_sources = Signal()  # before the database is closed
    restyle = Signal()  # after the colour setting changed

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.context = context
        self.session_id: int | None = None
        self.observation: ObservationService | None = None
        self.reader = BadgeReader()
        self._verdict: tuple[tuple[int | None, int], str] | None = None
        self.attach()

    def attach(self) -> None:
        """(Re)connect to the database services, for example after a restore."""
        context = self.context
        self.observation = None
        self.session_id = None
        self._verdict = None
        if not context.usable or context.sessions is None or context.factory is None:
            return
        self.observation = ObservationService(context.factory, context.sessions, context.paths.evidence)
        open_sessions = [s for s in context.sessions.list_sessions() if s.status is not SessionStatus.CLOSED]
        if open_sessions:
            self.session_id = max(s.id for s in open_sessions)

    def notify(self) -> None:
        """Tell the screens that data changed."""
        self.changed.emit()

    def session(self) -> Session | None:
        """Return the current session."""
        if self.session_id is None or self.context.sessions is None:
            return None
        return self.context.sessions.get_session(self.session_id)

    def wheel_id(self) -> int | None:
        """Return the wheel of the current session."""
        session = self.session()
        return session.wheel_identity_id if session else None

    def config(self) -> GameRuleConfig | None:
        """Return the rules of the current session."""
        session = self.session()
        if session is None or self.context.factory is None:
            return None
        with SqlAlchemyUnitOfWork(self.context.factory, read_only=True) as uow:
            return uow.rule_configs.get(session.rule_config_id)

    def attempt(self, parent: QWidget | None, action: Callable[..., T], *args: Any, **kwargs: Any) -> T | None:
        """Run a service call; show its refusal instead of crashing. Returns None if it failed."""
        try:
            return action(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - the interface boundary
            LOGGER.warning("%s refused: %s", getattr(action, "__name__", "action"), type(exc).__name__)
            dialogs.warn(parent, str(getattr(exc, "orig", None) or exc))
            return None

    def verdict(self) -> str:
        """Return the evidence line for the current wheel; anything short of full evidence is "no edge"."""
        context, wheel = self.context, self.wheel_id()
        if wheel is None or context.evidence is None or context.learning is None or context.factory is None:
            return NO_EDGE
        with context.factory() as db:
            evaluations = db.connection().exec_driver_sql("SELECT COUNT(*) FROM evaluations").scalar() or 0
        key = (wheel, evaluations)
        if self._verdict is None or self._verdict[0] != key:
            try:
                text = context.evidence.verdict_text(wheel, context.learning.drift_alarms())
            except Exception:  # noqa: BLE001 - never claim an edge because the check failed
                LOGGER.exception("Evidence check failed")
                text = NO_EDGE
            self._verdict = (key, text)
        return self._verdict[1]

    def predict(self, parent: QWidget | None, *, timing: str = "SELF_REPORTED") -> PredictionSet | None:
        """Save the forecast for the next spin of the current session."""
        learning = self.context.learning
        if self.session_id is None or learning is None:
            dialogs.warn(parent, "There is no active session.")
            return None
        made = self.attempt(parent, learning.generate, self.session_id, timing=timing, evidence_status=self.verdict())
        if made is not None:
            self.notify()
        return made
