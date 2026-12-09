# EasyLabSSH Implementation Plan

**Goal**  
Ship a Windows desktop client for lab files, background tasks, and server status.

**Architecture**  
PySide6 views call typed services through bounded worker pools. Services use one verified SSH transport with separate channels for file operations and queries. The on-demand Agent resolves requests in a workspace-specific directory and launches an independent Windows Task Runner.

**Tech Stack**  
Python 3.12, PySide6 Widgets, Paramiko SFTP, Windows OpenSSH, DPAPI, Windows Job Objects, and PyInstaller.

## 1. Profiles and SSH

- Store host, port, account, starting directories, and optional interpreter/Conda paths in `storage.py`. Protect optional saved credentials with user-scoped Windows DPAPI.
- Expose `Session.connect(profile, password)`, `Session.sftp()`, `Session.execute_powershell(source)`, and `Session.close()` in `ssh.py`. Load OpenSSH known_hosts and app-pinned keys. Require explicit fingerprint confirmation for an unknown host and reject mismatches before authentication.
- Exercise authorization, key pinning and mismatches without writing login secrets to the project.

## 2. Files

- Implement `FileService.list/mkdir/rename/delete/transfer` using local pathlib and an SFTP channel per operation. Resolve Windows drives and home paths consistently.
- Show side-by-side directory browsers and a serial transfer queue in `ui/files.py`. Support multi-selection, drag and drop, explicit transfer buttons, partial-file cleanup, and no-overwrite commits.
- Verify recursive transfers, byte equality, collisions, progress, and cancellation.

## 3. Tasks

- Expose `TaskService.environments/start/list/log/stop` in `tasks.py`. Discover Python and Conda or accept configured absolute paths. Version the deployed standard-library Agent bundle by content hash.
- Use UUID request and task IDs, workspace namespaces, atomic state documents and independent combined logs. Implement queued → running → succeeded/failed/stopped. Keep stop requests separate from state writes.
- Launch the runner outside the OpenSSH job using the Windows CreateProcess breakaway and detached flags. Place the workload in a kill-on-close Windows Job Object before releasing its startup gate. Recover state and log offsets on reconnect. Map Python and Conda specifications to literal argument vectors so additional task types can be added.
- Build the task panel in `ui/tasks.py`, including a remote script picker, a Conda creation dialog, one-argument-per-line editing, elapsed time, and incremental log reads.
- Test against the laboratory server under an isolated directory. Verify live logs, completion after all SSH channels close, and stopping a spawned child process.

## 4. Monitoring

- Expose `MonitorService.read()` in `monitor.py` for CPU, memory, disks, GPU, and connections. Count unique source IPs of established connections to the SSH port and display session count independently.
- Poll asynchronously in `ui/monitor.py`. Preserve partial metric availability.

## 5. Delivery

- Run `python -m pytest -q`, a Qt startup and interaction smoke test, and the Windows server integration script.
- Build the portable Windows executable with `tools/build.ps1`, launch it, and publish usage and validation instructions in `README.md`.
