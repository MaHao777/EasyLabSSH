import base64
import hashlib
import json
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

import paramiko

from .directory_metadata import DirectoryMetadata
from .paths import remote_path, windows_path


class UnknownHost(paramiko.SSHException):
    def __init__(self, hostname, key):
        self.hostname = hostname
        self.key = key
        digest = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
        self.fingerprint = "SHA256:" + digest
        super().__init__(f"{hostname} · {key.get_name()} · {self.fingerprint}")


class AskHostPolicy(paramiko.MissingHostKeyPolicy):
    def missing_host_key(self, client, hostname, key):
        raise UnknownHost(hostname, key)


def ps_literal(value):
    # Windows PowerShell also treats typographic single quotes as delimiters.
    return "'" + "".join(c * 2 if c in "'\u2018\u2019\u201a\u201b" else c for c in str(value)) + "'"


def remote_error(data):
    detail = data.decode("utf-8", "replace").strip()
    if detail.startswith("#< CLIXML"):
        try:
            root = ET.fromstring(detail.split("\n", 1)[1])
            for entry in root:
                if entry.get("S") == "Error" and entry.text:
                    return entry.text.replace("_x000D__x000A_", "\n").strip()
        except (IndexError, ET.ParseError):
            pass
    return detail[:3000]


class Session:
    def __init__(self, client, profile):
        self.client = client
        self.profile = profile
        self._closed = threading.Event()
        self.directory_metadata = DirectoryMetadata(self._channel)
        self.home = None

    @classmethod
    def connect(cls, profile, password, known_hosts):
        client = paramiko.SSHClient()
        client.load_system_host_keys()
        for path in (Path.home() / ".ssh" / "known_hosts", known_hosts):
            if path.is_file():
                client.load_host_keys(str(path))
        client.set_missing_host_key_policy(AskHostPolicy())
        session = cls(client, profile)
        try:
            client.connect(profile.host, profile.port, username=profile.user,
                           password=password or None, timeout=8, banner_timeout=8,
                           auth_timeout=12, channel_timeout=10, allow_agent=not password,
                           look_for_keys=not password)
            client.get_transport().set_keepalive(20)
            session._resolve_home()
            return session
        except BaseException:
            session.close()
            raise

    @property
    def active(self):
        transport = self.client.get_transport()
        return not self._closed.is_set() and transport is not None and transport.is_active()

    def _channel(self, timeout=12):
        transport = self.client.get_transport()
        if self._closed.is_set() or not transport or not transport.is_active():
            raise ConnectionError("SSH 已断开，请重新连接。")
        channel = transport.open_session(timeout=timeout)
        channel.settimeout(timeout)
        return channel

    def _resolve_home(self):
        with self.sftp(warm_metadata=True) as sftp:
            self.home = sftp.normalize(".")

    def _warm_metadata(self):
        try:
            self.directory_metadata.warm_up()
        except (OSError, EOFError, paramiko.SSHException):
            # An optional channel must never determine whether login succeeds.
            # DirectoryMetadata already handles retries and the fallback period.
            pass

    @contextmanager
    def sftp(self, *, warm_metadata=False):
        with self._channel() as channel:
            if warm_metadata:
                # Reserve the required SFTP channel first on session-limited hosts.
                threading.Thread(target=self._warm_metadata, daemon=True).start()
            deadline = threading.Timer(12, channel.close)
            deadline.daemon = True
            deadline.start()
            try:
                channel.invoke_subsystem("sftp")
                client = paramiko.SFTPClient(channel)
            finally:
                deadline.cancel()
            with client:
                yield client

    def open_terminal(self, columns, rows):
        try:
            workdir = windows_path(remote_path(self.profile.workdir, self.home))
        except ValueError:
            workdir = ""
        source = (
            "[Console]::InputEncoding=[Text.UTF8Encoding]::new($false);"
            "[Console]::OutputEncoding=[Console]::InputEncoding;"
            "$OutputEncoding=[Console]::OutputEncoding;"
            f"try {{Set-Location -LiteralPath {ps_literal(workdir)} -ErrorAction Stop}} "
            "catch {Set-Location -LiteralPath $HOME}"
        )
        encoded = base64.b64encode(source.encode("utf-16-le")).decode("ascii")
        command = "powershell.exe -NoLogo -NoExit -OutputFormat Text -EncodedCommand " + encoded
        timeout = 10
        try:
            channel = self._channel(timeout)
        except (paramiko.SSHException, OSError) as error:
            if not self.active:
                raise ConnectionError("SSH 连接已中断。") from error
            raise RuntimeError(f"无法打开 SSH 终端通道：{error}") from error

        expired = threading.Event()

        def expire():
            expired.set()
            channel.close()

        deadline = threading.Timer(timeout, expire)
        deadline.daemon = True
        deadline.start()
        stage = "服务器拒绝了伪终端请求。"
        try:
            channel.get_pty(term="xterm-256color", width=columns, height=rows)
            stage = "无法启动服务器上的交互式 PowerShell。"
            channel.set_combine_stderr(True)
            channel.exec_command(command)
            channel.settimeout(0.25)
        except (paramiko.SSHException, OSError) as error:
            channel.close()
            if expired.is_set():
                raise TimeoutError("打开交互终端超时。") from error
            if not self.active:
                raise ConnectionError("SSH 连接已中断。") from error
            raise RuntimeError(stage) from error
        finally:
            deadline.cancel()
        if expired.is_set():
            raise TimeoutError("打开交互终端超时。")
        return channel

    def execute_powershell(self, source, timeout=25):
        prefix = (
            "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';"
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        )
        encoded = base64.b64encode((prefix + source).encode("utf-16-le")).decode()
        command = "powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand " + encoded
        if len(command) > 8000:
            raise ValueError("远程查询命令超过 Windows OpenSSH 命令长度限制。")
        output, errors = bytearray(), bytearray()
        expires = time.monotonic() + timeout
        with self._channel() as channel:
            deadline = threading.Timer(timeout, channel.close)
            deadline.daemon = True
            deadline.start()
            try:
                channel.exec_command(command)
                while True:
                    if channel.recv_ready():
                        output.extend(channel.recv(65536))
                    if channel.recv_stderr_ready():
                        errors.extend(channel.recv_stderr(65536))
                    if len(output) + len(errors) > 8 * 1024 * 1024:
                        raise RuntimeError("远程响应超过 8 MiB。")
                    if channel.exit_status_ready() and not (channel.recv_ready() or channel.recv_stderr_ready()):
                        code = channel.recv_exit_status()
                        break
                    if time.monotonic() >= expires:
                        raise TimeoutError("远程命令超时。")
                    time.sleep(0.02)
            finally:
                deadline.cancel()
        if code == -1 and time.monotonic() >= expires:
            raise TimeoutError("远程命令超时。")
        if code:
            detail = remote_error(errors)
            raise RuntimeError(detail or f"远程命令失败（退出码 {code}）。")
        return output.decode("utf-8-sig", "replace").strip()

    def json(self, source, timeout=25):
        return json.loads(self.execute_powershell(source, timeout))

    def close(self):
        self._closed.set()
        self.client.close()
        self.directory_metadata.close()
