from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHeaderView, QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)


class SettingsPage(QWidget):
    new_login = Signal()
    connect_login = Signal(object)
    edit_login = Signal(object)
    delete_login = Signal(object)

    def __init__(self):
        super().__init__()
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
        actions = QHBoxLayout()
        for button in (self.add, self.connect_button, self.edit, self.remove):
            actions.addWidget(button)
        actions.addStretch()

        self.empty = QLabel("暂无已保存的登录")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(actions)
        layout.addWidget(self.entries, 1)
        layout.addWidget(self.empty, 1)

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
