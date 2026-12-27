"""Точка входа для PyInstaller и запуска из корня репозитория.

Пакет лежит в ``src/``; при запуске не из установленного окружения
добавляем ``src`` в ``sys.path``, чтобы относительные импорты пакета
работали и в обычном Python, и в собранном .exe (где PyInstaller сам
добавляет пути из --paths).
"""

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tableviewer.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
