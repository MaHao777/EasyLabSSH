import base64
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import paramiko
import pytest

from easylabssh.ssh import Session
from easylabssh.storage import Profile
from easylabssh.terminal import TerminalWorker


def test_open_terminal_allocates_a_pty_and_loads_the_account_profile():
    client = Mock()
    wire = client.get_transport.return_value
    channel = wire.open_session.return_value
    session = Session(client, Profile(workdir="E:/模型 data/owner's run"))
    session.home = "/C:/Users/lab_user"

    assert session.open_terminal(119, 35) is channel

    wire.open_session.assert_called_once_with(timeout=10)
    channel.get_pty.assert_called_once_with(term="xterm-256color", width=119, height=35)
    command, = channel.exec_command.call_args.args
    assert command.startswith("powershell.exe -NoLogo -NoExit -OutputFormat Text -EncodedCommand ")
    source = base64.b64decode(command.split()[-1]).decode("utf-16-le")
    assert r"'E:\模型 data\owner''s run'" in source
    assert "Set-Location -LiteralPath $HOME" in source
    client.connect.assert_not_called()


def test_pty_rejected_closes_its_channel_without_closing_ssh():
    client = Mock()
    channel = client.get_transport.return_value.open_session.return_value
    channel.get_pty.side_effect = paramiko.SSHException("PTY refused")
    session = Session(client, Profile())
    session.home = "/C:/Users/lab_user"

    with pytest.raises(RuntimeError, match="伪终端"):
        session.open_terminal(80, 24)

    channel.close.assert_called_once()
    channel.exec_command.assert_not_called()
    client.close.assert_not_called()


def test_terminal_worker_drains_output_and_waits_for_exit_status_after_eof():
    session = Mock(active=True)
    channel = MagicMock(closed=False, eof_received=True)
    channel.__enter__.return_value = channel
    channel.recv_ready.side_effect = [True, False, False]
    channel.exit_status_ready.side_effect = [False, True]
    channel.recv.return_value = "最后一行".encode()
    channel.recv_exit_status.return_value = 0
    session.open_terminal.return_value = channel
    worker = TerminalWorker(session, 102, 32)

    worker.run()

    assert worker.output.get_nowait().decode() == "最后一行"
    assert worker.finished.is_set() and "退出码 0" in worker.message
    session.open_terminal.assert_called_once_with(102, 32)
    channel.__exit__.assert_called_once()
    session.close.assert_not_called()


@pytest.fixture
def terminal_workspace(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from easylabssh.ui.terminal_workspace import TerminalWorkspace

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    widget = TerminalWorkspace()
    try:
        yield widget
    finally:
        widget.bind(None)
        widget.close()
        widget.deleteLater()
        app.processEvents()


def test_tabs_move_between_panes_with_their_original_terminal(terminal_workspace, monkeypatch):
    workspace = terminal_workspace
    primary = workspace.current_terminal()
    opened = []
    monkeypatch.setattr(type(primary), "open_terminal", lambda panel: opened.append(panel))
    workspace.bind(object())
    workspace.new_button.click()
    secondary = workspace.current_terminal()
    workspace.focus_tab(workspace.left, 0)

    workspace.split_button.click()
    assert workspace.left.currentWidget() is primary
    assert workspace.right.currentWidget() is secondary
    assert opened == [secondary]

    workspace.split_button.click()
    assert workspace.left.count() == 2
    assert workspace.current_terminal() is secondary
    assert workspace.right.isHidden()

    workspace.split_button.click()
    assert workspace.right.currentWidget() is primary
    workspace.right.tabCloseRequested.emit(0)
    assert workspace.left.count() == 1
    assert workspace.current_terminal() is secondary
    assert workspace.right.isHidden()


def test_disconnect_cancels_all_split_terminal_workers(terminal_workspace, monkeypatch):
    workspace = terminal_workspace
    primary = workspace.current_terminal()
    monkeypatch.setattr(type(primary), "open_terminal", lambda panel: None)
    workspace.bind(object())
    workspace.split_button.click()
    secondary = workspace.current_terminal()
    workers = [SimpleNamespace(cancelled=Event()) for _ in range(2)]
    primary.worker, secondary.worker = workers

    workspace.bind(None)

    assert all(worker.cancelled.is_set() for worker in workers)
    assert workspace.current_terminal() is primary
    assert workspace.left.count() == 1
    assert workspace.right.isHidden()
    assert not workspace.new_button.isEnabled()
