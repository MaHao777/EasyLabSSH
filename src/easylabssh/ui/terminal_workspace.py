from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from .icons import glyph
from .terminal import TerminalPanel
from .theme import current_colors


class TerminalPane(QTabWidget):
    """Fit the current session's controls beside its tabs when there is room."""

    def __init__(self):
        super().__init__()
        self.pinned = None
        self.setObjectName("terminalTabs")
        # Allow the splitter to shrink past the width of the single-line header.
        self.setMinimumWidth(280)
        self.setTabsClosable(True)
        self.tabBar().setExpanding(False)
        self.tabBar().setDrawBase(False)
        self.currentChanged.connect(self.arrange_header)

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self.arrange_header()
        return result

    def arrange_header(self):
        panel = self.currentWidget()
        if panel:
            text_width = panel.status.fontMetrics().horizontalAdvance(panel.status.text())
            button_width = max(panel.open_button.minimumWidth(), panel.open_button.sizeHint().width())
            controls = text_width + panel.header.layout().spacing() + button_width
            # Leave space for at least one tab and the scroll buttons.
            if controls + self.tabBar().minimumSizeHint().width() + 16 > self.width():
                panel = None
        if self.pinned is panel:
            return
        if self.pinned:
            previous = self.pinned
            self.setCornerWidget(None)
            previous.status.setWordWrap(True)
            previous.header.layout().setContentsMargins(0, 0, 0, 0)
            previous.layout().insertWidget(0, previous.header)
            previous.header.show()
        self.pinned = panel
        if panel:
            panel.status.setWordWrap(False)
            panel.header.layout().setContentsMargins(12, 0, 0, 0)
            self.setCornerWidget(panel.header)
            panel.header.show()


class TerminalWorkspace(QWidget):
    """Keep terminal sessions alive while moving their tabs between two panes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = None
        self.next_number = 1

        self.new_button = QPushButton("新建终端")
        self.new_button.setObjectName("newTerminal")
        self.new_button.clicked.connect(self.new_terminal)
        self.split_button = QPushButton("左右分屏")
        self.split_button.clicked.connect(self.toggle_split)
        self.toolbar = QWidget(self)
        toolbar = QHBoxLayout(self.toolbar)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        for button in (self.new_button, self.split_button):
            button.setIconSize(QSize(21, 16))
            toolbar.addWidget(button)
        self.update_icons(current_colors())

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("terminalFrame")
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
        layout.addWidget(self.toolbar, 0, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(keys)
        QApplication.instance().focusChanged.connect(self.focus_changed)
        self.add_terminal(self.left)
        self.update_controls()

    def update_icons(self, colors):
        self.new_button.setIcon(QIcon(glyph("add", colors["accent"], 16, padded=True)))
        self.split_button.setIcon(QIcon(glyph("split", colors["secondary"], 16, padded=True)))

    def make_pane(self):
        pane = TerminalPane()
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
        self.splitter.setSizes([self.splitter.width()] * 2)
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
