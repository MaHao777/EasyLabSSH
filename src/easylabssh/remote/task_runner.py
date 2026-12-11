import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from task_state import TERMINAL, process_identity, read_json, transition, write_json


class JobLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t), ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", JobLimits), ("io", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
    ]


class TaskJob:
    def __init__(self):
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": (
                [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
            "OpenProcess": ([wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (args, result) in signatures.items():
            function = getattr(self.kernel, name)
            function.argtypes, function.restype = args, result
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def assign(self, pid):
        process = self.kernel.OpenProcess(0x0100 | 0x0001, False, pid)
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not self.kernel.AssignProcessToJobObject(self.handle, process):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.kernel.CloseHandle(process)

    def stop(self):
        if not self.kernel.TerminateJobObject(self.handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        self.kernel.CloseHandle(self.handle)


def execute(directory):
    # The outer runner opens this gate only after Job Object assignment.
    if sys.stdin.buffer.read(1) != b"1":
        return 1
    spec = read_json(directory / "spec.json")
    env = os.environ.copy()
    env.update(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    prefix = spec.get("environment")
    if prefix:
        root = Path(prefix)
        env["CONDA_PREFIX"] = str(root)
        env["PATH"] = os.pathsep.join(str(root / name) for name in
                                     ("", "Library/mingw-w64/bin", "Library/usr/bin",
                                      "Library/bin", "Scripts", "bin")) + os.pathsep + env.get("PATH", "")
    try:
        if spec.get("new_prefix"):
            # Reserve the prefix atomically across clients sharing this workspace.
            Path(spec["new_prefix"]).mkdir(parents=True)
        with subprocess.Popen(spec["argv"], cwd=spec["cwd"], env=env, stdin=subprocess.DEVNULL) as process:
            if not spec.get("new_prefix"):
                try:
                    write_json(directory / "process.json", {"pid": process.pid})
                except OSError:
                    pass  # Optional metadata must not interrupt a running script.
            return process.wait()
    except Exception as error:
        print(f"Unable to execute task: {error}", file=sys.stderr, flush=True)
        return 1


def run(directory):
    state_file = directory / "state.json"
    try:
        with (directory / "claimed").open("x"):
            pass
    except FileExistsError:
        return
    state = read_json(state_file)
    if state["status"] in TERMINAL:
        return
    runner = {"pid": os.getpid(), "identity": process_identity(os.getpid())}
    write_json(directory / "runner.json", runner)
    with (directory / "output.log").open("ab", buffering=0) as log:
        job = child = None
        result = "failed"
        fields = {}
        try:
            if (directory / "stop").exists():
                result = "stopped"
            else:
                job = TaskJob()
                child = subprocess.Popen(
                    [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--execute", str(directory)],
                    stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                job.assign(child.pid)
                write_json(state_file, transition(state, "running", runner=runner, started_at=time.time()))
                with child.stdin:
                    child.stdin.write(b"1")
                while child.poll() is None:
                    if (directory / "stop").exists():
                        job.stop()
                        child.wait(timeout=12)
                        result = "stopped"
                        break
                    time.sleep(0.25)
                else:
                    fields["exit_code"] = child.returncode
                    result = "succeeded" if child.returncode == 0 else "failed"
        except Exception as error:
            fields["detail"] = str(error)
            log.write(("\n[Task Runner] " + str(error) + "\n").encode("utf-8", "replace"))
        finally:
            if job is not None:
                job.close()
            if child is not None and child.poll() is None:
                child.kill()
                child.wait()
            write_json(state_file, transition(state, result, **fields))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--execute":
        sys.exit(execute(Path(sys.argv[2])))
    run(Path(sys.argv[1]))
