import ctypes
import json
import os
import time
from ctypes import wintypes
from pathlib import Path
from uuid import UUID, uuid4

TERMINAL = {"succeeded", "failed", "stopped"}
TRANSITIONS = {
    "queued": {"running", "failed", "stopped"},
    "running": TERMINAL,
}


def identifier(value):
    if UUID(value).hex != value:
        raise ValueError("Invalid identifier")
    return value


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    temp = path.with_name("." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        for attempt in range(12):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                if attempt == 11:
                    raise
                time.sleep(0.03)
    finally:
        if temp.exists():
            temp.unlink()


def transition(state, status, **fields):
    if status not in TRANSITIONS.get(state["status"], ()):
        raise ValueError(f"Invalid transition: {state['status']} → {status}")
    now = time.time()
    state.update(fields, status=status, updated_at=now)
    if status in TERMINAL:
        state["finished_at"] = now
    return state


def process_identity(pid):
    """Return the actual Windows process creation time, which survives PID reuse."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        creation, exit_time, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:
            return None
        if not kernel.GetProcessTimes(handle, creation, exit_time, kernel_time, user_time):
            return None
        return (creation.dwHighDateTime << 32) | creation.dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def effective_state(directory, state=None):
    if state is None:
        state = read_json(directory / "state.json")
    status = state["status"]
    if status not in TERMINAL:
        runner = state.get("runner")
        if not runner and (directory / "runner.json").is_file():
            runner = read_json(directory / "runner.json")
        stalled = time.time() - state["updated_at"] > 90
        same_runner = runner and runner["identity"] is not None and (
            process_identity(runner["pid"]) == runner["identity"]
        )
        if not same_runner and (status == "running" or stalled):
            # The live runner owns writes; re-read in case it just finalized.
            latest = read_json(directory / "state.json")
            if latest["status"] in TERMINAL:
                return latest
            if latest["status"] != status:
                return effective_state(directory, latest)
            if (directory / "stop").exists() and status == "queued":
                recovered = transition(latest, "stopped", detail="启动前已取消。")
            else:
                recovered = transition(latest, "failed", detail="任务进程已退出，未留下完成记录。")
            # Keep a stable end time without replacing state.json owned by the runner.
            marker = directory / f"{status}-runner-lost"
            try:
                marker.touch(exist_ok=False)
            except FileExistsError:
                pass
            recovered["finished_at"] = recovered["updated_at"] = marker.stat().st_mtime
            return recovered
        state["stopping"] = (directory / "stop").exists()
    return state


def require_absolute(value, *, directory=False, executable=False):
    path = Path(value)
    if not path.is_absolute():
        raise ValueError("Use an absolute Windows path: " + value)
    path = path.resolve(strict=not executable)
    if directory and not path.is_dir():
        raise ValueError("Directory not found: " + value)
    if executable and (path.suffix.lower() != ".exe" or not path.is_file()):
        raise ValueError("Executable not found: " + value)
    return path
