import base64
import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import paramiko
import pytest

from easylabssh.directory_metadata import COMMAND, DirectoryMetadata
from easylabssh.ssh import Session, ps_literal
from easylabssh.storage import Profile


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell and file attributes")
def test_powershell_returns_only_names_for_multiple_literal_paths(tmp_path):
    folder = tmp_path / "测试 [abc] O'Brien ’; $data"
    folder.mkdir()
    for name, attribute in [("hidden", "+H"), ("系统", "+S")]:
        (folder / name).mkdir()
        subprocess.run(["attrib", attribute, str(folder / name)], check=True)
    (folder / "visible").touch()
    requests = [folder, tmp_path / "missing", tmp_path, folder]
    data = b"".join(base64.b64encode(str(path).encode()) + b"\n" for path in requests)
    result = subprocess.run(COMMAND, input=data, capture_output=True, timeout=10, check=True)
    first, missing, empty, last = map(json.loads, result.stdout.splitlines())
    assert sorted(first) == ["hidden", "系统"]
    assert missing is None and empty == [] and last == first


class Channel:
    def __init__(self, *chunks):
        self.closed = False
        self.sent = []
        self.commands = []
        self.chunks = iter(chunks)

    def exec_command(self, command):
        self.commands.append(command)

    def set_combine_stderr(self, enabled):
        assert enabled

    def settimeout(self, timeout):
        assert timeout > 0

    def sendall(self, data):
        assert not self.closed
        self.sent.append(data)

    def recv(self, size):
        return next(self.chunks)

    def close(self):
        self.closed = True


def test_reuses_only_the_channel_and_never_inserts_a_path_in_the_script():
    channel = Channel(b'["C:\\\\"]\r\n', b'["', '文件"]\r\n'.encode(), b"[]\n")
    metadata = DirectoryMetadata(lambda timeout: channel)
    path = "C:\\O'Brien ’; $x [abc]\nnext"
    try:
        assert metadata.query() == ["C:\\"]
        assert metadata.query(path) == ["文件"]
        assert metadata.query(path) == []
        assert channel.commands == [COMMAND]
        encoded = base64.b64encode(path.encode()) + b"\n"
        assert channel.sent == [b"\n", encoded, encoded]
    finally:
        metadata.close()
    assert channel.closed


def test_concurrent_queries_cannot_consume_each_others_replies():
    first_started = threading.Event()
    release = threading.Event()
    channel = Channel(b'["a"]\n', b'["b"]\n')
    receive = channel.recv

    def blocked(size):
        first_started.set()
        assert release.wait(2)
        return receive(size)

    channel.recv = blocked
    metadata = DirectoryMetadata(lambda timeout: channel)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(metadata.query, "C:\\a")
            assert first_started.wait(2)
            second = pool.submit(metadata.query, "C:\\b")
            assert len(channel.sent) == 1
            release.set()
            assert first.result() == ["a"]
            assert second.result() == ["b"]
    finally:
        metadata.close()


@pytest.mark.parametrize("reply", [b"", b"bad json\n", b"[{}]\n", b"[]\n[]\n", b"0123456789\n"])
def test_broken_channel_is_discarded_and_not_retried_on_every_hover(monkeypatch, reply):
    from easylabssh import directory_metadata

    monkeypatch.setattr(directory_metadata, "MAX_REPLY", 10)
    first, second = Channel(reply), Channel(b"[]\n")
    channels = iter([first, second])
    metadata = DirectoryMetadata(lambda timeout: next(channels))
    try:
        with pytest.raises((EOFError, ValueError)):
            metadata.query("E:\\")
        assert first.closed
        with pytest.raises(OSError):
            metadata.query("E:\\")
        assert not second.commands
        monkeypatch.setattr(directory_metadata, "monotonic", lambda: float("inf"))
        assert metadata.query("E:\\") == []
    finally:
        metadata.close()


def test_path_error_does_not_break_the_next_request():
    channel = Channel(b"null\n", b'["valid"]\n')
    metadata = DirectoryMetadata(lambda timeout: channel)
    try:
        with pytest.raises(PermissionError):
            metadata.query("D:\\unavailable")
        assert metadata.query("C:\\") == ["valid"]
        assert channel.commands == [COMMAND]
    finally:
        metadata.close()


def test_idle_expiry_releases_only_the_previous_channel(monkeypatch):
    from easylabssh import directory_metadata

    monkeypatch.setattr(directory_metadata, "IDLE_SECONDS", 0.02)
    closed = threading.Event()
    first = Channel(b'["first"]\n')
    first.close = closed.set
    second = Channel(b'["second"]\n')
    channels = iter([first, second])
    metadata = DirectoryMetadata(lambda timeout: next(channels))
    try:
        assert metadata.query("C:\\") == ["first"]
        assert closed.wait(2)
        assert metadata.query("C:\\") == ["second"]
    finally:
        metadata.close()
    assert second.closed


def test_deadline_aborts_a_stalled_channel(monkeypatch):
    from easylabssh import directory_metadata

    monkeypatch.setattr(directory_metadata, "TIMEOUT", 0.02)
    closed = threading.Event()
    channel = Channel()
    channel.close = closed.set

    def stalled(size):
        assert closed.wait(2)
        return b""

    channel.recv = stalled
    metadata = DirectoryMetadata(lambda timeout: channel)
    with pytest.raises(EOFError):
        metadata.query()
    assert closed.is_set()


def test_one_shot_literals_quote_all_single_quote_delimiters():
    assert ps_literal("x'‘’‚‛$y") == "'x''‘‘’’‚‚‛‛$y'"


@pytest.mark.parametrize("allow_channel", [True, False])
def test_login_reserves_sftp_before_background_metadata_start(tmp_path, monkeypatch, allow_channel):
    client = MagicMock()
    wire = client.get_transport.return_value
    sftp_channel = MagicMock()
    sftp = MagicMock()
    sftp.__enter__.return_value = sftp
    started, release = threading.Event(), threading.Event()
    channel = Channel(b'["hidden"]\n')
    original = channel.exec_command

    def start(command):
        original(command)
        started.set()
        assert release.wait(3)

    def open_session(timeout):
        if wire.open_session.call_count == 1:
            return sftp_channel
        if not allow_channel:
            started.set()
            raise paramiko.SSHException("channel limit")
        return channel

    def normalize(path):
        assert path == "." and started.wait(2)
        return "/C:/home"

    channel.exec_command = start
    wire.open_session.side_effect = open_session
    sftp.normalize.side_effect = normalize
    monkeypatch.setattr(paramiko, "SSHClient", lambda: client)
    monkeypatch.setattr(paramiko, "SFTPClient", lambda channel: sftp)
    try:
        session = Session.connect(Profile(host="test"), "", tmp_path / "known_hosts")
        assert session.home == "/C:/home"
        assert not channel.sent
        release.set()
        if allow_channel:
            assert session.directory_metadata.query("C:\\home") == ["hidden"]
            assert channel.commands == [COMMAND]
        assert wire.open_session.call_count == 2
        session.close()
        if allow_channel:
            assert channel.closed
    finally:
        release.set()


def test_failed_authentication_does_not_open_metadata_channel(tmp_path, monkeypatch):
    client = MagicMock()
    client.connect.side_effect = paramiko.AuthenticationException()
    monkeypatch.setattr(paramiko, "SSHClient", lambda: client)
    with pytest.raises(paramiko.AuthenticationException):
        Session.connect(Profile(host="test"), "bad", tmp_path / "known_hosts")
    client.get_transport.return_value.open_session.assert_not_called()
