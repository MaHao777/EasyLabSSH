# Running Python Task Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** Find a running Python background task in 任务记录 and inspect its launch details and live log.

**Architecture** Extend the existing source-IP-filtered list with launch metadata from each running Python job. Filter that snapshot locally in the Qt page and keep the original task ID as the selection and log key.

**Tech Stack** Python 3.8+ Agent, Python 3.11+ client, PySide6, pytest, PyInstaller.

---

### Task 1. Search and inspect a running Python task

1. [x] Add tests in `tests/test_task_access.py` and `tests/test_task_search.py`. Check that foreign jobs stay hidden, old jobs work with missing metadata and a query like `trn 实验` selects only matching running Python jobs. Run `python -m pytest -q tests/test_task_access.py tests/test_task_search.py` to see the missing fields and controls.
2. [x] In `src/easylabssh/remote/task_runner.py`, record the launched interpreter's PID in the job directory when available. In `src/easylabssh/remote/agent.py`, enrich visible running Python rows with `script`, `interpreter`, `args` and optional `pid` after the owner check. Reuse `spec.json` and tolerate missing or invalid supplemental files.
3. [x] In `src/easylabssh/ui/tasks.py`, add a clearable search field to 任务记录 and filter on case-insensitive ordered characters per keyword. Keep all records on an empty query. Show selectable launch details and logs, preserve matching selections through refresh and clear stale selection, log and stop state when the match disappears. Test refresh, disconnect and Conda completion with the filter active.
4. [x] Describe usage in `README.md` and `src/easylabssh/ui/guide.py`. Verify both themes, the full suite with `python -m pytest -q`, `git diff --check` and the Windows ZIP with `tools/build.ps1` and `python tests/verify_package.py` in the current project directory.
