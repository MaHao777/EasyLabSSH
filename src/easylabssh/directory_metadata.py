"""Read Windows attributes missing from SFTP, over a session-local SSH channel."""
import base64
import json
import threading
from contextlib import contextmanager
from time import monotonic

# Only two operations. A blank line asks for drives. Other lines contain a
# UTF-8 path encoded as base64, never PowerShell source or wildcard patterns.
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
while ($null -ne ($line = [Console]::ReadLine())) {
    try {
        if ($line.Length -eq 0) {
            $names = @([IO.DriveInfo]::GetDrives() | Where-Object IsReady | ForEach-Object Name)
        } else {
            $path = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line))
            $names = @(Get-ChildItem -LiteralPath $path -Force -Attributes Hidden,System | ForEach-Object Name)
        }
        [Console]::WriteLine((ConvertTo-Json -InputObject $names -Compress))
    } catch {
        [Console]::WriteLine('null')
    }
}
"""
COMMAND = ("powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand "
           + base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii"))
MAX_REPLY = 8 * 1024 * 1024
TIMEOUT = 8
IDLE_SECONDS = 60


def checked_names(names):
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("无法读取 Windows 目录属性。")
    return names


class DirectoryMetadata:
    def __init__(self, open_channel):
        self._open_channel = open_channel
        self._lock = threading.Lock()
        self._channel = None
        self._idle = None
        self._retry_at = 0

    def _discard(self):
        if self._idle:
            self._idle.cancel()
            self._idle = None
        if self._channel:
            self._channel.close()
            self._channel = None

    def close(self):
        with self._lock:
            self._discard()

    def warm_up(self):
        # Launch the fixed script but don't enumerate drives or read any path.
        # The first query takes the same lock and supplies the first input line.
        with self._request():
            pass

    def _expire(self):
        with self._lock:
            if self._idle is threading.current_thread():
                self._discard()

    @contextmanager
    def _request(self):
        # Only one outstanding request. Never reuse a channel after a partial
        # write, a truncated reply or a timeout (including exec_command).
        with self._lock:
            if monotonic() < self._retry_at:
                raise ConnectionError("暂时使用单次目录查询。")
            if self._idle:
                self._idle.cancel()
                self._idle = None
            deadline = None
            try:
                start = self._channel is None or self._channel.closed
                if start:
                    self._channel = self._open_channel(TIMEOUT)
                channel = self._channel
                deadline = threading.Timer(TIMEOUT, channel.close)
                deadline.daemon = True
                deadline.start()
                if start:
                    channel.set_combine_stderr(True)
                    channel.exec_command(COMMAND)
                yield channel
            except Exception:
                self._retry_at = monotonic() + 30
                self._discard()
                raise
            finally:
                if deadline:
                    deadline.cancel()
            self._idle = threading.Timer(IDLE_SECONDS, self._expire)
            self._idle.daemon = True
            self._idle.start()

    def query(self, path=None):
        request = base64.b64encode(path.encode("utf-8")) if path else b""
        with self._request() as channel:
            channel.sendall(request + b"\n")
            data = bytearray()
            while not data.endswith(b"\n"):
                chunk = channel.recv(65536)
                if not chunk:
                    raise EOFError("目录属性通道已关闭。")
                data.extend(chunk)
                if len(data) > MAX_REPLY:
                    raise ValueError("目录属性响应超过 8 MiB。")
            names = json.loads(data.decode("utf-8-sig"))
            if names is not None:
                return checked_names(names)
        # A well-framed error applies to one path, not the channel.
        raise PermissionError("无法读取 Windows 目录属性。")
