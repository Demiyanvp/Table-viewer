"""Иконка приложения для окна и панели задач (быстрый запуск).

В замороженном exe PNG бандлится PyInstaller как data в корень
``sys._MEIPASS``; в dev-режиме берётся из ``assets/`` в корне
репозитория. Ресурсная иконка exe (--icon) покрывает ярлыки и сам
exe, а эта — живое окно: заголовок и кнопку на панели задач.

Кроме детального PNG 256px в QIcon добавляются упрощённые варианты
16/20/24/32 (та же идея, что в scripts/make_icon.py): один большой
пиксмап, уменьшенный до 16px, на панели задач выглядит бледной кашей.
"""

from __future__ import annotations

import sys
from pathlib import Path

_BG = "#094771"
_FG = "#ffffff"


def _candidate_paths():
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        base = Path(meipass)
        yield base / "tableviewer.png"
        yield base / "assets" / "tableviewer.png"
    # src/tableviewer/icons.py -> parents[2] = корень репозитория.
    yield Path(__file__).resolve().parents[2] / "assets" / "tableviewer.png"


def _small_pixmap(size: int):
    """Упрощённый глиф для мелких размеров: синий квадрат + белая «T»."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainter, QPixmap

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    margin = max(1.0, size * 0.04)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(_BG))
    painter.drawRoundedRect(
        margin, margin, size - 2 * margin, size - 2 * margin,
        max(2.0, size * 0.18), max(2.0, size * 0.18),
    )
    painter.setBrush(QColor(_FG))
    bar_h = max(2.0, size * 0.20)
    stem_w = max(2.0, size * 0.22)
    top = size * 0.26
    painter.drawRoundedRect(
        size * 0.22, top, size * 0.56, bar_h,
        max(1.0, size * 0.05), max(1.0, size * 0.05),
    )
    painter.drawRoundedRect(
        size / 2 - stem_w / 2, top + bar_h, stem_w, size * 0.78 - top - bar_h,
        max(1.0, size * 0.05), max(1.0, size * 0.05),
    )
    painter.end()
    return pixmap


def load_app_icon():
    """QIcon приложения (пустой, если файл не найден — не падаем)."""
    from PySide6.QtGui import QIcon, QPixmap

    icon = QIcon()
    for path in _candidate_paths():
        if path.is_file():
            base = QPixmap(str(path))
            if not base.isNull():
                icon.addPixmap(base, QIcon.Mode.Normal)
                break
    for size in (16, 20, 24, 32, 48):
        icon.addPixmap(_small_pixmap(size), QIcon.Mode.Normal)
    return icon
