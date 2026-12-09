import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from task_state import (
    TERMINAL, effective_state, identifier, read_json, require_absolute, transition, write_json,
)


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


def start(root, task_id, request):
    directory = root / "jobs" / identifier(task_id)
    if (directory / "state.json").is_file():
        return effective_state(directory)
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
    state = {"id": task_id, "kind": kind, "name": name, "status": "queued",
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
    jobs = root / "jobs"
    jobs.mkdir(exist_ok=True)
    if action == "start":
        return start(root, request_id, request)
    if action == "list":
        result = []
        for directory in jobs.iterdir():
            if not (directory / "state.json").is_file():
                continue
            try:
                result.append(effective_state(directory))
            except (OSError, ValueError, KeyError):
                continue
        return sorted(result, key=lambda state: state["created_at"], reverse=True)
    if action == "environments":
        return environments(request)
    directory = jobs / identifier(request["id"])
    state = effective_state(directory)
    if action == "stop":
        if state["status"] not in TERMINAL:
            (directory / "stop").touch()
        return effective_state(directory)
    raise ValueError("Unsupported operation: " + action)


def main():
    root = require_absolute(sys.argv[1], directory=True)
    request_id = identifier(sys.argv[2])
    request_file = root / "requests" / (request_id + ".json")
    try:
        request = read_json(request_file)
        result = {"result": dispatch(root, request_id, request)}
    except Exception as error:
        result = {"error": str(error)}
    finally:
        if request_file.exists():
            request_file.unlink()
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
