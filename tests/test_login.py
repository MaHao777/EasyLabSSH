import os

import paramiko
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QPushButton

from easylabssh.app import MainWindow
from easylabssh.ssh import Session
from easylabssh.storage import Profile, ProfileStore
from easylabssh.ui.connection import ConnectionDialog
from easylabssh.ui.theme import STYLE


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    return app


def test_connection_input_visible_with_dark_palette(app, tmp_path):
    original = app.palette()
    dark = QPalette(original)
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.PlaceholderText):
        dark.setColor(role, QColor("#ffffff"))
    app.setPalette(dark)
    dialog = ConnectionDialog(ProfileStore(tmp_path))
    try:
        dialog.show()
        assert dialog.findChildren(QLineEdit) == [dialog.user, dialog.host, dialog.password]
        assert dialog.password.echoMode() == QLineEdit.EchoMode.Password
        for field, value in ((dialog.user, "researcher"), (dialog.host, "lab.example"),
                             (dialog.password, "test password")):
            field.setFocus()
            QTest.keyClicks(field, value)
            assert field.text() == value
            palette = field.palette()
            assert palette.color(QPalette.ColorRole.Text).lightness() < 90
            assert palette.color(QPalette.ColorRole.PlaceholderText) != palette.color(QPalette.ColorRole.Base)
        QTest.keyClick(dialog.password, Qt.Key.Key_Return)
        assert dialog.profile.port == 22
    finally:
        dialog.close()
        app.setPalette(original)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_login_saved_only_after_connection_and_managed_from_settings(app, tmp_path, monkeypatch):
    store = ProfileStore(tmp_path)
    window = MainWindow(store)
    window.show()
    assert window.stack.widget(3) is window.settings
    for page in (window.files, window.tasks, window.monitor):
        monkeypatch.setattr(page, "bind", lambda session: None)
    warnings = []
    calls = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[1]))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)

    class TestSession:
        active = True

        def close(self):
            self.active = False

    def ssh_login(profile, password, known_hosts):
        calls.append((profile, password))
        if password != "verified":
            raise paramiko.AuthenticationException()
        return TestSession()

    def submit_dialog(user, host, password):
        dialog = app.activeModalWidget()
        dialog.user.setText(user)
        dialog.host.setText(host)
        dialog.password.setText(password)
        dialog.commit()

    def wait_for_connection():
        assert window.workers.pool.waitForDone(2000)
        app.processEvents()

    monkeypatch.setattr(Session, "connect", ssh_login)
    try:
        QTimer.singleShot(0, lambda: submit_dialog("researcher", "lab.example", "wrong"))
        window.connect_button.click()
        wait_for_connection()
        assert warnings == ["连接失败"]
        assert store.load() == []
        assert not (tmp_path / "credentials").exists()

        settings_tab = next(button for button in window.findChildren(QPushButton, "nav")
                            if button.text() == "设置")
        settings_tab.click()
        assert window.stack.currentWidget() is window.settings
        QTimer.singleShot(0, lambda: submit_dialog("researcher", "lab.example", "verified"))
        window.settings.add.click()
        wait_for_connection()
        profile, _ = calls[-1]
        assert window.session and profile.port == 22
        assert store.load() == [profile]
        assert store.password(profile) == "verified"
        assert window.settings.selected() is profile
        assert not window.settings.connect_button.isEnabled()

        window.connect_button.click()
        wait_for_connection()
        prefilled = []

        def check_saved_login():
            dialog = app.activeModalWidget()
            prefilled.extend((dialog.user.text(), dialog.host.text(), dialog.password.text()))
            dialog.reject()

        QTimer.singleShot(0, check_saved_login)
        window.settings.connect_button.click()
        assert prefilled == ["researcher", "lab.example", "verified"]

        QTimer.singleShot(0, lambda: submit_dialog("new-user", "other.example", "new password"))
        window.settings.edit.click()
        updated, = store.load()
        assert (updated.user, updated.host, updated.port) == ("new-user", "other.example", 22)
        assert store.password(updated) == "new password"
        assert store.password(profile) == ""

        window.settings.remove.click()
        assert window.settings.entries.topLevelItemCount() == 0
        assert ProfileStore(tmp_path).load() == []
        assert store.password(updated) == ""
    finally:
        window.close()
        assert window.workers.pool.waitForDone(2000)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_saved_login_keeps_port_and_clears_cached_password_when_account_changes(app, tmp_path):
    store = ProfileStore(tmp_path)
    legacy = Profile(user="alex", host="server.example", port=2222, workdir="E:/Research")
    store.save_logins([legacy], (legacy, "old password"))
    dialog = ConnectionDialog(store, legacy)
    dialog.commit()
    assert dialog.profile is legacy

    dialog = ConnectionDialog(store, legacy)
    assert dialog.password.text() == "old password"
    dialog.user.setText("another-user")
    assert dialog.password.text() == ""
    dialog.password.setText("new password")
    dialog.commit()
    assert dialog.profile.port == 22
    assert dialog.profile.workdir == ""


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_failed_profile_write_rolls_back_credential_changes(tmp_path, monkeypatch):
    store = ProfileStore(tmp_path)
    original = Profile()
    replacement = Profile(host="lab.example")
    store.save_logins([original], (original, "old password"))

    def fail(_):
        raise OSError("profile write failed")

    monkeypatch.setattr(store, "save", fail)
    with pytest.raises(OSError, match="profile write failed"):
        store.save_logins([replacement], (replacement, "new password"), (original, ""))
    assert store.load() == [original]
    assert store.password(original) == "old password"
    assert store.password(replacement) == ""
