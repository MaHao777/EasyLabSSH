# EasyLabSSH Desktop UI Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for this change. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** Use the supplied logo, preserve both top corners of the focused tables, balance terminal controls and round checkbox indicators.

**Architecture** Keep the existing Qt widgets and their signals. Use the task tab widget's top-right corner for workspace actions and keep session controls within each terminal. Share the table and checkbox styling across both themes.

**Tech Stack** Python, PySide6, Qt SVG, pytest, PyInstaller.

---

1. [x] In `tests/test_appearance.py`, check the sidebar pixmap, both upper arcs on a focused table, checkbox geometry and the terminal toolbar at 970 and 1270 pixels. Run `.venv/Scripts/python.exe -m pytest -q tests/test_appearance.py` to reproduce the failures.
2. [x] Copy the supplied ICO to `src/easylabssh/assets/easylabssh.ico` and SVG to `src/easylabssh/assets/ui/easylabssh.svg`. Render the SVG in `src/easylabssh/app.py`. Check the bundled ICO in `tests/verify_package.py` alongside the existing SVG checks.
3. [x] In `src/easylabssh/ui/theme.py`, set a transparent header background with 6 px upper radii on the outside sections. Apply 6 px radii to the checkbox indicators and keep focus and checked states legible.
4. [x] In `src/easylabssh/ui/tasks.py` and `terminal_workspace.py`, align new and split actions opposite the mode selector and hide them on the background task page. Add themed action icons in `icons.py` and align the session status and action in `terminal.py`. Check tab selection, split, merge and disconnect.
5. [x] Run `.venv/Scripts/python.exe -m pytest -q` and `git diff --check`. Inspect light and dark native renders at minimum and default widths. Build with `tools/build.ps1` in an isolated directory and run `tests/verify_package.py` on the ZIP before updating `dist`.
