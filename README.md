# EasyLabSSH

EasyLabSSH 是面向课题组的 Windows 科研服务器客户端，使用现有 Windows OpenSSH Server。文件、任务和硬件状态各有独立面板。

## 组员快速上手

1. 完整解压 `EasyLabSSH-1.0.0-windows-x64.zip`，双击目录中的 `EasyLabSSH.exe`。便携包内含 Python 和 Qt 运行时。
2. 点击 **连接服务器**，输入 SSH 登录账户、服务器地址和密码。新登录使用 SSH 端口 22，远程文件从服务器账户的主目录打开。
3. 首次连接时与管理员核对窗口中的 SSH 指纹。服务器目前验证过的 ED25519 指纹为 `SHA256:/5Cl1GTSO8ivh8aY+F+Wya35vosJA7Y0SBqwcgjHm9I`。客户端也读取本机 OpenSSH 的 `known_hosts`。
4. 登录成功后，客户端自动保存账户和地址，并用 Windows DPAPI 加密保存密码。再次连接时会带入最近一次成功登录的信息。打开左侧 **设置** 可新建登录、连接其他已保存的服务器、编辑或删除记录。

## 页面与外观

应用启动时打开 **服务器状态**。左侧依次是 **服务器状态、文件管理、任务管理、设置**，底部的 **使用说明** 无需连接即可阅读。

在 **设置 → 主题颜色** 选择 **明色** 或 **暗色**，所有页面和已打开的交互终端会同步切换。首次打开默认使用明色，本机当前 Windows 用户的选择会自动保存。

## 日常操作

- **快速跳转**。在本地或服务器窗格点 **快速跳转**，把鼠标移到盘符上即可预览文件夹。点箭头展开子目录，单击目标名称直接进入，单击盘符进入根目录。可以输入名称筛选顶层文件夹，按 Enter 打开选中项，按 Esc 取消。**最近访问** 可直接返回本次浏览中打开过的目录。也可以在地址栏输入完整路径后按 Enter。
- **文件管理**。双击目录进入下一级。本地和服务器窗格默认不显示带有 Windows 隐藏或系统属性的文件和文件夹。勾选各窗格右下角的 **显示隐藏文件** 即可查看。传输整个文件夹时，隐藏项也会一起传输。可以在两个窗格之间拖放多选文件，也可以把资源管理器中的本地文件拖到服务器一栏。传输队列显示进度，支持取消。同名目标会报告冲突，传输完成后才提交最终名称。删除需要确认。
- **任务管理**。选择已发现的 Conda 环境或填写服务器上 `python.exe` 的绝对路径，浏览选择 Python 脚本，按需填写运行目录和参数。每行表示一个参数，输入空格无需加引号。新建 Conda 环境会启动可查看日志的后台任务，环境存放在工作目录的 `.easylabssh-envs` 下。
- **交互终端**。登录后，在 **任务管理 → 交互终端** 点击 **打开终端**，直接使用服务器上的 PowerShell。**常用命令**提供目录、GPU、Python、Conda、日志和 Git 命令。Conda 模板涵盖环境创建、激活、复制、包管理和 YAML 导入导出。可以在预览框修改环境名、路径或参数，再粘贴到终端按 Enter 执行。选择 **在指定环境打开 PowerShell** 可以进入目标环境，输入 `exit` 返回原来的 PowerShell。终端支持 `Ctrl+Shift+C` 复制、`Ctrl+Shift+V` 粘贴和 `Ctrl+C` 中断。关闭终端或断开 SSH 会结束会话，需要断线后继续的训练请使用 **后台任务**。
- **多终端**。用 **新建终端** 打开同一服务器上的独立 PowerShell 会话。点击 **左右分屏** 可同时查看两边，拖动中间分隔线调整宽度。**合并分屏** 会将会话收回同一组标签。点击标签上的关闭按钮只结束对应会话，断开 SSH 会结束全部交互终端。
- **任务记录与断线恢复**。关闭客户端或切断 SSH 后，已启动的任务继续运行。重连时使用同一账户、远程工作目录和 SSH 来源 IP，可以继续查看任务和日志。只能停止同一来源 IP 提交的任务。刷新任务列表时会删除结束超过七天的任务记录和运行日志。旧版未记录来源 IP 的任务在新版列表中隐藏，已有任务继续运行，结束后也适用七天清理规则。共用同一 NAT 出口的设备可能被识别为同一个来源 IP。
- **服务器状态**。查看 CPU、内存、固定磁盘和有 `nvidia-smi` 的 NVIDIA GPU。在线设备按 SSH 连接的来源 IP 去重，同时显示连接数。多台设备经过同一个 NAT 出口时会归为同一个来源 IP。

Agent 首次按需上传到服务器普通账户的 `%LOCALAPPDATA%\EasyLabSSH`，使用服务器已有的 Python 3.8+。客户端会尝试自动发现 Python 和 Conda。旧版已保存的登录沿用原有端口和工作目录。共享 Windows 账户下的组员仍共享该账户的文件访问权限。

## 开发和打包

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe launch.py
.\.venv\Scripts\python.exe -m pytest -q
.\tools\build.ps1
```

有现成依赖环境时也可以运行 `.\tools\build.ps1 -Python python`。发布包为 `dist/EasyLabSSH-1.0.0-windows-x64.zip`。终端随包提供 Qt WebEngine、xterm.js 6.0.0 和 addon-fit 0.11.0，运行时从本地读取资源。

真实服务器集成测试会在登录账户的主目录创建唯一的测试文件夹，并自动清理测试任务和文件。参数 `--conda 3.11` 会额外创建并验证实际 Conda 环境，`--gui` 会验证桌面连接、拖放、交互终端、任务和状态面板。已在客户端保存实验室账户密码时，可加 `--saved-login` 读取该登录。

```powershell
.\.venv\Scripts\python.exe tests\lab_integration.py --conda 3.11 --gui
.\.venv\Scripts\python.exe tests\verify_package.py
```

## 代码结构

| 模块 | 职责 |
| --- | --- |
| `ui/`、`app.py` | PySide6 界面、用户交互和后台工作线程 |
| `files.py`、`tasks.py`、`monitor.py` | 文件、任务和资源监控服务 |
| `ssh.py`、`paths.py` | SSH 主机验证、通道管理和路径转换 |
| `storage.py` | 配置和 DPAPI 凭据 |
| `remote/` | 按需调用的 LabConnect Agent、状态规范和独立 Task Runner |

任务扩展入口为 `remote/agent.py` 的 `TASK_TYPES` 映射。每种任务将校验后的参数转换为可执行文件和参数列表，并复用后台运行、日志、状态机和停止逻辑。
