"""Точка запуска GUI: QApplication, тема, главное окно.

Модуль печати Qt намеренно не импортируется нигде в проекте: функции
печати в приложении нет.
"""

from __future__ import annotations

import sys

from . import APP_NAME, APP_TITLE
from .cache import CacheManager, prune_stale_cache
from .icons import load_app_icon
from .main_window import MainWindow
from .settings import SettingsStore
from .themes import stylesheet_for


def _set_windows_app_id() -> None:
    """Явный AppUserModelID: Windows группирует кнопку на панели задач
    по приложению и берёт иконку именно у него, а не системную."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Demiyanvp.TableViewer"
        )
    except Exception:  # noqa: BLE001 - иконка таскбара не критична
        pass


def run_app(files: list[str]) -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QGuiApplication
    from PySide6.QtWidgets import QApplication

    # HiDPI до создания QApplication: без этого на 4K-досках с масштабом
    # Windows 125-150% всё приложение растягивается ОС как картинка.
    try:
        QGuiApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)
    except Exception:  # noqa: BLE001 - в Qt6 атрибут может отсутствовать (всегда включён)
        pass
    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception:  # noqa: BLE001
        pass

    _set_windows_app_id()
    prune_stale_cache()
    cache = CacheManager()
    store = SettingsStore()
    settings = store.load()

    app = QApplication([])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_TITLE)
    app.setWindowIcon(load_app_icon())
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
