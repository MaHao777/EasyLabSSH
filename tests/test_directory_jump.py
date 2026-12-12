import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from easylabssh.files import Entry, FileService
from easylabssh.paths import remote_path
from easylabssh.ui.files import Browser
from easylabssh.ui.workers import Workers


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


class Jobs:
    def __init__(self):
        self.pending = []

    def run(self, function, success, failure):
        self.pending.append((function, success, failure))

    def finish(self, index=0):
        function, success, failure = self.pending.pop(index)
        try:
            result = function()
        except OSError as error:
            failure(error)
        else:
            success(result)

    def flush(self):
        while self.pending:
            self.finish()


class Server:
    def __init__(self):
        self.requests = []
        self.drive_requests = 0

    def remote_drives(self):
        self.drive_requests += 1
        return ["C:\\", "D:\\", "E:\\"]

    def list(self, remote, value, *, folders_only=False):
        assert remote
        path = remote_path(value, "/C:/home")
        self.requests.append((path, folders_only))
        if path == "/D:/":
            raise PermissionError("访问被拒绝")
        children = {
            "/C:/": ["home"],
            "/C:/home": ["work"],
            "/E:/": ["data", "实验", "hidden", "notes.txt"],
            "/E:/实验": ["样本"],
        }.get(path, [])
        return path, [Entry(name, path.rstrip("/") + "/" + name, "." not in name,
                            0, 0, hidden=name == "hidden") for name in children]


@pytest.fixture
def remote(app):
    jobs = Jobs()
    browser = Browser(jobs, True)
    browser.bind(Server(), "/C:/home")
    browser.show()
    jobs.flush()
    app.processEvents()
    yield browser, jobs
    browser.close()


def click(view, item):
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualItemRect(item).center())


def names(jump):
    tree = jump.folders
    return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())
            if not tree.topLevelItem(i).isHidden()]


def test_hover_expand_and_choose_only_commits_final_directory(remote):
    browser, jobs = remote
    browser.tree.setCurrentIndex(browser.tree.model().index(0, 0))
    browser.quick.click()
    jump = browser.jump
    jobs.flush()
    QTest.qWait(20)
    drive = jump.places.findItems("E:\\", Qt.MatchFlag.MatchExactly)[0]
    QTest.mouseMove(jump.places.viewport(), jump.places.visualItemRect(drive).center())
    QTest.qWait(250)
    jobs.flush()
    assert names(jump) == ["data", "实验"]
    jump.search.setText("实验")
    assert names(jump) == ["实验"]
    parent = jump.folders.topLevelItem(1)
    rectangle = jump.folders.visualItemRect(parent)
    point = rectangle.center()
    point.setX(rectangle.left() - jump.folders.indentation() // 2)
    QTest.mouseClick(jump.folders.viewport(), Qt.MouseButton.LeftButton, pos=point)
    jobs.flush()
    assert parent.isExpanded() and parent.child(0).text(0) == "样本"
    assert browser.current == browser.path.text() == "/C:/home"
    assert browser.ready and browser.tree.entries()[0].name == "work"
    click(jump.folders, parent.child(0))
    jobs.flush()
    assert not jump.isVisible()
    assert browser.current == "/E:/实验/样本"


def test_old_previews_errors_hidden_filter_and_disconnect(remote):
    browser, jobs = remote
    browser.show_hidden.click()
    browser.quick.click()
    jump = browser.jump
    jobs.flush()
    jump.places.setCurrentRow(1)
    jobs.flush()
    assert "访问被拒绝" in jump.status.text()
    assert browser.ready and browser.current == "/C:/home"
    jump.places.setCurrentRow(0)
    jump.places.setCurrentRow(2)
    jobs.finish(-1)
    jobs.flush()
    assert names(jump) == ["data", "实验", "hidden"]
    jump.places.setCurrentRow(1)
    browser.bind(None)
    jobs.flush()
    assert not jump.isVisible() and not browser.current


def test_queued_reads_skip_superseded_directories_and_closed_popups(remote):
    browser, jobs = remote
    server = browser.service
    browser.quick.click()
    browser.jump.hide()
    jobs.flush()
    assert not server.drive_requests
    browser.quick.click()
    jobs.finish()
    browser.jump.places.setCurrentRow(1)
    browser.jump.places.setCurrentRow(2)
    jobs.flush()
    assert server.requests == [("/C:/home", False), ("/E:/", True)]
    browser.jump.hide()
    browser.navigate("/D:/")
    browser.navigate("/C:/home/work")
    jobs.flush()
    assert server.requests[2:] == [("/C:/home/work", False)]


def test_typing_during_remote_load_keeps_query_and_correct_status(remote):
    browser, jobs = remote
    browser.quick.click()
    jump = browser.jump
    jump.search.setText("DATA")
    assert "正在读取盘符" in jump.status.text()
    jobs.finish()
    assert "正在读取文件夹" in jump.status.text()
    jobs.flush()
    assert "没有匹配" in jump.status.text()
    jump.places.setCurrentRow(1)
    jobs.flush()
    jump.search.setText("DA")
    assert "访问被拒绝" in jump.status.text()
    jump.places.setCurrentRow(2)
    jobs.flush()
    assert names(jump) == ["data"]
    QTest.keyClick(jump.search, Qt.Key.Key_Return)
    jobs.flush()
    assert browser.current == "/E:/data"


def test_late_subfolder_listing_does_not_touch_reopened_popup(remote):
    browser, jobs = remote
    browser.quick.click()
    jump = browser.jump
    jobs.flush()
    jump.folders.topLevelItem(0).setExpanded(True)
    assert len(jobs.pending) == 1
    jump.hide()
    browser.quick.click()
    jobs.finish(-1)
    jobs.finish(-1)
    jobs.flush()
    assert names(jump) == ["home"]
    assert not jump.folders.topLevelItem(0).childCount()


def test_recent_paths_enter_escape_and_drive_root(remote):
    browser, jobs = remote
    for path in ["/E:/实验/样本", "/D:/", "/C:/home", "/C:/home"]:
        browser.navigate(path)
        jobs.flush()
    browser.quick.click()
    jump = browser.jump
    jobs.flush()
    assert names(jump) == [r"E:\实验\样本"]
    QTest.keyClick(jump.search, Qt.Key.Key_Return)
    jobs.flush()
    assert browser.current == "/E:/实验/样本"
    browser.quick.click()
    jobs.flush()
    QTest.keyClick(jump.search, Qt.Key.Key_Escape)
    assert not jump.isVisible() and browser.current == "/E:/实验/样本"
    browser.quick.click()
    jobs.flush()
    click(jump.places, jump.places.findItems("C:\\", Qt.MatchFlag.MatchExactly)[0])
    jobs.flush()
    assert browser.current == "/C:/"
    browser.bind(Server(), "/C:/home")
    jobs.flush()
    browser.quick.click()
    jobs.flush()
    assert names(jump) == ["home"]


def test_local_picker_uses_real_paths_and_keeps_path_entry(app, tmp_path):
    workers = Workers()
    browser = Browser(workers, False)
    browser.show()

    def settle():
        assert workers.pool.waitForDone(3000)
        app.processEvents()

    try:
        target = tmp_path / "实验 数据"
        target.mkdir()
        browser.bind(FileService(), str(target))
        settle()
        browser.path.setText(str(tmp_path))
        QTest.keyClick(browser.path, Qt.Key.Key_Return)
        settle()
        browser.quick.click()
        settle()
        assert names(browser.jump) == [str(target)]
        click(browser.jump.folders, browser.jump.folders.topLevelItem(0))
        settle()
        assert browser.current == str(target)
    finally:
        browser.close()
        assert workers.pool.waitForDone(3000)
