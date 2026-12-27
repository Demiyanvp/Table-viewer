"""CLI-обёртка: --help / --version / --self-check до импорта Qt GUI.

Благодаря этому ``TableViewer.exe --help``, ``--version`` и ``--self-check``
работают и в консольной проверке на CI, и в windowed-сборке (код выхода 0),
а также при недоступном дисплее. Остальные аргументы трактуются как пути
к файлам для открытия (для ассоциации файлов в Windows).
"""

from __future__ import annotations

import sys

from . import __version__

HELP_TEXT = f"""TableViewer {__version__} — просмотрщик документов (только чтение)

Использование:
  TableViewer [OPTIONS] [FILE...]

Аргументы:
  FILE...            Файлы для открытия в вкладках (можно несколько)

Опции:
  -h, --help         Показать эту справку и выйти
  -v, --version      Показать версию и выйти
  --self-check       Проверить импорты зависимостей (PySide6, PyMuPDF, pptx, docx, openpyxl, Pillow) и выйти

Поддерживаемые форматы: pdf, pptx, ppt, odp, docx, doc, odt, xlsx, xls, ods,
csv, tsv, txt, md, rtf, png, jpg, jpeg, webp, bmp, gif, svg, tif, cbz.

Горячие клавиши: Ctrl+O открыть, Ctrl+W закрыть вкладку, Ctrl+F поиск,
F9 боковая панель, F11 во весь экран, стрелки/PageUp/PageDown — навигация.
Функции печати в приложении нет.
"""


def _self_check() -> int:
    checks = []
    try:
        import fitz  # noqa: F401  (PyMuPDF, новое имя — pymupdf)
    except ImportError:
        import pymupdf as fitz  # noqa: F401

        checks.append(("pymupdf", fitz.VersionBind if hasattr(fitz, "VersionBind") else "ok"))
    else:
        checks.append(("fitz/PyMuPDF", getattr(fitz, "__doc__", "") or "ok"))
    for module_name in ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg"):
        module = __import__(module_name, fromlist=["__version__"])
        checks.append((module_name, str(getattr(module, "__version__", "ok"))))
    for module_name in ("pptx", "docx", "openpyxl", "PIL"):
        module = __import__(module_name)
        checks.append((module_name, str(getattr(module, "__version__", "ok"))))
    for name, version in checks:
        print(f"{name}: {version}")
    print(f"TableViewer {__version__}: self-check OK")
    return 0


def parse_cli(args: list[str]) -> tuple[str, list[str]]:
    """Возвращает ('help'|'version'|'self-check'|'run', файлы)."""
    files: list[str] = []
    after_dashes = False
    for arg in args:
        if after_dashes:
            files.append(arg)
        elif arg == "--":
            after_dashes = True
        elif arg in ("-h", "--help"):
            return "help", []
        elif arg in ("-v", "--version"):
            return "version", []
        elif arg == "--self-check":
            return "self-check", []
        elif arg.startswith("-") and arg != "-":
            # Неизвестный флаг игнорируем, чтобы drag-and-drop/ассоциации
            # Windows с дополнительными параметрами не ломали запуск.
            continue
        else:
            files.append(arg)
    return "run", files


def main(argv: list[str] | None = None) -> int:
    action, files = parse_cli(list(sys.argv[1:] if argv is None else argv))
    if action == "help":
        print(HELP_TEXT)
        return 0
    if action == "version":
        print(f"TableViewer {__version__}")
        return 0
    if action == "self-check":
        try:
            return _self_check()
        except Exception as exc:  # noqa: BLE001
            print(f"self-check FAILED: {exc}", file=sys.stderr)
            return 1
    from .app import run_app

    return run_app(files)


if __name__ == "__main__":
    sys.exit(main())
