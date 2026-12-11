import socket
import threading
from queue import Empty, Full, Queue


CHUNK_SIZE = 32 * 1024


class TerminalWorker(threading.Thread):
    """Own one SSH channel and exchange bounded byte queues with the UI."""

    def __init__(self, session, columns, rows):
        super().__init__(name="EasyLabSSH terminal", daemon=True)
        self.session = session
        self.size = (columns, rows)
        self.connected = threading.Event()
        self.finished = threading.Event()
        self.cancelled = threading.Event()
        self.output = Queue(maxsize=8)
        self.input = Queue(maxsize=32)
        self.message = "交互终端已关闭。"

    def send(self, data):
        if len(data) > 64 * 1024:
            return False
        try:
            self.input.put_nowait(data)
        except Full:
            return False
        return True

    def run(self):
        try:
            columns, rows = self.size
            with self.session.open_terminal(columns, rows) as channel:
                if not self.cancelled.is_set():
                    self.connected.set()
                    self.exchange(channel, (columns, rows))
        except Exception as error:
            if not self.cancelled.is_set():
                self.message = str(error) or "交互终端连接失败。"
        finally:
            if not self.session.active:
                self.message = "SSH 连接已中断。"
            self.finished.set()

    def exchange(self, channel, size):
        pending = b""
        while not self.cancelled.is_set():
            progressed = False
            if channel.recv_ready():
                if not self.output.full():
                    self.output.put_nowait(channel.recv(CHUNK_SIZE))
                    progressed = True
            elif (channel.closed or channel.eof_received) and channel.exit_status_ready():
                code = channel.recv_exit_status()
                self.message = (f"PowerShell 已退出（退出码 {code}）。" if code >= 0
                                else "服务器已结束终端会话。")
                return
            if not channel.closed and not channel.eof_received:
                new_size = self.size
                if new_size != size:
                    channel.resize_pty(*new_size)
                    size = new_size
                if not pending:
                    try:
                        pending = self.input.get_nowait()
                    except Empty:
                        pass
                if pending and channel.send_ready():
                    try:
                        sent = channel.send(pending[:CHUNK_SIZE])
                    except socket.timeout:
                        sent = 0
                    if sent:
                        pending = pending[sent:]
                        progressed = True
            if not progressed:
                self.cancelled.wait(0.015)
