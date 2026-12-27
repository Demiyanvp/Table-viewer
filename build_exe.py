"""Сборка standalone-исполняемого файла через PyInstaller.

Windows (итоговый артефакт):

    python build_exe.py
    :: внутри выполнится эквивалент:
    pyinstaller --onefile --windowed --clean --noconfirm --name TableViewer ^
        --paths src --icon assets\\tableviewer.ico ^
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
    # PyMuPDF: в разных версиях пакет называется fitz или pymupdf.
    if _has_module("fitz"):
        cmd += ["--collect-all", "fitz"]
    if _has_module("pymupdf"):
        cmd += ["--collect-all", "pymupdf"]
    for hidden in (
        "tableviewer.app",
        "tableviewer.main_window",
        "tableviewer.documents",
        "tableviewer.fallback",
        "tableviewer.office",
        "tableviewer.widgets",
        "tableviewer.themes",
        "tableviewer.settings",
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сборка TableViewer в standalone .exe (PyInstaller)")
    parser.add_argument("--no-clean", action="store_true", help="Не очищать build/dist перед сборкой")
    args = parser.parse_args(argv)

    dist = ROOT / "dist"
    if not args.no_clean and dist.exists():
        shutil.rmtree(dist, ignore_errors=True)
    if not args.no_clean:
        shutil.rmtree(ROOT / "build", ignore_errors=True)

    cmd = build_command(clean=not args.no_clean)
    print("+", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode != 0:
        print(f"PyInstaller завершился с кодом {proc.returncode}", file=sys.stderr)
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
