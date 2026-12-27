"""Точка запуска GUI: QApplication, тема, главное окно.

Модуль печати Qt намеренно не импортируется нигде в проекте: функции
печати в приложении нет.
"""

from __future__ import annotations

import sys

from . import APP_NAME, APP_TITLE
from .cache import CacheManager, prune_stale_cache
from .main_window import MainWindow
from .settings import SettingsStore
from .themes import stylesheet_for


def run_app(files: list[str]) -> int:
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    prune_stale_cache()
    cache = CacheManager()
    store = SettingsStore()
    settings = store.load()

    app = QApplication([])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_TITLE)
    app.setOrganizationName("TableViewer")
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 10)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)
    app.setStyleSheet(stylesheet_for(settings.theme))

    window = MainWindow(cache, store, initial_paths=files)
    window.show()
    try:
        return app.exec()
    finally:
        # closeEvent уже очищает сессионный кэш; повторный вызов безопасен.
        cache.cleanup_session()


def main() -> None:  # pragma: no cover - тонкая обёртка для console_scripts
    from .__main__ import main as cli_main

    sys.exit(cli_main())
