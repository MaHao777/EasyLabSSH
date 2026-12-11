import os
import time
from pathlib import Path

import paramiko
import pytest

from easylabssh.files import FileService
from easylabssh.paths import checked_name, remote_parent, remote_path, windows_path
from easylabssh.remote import task_state
from easylabssh.ssh import AskHostPolicy, UnknownHost, ps_literal, remote_error
from easylabssh.storage import Profile, ProfileStore


@pytest.mark.parametrize(("value", "expected"), [
    ("E:\\Research\\数据", "/E:/Research/数据"),
    ("../Archive", "/C:/Users/Archive"),
    ("~/项目", "/C:/Users/lab_user/项目"),
    ("C:/../../", "/C:/"),
    ("/D:", "/D:/"),
])
def test_windows_remote_paths(value, expected):
    assert remote_path(value, "/C:/Users/lab_user") == expected
    assert windows_path(expected).startswith(expected[1:3] + "\\")
    assert remote_parent("/D:/") == "/D:/"


@pytest.mark.parametrize("name", ["..", "bad/name", "with:", "NUL.txt", "COM1", "trailing "])
def test_rejects_invalid_windows_names(name):
    with pytest.raises(ValueError):
        checked_name(name)


def test_profiles_store_password_encrypted(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows DPAPI")
    store = ProfileStore(tmp_path)
    profile = Profile(workdir="E:\\科研")
    secret = "凭据-dpapi-test"
    store.save([profile])
    store.remember(profile, secret)
    assert store.load() == [profile]
    assert store.password(profile) == secret
    assert all(secret.encode() not in path.read_bytes() for path in tmp_path.rglob("*") if path.is_file())
    store.remember(profile, "")
    assert store.password(profile) == ""


def test_unknown_key_is_not_implicitly_saved(tmp_path):
    store = ProfileStore(tmp_path)
    key = paramiko.ECDSAKey.generate()
    with pytest.raises(UnknownHost) as error:
        AskHostPolicy().missing_host_key(None, "[lab]:2222", key)
    assert error.value.fingerprint.startswith("SHA256:")
    assert not store.known_hosts.exists()
    store.pin(error.value.hostname, key)
    known = paramiko.HostKeys(str(store.known_hosts))
    assert known.check("[lab]:2222", key)
    assert not known.check("[lab]:2222", paramiko.ECDSAKey.generate())


def test_literals_and_powershell_diagnostic():
    assert ps_literal("D:\\a'b&$c") == "'D:\\a''b&$c'"
    data = b'#< CLIXML\r\n<Objs><S S="Error">File not found_x000D__x000A_</S></Objs>'
    assert remote_error(data) == "File not found"


def test_local_file_operations(tmp_path):
    service = FileService()
    service.mkdir(False, str(tmp_path), "实验 数据")
    directory = tmp_path / "实验 数据"
    file = directory / "a.bin"
    file.write_bytes(b"pass")
    _, items = service.list(False, str(directory))
    assert [(row.name, row.size, row.directory) for row in items] == [("a.bin", 4, False)]
    service.rename(False, str(file), "b.bin")
    assert (directory / "b.bin").read_bytes() == b"pass"
    service.delete(False, [str(directory)])
    assert not directory.exists()


def test_task_state_rejects_return_from_terminal():
    state = {"status": "queued"}
    task_state.transition(state, "running", started_at=time.time())
    task_state.transition(state, "succeeded", exit_code=0)
    assert state["finished_at"] >= state["started_at"]
    with pytest.raises(ValueError):
        task_state.transition(state, "running")


def test_runner_recovery_does_not_treat_reused_pid_as_alive(tmp_path, monkeypatch):
    state = {
        "status": "running", "runner": {"pid": 42, "identity": 100},
        "updated_at": time.time(),
    }
    task_state.write_json(tmp_path / "state.json", state)
    monkeypatch.setattr(task_state, "process_identity", lambda _: 101)
    assert task_state.effective_state(tmp_path)["status"] == "failed"
    assert task_state.read_json(tmp_path / "state.json")["status"] == "running"


def test_qt_main_window_opens_and_navigates(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from easylabssh.app import MainWindow
    from easylabssh.ui.theme import STYLE

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(STYLE)
    window = MainWindow(ProfileStore(tmp_path))
    window.show()
    assert window.stack.currentWidget() is window.monitor
    headings = ("服务器状态", "文件管理", "任务管理", "设置", "使用说明")
    assert [button.text() for button in window.navigation.buttons()] == list(headings)
    for index, heading in enumerate(headings):
        window.navigation.button(index).click()
        QTest.qWait(20)
        assert window.heading.text() == heading
        assert window.stack.currentWidget().isVisible()
    window.show_page(0)
    assert window.navigation.checkedId() == 0
    window.monitor.guide_button.click()
    assert window.stack.currentWidget() is window.guide
    assert window.navigation.checkedId() == 4
    window.close()
    assert window.workers.pool.waitForDone(2000)
