import ntpath
import posixpath
import re


def remote_path(value, base):
    raw = value.strip().replace("\\", "/")
    if not raw or raw == "~":
        return base
    if raw.startswith("//"):
        raise ValueError("SFTP 路径需要使用服务器盘符，暂不支持 UNC。")
    if re.match(r"^[a-zA-Z]:($|/)", raw):
        raw = "/" + raw
    if raw.startswith("~/"):
        raw = raw[2:]
    if re.match(r"^/[a-zA-Z]:($|/)", raw):
        return raw[:3] + "/" + posixpath.normpath("/" + raw[3:].lstrip("/")).lstrip("/")
    if not raw.startswith("/"):
        if ":" in raw:
            raise ValueError("请输入带盘符的绝对路径，例如 E:\\Research。")
        return remote_path(base.rstrip("/") + "/" + raw, base)
    return posixpath.normpath(raw)


def remote_parent(path):
    if re.fullmatch(r"/[a-zA-Z]:/?", path) or path == "/":
        return path
    parent = posixpath.dirname(path.rstrip("/")) or "/"
    return parent + "/" if re.fullmatch(r"/[a-zA-Z]:", parent) else parent


def sftp_path(windows_path):
    value = windows_path.replace("\\", "/")
    if not re.match(r"^/?[A-Za-z]:/", value):
        raise ValueError("请输入服务器的 Windows 绝对路径。")
    return "/" + value.lstrip("/")


def windows_path(path):
    return ntpath.normpath(sftp_path(path)[1:].replace("/", "\\"))


def checked_name(name):
    if (not name or name in (".", "..") or name[-1] in " ."
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
            or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])",
                           name.split(".")[0].rstrip())):
        raise ValueError(f"Windows 文件名无效：{name!r}")
    return name
