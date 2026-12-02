"""Entry point of the desktop application."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication

from rob_run.runtime import bootstrap
from rob_run.runtime.instance import AlreadyRunning
from rob_run.runtime.logs import LOGGER
from rob_run.runtime.paths import AppPaths
from rob_run.ui import dialogs
from rob_run.ui.main_window import MainWindow
from rob_run.ui.state import AppState


def _log_uncaught(kind, value, trace) -> None:
    LOGGER.error("Uncaught error", exc_info=(kind, value, trace))
    dialogs.warn(None, f"An unexpected error occurred and was written to the log: {kind.__name__}")


def main(paths: AppPaths | None = None) -> int:
    """Start the program; return its exit code."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("ROB RUN Intelligence")
    app.setQuitOnLastWindowClosed(False)  # hiding the window with Insert must not end the program
    try:
        context = bootstrap.start(paths)
    except AlreadyRunning:
        dialogs.warn(None, "ROB RUN Intelligence is already running. Only one copy can use the data at a time.")
        return 1
    except Exception as exc:  # noqa: BLE001 - nothing can be shown but the reason
        dialogs.warn(None, f"The program could not start: {exc}")
        return 2
    sys.excepthook = _log_uncaught
    try:
        state = AppState(context)
        window = MainWindow(state)
        window.closed.connect(app.quit)
        window.show()
        notes = list(context.warnings)
        if context.recovered_sessions:
            notes.append(
                f"{len(context.recovered_sessions)} session(s) were still running when the program last ended. They are "
                "paused; when you resume one, you are asked whether spins were missed."
            )
        if notes:
            dialogs.info(window, "\n\n".join(notes))
        return app.exec()
    finally:
        sys.excepthook = sys.__excepthook__
        bootstrap.shutdown(context)


def run(arguments: list[str] | None = None) -> int:
    """Start the program, or its self-test with `--self-test <report file>`."""
    arguments = sys.argv[1:] if arguments is None else arguments
    if arguments[:1] == ["--self-test"]:
        from rob_run.selftest import run as self_test

        return self_test(Path(arguments[1] if len(arguments) > 1 else "rob-run-self-test.txt").resolve())
    return main()


if __name__ == "__main__":
    raise SystemExit(run())
