"""Live Session: sessions and their life cycle, and observation from a recording or the screen."""

from __future__ import annotations

from collections.abc import Iterator
import time

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QGroupBox, QHBoxLayout, QVBoxLayout

from rob_run.capture import permission
from rob_run.capture.pipeline import ObservationPipeline
from rob_run.capture.sources import ScreenGrabber, recording_frames
from rob_run.domain.models import ConfirmationRequired, SessionStatus
from rob_run.domain.wheels import GameRuleConfig
from rob_run.ocr.reader import RoiProfile
from rob_run.reporting import queries
from rob_run.ui import dialogs
from rob_run.ui.common import NO_SESSION, Screen, button, fill_table, make_table, note, selected_key

TICK_MS = 200
BUDGET_S = 0.05  # recording frames handled per tick, so the window stays responsive


class LiveSession(Screen):
    """Create, start, pause, resume and close sessions; run an observation source."""

    title = "Live Session"

    def __init__(self, state) -> None:
        super().__init__(state)
        self.sessions = make_table(["Id", "Name", "Status", "Wheel", "Game", "Results", "Missed"])
        self.sessions.itemSelectionChanged.connect(self._select)
        self.layout_.addWidget(self.sessions)
        row = QHBoxLayout()
        for text, slot in (
            ("New session…", self.new_session), ("Start", self.start), ("Pause", self.pause),
            ("Resume…", self.resume), ("Close session", self.close_session),
        ):
            row.addWidget(button(text, slot))
        self.layout_.addLayout(row)

        box = QGroupBox("Observation")
        inner = QVBoxLayout(box)
        self.profiles = QComboBox()
        self.capture_note = note()
        self.capture_note.setMinimumHeight(3 * self.capture_note.fontMetrics().lineSpacing())  # it wraps
        self.status = note("No source is running.")
        row = QHBoxLayout()
        row.addWidget(self.profiles)
        row.addWidget(button("Play a recording…", self.play_recording))
        self.live_button = button("Start live capture", self.start_live)
        row.addWidget(self.live_button)
        row.addWidget(button("Stop", self.stop_source))
        inner.addLayout(row)
        inner.addWidget(self.capture_note)
        inner.addWidget(self.status)
        self.layout_.addWidget(box)

        self.pipeline: ObservationPipeline | None = None
        self._frames: Iterator[tuple[float, np.ndarray]] | None = None
        self._grabber: ScreenGrabber | None = None
        self._profile: RoiProfile | None = None
        self._started = 0.0
        self._handled = 0
        self._auto = True
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)

    # --- sessions ----------------------------------------------------------------------------

    def refresh(self) -> None:
        context = self.state.context
        if context.factory is None:
            return
        rows = [
            [s.id, s.name, s.status, s.wheel_name, s.game_name, s.results, s.missed]
            for s in queries.sessions_overview(context.factory)
        ]
        self.sessions.blockSignals(True)
        fill_table(self.sessions, rows)
        for index, row in enumerate(rows):
            if row[0] == self.state.session_id:
                self.sessions.selectRow(index)
        self.sessions.blockSignals(False)
        current = self.profiles.currentData()
        self.profiles.clear()
        if self.state.observation:
            for profile_id, name, game in self.state.observation.roi_profiles():
                self.profiles.addItem(f"{name} ({game})", profile_id)
        if current is not None:
            self.profiles.setCurrentIndex(max(0, self.profiles.findData(current)))
        self.live_button.setEnabled(permission.LIVE_CAPTURE_AVAILABLE)
        self.capture_note.setText(
            "Readings are confirmed by you on the Review Queue screen until the badge position has passed its "
            "validation on 300 unseen images. "
            + ("" if permission.LIVE_CAPTURE_AVAILABLE else
               "Live capture is switched off in this version until capture of the game is confirmed as permitted; "
               "recordings, screenshots, CSV files and manual entry work without it.")
        )

    def _select(self) -> None:
        key = selected_key(self.sessions)
        if key is not None and key != self.state.session_id:
            self.stop_source()
            self.state.session_id = key
            self.state.notify()

    def new_session(self) -> None:
        settings, sessions = self.state.context.settings, self.state.context.sessions
        name = dialogs.ask_text(self, "New session", "Session name:", "Session")
        if name is None or sessions is None:
            return
        kind = dialogs.ask_choice(self, "New session", "Wheel:", ["European (0-36)", "American (0, 00, 1-36)"])
        if kind is None:
            return
        game = dialogs.ask_text(self, "New session", "Game:", settings.default_game) or settings.default_game
        wheel = dialogs.ask_text(self, "New session", "Name of this wheel or table:", "Main wheel") or "Main wheel"
        version = dialogs.ask_text(self, "New session", "Game version (leave empty if unknown):", "")
        config = GameRuleConfig.default_european() if kind.startswith("European") else GameRuleConfig.default_american()
        arguments = {"wheel_name": wheel, "game_name": game, "game_version": version}
        try:
            created = sessions.create_session(name, config, **arguments)
        except ConfirmationRequired as question:
            if not dialogs.ask(self, f"{question}\n\nIs the wheel itself unchanged?"):
                return
            created = self.state.attempt(self, sessions.create_session, name, config, wheel_unchanged_confirmed=True, **arguments)
        except Exception as exc:  # noqa: BLE001
            dialogs.warn(self, str(exc))
            return
        if created is not None:
            self.stop_source()
            self.state.session_id = created.id
            self.state.notify()

    def _with_session(self, action, *args, **kwargs):
        if self.state.session_id is None:
            dialogs.warn(self, NO_SESSION)
            return None
        result = self.state.attempt(self, action, self.state.session_id, *args, **kwargs)
        self.state.notify()
        return result

    def start(self) -> None:
        session = self.state.session()
        if session is not None and session.status is SessionStatus.PAUSED:
            self.resume()
        else:
            self._with_session(self.state.context.sessions.start_session)

    def pause(self) -> None:
        self.stop_source()
        self._with_session(self.state.context.sessions.pause_session)

    def resume(self) -> None:
        choice = dialogs.ask_choice(
            self, "Resume", "Were spins missed while the session was paused?",
            ["I do not know (records a gap)", "No, none", "Yes, a known number"],
        )
        if choice is None:
            return
        missed: int | None = None
        if choice.startswith("No"):
            missed = 0
        elif choice.startswith("Yes"):
            missed = dialogs.ask_int(self, "Resume", "How many spins were missed?", 1, 1, 1000)
            if missed is None:
                return
        self._with_session(self.state.context.sessions.resume_session, missed=missed)

    def close_session(self) -> None:
        if self.state.session_id is None:
            dialogs.warn(self, NO_SESSION)
            return
        if not dialogs.ask(self, "Close this session? A closed session cannot be opened again."):
            return
        self.stop_source()
        sessions = self.state.context.sessions
        try:
            sessions.close_session(self.state.session_id)
        except ConfirmationRequired as question:
            if dialogs.ask(self, f"{question}\n\nClose anyway?"):
                self.state.attempt(self, sessions.close_session, self.state.session_id, end_pending=True)
        except Exception as exc:  # noqa: BLE001
            dialogs.warn(self, str(exc))
        self.state.notify()

    # --- observation -------------------------------------------------------------------------

    def _open(self, kind: str, description: str) -> bool:
        observation = self.state.observation
        profile_id = self.profiles.currentData()
        if self.state.session_id is None or observation is None:
            dialogs.warn(self, NO_SESSION)
            return False
        if profile_id is None:
            dialogs.warn(self, "Save a badge position on the ROI screen first.")
            return False
        self.stop_source()
        self._profile = self.state.attempt(self, lambda: RoiProfile.from_params(observation.roi_profile(profile_id)))
        if self._profile is None:
            return False
        capture = self.state.attempt(
            self, observation.start_capture, self.state.session_id, kind, roi_profile_id=profile_id, description=description
        )
        if capture is None:
            return False
        self.pipeline = ObservationPipeline(observation, self.state.reader, self._profile, capture)
        self._handled = 0
        self._auto = True
        self._started = time.monotonic()
        return True

    def play_recording(self) -> None:
        path = dialogs.pick_file(self, "Recording", "Recordings (*.mp4 *.mkv *.avi *.mov *.wmv)")
        if path is not None and self._open("recording", path.name):
            self._frames = recording_frames(path)
            self.timer.start()

    def start_live(self) -> None:
        if self._open("live", "screen"):
            self._grabber = ScreenGrabber()
            self.timer.start()

    def stop_source(self) -> None:
        self.timer.stop()
        if self._grabber is not None:
            self._grabber.close()
        was_running = self.pipeline is not None
        self._frames = self._grabber = self.pipeline = None
        if was_running:
            self.status.setText(f"Stopped after {self._handled} frames.")
            self.state.notify()

    def tick(self) -> None:
        """Handle the next frame(s); stop on any error so nothing is half-recorded silently."""
        pipeline = self.pipeline
        if pipeline is None or self._profile is None:
            return
        sent = []
        try:
            if self._grabber is not None:
                profile = self._profile
                badge = self._grabber.grab(profile.x, profile.y, profile.width, profile.height)
                sent += pipeline.process_badge(badge, time.monotonic() - self._started)
                self._handled += 1
            elif self._frames is not None:
                deadline = time.monotonic() + BUDGET_S
                while time.monotonic() < deadline:
                    item = next(self._frames, None)
                    if item is None:
                        self.stop_source()
                        dialogs.info(self, "The recording has ended. Check the Review Queue.")
                        return
                    sent += pipeline.process_frame(item[1], item[0])
                    self._handled += 1
        except Exception as exc:  # noqa: BLE001
            self.stop_source()
            dialogs.warn(self, f"The source was stopped: {exc}")
            return
        reading = pipeline.last_reading
        shown = "no badge" if reading is None or not reading.present else f"badge {reading.label or 'unreadable'} ({reading.colour})"
        waiting = self.state.observation.waiting(self.state.session_id) if sent else None
        self.status.setText(
            f"Frames: {self._handled}. Now: {shown}. Detector: {pipeline.detector.state}."
            + ("" if waiting is None else f" Waiting for review: {waiting}.")
        )
        if sent:
            self.state.notify()
        elif (
            self._grabber is not None
            and self._auto
            and self.state.context.settings.auto_generate
            and pipeline.detector.badge_clear
            and self._may_predict()
        ):
            # one refusal is shown once; automatic forecasts then stay off until the source restarts
            self._auto = self.state.predict(self, timing="CAPTURE_VERIFIED") is not None

    def _may_predict(self) -> bool:
        context = self.state.context
        counts = queries.prediction_counts(context.factory, self.state.session_id)
        return counts.get("PENDING", 0) == 0 and self.state.observation.waiting(self.state.session_id) == 0
