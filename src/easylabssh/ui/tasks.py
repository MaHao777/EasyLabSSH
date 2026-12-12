import codecs
import time
from datetime import datetime

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy, QSplitter, QTabWidget, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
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


def matches_task(state, words):
    if state["kind"] != "python" or state["status"] != "running" or state.get("stopping"):
        return False
    fields = [state["name"], state.get("script", ""), state["cwd"], state.get("interpreter", ""),
              *state.get("args", []), state["id"], str(state.get("pid", ""))]
    fields = [field.casefold() for field in fields]

    def matches(word, field):
        # Consuming the iterator keeps the characters in order, with gaps allowed.
        remaining = iter(field)
        return all(char in remaining for char in word)

    return all(any(matches(word, field) for field in fields) for word in words)


def task_details(state):
    lines = [f"任务 ID　{state['id']}", f"运行目录　{state['cwd']}"]
    if state.get("started_at"):
        lines.append(f"开始时间　{datetime.fromtimestamp(state['started_at']):%Y-%m-%d %H:%M:%S}")
    if state["kind"] == "python":
        if state.get("pid"):
            lines.append(f"启动进程 PID　{state['pid']}")
        lines.append(f"执行脚本　{state.get('script') or state['name']}")
        if state.get("interpreter"):
            lines.append(f"解释器　{state['interpreter']}")
        if "args" in state:
            lines.append("参数（每行一个）" if state["args"] else "参数　无")
            lines.extend(state["args"])
    return "\n".join(lines)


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
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索运行中的 Python 任务")
        self.search.setToolTip("按脚本、目录、解释器、参数、任务 ID 或启动进程 PID 搜索，空格分词，回车选择首项。")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        self.search.returnPressed.connect(self.select_first)
        self.stop = QPushButton("停止任务")
        self.stop.setObjectName("danger")
        self.stop.clicked.connect(self.stop_task)
        self.refresh = QPushButton("刷新")
        self.refresh.clicked.connect(self.poll)
        tasks, tasks_layout = frame()
        head = QHBoxLayout()
        head.addWidget(title("任务记录"))
        head.addWidget(self.search, 1)
        head.addWidget(self.refresh)
        head.addWidget(self.stop)
        tasks_layout.addLayout(head)
        tasks_layout.addWidget(self.table)
        self.status = QLabel()
        self.status.setObjectName("muted")
        tasks_layout.addWidget(self.status)

        self.log_title = title("运行日志")
        for label in (self.status, self.log_title):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            # A long Windows path or script name must not widen the entire page.
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.show_details = QPushButton("任务详情")
        self.show_details.setCheckable(True)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(132)
        self.details.hide()
        self.show_details.toggled.connect(self.details.setVisible)
        self.show_details.toggled.connect(
            lambda expanded: self.show_details.setText("收起详情" if expanded else "任务详情")
        )
        log_head = QHBoxLayout()
        log_head.addWidget(self.log_title, 1)
        log_head.addWidget(self.show_details)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setObjectName("log")
        self.log.setMaximumBlockCount(6000)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setPlaceholderText("选择任务查看实时日志。")
        log_panel, log_layout = frame()
        log_layout.addLayout(log_head)
        log_layout.addWidget(self.details, 1)
        log_layout.addWidget(self.log, 1)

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
        self.tabs.currentChanged.connect(self.change_tab)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(2500)
        self.bind(None)

    def bind(self, session):
        self.terminal.bind(session)
        self.service = TaskService(session) if session else None
        self._last_rows = None
        self.busy = self.action_busy = self.env_busy = False
        self.focus_task = None
        self.interpreter.clear()
        self.script.clear()
        self.cwd.clear()
        self.args.clear()
        self.table.clear()
        self.search.clear()
        self.select_task(None)
        self.status.setText("选择任务查看详情。" if session else "连接服务器后可管理任务。")
        self.form_feedback.setText("")
        self.controls()

    def controls(self):
        connected = bool(self.service)
        self.refresh.setEnabled(connected)
        self.search.setEnabled(connected)
        for widget in (self.interpreter, self.script, self.cwd, self.args, self.browse):
            widget.setEnabled(connected)
        self.start.setEnabled(connected and not self.action_busy)
        self.new_env.setEnabled(connected and not self.action_busy)
        self.refresh_env.setEnabled(connected and not self.env_busy)
        state = self.selected()
        self.show_details.setEnabled(bool(connected and state))
        self.stop.setEnabled(bool(connected and state and not self.action_busy
                                  and state["status"] not in TERMINAL and not state.get("stopping")))

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.refresh_visible_tasks)

    def change_tab(self, index):
        self.terminal.toolbar.setVisible(self.tabs.widget(index) is self.terminal)
        self.refresh_visible_tasks()

    def refresh_visible_tasks(self):
        if self.isVisible() and self.service and self.tabs.currentWidget() is not self.terminal:
            self.poll()
            if self.interpreter.count() == 0:
                self.load_environments()

    def tick(self):
        if self.isVisible() and self.service and self.tabs.currentWidget() is not self.terminal:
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

    def select_first(self):
        for i in range(self.table.topLevelItemCount()):
            row = self.table.topLevelItem(i)
            if not row.isHidden():
                self.table.setCurrentItem(row)
                return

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
        interval = 1250 if state and state["status"] not in TERMINAL else 2500
        if self.timer.interval() != interval:
            self.timer.setInterval(interval)
        if task_id != self.log_task:
            self.log_task = task_id
            self.log_epoch += 1
            self.offset = 0
            self.decoder.reset()
            self.log.clear()
        self.log_title.setText(f"运行日志 · {state['name']}" if state else "运行日志")
        details = task_details(state) if state else ""
        if self.details.toPlainText() != details:
            self.details.setPlainText(details)
        if not state:
            self.show_details.setChecked(False)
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

        def done(result):
            if self.service is not service:
                return
            self.busy = False
            if isinstance(result, Exception):
                self._last_rows = None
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

        self.workers.run(lambda: service.poll(task_id, offset), done, done)

    def update_rows(self, tasks):
        if self.focus_task is None and self._last_rows == tasks:
            return False
        self._last_rows = tasks
        previous = {row.data(0, ROLE)["id"]: row.data(0, ROLE)["status"]
                    for i in range(self.table.topLevelItemCount())
                    if (row := self.table.topLevelItem(i))}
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
        self.filter_rows()
        scrollbar.setValue(scroll_value)
        return any(row["kind"] == "conda" and row["status"] == "succeeded"
                   and previous.get(row["id"]) not in (None, "succeeded") for row in tasks)

    def filter_rows(self):
        words = self.search.text().casefold().split()
        count = 0
        current = focus = None
        with QSignalBlocker(self.table):
            for i in range(self.table.topLevelItemCount()):
                row = self.table.topLevelItem(i)
                state = row.data(0, ROLE)
                row.setHidden(bool(words) and not matches_task(state, words))
                if state["id"] == self.focus_task:
                    self.focus_task = None
                    if not row.isHidden():
                        focus = row
                if not row.isHidden():
                    count += 1
                    if state["id"] == self.log_task:
                        current = row
            current = focus or current
            self.table.setCurrentItem(current)
        if not current:
            if words:
                self.status.setText(f"匹配到 {count} 项运行中的 Python 任务" if count else "没有匹配的运行中 Python 任务。")
            else:
                self.status.setText(f"{count} 项任务" if count else "当前来源 IP 在此工作目录暂无任务。")
        self.select_task(current, refresh=False)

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
