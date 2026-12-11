import logging
import sys
from pathlib import Path

import paramiko
from PySide6.QtCore import Qt, QTimer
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
from .ui.guide import GuidePage
from .ui.icons import ASSETS, BUTTON_ICON_SIZE, button_icon, render_svg
from .ui.monitor import MonitorPage
from .ui.settings import SettingsPage
from .ui.tasks import TasksPage
from .ui.terminal import TerminalPanel
from .ui.theme import apply_theme, current_colors
from .ui.workers import Workers


class MainWindow(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.setWindowTitle("EasyLabSSH")
        self.resize(1270, 795)
        self.setMinimumSize(970, 670)
        self.store = store
        theme = store.load_theme()
        apply_theme(theme)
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
        self.guide = GuidePage()
        self.monitor.guide_button.clicked.connect(lambda: self.show_page(self.stack.indexOf(self.guide)))
        self.settings = SettingsPage(theme)
        self.settings.theme_changed.connect(self.change_theme)
        self.settings.set_profiles(self.profiles)
        self.settings.new_login.connect(self.prompt_connection)
        self.settings.connect_login.connect(self.prompt_connection)
        self.settings.edit_login.connect(self.edit_login)
        self.settings.delete_login.connect(self.delete_login)
        self.stack = QStackedWidget()
        self.pages = (
            ("服务器状态", "查看硬件资源用量和当前的 SSH 连接。", self.monitor, "status"),
            ("文件管理", "浏览本地和远程目录，在两栏之间传输文件。", self.files, "files"),
            ("任务管理", "启动可断线运行的后台任务，或打开远程 PowerShell。", self.tasks, "tasks"),
            ("设置", "调整界面外观，管理当前 Windows 用户的 SSH 登录信息。", self.settings, "settings"),
            ("使用说明", "从首次连接到运行任务，了解 EasyLabSSH 的常用操作。", self.guide, "guide"),
        )
        self.heading = QLabel()
        self.heading.setObjectName("heading")
        self.description = QLabel()
        self.description.setObjectName("muted")
        self.description.setWordWrap(True)
        self.connection = QLabel("未连接")
        self.connection.setTextFormat(Qt.TextFormat.PlainText)
        self.connection.setObjectName("connection")
        self.connection_dot = QFrame()
        self.connection_dot.setObjectName("connectionDot")
        self.connection_dot.setFixedSize(8, 8)
        self.connect_button = QPushButton("连接服务器")
        self.connect_button.setMinimumSize(108, 36)
        self.connect_button.setObjectName("primary")
        self.connect_button.clicked.connect(self.toggle_connection)
        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.addWidget(self.heading)
        titles.addWidget(self.description)
        top.addLayout(titles, 1)
        top.addWidget(self.connection_dot)
        top.addWidget(self.connection)
        top.addWidget(self.connect_button)
        surface = QWidget()
        surface.setObjectName("surface")
        content = QVBoxLayout(surface)
        content.setContentsMargins(22, 18, 22, 14)
        content.setSpacing(16)
        content.addLayout(top)
        content.addWidget(self.stack, 1)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(184)
        menu = QVBoxLayout(sidebar)
        menu.setContentsMargins(12, 22, 12, 14)
        menu.setSpacing(5)
        logo = QHBoxLayout()
        logo.setContentsMargins(5, 0, 0, 0)
        logo.setSpacing(8)
        mark = QLabel()
        mark.setObjectName("brandMark")
        mark.setPixmap(render_svg((ASSETS / "easylabssh.svg").read_bytes(), 34, 34))
        brand = QLabel("EasyLabSSH")
        brand.setObjectName("brand")
        logo.addWidget(mark)
        logo.addWidget(brand, 1)
        menu.addLayout(logo)
        menu.addSpacing(24)
        self.navigation = QButtonGroup(self)
        for i, (label, _, page, _) in enumerate(self.pages):
            if page is self.guide:
                menu.addStretch()
            self.stack.addWidget(page)
            button = QPushButton(label)
            button.setObjectName("nav")
            button.setIconSize(BUTTON_ICON_SIZE)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            self.navigation.addButton(button, i)
            menu.addWidget(button)
        self.navigation.idClicked.connect(self.show_page)
        self.update_icons()
        menu.addSpacing(5)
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
        self.show_page(self.stack.indexOf(self.monitor))
        self.statusBar().showMessage("已就绪")
        timer = QTimer(self)
        timer.timeout.connect(self.health)
        timer.start(2000)

    def show_page(self, index):
        title, description, _, _ = self.pages[index]
        self.navigation.button(index).setChecked(True)
        self.heading.setText(title)
        self.description.setText(description)
        self.stack.setCurrentIndex(index)

    def update_icons(self):
        colors = current_colors()
        for i, (_, _, _, icon) in enumerate(self.pages):
            self.navigation.button(i).setIcon(button_icon(icon, colors))
        self.settings.update_icons(colors)
        self.tasks.terminal.update_icons(colors)
        self.monitor.update_artwork(colors)

    def change_theme(self, name):
        apply_theme(name)
        self.update_icons()
        for panel in self.tasks.terminal.findChildren(TerminalPanel):
            panel.update_theme()
        try:
            self.store.save_theme(name)
        except OSError as error:
            self.statusBar().showMessage(f"本次已切换主题，但无法保存偏好 · {error}")

    def set_connection_status(self, text):
        self.connection.setToolTip(text)
        self.connection.setText(self.connection.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 260))
        self.connection_dot.setProperty("online", self.session is not None)
        self.connection_dot.style().polish(self.connection_dot)
        self.connection_dot.update()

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
        self.set_connection_status("正在连接…")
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
            self.set_connection_status(f"{profile.user}@{profile.host}")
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
            self.set_connection_status("未连接")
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
        self.set_connection_status("未连接")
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
