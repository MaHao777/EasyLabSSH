"""Windows loopback benchmark for large listings, post-authentication setup and live log polls."""
import argparse
import json
import math
import os
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import paramiko
from PySide6.QtWidgets import QApplication

from benchmark_browsing import LocalFiles, pair
from easylabssh.files import Entry, FileService
from easylabssh.paths import sftp_path, windows_path
from easylabssh.remote import task_state
from easylabssh.tasks import Runtime, TaskService
from easylabssh.ui.files import Browser
from easylabssh.ui.theme import apply_theme
from easylabssh.ui.workers import Workers


class RequestFiles(LocalFiles):
    """Support the previous client's publication of single-use JSON requests."""

    def request(self, path):
        target = Path(windows_path(path)).resolve()
        if target.parent != self.root / "requests" or not re.fullmatch(
            r"[a-f0-9]{32}\.json(\.[a-f0-9]{32}\.tmp)?", target.name
        ):
            raise ValueError("Expected a temporary request path")
        return target

    def open(self, path, flags, attr):
        handle = paramiko.SFTPHandle(flags)
        handle.writefile = self.request(path).open("xb")
        return handle

    def rename(self, oldpath, newpath):
        self.request(oldpath).rename(self.request(newpath))
        return paramiko.SFTP_OK

    def remove(self, path):
        self.request(path).unlink(missing_ok=True)
        return paramiko.SFTP_OK


def benchmark(root, rounds, rtt):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication([])
    app.setStyle("Fusion")
    apply_theme("light")
    workers = Workers()
    browser = Browser(workers, True)
    browser.resize(690, 455)
    browser.show()
    app.processEvents()
    timings = {}

    def record(name, start):
        timings.setdefault(name, []).append(round((time.perf_counter() - start) * 1000, 2))

    def display(service, path):
        browser.bind(service, path)
        assert workers.pool.waitForDone(15000)
        app.processEvents()
        assert browser.ready, browser.message.text()
        browser.tree.viewport().repaint()

    # Already scanned and sorted. Measure UI delivery, layout and first paint.
    items = [Entry(f"test{i:05}.bin", f"/E:/test{i:05}.bin", False, 1024 + i, 1700000000)
             for i in range(20000)]
    source = SimpleNamespace(list=lambda remote, path: (path, items))
    for _ in range(rounds):
        start = time.perf_counter()
        display(source, "/E:/")
        record("paint_20k", start)
        model = browser.tree.model()
        assert model.rowCount() == len(items)
        browser.tree.scrollToBottom()
        app.processEvents()
        assert model.index(19999, 0).data() == items[-1].name
    browser.bind(None)

    home = root / "a"
    home.mkdir()
    for i in range(128):
        (home / f"sample{i}.txt").touch()
    for _ in range(rounds):
        with pair(root, rtt) as session:
            session.home = None
            start = time.perf_counter()
            if hasattr(session, "_resolve_home"):
                session._resolve_home()
            else:
                with session.sftp() as sftp:
                    session.home = sftp.normalize(".")
            record("home", start)
            display(FileService(session), session.home)
            record("home_and_first_view", start)
            assert browser.message.text() == "128 项"
            browser.bind(None)
    browser.close()

    (root / "requests").mkdir()
    job = root / "ip-jobs" / uuid4().hex
    job.mkdir(parents=True)
    pid = os.getpid()
    now = time.time()
    task_state.write_json(job / "state.json", {
        "id": job.name, "status": "running", "kind": "python", "source_ip": "192.0.2.10",
        "runner": {"pid": pid, "identity": task_state.process_identity(pid)},
        "created_at": now, "updated_at": now, "name": "sample.py", "cwd": str(root),
    })
    agent = Path(task_state.__file__).with_name("agent.py")
    with pair(root, rtt, RequestFiles) as session:
        service = TaskService(session)
        service.runtime = Runtime(sys.executable, "", str(root), sftp_path(str(root)), str(agent))
        offset = 0
        for i in range(rounds):
            data = (f"{i} 训练进度\n" * 512).encode()
            with (job / "output.log").open("ab") as log:
                log.write(data)
            start = time.perf_counter()
            if hasattr(service, "poll"):
                rows, chunk = service.poll(job.name, offset)
            else:
                rows = service.list()
                chunk = service.log(job.name, offset)
            record("list_and_log", start)
            assert rows[0]["id"] == job.name and rows[0]["status"] == "running"
            assert chunk == (offset + len(data), data)
            offset += len(data)
        assert not list((root / "requests").iterdir())

    for name, values in timings.items():
        print(json.dumps(dict(operation=name, median_ms=statistics.median(values),
                              p95_ms=sorted(values)[math.ceil(rounds * .95) - 1], samples=values)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--rtt-ms", type=float, default=20)
    args = parser.parse_args()
    if args.rounds < 1 or not 0 <= args.rtt_ms <= 500:
        parser.error("Use at least one round and 0–500 ms RTT.")
    with tempfile.TemporaryDirectory() as tmp:
        benchmark(Path(tmp).resolve(), args.rounds, args.rtt_ms)
