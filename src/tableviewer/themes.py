"""Светлая и тёмная темы (QSS)."""

from __future__ import annotations

DARK_QSS = """
* { font-family: "Segoe UI", "Noto Sans", sans-serif; font-size: 10pt; }
QMainWindow, QWidget { background: #1e1e1e; color: #e8e8e8; }
QMenuBar { background: #252526; color: #e8e8e8; }
QMenuBar::item:selected { background: #094771; }
QMenu { background: #252526; color: #e8e8e8; border: 1px solid #3c3c3c; }
QMenu::item:selected { background: #094771; }
QToolBar { background: #252526; border-bottom: 1px solid #3c3c3c; spacing: 4px; padding: 3px; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 4px 8px; }
QToolButton:hover { background: #3c3c3c; }
QToolButton:pressed { background: #094771; }
QTabWidget::pane { border: 1px solid #3c3c3c; background: #1e1e1e; }
QTabBar::tab { background: #2d2d2d; color: #cccccc; padding: 6px 14px; border: 1px solid #3c3c3c; }
QTabBar::tab:selected {
    background: #3d444d; color: #ffffff; font-weight: bold;
    border-top: 3px solid #4ea8de;
    border-left: 1px solid #5a646e; border-right: 1px solid #5a646e;
    border-bottom: 1px solid #1e1e1e;
}
QTabBar::tab:selected:hover { background: #454d57; }
QTabBar::tab:hover { background: #383838; }
QStatusBar { background: #252526; color: #cccccc; }
QLineEdit, QSpinBox, QComboBox {
    background: #3c3c3c; color: #e8e8e8; border: 1px solid #555555;
    border-radius: 3px; padding: 3px 6px; selection-background-color: #094771;
}
QComboBox QAbstractItemView { background: #252526; color: #e8e8e8; selection-background-color: #094771; }
QPushButton { background: #3c3c3c; color: #e8e8e8; border: 1px solid #555555; border-radius: 4px; padding: 4px 10px; }
QPushButton:hover { background: #4a4a4a; }
QPushButton:pressed { background: #094771; }
QListWidget { background: #252526; color: #e8e8e8; border: none; }
QListWidget::item:selected {
    background: #263443; color: #ffffff; font-weight: bold;
    border: 2px solid #4ea8de;
}
QListWidget::item:selected:hover { background: #2f4356; border: 2px solid #4ea8de; }
QListWidget::item:selected:focus { background: #263443; border: 2px solid #4ea8de; }
QListWidget::item:hover { background: #333333; color: #e8e8e8; border: 2px solid transparent; }
QScrollArea { background: #1e1e1e; border: none; }
QFrame#searchBar { background: #252526; border-top: 1px solid #3c3c3c; }
QSplitter::handle { background: #3c3c3c; }
QTextEdit { background: #ffffff; color: #1a1a1a; border: none; }
QToolTip { background: #252526; color: #e8e8e8; border: 1px solid #555555; }
"""

LIGHT_QSS = """
* { font-family: "Segoe UI", "Noto Sans", sans-serif; font-size: 10pt; }
QMainWindow, QWidget { background: #f3f3f3; color: #1a1a1a; }
QMenuBar { background: #ececec; color: #1a1a1a; }
QMenuBar::item:selected { background: #cce4f7; }
QMenu { background: #f9f9f9; color: #1a1a1a; border: 1px solid #d4d4d4; }
QMenu::item:selected { background: #cce4f7; }
QToolBar { background: #ececec; border-bottom: 1px solid #d4d4d4; spacing: 4px; padding: 3px; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 4px 8px; }
QToolButton:hover { background: #e0e0e0; }
QToolButton:pressed { background: #cce4f7; }
QTabWidget::pane { border: 1px solid #d4d4d4; background: #f3f3f3; }
QTabBar::tab { background: #e6e6e6; color: #444444; padding: 6px 14px; border: 1px solid #d4d4d4; }
QTabBar::tab:selected {
    background: #ffffff; color: #111111; font-weight: bold;
    border-top: 3px solid #0f6cbd;
    border-left: 1px solid #c8c8c8; border-right: 1px solid #c8c8c8;
    border-bottom: 1px solid #f3f3f3;
}
QTabBar::tab:selected:hover { background: #f5f9fd; }
QTabBar::tab:hover { background: #eeeeee; }
QStatusBar { background: #ececec; color: #444444; }
QLineEdit, QSpinBox, QComboBox {
    background: #ffffff; color: #1a1a1a; border: 1px solid #adadad;
    border-radius: 3px; padding: 3px 6px; selection-background-color: #cce4f7;
}
QComboBox QAbstractItemView { background: #f9f9f9; color: #1a1a1a; selection-background-color: #cce4f7; }
QPushButton { background: #f0f0f0; color: #1a1a1a; border: 1px solid #adadad; border-radius: 4px; padding: 4px 10px; }
QPushButton:hover { background: #e5f1fb; }
QPushButton:pressed { background: #cce4f7; }
QListWidget { background: #ececec; color: #1a1a1a; border: none; }
QListWidget::item:selected {
    background: #ddebf7; color: #0b3d66; font-weight: bold;
    border: 2px solid #0f6cbd;
}
QListWidget::item:selected:hover { background: #cfe3f5; border: 2px solid #0f6cbd; }
QListWidget::item:selected:focus { background: #ddebf7; border: 2px solid #0f6cbd; }
QListWidget::item:hover { background: #e0e0e0; color: #1a1a1a; border: 2px solid transparent; }
QScrollArea { background: #e8e8e8; border: none; }
QFrame#searchBar { background: #ececec; border-top: 1px solid #d4d4d4; }
QSplitter::handle { background: #d4d4d4; }
QTextEdit { background: #ffffff; color: #1a1a1a; border: none; }
QToolTip { background: #f9f9f9; color: #1a1a1a; border: 1px solid #adadad; }
"""


def resolve_theme(name: str) -> str:
    """Возвращает 'dark' или 'light' для запрошенной темы."""
    if name in ("dark", "light"):
        return name
    try:
        from PySide6.QtGui import QGuiApplication

        scheme = QGuiApplication.styleHints().colorScheme()
        # Qt.ColorScheme.Dark == 2, Light == 1, Unknown == 0
        return "light" if int(scheme) == 1 else "dark"
    except Exception:  # noqa: BLE001
        return "dark"


def stylesheet_for(name: str) -> str:
    return LIGHT_QSS if resolve_theme(name) == "light" else DARK_QSS
