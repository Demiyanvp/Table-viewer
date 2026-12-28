"""Сборка standalone-исполняемого файла через PyInstaller.

Windows (итоговый артефакт):

    python build_exe.py
    :: внутри выполнится эквивалент:
    pyinstaller --onefile --windowed --clean --noconfirm --name TableViewer ^
        --paths src --icon assets\\tableviewer.ico --add-data assets\\tableviewer.png;. ^
        --version-file version_info.txt ^
        --collect-all fitz ^            (если установлен PyMuPDF)
        --hidden-import tableviewer.app ... main.py

На Linux/macOS собирается родной исполняемый файл без .ico/version-file
(нужно для локальной проверки --help/--version/--self-check; релизный .exe
собирается на windows-latest в GitHub Actions).
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "TableViewer"


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def build_command(clean: bool = True) -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--windowed",
        "--noconfirm",
        "--name",
        APP_NAME,
        "--paths",
        str(ROOT / "src"),
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build" / "pyinstaller"),
        "--specpath",
        str(ROOT / "build"),
    ]
    if clean:
        cmd.append("--clean")
    # Ресурсы пакета: иконка и version-info осмысленны только на Windows,
    # PyInstaller на других платформах их игнорирует/отклоняет — добавляем условно.
    if sys.platform == "win32":
        icon = ROOT / "assets" / "tableviewer.ico"
        if icon.is_file():
            cmd += ["--icon", str(icon)]
        version_file = ROOT / "version_info.txt"
        if version_file.is_file():
            cmd += ["--version-file", str(version_file)]
    # PNG-иконка как data: окно/панель задач берут её из sys._MEIPASS
    # (tableviewer.icons.load_app_icon), ресурс .exe покрывает только ярлыки.
    icon_png = ROOT / "assets" / "tableviewer.png"
    if icon_png.is_file():
        cmd += ["--add-data", f"{icon_png}{os.pathsep}."]
    # Встроенные шрифты (assets/fonts -> _MEIPASS/fonts): цепочка выбора
    # «системный шрифт -> встроенный аналог -> ближайший» в pptx_render.
    fonts_dir = ROOT / "assets" / "fonts"
    if fonts_dir.is_dir():
        cmd += ["--add-data", f"{fonts_dir}{os.pathsep}fonts"]
    # PyMuPDF: в разных версиях пакет называется fitz или pymupdf.
    # Собираем только канонический: второй (шим) подтянется импортом,
    # а двойной сбор усложняет и дублирует бинарники MuPDF.
    if _has_module("pymupdf"):
        cmd += ["--collect-all", "pymupdf"]
    elif _has_module("fitz"):
        cmd += ["--collect-all", "fitz"]
    for hidden in (
        "tableviewer.app",
        "tableviewer.main_window",
        "tableviewer.documents",
        "tableviewer.fallback",
        "tableviewer.pptx_render",
        "tableviewer.office",
        "tableviewer.widgets",
        "tableviewer.themes",
        "tableviewer.settings",
        "tableviewer.icons",
        "tableviewer.cache",
        "tableviewer.textutil",
        "pptx",
        "docx",
        "openpyxl",
        "PIL",
    ):
        cmd += ["--hidden-import", hidden]
    cmd.append(str(ROOT / "main.py"))
    return cmd


def _emit_github_errors(output: str) -> None:
    """На GitHub Actions дублирует хвост лога в аннотации (::error::).

    Лог шага может быть недоступен через API сразу/частично, а текст
    аннотаций виден в списке проверок запуска — так причина падения
    сборки видна без скачивания полного лога.
    """
    import os

    if not os.environ.get("GITHUB_ACTIONS"):
        return
    lines = [line.rstrip() for line in output.splitlines() if line.strip()]
    tail = lines[-30:]
    for line in tail:
        escaped = line.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title=PyInstaller::PyInstaller output: {escaped}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сборка TableViewer в standalone .exe (PyInstaller)")
    parser.add_argument("--no-clean", action="store_true", help="Не очищать build/dist перед сборкой")
    args = parser.parse_args(argv)

    dist = ROOT / "dist"
    if not args.no_clean and dist.exists():
        shutil.rmtree(dist, ignore_errors=True)
    if not args.no_clean:
        shutil.rmtree(ROOT / "build", ignore_errors=True)

    # На Windows stdout при пайпе — cp1252; вывод PyInstaller может содержать
    # символы вне этой кодировки. Переключаемся на UTF-8 с заменой, чтобы
    # печать захваченного лога не падала с UnicodeEncodeError.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError, OSError):
        pass

    cmd = build_command(clean=not args.no_clean)
    print("+", " ".join(cmd), flush=True)
    proc = subprocess.run(
        cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    output = proc.stdout or ""
    print(output, end="" if output.endswith("\n") or not output else "\n")
    log_path = ROOT / "build" / "pyinstaller-output.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(output, encoding="utf-8", errors="replace")
    except OSError:
        pass
    if proc.returncode != 0:
        print(f"PyInstaller завершился с кодом {proc.returncode}", file=sys.stderr)
        _emit_github_errors(output)
        return proc.returncode

    exe_name = f"{APP_NAME}.exe" if sys.platform == "win32" else APP_NAME
    artifact = dist / exe_name
    if not artifact.is_file() or artifact.stat().st_size == 0:
        print(f"Артефакт не создан или пустой: {artifact}", file=sys.stderr)
        return 1
    print(f"Готово: {artifact} ({artifact.stat().st_size} байт)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
