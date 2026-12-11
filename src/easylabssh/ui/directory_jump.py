import ntpath

from PySide6.QtCore import QDir, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QStyle,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..paths import windows_path


ROLE = Qt.ItemDataRole.UserRole
HINT = "悬停盘符预览，点箭头展开子目录，单击名称打开"


class DirectoryJump(QFrame):
    chosen = Signal(str)

    def __init__(self, button, workers, remote):
        super().__init__(button, Qt.WindowType.Popup)
        self.setObjectName("directoryJump")
        self.button = button
        self.workers = workers
        self.remote = remote
        self.recent = []
        # A different drive or a closed popup invalidates all its tree items.
        self.generation = 0
        self.folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self.places = QListWidget()
        self.places.setFixedWidth(112)
        self.places.setMouseTracking(True)
        self.places.setAccessibleName("最近访问和盘符")
        self.hover = QTimer(self, singleShot=True, interval=55)
        self.hover.timeout.connect(self._hover_place)
        self.places.itemEntered.connect(lambda _: self.hover.start())
        self.places.currentItemChanged.connect(self._preview)
        self.places.itemClicked.connect(self._choose)
        self.places.itemActivated.connect(self._choose)

        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(lambda: self._choose(self.folders.currentItem()))
        self.folders = QTreeWidget()
        self.folders.setHeaderHidden(True)
        self.folders.setUniformRowHeights(True)
        self.folders.setExpandsOnDoubleClick(False)
        self.folders.setIndentation(19)
        self.folders.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.folders.itemExpanded.connect(self._expand)
        self.folders.itemClicked.connect(self._choose)
        self.folders.itemActivated.connect(self._choose)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)

        right = QVBoxLayout()
        right.addWidget(self.search)
        right.addWidget(self.folders, 1)
        columns = QHBoxLayout()
        columns.addWidget(self.places)
        columns.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.addLayout(columns, 1)
        layout.addWidget(self.status)
        QShortcut(QKeySequence("Esc"), self, self.hide)
        down = QShortcut(QKeySequence("Down"), self.search, self.folders.setFocus)
        down.setContext(Qt.ShortcutContext.WidgetShortcut)

    def _display(self, path):
        if self.remote:
            try:
                return windows_path(path)
            except ValueError:
                pass  # Some SFTP servers expose a home without a drive letter.
        return path

    def reset(self):
        self.hide()
        self.recent.clear()

    def remember(self, path):
        name = self._display(path)
        if ntpath.dirname(name) == name:
            return
        self.recent = [path] + [p for p in self.recent if p.casefold() != path.casefold()][:11]

    def _position(self):
        self.resize(430, 340)
        anchor = self.button.mapToGlobal(self.button.rect().bottomLeft())
        screen = self.button.screen().availableGeometry()
        x = max(screen.left(), min(anchor.x(), screen.right() - self.width() + 1))
        y = anchor.y() + 5
        if y + self.height() > screen.bottom():
            y = max(screen.top(), anchor.y() - self.button.height() - self.height() - 4)
        self.move(x, y)

    def open_for(self, service, current, show_hidden):
        self.service = service
        self.current = current
        self.show_hidden = show_hidden
        self.places.clear()
        self.folders.clear()
        self.search.clear()
        self.search.setPlaceholderText("筛选文件夹")
        self.status.setText("正在读取盘符…")
        self._position()
        self.show()
        self.search.setFocus()
        if any(p != current for p in self.recent):
            self._add_place("最近访问", "", QStyle.StandardPixmap.SP_FileDialogDetailedView)
            self.places.setCurrentRow(0)
        generation = self.generation

        def loaded(paths):
            if generation != self.generation:
                return
            drive = ntpath.splitdrive(self._display(current))[0].casefold()
            selected = 0
            for path in paths:
                if drive and path.casefold().startswith(drive):
                    selected = self.places.count()
                self._add_place(path, path, QStyle.StandardPixmap.SP_DriveHDIcon)
            if not self.places.count():
                self.status.setText("没有可用盘符。")
            elif self.places.currentRow() < 0:
                self.places.setCurrentRow(selected)

        def failed(error):
            if generation == self.generation:
                self.status.setText(f"无法读取盘符 · {error}")

        def drives():
            if generation != self.generation:
                return
            if self.remote:
                return service.remote_drives()
            return [QDir.toNativeSeparators(d.absoluteFilePath()) for d in QDir.drives()]

        self.workers.run(drives, loaded, failed)

    def hideEvent(self, event):
        self.hover.stop()
        self.generation += 1
        self.service = None
        super().hideEvent(event)

    def _add_place(self, label, path, icon):
        item = QListWidgetItem(self.style().standardIcon(icon), label)
        item.setData(ROLE, path)
        self.places.addItem(item)

    def _hover_place(self):
        place = self.places.itemAt(self.places.viewport().mapFromGlobal(QCursor.pos()))
        if place:
            self.places.setCurrentItem(place)

    def _choose(self, item):
        if not self.isVisible() or not item:
            return
        path = item.data(0, ROLE) if isinstance(item, QTreeWidgetItem) else item.data(ROLE)
        if path:
            self.hide()
            self.chosen.emit(path)

    def _preview(self, item):
        if item is None:
            return
        self.generation += 1
        self.folders.clear()
        path = item.data(ROLE)
        self.folders.setRootIsDecorated(bool(path))
        if path:
            self.search.setPlaceholderText(f"筛选 {path} 下的文件夹")
            self._load(path)
        else:
            self.search.setPlaceholderText("筛选最近访问的路径")
            for recent in self.recent:
                if recent != self.current:
                    self._add_folder(self.folders, self._display(recent), recent, False)
            self._filter()

    def _add_folder(self, parent, name, path, expandable):
        item = QTreeWidgetItem(parent, [name])
        item.setData(0, ROLE, path)
        item.setIcon(0, self.folder_icon)
        item.setToolTip(0, self._display(path))
        if expandable:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)

    def _expand(self, item):
        if not item.childCount():
            self._load(item.data(0, ROLE), item)

    def _load(self, path, parent=None):
        generation = self.generation
        service, remote = self.service, self.remote
        if parent:
            pending = QTreeWidgetItem(parent, ["正在读取…"])
            pending.setDisabled(True)
        else:
            self.status.setText("正在读取文件夹…")

        def done(result):
            if generation != self.generation:
                return
            if parent:
                parent.removeChild(pending)
                parent.setChildIndicatorPolicy(
                    QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
            for entry in result[1]:
                if entry.directory and (self.show_hidden or not entry.hidden):
                    self._add_folder(parent or self.folders, entry.name, entry.path, True)
            if not parent:
                if self.folders.topLevelItemCount():
                    self._filter()
                else:
                    self.status.setText("没有可显示的文件夹。")

        def failed(error):
            if generation != self.generation:
                return
            if parent:
                pending.setText(0, f"无法读取 · {error}")
            else:
                self.status.setText(f"无法读取文件夹 · {error}")

        def read():
            # A rapid drive change can invalidate a job before a worker starts.
            if generation == self.generation:
                return service.list(remote, path, folders_only=True)

        self.workers.run(read, done, failed)

    def _filter(self):
        if not self.folders.topLevelItemCount():
            return  # Retain the loading, error or empty state as the user types.
        query = self.search.text().strip().casefold()
        first = None
        for i in range(self.folders.topLevelItemCount()):
            item = self.folders.topLevelItem(i)
            item.setHidden(query not in item.text(0).casefold())
            if not item.isHidden() and first is None:
                first = item
        self.folders.setCurrentItem(first)
        self.status.setText(HINT if first else "没有匹配的文件夹。")
