# Windows File Visibility Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for this change. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** Hide Windows hidden and system entries by default and let users reveal them in each file browser.

**Architecture** Keep complete directory scans for transfers and cleanup. Read local file attributes from `lstat` and collect remote hidden names in parallel with SFTP. Each browser filters its latest listing in memory.

**Tech Stack** Python, pathlib, Paramiko, Windows PowerShell, PySide6, pytest.

---

1. [x] Add `tests/test_file_visibility.py` with real Windows attributes and an isolated SSH session double. Run `python -m pytest -q tests/test_file_visibility.py` to reproduce the unfiltered listing. Check literal paths, attribute lookup failure and full transfer manifests.
2. [x] In `src/easylabssh/files.py` mark entries with `bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))` locally and match remote names from `Get-ChildItem -LiteralPath ... -Force -Attributes Hidden,System`. If the query fails, keep SFTP usable and limit name-based fallback to the two drive-root directories. Verify with the focused tests.
3. [x] Exercise the browser in `tests/test_file_visibility.py` before adding the checkbox. In `src/easylabssh/ui/files.py` connect each `QCheckBox("显示隐藏文件")` to the current listing, report visible and hidden counts, and keep hidden selections out of actions. Document the behavior in `README.md`.
4. [x] Run `python -m pytest -q` and `git diff --check`. Verify the actual E drive shows Share and Users by default and all four entries when checked. Check a hidden file in a transferred directory. Build with `.\tools\build.ps1` and run `python tests\verify_package.py` in the main workspace with its existing changes.
