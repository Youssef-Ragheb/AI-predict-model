"""The desktop interface, driven without a display. Every modal question is answered by the test."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import Qt, QThreadPool  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from rob_run import app as app_module  # noqa: E402
from rob_run.capture import permission  # noqa: E402
from rob_run.domain.models import SessionStatus  # noqa: E402
from rob_run.domain.wheels import GameRuleConfig  # noqa: E402
from rob_run.evidence.gate import NO_EDGE  # noqa: E402
from rob_run.ocr.reader import RoiProfile  # noqa: E402
from rob_run.reporting import queries  # noqa: E402
from rob_run.runtime import bootstrap  # noqa: E402
from rob_run.runtime.paths import AppPaths  # noqa: E402
from rob_run.runtime.settings import load_settings  # noqa: E402
from rob_run.ui import dialogs  # noqa: E402
from rob_run.ui.common import table_text  # noqa: E402
from rob_run.ui.main_window import HIGH_CONTRAST, SCREENS, MainWindow  # noqa: E402
from rob_run.ui.screens.backtest_lab import BacktestLab  # noqa: E402
from rob_run.ui.screens.champion import Champion  # noqa: E402
from rob_run.ui.screens.dashboard import Dashboard  # noqa: E402
from rob_run.ui.screens.data_management import DataManagement  # noqa: E402
from rob_run.ui.screens.import_data import ImportData  # noqa: E402
from rob_run.ui.screens.live_session import LiveSession  # noqa: E402
from rob_run.ui.screens.manual_entry import ManualEntry  # noqa: E402
from rob_run.ui.screens.prediction_center import PredictionCenter  # noqa: E402
from rob_run.ui.screens.prediction_history import PredictionHistory  # noqa: E402
from rob_run.ui.screens.review_queue import ReviewQueue  # noqa: E402
from rob_run.ui.screens.roi_config import RoiConfig  # noqa: E402
from rob_run.ui.screens.settings import SettingsScreen  # noqa: E402
from rob_run.ui.screens.stats_lab import StatsLab  # noqa: E402
from rob_run.ui.screens.training import Training  # noqa: E402
from rob_run.ui.state import AppState  # noqa: E402

EU = GameRuleConfig.default_european()
COLOUR = dict(zip(EU.labels, EU.colours))
FILL = {"red": (40, 40, 235), "black": (30, 30, 30), "green": (40, 160, 40)}
PROFILE = RoiProfile()


def drawn_badge(label):
    badge = np.full((110, 110, 3), FILL[COLOUR[label]], np.uint8)
    (width, height), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 1.2, 3)
    cv2.putText(badge, label, ((110 - width) // 2, (110 + height) // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3, cv2.LINE_AA)
    return badge


def screenshot(label=None):
    frame = np.full((1080, 1920, 3), (60, 150, 220), np.uint8)
    if label is not None:
        frame[PROFILE.y : PROFILE.y + 110, PROFILE.x : PROFILE.x + 110] = drawn_badge(label)
    return frame


class Script:
    """Answers the program's questions in order and keeps what it showed."""

    def __init__(self):
        self.shown: list[str] = []
        self.answers: list = []

    def say(self, *answers):
        self.answers.extend(answers)

    def next(self, kind, text):
        assert self.answers, f"unexpected question ({kind}): {text}"
        return self.answers.pop(0)

    def last(self):
        return self.shown[-1] if self.shown else ""


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def script(monkeypatch):
    s = Script()
    monkeypatch.setattr(dialogs, "info", lambda parent, text: s.shown.append(text))
    monkeypatch.setattr(dialogs, "warn", lambda parent, text: s.shown.append(text))
    monkeypatch.setattr(dialogs, "ask", lambda parent, text: s.next("ask", text))
    monkeypatch.setattr(dialogs, "ask_text", lambda parent, title, label, default="": s.next("text", label))
    monkeypatch.setattr(dialogs, "ask_int", lambda parent, title, label, value, low, high: s.next("int", label))
    monkeypatch.setattr(dialogs, "ask_choice", lambda parent, title, label, items: s.next("choice", label))
    monkeypatch.setattr(dialogs, "pick_file", lambda parent, title, pattern: s.next("file", title))
    monkeypatch.setattr(dialogs, "pick_folder", lambda parent, title: s.next("folder", title))
    monkeypatch.setattr(dialogs, "save_file", lambda parent, title, default, pattern: s.next("save", title))
    return s


def settle():
    """Let background calculations finish and deliver their results."""
    QThreadPool.globalInstance().waitForDone()
    for _ in range(3):
        QApplication.processEvents()


def shut(window):
    if not getattr(window, "shut_", False):
        window.shut_ = True
        window.close()
        bootstrap.shutdown(window.state.context)


@pytest.fixture()
def paths(tmp_path):
    return AppPaths(tmp_path / "app")


@pytest.fixture()
def open_ui(qapp, paths, script):
    opened = []

    def open_():
        window = MainWindow(AppState(bootstrap.start(paths)))
        opened.append(window)
        return window

    yield open_
    for window in opened:
        shut(window)


def new_session(window, script, name="Evening"):
    script.say(name, "European (0-36)", "Test game", "Table 1", None)
    live = window.show_screen(LiveSession)
    live.new_session()
    live.start()
    assert window.state.session().status is SessionStatus.ACTIVE
    return window.state.session_id


def press(window, label):
    pad = window.show_screen(ManualEntry)
    QTest.mouseClick(pad.buttons[label], Qt.MouseButton.LeftButton)


def history(window):
    return table_text(window.show_screen(PredictionHistory).table)


# --- start ------------------------------------------------------------------------------------


def test_every_screen_opens_and_the_banner_says_no_edge(open_ui, script):
    window = open_ui()
    assert window.menu.count() == len(SCREENS) == 14
    assert window.banner.text().startswith(NO_EDGE)
    for cls in SCREENS:
        assert window.show_screen(cls) is window.pages.currentWidget()
    new_session(window, script)
    for cls in SCREENS:
        window.show_screen(cls)
    assert script.shown == []
    assert "Evening (active)" in window.banner.text()


def test_actions_without_a_session_explain_what_to_do(open_ui, script):
    window = open_ui()
    window.show_screen(PredictionCenter).generate()
    window.show_screen(StatsLab).run()
    window.show_screen(BacktestLab).run()
    window.show_screen(Training).train("logistic")
    window.show_screen(DataManagement).export()
    assert len(script.shown) == 5 and all("session" in text.lower() for text in script.shown)


# --- predict, record, score -----------------------------------------------------------------


def test_predict_record_score(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    center = window.show_screen(PredictionCenter)
    center.generate()
    assert "status PENDING" in center.header.text() and NO_EDGE in center.header.text()
    assert len(table_text(center.tables["NUMBER_DISTRIBUTION"])) == 12
    press(window, "17")
    rows = history(window)
    assert len(rows) == 1 and rows[0][4] == "EVALUATED" and rows[0][6] == "17" and rows[0][5] == "SELF_REPORTED"
    assert table_text(window.show_screen(ManualEntry).recent)[0][:4] == ["1", "OUTCOME", "17", "manual"]
    dashboard = window.show_screen(Dashboard)
    assert dashboard.verdict.text() == NO_EDGE
    assert {row[0] for row in table_text(dashboard.performance)} == {"Number", "Odd / even / zero", "Wheel sector"}
    assert all(row[1] == NO_EDGE for row in table_text(dashboard.evidence))
    assert queries.prediction_counts(window.state.context.factory, sid) == {"EVALUATED": 1}
    assert script.shown == []


def test_a_second_prediction_for_the_same_spin_is_refused(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    center = window.show_screen(PredictionCenter)
    center.generate()
    center.generate()
    assert len(script.shown) == 1
    assert queries.prediction_counts(window.state.context.factory, sid) == {"PENDING": 1}


def test_automatic_prediction_after_each_result(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    pad = window.show_screen(ManualEntry)
    pad.auto.setChecked(True)
    for label in ("3", "26", "0"):
        press(window, label)
    assert queries.prediction_counts(window.state.context.factory, sid) == {"EVALUATED": 2, "PENDING": 1}
    assert load_settings(window.state.context.paths.settings)[0].auto_generate is True


def test_missed_spin_ends_the_prediction_unscored(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    window.show_screen(PredictionCenter).generate()
    window.show_screen(ManualEntry).missed()
    assert history(window)[0][4] == "TARGET_MISSED"
    assert queries.performance(window.state.context.factory, session_id=sid) == {}
    window.show_screen(ManualEntry).gap()
    assert [row[1] for row in table_text(window.show_screen(ManualEntry).recent)] == ["GAP", "MISSED"]


def test_correction_keeps_the_original_and_rescores(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    window.show_screen(PredictionCenter).generate()
    press(window, "17")
    pad = window.show_screen(ManualEntry)
    pad.correct()
    assert "Select" in script.last()
    pad.recent.selectRow(0)
    script.say("18", "typing error")
    pad.correct()
    assert table_text(pad.recent)[0][2:5] == ["18", "manual", "yes"]
    assert history(window)[0][6] == "18"
    context = window.state.context
    assert context.sessions.current_labels(sid) == ["18"]
    with context.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT label FROM spin_outcomes").scalar() == "17"
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM evaluation_revisions").scalar() == 3
    pad.recent.selectRow(0)
    script.say("99", "nonsense")
    pad.correct()
    assert context.sessions.current_labels(sid) == ["18"]


def test_closing_with_a_pending_prediction_asks_and_ends_it(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    window.show_screen(PredictionCenter).generate()
    live = window.show_screen(LiveSession)
    script.say(True, False)
    live.close_session()
    assert window.state.session().status is SessionStatus.ACTIVE
    script.say(True, True)
    live.close_session()
    assert window.state.session().status is SessionStatus.CLOSED
    assert queries.prediction_counts(window.state.context.factory, sid) == {"SESSION_ENDED": 1}
    press(window, "5")
    assert window.state.context.sessions.current_labels(sid) == []


def test_restart_pauses_the_session_and_resume_asks_about_missed_spins(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    press(window, "8")
    window.show_screen(PredictionCenter).generate()
    shut(window)

    window = open_ui()
    assert window.state.session_id == sid and window.state.session().status is SessionStatus.PAUSED
    assert "paused" in window.banner.text()
    press(window, "9")
    assert window.state.context.sessions.current_labels(sid) == ["8"]
    script.say("Yes, a known number", 2)
    window.show_screen(LiveSession).start()
    assert window.state.session().status is SessionStatus.ACTIVE
    kinds = [row[1] for row in table_text(window.show_screen(ManualEntry).recent)]
    assert kinds == ["MISSED", "MISSED", "OUTCOME"]
    assert queries.prediction_counts(window.state.context.factory, sid) == {"TARGET_MISSED": 1}


# --- observation ----------------------------------------------------------------------------


def test_roi_screen_reads_a_screenshot_and_saves_the_position(open_ui, script, tmp_path):
    window = open_ui()
    new_session(window, script)
    picture = tmp_path / "shot.png"
    cv2.imwrite(str(picture), screenshot("17"))
    roi = window.show_screen(RoiConfig)
    script.say(picture)
    roi.load()
    assert "Number read: 17" in roi.reading.text() and "black" in roi.reading.text()
    roi.boxes["x"].setValue(300)
    assert "No badge" in roi.reading.text()
    roi.boxes["x"].setValue(5000)
    roi.save()
    assert len(script.shown) == 1 and table_text(roi.profiles) == []
    roi.boxes["x"].setValue(PROFILE.x)
    roi.save()
    rows = table_text(roi.profiles)
    assert len(rows) == 1 and rows[0][5] == "not validated" and rows[0][7].startswith("no")

    folder = tmp_path / "unseen"
    folder.mkdir()
    for label in ("5", "12", "30"):
        cv2.imwrite(str(folder / f"{label} x.png"), screenshot(label))
    roi.profiles.selectRow(0)
    script.say(folder)
    roi.validate()
    assert "Images counted: 3" in script.last() and "Not passed" in script.last()
    rows = table_text(roi.profiles)
    assert rows[0][5] == "3" and rows[0][7].startswith("no")


def test_screenshots_wait_for_confirmation_and_block_predictions(open_ui, script, tmp_path):
    window = open_ui()
    sid = new_session(window, script)
    state = window.state
    state.observation.save_roi_profile("Badge", "Test game", PROFILE.to_params())
    folder = tmp_path / "shots"
    folder.mkdir()
    cv2.imwrite(str(folder / "a.png"), screenshot("17"))
    cv2.imwrite(str(folder / "b.png"), screenshot())
    cv2.imwrite(str(folder / "c.png"), screenshot("4"))
    (folder / "d.png").write_bytes(b"not a picture")
    importer = window.show_screen(ImportData)
    script.say(folder)
    importer.import_folder()
    assert importer.progress.text().startswith("2 results wait in the Review Queue. 1 screenshots showed no badge. 1 files")
    assert "2 detected results wait" in window.banner.text()
    assert state.context.sessions.current_labels(sid) == []

    window.show_screen(PredictionCenter).generate()
    assert len(script.shown) == 1 and queries.prediction_counts(state.context.factory, sid) == {}

    review = window.show_screen(ReviewQueue)
    rows = table_text(review.table)
    assert [row[2] for row in rows] == ["17", "4"] and review.label.text() == "17"
    assert not review.crop.pixmap().isNull()
    review.confirm()
    assert state.context.sessions.current_labels(sid) == ["17"]
    review.label.setText("40")
    review.confirm()
    assert len(script.shown) == 2 and state.context.sessions.current_labels(sid) == ["17"]
    review.label.setText("14")
    QTest.keyClick(review.label, Qt.Key.Key_Return)
    assert state.context.sessions.current_labels(sid) == ["17", "14"]
    assert table_text(review.table) == [] and "wait in the Review Queue" not in window.banner.text()
    sources = [row[3] for row in table_text(window.show_screen(ManualEntry).recent)]
    assert sources == ["manual_review", "manual_review"]
    window.show_screen(PredictionCenter).generate()
    assert queries.prediction_counts(state.context.factory, sid) == {"PENDING": 1}


def test_a_recording_is_played_into_the_review_queue(open_ui, script, tmp_path):
    path = tmp_path / "rec.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (1920, 1080))
    if not writer.isOpened():
        pytest.skip("this OpenCV build cannot write a test video")
    for label in (None, "17", None, "32", None):
        for _ in range(40):
            writer.write(screenshot(label))
    writer.release()
    window = open_ui()
    sid = new_session(window, script)
    live = window.show_screen(LiveSession)
    script.say(path)
    live.play_recording()
    assert "Save a badge position" in script.last()
    window.state.observation.save_roi_profile("Badge", "Test game", PROFILE.to_params())
    live.refresh()
    script.say(path)
    live.play_recording()
    for _ in range(2000):
        if live.pipeline is None:
            break
        live.tick()
    assert live.pipeline is None and "recording has ended" in script.last()
    items = window.state.observation.queue(sid)
    assert [item.label for item in items] == ["17", "32"]
    assert window.state.context.sessions.current_labels(sid) == []


def test_live_capture_stays_off(open_ui, script):
    assert permission.LIVE_CAPTURE_AVAILABLE is False
    window = open_ui()
    sid = new_session(window, script)
    state = window.state
    state.observation.save_roi_profile("Badge", "Test game", PROFILE.to_params())
    permission.record_permission(state.context.factory, "Test game", granted=True, basis="test", confirmed_by="tester")
    state.notify()
    live = window.show_screen(LiveSession)
    assert not live.live_button.isEnabled() and "switched off" in live.capture_note.text()
    live.start_live()
    assert "switched off" in script.last() and live.pipeline is None and not live.timer.isActive()
    with state.context.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM capture_sessions").scalar() == 0
    assert "switched off" in window.show_screen(SettingsScreen).capture.text()
    assert state.context.sessions.current_labels(sid) == []


# --- analysis and models --------------------------------------------------------------------


def fill(window, count=60):
    sessions, sid = window.state.context.sessions, window.state.session_id
    rng = np.random.default_rng(3)
    for value in rng.integers(0, 37, count):
        sessions.record_manual_spin(sid, str(value))
    window.state.notify()


def test_csv_import_and_statistical_lab(open_ui, script, tmp_path):
    window = open_ui()
    file = tmp_path / "history.csv"
    rng = np.random.default_rng(1)
    file.write_text("result\n" + "\n".join(str(v) for v in rng.integers(0, 37, 400)) + "\nMISSED\n5\n", encoding="utf-8")
    importer = window.show_screen(ImportData)
    script.say(file)
    importer.import_file()
    assert "Imported as session" in script.last()
    bad = tmp_path / "bad.csv"
    bad.write_text("result\n77\n", encoding="utf-8")
    script.say(bad)
    importer.import_file()
    assert "invalid" in script.last()
    overview = queries.sessions_overview(window.state.context.factory)
    assert len(overview) == 1 and (overview[0].results, overview[0].missed) == (401, 1)

    live = window.show_screen(LiveSession)
    live.sessions.selectRow(0)
    assert window.state.session_id == overview[0].id
    lab = window.show_screen(StatsLab)
    lab.run()
    settle()
    assert lab.summary.text().startswith("401 results") and lab.run_button.isEnabled()
    assert len(table_text(lab.tests)) >= 3 and "never proof" in lab.limits.text()
    assert window.banner.text().startswith(NO_EDGE)


def test_backtest_is_stored_as_exploratory(open_ui, script):
    window = open_ui()
    new_session(window, script)
    lab = window.show_screen(BacktestLab)
    lab.run()
    assert "too few" in script.last()
    lab.source.setCurrentIndex(2)
    lab.spins.setValue(600)
    lab.run()
    assert not lab.run_button.isEnabled()
    settle()
    assert lab.run_button.isEnabled() and "Exploratory" in lab.status.text()
    assert {row[0] for row in table_text(lab.result)} == {"Number", "Odd / even / zero", "Wheel sector"}
    stored = table_text(lab.stored)
    assert len(stored) == 3 and stored[0][2].startswith("Simulation") and stored[0][5] == "600"
    with window.state.context.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM spin_outcomes").scalar() == 0
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM evidence_snapshots").scalar() == 0
    assert window.banner.text().startswith(NO_EDGE)


def test_training_needs_data_and_never_promotes(open_ui, script):
    window = open_ui()
    new_session(window, script)
    fill(window, 30)
    training = window.show_screen(Training)
    assert "30 real results" in training.status.text()
    training.train("logistic")
    settle()
    assert "logistic training needs" in script.last() and training.buttons[0].isEnabled()
    wheel = window.state.wheel_id()
    assert table_text(training.versions) == [] or window.state.context.learning.champion(wheel)
    with window.state.context.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM training_runs").scalar() == 0


def test_trained_models_are_stored_unused_and_offered_as_challengers(open_ui, script, tmp_path):
    window = open_ui()
    file = tmp_path / "history.csv"
    rng = np.random.default_rng(5)
    file.write_text("result\n" + "\n".join(str(v) for v in rng.integers(0, 37, 3100)) + "\n", encoding="utf-8")
    script.say(file)
    window.show_screen(ImportData).import_file()
    window.show_screen(LiveSession).sessions.selectRow(0)
    wheel, context = window.state.wheel_id(), window.state.context
    training = window.show_screen(Training)
    assert "3100 real results" in training.status.text() and "never trained" in training.status.text()

    training.train("calibration")
    assert training.cancel_button.isEnabled() and not training.buttons[0].isEnabled()
    training.cancel()
    settle()
    assert training.buttons[0].isEnabled() and not training.cancel_button.isEnabled()
    with context.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM training_runs").scalar() == 0

    shown = len(script.shown)
    for kind in ("logistic", "calibration"):
        training.train(kind)
        settle()
    assert len(script.shown) == shown + 2 and all("not in use" in text for text in script.shown[shown:])
    trained = [row for row in table_text(training.versions) if row[3] == "yes"]
    assert {row[1] for row in trained} == {"logistic", "temperature_calibrated"}
    assert "No training is due" in training.status.text()
    champion = window.show_screen(Champion)
    assert "dirichlet_shrinkage" in champion.status.text()
    offered = [champion.candidates.itemText(i) for i in range(champion.candidates.count())]
    assert sum(text.startswith("Trained version") for text in offered) == 2
    champion.candidates.setCurrentIndex(next(i for i, text in enumerate(offered) if "temperature_calibrated" in text))
    champion.register()
    assert table_text(champion.comparisons)[0][1] == "temperature_calibrated"
    assert [e.action for e in queries.champion_history(context.factory, wheel)] == ["INITIAL"]


def test_challenger_runs_in_shadow_and_cannot_be_promoted_early(open_ui, script):
    window = open_ui()
    sid = new_session(window, script)
    champion = window.show_screen(Champion)
    assert "dirichlet_shrinkage" in champion.status.text() and "No drift alarm" in champion.status.text()
    champion.candidates.setCurrentIndex(champion.candidates.findText("Built-in: ewma"))
    champion.register()
    rows = table_text(champion.comparisons)
    assert len(rows) == 1 and rows[0][1:5] == ["ewma", "0", "2000", "no"]
    for label in ("1", "2", "3"):
        window.state.predict(None)
        window.state.context.sessions.record_manual_spin(sid, label)
    window.state.notify()
    assert table_text(champion.comparisons)[0][2] == "3"
    assert {row[3] for row in history(window)} == {"OFFICIAL", "SHADOW"}
    assert queries.prediction_counts(window.state.context.factory, sid) == {"EVALUATED": 3}

    champion = window.show_screen(Champion)
    before = len(script.shown)
    champion.look()
    assert len(script.shown) == before + 1 and "Select" in script.last()
    champion.comparisons.selectRow(0)
    champion.look()
    champion.comparisons.selectRow(0)
    script.say(True)
    champion.promote()
    assert len(script.shown) == before + 3
    wheel = window.state.wheel_id()
    assert "dirichlet_shrinkage" in champion.status.text()
    assert [e.action for e in queries.champion_history(window.state.context.factory, wheel)] == ["INITIAL"]


# --- data and settings ------------------------------------------------------------------------


def test_backup_restore_check_export_and_diagnostics(open_ui, script, tmp_path):
    window = open_ui()
    sid = new_session(window, script)
    press(window, "7")
    data = window.show_screen(DataManagement)
    data.backup()
    assert "Backup written and verified" in script.last()
    press(window, "8")
    assert window.state.context.sessions.current_labels(sid) == ["7", "8"]

    data = window.show_screen(DataManagement)
    rows = table_text(data.backups)
    manual = next(index for index, row in enumerate(rows) if row[1] == "manual")
    data.restore()
    assert "Select" in script.last()
    data.backups.selectRow(manual)
    script.say(False)
    data.restore()
    assert window.state.context.sessions.current_labels(sid) == ["7", "8"]
    data.backups.selectRow(manual)
    script.say(True)
    data.restore()
    assert script.last() == "The backup was restored."
    assert window.state.context.usable and window.state.context.sessions.current_labels(sid) == ["7"]
    assert any(row[1] == "safety" for row in table_text(data.backups))
    press(window, "9")
    assert window.state.context.sessions.current_labels(sid) == ["7"]  # the restored session is paused

    data = window.show_screen(DataManagement)
    data.check()
    assert "no problems" in script.last()
    target = tmp_path / "out.csv"
    script.say(target)
    data.export()
    assert target.read_text(encoding="utf-8").splitlines() == ["sequence,result,source,corrected", "1,7,manual,"]
    bundle = tmp_path / "diag.zip"
    script.say(bundle)
    data.diagnostics()
    assert bundle.stat().st_size > 0
    script.say(tmp_path / "missing.zip", True)
    data.restore_file()
    assert script.last().startswith("Nothing was restored") and window.state.context.usable


def test_unusable_database_leaves_only_restore(open_ui, script, paths):
    window = open_ui()
    sid = new_session(window, script)
    press(window, "7")
    window.show_screen(DataManagement).backup()
    shut(window)
    for suffix in ("", "-wal", "-shm"):
        paths.database.with_name(paths.database.name + suffix).unlink(missing_ok=True)
    paths.database.write_bytes(b"this is not a database" * 100)

    window = open_ui()
    assert not window.state.context.usable
    assert window.pages.currentWidget() is window.screen(DataManagement)
    assert "cannot be used" in window.banner.text() and NO_EDGE not in window.banner.text()
    window.show_screen(Dashboard)
    assert window.pages.currentWidget() is window.screen(DataManagement)
    window.show_screen(SettingsScreen)
    assert window.pages.currentWidget() is window.screen(SettingsScreen)
    data = window.show_screen(DataManagement)
    assert "CANNOT BE USED" in data.status.text()
    data.backup()
    assert "unusable" in script.last()
    rows = table_text(data.backups)
    data.backups.selectRow(next(index for index, row in enumerate(rows) if row[1] == "manual"))
    script.say(True)
    data.restore()
    assert "The backup was restored." in script.last() and "damaged database is kept" in script.last()
    assert window.state.context.usable and window.banner.text().startswith(NO_EDGE)
    assert window.state.context.sessions.current_labels(sid) == ["7"]
    assert window.show_screen(Dashboard) is window.pages.currentWidget()
    assert len(list(paths.database.parent.glob("damaged-*"))) == 1


def test_insert_key_hides_and_shows_the_window(open_ui, script, monkeypatch):
    import ctypes
    from ctypes import wintypes

    from rob_run.ui import hotkey

    window = open_ui()
    window.show()
    key = window.toggle_key
    key.release()
    # without the key the button only minimises, so the window can never get lost
    window.state.context.settings.toggle_key = False
    window.apply_toggle_key()
    assert not key.active and window.hide_button.text() == "Minimise"
    window.toggle_visible()
    assert window.isVisible() and window.isMinimized()
    window.toggle_visible()
    assert window.isVisible() and not window.isMinimized()

    monkeypatch.setattr(key, "register", lambda: setattr(key, "active", True) or True)
    monkeypatch.setattr(key, "release", lambda: setattr(key, "active", False))
    window.state.context.settings.toggle_key = True
    window.apply_toggle_key()
    assert window.hide_button.text() == "Hide (Insert)"
    window.hide_button.click()
    assert not window.isVisible()
    # Windows reports the key: only our own id toggles, everything else passes through untouched
    message = wintypes.MSG()
    message.message, message.wParam = hotkey.WM_HOTKEY, hotkey.HOTKEY_ID
    handled, _ = key._filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message))
    assert handled and window.isVisible()
    message.wParam = hotkey.HOTKEY_ID + 1
    assert key._filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message)) == (False, 0)
    assert window.isVisible()
    assert window.state.context.usable  # hiding never closes the data


def test_a_second_copy_refuses_to_start(open_ui, script, paths):
    window = open_ui()
    assert app_module.main(paths) == 1
    assert "already running" in script.last()
    assert window.state.context.usable


def test_settings_are_checked_saved_and_applied(open_ui, script, paths):
    window = open_ui()
    settings = window.show_screen(SettingsScreen)
    settings.user_name.setText("  ")
    settings.save()
    assert "must not be empty" in script.last() and not paths.settings.exists()
    settings.user_name.setText("Tester")
    settings.high_contrast.setChecked(True)
    settings.rolling_window.setValue(250)
    settings.save()
    assert window.styleSheet() == HIGH_CONTRAST
    stored = load_settings(paths.settings)[0]
    assert (stored.user_name, stored.high_contrast, stored.rolling_window) == ("Tester", True, 250)
    shut(window)
    window = open_ui()
    assert window.styleSheet() == HIGH_CONTRAST and window.state.context.settings.user_name == "Tester"
