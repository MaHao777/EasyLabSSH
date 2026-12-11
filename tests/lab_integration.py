"""Isolated end-to-end validation on the configured Windows OpenSSH host."""
import argparse
import getpass
import hashlib
import posixpath
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from easylabssh.files import FileService, TransferCancelled
from easylabssh.monitor import MonitorService
from easylabssh.paths import windows_path
from easylabssh.ssh import Session, ps_literal
from easylabssh.storage import Profile, ProfileStore
from easylabssh.tasks import TERMINAL, TaskService


def wait_for(service, task_id, statuses, timeout):
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        row = next(task for task in service.list() if task["id"] == task_id)
        if row["status"] in statuses | TERMINAL:
            return row
        time.sleep(0.5)
    raise TimeoutError(task_id)


def check_gui(profile, password, local, workdir, script):
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent, QInputMethodEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QToolButton

    from easylabssh.app import MainWindow
    from easylabssh.ui.theme import STYLE

    def wait(check, description, timeout=35):
        expires = time.monotonic() + timeout
        while not check() and time.monotonic() < expires:
            QTest.qWait(100)
        if not check():
            raise AssertionError(description)

    app = QApplication([])
    app.setStyleSheet(STYLE)
    window = MainWindow(ProfileStore(local / "ui-profile"))
    window.show()
    window.connect(replace(profile, local_dir=str(local)), password)
    page = window.tasks
    workspace = page.terminal
    terminal = workspace.current_terminal()

    def terminal_text(panel=terminal):
        result = []
        panel.view.page().runJavaScript(
            "Array.from({length: terminal.buffer.active.length}, "
            "(_, i) => terminal.buffer.active.getLine(i).translateToString(true)).join('\\n')",
            result.append,
        )
        wait(lambda: result, "terminal display")
        return result[0] or ""

    def terminal_key(key, modifiers=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(terminal.view.focusProxy(), key, modifiers)

    def open_terminal():
        window.show_page(window.stack.indexOf(page))
        page.tabs.setCurrentWidget(workspace)
        terminal.open_button.click()
        wait(lambda: terminal.live, "interactive SSH")
        wait(lambda: "PS " in terminal_text(), "server PowerShell prompt")

    try:
        wait(lambda: window.session and window.files.local.ready and window.files.remote.ready, "GUI connection")
        assert page.tabs.currentIndex() == 0
        open_terminal()
        terminal.findChild(QToolButton).menu().actions()[0].menu().actions()[0].trigger()
        assert terminal.command_preview.text() == "Get-Location"
        QTest.mouseClick(terminal.paste_button, Qt.MouseButton.LeftButton)
        assert terminal.view.focusProxy().hasFocus()
        wait(lambda: terminal_text().rstrip().endswith("Get-Location"), "preset put on prompt")
        assert "\nPath\n" not in terminal_text(), "Preset executed before Enter"
        terminal_key(Qt.Key.Key_Return)
        wait(lambda: workdir in terminal_text().splitlines(), "terminal started in Unicode workspace")
        wait(lambda: terminal_text().rstrip().endswith(">"), "prompt after Get-Location")
        terminal_key(Qt.Key.Key_Up)
        wait(lambda: terminal_text().rstrip().endswith("Get-Location"), "PowerShell history")
        terminal_key(Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: terminal_text().rstrip().endswith(">"), "cleared history input")
        terminal.send_input("Get-Locat")
        wait(lambda: terminal_text().rstrip().endswith("Get-Locat"), "tab completion input")
        terminal_key(Qt.Key.Key_Tab)
        wait(lambda: terminal_text().rstrip().endswith("Get-Location"), "PowerShell Tab completion")
        terminal_key(Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: terminal_text().rstrip().endswith(">"), "cleared tab completion input")
        terminal.send_input("3,19 | Measure-Object -Sum | Select-Object -ExpandProperty Sum\r")
        wait(lambda: "\n22\n" in terminal_text(), "PowerShell pipeline")

        event = QInputMethodEvent()
        event.setCommitString("'终端输入'")
        QApplication.sendEvent(terminal.view.focusProxy(), event)
        wait(lambda: terminal_text().rstrip().endswith("'终端输入'"), "Unicode input method")
        terminal_key(Qt.Key.Key_Return)
        wait(lambda: "\n终端输入\n" in terminal_text(), "Unicode terminal output")

        previous_columns = terminal.size[0]
        window.resize(window.width() + 150, window.height() + 50)
        wait(lambda: terminal.size[0] > previous_columns, "terminal viewer fit")
        columns = terminal.size[0]
        QTest.qWait(150)
        terminal.send_input("(Get-Host).UI.RawUI.WindowSize.Width\r")
        wait(lambda: f"\n{columns}\n" in terminal_text(), "remote PTY resized")

        original_shell = terminal.worker
        workspace.new_button.click()
        other = workspace.current_terminal()
        wait(lambda: other.live and "PS " in terminal_text(other), "second terminal tab")
        other_shell = other.worker
        terminal.send_input("$env:EASYLABSSH_PANE='first'; Write-Output ('Pane-' + $env:EASYLABSSH_PANE)\r")
        other.send_input("$env:EASYLABSSH_PANE='second'; Write-Output ('Pane-' + $env:EASYLABSSH_PANE)\r")
        wait(lambda: "\nPane-second\n" in terminal_text(other), "second terminal output")
        workspace.focus_tab(workspace.left, workspace.left.indexOf(terminal))
        wait(lambda: "\nPane-first\n" in terminal_text(), "background tab output")
        workspace.split_button.click()
        assert terminal.isVisible() and other.isVisible()
        assert workspace.left.currentWidget() is terminal and workspace.right.currentWidget() is other
        assert terminal.worker is original_shell and other.worker is other_shell
        assert "\nPane-second\n" not in terminal_text() and "\nPane-first\n" not in terminal_text(other)
        wait(lambda: terminal.size[0] < columns and other.size[0] < columns, "both PTYs fit split")
        workspace.split_button.click()
        assert workspace.right.count() == 0 and workspace.left.count() == 2
        assert workspace.current_terminal() is other
        workspace.left.tabCloseRequested.emit(workspace.left.indexOf(other))
        wait(other_shell.finished.is_set, "closed only second SSH channel")
        assert terminal.worker is original_shell and terminal.live and window.session.active

        terminal.send_input("1..300 | ForEach-Object { 'streaming'; Start-Sleep -Milliseconds 300 }\r")
        wait(lambda: terminal_text().count("\nstreaming\n") >= 2, "live terminal output")
        window.show_page(window.stack.indexOf(window.files))
        sample = local / "桌面 拖拽.txt"
        sample.write_text("drop", encoding="utf-8")
        tree = window.files.remote.tree
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(sample))])
        enter = QDragEnterEvent(QPoint(2, 2), Qt.DropAction.CopyAction, mime,
                                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        drop = QDropEvent(QPointF(2, 2), Qt.DropAction.CopyAction, mime,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        tree.dragEnterEvent(enter)
        tree.dropEvent(drop)
        assert enter.isAccepted() and drop.isAccepted()
        queue = window.files.transfer_table
        wait(lambda: queue.topLevelItemCount() and queue.topLevelItem(0).text(2) == "已完成", "GUI transfer queue")
        window.show_page(window.stack.indexOf(window.tasks))
        page.tabs.setCurrentIndex(0)
        wait(lambda: page.interpreter.count() > 0, "GUI interpreter discovery")
        page.script.setText(script)
        page.cwd.setText(workdir)
        page.args.setPlainText("测试 界面\n")
        page.start.click()
        try:
            wait(lambda: page.selected() and page.selected()["status"] == "succeeded"
                 and "测试 界面" in page.log.toPlainText(), "GUI task and live log")
        except AssertionError as error:
            raise AssertionError((page.selected(), page.form_feedback.text(), page.status.text(),
                                  page.log.toPlainText(), page.table.topLevelItemCount(),
                                  page.interpreter.currentText())) from error
        window.show_page(window.stack.indexOf(window.monitor))
        wait(lambda: window.monitor.cpu.value.text() != "—", "GUI monitor")
        assert window.monitor.devices.value.text().isdigit()
        window.show_page(window.stack.indexOf(page))
        page.tabs.setCurrentWidget(workspace)
        assert terminal.worker is original_shell and terminal.live
        terminal.focus_terminal()
        terminal_key(Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: terminal_text().rstrip().endswith(">"), "Ctrl+C returned to PowerShell")
        python = page.service.runtime.python
        terminal.send_input(f"& {ps_literal(python)} -i\r")
        wait(lambda: terminal_text().rstrip().endswith(">>>"), "Python interactive prompt")
        terminal.send_input("4 * 13\r")
        wait(lambda: "\n52\n" in terminal_text(), "Python interactive execution")
        terminal.send_input("exit()\r")
        wait(lambda: terminal_text().rstrip().endswith(">") and
             not terminal_text().rstrip().endswith(">>>"), "returned from Python to PowerShell")

        terminal.open_button.click()
        wait(lambda: terminal.worker is None, "closed terminal channel")
        assert window.session.active
        open_terminal()
        disconnected_shell = terminal.worker
        workspace.split_button.click()
        other = workspace.right.currentWidget()
        wait(lambda: other.live and "PS " in terminal_text(other), "new shell starts in split pane")
        disconnected_other = other.worker
        window.disconnect("Test SSH disconnect")
        wait(lambda: disconnected_shell.finished.is_set() and disconnected_other.finished.is_set(),
             "disconnect closed all terminal channels")
        assert workspace.left.count() == 1 and workspace.right.count() == 0
        assert not terminal.live and not terminal.open_button.isEnabled()
        window.connect(replace(profile, local_dir=str(local)), password)
        wait(lambda: window.session is not None, "GUI reconnected")
        open_terminal()
        terminal.send_input("exit 0\r")
        wait(lambda: terminal.worker is None, "PowerShell exit")
        assert "退出码 0" in terminal.status.text(), terminal.status.text()
        print("Terminal: Unicode input, history, completion, PTY resize, Python, independent tabs, "
              "split and merge, parallel transfer/task/monitor, close and reconnect", flush=True)

        page.tabs.setCurrentIndex(0)
        screenshot_root = Path(tempfile.gettempdir()) / "EasyLabSSH-ui"
        screenshot_root.mkdir(exist_ok=True)
        for page, name in ((window.files, "files"), (window.tasks, "tasks"), (window.monitor, "monitor")):
            window.show_page(window.stack.indexOf(page))
            QTest.qWait(150)
            assert window.grab().save(str(screenshot_root / (name + ".png")))
        print("GUI: verified real SSH, external drag/drop, task launch, logs and hardware display", flush=True)
    finally:
        window.close()
        assert window.workers.pool.waitForDone(15000)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--conda", metavar="PYTHON_VERSION")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--host", help="Windows OpenSSH host name or IP address")
    parser.add_argument("--user", help="SSH account")
    parser.add_argument("--port", type=int, help="SSH port (default 22 for a new connection)")
    parser.add_argument("--saved-login", action="store_true", help="Use a matching saved EasyLabSSH login")
    args = parser.parse_args()
    store = ProfileStore()
    hosts = store.known_hosts
    if args.saved_login:
        matches = [entry for entry in store.load()
                   if (not args.host or entry.host.casefold() == args.host.casefold())
                   and (not args.user or entry.user == args.user)
                   and (args.port is None or entry.port == args.port)]
        if len(matches) != 1:
            parser.error("Select one saved login with --host, --user and optionally --port")
        profile = matches[0]
        password = store.password(profile)
        if not password:
            parser.error("No password stored for this login")
    else:
        if not args.user or not args.host:
            parser.error("Provide --host and --user, or use --saved-login")
        profile = Profile(host=args.host, user=args.user, port=args.port if args.port is not None else 22)
        password = getpass.getpass("SSH password: ")
    session = Session.connect(profile, password, hosts)
    workdir = posixpath.join(session.home, "EasyLabSSH-test-" + uuid4().hex[:10] + " 终端'测试")
    path = windows_path(workdir)
    service = None
    try:
        FileService(session).mkdir(True, session.home, posixpath.basename(workdir))
        session.close()
        profile = replace(profile, workdir=path)
        session = Session.connect(profile, password, hosts)
        files = FileService(session)
        hardware = MonitorService(session).read()
        assert hardware["cpu"]["name"] and hardware["memory"]["total"] > 0, hardware
        assert hardware["ssh"]["devices"] >= 1 and hardware["ssh"]["sessions"] >= 1, hardware
        assert hardware["disks"], hardware
        print("Monitor:", hardware["cpu"], hardware["gpu"], hardware["ssh"], flush=True)
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp)
            source = local / "传输 样本"
            source.mkdir()
            payload = source / "数据.bin"
            payload.write_bytes(b"0123456789abcdef" * 100000)
            digest = hashlib.sha256(payload.read_bytes()).digest()
            progress = []
            try:
                files.transfer(True, str(source), workdir, lambda *p: progress.append(p),
                               lambda: bool(progress and progress[-1][0]))
            except TransferCancelled:
                assert not files.list(True, workdir)[1], "Cancellation left a partial file"
            else:
                raise AssertionError("Transfer failed to honor cancellation")
            remote = files.transfer(True, str(source), workdir, lambda *p: progress.append(p), lambda: False)
            assert progress[-1] == (payload.stat().st_size, payload.stat().st_size)
            files.rename(True, remote, "往返")
            remote = posixpath.join(workdir, "往返")
            downloaded = files.transfer(False, remote, tmp, lambda *_: None, lambda: False)
            assert hashlib.sha256((Path(downloaded) / payload.name).read_bytes()).digest() == digest
            try:
                files.transfer(False, remote, tmp, lambda *_: None, lambda: False)
            except FileExistsError:
                pass
            else:
                raise AssertionError("Transfer overwrote target")
            files.delete(True, [remote])
            assert not any(row.name == "往返" for row in files.list(True, workdir)[1])
            print("SFTP: Unicode paths, rename, upload/download digest, collision and delete passed", flush=True)
            script = local / "后台 测试.py"
            script.write_text(
                "import pathlib,sys,time\n"
                "print('启动', repr(sys.argv[1:]), flush=True)\n"
                "time.sleep(16)\n"
                "pathlib.Path('completed.marker').write_text('done')\n"
                "print('完成', flush=True)\n",
                encoding="utf-8",
            )
            remote_script = files.transfer(True, str(script), workdir, lambda *_: None, lambda: False)
            service = TaskService(session)
            runtime = service.prepare()
            assert any(env["python"].lower() == runtime.python.lower() for env in service.environments())
            task = service.start(runtime.python, remote_script, path, ["with space", "科研", 'a"b', ""])
            assert wait_for(service, task["id"], {"running"}, 30)["status"] == "running", task
            offset, live = service.log(task["id"], 0)
            assert "启动" in live.decode(), live
            assert b'with space' in live and b'a"b' in live and b", '']" in live, live
            session.close()
            time.sleep(17)
            session = Session.connect(profile, password, hosts)
            service = TaskService(session)
            row = wait_for(service, task["id"], {"succeeded"}, 30)
            assert row["status"] == "succeeded" and row["exit_code"] == 0, row
            _, tail = service.log(task["id"], offset)
            assert "完成" in tail.decode(), tail
            print("Task: live UTF-8 logs, literal arguments and completed while disconnected", flush=True)
            script = local / "stop_tree.py"
            script.write_text(
                "import subprocess,sys,time\n"
                "child=subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(120)'])\n"
                "print(child.pid, flush=True)\n"
                "time.sleep(120)\n",
                encoding="utf-8",
            )
            remote_script = FileService(session).transfer(
                True, str(script), workdir, lambda *_: None, lambda: False)
            task = service.start(runtime.python, remote_script, path, [])
            assert wait_for(service, task["id"], {"running"}, 30)["status"] == "running", task
            _, live = service.log(task["id"], 0)
            child = int(live.strip())
            service.stop(task["id"])
            row = wait_for(service, task["id"], {"stopped"}, 30)
            assert row["status"] == "stopped", row
            alive = session.json(f"[bool](Get-Process -Id {child} -ErrorAction SilentlyContinue) | ConvertTo-Json")
            assert not alive, child
            print("Task: stopped process tree including spawned Python child", flush=True)
            quick = local / "quick.py"
            quick.write_text("import sys\nprint(sys.executable, repr(sys.argv[1:]), flush=True)\n"
                             "raise SystemExit(7 if '--fail' in sys.argv else 0)\n", encoding="utf-8")
            quick_remote = FileService(session).transfer(
                True, str(quick), workdir, lambda *_: None, lambda: False)
            failed_task = service.start(runtime.python, quick_remote, path, ["--fail"])
            row = wait_for(service, failed_task["id"], {"failed"}, 25)
            assert row["status"] == "failed" and row["exit_code"] == 7, row
            if args.conda:
                task = service.create_environment("testenv", args.conda)
                row = wait_for(service, task["id"], {"succeeded"}, 420)
                _, log = service.log(task["id"], 0)
                assert row["status"] == "succeeded", (row, log.decode("utf-8", "replace")[-3500:])
                match = next(env for env in service.environments() if env["name"] == "testenv")
                argv = session.execute_powershell(f"& {ps_literal(match['python'])} --version")
                assert argv.startswith("Python " + args.conda), argv
                env_task = service.start(match["python"], quick_remote, path, ["conda-check"])
                row = wait_for(service, env_task["id"], {"succeeded"}, 25)
                _, log = service.log(env_task["id"], 0)
                assert row["status"] == "succeeded" and match["python"] in log.decode("utf-8"), (row, log)
                print("Conda: created environment and validated interpreter:", argv, flush=True)
            if args.gui:
                check_gui(profile, password, local, path, quick_remote)
    finally:
        if not session.active:
            session = Session.connect(profile, password, hosts)
        if service and service.runtime:
            if not session.active or service.session is not session:
                service = TaskService(session)
            for row in service.list():
                if row["status"] not in TERMINAL:
                    service.stop(row["id"])
                    wait_for(service, row["id"], TERMINAL, 30)
        files = FileService(session)
        files.delete(True, [workdir])
        if service and service.runtime:
            files.delete(True, [service.runtime.root])
        session.close()


if __name__ == "__main__":
    main()
