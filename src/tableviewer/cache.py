"""Кэш временных файлов конвертации и каталоги приложения.

Конвертация офисных документов (LibreOffice headless -> PDF) никогда не
работает с оригиналом: файл сначала копируется (чтением байтов) в сессионный
каталог внутри ``%TEMP%\\SumatraCombain``. Оригинал не блокируется на запись
и не может быть перезаписан. Сессионный каталог удаляется при закрытии
документа / приложения.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from collections import OrderedDict
from pathlib import Path

# Имя каталога кэша на диске задано требованием к продукту.
CACHE_ROOT_NAME = "SumatraCombain"
APP_DIR_NAME = "TableViewer"


def temp_cache_root() -> Path:
    """Корень кэша: ``%TEMP%\\SumatraCombain`` (или ``$TMPDIR/...`` на Linux)."""
    base = os.environ.get("TEMP") or os.environ.get("TMPDIR") or tempfile.gettempdir()
    return Path(base) / CACHE_ROOT_NAME


def app_data_dir() -> Path:
    """Каталог настроек: ``%APPDATA%\\TableViewer`` на Windows,
    ``~/.config/TableViewer`` на Linux, ``~/Library/Application Support/...``
    на macOS. Создаётся при первом обращении на запись."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_DIR_NAME
    if os.name == "nt":  # pragma: no cover - Windows без APPDATA (редко)
        return Path.home() / "AppData" / "Roaming" / APP_DIR_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / APP_DIR_NAME
    if os.name == "posix" and os.uname().sysname == "Darwin":  # pragma: no cover
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    return Path.home() / ".config" / APP_DIR_NAME


def prune_stale_cache(max_age_seconds: float = 7 * 24 * 3600) -> None:
    """Удаляет протухшие сессионные каталоги прошлых запусков. Best effort."""
    root = temp_cache_root()
    if not root.is_dir():
        return
    now = time.time()
    try:
        children = list(root.iterdir())
    except OSError:
        return
    for child in children:
        try:
            if child.is_dir() and (now - child.stat().st_mtime) > max_age_seconds:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


class CacheManager:
    """Владелец сессионного каталога кэша одного запуска приложения."""

    def __init__(self) -> None:
        self._root = temp_cache_root()
        self._session: Path | None = None

    @property
    def root(self) -> Path:
        return self._root

    def session_dir(self) -> Path:
        if self._session is None:
            self._root.mkdir(parents=True, exist_ok=True)
            self._session = Path(tempfile.mkdtemp(prefix="session-", dir=self._root))
        return self._session

    def new_work_dir(self, stem: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)[:60] or "doc"
        work = Path(tempfile.mkdtemp(prefix=f"{safe}-", dir=self.session_dir()))
        return work

    def cleanup_session(self) -> None:
        if self._session is not None:
            shutil.rmtree(self._session, ignore_errors=True)
            self._session = None


class ImageLRUCache:
    """Небольшой LRU-кэш отрисованных страниц (ключ -> QImage/объект).

    Хранит не более ``max_items`` страниц; при превышении вытесняет самые
    давние. Используется для предзагрузки соседних страниц PDF/презентаций.
    """

    def __init__(self, max_items: int = 9) -> None:
        self.max_items = max(1, max_items)
        self._data: "OrderedDict[object, object]" = OrderedDict()

    def get(self, key):
        if key in self._data:
            self._data.move_to_end(key)
            return self._data[key]
        return None

    def put(self, key, value) -> None:
        self._data[key] = value
        self._data.move_to_end(key)
        while len(self._data) > self.max_items:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()

    def __contains__(self, key) -> bool:
        return key in self._data

    def __len__(self) -> int:
        return len(self._data)
