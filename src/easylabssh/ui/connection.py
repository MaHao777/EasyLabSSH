from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox,
    QVBoxLayout,
)

from ..storage import Profile


class ConnectionDialog(QDialog):
    def __init__(self, store, profile=None, parent=None, *, editing=False):
        super().__init__(parent)
        self.setWindowTitle("编辑登录信息" if editing else "连接服务器")
        self.resize(430, 0)
        self.original = profile
        self.profile = None
        self.user = QLineEdit(profile.user if profile else "")
        self.host = QLineEdit(profile.host if profile else "")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.user.setPlaceholderText("输入 SSH 登录账户")
        self.host.setPlaceholderText("输入 IP 地址或主机名")
        self.password.setPlaceholderText("输入 SSH 登录密码")
        self.notice = QLabel()
        self.notice.setObjectName("muted")
        self.notice.setWordWrap(True)
        self.notice.hide()
        if profile:
            try:
                self.password.setText(store.password(profile))
            except (OSError, UnicodeError):
                self.notice.setText("无法读取已保存的密码，请重新输入。")
                self.notice.show()
        self.cached_password = bool(self.password.text())
        self.password.textEdited.connect(self.mark_password_edited)
        self.user.textChanged.connect(self.clear_cached_password)
        self.host.textChanged.connect(self.clear_cached_password)

        fields = QFormLayout()
        fields.addRow("账户", self.user)
        fields.addRow("服务器地址", self.host)
        fields.addRow("密码", self.password)
        buttons = QDialogButtonBox()
        submit = buttons.addButton("保存" if editing else "连接", QDialogButtonBox.ButtonRole.AcceptRole)
        submit.setObjectName("primary")
        submit.setDefault(True)
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.commit)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addLayout(fields)
        layout.addWidget(self.notice)
        layout.addWidget(buttons)
        if profile and not self.cached_password:
            self.password.setFocus()
        else:
            self.user.setFocus()

    def mark_password_edited(self):
        self.cached_password = False

    def clear_cached_password(self):
        if self.cached_password and self.profile_changed():
            self.password.clear()
            self.cached_password = False

    def profile_changed(self):
        return (self.original is None
                or self.user.text().strip() != self.original.user
                or self.host.text().strip().lower() != self.original.host.lower())

    def commit(self):
        user, host = self.user.text().strip(), self.host.text().strip()
        if not user or not host or any(c.isspace() for c in host) or not self.password.text():
            QMessageBox.warning(self, self.windowTitle(), "请填写账户、有效的服务器地址和密码。")
            return
        if self.profile_changed():
            self.profile = Profile(name=f"{user}@{host}", host=host, user=user)
        else:
            self.profile = self.original
        self.accept()
