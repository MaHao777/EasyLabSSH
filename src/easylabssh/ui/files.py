import json
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDir, QMimeData, Qt, Signal
from PySide6.QtGui import QDrag, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter,
    QStyle, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..files import FileService, TransferCancelled
from ..paths import remote_parent

ROLE = Qt.ItemDataRole.UserRole
MIME = "application/x-easylabssh-paths"


def bytes_label(value):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if value < 1024 or unit == "PiB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024


class FileTree(QTreeWidget):
    dropped = Signal(list, str)

    def __init__(self, remote, drag):
        super().__init__()
        self.remote = remote
        self.setRootIsDecorated(False)
        self.setAlternatingRowColors(True)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if drag else
                              QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(drag)
        self.setAcceptDrops(drag)
        self.setDropIndicatorShown(drag)
        self.setHeaderLabels(["名称", "大小", "修改时间"])
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.setColumnWidth(1, 90)
        self.setColumnWidth(2, 143)

    def entries(self):
        return [item.data(0, ROLE) for item in self.selectedItems()]

    def startDrag(self, supported_actions):
        paths = [entry.path for entry in self.entries() if not entry.link]
        if not paths:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME, json.dumps(paths, ensure_ascii=False).encode())
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    def _accepts(self, event):
        return ((event.mimeData().hasFormat(MIME) and isinstance(event.source(), FileTree)
                 and event.source().remote != self.remote)
                or (self.remote and event.mimeData().hasUrls()))

    def dragEnterEvent(self, event):
        if self.isEnabled() and self._accepts(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        if not self._accepts(event):
            event.ignore()
            return
        mime = event.mimeData()
        if mime.hasFormat(MIME):
            paths = json.loads(bytes(mime.data(MIME)))
        else:
            paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        item = self.itemAt(event.position().toPoint())
        entry = item.data(0, ROLE) if item else None
        destination = entry.path if entry and entry.directory and not entry.link else ""
        if paths:
            self.dropped.emit(paths, destination)
            event.acceptProposedAction()


class Browser(QFrame):
    activated = Signal(object)

    def __init__(self, workers, remote, manage=True, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        self.workers = workers
        self.remote = remote
        self.service = None
        self.current = ""
        self.sequence = 0
        self.pending = False
        self.mutating = False
        self.tree = FileTree(remote, manage)
        self.path = QLineEdit()
        self.path.setPlaceholderText("输入路径后按 Enter")
        self.path.returnPressed.connect(lambda: self.navigate(self.path.text()))
        self.message = QLabel()
        self.message.setObjectName("muted")
        self.message.setWordWrap(True)
        self._hidden_rows = []
        self._attributes_incomplete = False
        self.show_hidden = QCheckBox("显示隐藏文件")
        self.show_hidden.setToolTip("显示具有 Windows 隐藏或系统属性的文件和文件夹")
        self.show_hidden.toggled.connect(self._update_visibility)
        title = QLabel("服务器文件" if remote else "本地文件")
        title.setObjectName("section")
        self.up = QPushButton("上级")
        self.home = QPushButton("起始目录")
        self.refresh = QPushButton("刷新")
        self.drives = QPushButton("盘符")
        self.up.clicked.connect(self.go_up)
        self.home.clicked.connect(lambda: self.navigate(self.initial))
        self.refresh.clicked.connect(lambda: self.navigate(self.current or self.initial))
        self.drives.clicked.connect(self.choose_drive)
        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch()
        for button in (self.drives, self.home, self.refresh):
            header.addWidget(button)
        location = QHBoxLayout()
        location.addWidget(self.up)
        location.addWidget(self.path, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.addLayout(header)
        layout.addLayout(location)
        if manage:
            mkdir, rename, delete = (QPushButton(label) for label in ("新建文件夹", "重命名", "删除"))
            actions = QHBoxLayout()
            for button in (mkdir, rename, delete):
                actions.addWidget(button)
            actions.addStretch()
            layout.addLayout(actions)
            mkdir.clicked.connect(self.mkdir)
            rename.clicked.connect(self.rename)
            delete.clicked.connect(self.delete)
            QShortcut(QKeySequence("F2"), self.tree, self.rename)
            QShortcut(QKeySequence("Delete"), self.tree, self.delete)
        layout.addWidget(self.tree, 1)
        footer = QHBoxLayout()
        footer.addWidget(self.message, 1)
        footer.addWidget(self.show_hidden)
        layout.addLayout(footer)
        self.tree.itemDoubleClicked.connect(self.open_item)

    def bind(self, service, initial=""):
        self.sequence += 1
        self.service = service
        self.initial = initial
        self.current = ""
        self.pending = self.mutating = False
        self._hidden_rows.clear()
        self.tree.clear()
        self.show_hidden.setChecked(False)
        self.path.clear()
        self.setEnabled(service is not None)
        if service:
            self.navigate(initial)
        else:
            self.message.setText("连接服务器后可浏览远程目录。")

    def navigate(self, path):
        if not self.service or self.mutating:
            return
        self.sequence += 1
        ticket = self.sequence
        service = self.service
        self.pending = True
        self.tree.setEnabled(False)
        self.message.setText("正在读取目录…")

        def done(result):
            if ticket != self.sequence:
                return
            self.current, entries = result
            self.path.setText(self.current)
            self._hidden_rows.clear()
            self._attributes_incomplete = any(entry.hidden is None for entry in entries)
            self.tree.clear()
            file_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)
            folder_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
            for entry in entries:
                try:
                    modified = datetime.fromtimestamp(entry.modified).strftime("%Y-%m-%d %H:%M")
                except (ValueError, OSError, OverflowError):
                    modified = "—"
                row = QTreeWidgetItem([entry.name, "—" if entry.directory else bytes_label(entry.size), modified])
                row.setData(0, ROLE, entry)
                row.setToolTip(0, entry.path)
                row.setIcon(0, folder_icon if entry.directory else file_icon)
                self.tree.addTopLevelItem(row)
                if entry.hidden:
                    self._hidden_rows.append(row)
            self.pending = False
            self.tree.setEnabled(True)
            self._update_visibility()

        def failed(error):
            if ticket == self.sequence:
                self.pending = False
                self.tree.setEnabled(True)
                self.message.setText(f"无法读取目录 · {error}")

        self.workers.run(lambda: service.list(self.remote, path), done, failed)

    def _update_visibility(self):
        show = self.show_hidden.isChecked()
        for row in self._hidden_rows:
            if not show:
                row.setSelected(False)
            row.setHidden(not show)
        current = self.tree.currentItem()
        if current is not None and current.isHidden():
            self.tree.selectionModel().clearCurrentIndex()
        if self.pending or self.mutating or not self.current:
            return
        total = self.tree.topLevelItemCount()
        hidden = 0 if show else len(self._hidden_rows)
        message = f"{total - hidden:,} 项" if total else "此文件夹为空。"
        if hidden:
            message += f" · 已隐藏 {hidden:,} 项"
        if self._attributes_incomplete and not show:
            message += " · 部分隐藏属性无法读取"
        self.message.setText(message)

    def go_up(self):
        if self.current:
            path = remote_parent(self.current) if self.remote else str(Path(self.current).parent)
            self.navigate(path)

    def choose_drive(self):
        service = self.service
        if not service:
            return
        if not self.remote:
            self.show_drives([drive.absoluteFilePath() for drive in QDir.drives()])
            return
        self.drives.setEnabled(False)

        def done(result):
            self.drives.setEnabled(True)
            if self.service is not service or not self.isVisible():
                return
            if isinstance(result, Exception):
                self.message.setText(f"无法读取盘符 · {result}")
            else:
                self.show_drives(result)

        self.workers.run(service.remote_drives, done, done)

    def show_drives(self, paths):
        menu = QMenu(self)
        for path in paths:
            action = menu.addAction(path)
            action.triggered.connect(lambda _checked=False, p=path: self.navigate(p))
        if paths:
            menu.exec(self.drives.mapToGlobal(self.drives.rect().bottomLeft()))
        menu.deleteLater()

    def open_item(self, item, _column):
        entry = item.data(0, ROLE)
        if entry.directory:
            self.navigate(entry.path)
        else:
            self.activated.emit(entry)

    def _change(self, function):
        service, current = self.service, self.current
        self.mutating = True
        self.message.setText("正在更新…")

        def finish(error=None):
            if self.service is not service:
                return
            self.mutating = False
            if error is not None:
                QMessageBox.warning(self, "文件操作失败", str(error))
            self.navigate(current)

        self.workers.run(function, lambda _: finish(), finish)

    @property
    def ready(self):
        return bool(self.current and not self.pending and not self.mutating)

    def mkdir(self):
        if not self.ready:
            return
        name, ok = QInputDialog.getText(self, "新建文件夹", "文件夹名称")
        if ok and name:
            service, path = self.service, self.current
            self._change(lambda: service.mkdir(self.remote, path, name))

    def rename(self):
        entries = self.tree.entries()
        if not self.ready or len(entries) != 1:
            return
        entry = entries[0]
        name, ok = QInputDialog.getText(self, "重命名", "新名称", text=entry.name)
        if ok and name and name != entry.name:
            service = self.service
            self._change(lambda: service.rename(self.remote, entry.path, name))

    def delete(self):
        entries = self.tree.entries()
        if not self.ready or not entries:
            return
        target = "服务器" if self.remote else "本地计算机"
        names = "\n".join(entry.name for entry in entries[:5])
        if len(entries) > 5:
            names += f"\n…共 {len(entries)} 项"
        answer = QMessageBox.question(
            self, "永久删除", f"从{target}永久删除以下项目及其子文件？\n\n{names}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            service = self.service
            self._change(lambda: service.delete(self.remote, [entry.path for entry in entries]))


class RemoteScriptDialog(QDialog):
    def __init__(self, workers, service, initial, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择服务器上的 Python 脚本")
        self.resize(690, 455)
        self.browser = Browser(workers, True, manage=False)
        self.browser.activated.connect(self.select)
        buttons = QDialogButtonBox()
        choose = buttons.addButton("选择", QDialogButtonBox.ButtonRole.AcceptRole)
        choose.setEnabled(False)
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(lambda: self.select(self.browser.tree.entries()[0]))
        buttons.rejected.connect(self.reject)
        self.browser.tree.itemSelectionChanged.connect(
            lambda: choose.setEnabled(any(self.valid(entry) for entry in self.browser.tree.entries())))
        layout = QVBoxLayout(self)
        layout.addWidget(self.browser)
        layout.addWidget(buttons)
        self.browser.bind(service, initial)

    @staticmethod
    def valid(entry):
        return not entry.directory and entry.name.lower().endswith((".py", ".pyw"))

    def select(self, entry):
        if self.valid(entry):
            self.selected = entry.path
            self.accept()


class FilesPage(QWidget):
    progress = Signal(object, object, object)

    def __init__(self, workers):
        super().__init__()
        self.workers = workers
        self.local = Browser(workers, False)
        self.remote = Browser(workers, True)
        self.queue = deque()
        self.active = None
        self.cancel_event = threading.Event()
        self.local.bind(FileService(), str(Path.home()))
        self.remote.bind(None)
        self.upload = QPushButton("上传到服务器 →")
        self.download = QPushButton("← 下载到本地")
        self.upload.clicked.connect(lambda: self.copy_selected(True))
        self.download.clicked.connect(lambda: self.copy_selected(False))
        self.local.tree.dropped.connect(lambda paths, target: self.enqueue(False, paths, target))
        self.remote.tree.dropped.connect(lambda paths, target: self.enqueue(True, paths, target))
        self.transfer_table = QTreeWidget()
        self.transfer_table.setRootIsDecorated(False)
        self.transfer_table.setHeaderLabels(["方向", "文件 / 文件夹", "状态", "进度"])
        self.transfer_table.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.transfer_table.header().setStretchLastSection(True)
        self.transfer_table.setColumnWidth(0, 80)
        self.transfer_table.setColumnWidth(2, 115)
        self.transfer_table.setMinimumHeight(100)
        self.progress.connect(self.report)
        cancel, clear = QPushButton("取消所选"), QPushButton("清除记录")
        cancel.clicked.connect(self.cancel_selected)
        clear.clicked.connect(self.clear_finished)
        self.feedback = QLabel("选择文件后点击上传或下载，也可以拖到另一栏。")
        self.feedback.setObjectName("muted")
        self.feedback.setWordWrap(True)
        title = QLabel("传输队列")
        title.setObjectName("section")
        actions = QHBoxLayout()
        actions.addWidget(title)
        actions.addStretch()
        actions.addWidget(cancel)
        actions.addWidget(clear)
        queue_panel = QFrame()
        queue_panel.setObjectName("panel")
        queue_layout = QVBoxLayout(queue_panel)
        queue_layout.setContentsMargins(12, 10, 12, 10)
        queue_layout.addLayout(actions)
        queue_layout.addWidget(self.transfer_table)
        browsers = QSplitter(Qt.Orientation.Horizontal)
        browsers.addWidget(self.local)
        browsers.addWidget(self.remote)
        browsers.setChildrenCollapsible(False)
        browsers.setSizes([500, 500])
        buttons = QHBoxLayout()
        buttons.addWidget(self.feedback, 1)
        buttons.addWidget(self.download)
        buttons.addWidget(self.upload)
        upper = QWidget()
        upper_layout = QVBoxLayout(upper)
        upper_layout.setContentsMargins(0, 0, 0, 0)
        upper_layout.addWidget(browsers, 1)
        upper_layout.addLayout(buttons)
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(upper)
        split.addWidget(queue_panel)
        split.setSizes([440, 150])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(split)
        self.bind(None)

    def bind(self, session):
        self.cancel_event.set()
        while self.queue:
            self.queue.popleft()[0].setText(2, "已取消")
        self.remote.bind(FileService(session) if session else None, session.profile.workdir if session else "")
        if session:
            self.local.bind(FileService(), session.profile.local_dir or str(Path.home()))
        self.upload.setEnabled(bool(session))
        self.download.setEnabled(bool(session))

    def copy_selected(self, upload):
        src = self.local if upload else self.remote
        self.enqueue(upload, [entry.path for entry in src.tree.entries()] if src.ready else [], "")

    def enqueue(self, upload, paths, destination):
        target = self.remote if upload else self.local
        service = self.remote.service
        if not paths or not target.ready or not service:
            self.feedback.setText("请先连接服务器并选择源文件与目标目录。")
            return
        destination = destination or target.current
        self.feedback.setText(f"已加入 {len(paths)} 项，目标目录 {destination}")
        for source in paths:
            row = QTreeWidgetItem(["上传" if upload else "下载", Path(source).name, "排队", ""])
            row.setToolTip(1, source)
            self.transfer_table.addTopLevelItem(row)
            self.queue.append((row, service, upload, source, destination))
        self.next_transfer()

    def next_transfer(self):
        if self.active is not None or not self.queue:
            return
        row, service, upload, source, destination = self.queue.popleft()
        self.active = row
        cancelled = self.cancel_event = threading.Event()
        row.setText(2, "扫描目录")
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(True)
        self.transfer_table.setItemWidget(row, 3, bar)

        def transfer():
            last = 0.0

            def progress(done, total):
                nonlocal last
                now = time.monotonic()
                if now - last >= 0.1 or done >= total:
                    self.progress.emit(row, done, total)
                    last = now

            return service.transfer(upload, source, destination, progress, cancelled.is_set)

        def finished(result, error=None):
            self.transfer_table.removeItemWidget(row, 3)
            if error is None:
                row.setText(2, "已完成")
                row.setText(3, result)
                target = self.remote if upload else self.local
                if target.current == destination and target.ready:
                    target.navigate(destination)
            else:
                row.setText(2, "已取消" if isinstance(error, TransferCancelled) else "失败")
                row.setText(3, str(error))
                row.setToolTip(3, str(error))
            self.active = None
            self.next_transfer()

        self.workers.run(transfer, finished, lambda error: finished(None, error))

    def report(self, row, done, total):
        if row is self.active:
            bar = self.transfer_table.itemWidget(row, 3)
            if bar is not None:
                row.setText(2, "传输中")
                bar.setRange(0, 100)
                bar.setValue(min(100, int(done * 100 / total)) if total else 100)
                bar.setFormat(f"{bytes_label(done)} / {bytes_label(total)}")

    def cancel_selected(self):
        selected = self.transfer_table.currentItem()
        if selected is self.active:
            self.cancel_event.set()
        else:
            for item in tuple(self.queue):
                if item[0] is selected:
                    self.queue.remove(item)
                    selected.setText(2, "已取消")
                    break

    def clear_finished(self):
        for i in reversed(range(self.transfer_table.topLevelItemCount())):
            row = self.transfer_table.topLevelItem(i)
            if row.text(2) in ("已完成", "已取消", "失败"):
                self.transfer_table.takeTopLevelItem(i)
