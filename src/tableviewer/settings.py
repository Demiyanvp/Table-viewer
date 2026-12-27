"""Сохраняемые настройки и состояние чтения (JSON в %APPDATA%).

Хранит тему, видимость боковой панели, список недавних файлов и позицию
чтения (страница/слайд, режим масштаба) по каждому файлу. Файл открывается
только на чтение/запись внутри каталога настроек приложения; документы
пользователя этой подсистемой не затрагиваются.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .cache import app_data_dir

SETTINGS_FILENAME = "settings.json"
MAX_RECENT = 20


@dataclass
class RecentEntry:
    path: str
    page: int = 0
    zoom_mode: str = "fit_page"
    zoom: float = 100.0
    opened_at: float = 0.0

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "page": self.page,
            "zoom_mode": self.zoom_mode,
            "zoom": self.zoom,
            "opened_at": self.opened_at,
        }

    @staticmethod
    def from_dict(data: dict) -> "RecentEntry":
        return RecentEntry(
            path=str(data.get("path", "")),
            page=int(data.get("page", 0) or 0),
            zoom_mode=str(data.get("zoom_mode", "fit_page") or "fit_page"),
            zoom=float(data.get("zoom", 100.0) or 100.0),
            opened_at=float(data.get("opened_at", 0.0) or 0.0),
        )


@dataclass
class Settings:
    theme: str = "dark"  # dark | light | system
    sidebar_visible: bool = True
    window_width: int = 1280
    window_height: int = 820
    recent: list[RecentEntry] = field(default_factory=list)

    # --- сериализация -------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "version": 1,
            "theme": self.theme,
            "sidebar_visible": self.sidebar_visible,
            "window_width": self.window_width,
            "window_height": self.window_height,
            "recent": [r.to_dict() for r in self.recent],
        }

    @staticmethod
    def from_dict(data: dict) -> "Settings":
        recent = []
        for item in data.get("recent", []) or []:
            if isinstance(item, dict) and item.get("path"):
                recent.append(RecentEntry.from_dict(item))
        return Settings(
            theme=str(data.get("theme", "dark") or "dark"),
            sidebar_visible=bool(data.get("sidebar_visible", True)),
            window_width=int(data.get("window_width", 1280) or 1280),
            window_height=int(data.get("window_height", 820) or 820),
            recent=recent,
        )

    # --- недавние файлы / позиции ------------------------------------
    def touch(self, path: str, page: int = 0, zoom_mode: str = "fit_page", zoom: float = 100.0) -> RecentEntry:
        key = os.path.normcase(os.path.abspath(path))
        entry = None
        rest: list[RecentEntry] = []
        for item in self.recent:
            if os.path.normcase(os.path.abspath(item.path)) == key:
                entry = item
            else:
                rest.append(item)
        if entry is None:
            entry = RecentEntry(path=os.path.abspath(path))
        entry.page = page
        entry.zoom_mode = zoom_mode
        entry.zoom = zoom
        entry.opened_at = time.time()
        self.recent = [entry, *rest][:MAX_RECENT]
        return entry

    def update_position(self, path: str, page: int, zoom_mode: str, zoom: float) -> None:
        key = os.path.normcase(os.path.abspath(path))
        for item in self.recent:
            if os.path.normcase(os.path.abspath(item.path)) == key:
                item.page = page
                item.zoom_mode = zoom_mode
                item.zoom = zoom
                return

    def position_for(self, path: str) -> RecentEntry | None:
        key = os.path.normcase(os.path.abspath(path))
        for item in self.recent:
            if os.path.normcase(os.path.abspath(item.path)) == key:
                return item
        return None

    def remove(self, path: str) -> None:
        key = os.path.normcase(os.path.abspath(path))
        self.recent = [
            r for r in self.recent if os.path.normcase(os.path.abspath(r.path)) != key
        ]


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (app_data_dir() / SETTINGS_FILENAME)
        self.data = Settings()

    def load(self) -> Settings:
        try:
            raw = self.path.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                self.data = Settings.from_dict(parsed)
        except (OSError, ValueError, TypeError):
            self.data = Settings()
        return self.data

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self.data.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        except OSError:
            # Настройки — не критичный путь: не падаем из-за недоступного диска.
            pass
