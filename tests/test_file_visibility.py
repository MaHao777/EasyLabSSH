import os
import stat
import subprocess
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from easylabssh.files import FileService, local_entry, remote_entry, scan_local, scan_remote


class DirectorySession:
    home = "/E:/"

    def __init__(self, hidden):
        self.hidden = hidden
        self.queries = []
        self.read_aheads = []
        self.names = ["Share", "$RECYCLE.BIN", "Users", "System Volume Information", ".git", "实验"]

    def sftp(self):
        return nullcontext(self)

    def listdir_attr(self, path):
        return [SimpleNamespace(filename=name, st_mode=stat.S_IFDIR, st_size=0, st_mtime=0)
                for name in self.names]

    def listdir_iter(self, path, read_aheads):
        self.read_aheads.append(read_aheads)
        return iter(self.listdir_attr(path))

    def json(self, source):
        self.queries.append(source)
        if self.hidden is None:
            raise RuntimeError("PowerShell unavailable")
        return self.hidden


@pytest.mark.skipif(os.name != "nt", reason="Windows file attributes")
def test_local_attributes_do_not_exclude_files_from_upload(tmp_path):
    (tmp_path / ".env").write_text("visible")
    (tmp_path / "hidden").mkdir()
    (tmp_path / "hidden" / "data").write_bytes(b"test")
    (tmp_path / "system.txt").touch()
    subprocess.run(["attrib", "+H", str(tmp_path / "hidden")], check=True)
    subprocess.run(["attrib", "+S", str(tmp_path / "system.txt")], check=True)

    service = FileService()
    _, entries = service.list(False, str(tmp_path))
    assert {e.name for e in entries if e.hidden} == {"hidden", "system.txt"}
    manifest = service._manifest(local_entry(tmp_path), (), scan_local, lambda: False)
    assert {path for _, path in manifest} == {
        (), (".env",), ("hidden",), ("hidden", "data"), ("system.txt",),
    }


def test_remote_attributes_are_queried_once_with_a_literal_path():
    session = DirectorySession(["实验"])
    _, entries = FileService(session).list(True, "E:/[lab]/O'Brien")
    assert {e.name for e in entries if e.hidden} == {"实验"}
    query, = session.queries
    assert r"-LiteralPath 'E:\[lab]\O''Brien'" in query
    assert "-Attributes Hidden,System" in query


def test_unsupported_metadata_channel_falls_back_to_a_literal_query():
    session = DirectorySession(["实验"])

    def unavailable(path):
        raise EOFError

    session.directory_metadata = SimpleNamespace(query=unavailable)
    _, entries = FileService(session).list(True, "E:/[lab]/O’Brien")
    assert {e.name for e in entries if e.hidden} == {"实验"}
    assert r"-LiteralPath 'E:\[lab]\O’’Brien'" in session.queries[0]


@pytest.mark.parametrize("drives", [["C:\\", "\\\\share\\path"], [1], "D:\\", ["C:\\temp"]])
def test_rejects_non_drive_paths_in_remote_drive_responses(drives):
    with pytest.raises(ValueError):
        FileService(DirectorySession(drives)).remote_drives()


def test_attribute_failure_keeps_sftp_access_and_only_hides_known_root_directories():
    session = DirectorySession(None)
    service = FileService(session)
    _, root = service.list(True, "E:/")
    _, nested = service.list(True, "E:/archive")
    assert {e.name for e in root if e.hidden} == {"$RECYCLE.BIN", "System Volume Information"}
    assert {e.name for e in nested if not e.hidden} == set(session.names)


def test_download_manifest_does_not_filter_or_query_hidden_names():
    session = DirectorySession(["实验"])
    parent = remote_entry("/E:/Share", session.listdir_attr("/E:/")[0])

    def scan(path):
        return scan_remote(session, path) if path == parent.path else []

    manifest = FileService(session)._manifest(parent, (), scan, lambda: False)
    assert {path for _, path in manifest if path} == {(name,) for name in session.names}
    assert not session.queries
    assert not session.read_aheads


def test_remote_browsing_pipelines_bounded_reads_and_filters_regular_files():
    session = DirectorySession(["实验"])
    items = session.listdir_attr("/E:/")
    items[1].st_mode = stat.S_IFREG
    session.listdir_attr = lambda path: items
    _, entries = FileService(session).list(True, "E:/", folders_only=True)
    assert len(session.read_aheads) == 1 and 1 < session.read_aheads[0] <= 16
    assert {e.name for e in entries} == set(session.names) - {items[1].filename}
    assert [e.name for e in entries if e.hidden] == ["实验"]


@pytest.mark.parametrize("name", ["../other", r"..\other", "/C:/outside", "sub/name", "file:stream"])
def test_sftp_cannot_supply_a_path_instead_of_a_name(name):
    session = DirectorySession([])
    session.names = [name]
    with pytest.raises(ValueError):
        FileService(session).list(True, "E:/")


def test_local_preview_only_returns_folders_and_observes_changes(tmp_path):
    (tmp_path / "notes.txt").touch()
    (tmp_path / "folder").mkdir()
    service = FileService()
    assert [e.name for e in service.list(False, str(tmp_path), folders_only=True)[1]] == ["folder"]
    (tmp_path / "folder").rename(tmp_path / "renamed")
    assert [e.name for e in service.list(False, str(tmp_path), folders_only=True)[1]] == ["renamed"]


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def visible_names(browser):
    tree = browser.tree
    rows = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    return [row.text(0) for row in rows if not row.isHidden()]


@pytest.mark.parametrize("manage", [True, False])
def test_browser_toggles_cached_entries_and_drops_hidden_selection(app, manage):
    from easylabssh.ui.files import Browser
    from easylabssh.ui.workers import Workers

    session = DirectorySession(["$RECYCLE.BIN", "System Volume Information"])
    session.names = session.names[:4]
    workers = Workers()
    browser = Browser(workers, True, manage=manage)
    browser.bind(FileService(session), "E:/")
    assert workers.pool.waitForDone(3000)
    app.processEvents()
    assert visible_names(browser) == ["Share", "Users"]
    assert browser.message.text() == "2 项 · 已隐藏 2 项"
    browser.show_hidden.click()
    assert visible_names(browser) == ["$RECYCLE.BIN", "Share", "System Volume Information", "Users"]
    assert browser.message.text() == "4 项"
    browser.tree.setCurrentItem(browser.tree.topLevelItem(0))
    assert browser.tree.entries()[0].name == "$RECYCLE.BIN"
    browser.show_hidden.click()
    assert not browser.tree.entries()
    assert browser.tree.currentItem() is None or not browser.tree.currentItem().isHidden()
    assert visible_names(browser) == ["Share", "Users"]
    browser.show_hidden.click()
    assert not browser.tree.entries()
    assert len(session.queries) == 1
    browser.close()


def test_hidden_selection_does_not_clear_visible_selection_on_fallback(app):
    from easylabssh.ui.files import Browser
    from easylabssh.ui.workers import Workers

    session = DirectorySession(None)
    session.names = session.names[:4]
    workers = Workers()
    browser = Browser(workers, True)
    browser.bind(FileService(session), "E:/")
    assert workers.pool.waitForDone(3000)
    app.processEvents()
    assert "部分隐藏属性无法读取" in browser.message.text()
    browser.show_hidden.click()
    browser.tree.setCurrentItem(browser.tree.topLevelItem(0))
    browser.tree.selectAll()
    browser.show_hidden.click()
    assert {e.name for e in browser.tree.entries()} == {"Share", "Users"}
    browser.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows file attributes")
def test_local_browser_with_only_hidden_files(app, tmp_path):
    from easylabssh.ui.files import Browser
    from easylabssh.ui.workers import Workers

    file = tmp_path / "hidden.txt"
    file.touch()
    subprocess.run(["attrib", "+H", str(file)], check=True)
    workers = Workers()
    browser = Browser(workers, False)
    browser.bind(FileService(), str(tmp_path))
    assert workers.pool.waitForDone(3000)
    app.processEvents()
    assert visible_names(browser) == []
    assert browser.message.text() == "0 项 · 已隐藏 1 项"
    browser.show_hidden.click()
    assert visible_names(browser) == ["hidden.txt"]
    browser.close()
