# Task Visibility and Retention Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** Keep task access scoped to the SSH source IP and remove task data seven days after completion.

**Architecture** The Windows Agent reads the source address from OpenSSH and stores it with newly submitted tasks. The Agent enforces access to the list, log, and stop operations. The same list request expires finished records in both the current and legacy task stores.

**Tech Stack** Python 3.8+ remote Agent, Windows OpenSSH, Paramiko, and pytest.

---

1. [x] Add regression cases in `tests/test_task_access.py` for same-IP reconnects, foreign-IP log and stop requests, missing SSH metadata, and seven-day retention by finish time. Verify that a dead runner has a stable recovery timestamp and that interrupted deletions can be retried.
2. [x] Update `src/easylabssh/remote/agent.py` to read `SSH_CONNECTION`, write new records under `ip-jobs`, check ownership before returning or modifying a task, and clean expired job directories on list requests. Hide records from `jobs` while keeping them eligible for expiration. Update `src/easylabssh/remote/task_state.py` to remember when a missing runner was first detected.
3. [x] Update `src/easylabssh/tasks.py` to request owned log chunks through the Agent and keep the `(offset, bytes)` interface. Document the SSH source-IP and retention behavior in `README.md`.
4. [x] Run `.\.venv\Scripts\python.exe -m pytest -q` and `git diff --check`. Confirm the Agent still parses with Python 3.8 syntax. Verify task access, cleanup, and reconnect behavior on the laboratory server. Build and verify the Windows ZIP.
