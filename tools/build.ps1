param(
    [string] $Python = ".venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $icon = "src/easylabssh/assets/easylabssh.ico"
    $buildArgs = @(
        "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", "EasyLabSSH", "--paths", "src", "--icon", $icon,
        "--version-file", "tools/windows_version.txt",
        "--add-data", "${icon}:easylabssh/assets",
        "--add-data", "src/easylabssh/remote/agent.py:easylabssh/remote",
        "--add-data", "src/easylabssh/remote/task_runner.py:easylabssh/remote",
        "--add-data", "src/easylabssh/remote/task_state.py:easylabssh/remote",
        "launch.py"
    )
    & $Python @buildArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }

    $licenseDir = "dist/EasyLabSSH/licenses"
    New-Item -ItemType Directory -Path $licenseDir -Force | Out-Null
    @'
import importlib.metadata
import shutil
from pathlib import Path

target = Path("dist/EasyLabSSH/licenses")
for package in ("PySide6-Essentials", "shiboken6", "paramiko", "cryptography",
                "bcrypt", "PyNaCl", "cffi", "invoke", "pyinstaller"):
    distribution = importlib.metadata.distribution(package)
    for path in distribution.files or ():
        if ".dist-info/" not in path.as_posix():
            continue
        if not any(name in path.name.lower() for name in ("license", "copying", "notice")):
            continue
        package_dir = target / package
        package_dir.mkdir(exist_ok=True)
        shutil.copyfile(distribution.locate_file(path), package_dir / path.name)
'@ | & $Python -
    if ($LASTEXITCODE -ne 0) {
        throw "Could not bundle third-party license notices."
    }
    Copy-Item -LiteralPath "README.md" -Destination "dist/EasyLabSSH/README.md"
    $archive = "dist/EasyLabSSH-1.0.0-windows-x64.zip"
    Compress-Archive -Path "dist/EasyLabSSH" -DestinationPath $archive -CompressionLevel Optimal -Force
    Get-FileHash -Algorithm SHA256 -LiteralPath $archive
} finally {
    Pop-Location
}
