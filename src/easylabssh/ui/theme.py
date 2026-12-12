from string import Template

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from .icons import ASSETS


THEMES = {
    "light": dict(
        canvas="#faf9f5", sidebar="#f1efe8", panel="#fffefa", field="#ffffff",
        inset="#f6f5f0", hover="#edeae2", edge="#e1ded5", line="#d3cec3",
        text="#302e2a", secondary="#595650", muted="#706c63", disabled="#908d84",
        accent="#994326", primary="#b45433", pressed="#984326", soft="#f6e2d6",
        selected="#f3d7c6", danger="#ab3735", success="#438262",
        thumb="#c6c1b6", thumb_hover="#9b958a", meter="#d88764", track="#eeeae2", transfer="#e7a07c",
    ),
    "dark": dict(
        canvas="#262624", sidebar="#20201e", panel="#30302d", field="#272725",
        inset="#383834", hover="#41403b", edge="#45443f", line="#56554e",
        text="#f2efe7", secondary="#d8d4ca", muted="#b4afa5", disabled="#969289",
        accent="#f3ab88", primary="#b65735", pressed="#9c4326", soft="#50372c",
        selected="#684432", danger="#ff9c92", success="#84c4a1",
        thumb="#66655e", thumb_hover="#949187", meter="#d88b69", track="#4b4943", transfer="#a04b2a",
    ),
}


def current_colors():
    return THEMES[QApplication.instance().property("theme") or "light"]


def apply_theme(name):
    app = QApplication.instance()
    colors = THEMES[name]
    app.setProperty("theme", name)
    palette = QPalette()
    role = QPalette.ColorRole
    for key, token in {
        role.Window: "canvas", role.WindowText: "text", role.Base: "field",
        role.AlternateBase: "inset", role.Text: "text", role.PlaceholderText: "muted",
        role.Button: "panel", role.ButtonText: "text", role.Highlight: "selected",
        role.HighlightedText: "text", role.ToolTipBase: "panel", role.ToolTipText: "text",
        role.Link: "accent", role.BrightText: "text", role.Accent: "primary",
        role.Light: "edge", role.Midlight: "line", role.Mid: "line", role.Dark: "muted",
    }.items():
        palette.setColor(key, QColor(colors[token]))
    for key in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor(colors["disabled"]))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(name))


def stylesheet(name):
    return _RULES.substitute(THEMES[name], assets=ASSETS.as_posix())


_RULES = Template("""
QWidget { font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; }
QMainWindow, QWidget#surface, QDialog, QMessageBox, QWidget#guideBody {
    background: $canvas; color: $text;
}
QLabel { color: $text; background: transparent; }
QLabel#muted, QLabel#sidebarNote { color: $muted; }
QLabel#section { font-size: 15px; font-weight: 600; }
QLabel#heading { font-size: 24px; font-weight: 700; }
QLabel#metric { font-family: 'Segoe UI'; font-size: 30px; font-weight: 600; }
QLabel#emptyTitle { font-size: 19px; font-weight: 600; }
QLabel#guideText { color: $secondary; font-size: 14px; }
QFrame#sidebar { background: $sidebar; border: none; border-right: 1px solid $edge; }
QLabel#brand { font-family: Georgia, serif; font-size: 17px; font-weight: 700; }
QLabel#sidebarNote { font-size: 12px; padding: 10px 12px 2px; border-top: 1px solid $edge; }
QLabel#connection { color: $secondary; padding-right: 8px; }
QFrame#connectionDot { background: $disabled; border-radius: 4px; }
QFrame#connectionDot[online="true"] { background: $success; }
QFrame#panel { background: $panel; border: 1px solid $edge; border-radius: 12px; }
QFrame#rule { background: $edge; border: none; }
QScrollArea, QScrollArea > QWidget > QWidget#guideBody { border: none; background: transparent; }
QLabel#terminalPlaceholder { background: $field; color: $muted; border-radius: 7px; padding: 16px; }

QCheckBox { color: $secondary; spacing: 7px; padding: 4px; border: 1px solid transparent; border-radius: 7px; }
QCheckBox:enabled:hover { background: $inset; }
QCheckBox:focus { border-color: $meter; }
QCheckBox:disabled { color: $disabled; }
QCheckBox::indicator {
    width: 16px; height: 16px; background: $field; border: 1px solid $muted; border-radius: 6px;
}
QCheckBox::indicator:unchecked:enabled:hover { border-color: $primary; background: $soft; }
QCheckBox::indicator:checked { background: $primary; border-color: $primary; image: url("$assets/check.svg"); }
QCheckBox::indicator:checked:enabled:hover { background: $pressed; border-color: $pressed; }
QCheckBox::indicator:unchecked:disabled { background: $inset; border-color: $line; }
QCheckBox::indicator:checked:disabled { background: $disabled; border-color: $disabled; }

QScrollBar { background: transparent; border: none; margin: 0; }
QScrollBar:vertical { width: 12px; }
QScrollBar:horizontal { height: 12px; }
QScrollBar::handle { background: $thumb; border-radius: 4px; }
QScrollBar::handle:vertical { min-height: 32px; margin: 2px; }
QScrollBar::handle:horizontal { min-width: 32px; margin: 2px; }
QScrollBar::handle:hover { background: $thumb_hover; }
QScrollBar::handle:pressed { background: $meter; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; border: none; background: none; }
QScrollBar::add-page, QScrollBar::sub-page, QAbstractScrollArea::corner { background: transparent; }

QPushButton, QToolButton#commandLibrary {
    background: $panel; border: 1px solid $line; border-radius: 7px;
    padding: 6px 11px; color: $text;
}
QPushButton:enabled:hover { background: $inset; border-color: $thumb_hover; }
QPushButton:enabled:pressed { background: $hover; }
QPushButton:focus, QToolButton#commandLibrary:focus { border-color: $meter; }
QPushButton:disabled { color: $disabled; background: $inset; border-color: $edge; }
QPushButton#primary:enabled { background: $primary; border-color: $primary; color: white; font-weight: 600; }
QPushButton#primary:enabled:hover, QPushButton#primary:enabled:pressed { background: $pressed; border-color: $pressed; }
QPushButton#primary:focus { border-color: $text; }
QPushButton#danger:enabled { color: $danger; }
QPushButton#quickJump:enabled, QToolButton#commandLibrary, QPushButton#guideLink, QPushButton#newTerminal:enabled {
    color: $accent; background: $soft; border-color: transparent; padding: 6px 9px;
}
QPushButton#quickJump:enabled:hover, QToolButton#commandLibrary:hover, QPushButton#guideLink:hover,
QPushButton#newTerminal:enabled:hover {
    background: $selected; border-color: $meter;
}
QPushButton#nav {
    text-align: left; background: transparent; border: 1px solid transparent;
    color: $secondary; padding: 10px 12px; border-radius: 8px; font-size: 14px;
}
QPushButton#nav:hover { background: $hover; color: $text; }
QPushButton#nav:checked, QPushButton#themeChoice:checked {
    background: $soft; color: $accent; font-weight: 600;
}
QPushButton#themeChoice { padding: 10px 20px; font-size: 14px; }
QPushButton#themeChoice:checked { border-color: $meter; }
QPushButton#nav:focus, QPushButton#themeChoice:focus, QPushButton#guideLink:focus,
QPushButton#quickJump:focus, QPushButton#newTerminal:focus { border-color: $meter; }

QFrame#directoryJump { background: $panel; border: 1px solid $line; }
QFrame#directoryJump QListWidget {
    background: $inset; border: none; border-radius: 6px; color: $text;
    padding: 4px; outline: none;
}
QFrame#directoryJump QListWidget::item { padding: 8px 5px; border-radius: 4px; }
QFrame#directoryJump QListWidget::item:hover { background: $hover; }
QFrame#directoryJump QListWidget::item:selected { background: $selected; color: $text; }
QFrame#directoryJump QLabel#muted { font-size: 12px; }
QTabWidget#taskTabs::pane { border: none; padding-top: 12px; }
QTabBar#taskBar { background: $sidebar; border: 1px solid $edge; border-radius: 9px; }
QTabBar#taskBar::tab {
    background: transparent; color: $secondary; border: 1px solid transparent; border-radius: 7px;
    margin: 3px; padding: 6px 17px;
}
QTabBar#taskBar::tab:!selected:hover { background: $hover; color: $text; }
QTabBar#taskBar::tab:selected { background: $panel; color: $accent; border-color: $edge; font-weight: 600; }
QSplitter#terminalFrame { background: $panel; border: 1px solid $edge; border-radius: 12px; padding: 12px; }
QTabWidget#terminalTabs::pane { border: none; background: transparent; padding-top: 10px; }
QTabWidget#terminalTabs QTabBar::tab {
    background: $sidebar; color: $secondary; border: 1px solid $edge;
    border-radius: 7px; margin-right: 5px; padding: 6px 10px;
}
QTabWidget#terminalTabs QTabBar::tab:hover { background: $hover; color: $text; }
QTabWidget#terminalTabs QTabBar::tab:selected { background: $panel; color: $text; }
QTabWidget#terminalTabs QTabBar[activePane="true"]::tab:selected {
    background: $soft; border-color: $meter; color: $accent;
}
QTabBar::close-button { image: url("$assets/close.svg"); margin-right: 8px; border-radius: 4px; }
QTabBar::close-button:hover { background: $hover; }
QToolButton#commandLibrary { padding: 6px 27px 6px 11px; font-weight: 600; }
QToolButton#commandLibrary::menu-indicator { subcontrol-position: right center; right: 9px; }
QMenu, QToolTip { background: $panel; color: $text; border: 1px solid $line; padding: 5px; }
QMenu::item { padding: 7px 29px 7px 12px; border-radius: 5px; }
QMenu::item:selected { background: $soft; color: $accent; }
QMenu::right-arrow { width: 9px; height: 9px; }

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background: $field; border: 1px solid $line; border-radius: 6px; padding: 6px 8px;
    color: $text; placeholder-text-color: $muted;
    selection-background-color: $selected; selection-color: $text;
}
QPlainTextEdit#log { font-family: 'Cascadia Mono', Consolas, 'Microsoft YaHei UI'; }
QLineEdit:disabled, QComboBox:disabled, QPlainTextEdit:disabled {
    background: $inset; color: $disabled; border-color: $edge; placeholder-text-color: $disabled;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus { border-color: $meter; }
QComboBox QLineEdit { border: none; padding: 0; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("$assets/chevron.svg"); width: 14px; height: 14px; }
QComboBox QAbstractItemView { background: $panel; selection-background-color: $selected; color: $text; }
QTreeWidget, QTableView {
    background: $panel; alternate-background-color: $inset; border: 1px solid $edge;
    color: $text; border-radius: 7px; outline: none;
}
QTreeWidget::item, QTableView::item { padding: 5px 4px; }
QTreeWidget::item:hover, QTableView::item:hover { background: $hover; }
QTreeWidget::item:selected, QTableView::item:selected { background: $selected; color: $text; }
QTreeWidget:focus, QTableView:focus { border-color: $meter; }
/* Leave the tree's rounded frame visible behind the outer header sections. */
QHeaderView { background: transparent; }
QHeaderView::section {
    background: $inset; color: $secondary; padding: 6px; font-weight: 600;
    border: none; border-bottom: 1px solid $edge;
}
QHeaderView::section:first, QHeaderView::section:only-one { border-top-left-radius: 6px; }
QHeaderView::section:last, QHeaderView::section:only-one { border-top-right-radius: 6px; }
QProgressBar {
    background: $track; border: none; border-radius: 3px;
    text-align: center; color: $text; min-height: 6px;
}
QProgressBar::chunk { background: $meter; border-radius: 3px; }
QTreeWidget QProgressBar::chunk { background: $transfer; }
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 12px; }
QSplitter::handle:vertical { height: 12px; }
QSplitter::handle:hover { background: $edge; border-radius: 5px; }
QSplitter#terminalFrame::handle:horizontal { background: $edge; margin: 3px 5px; }
QSplitter#terminalFrame::handle:horizontal:hover { background: $meter; }
QStatusBar { background: $canvas; color: $muted; border-top: 1px solid $edge; font-size: 12px; }
""")


STYLE = stylesheet("light")
