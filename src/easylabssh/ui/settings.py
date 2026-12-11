from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHeaderView, QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from .icons import BUTTON_ICON_SIZE, button_icon


class SettingsPage(QWidget):
    theme_changed = Signal(str)
    new_login = Signal()
    connect_login = Signal(object)
    edit_login = Signal(object)
    delete_login = Signal(object)

    def __init__(self, theme="light"):
        super().__init__()
        appearance = QFrame()
        appearance.setObjectName("panel")
        appearance_row = QHBoxLayout(appearance)
        appearance_row.setContentsMargins(20, 18, 20, 18)
        labels = QVBoxLayout()
        title = QLabel("主题颜色")
        title.setObjectName("section")
        note = QLabel("切换后立即生效，下次打开时沿用。")
        note.setObjectName("muted")
        labels.addWidget(title)
        labels.addWidget(note)
        appearance_row.addLayout(labels, 1)
        self.light = QPushButton("明色")
        self.dark = QPushButton("暗色")
        choices = QButtonGroup(self)
        for name, button in (("light", self.light), ("dark", self.dark)):
            button.setObjectName("themeChoice")
            button.setIconSize(BUTTON_ICON_SIZE)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            choices.addButton(button)
            button.setChecked(name == theme)
            appearance_row.addWidget(button)
        choices.buttonToggled.connect(self.select_theme)

        self.connection_available = True
        self.entries = QTreeWidget()
        self.entries.setHeaderLabels(["账户", "服务器地址"])
        self.entries.setRootIsDecorated(False)
        self.entries.setAlternatingRowColors(True)
        self.entries.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.entries.currentItemChanged.connect(self.update_actions)

        self.add = QPushButton("新建登录")
        self.add.setObjectName("primary")
        self.connect_button = QPushButton("连接")
        self.edit = QPushButton("编辑")
        self.remove = QPushButton("删除")
        self.remove.setObjectName("danger")
        self.add.clicked.connect(self.new_login.emit)
        self.connect_button.clicked.connect(lambda: self.connect_login.emit(self.selected()))
        self.edit.clicked.connect(lambda: self.edit_login.emit(self.selected()))
        self.remove.clicked.connect(lambda: self.delete_login.emit(self.selected()))
        self.entries.itemDoubleClicked.connect(self.open_login)
        logins = QFrame()
        logins.setObjectName("panel")
        login_layout = QVBoxLayout(logins)
        login_layout.setContentsMargins(20, 16, 20, 20)
        login_layout.setSpacing(14)
        actions = QHBoxLayout()
        heading = QLabel("已保存的登录")
        heading.setObjectName("section")
        actions.addWidget(heading)
        actions.addStretch()
        for button in (self.add, self.connect_button, self.edit, self.remove):
            actions.addWidget(button)

        self.empty = QLabel("暂无登录记录\n\n点击「新建登录」，成功连接后会自动保存账户和服务器地址。")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(appearance)
        layout.addWidget(logins, 1)
        login_layout.addLayout(actions)
        login_layout.addWidget(self.entries, 1)
        login_layout.addWidget(self.empty, 1)

    def select_theme(self, button, checked):
        if checked:
            self.theme_changed.emit("light" if button is self.light else "dark")

    def update_icons(self, colors):
        self.light.setIcon(button_icon("sun", colors))
        self.dark.setIcon(button_icon("moon", colors))

    def selected(self):
        row = self.entries.currentItem()
        return row.data(0, Qt.ItemDataRole.UserRole) if row else None

    def set_profiles(self, profiles, selected=None):
        self.entries.clear()
        for profile in profiles:
            row = QTreeWidgetItem(self.entries, [profile.user, profile.host])
            row.setData(0, Qt.ItemDataRole.UserRole, profile)
            if profile is selected:
                self.entries.setCurrentItem(row)
        if profiles and self.entries.currentItem() is None:
            self.entries.setCurrentItem(self.entries.topLevelItem(0))
        self.entries.setVisible(bool(profiles))
        self.empty.setVisible(not profiles)
        self.update_actions()

    def set_connection_available(self, available):
        self.connection_available = available
        self.update_actions()

    def update_actions(self):
        has_selection = self.entries.currentItem() is not None
        self.add.setEnabled(self.connection_available)
        self.connect_button.setEnabled(self.connection_available and has_selection)
        self.edit.setEnabled(has_selection)
        self.remove.setEnabled(has_selection)

    def open_login(self, item):
        if self.connect_button.isEnabled():
            self.connect_login.emit(item.data(0, Qt.ItemDataRole.UserRole))
