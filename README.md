# EasyLabSSH

EasyLabSSH 是一款**用于远程管理 Windows 服务器和工作站的桌面 SSH 客户端**。你可以在同一个窗口里通过 SFTP 传文件、打开 PowerShell 终端、运行 Python 后台任务并查看硬件负载。

例如，你可以在笔记本上把项目传到工作站，选好 Python 环境，启动一次模型训练、批量数据处理或报表生成任务。**关掉客户端后，后台任务仍在远端运行。** 下次连接时，你可以接着看日志，再把结果下载到本机。

[下载 v1.0.1 · Windows x64 便携版](https://github.com/MaHao777/EasyLabSSH/releases/download/v1.0.1/EasyLabSSH-1.0.1-windows-x64.zip) · [查看所有版本](https://github.com/MaHao777/EasyLabSSH/releases)

![EasyLabSSH 后台任务页面，左侧选择环境和脚本，右侧查看任务记录及实时日志。图中为示例数据。](docs/images/tasks.png)

## 使用条件

| 环节 | 需要准备 |
| --- | --- |
| 本地电脑 | Windows x64。便携包已包含 Python 和 Qt，完整解压后即可运行。 |
| 远程主机 | Windows 工作站或服务器，已启用 OpenSSH Server、SFTP 和 Windows PowerShell。新建登录使用 SSH 端口 **22** 和账户密码。 |
| Python 后台任务 | 远端登录账户可以运行 Python 3.8 或更高版本。请确保 SSH 会话能找到 `python.exe` 或可用的 Conda 安装。 |
| 可选功能 | 创建环境需要远端安装 Conda。查看 NVIDIA GPU 指标需要远端能运行 `nvidia-smi`。 |

EasyLabSSH 仅支持 Windows 到 Windows 的连接。远程路径使用盘符，例如 `D:\Projects`。

## 第一次连接

1. 完整解压 `EasyLabSSH-1.0.1-windows-x64.zip`，保留 `_internal` 目录与 `EasyLabSSH.exe` 的相对位置，双击程序。
2. 点击 **连接服务器**，填写远端账户、主机名或 IP 地址、密码。
3. 首次连接遇到主机指纹提示时，通过管理员或其他可信渠道核对指纹，确认一致后再信任。
4. 打开 **服务器状态** 查看 CPU、内存、固定磁盘和 GPU 负载。打开 **文件管理**，左侧是本机，右侧从远端账户的主目录开始浏览。

成功登录后，客户端会保存地址和账户，并使用当前 Windows 用户的 DPAPI 加密保存密码。你可以在 **设置** 中管理多组登录信息、切换服务器或更换明暗主题。

## 从上传脚本到取回结果

假设你想在远程工作站上执行一条训练命令，项目依赖已经装在远端的 `vision` 环境里。

```powershell
python train.py --epochs 50 --data "D:\Datasets\images v2"
```

1. **上传项目。** 在文件管理右侧打开 `D:\Projects`，将左侧的 `vision` 项目文件夹拖到右侧。传输队列会显示进度。等上传完成后再启动脚本。
2. **选择环境。** 打开 **任务管理 → 后台任务**，选择 `vision`，也可以填写远端解释器的完整路径，例如 `D:\Envs\vision\python.exe`。
3. **选择脚本。** 点击 **浏览**，选中 `D:\Projects\vision\train.py`。将运行目录设为 `D:\Projects\vision`，这样脚本中的相对路径就从项目目录解析。
4. **填写参数。** 每行对应一个参数，带空格的路径占一整行，省去命令行里的引号。

   ```text
   --epochs
   50
   --data
   D:\Datasets\images v2
   ```

5. **启动并查看日志。** 点击 **启动后台任务**，在 **任务记录** 中选中 `train.py`。看到状态变成“运行中”后即可断开 SSH。服务器需要保持开机。
6. **重连并下载。** 使用相同账户、工作目录和 SSH 来源 IP 重连。选中任务继续查看日志。如果脚本把结果写入 `outputs`，可在文件管理中把 `D:\Projects\vision\outputs` 拖回本地。

### 查找运行中的任务

在 **任务记录** 输入 `trn vision`，可以找到脚本名为 `train.py`、目录或环境中含有 `vision` 的运行中任务。也可以按解释器路径、参数、任务 ID 或启动进程 PID 搜索。搜索忽略大小写，允许跳过中间字符，多个关键词用空格分隔。按 Enter 选中首条结果，清空搜索框恢复全部记录。

点击 **任务详情** 可复制脚本路径、运行目录、解释器、参数、开始时间、任务 ID 和启动进程 PID。部分 Windows 虚拟环境会另启进程执行脚本，此时显示的是启动器 PID。旧版任务可能缺少 PID。

查看运行中任务时，任务记录和选中日志通常每 1.25 秒一起查询。切到交互终端后暂停后台任务列表的定时刷新，返回后台任务时立即查询。

搜索范围限于通过 EasyLabSSH 提交的 Python 后台任务。客户端按远端账户、工作目录和 SSH 来源 IP 筛选任务。更换网络或 VPN 可能改变来源 IP。共用账户和同一网络出口的用户可能看到彼此的任务、参数和日志，也可以停止这些任务。需要独立权限时，请使用不同的 Windows 账户。

### 什么时候使用交互终端

| 你要做的事 | 入口 | 断开 SSH 后 |
| --- | --- | --- |
| 执行需要持续数小时的 Python 脚本、创建 Conda 环境 | **任务管理 → 后台任务** | 任务继续运行，重连后可查看记录和日志 |
| 检查路径、调试命令、运行 Git 或打开 Python 交互环境 | **任务管理 → 交互终端** | 终端会话结束 |

交互终端支持多个标签页和左右分屏。点 **常用命令** 可预览并修改命令，粘贴到 PowerShell 后按 Enter 执行。用 `Ctrl+Shift+C` 复制、`Ctrl+Shift+V` 粘贴、`Ctrl+C` 中断命令。

## 文件、任务与数据存放

- **文件传输** 支持跨盘快速跳转、最近访问、拖放多选和取消传输。同名目标会提示冲突。勾选 **显示隐藏文件** 可以查看隐藏项，传输整个文件夹时也会包含其中的隐藏项。
- **目录预览** 在「快速跳转」中悬停盘符可预览文件夹，点箭头展开子目录，单击名称才切换目录。预览和刷新都会重新读取目录。同一 SSH 连接复用只读的盘符和隐藏属性查询通道，空闲 60 秒后释放。服务器不支持时会回退到单次查询。
- **远端运行** 首次使用任务功能时，客户端会将管理后台任务的辅助脚本上传到远端账户的 `%LOCALAPPDATA%\EasyLabSSH`。新建的 Conda 环境位于工作目录的 `.easylabssh-envs` 下。新登录默认以远端账户主目录为工作目录，每次启动脚本时可以单独指定运行目录。
- **日志保留** 刷新任务列表时，客户端会清理结束超过 7 天的任务记录和日志。脚本写入项目目录的模型、报表等输出文件由你管理。
- **本地配置** 登录信息、加密凭据和主题设置保存在本机 `%LOCALAPPDATA%\EasyLabSSH`。客户端会读取 OpenSSH 的 `known_hosts` 以及应用中已信任的主机记录。

## 从源码运行

开发环境需要 Windows 和 Python 3.11 或更高版本。在项目根目录打开 PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe launch.py
```

### 测试与打包

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\tools\build.ps1
.\.venv\Scripts\python.exe tests\verify_package.py
```

构建产物位于 `dist\`。打包检查会校验 ZIP 内容、远端脚本和终端资源，并在独立目录中启动和关闭程序。

在 Windows 上运行 `.\.venv\Scripts\python.exe tests\benchmark_browsing.py --rounds 20 --rtt-ms 20` 可测量目录浏览延迟。测试使用临时目录、回环 SSH/SFTP 和本机 Windows PowerShell，不读取保存的服务器登录信息。去掉 `--rtt-ms 20` 可测量不额外添加网络延迟的情况。

运行 `.\.venv\Scripts\python.exe tests\benchmark_responsiveness.py --rounds 20 --rtt-ms 20` 可测量大目录首屏、认证后首次目录和任务日志查询。测量口径见 [第二轮响应速度报告](docs/responsiveness.md)。

<details>
<summary>在自己的 Windows SSH 主机上运行集成测试</summary>

先核对并信任测试主机的 SSH 指纹。将示例地址和账户换成自己的测试配置，运行后按提示输入密码。

```powershell
.\.venv\Scripts\python.exe tests\lab_integration.py --host compute.example.com --user alex
```

测试会在远端账户主目录创建临时工作目录，验证传输、后台执行、重连和停止任务，结束后清理测试文件。`--saved-login` 可读取匹配的已保存登录，`--gui` 增加桌面交互测试，`--conda 3.11` 会额外创建并验证一个 Conda 环境。

</details>
