# Directory Jump Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for this change. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** Open a folder on another drive without first navigating the file pane to that drive.

**Architecture** Keep `Browser.navigate` as the only way to commit a folder change. A popup previews drives on hover and expands directories on demand through the existing worker pool and `FileService.list`. Keep a short list of successful visits per browser binding.

**Tech Stack** Python, PySide6, pytest, PyInstaller.

---

1. [x] Add `tests/test_directory_jump.py`. Run `python -m pytest -q tests/test_directory_jump.py` and check that the new control is missing. Exercise a move from C to a nested E folder with `assert browser.current == "/C:/home"` until the target is clicked. Check hidden items, failed reads, recent visits, and stale callbacks.
2. [x] Create `src/easylabssh/ui/directory_jump.py` with a popup containing locations, a filter and an expandable tree. Load a branch with `workers.run(lambda: service.list(remote, path), done, failed)` only when previewed. Discard callbacks when the preview changes or closes. Style the controls in `src/easylabssh/ui/theme.py`.
3. [x] In `src/easylabssh/ui/files.py` replace the drive menu with the popup, connect `self.jump.chosen.connect(self.navigate)` and record history only in the successful listing callback. Describe mouse and keyboard controls in `README.md`. Run `python -m pytest -q tests/test_directory_jump.py tests/test_file_visibility.py`.
4. [x] Check the compact UI and real local drive navigation. Run `python -m pytest -q` and `git diff --check`. Build in the isolated checkout with `.\tools\build.ps1 -Python D:\VS_project\EasyLabSSH\.venv\Scripts\python.exe` and validate with `python tests\verify_package.py`. Keep the running application intact.
