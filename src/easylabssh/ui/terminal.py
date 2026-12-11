import base64
from pathlib import Path
from queue import Empty

from PySide6.QtCore import QObject, QRegularExpression, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QRegularExpressionValidator
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineSettings, QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from ..terminal import TerminalWorker
from .theme import current_colors


ASSETS = Path(__file__).resolve().parents[1] / "assets" / "terminal"
PAGE_URL = QUrl.fromLocalFile(str(ASSETS / "index.html"))
ASSET_URLS = tuple(
    QUrl.fromLocalFile(str(ASSETS / name))
    for name in ("index.html", "terminal.js", "xterm.js", "xterm.css", "addon-fit.js")
) + (QUrl("qrc:///qtwebchannel/qwebchannel.js"),)

COMMANDS = {
    "目录与磁盘": (
        ("当前目录", "Get-Location"),
        ("列出文件（含隐藏项）", "Get-ChildItem -Force"),
        ("磁盘可用空间", "Get-PSDrive -PSProvider FileSystem"),
    ),
    "GPU": (
        ("GPU 状态", "nvidia-smi"),
        ("每两秒刷新 GPU 状态", "nvidia-smi -l 2"),
    ),
    "Conda 环境": (
        ("列出环境与路径", "conda env list"),
        ("查看 Conda 状态", "conda info"),
        ("在指定环境打开 PowerShell",
         "conda run -n 'myenv' --no-capture-output powershell.exe -NoLogo"),
        ("在项目环境打开 PowerShell",
         r"conda run -p '.\.easylabssh-envs\myenv' --no-capture-output powershell.exe -NoLogo"),
        ("直接激活（已初始化）", "conda activate 'myenv'"),
        ("停用已激活环境", "conda deactivate"),
        ("创建与管理", (
            ("创建 Python 3.11 环境", "conda create -n 'myenv' python=3.11"),
            ("在项目目录创建环境", r"conda create -p '.\.easylabssh-envs\myenv' python=3.11"),
            ("复制现有环境", "conda create -n 'myenv-copy' --clone 'myenv'"),
            ("重命名环境", "conda rename -n 'myenv' 'new-env'"),
            ("删除环境", "conda env remove -n 'myenv'"),
        )),
        ("软件包与运行", (
            ("查看已安装的包", "conda list -n 'myenv'"),
            ("安装软件包", "conda install -n 'myenv' numpy"),
            ("更新指定软件包", "conda update -n 'myenv' numpy"),
            ("查看环境变更历史", "conda list -n 'myenv' --revisions"),
            ("在指定环境运行 Python", "conda run -n 'myenv' --no-capture-output python --version"),
        )),
        ("导入与导出", (
            ("从 YAML 创建环境", r"conda env create -n 'myenv' -f '.\environment.yml'"),
            ("按 YAML 更新环境", r"conda env update -n 'myenv' -f '.\environment.yml'"),
            ("导出环境依赖", r"conda env export -n 'myenv' --no-builds -f '.\environment.yml'"),
            ("仅导出主动安装的 Conda 依赖",
             r"conda env export -n 'myenv' --from-history -f '.\environment.yml'"),
        )),
    ),
    "Python 与 pip": (
        ("Python 版本", "python --version"),
        ("当前 Python 路径", 'python -c "import sys; print(sys.executable)"'),
        ("已安装的 Python 包", "python -m pip list"),
        ("检查 Python 包依赖", "python -m pip check"),
        ("按 requirements.txt 安装", r"python -m pip install -r '.\requirements.txt'"),
    ),
    "训练排查": (
        ("PyTorch 版本与 CUDA",
         'python -c "import torch; print(torch.__version__); print(torch.cuda.is_available())"'),
        ("Python 进程", "Get-Process python"),
    ),
    "训练日志": (
        ("查看最后 50 行", r"Get-Content -LiteralPath '.\train.log' -Tail 50"),
        ("持续跟踪日志", r"Get-Content -LiteralPath '.\train.log' -Tail 50 -Wait"),
    ),
    "Git": (
        ("工作区状态", "git status --short"),
        ("当前分支", "git branch --show-current"),
        ("最近五次提交", "git log -5 --oneline"),
    ),
}


class TerminalResources(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl() not in ASSET_URLS:
            info.block(True)


class TerminalDocument(QWebEnginePage):
    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        return is_main_frame and url == PAGE_URL


class TerminalBridge(QObject):
    theme_changed = Signal("QVariantMap")
    reset_display = Signal(int)
    enable_input = Signal(int, bool)
    focus_terminal = Signal(int)
    render_output = Signal(int, str)
    paste_text = Signal(int, str)

    def __init__(self, panel, parent):
        super().__init__(parent)
        self.panel = panel

    @Slot(int, int)
    def ready(self, columns, rows):
        self.panel.document_ready(self, columns, rows)

    @Slot(int, int, int)
    def resize_terminal(self, generation, columns, rows):
        if self is self.panel.bridge and generation == self.panel.generation:
            self.panel.resize_terminal(columns, rows)

    @Slot(int, str)
    def send_input(self, generation, text):
        if self is self.panel.bridge and generation == self.panel.generation:
            self.panel.send_input(text)

    @Slot(int)
    def output_rendered(self, generation):
        if self is self.panel.bridge and generation == self.panel.generation:
            self.panel.render_pending = False

    @Slot(str)
    def copy_selection(self, text):
        if self is self.panel.bridge and text:
            QGuiApplication.clipboard().setText(text)

    @Slot(int)
    def paste_clipboard(self, generation):
        if self is self.panel.bridge and generation == self.panel.generation:
            self.panel.paste(QGuiApplication.clipboard().text())


class TerminalPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = self.worker = self.view = self.bridge = None
        self.generation = 0
        self.size = (80, 24)
        self.document_loaded = self.live = self.render_pending = False

        self.open_button = QPushButton("打开终端")
        self.open_button.setMinimumWidth(90)
        self.open_button.setObjectName("primary")
        self.open_button.clicked.connect(self.toggle)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.header = QWidget()
        header = QHBoxLayout(self.header)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(12)
        header.addWidget(self.status, 1)
        header.addWidget(self.open_button)

        self.command_preview = QLineEdit()
        self.command_preview.setPlaceholderText("选择命令后可修改环境名、路径或参数")
        self.command_preview.setAccessibleName("常用命令预览")
        self.command_preview.setValidator(QRegularExpressionValidator(
            QRegularExpression(r"[^\x00-\x1f\x7f]*"), self.command_preview))
        self.command_preview.textChanged.connect(self.controls)
        self.paste_button = QPushButton("粘贴到终端")
        self.paste_button.setMinimumWidth(90)
        self.paste_button.clicked.connect(lambda: self.paste(self.command_preview.text()))
        self.paste_button.setToolTip("粘贴到当前输入行，按 Enter 执行")
        library = QToolButton()
        library.setObjectName("commandLibrary")
        library.setText("常用命令")
        library.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(library)
        self.add_commands(menu, COMMANDS.items())
        library.setMenu(menu)
        shortcuts = QHBoxLayout()
        shortcuts.setSpacing(8)
        shortcuts.addWidget(library)
        shortcuts.addWidget(self.command_preview, 1)
        shortcuts.addWidget(self.paste_button)

        self.display = QStackedWidget()
        self.placeholder = QLabel("打开终端后即可输入 PowerShell 命令。")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setObjectName("terminalPlaceholder")
        self.display.addWidget(self.placeholder)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        outer.addWidget(self.header)
        outer.addLayout(shortcuts)
        outer.addWidget(self.display, 1)

        self.refresh = QTimer(self, interval=20)
        self.refresh.timeout.connect(self.poll)
        self.load_timeout = QTimer(self, singleShot=True, interval=10000)
        self.load_timeout.timeout.connect(lambda: self.document_failed("终端界面加载超时。"))
        self.bind(None)

    def add_commands(self, menu, entries):
        menu.setObjectName("commandMenu")
        for title, entry in entries:
            if isinstance(entry, str):
                action = menu.addAction(title)
                action.triggered.connect(lambda checked=False, command=entry: self.preview(command))
            else:
                self.add_commands(menu.addMenu(title), entry)

    def preview(self, command):
        self.command_preview.setText(command)
        self.command_preview.setCursorPosition(0)

    def bind(self, session):
        if self.worker:
            self.worker.cancelled.set()
            self.worker = None
        self.refresh.stop()
        self.load_timeout.stop()
        self.session = session
        self.live = False
        self.reset_display()
        self.display.setCurrentWidget(self.placeholder)
        self.status.setText("已连接 SSH，可以打开终端。" if session else "请先连接服务器。")
        self.controls()

    def reset_display(self):
        self.generation += 1
        self.render_pending = False
        if self.document_loaded:
            self.bridge.reset_display.emit(self.generation)

    def controls(self):
        opening = self.load_timeout.isActive()
        closing = bool(self.worker and self.worker.cancelled.is_set())
        self.open_button.setText("关闭终端" if self.worker else "打开终端")
        self.open_button.setEnabled(bool(self.session) and not (opening or closing))
        self.paste_button.setEnabled(self.live and self.command_preview.hasAcceptableInput()
                                     and bool(self.command_preview.text().strip()))

    def toggle(self):
        if not self.session:
            return
        if self.worker:
            self.worker.cancelled.set()
            self.set_live(False)
            self.status.setText("正在关闭终端…")
            self.controls()
        else:
            self.focus_terminal()
            self.open_terminal()

    def open_terminal(self):
        if not self.session or self.worker or self.load_timeout.isActive():
            return
        if self.document_loaded:
            self.start_worker()
        else:
            self.status.setText("正在加载终端界面…")
            self.load_timeout.start()
            if self.view is None:
                self.create_document()
        self.controls()

    def focus_terminal(self):
        if self.live and self.view.isVisible():
            self.view.setFocus()
            self.bridge.focus_terminal.emit(self.generation)
        elif self.open_button.isEnabled():
            self.open_button.setFocus()
        else:
            self.command_preview.setFocus()

    def create_document(self):
        view = QWebEngineView(self.display)
        page = TerminalDocument(view)
        page.setBackgroundColor(QColor(current_colors()["field"]))
        page.setUrlRequestInterceptor(TerminalResources(page))
        page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        channel = QWebChannel(page)
        self.bridge = TerminalBridge(self, channel)
        channel.registerObject("terminalBridge", self.bridge)
        page.setWebChannel(channel)
        view.setPage(page)
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        view.loadFinished.connect(lambda ok: self.document_failed("终端界面加载失败。")
                                  if not ok and self.view is view else None)
        view.renderProcessTerminated.connect(
            lambda *_: self.document_failed("终端界面已退出，请重新打开。")
            if self.view is view else None)
        self.view = view
        self.display.addWidget(view)
        self.display.setCurrentWidget(view)
        view.load(PAGE_URL)

    def document_ready(self, bridge, columns, rows):
        if bridge is not self.bridge or self.document_loaded:
            return
        self.document_loaded = True
        self.update_theme()
        self.resize_terminal(columns, rows)
        if self.session and self.load_timeout.isActive():
            self.load_timeout.stop()
            self.start_worker()

    def update_theme(self):
        if self.view is None:
            return
        colors = current_colors()
        self.view.page().setBackgroundColor(QColor(colors["field"]))
        if self.document_loaded:
            self.bridge.theme_changed.emit({
                "background": colors["field"], "foreground": colors["text"],
                "cursor": colors["accent"], "cursorAccent": colors["field"],
                "selectionBackground": colors["selected"],
                "scrollbarSliderBackground": colors["thumb"],
                "scrollbarSliderHoverBackground": colors["thumb_hover"],
                "scrollbarSliderActiveBackground": colors["meter"],
            })

    def document_failed(self, message):
        if self.view is None:
            return
        self.bind(self.session)
        view, self.view = self.view, None
        self.bridge = None
        self.document_loaded = False
        self.display.removeWidget(view)
        view.deleteLater()
        self.status.setText(message)

    def start_worker(self):
        self.display.setCurrentWidget(self.view)
        self.reset_display()
        self.worker = TerminalWorker(self.session, *self.size)
        self.status.setText("正在打开 PowerShell…")
        self.worker.start()
        self.refresh.start()
        self.controls()

    def resize_terminal(self, columns, rows):
        self.size = (min(500, max(2, columns)), min(300, max(2, rows)))
        if self.worker:
            self.worker.size = self.size

    def send_input(self, text):
        if self.live and text and not self.worker.send(text.encode("utf-8")):
            self.status.setText("终端输入缓冲已满，请缩短粘贴内容或稍后重试。")

    def paste(self, text):
        if self.live and text:
            self.view.setFocus()
            self.bridge.paste_text.emit(self.generation, text)

    def set_live(self, state):
        if self.live != state:
            self.live = state
            if state:
                self.status.setText(f"{self.session.profile.user}@{self.session.profile.host} · PowerShell")
            self.bridge.enable_input.emit(self.generation, state)
            focused = QApplication.focusWidget()
            if state and focused is not None and (focused is self.open_button or self.isAncestorOf(focused)):
                self.focus_terminal()
            self.controls()

    def poll(self):
        worker = self.worker
        if worker.finished.is_set() or worker.cancelled.is_set():
            self.set_live(False)
        elif worker.connected.is_set():
            self.set_live(True)
        if not self.render_pending:
            try:
                data = worker.output.get_nowait()
            except Empty:
                if worker.finished.is_set():
                    self.refresh.stop()
                    self.worker = None
                    self.status.setText(worker.message)
                    self.controls()
            else:
                self.render_pending = True
                self.bridge.render_output.emit(self.generation, base64.b64encode(data).decode("ascii"))
