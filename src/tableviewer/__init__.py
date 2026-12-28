"""TableViewer — лёгкий read-only просмотрщик документов для Windows.

Модуль намеренно не импортирует Qt: его можно безопасно импортировать
в консоли (``--help`` / ``--version`` / ``--self-check``), в тестах и в
сборочных скриптах без дисплея.
"""

__all__ = ["__version__", "APP_NAME", "APP_TITLE"]

__version__ = "1.0.10"
APP_NAME = "TableViewer"
APP_TITLE = "TableViewer"
