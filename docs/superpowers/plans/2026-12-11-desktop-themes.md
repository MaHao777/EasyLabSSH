# Desktop Themes and Navigation Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for this change. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** Open on server status, put files, tasks, settings and an offline guide in order, and support persistent warm light and dark themes.

**Architecture** Use one application palette and a shared Qt stylesheet. Keep theme preferences separate from credentials. Send colors over the existing WebChannel without replacing the terminal or SSH sessions.

**Tech Stack** Python, PySide6, Qt SVG, xterm.js, pytest, PyInstaller.

---

1. [x] Update `tests/test_core.py` and `tests/test_login.py` for `window.stack.currentWidget() is window.monitor`, all five sidebar targets and readable input colors. Cover theme changes, restart and invalid preferences in `tests/test_appearance.py`. Run `.venv/Scripts/python.exe -m pytest -q tests/test_core.py tests/test_appearance.py` to reproduce the old order and missing preferences.
2. [x] Store `light` or `dark` with `atomic_write` in `src/easylabssh/storage.py`. Connect the exclusive theme buttons in `ui/settings.py` to the application in `app.py`. Use the same navigation handler for clicks, programmatic selection and the offline shortcut to `ui/guide.py`.
3. [x] Style controls in `ui/theme.py`, render icons in `ui/icons.py`, and package `assets/ui` via `tools/build.ps1` and `pyproject.toml`. Check disconnected and populated views in `ui/monitor.py`, `ui/files.py` and `ui/tasks.py`. Sync `terminal.options.theme` in `assets/terminal/terminal.js` from `ui/terminal.py`. Document navigation in `README.md`.
4. [x] Run `.venv/Scripts/python.exe -m pytest -q` and `git diff --check`. Inspect all pages at 970 × 670 and 1270 × 795 in both themes. Check a live local WebEngine document retains text on theme changes. Run `tools/build.ps1` in an isolated copy and `tests/verify_package.py` on the resulting ZIP to keep the running client intact.
