import os
import posixpath
import re
import stat
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

import paramiko

from .directory_metadata import checked_names
from .paths import checked_name, remote_parent, remote_path, windows_path
from .ssh import ps_literal


@dataclass(frozen=True)
class Entry:
    name: str
    path: str
    directory: bool
    size: int
    modified: float
    link: bool = False
    hidden: bool | None = False  # None when Windows attributes could not be read.


def _local_entry(name, path, info):
    attributes = getattr(info, "st_file_attributes", 0)
    link = bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) or stat.S_ISLNK(info.st_mode)
    hidden = bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))
    return Entry(name, path, stat.S_ISDIR(info.st_mode), info.st_size, info.st_mtime, link, hidden)


def local_entry(path):
    return _local_entry(path.name, str(path), path.lstat())


def remote_entry(path, info):
    mode = info.st_mode or 0
    return Entry(posixpath.basename(path), path, stat.S_ISDIR(mode),
                 info.st_size or 0, info.st_mtime or 0, stat.S_ISLNK(mode))


def scan_local(path):
    return [local_entry(child) for child in Path(path).iterdir()]


def _browse_local(path, folders_only):
    # Windows directory enumeration already includes size, timestamps and
    # attributes. Keep fresh lstat calls for transfers and destructive actions.
    with os.scandir(path) as children:
        return [
            _local_entry(child.name, child.path, child.stat(follow_symlinks=False))
            for child in children
            if not folders_only or child.is_dir(follow_symlinks=False)
        ]


def _remote_entries(path, listing, folders_only=False):
    return [
        remote_entry(posixpath.join(path, checked_name(info.filename)), info)
        for info in listing
        if info.filename not in (".", "..")
        if not folders_only or stat.S_ISDIR(info.st_mode or 0)
    ]


def scan_remote(sftp, path):
    return _remote_entries(path, sftp.listdir_attr(path))


def remove_local(path):
    entry = local_entry(path)
    if entry.directory:
        if not entry.link:
            for child in path.iterdir():
                remove_local(child)
        path.rmdir()
    else:
        path.unlink()


def remove_remote(sftp, path):
    entry = remote_entry(path, sftp.lstat(path))
    if entry.directory and not entry.link:
        for child in scan_remote(sftp, path):
            remove_remote(sftp, child.path)
        sftp.rmdir(path)
    else:
        sftp.remove(path)


def remote_missing(sftp, path):
    try:
        sftp.lstat(path)
    except FileNotFoundError:
        return True
    return False


class TransferCancelled(Exception):
    pass


class FileService:
    def __init__(self, session=None):
        self.session = session
        self._metadata = getattr(session, "directory_metadata", None)

    def resolve_remote(self, value):
        if not self.session:
            raise ConnectionError("请先连接服务器。")
        return remote_path(value, self.session.home)

    def _query_names(self, path=None):
        if self._metadata:
            try:
                return self._metadata.query(path)
            except (OSError, EOFError, ValueError, paramiko.SSHException):
                pass  # Some SSH servers only support one-shot commands.
        if path is None:
            source = "[IO.DriveInfo]::GetDrives() | Where-Object IsReady"
        else:
            source = f"Get-ChildItem -LiteralPath {ps_literal(path)} -Force -Attributes Hidden,System"
        return checked_names(self.session.json(
            f"$names=@({source} | ForEach-Object Name);ConvertTo-Json -InputObject $names -Compress"
        ))

    def remote_drives(self):
        if not self.session:
            raise ConnectionError("请先连接服务器。")
        drives = self._query_names()
        if len(drives) > 26 or not all(re.fullmatch(r"[A-Za-z]:\\", d) for d in drives):
            raise ValueError("服务器返回了无效的盘符。")
        return drives

    def _remote_hidden_names(self, path):
        try:
            return set(self._query_names(windows_path(path)))
        except (OSError, EOFError, RuntimeError, ValueError, paramiko.SSHException):
            return None

    def _remote_listing(self, path, folders_only):
        # Windows OpenSSH omits these attributes from SFTP. Use a separate SSH
        # channel in parallel, only for browsing, never for recursive transfers.
        with ThreadPoolExecutor(max_workers=1) as worker:
            lookup = worker.submit(self._remote_hidden_names, path)
            with self.session.sftp() as sftp:
                # Pipeline READDIR on this listing's own channel. Transfers keep
                # their synchronous scan and never share outstanding requests.
                listing = sftp.listdir_iter(path, read_aheads=12)
                entries = _remote_entries(path, listing, folders_only)
            hidden = lookup.result()
        if hidden is not None:
            return [replace(e, hidden=True) if e.name in hidden else e for e in entries]

        # SFTP can still work when PowerShell is unavailable.
        root = remote_parent(path) == path
        system_dirs = {"$recycle.bin", "system volume information"}
        return [
            replace(e, hidden=True if root and e.directory and e.name.casefold() in system_dirs else None)
            for e in entries
        ]

    def list(self, remote, path, *, folders_only=False):
        if remote:
            path = self.resolve_remote(path)
            entries = self._remote_listing(path, folders_only)
        else:
            path = str(Path(path).expanduser().resolve())
            entries = _browse_local(path, folders_only)
        entries.sort(key=lambda item: (not item.directory, item.name.casefold()))
        return path, entries

    def mkdir(self, remote, path, name):
        checked_name(name)
        if remote:
            with self.session.sftp() as sftp:
                sftp.mkdir(posixpath.join(path, name))
        else:
            (Path(path) / name).mkdir()

    def rename(self, remote, path, name):
        checked_name(name)
        if remote:
            with self.session.sftp() as sftp:
                sftp.rename(path, posixpath.join(posixpath.dirname(path), name))
        else:
            Path(path).rename(Path(path).with_name(name))

    def delete(self, remote, paths):
        for path in paths:
            if not remote:
                remove_local(Path(path))
                continue
            # Windows directory junctions must be handled as leaves even when
            # the SFTP server does not expose their reparse-point attribute.
            target = ps_literal(windows_path(path))
            self.session.execute_powershell(
                "function Remove-LabItem($p) {"
                "$i=Get-Item -LiteralPath $p -Force;"
                "if($i.PSIsContainer) {"
                "if(-not ($i.Attributes -band [IO.FileAttributes]::ReparsePoint)) {"
                "Get-ChildItem -LiteralPath $p -Force | ForEach-Object {Remove-LabItem $_.FullName}"
                "};[IO.Directory]::Delete($p,$false)"
                "} else {Remove-Item -LiteralPath $p -Force}"
                f"}};Remove-LabItem {target}"
            )

    def transfer(self, upload, source, target_dir, progress, cancelled):
        if not self.session:
            raise ConnectionError("请先连接服务器。")
        with self.session.sftp() as sftp:
            if upload:
                entry = local_entry(Path(source).absolute())
                scan = scan_local
            else:
                entry = remote_entry(source, sftp.lstat(source))
                scan = lambda path: scan_remote(sftp, path)
                self._check_remote_tree(source)
            if not entry.name:
                raise ValueError("请选择文件或子目录。")
            manifest = list(self._manifest(entry, (), scan, cancelled))
            total = sum(item.size for item, _ in manifest if not item.directory)
            temp_name = ".easylabssh-" + uuid4().hex + ".part"
            if upload:
                temporary = posixpath.join(target_dir, temp_name)
                final = posixpath.join(target_dir, checked_name(entry.name))
                exists = not remote_missing(sftp, final)
            else:
                temporary = Path(target_dir) / temp_name
                final = Path(target_dir) / checked_name(entry.name)
                exists = os.path.lexists(final)
            if exists:
                raise FileExistsError(f"目标已存在：{final}")
            done = 0
            progress(0, total)
            owns_temp = False
            try:
                for item, relative in manifest:
                    self._check_cancel(cancelled)
                    target = posixpath.join(temporary, *relative) if upload else temporary.joinpath(*relative)
                    if item.directory:
                        sftp.mkdir(target) if upload else target.mkdir()
                        owns_temp = True
                        continue
                    with self._streams(sftp, upload, item.path, target, item.size) as (reader, writer):
                        owns_temp = True
                        remaining = item.size
                        while remaining:
                            self._check_cancel(cancelled)
                            chunk = reader.read(min(512 * 1024, remaining))
                            if not chunk:
                                raise OSError("源文件在传输中缩短：" + item.path)
                            writer.write(chunk)
                            remaining -= len(chunk)
                            done += len(chunk)
                            progress(done, total)
                self._check_cancel(cancelled)
                if upload:
                    sftp.rename(temporary, final)
                else:
                    temporary.rename(final)
                owns_temp = False
            finally:
                if owns_temp:
                    try:
                        remove_remote(sftp, temporary) if upload else remove_local(temporary)
                    except (OSError, EOFError):
                        pass  # A disconnected server can retain its uniquely named partial.
            progress(done, total)
            return str(final)

    def _check_remote_tree(self, path):
        target = ps_literal(windows_path(path))
        source = (
            "function Test-LabPath($p) {"
            "$i=Get-Item -LiteralPath $p -Force;"
            "if($i.Attributes -band [IO.FileAttributes]::ReparsePoint){"
            "throw ('Unsupported link: ' + $p)};"
            "if($i.PSIsContainer){Get-ChildItem -LiteralPath $p -Force | "
            "ForEach-Object {Test-LabPath $_.FullName}}"
            f"}};Test-LabPath {target}"
        )
        self.session.execute_powershell(source)

    @staticmethod
    def _check_cancel(cancelled):
        if cancelled():
            raise TransferCancelled("传输已取消。")

    def _manifest(self, entry, relative, scan, cancelled):
        self._check_cancel(cancelled)
        if entry.link:
            raise ValueError(f"传输暂不支持符号链接或目录联接：{entry.path}")
        yield entry, relative
        if entry.directory:
            for child in scan(entry.path):
                yield from self._manifest(child, (*relative, checked_name(child.name)), scan, cancelled)

    @staticmethod
    @contextmanager
    def _streams(sftp, upload, source, target, size):
        if upload:
            with Path(source).open("rb") as reader, sftp.open(target, "wx") as writer:
                writer.set_pipelined(True)
                yield reader, writer
        else:
            with sftp.open(source, "rb") as reader, target.open("xb") as writer:
                reader.prefetch(file_size=size, max_concurrent_requests=32)
                yield reader, writer
