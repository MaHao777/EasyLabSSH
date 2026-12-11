from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from .terminal import TerminalPanel


class TerminalWorkspace(QWidget):
    """Keep terminal sessions alive while moving their tabs between two panes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = None
        self.next_number = 1

        self.new_button = QPushButton("新建终端")
        self.new_button.clicked.connect(self.new_terminal)
        self.split_button = QPushButton("左右分屏")
        self.split_button.clicked.connect(self.toggle_split)
        toolbar = QHBoxLayout()
        toolbar.addWidget(self.new_button)
        toolbar.addWidget(self.split_button)
        toolbar.addStretch()

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.left = self.make_pane()
        self.right = self.make_pane()
        self.right.hide()
        self.active_pane = self.left
        keys = QLabel("Ctrl+Shift+C 复制 · Ctrl+Shift+V 粘贴 · Ctrl+C 中断")
        keys.setObjectName("muted")
        keys.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(toolbar)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(keys)
        QApplication.instance().focusChanged.connect(self.focus_changed)
        self.add_terminal(self.left)
        self.update_controls()

    def make_pane(self):
        pane = QTabWidget()
        pane.setObjectName("terminalTabs")
        pane.setTabsClosable(True)
        pane.tabBar().setExpanding(False)
        pane.tabBar().setDrawBase(False)
        pane.tabBarClicked.connect(lambda index: self.focus_tab(pane, index))
        pane.tabCloseRequested.connect(lambda index: self.close_terminal(pane, index))
        self.splitter.addWidget(pane)
        self.splitter.setStretchFactor(self.splitter.indexOf(pane), 1)
        return pane

    def current_terminal(self):
        return self.active_pane.currentWidget()

    def add_terminal(self, pane):
        panel = TerminalPanel()
        panel.bind(self.session)
        pane.setCurrentIndex(pane.addTab(panel, f"终端 {self.next_number}"))
        self.next_number += 1
        return panel

    def new_terminal(self):
        if self.session:
            panel = self.add_terminal(self.active_pane)
            panel.focus_terminal()
            panel.open_terminal()

    def focus_changed(self, previous, current):
        if current is not None:
            for pane in (self.left, self.right):
                if pane is current or pane.isAncestorOf(current):
                    if pane is not self.active_pane:
                        self.active_pane = pane
                        self.update_controls()
                    return

    def focus_tab(self, pane, index):
        if index >= 0:
            pane.setCurrentIndex(index)
            self.active_pane = pane
            self.update_controls()
            pane.currentWidget().focus_terminal()

    def update_controls(self):
        self.new_button.setEnabled(self.session is not None)
        self.split_button.setEnabled(self.session is not None)
        self.split_button.setText("合并分屏" if self.right.count() else "左右分屏")
        for pane in (self.left, self.right):
            bar = pane.tabBar()
            active = pane is self.active_pane
            if bar.property("activePane") != active:
                bar.setProperty("activePane", active)
                bar.style().unpolish(bar)
                bar.style().polish(bar)
                bar.update()

    def move_terminal(self, source, index, destination):
        panel = source.widget(index)
        label = source.tabText(index)
        source.removeTab(index)
        destination.addTab(panel, label)
        return panel

    def toggle_split(self):
        if not self.session:
            return
        if self.right.count():
            self.merge_panes()
            return

        self.right.show()
        if self.left.count() > 1:
            neighbor = (self.left.currentIndex() + 1) % self.left.count()
            panel = self.move_terminal(self.left, neighbor, self.right)
        else:
            panel = self.add_terminal(self.right)
            panel.open_terminal()
        self.splitter.setSizes([1, 1])
        self.focus_tab(self.right, self.right.indexOf(panel))

    def merge_panes(self):
        selected = self.current_terminal() or self.left.currentWidget() or self.right.currentWidget()
        while self.right.count():
            self.move_terminal(self.right, 0, self.left)
        self.right.hide()
        self.focus_tab(self.left, self.left.indexOf(selected))

    def discard_terminal(self, pane, index):
        panel = pane.widget(index)
        panel.bind(None)
        pane.removeTab(index)
        panel.deleteLater()

    def close_terminal(self, pane, index):
        if pane.widget(index) is None:
            return
        self.discard_terminal(pane, index)
        if not (self.left.count() or self.right.count()):
            self.next_number = 1
            self.right.hide()
            self.add_terminal(self.left)
            self.focus_tab(self.left, 0)
        elif not pane.count():
            self.merge_panes()
        elif pane is self.active_pane:
            self.focus_tab(pane, pane.currentIndex())

    def bind(self, session):
        self.session = session
        first = self.left.widget(0)
        for pane in (self.left, self.right):
            for index in range(pane.count() - 1, -1, -1):
                if pane.widget(index) is not first:
                    self.discard_terminal(pane, index)
        self.right.hide()
        self.active_pane = self.left
        self.next_number = 2
        self.left.setTabText(0, "终端 1")
        first.bind(session)
        self.update_controls()
