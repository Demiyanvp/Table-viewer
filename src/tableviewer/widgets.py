"""Виджеты просмотра страницы и боковой панели миниатюр.

PageView отображает текущую страницу документа в QScrollArea. Картиночные
страницы рендерятся под размер viewport (резко при любом масштабе),
текстовые — в read-only QTextEdit. Боковая панель генерирует миниатюры
инкрементально (по таймеру), чтобы документы на сотни страниц не тормозили
открытие.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .documents import Document


def _thumb_icon(pixmap: QPixmap) -> QIcon:
    """Иконка миниатюры с явными Normal/Active/Selected-вариантами.

    Без явного Selected-варианта Qt при отрисовке выбранного элемента
    запрашивает QIcon.Mode.Selected и синтезирует его сам — смешивая
    пиксмап с палитровым Highlight (на Windows это системный акцентный
    цвет), отчего миниатюра выбранного слайда становилась розово-бордовой.
    """
    icon = QIcon()
    icon.addPixmap(pixmap, QIcon.Mode.Normal)
    icon.addPixmap(pixmap, QIcon.Mode.Active)
    icon.addPixmap(pixmap, QIcon.Mode.Selected)
    return icon


def _fit_size(src_w: int, src_h: int, box_w: int, box_h: int) -> tuple[int, int]:
    if src_w <= 0 or src_h <= 0:
        return max(1, box_w), max(1, box_h)
    if box_w <= 0 or box_h <= 0:
        return src_w, src_h
    scale = min(box_w / src_w, box_h / src_h)
    return max(1, int(src_w * scale)), max(1, int(src_h * scale))


class PageView(QWidget):
    """Отображение одной страницы документа с масштабированием."""

    zoom_wheel_requested = Signal(int)  # направление: +1 крупнее, -1 мельче
    layout_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document: Document | None = None
        self._page_index = 0
        self._zoom_mode = "fit_page"
        self._zoom = 100.0
        self._search_query = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # NoFocus: иначе QScrollArea забирает фокус (особенно в fullscreen,
        # когда тулбар скрыт) и перехватывает стрелки/PageUp/PageDown под
        # прокрутку — перелистывание клавишами перестаёт работать.
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.stack = QStackedWidget(self.scroll)
        self.image_label = QLabel(self.stack)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setAcceptDrops(False)
        self.text_edit = QTextEdit(self.stack)
        self.text_edit.setReadOnly(True)
        self.text_edit.setAcceptDrops(False)
        self.text_edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        # Контекстное меню текстовой области намеренно минимально:
        # только копирование выделенного текста, без каких-либо действий
        # с файлом или устройством вывода.
        self.text_edit.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.text_edit.customContextMenuRequested.connect(self._show_text_context_menu)
        self.stack.addWidget(self.image_label)
        self.stack.addWidget(self.text_edit)
        self.scroll.setWidget(self.stack)
        layout.addWidget(self.scroll)

        self.scroll.viewport().installEventFilter(self)
        self.text_edit.viewport().installEventFilter(self)

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(120)
        self._resize_timer.timeout.connect(self._relayout)

    # --- контекст-меню текста: только «Копировать» ----------------------
    def _show_text_context_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        copy_action = menu.addAction("Копировать")
        copy_action.setEnabled(bool(self.text_edit.textCursor().selectedText()))
        copy_action.triggered.connect(self.text_edit.copy)
        menu.exec(self.text_edit.viewport().mapToGlobal(pos))

    # --- публичный API ----------------------------------------------------
    def set_document(self, document: Document | None) -> None:
        self._document = document
        self._page_index = 0

    def set_zoom(self, mode: str, zoom: float) -> None:
        self._zoom_mode = mode
        self._zoom = zoom
        self._relayout()

    def set_search_query(self, query: str) -> None:
        self._search_query = query
        self._apply_text_search()

    def search_query(self) -> str:
        return self._search_query

    def current_page(self) -> int:
        return self._page_index

    def show_page(self, index: int) -> None:
        self._page_index = index
        self._relayout(reset_scroll=True)
        if self._document is not None:
            target_w, target_h = self._render_target()
            self._document.prefetch_neighbours(index, target_w, target_h)

    def refresh(self) -> None:
        self._relayout()

    # --- внутреннее -------------------------------------------------------
    def _viewport_size(self) -> tuple[int, int]:
        size = self.scroll.viewport().size()
        return max(1, size.width()), max(1, size.height())

    def _device_pixel_ratio(self) -> float:
        """Физических пикселей на логический: 1.5 при масштабе Windows 150%.

        Без учёта DPR на 4K-досках страница рендерится в логических
        пикселях и растягивается системой — заметно мылит картинку.
        """
        try:
            dpr = float(self.scroll.viewport().devicePixelRatio())
        except Exception:  # noqa: BLE001
            return 1.0
        return dpr if dpr > 0 else 1.0

    def _render_target(self) -> tuple[int, int]:
        vw, vh = self._viewport_size()
        doc = self._document
        page = doc.pages[self._page_index] if doc and 0 <= self._page_index < doc.page_count else None
        nat_w = float(page.natural_width) if page else vw
        nat_h = float(page.natural_height) if page else vh
        if self._zoom_mode == "fit_page":
            logical_w, logical_h = max(1, vw - 24), max(1, vh - 24)
        elif self._zoom_mode == "fit_width":
            logical_w = max(1, vw - 24)
            logical_h = max(1, int((vw - 24) * (nat_h / max(1.0, nat_w)) * 4))
        else:
            factor = self._zoom / 100.0
            logical_w, logical_h = max(1, int(nat_w * factor)), max(1, int(nat_h * factor))
        dpr = self._device_pixel_ratio()
        return max(1, int(round(logical_w * dpr))), max(1, int(round(logical_h * dpr)))

    def _relayout(self, reset_scroll: bool = False) -> None:
        doc = self._document
        if doc is None or doc.page_count == 0:
            self.stack.setCurrentWidget(self.image_label)
            self.image_label.clear()
            self.image_label.setText("Нет открытого документа")
            self.layout_changed.emit()
            return
        if not (0 <= self._page_index < doc.page_count):
            self._page_index = 0
        page = doc.pages[self._page_index]

        if page.kind in ("text", "html"):
            self._show_text_page(doc, page.index)
        else:
            self._show_image_page(doc, page.index)
        if reset_scroll:
            self.scroll.verticalScrollBar().setValue(0)
            self.scroll.horizontalScrollBar().setValue(0)
        self.layout_changed.emit()

    def _show_image_page(self, doc: Document, index: int) -> None:
        self.scroll.setWidgetResizable(False)
        self.stack.setCurrentWidget(self.image_label)
        vw, vh = self._viewport_size()
        target_w, target_h = self._render_target()
        image = doc.render_page(index, target_w, target_h)
        if image is None or image.isNull():
            self.image_label.setPixmap(QPixmap())
            self.image_label.setText("Не удалось отобразить страницу")
            self.stack.setFixedSize(max(1, vw - 24), max(1, vh - 24))
            return
        page = doc.pages[index]
        if self._zoom_mode == "fit_page":
            disp_w, disp_h = _fit_size(image.width(), image.height(), max(1, vw - 24), max(1, vh - 24))
        elif self._zoom_mode == "fit_width":
            disp_w = max(1, vw - 24)
            disp_h = max(1, int(image.height() * disp_w / max(1, image.width())))
        else:
            factor = self._zoom / 100.0
            # Рендер целится в физические пиксели (DPR): размеры изображения
            # переводим обратно в логические, чтобы дисплейный размер не вырос.
            dpr_now = self._device_pixel_ratio()
            nat_w = page.natural_width if page.kind == "pdf" else float(image.width()) / dpr_now
            nat_h = page.natural_height if page.kind == "pdf" else float(image.height()) / dpr_now
            # Для PDF natural — точки при 96 dpi; для растровых изображений 100% = исходные пиксели.
            if page.kind == "pdf":
                disp_w = max(1, int(nat_w * factor))
                disp_h = max(1, int(nat_h * factor))
            else:
                disp_w = max(1, int(nat_w * factor))
                disp_h = max(1, int(nat_h * factor))
        dpr = self._device_pixel_ratio()
        pixmap = QPixmap.fromImage(image).scaled(
            max(1, int(round(disp_w * dpr))), max(1, int(round(disp_h * dpr))),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        # Пиксмап в физических пикселях при логическом размере виджета:
        # на HiDPI/4K Qt покажет его без растяжения-мыла.
        pixmap.setDevicePixelRatio(dpr)
        self.image_label.setText("")
        self.image_label.setPixmap(pixmap)
        self.image_label.setFixedSize(disp_w, disp_h)
        self.stack.setFixedSize(disp_w, disp_h)

    def _show_text_page(self, doc: Document, index: int) -> None:
        self.scroll.setWidgetResizable(True)
        self.stack.setCurrentWidget(self.text_edit)
        page = doc.pages[index]
        font = QFont("Consolas", 11) if page.monospace else QFont("Segoe UI", 11)
        font.setStyleHint(QFont.StyleHint.Monospace if page.monospace else QFont.StyleHint.SansSerif)
        factor = self._zoom / 100.0 if self._zoom_mode == "custom" else 1.0
        font.setPointSizeF(max(6.0, min(36.0, 11.0 * factor)))
        self.text_edit.setFont(font)
        html = doc.html_pages.get(index)
        if html:
            self.text_edit.setHtml(html)
        else:
            self.text_edit.setPlainText(doc.page_text(index))
        self._apply_text_search()

    def _apply_text_search(self) -> None:
        if self.stack.currentWidget() is not self.text_edit:
            return
        if self._search_query:
            self.text_edit.find(self._search_query)

    # --- события ----------------------------------------------------------
    def eventFilter(self, watched, event):  # noqa: N802 - имя API Qt
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.Resize and watched is self.scroll.viewport():
            self._resize_timer.start()
        elif event.type() == QEvent.Type.Wheel:
            modifiers = event.modifiers()
            if modifiers & Qt.KeyboardModifier.ControlModifier:
                direction = 1 if event.angleDelta().y() > 0 else -1
                self.zoom_wheel_requested.emit(direction)
                return True
        return super().eventFilter(watched, event)


class ThumbnailSidebar(QWidget):
    """Боковая панель миниатюр/слайдов с инкрементальной генерацией."""

    page_selected = Signal(int)

    THUMB_W = 176
    THUMB_H = 132

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._document: Document | None = None
        self._generated: set[int] = set()
        self._queue: list[int] = []
        self._generation = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.list = QListWidget(self)
        self.list.setIconSize(QPixmap(self.THUMB_W, self.THUMB_H).size())
        # IconMode: миниатюра сверху, подпись страницы под ней (как в SumatraPDF).
        # ResizeMode.Adjust обязателен: иначе сетка считается один раз по ширине
        # на момент создания (вкладка ещё скрыта/узкая) и миниатюры накладываются
        # друг на друга после показа — вплоть до следующего polish (смены темы).
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setWrapping(True)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSpacing(6)
        self.list.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self.list)
        # Панель уже иконки не бывает: иначе сетке негде развернуться в колонку.
        self.setMinimumWidth(self.THUMB_W + 24)

        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._generate_batch)

    def set_document(self, document: Document | None) -> None:
        self._generation += 1
        self._document = document
        self._generated.clear()
        self._queue = []
        self.list.clear()
        if document is None:
            return
        for i in range(document.page_count):
            item = QListWidgetItem(document.page_label(i))
            item.setData(Qt.ItemDataRole.UserRole, i)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.list.addItem(item)
        self._queue = list(range(document.page_count))
        self._timer.start()
        # Виджет мог быть скрыт/не разложен на момент добавления элементов.
        QTimer.singleShot(0, self._relayout_items)

    def _relayout_items(self) -> None:
        """Пересчитывает сетку IconMode под текущую ширину (антидот наложения)."""
        try:
            self.list.doItemsLayout()
        except (AttributeError, RuntimeError):
            pass

    def resizeEvent(self, event):  # noqa: N802 - API Qt
        super().resizeEvent(event)
        QTimer.singleShot(0, self._relayout_items)

    def showEvent(self, event):  # noqa: N802 - API Qt
        super().showEvent(event)
        QTimer.singleShot(0, self._relayout_items)

    def set_current_page(self, index: int) -> None:
        if not (0 <= index < self.list.count()):
            return
        self.list.blockSignals(True)
        try:
            self.list.setCurrentRow(index)
        finally:
            self.list.blockSignals(False)
        self._prioritise(index)
        self._generate_one(index)
        item = self.list.item(index)
        if item is not None:
            self.list.scrollToItem(item, QListWidget.ScrollHint.EnsureVisible)

    def stop(self) -> None:
        self._timer.stop()
        self._generation += 1
        self._queue = []

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        index = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(index, int):
            self.page_selected.emit(index)

    def _prioritise(self, index: int) -> None:
        neighbours = [i for i in (index, index - 1, index + 1, index - 2, index + 2)
                      if 0 <= i < self.list.count() and i not in self._generated]
        self._queue = neighbours + [i for i in self._queue if i not in neighbours]

    def _generate_batch(self) -> None:
        if self._document is None or not self._queue:
            self._timer.stop()
            return
        for _ in range(3):
            if not self._queue:
                break
            self._generate_one(self._queue.pop(0))

    def _generate_one(self, index: int) -> None:
        doc = self._document
        if doc is None or index in self._generated or not (0 <= index < self.list.count()):
            return
        pixmap = self._make_thumbnail(doc, index)
        item = self.list.item(index)
        if item is not None and not pixmap.isNull():
            item.setIcon(_thumb_icon(pixmap))
        self._generated.add(index)
        if index in self._queue:
            self._queue.remove(index)
        # Иконка меняет размер элемента — сетка должна пересчитаться сразу,
        # иначе соседние миниатюры остаются на старых позициях и перекрываются.
        self._relayout_items()

    def _make_thumbnail(self, doc: Document, index: int) -> QPixmap:
        page = doc.pages[index]
        if page.kind in ("text", "html"):
            return self._text_thumbnail(doc, index)
        # DPR панели: на 4K-масштабе миниатюра иначе растянется из 176px.
        try:
            dpr = float(self.list.devicePixelRatio())
        except Exception:  # noqa: BLE001
            dpr = 1.0
        if dpr <= 0:
            dpr = 1.0
        image = doc.render_page(index, int(self.THUMB_W * 2 * dpr), int(self.THUMB_H * 2 * dpr))
        if image is None or image.isNull():
            return QPixmap()
        pixmap = QPixmap.fromImage(image).scaled(
            max(1, int(round(self.THUMB_W * dpr))), max(1, int(round(self.THUMB_H * dpr))),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(dpr)
        return pixmap

    def _text_thumbnail(self, doc: Document, index: int) -> QPixmap:
        try:
            dpr = float(self.list.devicePixelRatio())
        except Exception:  # noqa: BLE001
            dpr = 1.0
        if dpr <= 0:
            dpr = 1.0
        pixmap = QPixmap(max(1, int(round(self.THUMB_W * dpr))), max(1, int(round(self.THUMB_H * dpr))))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(QColor("#ffffff"))
        painter = QPainter(pixmap)
        painter.scale(dpr, dpr)
        painter.setPen(QColor("#222222"))
        font = QFont("Segoe UI", 8)
        painter.setFont(font)
        text = doc.page_text(index).replace("\t", "  ")
        lines: list[str] = []
        for raw in text.splitlines()[:16]:
            line = raw.strip()
            while len(line) > 34:
                lines.append(line[:34])
                line = line[34:]
            if line:
                lines.append(line)
            if len(lines) >= 14:
                break
        y = 14
        for line in lines[:13]:
            painter.drawText(8, y, line[:34])
            y += 10
        painter.end()
        return pixmap


class SearchBar(QWidget):
    """Панель поиска по тексту документа (Ctrl+F)."""

    find_next = Signal()
    find_previous = Signal()
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("searchBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(QLabel("Найти:", self))
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Текст для поиска…")
        self.edit.returnPressed.connect(self.find_next.emit)
        layout.addWidget(self.edit, 1)
        self.count_label = QLabel("", self)
        layout.addWidget(self.count_label)
        self.prev_button = QPushButton("↑ Назад", self)
        self.prev_button.clicked.connect(self.find_previous.emit)
        layout.addWidget(self.prev_button)
        self.next_button = QPushButton("Вперёд ↓", self)
        self.next_button.clicked.connect(self.find_next.emit)
        layout.addWidget(self.next_button)
        self.close_button = QPushButton("✕", self)
        self.close_button.clicked.connect(self.closed.emit)
        layout.addWidget(self.close_button)

    def query(self) -> str:
        return self.edit.text().strip()

    def set_count(self, text: str) -> None:
        self.count_label.setText(text)

    def focus_input(self) -> None:
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self.edit.selectAll()
