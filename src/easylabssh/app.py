import logging
import sys
from pathlib import Path

import paramiko
from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from . import __version__
from .ssh import Session, UnknownHost
from .storage import ProfileStore
from .ui.connection import ConnectionDialog
from .ui.files import FilesPage
from .ui.monitor import MonitorPage
from .ui.settings import SettingsPage
from .ui.tasks import TasksPage
from .ui.theme import STYLE
from .ui.workers import Workers


class MainWindow(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.setWindowTitle("EasyLabSSH")
        self.resize(1270, 795)
        self.setMinimumSize(970, 670)
        self.store = store
        try:
            self.profiles = store.load()
        except (OSError, ValueError, TypeError):
            logging.exception("Unable to read profiles")
            self.profiles = []
        self.session = None
        self.closing = False
        self.workers = Workers(self)
        self.files = FilesPage(self.workers)
        self.tasks = TasksPage(self.workers)
        self.monitor = MonitorPage(self.workers)
        self.settings = SettingsPage()
        self.settings.set_profiles(self.profiles)
        self.settings.new_login.connect(self.prompt_connection)
        self.settings.connect_login.connect(self.prompt_connection)
        self.settings.edit_login.connect(self.edit_login)
        self.settings.delete_login.connect(self.delete_login)
        self.stack = QStackedWidget()
        self.pages = (
            ("设置", "管理此 Windows 用户下保存的 SSH 登录信息。", self.settings),
            ("文件管理", "浏览本地和远程目录，在两栏之间传输文件。", self.files),
            ("任务管理", "启动可断线运行的后台任务，或打开远程 PowerShell。", self.tasks),
            ("服务器状态", "查看硬件用量和当前 SSH 连接。", self.monitor),
        )
        self.heading = QLabel()
        self.heading.setObjectName("heading")
        self.description = QLabel()
        self.description.setObjectName("muted")
        self.description.setWordWrap(True)
        self.connection = QLabel("未连接")
        self.connection.setObjectName("connection")
        self.connect_button = QPushButton("连接服务器")
        self.connect_button.setObjectName("primary")
        self.connect_button.clicked.connect(self.toggle_connection)
        top = QHBoxLayout()
        top.addWidget(self.heading)
        top.addStretch()
        top.addWidget(self.connection)
        top.addWidget(self.connect_button)
        surface = QWidget()
        surface.setObjectName("surface")
        content = QVBoxLayout(surface)
        content.setContentsMargins(20, 15, 20, 14)
        content.setSpacing(10)
        content.addLayout(top)
        content.addWidget(self.description)
        content.addWidget(self.stack, 1)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(174)
        menu = QVBoxLayout(sidebar)
        menu.setContentsMargins(14, 20, 14, 14)
        menu.setSpacing(7)
        brand = QLabel("EasyLabSSH")
        brand.setObjectName("brand")
        menu.addWidget(brand)
        menu.addSpacing(16)
        navigation = QButtonGroup(self)
        for i, (label, _, page) in enumerate(self.pages):
            self.stack.addWidget(page)
            button = QPushButton(label)
            button.setObjectName("nav")
            button.setCheckable(True)
            navigation.addButton(button, i)
            menu.addWidget(button)
        navigation.idClicked.connect(self.show_page)
        default_page = self.stack.indexOf(self.files)
        navigation.button(default_page).setChecked(True)
        menu.addStretch()
        version = QLabel(f"Windows  ·  v{__version__}")
        version.setObjectName("sidebarNote")
        menu.addWidget(version)
        outer = QWidget()
        layout = QHBoxLayout(outer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(sidebar)
        layout.addWidget(surface, 1)
        self.setCentralWidget(outer)
        self.show_page(default_page)
        self.statusBar().showMessage("已就绪")
        timer = QTimer(self)
        timer.timeout.connect(self.health)
        timer.start(2000)

    def show_page(self, index):
        title, description, _ = self.pages[index]
        self.heading.setText(title)
        self.description.setText(description)
        self.stack.setCurrentIndex(index)

    def toggle_connection(self):
        if self.session:
            self.disconnect("已断开 SSH 连接")
            return
        self.prompt_connection(self.profiles[0] if self.profiles else None)

    def prompt_connection(self, profile=None):
        if self.session or not self.connect_button.isEnabled():
            return
        dialog = ConnectionDialog(self.store, profile, self)
        if dialog.exec():
            login = dialog.profile
            if login is not profile:
                login = next((row for row in self.profiles if row.credential_id == login.credential_id), login)
            self.connect(login, dialog.password.text())
        dialog.deleteLater()

    def save_profiles(self, profiles, selected, *credential_changes):
        self.store.save_logins(profiles, *credential_changes)
        self.profiles = profiles
        self.settings.set_profiles(profiles, selected)

    def edit_login(self, previous):
        dialog = ConnectionDialog(self.store, previous, self, editing=True)
        if dialog.exec():
            profile = dialog.profile
            others = [row for row in self.profiles if row is not previous]
            if profile is not previous and any(row.credential_id == profile.credential_id for row in others):
                QMessageBox.warning(self, "编辑登录信息", "此账户和服务器地址已保存。")
            else:
                profiles = [profile if row is previous else row for row in self.profiles]
                changes = [(profile, dialog.password.text())]
                if all(row.credential_id != previous.credential_id for row in profiles):
                    changes.append((previous, ""))
                try:
                    self.save_profiles(profiles, profile, *changes)
                except OSError as error:
                    QMessageBox.warning(self, "保存登录信息失败", str(error))
        dialog.deleteLater()

    def delete_login(self, profile):
        answer = QMessageBox.question(
            self, "删除登录信息", f"删除 {profile.user}@{profile.host} 的已保存登录信息？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        profiles = [row for row in self.profiles if row is not profile]
        changes = [] if any(row.credential_id == profile.credential_id for row in profiles) else [(profile, "")]
        try:
            self.save_profiles(profiles, None, *changes)
        except OSError as error:
            QMessageBox.warning(self, "删除登录信息失败", str(error))

    def connect(self, profile, password):
        self.connect_button.setEnabled(False)
        self.settings.setEnabled(False)
        self.connection.setText("正在连接…")
        self.statusBar().showMessage(f"正在连接 {profile.host}")
        app_hosts = self.store.known_hosts

        def establish():
            session = Session.connect(profile, password, app_hosts)
            if self.closing:
                session.close()
            return session

        def connected(session):
            if self.closing:
                session.close()
                return
            self.session = session
            self.connect_button.setEnabled(True)
            self.connect_button.setText("断开连接")
            self.connection.setText(f"{profile.user}@{profile.host}")
            self.settings.set_connection_available(False)
            self.settings.setEnabled(True)
            self.files.bind(session)
            self.tasks.bind(session)
            self.monitor.bind(session)
            if self.stack.currentWidget() is self.tasks:
                self.tasks.poll()
                self.tasks.load_environments()
            self.statusBar().showMessage("SSH 已连接")
            try:
                entries = [row for row in self.profiles if row is not profile]
                self.save_profiles([profile, *entries], profile, (profile, password))
            except OSError as error:
                self.statusBar().showMessage(f"已连接，但保存配置或凭据失败 · {error}")

        def failed(error):
            if self.closing:
                return
            self.connect_button.setEnabled(True)
            self.settings.setEnabled(True)
            self.connection.setText("未连接")
            if isinstance(error, UnknownHost):
                answer = QMessageBox.question(
                    self, "验证服务器主机密钥",
                    f"首次连接 {error.hostname}\n\n{error.key.get_name()}\n{error.fingerprint}\n\n"
                    "请与管理员提供的指纹核对。确认一致后信任此主机？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer == QMessageBox.StandardButton.Yes:
                    try:
                        self.store.pin(error.hostname, error.key)
                    except OSError as problem:
                        QMessageBox.warning(self, "无法保存主机密钥", str(problem))
                    else:
                        self.connect(profile, password)
                        return
                self.statusBar().showMessage("主机密钥尚未验证")
                return
            if isinstance(error, paramiko.BadHostKeyException):
                detail = "服务器主机密钥与已信任记录不一致。请与管理员核对服务器和密钥。"
            elif isinstance(error, paramiko.AuthenticationException):
                detail = "SSH 身份验证失败，请核对账户和密码。"
            else:
                detail = str(error)
            self.statusBar().showMessage("SSH 连接失败")
            QMessageBox.warning(self, "连接失败", detail)

        self.workers.run(establish, connected, failed)

    def health(self):
        if self.session and not self.session.active:
            self.disconnect("SSH 连接已中断，可以重新连接恢复任务列表和日志")

    def disconnect(self, reason):
        session, self.session = self.session, None
        self.files.bind(None)
        self.tasks.bind(None)
        self.monitor.bind(None)
        self.connection.setText("未连接")
        self.connect_button.setText("连接服务器")
        self.settings.set_connection_available(True)
        self.statusBar().showMessage(reason)
        if session:
            self.workers.run(session.close, lambda _: None, lambda _: None)

    def closeEvent(self, event):
        self.closing = True
        self.disconnect("正在关闭")
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("EasyLabSSH")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("assets") / "easylabssh.ico")))
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(STYLE)
    store = ProfileStore()
    try:
        store.root.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=store.root / "client.log", encoding="utf-8", level=logging.WARNING)
        sys.excepthook = lambda kind, value, trace: logging.error(
            "Unhandled application error", exc_info=(kind, value, trace))
    except OSError:
        pass
    window = MainWindow(store)
    window.show()
    return app.exec()
