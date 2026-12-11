STYLE = """
QMainWindow, QWidget#surface { background: #f4f6fa; color: #1c2838; }
QWidget { font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; }
QDialog, QMessageBox { background: #f8fafc; }
QLabel { color: #1c2838; }
QLabel#muted { color: #5e6e81; }
QLabel#section { font-size: 15px; font-weight: 700; }
QLabel#heading { font-size: 24px; font-weight: 700; }
QLabel#metric { color: #126b59; font-size: 32px; font-weight: 700; }
QFrame#sidebar { background: #172638; border: none; }
QLabel#brand { color: #f6f9fd; font-size: 21px; font-weight: 700; }
QLabel#sidebarNote { color: #a5b5c8; }
QLabel#connection { color: #52637a; padding: 5px 8px; }
QFrame#panel { background: #ffffff; border: 1px solid #dbe2ea; border-radius: 8px; }
QCheckBox { color: #52637a; background: #ffffff; padding: 3px 5px; border-radius: 4px; }
QCheckBox:checked { color: #126b59; background: #eaf5f2; }
QCheckBox:disabled { color: #8493a2; }
QCheckBox::indicator:unchecked { background: #ffffff; border: 1px solid #8b9cad; border-radius: 3px; }
QCheckBox::indicator:unchecked:hover { border-color: #126b59; }
QPushButton {
    background: #ffffff; border: 1px solid #ccd7e1; border-radius: 5px;
    padding: 6px 11px; color: #26384d;
}
QPushButton:hover { background: #eef5f6; border-color: #8fb5b1; }
QPushButton:pressed { background: #dceceb; }
QPushButton:disabled { color: #8493a2; background: #f0f3f7; border-color: #e0e5ec; }
QPushButton#primary { background: #126b59; border-color: #126b59; color: #ffffff; font-weight: 700; }
QPushButton#primary:hover { background: #0a5848; }
QPushButton#primary:disabled { background: #ebf0f3; border-color: #dae2e9; color: #8493a2; }
QPushButton#danger { color: #a0322f; }
QPushButton#danger:disabled { color: #8493a2; }
QPushButton#nav {
    text-align: left; background: transparent; border: none; color: #b8c8d8;
    padding: 11px 12px; border-radius: 6px;
}
QPushButton#nav:hover { background: #22394f; color: #ffffff; }
QPushButton#nav:checked { background: #254258; color: #effffe; font-weight: 700; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background: #ffffff; border: 1px solid #ced9e3; border-radius: 5px; padding: 6px;
    color: #1c2838; placeholder-text-color: #5e6e81;
    selection-background-color: #b8e4d8; selection-color: #193a37;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus { border-color: #2c8f79; }
QComboBox QLineEdit { border: none; padding: 0; }
QComboBox QAbstractItemView { background: white; selection-background-color: #d7eee8; color: #1c2838; }
QTreeWidget {
    background: #ffffff; alternate-background-color: #f7f9fc; border: 1px solid #e1e7ee;
    color: #1c2838; border-radius: 5px; outline: none;
}
QTreeWidget::item { padding: 5px 4px; }
QTreeWidget::item:selected { background: #d6eee8; color: #153f37; }
QHeaderView::section {
    background: #f3f6fa; color: #526377; padding: 6px; font-weight: 600;
    border: none; border-bottom: 1px solid #dfe6ee;
}
QProgressBar {
    background: #e8eef3; border: none; border-radius: 4px;
    text-align: center; color: #183f39; min-height: 9px;
}
QProgressBar::chunk { background: #79c6b1; border-radius: 4px; }
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 9px; }
QSplitter::handle:vertical { height: 9px; }
QStatusBar { background: #f4f6fa; color: #536277; border-top: 1px solid #dce4ed; }
"""
