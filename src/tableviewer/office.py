"""Конвертация офисных документов через LibreOffice headless в PDF.

Оригинал никогда не передаётся LibreOffice напрямую: сначала его байты
копируются в сессионный кэш (``%TEMP%\\SumatraCombain\\session-...``), и уже
копия конвертируется. Поэтому исходный файл не блокируется на запись и не
может быть перезаписан/повреждён программой. Пользовательский профиль
LibreOffice задаётся отдельно на каждую конвертацию, чтобы параллельные
запуски не конфликтовали по профилю.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .cache import CacheManager

DEFAULT_TIMEOUT = 240


def find_soffice() -> Path | None:
    """Ищет исполняемый файл LibreOffice в PATH и стандартных местах Windows."""
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return Path(found)
    if os.name == "nt":  # pragma: no cover - только Windows
        candidates = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "LibreOffice"
            / "program"
            / "soffice.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "LibreOffice"
            / "program"
            / "soffice.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "LibreOffice" / "program" / "soffice.exe",
        ]
        for cand in candidates:
            if cand.is_file():
                return cand
    return None


def _creationflags() -> int:
    if os.name == "nt":  # pragma: no cover - Windows
        return subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    return 0


def convert_to_pdf(source: Path, cache: CacheManager) -> tuple[Path | None, str | None]:
    """Конвертирует копию документа в PDF в кэше.

    Возвращает ``(pdf_path, None)`` при успехе или ``(None, причина)``.
    """
    soffice = find_soffice()
    if soffice is None:
        return None, "LibreOffice не найден (нужен soffice/libreoffice в PATH или в Program Files)"
    timeout = DEFAULT_TIMEOUT
    env_timeout = os.environ.get("TABLEVIEWER_OFFICE_TIMEOUT")
    if env_timeout:
        try:
            timeout = max(10, int(env_timeout))
        except ValueError:
            timeout = DEFAULT_TIMEOUT

    work = cache.new_work_dir(source.stem)
    copied = work / source.name
    try:
        copied.write_bytes(source.read_bytes())
    except OSError as exc:
        return None, f"Не удалось прочитать файл: {exc}"

    profile_dir = work / "lo-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(soffice),
        "--headless",
        "--norestore",
        "--convert-to",
        "pdf",
        "--outdir",
        str(work),
        f"-env:UserInstallation={profile_dir.as_uri()}",
        str(copied),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_creationflags(),
        )
    except subprocess.TimeoutExpired:
        return None, f"LibreOffice не уложился в таймаут {timeout} с"
    except OSError as exc:
        return None, f"Не удалось запустить LibreOffice: {exc}"

    produced = work / (copied.stem + ".pdf")
    if proc.returncode != 0 or not produced.is_file() or produced.stat().st_size == 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else f"код выхода {proc.returncode}"
        return None, f"LibreOffice не сконвертировал файл ({reason})"
    return produced, None
