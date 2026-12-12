import base64
import hashlib
import json
import ntpath
import posixpath
import threading
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from .files import remote_missing
from .paths import remote_path, sftp_path, windows_path
from .ssh import ps_literal

AGENT_FILES = ("agent.py", "task_runner.py", "task_state.py")
TERMINAL = {"succeeded", "failed", "stopped"}


@dataclass(frozen=True)
class Runtime:
    python: str
    conda: str
    workdir: str
    root: str
    agent: str


def ensure_dir(sftp, path):
    if not remote_missing(sftp, path):
        return
    try:
        sftp.mkdir(path)
    except OSError:
        if remote_missing(sftp, path):
            raise


class TaskService:
    def __init__(self, session):
        self.session = session
        self.runtime = None
        self._prepare_lock = threading.Lock()

    def prepare(self):
        with self._prepare_lock:
            if not self.runtime:
                self.runtime = self._prepare()
            return self.runtime

    def _prepare(self):
        profile = self.session.profile
        workdir = windows_path(remote_path(profile.workdir, self.session.home))
        python = ps_literal(windows_path(profile.bootstrap)) if profile.bootstrap else "$null"
        conda = ps_literal(windows_path(profile.conda)) if profile.conda else "$null"
        discovered = self.session.json(
            f"$p={python};$c={conda};$w={ps_literal(workdir)};"
            "$w=(Get-Item -LiteralPath $w).FullName;"
            "if(-not $c){$c=(Get-Command conda.exe -ErrorAction SilentlyContinue | "
            "Select-Object -First 1).Source};"
            "if(-not $p){"
            "$choices=@();"
            "if($c){$base=Split-Path (Split-Path $c);$choices+=(Join-Path $base 'python.exe')};"
            "$choices+=@(Get-Command python.exe -All -ErrorAction SilentlyContinue | "
            "Where-Object Source -NotMatch 'WindowsApps' | ForEach-Object Source);"
            "$p=$choices | Where-Object {Test-Path -LiteralPath $_ -PathType Leaf} | Select-Object -First 1"
            "};"
            "if(-not $p -or -not (Test-Path -LiteralPath $p -PathType Leaf)){"
            "throw 'Python not found. Set the absolute server python.exe path in the connection profile.'};"
            "$version= & $p -c 'import sys;print(int(sys.version_info >= (3,8)))';"
            "if($LASTEXITCODE -ne 0 -or $version -ne '1'){throw 'Agent requires Python 3.8 or later.'};"
            "if($c -and -not (Test-Path -LiteralPath $c -PathType Leaf)){throw 'Conda executable not found.'};"
            "@{python=$p;conda=$c;root=(Join-Path $env:LOCALAPPDATA 'EasyLabSSH');workdir=$w} | "
            "ConvertTo-Json -Compress"
        )
        workdir = discovered["workdir"]
        root = sftp_path(discovered["root"])
        data = {name: (Path(__file__).with_name("remote") / name).read_bytes() for name in AGENT_FILES}
        version = hashlib.sha256(b"\0".join(data.values())).hexdigest()[:20]
        workspace_id = hashlib.sha256(ntpath.normcase(workdir).encode("utf-8")).hexdigest()[:24]
        bundle = posixpath.join(root, "agent-" + version)
        workspace = posixpath.join(root, "workspaces", workspace_id)
        with self.session.sftp() as sftp:
            for path in (root, bundle, posixpath.join(root, "workspaces"), workspace,
                         posixpath.join(workspace, "requests")):
                ensure_dir(sftp, path)
            for name, content in data.items():
                target = posixpath.join(bundle, name)
                if remote_missing(sftp, target):
                    self._publish(sftp, target, content)
                with sftp.open(target, "rb") as stream:
                    if stream.read(len(content) + 1) != content:
                        raise RuntimeError("服务器 Agent 文件校验失败：" + target)
        return Runtime(discovered["python"], discovered["conda"] or "", workdir, workspace,
                       windows_path(posixpath.join(bundle, "agent.py")))

    @staticmethod
    def _publish(sftp, path, data):
        temp = path + "." + uuid4().hex + ".tmp"
        try:
            with sftp.open(temp, "wx") as stream:
                stream.write(data)
            try:
                sftp.rename(temp, path)
            except OSError:
                if remote_missing(sftp, path):
                    raise
        finally:
            try:
                sftp.remove(temp)
            except (OSError, EOFError):
                pass

    def _invoke(self, runtime, *args):
        arguments = " ".join(ps_literal(x) for x in (
            runtime.agent, windows_path(runtime.root), *args,
        ))
        return self.session.json(
            f"& {ps_literal(runtime.python)} -X utf8 {arguments}; exit $LASTEXITCODE",
            timeout=45,
        )

    @staticmethod
    def _result(output):
        if "error" in output:
            raise RuntimeError(output["error"])
        return output["result"]

    def _call(self, action, **fields):
        runtime = self.prepare()
        request_id = uuid4().hex
        path = posixpath.join(runtime.root, "requests", request_id + ".json")
        data = json.dumps(dict(fields, action=action), ensure_ascii=False).encode("utf-8")
        with self.session.sftp() as sftp:
            self._publish(sftp, path, data)
        try:
            output = self._invoke(runtime, request_id)
        except Exception:
            try:
                with self.session.sftp() as sftp:
                    sftp.remove(path)
            except (OSError, EOFError):
                pass
            raise
        return self._result(output)

    def environments(self):
        runtime = self.prepare()
        return self._call("environments", cwd=runtime.workdir, conda=runtime.conda)

    def start(self, interpreter, script, cwd, args):
        runtime = self.prepare()
        return self._call("start", kind="python", interpreter=windows_path(interpreter),
                          script=windows_path(remote_path(script, sftp_path(runtime.workdir))),
                          cwd=windows_path(remote_path(cwd, sftp_path(runtime.workdir))), args=args)

    def create_environment(self, name, version):
        runtime = self.prepare()
        if not runtime.conda:
            raise RuntimeError("未发现 Conda，请在连接配置中填写服务器 conda.exe 路径。")
        return self._call("start", kind="conda", conda=runtime.conda,
                          cwd=runtime.workdir, name=name, version=version)

    def list(self):
        return self._call("list")

    def poll(self, task_id, offset):
        # Only fixed-format IDs and byte offsets travel on the command line.
        # Launch arguments and other user content stay in the request files.
        if task_id is not None and UUID(task_id).hex != task_id:
            raise ValueError("任务编号无效。")
        if type(offset) is not int or not 0 <= offset < 2**63:
            raise ValueError("日志偏移量无效。")
        tasks, chunk = self._result(self._invoke(self.prepare(), "poll", task_id or "-", offset))
        if chunk is None:
            return tasks, None
        end, encoded = chunk
        data = base64.b64decode(encoded, validate=True)
        if (not task_id or not any(row["id"] == task_id for row in tasks)
                or len(data) > 128 * 1024 or type(end) is not int or end != offset + len(data)):
            raise ValueError("服务器返回的任务日志无效。")
        return tasks, (end, data)

    def log(self, task_id, offset):
        if UUID(task_id).hex != task_id:
            raise ValueError("任务编号无效。")
        new_offset, encoded = self._call("log", id=task_id, offset=offset)
        return new_offset, base64.b64decode(encoded)

    def stop(self, task_id):
        return self._call("stop", id=task_id)
