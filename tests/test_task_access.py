import base64
import importlib
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from easylabssh.remote import task_state
from easylabssh.tasks import Runtime, TaskService


SOURCE = "192.0.2.10"
OTHER_SOURCE = "192.0.2.11"
WEEK = 7 * 24 * 60 * 60


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(task_state.__file__).parent))
    monkeypatch.setenv("SSH_CONNECTION", f"{SOURCE} 50100 192.0.2.1 22")
    return importlib.import_module("agent")


def test_task_access_uses_ssh_source_and_checks_log_and_stop(agent, tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "detach", lambda _: None)
    interpreter = tmp_path / "python.exe"
    interpreter.touch()
    script = tmp_path / "train.py"
    script.touch()
    task_id = uuid4().hex
    request = {"action": "start", "kind": "python", "cwd": str(tmp_path),
               "interpreter": str(interpreter), "script": str(script), "source_ip": OTHER_SOURCE}
    assert agent.dispatch(tmp_path, task_id, request)["source_ip"] == SOURCE
    directory = tmp_path / "ip-jobs" / task_id
    (directory / "output.log").write_bytes(b"xyz\xff")

    monkeypatch.setenv("SSH_CONNECTION", f"{OTHER_SOURCE} 50101 192.0.2.1 22")
    assert agent.dispatch(tmp_path, "", {"action": "list"}) == []
    with pytest.raises(PermissionError):
        agent.dispatch(tmp_path, task_id, request)
    for action in ("log", "stop"):
        with pytest.raises(PermissionError):
            agent.dispatch(tmp_path, "", {"action": action, "id": task_id, "offset": 0})
    assert not (directory / "stop").exists()

    monkeypatch.setenv("SSH_CONNECTION", "::ffff:c000:20a 50102 192.0.2.1 22")
    rows = agent.dispatch(tmp_path, "", {"action": "list"})
    assert [row["id"] for row in rows] == [task_id]
    service = TaskService(None)
    monkeypatch.setattr(service, "_call", lambda action, **fields:
                        agent.dispatch(tmp_path, "", dict(fields, action=action)))
    assert service.log(task_id, 1) == (4, b"yz\xff")
    assert service.stop(task_id)["stopping"]


@pytest.mark.parametrize("connection", [None, "", "invalid 50100 192.0.2.1 22"])
def test_task_access_requires_ssh_source(agent, tmp_path, monkeypatch, connection):
    if connection is None:
        monkeypatch.delenv("SSH_CONNECTION")
    else:
        monkeypatch.setenv("SSH_CONNECTION", connection)
    with pytest.raises(PermissionError):
        agent.dispatch(tmp_path, "", {"action": "list", "source_ip": SOURCE})


def test_running_python_details_follow_ssh_ownership(agent, tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "detach", lambda _: None)
    monkeypatch.setattr(importlib.import_module("task_state"), "process_identity", lambda _: 42)
    interpreter = tmp_path / "python.exe"
    interpreter.touch()
    script = tmp_path / "train 模型.py"
    script.touch()
    args = ["--data", "样本 A", ""]
    task_id = uuid4().hex
    state = agent.dispatch(tmp_path, task_id, {
        "action": "start", "kind": "python", "cwd": str(tmp_path), "args": args,
        "interpreter": str(interpreter), "script": str(script),
    })
    directory = tmp_path / "ip-jobs" / task_id
    task_state.transition(state, "running", runner={"pid": 19, "identity": 42})
    task_state.write_json(directory / "state.json", state)

    # Older runners have a launch spec but no recorded Python process ID.
    row, = agent.dispatch(tmp_path, "", {"action": "list"})
    assert (row["interpreter"], row["script"], row["args"]) == (str(interpreter), str(script), args)
    assert "pid" not in row
    task_state.write_json(directory / "process.json", {"pid": 1234})
    row, = agent.dispatch(tmp_path, "", {"action": "list"})
    assert row["pid"] == 1234
    assert "args" not in task_state.read_json(directory / "state.json")

    with monkeypatch.context() as patch:
        patch.setenv("SSH_CONNECTION", f"{OTHER_SOURCE} 50101 192.0.2.1 22")
        patch.setattr(agent, "read_json", lambda path: pytest.fail(f"Read foreign details: {path}"))
        assert agent.dispatch(tmp_path, "", {"action": "list"}) == []

    (directory / "spec.json").write_text("{", encoding="utf-8")
    for invalid_pid in ("invalid", True, 0, -1, 2**32, 2**63):
        task_state.write_json(directory / "process.json", {"pid": invalid_pid})
        row, = agent.dispatch(tmp_path, "", {"action": "list"})
        assert row["id"] == task_id and "args" not in row and "pid" not in row


@pytest.mark.parametrize("interpreter", [sys._base_executable, sys.executable])
def test_runner_records_launched_process_and_preserves_exit_code(tmp_path, interpreter):
    script = tmp_path / "sample.py"
    script.write_text("import os\nprint(os.getpid(), os.getppid())\nraise SystemExit(7)\n", encoding="utf-8")
    task_state.write_json(tmp_path / "spec.json", {
        "argv": [interpreter, "-u", str(script)], "cwd": str(tmp_path),
    })
    runner = Path(task_state.__file__).with_name("task_runner.py")
    result = subprocess.run([sys.executable, str(runner), "--execute", str(tmp_path)],
                            input=b"1", capture_output=True, timeout=10)
    assert result.returncode == 7, result.stderr
    launched = task_state.read_json(tmp_path / "process.json")["pid"]
    worker, parent = map(int, result.stdout.split())
    # On Windows the venv redirector can launch a second Python process.
    if os.name == "nt" and interpreter != sys._base_executable:
        assert launched in (worker, parent)
    else:
        assert launched == worker


def job(root, store, status, created, *, finished=None, owner=None):
    directory = root / store / uuid4().hex
    directory.mkdir(parents=True)
    state = {"id": directory.name, "status": status, "created_at": created, "updated_at": created}
    if finished is not None:
        state["finished_at"] = state["updated_at"] = finished
    if owner is not None:
        state["source_ip"] = owner
    task_state.write_json(directory / "state.json", state)
    (directory / "output.log").touch()
    return directory


def test_poll_includes_only_visible_log_in_one_scan(agent, tmp_path, monkeypatch):
    now = time.time()
    own = job(tmp_path, "ip-jobs", "succeeded", now, finished=now, owner=SOURCE)
    other = job(tmp_path, "ip-jobs", "succeeded", now, finished=now, owner=OTHER_SOURCE)
    old = job(tmp_path, "ip-jobs", "failed", now - WEEK - 1, finished=now - WEEK - 1, owner=SOURCE)
    data = b"01" + bytes(range(256)) * 513
    (own / "output.log").write_bytes(data)
    read = Mock(wraps=agent.read_log)
    monkeypatch.setattr(agent, "read_log", read)

    def poll(task_id, offset=0):
        return agent.dispatch(tmp_path, "", {"action": "poll", "id": task_id, "offset": offset,
                                             "source_ip": OTHER_SOURCE})

    for hidden in (None, other.name, old.name, uuid4().hex):
        rows, chunk = poll(hidden)
        assert [row["id"] for row in rows] == [own.name]
        assert chunk is None
    read.assert_not_called()
    assert not old.exists()
    _, (offset, encoded) = poll(own.name, 2)
    assert offset == 2 + 128 * 1024
    assert base64.b64decode(encoded) == data[2:offset]
    _, (end, encoded) = poll(own.name, offset)
    assert end == len(data) and base64.b64decode(encoded) == data[offset:]
    with pytest.raises(ValueError):
        poll("../escape")
    with pytest.raises(ValueError):
        poll(own.name, -1)
    monkeypatch.delenv("SSH_CONNECTION")
    with pytest.raises(PermissionError):
        poll(own.name)


def test_poll_cannot_redirect_to_another_job_via_state_id(agent, tmp_path, monkeypatch):
    now = time.time()
    forged = job(tmp_path, "ip-jobs", "succeeded", now, finished=now, owner=SOURCE)
    other = job(tmp_path, "ip-jobs", "succeeded", now, finished=now, owner=OTHER_SOURCE)
    state = task_state.read_json(forged / "state.json")
    task_state.write_json(forged / "state.json", dict(state, id=other.name))
    monkeypatch.setattr(agent, "read_log", lambda *_: pytest.fail("read an unauthorized log"))
    rows, chunk = agent.dispatch(tmp_path, "", {"action": "poll", "id": other.name, "offset": 0})
    assert not rows and chunk is None


def test_poll_uses_one_command_after_agent_verification_and_no_request_file():
    session = Mock()
    service = TaskService(session)
    service.runtime = Runtime(r"C:\Python\python.exe", "", "C:\\", "/C:/O'Brien", r"C:\agent.py")
    task_id = uuid4().hex
    session.json.return_value = {"result": [[{"id": task_id}], [5, "YWJj"]]}
    assert service.poll(task_id, 2) == ([{"id": task_id}], (5, b"abc"))
    session.json.assert_called_once()
    session.sftp.assert_not_called()
    command = session.json.call_args.args[0]
    assert task_id in command and "O''Brien" in command and "poll" in command
    with pytest.raises(ValueError):
        service.poll("not-a-task", 0)
    with pytest.raises(ValueError):
        service.poll(task_id, -1)
    session.json.assert_called_once()


@pytest.mark.parametrize("case", ["foreign", "bad_offset", "too_large", "bad_base64"])
def test_poll_rejects_malformed_log_responses(case):
    session = Mock()
    service = TaskService(session)
    service.runtime = Runtime(r"C:\Python\python.exe", "", "C:\\", "/C:/a", r"C:\agent.py")
    task_id = uuid4().hex
    data = b"a" * (128 * 1024 + 1 if case == "too_large" else 1)
    blob = "!" if case == "bad_base64" else base64.b64encode(data).decode()
    end = len(data) + (1 if case == "bad_offset" else 0)
    rows = [] if case == "foreign" else [{"id": task_id}]
    session.json.return_value = {"result": [rows, [end, blob]]}
    with pytest.raises(ValueError):
        service.poll(task_id, 0)


def test_list_expires_finished_jobs_by_finish_time_and_hides_legacy_jobs(agent, tmp_path, monkeypatch):
    now = time.time()
    monkeypatch.setattr(agent.time, "time", lambda: now)
    monkeypatch.setattr(importlib.import_module("task_state"), "process_identity", lambda _: 42)
    old = now - WEEK - 1
    recently_stopped = job(tmp_path, "ip-jobs", "stopped", old - 1, finished=now - 1, owner=SOURCE)
    cutoff = job(tmp_path, "ip-jobs", "failed", now - WEEK, finished=now - WEEK, owner=SOURCE)
    running = job(tmp_path, "ip-jobs", "running", old, owner=SOURCE)
    task_state.write_json(running / "runner.json", {"pid": 17, "identity": 42})
    expired = job(tmp_path, "ip-jobs", "succeeded", old, finished=old, owner=SOURCE)
    expired_other = job(tmp_path, "ip-jobs", "stopped", old, finished=old, owner=OTHER_SOURCE)
    expired_legacy = job(tmp_path, "jobs", "failed", old, finished=old)
    recent_legacy = job(tmp_path, "jobs", "succeeded", old, finished=now - 1)
    output = tmp_path / "training-output.txt"
    output.touch()

    rows = agent.dispatch(tmp_path, "", {"action": "list"})

    assert [row["id"] for row in rows] == [cutoff.name, running.name, recently_stopped.name]
    assert all(not directory.exists() for directory in (expired, expired_other, expired_legacy))
    assert recent_legacy.is_dir()
    assert output.is_file()


def test_lost_runner_expiration_starts_when_first_detected(agent, tmp_path, monkeypatch):
    now = time.time()
    old = now - 2 * WEEK
    orphan = job(tmp_path, "ip-jobs", "queued", old, owner=SOURCE)
    rows = agent.dispatch(tmp_path, "", {"action": "list"})
    assert rows[0]["status"] == "failed"
    assert rows[0]["finished_at"] >= now - 1
    marker = orphan / "queued-runner-lost"
    os.utime(marker, (now, now))
    monkeypatch.setattr(agent.time, "time", lambda: now + WEEK + 1)
    assert agent.dispatch(tmp_path, "", {"action": "list"}) == []
    assert not orphan.exists()


def test_list_retries_interrupted_cleanup(agent, tmp_path, monkeypatch):
    old = time.time() - WEEK - 60
    expired = job(tmp_path, "ip-jobs", "succeeded", old, finished=old, owner=SOURCE)

    def interrupted(directory):
        (directory / "state.json").unlink()
        raise PermissionError("log file is still in use")

    with monkeypatch.context() as patch:
        patch.setattr(agent.shutil, "rmtree", interrupted)
        assert agent.dispatch(tmp_path, "", {"action": "list"}) == []
    assert not expired.exists()
    jobs = expired.parent
    assert len(list(jobs.iterdir())) == 1
    assert agent.dispatch(tmp_path, "", {"action": "list"}) == []
    assert not list(jobs.iterdir())
