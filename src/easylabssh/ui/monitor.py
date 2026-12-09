from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..monitor import MonitorService
from .files import bytes_label


class Metric(QFrame):
    def __init__(self, title, progress=True):
        super().__init__()
        self.setObjectName("panel")
        name = QLabel(title)
        name.setObjectName("section")
        self.value = QLabel("—")
        self.value.setObjectName("metric")
        self.detail = QLabel()
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        self.progress = QProgressBar() if progress else None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addWidget(name)
        layout.addWidget(self.value)
        if self.progress:
            self.progress.setRange(0, 100)
            self.progress.setTextVisible(False)
            layout.addWidget(self.progress)
        layout.addWidget(self.detail)
        layout.addStretch()

    def update_value(self, value="—", detail="", percent=0):
        self.value.setText(value)
        self.detail.setText(detail)
        if self.progress:
            self.progress.setValue(max(0, min(100, round(percent))))


def table_panel(title, headings):
    panel = QFrame()
    panel.setObjectName("panel")
    heading = QLabel(title)
    heading.setObjectName("section")
    table = QTreeWidget()
    table.setRootIsDecorated(False)
    table.setAlternatingRowColors(True)
    table.setHeaderLabels(headings)
    table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(14, 14, 14, 14)
    layout.addWidget(heading)
    layout.addWidget(table)
    return panel, table


class MonitorPage(QWidget):
    def __init__(self, workers):
        super().__init__()
        self.workers = workers
        self.service = None
        self.busy = False
        self.notice = QLabel()
        self.notice.setObjectName("muted")
        self.notice.setWordWrap(True)
        self.refresh = QPushButton("立即刷新")
        self.refresh.clicked.connect(self.poll)
        header = QHBoxLayout()
        header.addWidget(self.notice, 1)
        header.addWidget(self.refresh)
        self.cpu = Metric("处理器")
        self.memory = Metric("内存")
        self.devices = Metric("SSH 在线设备", progress=False)
        cards = QGridLayout()
        cards.setSpacing(12)
        for i, card in enumerate((self.cpu, self.memory, self.devices)):
            cards.addWidget(card, 0, i)
            cards.setColumnStretch(i, 1)
        disks, self.disk_table = table_panel("磁盘", ["盘符 / 卷标", "已用", "可用", "容量"])
        gpu, self.gpu_table = table_panel("GPU", ["设备", "利用率", "显存", "温度"])
        for i, width in enumerate((112, 185, 106), start=1):
            self.gpu_table.setColumnWidth(i, width)
        for i in range(1, 4):
            self.disk_table.setColumnWidth(i, 125)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addLayout(header)
        layout.addLayout(cards)
        layout.addWidget(gpu, 1)
        layout.addWidget(disks, 1)
        timer = QTimer(self)
        timer.timeout.connect(lambda: self.poll() if self.isVisible() else None)
        timer.start(5000)
        self.bind(None)

    def bind(self, session):
        self.service = MonitorService(session) if session else None
        self.busy = False
        self.notice.setText("正在等待服务器数据。" if session else "连接服务器后可查看资源和 SSH 连接。")
        self.refresh.setEnabled(bool(self.service))
        for card in (self.cpu, self.memory, self.devices):
            card.update_value()
        self.disk_table.clear()
        self.gpu_table.clear()
        if self.isVisible() and session:
            self.poll()

    def showEvent(self, event):
        super().showEvent(event)
        if self.service:
            QTimer.singleShot(0, self.poll)

    def poll(self):
        service = self.service
        if not service or self.busy:
            return
        self.busy = True
        self.refresh.setEnabled(False)

        def done(result):
            if self.service is not service:
                return
            self.busy = False
            self.refresh.setEnabled(True)
            if isinstance(result, Exception):
                self.notice.setText(f"刷新失败，保留上次采样 · {result}")
            else:
                self.render_metrics(result)

        self.workers.run(service.read, done, done)

    def render_metrics(self, data):
        self.notice.setText(f"{data['host']}  ·  更新于 {datetime.now():%H:%M:%S}  ·  每 5 秒刷新")
        cpu = data.get("cpu") or {}
        load = cpu.get("load")
        cpu_detail = f"{cpu.get('name', '')} · {cpu.get('cores', '—')} 逻辑核心" if cpu else "暂不可用"
        self.cpu.update_value(f"{load:.0f}%" if load is not None and load >= 0 else "—",
                              cpu_detail, max(0, load or 0))
        memory = data.get("memory") or {}
        total, free = memory.get("total", 0), memory.get("free", 0)
        used = max(0, total - free)
        percent = 100 * used / total if total else 0
        self.memory.update_value(f"{percent:.0f}%" if total else "—",
                                 f"{bytes_label(used)} / {bytes_label(total)}" if total else "暂不可用", percent)
        ssh = data.get("ssh") or {}
        self.devices.update_value(
            str(ssh["devices"]) if ssh else "—",
            f"{ssh['sessions']} 条 SSH 连接 · 按来源 IP 去重" if ssh else "暂不可用",
        )
        self.disk_table.clear()
        for row in data.get("disks", ()):
            total, free = row["total"] or 0, row["free"] or 0
            self.disk_table.addTopLevelItem(QTreeWidgetItem([
                f"{row['id']}  {row['label'] or ''}", bytes_label(max(0, total - free)),
                bytes_label(free), bytes_label(total),
            ]))
        if not self.disk_table.topLevelItemCount():
            self.disk_table.addTopLevelItem(QTreeWidgetItem(["暂无磁盘数据"]))
        self.gpu_table.clear()
        for line in data.get("gpu", ()):
            fields = [value.strip() for value in line.rsplit(",", 4)]
            if len(fields) == 5:
                name, load, used, total, temp = fields
                self.gpu_table.addTopLevelItem(QTreeWidgetItem([
                    name, load + " %", f"{used} / {total} MiB", temp + " °C",
                ]))
        if not self.gpu_table.topLevelItemCount():
            self.gpu_table.addTopLevelItem(QTreeWidgetItem(["暂无 NVIDIA GPU 数据"]))
