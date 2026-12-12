import base64
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from task_state import (
    TERMINAL, effective_state, identifier, read_json, require_absolute, transition, write_json,
)

JOB_RETENTION_SECONDS = 7 * 24 * 60 * 60
EXPIRED_PREFIX = ".expired-"


def ssh_source_ip():
    fields = os.environ.get("SSH_CONNECTION", "").split()
    try:
        source, _, _, _ = fields
        address = ipaddress.ip_address(source)
    except ValueError:
        raise PermissionError("无法识别当前 SSH 连接的来源 IP。") from None
    return str(getattr(address, "ipv4_mapped", None) or address)


def is_expired(state, cutoff):
    finished = state.get("finished_at")
    return state["status"] in TERMINAL and finished is not None and finished < cutoff


def owned_task(directory, source_ip):
    try:
        state = read_json(directory / "state.json")
        if state.get("source_ip") == source_ip:
            state = effective_state(directory, state)
            if not is_expired(state, time.time() - JOB_RETENTION_SECONDS):
                return state
    except FileNotFoundError:
        pass
    raise PermissionError("任务不存在或当前来源 IP 无权访问。")


def optional_metadata(path):
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def python_details(directory):
    details = {}
    argv = optional_metadata(directory / "spec.json").get("argv")
    # python_spec stores [interpreter, "-u", script, *args] for existing jobs too.
    if (isinstance(argv, list) and len(argv) >= 3 and argv[1] == "-u"
            and all(isinstance(arg, str) for arg in argv)):
        details.update(interpreter=argv[0], script=argv[2], args=argv[3:])
    pid = optional_metadata(directory / "process.json").get("pid")
    if type(pid) is int and 0 < pid <= 0xFFFFFFFF:
        details["pid"] = pid
    return details


def collect_jobs(jobs, cutoff, source_ip=None):
    if not jobs.is_dir() or jobs.resolve() != jobs:
        return []
    result = []
    for directory in jobs.iterdir():
        try:
            pending_removal = directory.name.startswith(EXPIRED_PREFIX)
            job_id = directory.name[len(EXPIRED_PREFIX):] if pending_removal else directory.name
            identifier(job_id)
            if directory.resolve() != directory:
                continue
            if pending_removal:
                shutil.rmtree(directory)
                continue
            state = effective_state(directory)
            if is_expired(state, cutoff):
                # Rename first so that interrupted deletions remain retryable.
                expired = directory.rename(jobs / (EXPIRED_PREFIX + job_id))
                shutil.rmtree(expired)
            elif (source_ip is not None and state.get("source_ip") == source_ip
                  and state.get("id") == job_id):
                if state.get("kind") == "python" and state["status"] == "running":
                    state.update(python_details(directory))
                result.append(state)
        except (OSError, ValueError, KeyError):
            continue
    return result


def read_log(directory, offset):
    offset = max(0, offset)
    path = directory / "output.log"
    if path.resolve() != path:
        raise PermissionError("不允许通过链接读取任务日志。")
    try:
        with path.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(128 * 1024)
    except FileNotFoundError:
        data = b""
    return offset + len(data), base64.b64encode(data).decode("ascii")


def detach(directory):
    runner = Path(__file__).with_name("task_runner.py")
    # Win32 OpenSSH permits breakaway from its kill-on-close job. Redirect
    # streams so the runner also releases all handles to the SSH channel.
    subprocess.Popen(
        [sys.executable, "-X", "utf8", str(runner), str(directory)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_BREAKAWAY_FROM_JOB,
    )


def python_spec(request):
    interpreter = require_absolute(request["interpreter"], executable=True)
    script = require_absolute(request["script"])
    if script.suffix.lower() not in (".py", ".pyw") or not script.is_file():
        raise ValueError("Select an existing Python script.")
    args = request.get("args", [])
    if not isinstance(args, list) or not all(isinstance(arg, str) and "\0" not in arg for arg in args):
        raise ValueError("Task arguments must be a list of strings.")
    root = interpreter.parent
    environment = str(root) if (root / "conda-meta").is_dir() else None
    return [str(interpreter), "-u", str(script), *args], environment, script.name, None


def conda_spec(request):
    conda = require_absolute(request["conda"], executable=True)
    name, version = request["name"], request["version"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,48}", name):
        raise ValueError("Use 1–49 letters, digits, dots, hyphens or underscores for the environment name.")
    if not re.fullmatch(r"3\.\d{1,2}(\.\d{1,2})?", version):
        raise ValueError("Enter a Python version such as 3.11.")
    cwd = Path(request["cwd"])
    target = cwd / ".easylabssh-envs" / name
    if target.exists():
        raise FileExistsError("The Conda environment directory already exists: " + str(target))
    return ([str(conda), "create", "--yes", "--prefix", str(target), "python=" + version],
            None, name, str(target))


TASK_TYPES = {"python": python_spec, "conda": conda_spec}


def start(jobs, task_id, request, source_ip):
    directory = jobs / identifier(task_id)
    if (directory / "state.json").is_file():
        return owned_task(directory, source_ip)
    cwd = require_absolute(request["cwd"], directory=True)
    kind = request["kind"]
    if kind not in TASK_TYPES:
        raise ValueError("Unsupported task type: " + kind)
    request["cwd"] = str(cwd)
    argv, environment, name, new_prefix = TASK_TYPES[kind](request)
    if len(subprocess.list2cmdline(argv).encode("utf-16-le")) >= 64000:
        raise ValueError("Task command exceeds the Windows command-line limit.")
    directory.mkdir()
    now = time.time()
    state = {"id": task_id, "kind": kind, "name": name, "status": "queued", "source_ip": source_ip,
             "cwd": str(cwd), "created_at": now, "updated_at": now}
    write_json(directory / "spec.json", {"argv": argv, "cwd": str(cwd), "environment": environment,
                                         "new_prefix": new_prefix})
    write_json(directory / "state.json", state)
    try:
        detach(directory)
    except OSError as error:
        write_json(directory / "state.json", transition(state, "failed", detail=str(error)))
    return effective_state(directory)


def environments(request):
    conda = request.get("conda")
    roots = [Path(sys.executable).parent]
    cwd = require_absolute(request["cwd"], directory=True)
    locations = [cwd / ".easylabssh-envs", cwd / "envs"]
    if conda:
        exe = require_absolute(conda, executable=True)
        base = exe.parent.parent if exe.parent.name.casefold() == "scripts" else exe.parent
        locations.extend([base / "envs", Path.home() / ".conda" / "envs"])
        roots.append(base)
        try:
            contents = (Path.home() / ".conda" / "environments.txt").read_text(encoding="utf-8")
            roots.extend(Path(row.strip()) for row in contents.splitlines() if row.strip())
        except (OSError, UnicodeError):
            pass
        locations.extend(Path(p) for p in os.environ.get("CONDA_ENVS_PATH", "").split(os.pathsep) if p)
    for location in locations:
        if location.is_dir():
            roots.extend(location.iterdir())
    result = {}
    for path in roots:
        interpreter = (path / "python.exe").resolve()
        if interpreter.is_file():
            result[os.path.normcase(str(interpreter))] = {
                "name": path.name, "python": str(interpreter),
            }
    return sorted(result.values(), key=lambda row: row["name"].casefold())


def dispatch(root, request_id, request):
    action = request["action"]
    if action == "environments":
        return environments(request)
    source_ip = ssh_source_ip()
    jobs = root / "ip-jobs"
    if action == "start":
        jobs.mkdir(exist_ok=True)
        return start(jobs, request_id, request, source_ip)
    if action in ("list", "poll"):
        if action == "poll":
            task_id = request["id"]
            if task_id is not None:
                identifier(task_id)
            offset = request["offset"]
            if type(offset) is not int or not 0 <= offset < 2**63:
                raise ValueError("Invalid log offset")
        cutoff = time.time() - JOB_RETENTION_SECONDS
        collect_jobs(root / "jobs", cutoff)
        result = collect_jobs(jobs, cutoff, source_ip)
        result.sort(key=lambda state: state["created_at"], reverse=True)
        if action == "list":
            return result
        # Only open a log after matching the requested ID against a live,
        # visible record whose ID also matches its verified directory name.
        chunk = None
        if task_id and any(state["id"] == task_id for state in result):
            chunk = read_log(jobs / task_id, offset)
        return result, chunk
    directory = jobs / identifier(request["id"])
    state = owned_task(directory, source_ip)
    if action == "log":
        return read_log(directory, request["offset"])
    if action == "stop":
        if state["status"] not in TERMINAL:
            (directory / "stop").touch()
        return effective_state(directory)
    raise ValueError("Unsupported operation: " + action)


def main():
    root = require_absolute(sys.argv[1], directory=True)
    request_file = None
    try:
        if len(sys.argv) == 5 and sys.argv[2] == "poll":
            request_id = None
            request = {"action": "poll", "id": None if sys.argv[3] == "-" else sys.argv[3],
                       "offset": int(sys.argv[4])}
        else:
            request_id = identifier(sys.argv[2])
            request_file = root / "requests" / (request_id + ".json")
            request = read_json(request_file)
        result = {"result": dispatch(root, request_id, request)}
    except Exception as error:
        result = {"error": str(error)}
    finally:
        if request_file is not None:
            request_file.unlink(missing_ok=True)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
