"""Self-test of an installed copy: `RobRunIntelligence.exe --self-test report.txt`.

It works in a temporary folder, so it never touches your data, and it draws its own test badge.
It shows that the program's parts are present and work together on this computer; it says nothing
about how well real screenshots are read.
"""

from __future__ import annotations

from pathlib import Path
import platform
import sys
import tempfile
import traceback

import cv2
import numpy as np

import rob_run


def _drawn_badge(label: str) -> np.ndarray:
    badge = np.full((110, 110, 3), (30, 30, 30), np.uint8)
    (width, height), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 1.2, 3)
    origin = ((110 - width) // 2, (110 + height) // 2)
    cv2.putText(badge, label, origin, cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3, cv2.LINE_AA)
    return badge


def _steps(root: Path, shown: list[str]):
    """Yield (name, callable) pairs; each callable returns a short result text."""
    from rob_run.domain.wheels import GameRuleConfig
    from rob_run.ocr.reader import RoiProfile
    from rob_run.runtime import bootstrap
    from rob_run.runtime.paths import AppPaths
    from rob_run.storage.backup import create_backup
    from rob_run.storage.integrity import HEAD, check_database
    from rob_run.ui.main_window import SCREENS, MainWindow
    from rob_run.ui.state import AppState

    box: dict = {}

    def start() -> str:
        box["context"] = bootstrap.start(AppPaths(root))
        if not box["context"].usable:
            raise RuntimeError("; ".join(box["context"].problems))
        return f"database created, data version {HEAD}"

    def window() -> str:
        box["state"] = AppState(box["context"])
        box["window"] = MainWindow(box["state"])
        for cls in SCREENS:
            box["window"].show_screen(cls)
        if shown:
            raise RuntimeError("; ".join(shown))
        return f"{len(SCREENS)} screens opened"

    def ledger() -> str:
        context, state = box["context"], box["state"]
        session = context.sessions.create_session("Self-test", GameRuleConfig.default_european(), wheel_name="Self-test")
        context.sessions.start_session(session.id)
        state.session_id = session.id
        for label in ("17", "0", "32"):
            if state.predict(None) is None:
                raise RuntimeError("; ".join(shown))
            context.sessions.record_manual_spin(session.id, label)
        state.notify()
        for cls in SCREENS:
            box["window"].show_screen(cls)
        if shown:
            raise RuntimeError("; ".join(shown))
        return f"3 forecasts saved before their results and scored; banner: {box['window'].banner.text().split('   |')[0]}"

    def ocr() -> str:
        reading = box["state"].reader.read(_drawn_badge("17"), 0.0, RoiProfile())
        if not reading.present or reading.label != "17" or reading.colour != "black":
            raise RuntimeError(f"drawn badge read as {reading.label!r} ({reading.colour})")
        return f"drawn test badge read as 17 black, confidence {reading.confidence:.3f}"

    def backup() -> str:
        paths = box["context"].paths
        made = create_backup(paths.database, paths.backups, kind="manual", evidence=paths.evidence)
        problems = check_database(paths.database, full=True)
        if problems:
            raise RuntimeError("; ".join(problems))
        return f"backup written and verified ({made.path.stat().st_size} bytes); full database check clean"

    def stop() -> str:
        box["window"].close()
        bootstrap.shutdown(box.pop("context"))
        return "closed cleanly"

    def cleanup() -> None:
        if "context" in box:
            bootstrap.shutdown(box["context"])

    return [("start", start), ("window", window), ("forecast and record", ledger), ("badge reader", ocr),
            ("backup and check", backup), ("shutdown", stop)], cleanup


def run(report: Path) -> int:
    """Run the self-test, write the report and return 0 if every step passed."""
    from PySide6.QtWidgets import QApplication

    from rob_run.ui import dialogs

    app = QApplication.instance() or QApplication(sys.argv[:1])
    shown: list[str] = []
    dialogs.info = dialogs.warn = lambda parent, text: shown.append(text)  # nothing may wait for a click
    lines = [
        f"ROB RUN Intelligence {rob_run.__version__} self-test",
        f"{platform.platform()} ({platform.machine()}), Python {platform.python_version()}, "
        f"{'packaged' if getattr(sys, 'frozen', False) else 'from source'}",
    ]
    failed = False
    with tempfile.TemporaryDirectory(prefix="rob-run-selftest-", ignore_cleanup_errors=True) as folder:
        steps, cleanup = _steps(Path(folder) / "app", shown)
        try:
            for name, step in steps:
                try:
                    lines.append(f"PASS  {name}: {step()}")
                except Exception as exc:  # noqa: BLE001 - reported, and the remaining steps are skipped
                    failed = True
                    lines.append(f"FAIL  {name}: {type(exc).__name__}: {exc}")
                    lines.append(traceback.format_exc())
                    break
        finally:
            cleanup()
    lines.append("RESULT: FAILED" if failed else "RESULT: PASSED")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    app.processEvents()
    return 1 if failed else 0
