from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .icons import glyph


SECTIONS = (
    ("connect", "首次连接",
     "点击右上角「连接服务器」，输入 SSH 账户、服务器地址和密码。首次连接时，请先与管理员核对主机指纹，一致后再确认。"
     "登录成功后，客户端会保存账户和地址，并使用 Windows 加密保存密码。"),
    ("status", "查看服务器状态",
     "打开「服务器状态」查看处理器、内存、GPU 和磁盘用量。页面每 5 秒刷新一次，也可以点击「立即刷新」。"
     "在线设备按 SSH 来源 IP 统计，共用一个出口的设备可能只计为一台。"),
    ("files", "上传和下载文件",
     "「文件管理」左侧是本地，右侧是服务器。双击文件夹，或用「快速跳转」选择目标目录。选中文件后点击上传或下载，也可以直接拖到另一栏。"
     "在下方的传输队列查看进度或取消传输。\n勾选「显示隐藏文件」可查看隐藏项。传输整个文件夹时，隐藏项也会一起传输。"),
    ("tasks", "运行后台任务",
     "进入「任务管理 → 后台任务」，选择 Conda 环境或填写服务器上 python.exe 的完整路径，点击「浏览」选择脚本。"
     "运行目录可留空，参数每行填一个，例如把 --epochs 和 20 分成两行。点击「启动后台任务」，选中任务记录即可查看日志。\n"
     "在「任务记录」中输入脚本名、目录、参数或启动进程 PID，搜索运行中的 Python 任务。用空格分隔关键词，按 Enter 选中首条结果，"
     "点击「任务详情」查看启动信息。清空搜索框可恢复全部记录。\n"
     "断开 SSH 后任务会继续运行。用相同账户、工作目录和来源 IP 重连即可查看。任务结束超过 7 天后，刷新列表会清理记录和日志。"),
    ("devices", "使用交互终端",
     "进入「任务管理 → 交互终端」，点击「打开终端」使用 PowerShell。从「常用命令」选择模板，检查后点击「粘贴到终端」，按 Enter 执行。"
     "用「新建终端」和「左右分屏」同时操作多个会话。断开连接会结束交互终端，长时间运行的脚本请用后台任务。\n"
     "Ctrl+Shift+C 复制　　Ctrl+Shift+V 粘贴　　Ctrl+C 中断"),
    ("settings", "切换账户和主题",
     "进入「设置」切换明色或暗色主题，也可以编辑或删除本机保存的登录信息。要切换服务器，先断开当前连接，再双击已保存的登录记录。"),
)


class GuidePage(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("guideBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 0)
        panel = QFrame()
        panel.setObjectName("panel")
        sections = QVBoxLayout(panel)
        sections.setContentsMargins(24, 22, 24, 22)
        sections.setSpacing(18)
        for index, (icon, title, description) in enumerate(SECTIONS):
            if index:
                rule = QFrame()
                rule.setObjectName("rule")
                rule.setFixedHeight(1)
                sections.addWidget(rule)
            row = QHBoxLayout()
            row.setSpacing(14)
            mark = QLabel()
            mark.setPixmap(glyph(icon))
            row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(7)
            heading = QLabel(title)
            heading.setObjectName("section")
            text.addWidget(heading)
            copy = QLabel(description)
            copy.setObjectName("guideText")
            copy.setWordWrap(True)
            copy.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text.addWidget(copy)
            row.addLayout(text, 1)
            sections.addLayout(row)
        layout.addWidget(panel)
        layout.addStretch()
        self.setWidget(body)
