import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QStyle, QStyleOptionButton

from easylabssh.app import MainWindow
from easylabssh.storage import Profile, ProfileStore
from easylabssh.ui.connection import ConnectionDialog
from easylabssh.ui.monitor import table_panel
from easylabssh.ui.tasks import TasksPage
from easylabssh.ui.theme import THEMES, apply_theme


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    application = QApplication.instance() or QApplication([])
    application.setStyle("Fusion")
    palette, style = application.palette(), application.styleSheet()
    original_theme = application.property("theme")
    yield application
    application.setProperty("theme", original_theme)
    application.setPalette(palette)
    application.setStyleSheet(style)


def test_theme_preference_is_independent_of_logins(tmp_path):
    store = ProfileStore(tmp_path)
    store.save([Profile(user="researcher")])
    assert store.load_theme() == "light"
    store.save_theme("dark")
    assert ProfileStore(tmp_path).load_theme() == "dark"
    assert store.load() == [Profile(user="researcher")]
    for invalid in (b"blue", b"", b"\xff"):
        (tmp_path / "theme").write_bytes(invalid)
        assert store.load_theme() == "light"


@pytest.mark.parametrize("colors", THEMES.values(), ids=THEMES.keys())
def test_transfer_percent_is_legible_over_both_halves_of_bar(colors):
    def luminance(color):
        def linear(c):
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        r, g, b, _ = QColor(color).getRgbF()
        return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)

    for background in ("transfer", "track"):
        low, high = sorted((luminance(colors["text"]), luminance(colors[background])))
        assert (high + 0.05) / (low + 0.05) >= 4.5


def test_theme_switch_is_live_and_survives_restart(app, tmp_path):
    store = ProfileStore(tmp_path)
    window = MainWindow(store)
    try:
        window.show()
        mark = window.findChild(QLabel, "brandMark")
        assert not mark.pixmap().isNull()
        window.show_page(window.stack.indexOf(window.files))
        check = window.files.local.show_hidden
        check.setFocus()
        QTest.keyClick(check, Qt.Key.Key_Space)
        window.tasks.script.setText("experiment.py")
        window.show_page(window.stack.indexOf(window.settings))
        assert window.settings.light.isChecked()
        for name in ("dark", "light", "dark"):
            button = getattr(window.settings, name)
            button.click()
            app.processEvents()
            assert button.isChecked() and store.load_theme() == name
            assert window.stack.currentWidget() is window.settings
            assert window.tasks.script.text() == "experiment.py" and check.isChecked()
            dialog = ConnectionDialog(store, parent=window)
            dialog.show()
            palette = dialog.user.palette()
            bg = palette.color(QPalette.ColorRole.Base).lightness()
            fg = palette.color(QPalette.ColorRole.Text).lightness()
            assert (fg - bg if name == "dark" else bg - fg) > 140
            dialog.close()
    finally:
        window.close()
        assert window.workers.pool.waitForDone(2000)
    restored = MainWindow(ProfileStore(tmp_path))
    try:
        assert restored.settings.dark.isChecked()
        assert app.palette().window().color().lightness() < 80
    finally:
        restored.close()
        assert restored.workers.pool.waitForDone(2000)


@pytest.mark.parametrize("theme", THEMES)
def test_header_keeps_both_arcs_of_the_focus_border(app, theme):
    apply_theme(theme)
    panel, table = table_panel("GPU", ["设备", "利用率", "显存", "温度"])
    try:
        panel.resize(600, 180)
        panel.show()
        table.setFocus()
        app.processEvents()
        assert table.hasFocus()
        image = table.grab().toImage()
        # Fractional scaling can shift the anti-aliased stroke by one pixel.
        offset = round(2 * image.devicePixelRatio())
        for x in (offset, image.width() - 1 - offset):
            arc = [image.pixelColor(x + delta, offset) for delta in (-1, 0, 1)]
            assert max(c.red() - c.blue() for c in arc) > 45
    finally:
        panel.close()


@pytest.mark.parametrize("theme", THEMES)
def test_checkbox_keeps_rounded_corners_in_all_states(app, theme):
    apply_theme(theme)
    check = QCheckBox("显示隐藏文件")
    check.resize(check.sizeHint())
    for enabled in (True, False):
        check.setEnabled(enabled)
        for checked in (False, True):
            check.setChecked(checked)
            option = QStyleOptionButton()
            check.initStyleOption(option)
            rect = check.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, check)
            image = check.grab(rect).toImage()
            corner = image.pixelColor(0, 0)
            assert image.pixelColor(round(2 * image.devicePixelRatio()), 0) == corner
            assert image.pixelColor(image.width() // 2, 0) != corner


def test_terminal_actions_share_the_mode_row_and_follow_page_selection(app, monkeypatch):
    apply_theme("dark")
    page = TasksPage(None)
    workspace = page.terminal
    panel = workspace.current_terminal()
    monkeypatch.setattr(type(panel), "open_terminal", lambda self: None)
    try:
        page.show()
        assert not workspace.new_button.isVisible()
        page.tabs.setCurrentWidget(workspace)
        workspace.bind(object())
        for width in (742, 1042):
            page.resize(width, 570)
            app.processEvents()
            bar = page.tabs.tabBar()
            action = workspace.split_button
            assert action.isVisible() and workspace.new_button.isVisible()
            assert abs(action.mapTo(page, action.rect().center()).y() -
                       bar.mapTo(page, bar.rect().center()).y()) <= 2
            assert page.width() - action.mapTo(page, action.rect().topRight()).x() <= 5
            assert panel.open_button.x() > panel.status.x() + panel.status.width()
            tab_bar = workspace.left.tabBar()
            assert abs(tab_bar.mapTo(page, tab_bar.rect().center()).y() -
                       panel.open_button.mapTo(page, panel.open_button.rect().center()).y()) <= 2
        workspace.split_button.click()
        assert workspace.right.isVisible() and workspace.split_button.text() == "合并分屏"
        app.processEvents()
        assert abs(workspace.left.width() - workspace.right.width()) <= 1
        other = workspace.current_terminal()
        other.status.setText("连接已中断，请检查服务器状态。" * 5)
        app.processEvents()
        assert other.open_button.mapTo(page, other.open_button.rect().topRight()).x() < page.width()
        assert other.status.height() > other.status.fontMetrics().height()
        workspace.split_button.click()
        app.processEvents()
        assert other.open_button.isVisible() and not panel.open_button.isVisible()
        workspace.left.setCurrentWidget(panel)
        app.processEvents()
        assert panel.open_button.isVisible() and not other.open_button.isVisible()
        page.tabs.setCurrentIndex(0)
        assert not workspace.split_button.isVisible()
    finally:
        workspace.bind(None)
        page.close()


def test_monitor_shows_online_tables_only_while_connected(app, tmp_path, monkeypatch):
    window = MainWindow(ProfileStore(tmp_path))
    monitor = window.monitor
    monkeypatch.setattr(monitor, "poll", lambda: None)
    try:
        window.resize(970, 670)
        window.show()
        assert monitor.guide_button.isVisible() and not monitor.gpu_table.isVisible()
        monitor.bind(object())
        monitor.render_metrics({"host": "lab.example", "cpu": {"load": 45, "cores": 8}})
        app.processEvents()
        assert monitor.gpu_table.isVisible() and monitor.disk_table.isVisible()
        assert monitor.cpu.value.text() == "45%" and not monitor.offline.isVisible()
        monitor.bind(None)
        assert monitor.cpu.value.text() == "—" and monitor.offline.isVisible()
        assert not monitor.disk_table.isVisible()
    finally:
        window.close()
        assert window.workers.pool.waitForDone(2000)
