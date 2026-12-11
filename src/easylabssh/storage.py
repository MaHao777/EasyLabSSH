import base64
import ctypes
import hashlib
import json
import logging
import os
from ctypes import wintypes
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile


@dataclass(frozen=True)
class Profile:
    name: str = "实验室服务器"
    host: str = "10.40.26.233"
    port: int = 22
    user: str = "lab_user"
    workdir: str = ""
    bootstrap: str = ""
    conda: str = ""
    local_dir: str = ""

    @property
    def credential_id(self):
        identity = f"{self.user}@{self.host.lower()}:{self.port}"
        return hashlib.sha256(identity.encode()).hexdigest()


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def dpapi(data: bytes, *, encrypt: bool):
    buffer = ctypes.create_string_buffer(data)
    input_blob = DataBlob(len(data), ctypes.addressof(buffer))
    output_blob = DataBlob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                   ctypes.POINTER(DataBlob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(input_blob), None, None, None, None, 1, ctypes.byref(output_blob)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output_blob.data, output_blob.size)
    finally:
        kernel.LocalFree(output_blob.data)


class ProfileStore:
    def __init__(self, root=None):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
        self.root = Path(root) if root is not None else base / "EasyLabSSH"
        self.known_hosts = self.root / "known_hosts"

    def load_theme(self):
        try:
            return "dark" if (self.root / "theme").read_bytes() == b"dark" else "light"
        except OSError:
            return "light"

    def save_theme(self, name):
        if name not in ("light", "dark"):
            raise ValueError("Unknown theme")
        atomic_write(self.root / "theme", name.encode("ascii"))

    def load(self):
        try:
            values = json.loads((self.root / "profiles.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        return [Profile(**row) for row in values]

    def save(self, profiles):
        data = json.dumps([asdict(p) for p in profiles], ensure_ascii=False, indent=2)
        atomic_write(self.root / "profiles.json", data.encode())

    def save_logins(self, profiles, *credential_changes):
        applied = []
        try:
            for profile, password in credential_changes:
                path = self._credential(profile)
                try:
                    previous = path.read_bytes()
                except FileNotFoundError:
                    previous = None
                self.remember(profile, password)
                applied.append((path, previous))
            self.save(profiles)
        except OSError:
            for path, previous in reversed(applied):
                try:
                    if previous is None:
                        path.unlink(missing_ok=True)
                    else:
                        atomic_write(path, previous)
                except OSError:
                    logging.exception("Unable to restore encrypted credential")
            raise

    def _credential(self, profile):
        return self.root / "credentials" / (profile.credential_id + ".dat")

    def password(self, profile):
        path = self._credential(profile)
        try:
            return dpapi(path.read_bytes(), encrypt=False).decode()
        except FileNotFoundError:
            return ""

    def remember(self, profile, password):
        path = self._credential(profile)
        if password:
            atomic_write(path, dpapi(password.encode(), encrypt=True))
        else:
            path.unlink(missing_ok=True)

    def pin(self, key_name, key):
        line = f"{key_name} {key.get_name()} {base64.b64encode(key.asbytes()).decode()}\n"
        self.root.mkdir(parents=True, exist_ok=True)
        with self.known_hosts.open("a", encoding="ascii") as stream:
            stream.write(line)
