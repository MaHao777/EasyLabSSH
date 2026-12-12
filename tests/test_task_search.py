from datetime import datetime
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from easylabssh.ui.tasks import ROLE, TasksPage


@pytest.fixture
def page(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    widget = TasksPage(Mock())
    widget.bind(object())
    yield widget
    widget.bind(None)
    widget.close()
    app.processEvents()


def task(task_id, **fields):
    state = dict(id=task_id, kind="python", status="running", name="Train.py",
                 cwd=r"E:\实验", created_at=1700000000, started_at=1700000001,
                 runner={"pid": 9090})
    return dict(state, **fields)


def visible_ids(page):
    rows = (page.table.topLevelItem(i) for i in range(page.table.topLevelItemCount()))
    return [row.data(0, ROLE)["id"] for row in rows if not row.isHidden()]


def finish_poll(page, tasks, log=None):
    _, done, _ = page.workers.run.call_args.args
    done((tasks, log))


def test_active_log_uses_one_poll_and_reuses_unchanged_rows(page):
    rows = [task("first")]
    page.service = Mock()
    page.service.poll.return_value = (rows, (4, b"one\n"))
    page.update_rows(rows)
    item = page.table.topLevelItem(0)
    page.table.setCurrentItem(item)
    query, done, _ = page.workers.run.call_args.args
    done(query())
    page.service.poll.assert_called_once_with("first", 0)
    assert not page.service.list.called and not page.service.log.called
    assert page.table.topLevelItem(0) is item and page.offset == 4
    assert page.timer.interval() <= 1250
    page.poll()
    finish_poll(page, [task("first", status="succeeded")])
    assert page.timer.interval() == 2500


def test_terminal_tab_skips_background_polls(page):
    page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    page.tabs.setCurrentWidget(page.terminal)
    page.show()
    QApplication.processEvents()
    page.workers.reset_mock()
    page.busy = False
    page.tick()
    page.workers.run.assert_not_called()
    page.tabs.setCurrentIndex(0)
    assert page.workers.run.called


def test_search_matches_words_locally_in_running_python_fields(page):
    job = task("a1b2c3", script=r"D:\Models\Train.py", interpreter=r"D:\Venv\python.exe",
               args=["--dataset", "测试集 A"], pid=8426)
    rows = [task("done", status="succeeded"), task("queue", status="queued"),
            task("env", kind="conda"), task("stop", stopping=True),
            task("other", cwd=r"E:\other"), job]
    page.update_rows(rows)
    assert page.search.isClearButtonEnabled()
    for query in ("  trN   实验 ", "mdl vNv", "dTSt 测集", "a12c", "8426"):
        page.search.setText(query)
        assert visible_ids(page) == [job["id"]]
    for query in ("nrt", "trn实验", "9090"):
        page.search.setText(query)
        assert not visible_ids(page)
        assert "没有匹配" in page.status.text()
    for query in ("  ", ""):
        page.search.setText(query)
        assert visible_ids(page) == [row["id"] for row in rows]
    page.workers.run.assert_not_called()


def test_enter_selects_first_match_and_refresh_retains_details_and_log(page):
    job = task("a1b2c3", script=r"D:\train.py", interpreter=r"C:\python.exe",
               args=["--data", "A B"], pid=8426)
    rows = [task("finished", status="failed"), job, task("other")]
    page.update_rows(rows)
    page.search.setText("trn 实验")
    QTest.keyClick(page.search, Qt.Key.Key_Return)
    assert page.selected()["id"] == job["id"] and page.stop.isEnabled()
    finish_poll(page, rows, (4, b"one\n"))
    page.show_details.click()
    assert not page.details.isHidden() and page.details.isReadOnly()
    text = page.details.toPlainText()
    for field in ("id", "script", "cwd", "interpreter", "pid"):
        assert str(job[field]) in text
    assert "--data" in text and "A B" in text and "9090" not in text
    assert "启动进程 PID" in text
    assert datetime.fromtimestamp(job["started_at"]).strftime("%Y-%m-%d %H:%M:%S") in text
    page.details.selectAll()
    page.search.setText("TRN")
    page.refresh.click()
    finish_poll(page, rows[::-1], (8, b"two\n"))
    assert page.selected()["id"] == job["id"] and page.details.textCursor().hasSelection()
    assert page.log.toPlainText() == "one\ntwo\n" and page.offset == 8
    page.refresh.click()
    finish_poll(page, [task(job["id"], status="succeeded"), task("other")], (12, b"end\n"))
    assert visible_ids(page) == ["other"]
    assert page.selected() is None and not page.stop.isEnabled()
    assert page.log_task is None and not page.log.toPlainText() and page.offset == 0
    assert not page.details.toPlainText() and not page.show_details.isEnabled()


def test_legacy_job_filter_changes_and_late_poll_after_disconnect(page):
    rows = [task("legacy"), task("conda", kind="conda")]
    page.update_rows(rows)
    page.search.setText("trn")
    QTest.keyClick(page.search, Qt.Key.Key_Return)
    page.show_details.click()
    assert "legacy" in page.details.toPlainText() and "9090" not in page.details.toPlainText()
    page.search.setText("missing")
    finish_poll(page, rows, (4, b"old\n"))
    assert page.selected() is None and not page.stop.isEnabled()
    assert not page.log.toPlainText() and not page.details.toPlainText()
    page.search.setText("实验")
    QTest.keyClick(page.search, Qt.Key.Key_Return)
    assert page.selected()["id"] == "legacy"
    page.bind(None)
    finish_poll(page, rows, (4, b"old\n"))
    assert not page.search.isEnabled() and not page.search.text()
    assert not visible_ids(page) and not page.log.toPlainText() and not page.stop.isEnabled()
    assert not page.details.toPlainText() and not page.show_details.isEnabled()


def test_hidden_conda_completion_still_reloads_environments_once(page, monkeypatch):
    reload_envs = Mock()
    monkeypatch.setattr(page, "load_environments", reload_envs)
    page.search.setText("trn")
    page.update_rows([task("env", kind="conda")])
    for _ in range(2):
        page.refresh.click()
        finish_poll(page, [task("env", kind="conda", status="succeeded")])
        assert not visible_ids(page)
    reload_envs.assert_called_once_with()


def test_long_task_paths_keep_details_and_logs_within_a_narrow_window(page):
    page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    page.resize(742, 570)
    page.show()
    job = task("long", name="train_" * 24 + ".py", cwd="E:\\" + "experiment_" * 12)
    page.update_rows([job])
    page.search.setText("trn")
    QTest.keyClick(page.search, Qt.Key.Key_Return)
    page.show_details.click()
    QApplication.processEvents()
    assert page.width() == 742
    assert page.log.isVisible() and page.details.isVisible()
    assert job["name"] in page.details.toPlainText() and job["cwd"] in page.details.toPlainText()
