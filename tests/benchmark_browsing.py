"""Windows-only, offscreen browsing benchmark. Point PYTHONPATH at the revision's src.

Both ends of the SSH connection are in this process. Only the ephemeral client
key can run the benchmark's PowerShell commands. No profiles are read.
"""

import argparse
import math
import os
import queue
import socket
import statistics
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import paramiko
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from easylabssh.files import FileService
from easylabssh.paths import sftp_path, windows_path
from easylabssh.ssh import Session
from easylabssh.storage import Profile
from easylabssh.ui.files import Browser
from easylabssh.ui.workers import Workers


class LocalFiles(paramiko.SFTPServerInterface):
    def __init__(self, server):
        super().__init__(server)
        self.root = server.root

    def list_folder(self, path):
        base = Path(windows_path(path))
        if not base.resolve().is_relative_to(self.root):
            return paramiko.SFTP_PERMISSION_DENIED
        with os.scandir(base) as scan:
            return [paramiko.SFTPAttributes.from_stat(i.stat(follow_symlinks=False), i.name) for i in scan]

    def canonicalize(self, path):
        if path == ".":
            return sftp_path(str(self.root / "a"))
        return super().canonicalize(path)


class Loopback(paramiko.ServerInterface):
    def __init__(self, root, key):
        self.root = root
        self.key = key

    def get_allowed_auths(self, username):
        return "publickey"

    def check_auth_publickey(self, username, key):
        return paramiko.AUTH_SUCCESSFUL if key == self.key else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return (
            paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        )

    def check_channel_exec_request(self, channel, command):
        prefix = b"powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand "
        if not command.startswith(prefix):
            return False
        threading.Thread(target=run_powershell, args=(channel, command[len(prefix) :]), daemon=True).start()
        return True


class DelayedSocket:
    """Queue outbound data so packets in flight overlap, including pipelined reads."""

    def __init__(self, sock, rtt):
        self.sock = sock
        self.delay = rtt / 2000
        self.q = queue.Queue()
        threading.Thread(target=self.writer, daemon=True).start()

    def __getattr__(self, name):
        return getattr(self.sock, name)

    def writer(self):
        while (pair := self.q.get()) is not None:
            deadline, data = pair
            time.sleep(max(0, deadline - time.monotonic()))
            try:
                self.sock.sendall(data)
            except OSError:
                return

    def send(self, data):
        self.q.put((time.monotonic() + self.delay, data))
        return len(data)

    def close(self):
        self.q.put(None)
        self.sock.close()


def run_powershell(channel, encoded):
    def feed():
        try:
            while data := channel.recv(65536):
                proc.stdin.write(data)
                proc.stdin.flush()
        except OSError:
            pass
        finally:
            proc.stdin.close()

    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [
        executable,
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-EncodedCommand",
        encoded.decode("ascii"),
    ]
    with (
        channel,
        subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, SSH_CONNECTION="192.0.2.10 50100 192.0.2.1 22"),
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as proc,
    ):
        threading.Thread(target=feed, daemon=True).start()
        while data := proc.stdout.read1(65536):
            channel.sendall(data)
        channel.send_exit_status(proc.wait())


@contextmanager
def pair(root, rtt, files=LocalFiles):
    a, b = socket.socketpair()
    if rtt:
        a, b = DelayedSocket(a, rtt), DelayedSocket(b, rtt)
    with paramiko.Transport(a) as server, paramiko.Transport(b) as client:
        key = paramiko.ECDSAKey.generate()
        user_key = paramiko.ECDSAKey.generate()
        server.add_server_key(key)
        server.set_subsystem_handler("sftp", paramiko.SFTPServer, files)
        server.start_server(event=threading.Event(), server=Loopback(root, user_key))
        client.connect(hostkey=key, username="benchmark", pkey=user_key)
        session = Session(SimpleNamespace(get_transport=lambda: client, close=client.close), Profile())
        session.home = sftp_path(str(root / "a"))
        try:
            yield session
        finally:
            session.close()


class Sandbox(FileService):
    def remote_drives(self):
        # Time a real drive query, then show two deterministic temporary trees.
        if not super().remote_drives():
            raise RuntimeError("Drive enumeration failed")
        return ["C:\\", "D:\\"]

    def resolve_remote(self, value):
        if value in ("C:\\", "D:\\"):
            root = Path(windows_path(self.session.home)).parent
            return sftp_path(str(root / ("a" if value[0] == "C" else "b")))
        return super().resolve_remote(value)


def benchmark(tmp, count, rtt):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication([])
    app.setStyle("Fusion")
    workers = Workers()
    timings = {}
    browser = Browser(workers, True)
    browser.show()
    jump = browser.jump

    def sample(label, trigger, complete):
        start = time.perf_counter()
        trigger()
        while not complete():
            app.processEvents()
            if time.perf_counter() > start + 20:
                raise TimeoutError((label, browser.message.text(), jump.status.text()))
            time.sleep(0.001)
        app.processEvents()
        elapsed = (time.perf_counter() - start) * 1000
        timings.setdefault(label, []).append(round(elapsed, 2))

    root = Path(tmp).resolve() / "O'Brien [实验]"
    for letter in ("a", "b"):
        folder = root / letter
        (folder / "000" / "child").mkdir(parents=True)
        for i in range(1, 16):
            (folder / f"{i:03}").mkdir()
        for i in range(112):
            (folder / f"{i:03}.txt").touch()
        subprocess.run(["attrib", "+H", str(folder / "015")], check=True)

    def bind(session):
        service = Sandbox(session)
        sample("cold", lambda: browser.bind(service, session.home), lambda: browser.ready)
        assert browser.message.text() == "127 项 · 已隐藏 1 项"

    for _ in range(count - 1):
        with pair(root, rtt) as session:
            bind(session)
            browser.bind(None)
    with pair(root, rtt) as session:
        bind(session)
        for _ in range(count):
            sample("refresh", browser.refresh.click, lambda: browser.ready)
            sample("open", browser.quick.click, lambda: jump.folders.topLevelItemCount() == 15)
            drive = jump.places.item(1 - jump.places.currentRow())
            QTest.mouseMove(jump.search, jump.search.rect().center())
            app.processEvents()
            sample(
                "hover",
                lambda: QTest.mouseMove(jump.places.viewport(), jump.places.visualItemRect(drive).center()),
                lambda: jump.places.currentItem() == drive and jump.folders.topLevelItemCount() == 15,
            )
            first = jump.folders.topLevelItem(0)
            sample(
                "expand",
                lambda: first.setExpanded(True),
                lambda: first.childCount() == 1 and first.child(0).text(0) == "child",
            )
            jump.hide()
            app.processEvents()
        browser.close()
        assert workers.pool.waitForDone(3000)
    for i in range(1200):
        (folder / f"local{i:04}.txt").touch()
    local = FileService()
    for _ in range(count):
        sample("local_scan", lambda: local.list(False, str(folder)), lambda: True)
    for name, values in timings.items():
        print(
            name,
            "med",
            round(statistics.median(values), 2),
            "p95",
            sorted(values)[math.ceil(len(values) * 0.95) - 1],
            values,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--rtt-ms", type=float, default=0)
    args = parser.parse_args()
    if args.rounds < 1 or not 0 <= args.rtt_ms <= 500:
        parser.error("Use at least one round and 0–500 ms RTT.")
    with tempfile.TemporaryDirectory() as tmp:
        benchmark(tmp, args.rounds, args.rtt_ms)
