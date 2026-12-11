import codecs
import time
from datetime import datetime

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from ..files import FileService
from ..tasks import TERMINAL, TaskService
from .files import RemoteScriptDialog
from .terminal_workspace import TerminalWorkspace

STATUS = {"queued": "排队中", "running": "运行中", "succeeded": "已完成",
          "failed": "失败", "stopped": "已停止"}
ROLE = Qt.ItemDataRole.UserRole


def duration(state):
    start = state.get("started_at")
    if not start:
        return "—"
    seconds = max(0, int(state.get("finished_at", time.time()) - start))
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def frame():
    panel = QFrame()
    panel.setObjectName("panel")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(14, 14, 14, 14)
    return panel, layout


def title(text):
    label = QLabel(text)
    label.setObjectName("section")
    return label


class TasksPage(QWidget):
    def __init__(self, workers):
        super().__init__()
        self.workers = workers
        self.service = None
        self.busy = self.action_busy = self.env_busy = False
        self.focus_task = None
        self.log_task = None
        self.log_epoch = 0
        self.offset = 0
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.interpreter = QComboBox()
        self.interpreter.setEditable(True)
        self.interpreter.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.interpreter.lineEdit().setPlaceholderText("选择环境，或填写 python.exe 路径")
        self.script = QLineEdit()
        self.script.setPlaceholderText("选择服务器上的 .py 文件")
        self.cwd = QLineEdit()
        self.cwd.setPlaceholderText("留空时使用配置的工作目录")
        self.args = QPlainTextEdit()
        self.args.setPlaceholderText("例如\n--epochs\n20\n数据集 A")
        self.args.setFixedHeight(102)
        self.browse = QPushButton("浏览")
        self.browse.clicked.connect(self.browse_script)
        self.refresh_env = QPushButton("刷新环境")
        self.refresh_env.clicked.connect(self.load_environments)
        self.new_env = QPushButton("创建 Conda 环境")
        self.new_env.clicked.connect(self.create_environment)
        self.start = QPushButton("启动后台任务")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.start_task)
        self.form_feedback = QLabel()
        self.form_feedback.setWordWrap(True)
        self.form_feedback.setObjectName("muted")
        form, form_layout = frame()
        form.setMinimumWidth(286)
        form_layout.addWidget(title("新建 Python 任务"))
        form_layout.addSpacing(4)
        form_layout.addWidget(QLabel("Conda 环境 / Python 解释器"))
        form_layout.addWidget(self.interpreter)
        env_row = QHBoxLayout()
        env_row.addWidget(self.refresh_env)
        env_row.addWidget(self.new_env)
        form_layout.addLayout(env_row)
        form_layout.addSpacing(8)
        form_layout.addWidget(QLabel("执行脚本"))
        script_row = QHBoxLayout()
        script_row.addWidget(self.script, 1)
        script_row.addWidget(self.browse)
        form_layout.addLayout(script_row)
        form_layout.addWidget(QLabel("运行目录"))
        form_layout.addWidget(self.cwd)
        form_layout.addWidget(QLabel("参数（每行一个，保留空格）"))
        form_layout.addWidget(self.args)
        form_layout.addSpacing(5)
        form_layout.addWidget(self.start)
        form_layout.addWidget(self.form_feedback)
        form_layout.addStretch()

        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setHeaderLabels(["任务", "类型", "状态", "运行时间", "创建时间"])
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i, width in enumerate((62, 72, 78, 118), start=1):
            self.table.setColumnWidth(i, width)
        self.table.currentItemChanged.connect(lambda current, _: self.select_task(current))
        self.stop = QPushButton("停止任务")
        self.stop.setObjectName("danger")
        self.stop.clicked.connect(self.stop_task)
        self.refresh = QPushButton("刷新")
        self.refresh.clicked.connect(self.poll)
        tasks, tasks_layout = frame()
        head = QHBoxLayout()
        head.addWidget(title("任务记录"))
        head.addStretch()
        head.addWidget(self.refresh)
        head.addWidget(self.stop)
        tasks_layout.addLayout(head)
        tasks_layout.addWidget(self.table)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        tasks_layout.addWidget(self.status)

        self.log_title = title("运行日志")
        self.log_title.setWordWrap(True)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setObjectName("log")
        self.log.setMaximumBlockCount(6000)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setPlaceholderText("选择任务查看实时日志。")
        log_panel, log_layout = frame()
        log_layout.addWidget(self.log_title)
        log_layout.addWidget(self.log)

        vertical = QSplitter(Qt.Orientation.Vertical)
        vertical.setChildrenCollapsible(False)
        vertical.addWidget(tasks)
        vertical.addWidget(log_panel)
        vertical.setSizes([230, 300])
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        horizontal.setChildrenCollapsible(False)
        horizontal.addWidget(form)
        horizontal.addWidget(vertical)
        horizontal.setSizes([350, 670])
        horizontal.setStretchFactor(0, 1)
        horizontal.setStretchFactor(1, 1)
        self.terminal = TerminalWorkspace(self)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("taskTabs")
        self.tabs.tabBar().setObjectName("taskBar")
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.addTab(horizontal, "后台任务")
        self.tabs.addTab(self.terminal, "交互终端")
        self.tabs.setCornerWidget(self.terminal.toolbar)
        self.terminal.toolbar.hide()
        self.tabs.currentChanged.connect(
            lambda index: self.terminal.toolbar.setVisible(self.tabs.widget(index) is self.terminal)
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        timer = QTimer(self)
        timer.timeout.connect(self.tick)
        timer.start(2500)
        self.bind(None)

    def bind(self, session):
        self.terminal.bind(session)
        self.service = TaskService(session) if session else None
        self.busy = self.action_busy = self.env_busy = False
        self.focus_task = None
        self.interpreter.clear()
        self.script.clear()
        self.cwd.clear()
        self.args.clear()
        self.table.clear()
        self.select_task(None)
        self.status.setText("选择任务查看详情。" if session else "连接服务器后可管理任务。")
        self.form_feedback.setText("")
        self.controls()

    def controls(self):
        connected = bool(self.service)
        self.refresh.setEnabled(connected)
        for widget in (self.interpreter, self.script, self.cwd, self.args, self.browse):
            widget.setEnabled(connected)
        self.start.setEnabled(connected and not self.action_busy)
        self.new_env.setEnabled(connected and not self.action_busy)
        self.refresh_env.setEnabled(connected and not self.env_busy)
        state = self.selected()
        self.stop.setEnabled(bool(connected and state and not self.action_busy
                                  and state["status"] not in TERMINAL and not state.get("stopping")))

    def showEvent(self, event):
        super().showEvent(event)
        if self.service:
            QTimer.singleShot(0, self.poll)
            if self.interpreter.count() == 0:
                QTimer.singleShot(0, self.load_environments)

    def tick(self):
        if self.isVisible() and self.service:
            for i in range(self.table.topLevelItemCount()):
                row = self.table.topLevelItem(i)
                row.setText(3, duration(row.data(0, ROLE)))
            self.poll()

    def load_environments(self):
        service = self.service
        if not service or self.env_busy:
            return
        self.env_busy = True
        self.controls()
        self.form_feedback.setText("正在发现服务器上的 Python 环境…")

        def done(result):
            if self.service is not service:
                return
            self.env_busy = False
            self.controls()
            if isinstance(result, Exception):
                self.form_feedback.setText(str(result))
                return
            previous = self.interpreter.currentText()
            self.interpreter.clear()
            for entry in result:
                label = f"{entry['name']} · {entry['python']}"
                self.interpreter.addItem(label, entry["python"])
            index = self.interpreter.findText(previous)
            if index >= 0:
                self.interpreter.setCurrentIndex(index)
            elif previous:
                self.interpreter.setEditText(previous)
            elif service.runtime:
                self.interpreter.setCurrentIndex(self.interpreter.findData(service.runtime.python))
            self.form_feedback.setText(f"发现 {len(result)} 个 Python 环境。")

        self.workers.run(service.environments, done, done)

    def browse_script(self):
        if not self.service:
            return
        session = self.service.session
        dialog = RemoteScriptDialog(self.workers, FileService(session),
                                    self.cwd.text().strip() or session.profile.workdir, self)
        if dialog.exec() and self.service and self.service.session is session:
            self.script.setText(dialog.selected)
        dialog.setParent(None)

    def start_task(self):
        label = self.interpreter.currentText().strip()
        index = self.interpreter.findText(label)
        interpreter = self.interpreter.itemData(index) if index >= 0 else label
        script = self.script.text().strip()
        if not interpreter or not script:
            self.form_feedback.setText("请选择解释器和执行脚本。")
            return
        text = self.args.toPlainText()
        cwd, args = self.cwd.text().strip(), text.split("\n") if text else []
        service = self.service
        if service:
            self.action(lambda: service.start(interpreter, script, cwd, args), "正在提交任务…")

    def create_environment(self):
        service = self.service
        if not service or self.action_busy:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("创建 Conda 环境")
        dialog.resize(380, 150)
        name = QLineEdit()
        version = QLineEdit("3.11")
        buttons = QDialogButtonBox()
        buttons.addButton("创建", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QFormLayout(dialog)
        layout.addRow("环境名称", name)
        layout.addRow("Python 版本", version)
        layout.addRow(buttons)
        if dialog.exec() and self.service is service:
            env_name, env_version = name.text().strip(), version.text().strip()
            if env_name and env_version:
                self.action(lambda: service.create_environment(env_name, env_version), "正在提交环境创建任务…")
        dialog.deleteLater()

    def selected(self):
        row = self.table.currentItem()
        return row.data(0, ROLE) if row else None

    def stop_task(self):
        state, service = self.selected(), self.service
        if not state or not service:
            return
        choice = QMessageBox.question(self, "停止任务", f"停止 {state['name']} 及其子进程？",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if choice == QMessageBox.StandardButton.Yes and self.service is service:
            self.action(lambda: service.stop(state["id"]), "正在请求停止任务…")

    def action(self, function, message):
        service = self.service
        if not service or self.action_busy:
            return
        self.action_busy = True
        self.controls()
        self.form_feedback.setText(message)

        def finish(result):
            if self.service is not service:
                return
            self.action_busy = False
            self.controls()
            if isinstance(result, Exception):
                self.form_feedback.setText(str(result))
            else:
                self.focus_task = result["id"]
                self.form_feedback.setText(result.get("detail") or "请求已提交。")
            self.poll()

        self.workers.run(function, finish, finish)

    def select_task(self, current, refresh=True):
        state = current.data(0, ROLE) if current else None
        task_id = state["id"] if state else None
        if task_id != self.log_task:
            self.log_task = task_id
            self.log_epoch += 1
            self.offset = 0
            self.decoder.reset()
            self.log.clear()
        self.log_title.setText(f"运行日志 · {state['name']}" if state else "运行日志")
        if state:
            detail = state.get("detail")
            code = state.get("exit_code")
            self.status.setText(detail or (f"退出码 {code}" if code is not None else state["cwd"]))
        self.controls()
        if task_id and refresh:
            self.poll()

    def poll(self):
        service = self.service
        if not service or self.busy:
            return
        self.busy = True
        task_id, epoch, offset = self.log_task, self.log_epoch, self.offset

        def query():
            tasks = service.list()
            log = service.log(task_id, offset) if task_id and any(row["id"] == task_id for row in tasks) else None
            return tasks, log

        def done(result):
            if self.service is not service:
                return
            self.busy = False
            if isinstance(result, Exception):
                self.status.setText(f"任务查询失败 · {result}")
                return
            tasks, chunk = result
            new_conda = self.update_rows(tasks)
            if chunk and epoch == self.log_epoch:
                self.offset, data = chunk
                if data:
                    self.append_log(self.decoder.decode(data))
            self.controls()
            if new_conda:
                self.load_environments()
            if (self.log_task and epoch != self.log_epoch) or (chunk and len(chunk[1]) == 128 * 1024):
                QTimer.singleShot(0, self.poll)

        self.workers.run(query, done, done)

    def update_rows(self, tasks):
        previous = {row.data(0, ROLE)["id"]: row.data(0, ROLE)["status"]
                    for i in range(self.table.topLevelItemCount())
                    if (row := self.table.topLevelItem(i))}
        available = {state["id"] for state in tasks}
        selected = self.focus_task if self.focus_task in available else self.log_task
        if self.focus_task in available:
            self.focus_task = None
        current = None
        scrollbar = self.table.verticalScrollBar()
        scroll_value = scrollbar.value()
        with QSignalBlocker(self.table):
            self.table.clear()
            for state in tasks:
                text = "停止中" if state.get("stopping") and state["status"] not in TERMINAL else STATUS[state["status"]]
                row = QTreeWidgetItem([
                    state["name"], "Conda" if state["kind"] == "conda" else "Python", text,
                    duration(state), datetime.fromtimestamp(state["created_at"]).strftime("%m-%d %H:%M:%S"),
                ])
                row.setData(0, ROLE, state)
                row.setToolTip(0, state["name"])
                self.table.addTopLevelItem(row)
                if selected == state["id"]:
                    current = row
            self.table.setCurrentItem(current)
            scrollbar.setValue(scroll_value)
        if not tasks:
            self.status.setText("当前来源 IP 在此工作目录暂无任务。")
        elif not current:
            self.status.setText(f"{len(tasks)} 项任务")
        # Keep selection and the live log offset across table updates.
        self.select_task(current, refresh=False)
        return any(row["kind"] == "conda" and row["status"] == "succeeded"
                   and previous.get(row["id"]) not in (None, "succeeded") for row in tasks)

    def append_log(self, text):
        scrollbar = self.log.verticalScrollBar()
        follow = scrollbar.value() >= scrollbar.maximum() - 2
        cursor = QTextCursor(self.log.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        size = self.log.document().characterCount()
        if size > 2_000_000:
            cursor.setPosition(0)
            cursor.setPosition(size - 1_800_000, QTextCursor.MoveMode.KeepAnchor)
            cursor.removeSelectedText()
        if follow:
            scrollbar.setValue(scrollbar.maximum())
