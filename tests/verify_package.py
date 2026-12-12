"""Validate the ZIP and launch its native Windows application in isolation."""
import ctypes
import os
import struct
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path
from zipfile import ZipFile


def find_window(user32, pid):
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def check(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            title = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, len(title))
            if title.value == "EasyLabSSH":
                windows.append(hwnd)
        return True

    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.EnumWindows(check, 0)
    return next(iter(windows), None)


def verify(archive):
    with tempfile.TemporaryDirectory(prefix="EasyLabSSH-package-") as temporary:
        root = Path(temporary)
        app = root / "EasyLabSSH"
        with ZipFile(archive) as package:
            assert package.testzip() is None, "Corrupt ZIP entry"
            for name in ("README.md", "docs/images/tasks.png", "docs/responsiveness.md"):
                assert package.read(f"EasyLabSSH/{name}") == Path(name).read_bytes(), name
            for name in ("agent.py", "task_runner.py", "task_state.py"):
                file = f"EasyLabSSH/_internal/easylabssh/remote/{name}"
                assert package.read(file) == (Path("src/easylabssh/remote") / name).read_bytes(), file
            icon = Path("src/easylabssh/assets/easylabssh.ico")
            assert package.read("EasyLabSSH/_internal/easylabssh/assets/easylabssh.ico") == icon.read_bytes()
            for directory in ("terminal", "ui"):
                for asset in (Path("src/easylabssh/assets") / directory).iterdir():
                    file = f"EasyLabSSH/_internal/easylabssh/assets/{directory}/{asset.name}"
                    assert package.read(file) == asset.read_bytes(), file
            for name in ("QtWebEngineProcess.exe", "Qt6WebEngineCore.dll", "qtwebengine_resources.pak"):
                assert any(Path(entry).name == name for entry in package.namelist()), name
            package.extractall(root)

        executable = app / "EasyLabSSH.exe"
        with executable.open("rb") as reader:
            assert reader.read(2) == b"MZ"
            reader.seek(0x3C)
            pe_header, = struct.unpack("<I", reader.read(4))
            reader.seek(pe_header)
            signature, machine = struct.unpack("<4sH", reader.read(6))
            assert (signature, machine) == (b"PE\0\0", 0x8664), "Expected a Windows x64 binary"

        env = os.environ.copy()
        for key in ("QT_QPA_PLATFORM", "PYTHONPATH", "QT_PLUGIN_PATH"):
            env.pop(key, None)
        env["LOCALAPPDATA"] = str(root / "test-local-data")
        options = subprocess.STARTUPINFO()
        options.dwFlags = subprocess.STARTF_USESHOWWINDOW
        options.wShowWindow = subprocess.SW_HIDE
        process = subprocess.Popen([str(executable)], cwd=app, env=env, startupinfo=options)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        try:
            end = time.monotonic() + 25
            while time.monotonic() < end and process.poll() is None:
                hwnd = find_window(user32, process.pid)
                if hwnd:
                    user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                    assert process.wait(timeout=20) == 0
                    print("Portable ZIP: intact, Windows x64, native window opened and closed, "
                          "Agent and terminal assets match, Qt WebEngine included")
                    return
                time.sleep(0.2)
            raise RuntimeError(f"Packaged app did not open its window (exit={process.poll()})")
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    verify(Path(sys.argv[1] if len(sys.argv) > 1 else "dist/EasyLabSSH-1.0.0-windows-x64.zip"))
