"""Единая модель документа и загрузчики всех поддерживаемых форматов.

Документ состоит из страниц (``PageInfo``). Страница — либо картинка
(PDF/презентация после конвертации, изображение, SVG, страница CBZ),
либо текст/HTML (txt/md/csv/rtf и запасные парсеры офисных форматов).
Рендер картинки выполняется лениво под целевой размер viewport и кэшируется
(LRU), соседние страницы предзагружаются методом ``prefetch_neighbours``.
"""

from __future__ import annotations

import io
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import fallback
from .cache import CacheManager, ImageLRUCache
from .textutil import decode_bytes, markdown_to_html, markdown_to_plain, rtf_to_text

try:  # PyMuPDF >= 1.24 рекомендует имя pymupdf; fitz оставлен для совместимости.
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    try:
        import fitz
    except ImportError:  # pragma: no cover
        fitz = None  # type: ignore[assignment]

PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".ico", ".svg",
}
OFFICE_EXTENSIONS = {
    ".pptx", ".ppt", ".odp", ".docx", ".doc", ".odt", ".xlsx", ".xls", ".ods",
}
TEXT_EXTENSIONS = {".txt"}
MARKDOWN_EXTENSIONS = {".md", ".markdown"}
CSV_EXTENSIONS = {".csv", ".tsv"}
RTF_EXTENSIONS = {".rtf"}
COMIC_EXTENSIONS = {".cbz"}
SUPPORTED_EXTENSIONS = (
    PDF_EXTENSIONS
    | IMAGE_EXTENSIONS
    | OFFICE_EXTENSIONS
    | TEXT_EXTENSIONS
    | MARKDOWN_EXTENSIONS
    | CSV_EXTENSIONS
    | RTF_EXTENSIONS
    | COMIC_EXTENSIONS
)

FILE_DIALOG_FILTER = (
    "Все поддерживаемые файлы (*.pdf *.pptx *.ppt *.odp *.docx *.doc *.odt "
    "*.xlsx *.xls *.ods *.csv *.txt *.md *.rtf *.png *.jpg *.jpeg *.webp "
    "*.bmp *.gif *.svg *.cbz);;"
    "PDF (*.pdf);;"
    "Презентации (*.pptx *.ppt *.odp);;"
    "Документы и таблицы (*.docx *.doc *.odt *.xlsx *.xls *.ods *.csv *.rtf);;"
    "Текст (*.txt *.md);;"
    "Изображения (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.svg);;"
    "Комиксы CBZ (*.cbz);;"
    "Все файлы (*)"
)


def _natural_key(name: str):
    parts = re.split(r"(\d+)", name)
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def _fitz_pixmap_to_qimage(pix):
    from PySide6.QtGui import QImage

    if pix.n > 4 or (pix.n == 4 and pix.alpha == 0):
        pix = fitz.Pixmap(fitz.csRGB, pix)
    if pix.alpha:
        fmt = QImage.Format.Format_RGBA8888
    elif pix.n == 1:
        fmt = QImage.Format.Format_Grayscale8
    elif pix.n >= 3:
        fmt = QImage.Format.Format_RGB888
    else:  # pragma: no cover
        pix = fitz.Pixmap(fitz.csRGB, pix)
        fmt = QImage.Format.Format_RGB888
    stride = pix.stride
    image = QImage(pix.samples, pix.width, pix.height, stride, fmt)
    return image.copy()


def decode_image_bytes(data: bytes):
    """Декодирует картинку (Qt-плагины, запасной вариант — Pillow)."""
    from PySide6.QtGui import QImage

    image = QImage.fromData(data)
    if not image.isNull():
        return image
    try:  # pragma: no cover - запасной путь
        from PIL import Image

        with Image.open(io.BytesIO(data)) as pil:
            converted = pil.convert("RGBA")
            buf = io.BytesIO()
            converted.save(buf, format="PNG")
            image = QImage.fromData(buf.getvalue())
    except Exception:  # noqa: BLE001
        return QImage()
    return image


@dataclass
class PageInfo:
    index: int
    label: str
    kind: str  # pdf | image | svg | text | html
    text: str = ""
    text_loaded: bool = True
    monospace: bool = False
    # Источник картинки (в зависимости от kind):
    pdf_source: str = ""       # ключ источника PDF в словаре документа
    pdf_page: int = 0
    image_path: Path | None = None
    image_member: str = ""     # имя записи внутри CBZ (zip)
    natural_width: float = 800.0
    natural_height: float = 600.0

    @property
    def source_key(self) -> str:
        return self.pdf_source or str(self.image_path or self.image_member)


@dataclass
class Document:
    path: Path
    title: str
    format_label: str
    pages: list[PageInfo]
    warnings: list[str] = field(default_factory=list)
    html_pages: dict[int, str] = field(default_factory=dict, repr=False)
    work_dir: Path | None = None
    _pdf_docs: dict[str, object] = field(default_factory=dict, repr=False)
    _pdf_streams: dict[str, bytes] = field(default_factory=dict, repr=False)
    _image_cache: ImageLRUCache = field(default_factory=lambda: ImageLRUCache(max_items=9), repr=False)
    _render_sizes: dict[int, tuple[int, int]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for i, page in enumerate(self.pages):
            page.index = i

    # --- базовые свойства ---------------------------------------------
    @property
    def page_count(self) -> int:
        return len(self.pages)

    def page_label(self, index: int) -> str:
        if 0 <= index < len(self.pages):
            return self.pages[index].label
        return str(index + 1)

    # --- тексты страниц (для поиска и текстовых страниц) ----------------
    def page_text(self, index: int) -> str:
        if not (0 <= index < len(self.pages)):
            return ""
        page = self.pages[index]
        if page.text_loaded:
            return page.text
        if page.kind == "pdf":
            doc = self._pdf_docs.get(page.pdf_source)
            if doc is not None:
                try:
                    page.text = doc[page.pdf_page].get_text()  # type: ignore[index]
                except Exception:  # noqa: BLE001
                    page.text = ""
            page.text_loaded = True
        return page.text

    def find_text(self, query: str, start_page: int = 0, forward: bool = True) -> int | None:
        """Ищет первую страницу с совпадением, начиная от start_page (по кругу)."""
        if not query or not self.pages:
            return None
        needle = query.casefold()
        count = len(self.pages)
        if forward:
            order = [(start_page + i) % count for i in range(count)]
        else:
            order = [(start_page - i) % count for i in range(count)]
        for idx in order:
            if needle in self.page_text(idx).casefold():
                return idx
        return None

    def count_text(self, query: str) -> int:
        if not query:
            return 0
        needle = query.casefold()
        return sum(self.page_text(i).casefold().count(needle) for i in range(len(self.pages)))

    # --- PDF ------------------------------------------------------------
    def _register_pdf(self, key: str, doc, stream: bytes | None = None) -> None:
        self._pdf_docs[key] = doc
        if stream is not None:
            self._pdf_streams[key] = stream

    def _pdf_pages(self, source_key: str, doc) -> list[PageInfo]:
        pages: list[PageInfo] = []
        for i in range(doc.page_count):
            rect = doc[i].rect
            pages.append(
                PageInfo(
                    index=i,
                    label=f"Страница {i + 1}",
                    kind="pdf",
                    text="",
                    text_loaded=False,
                    pdf_source=source_key,
                    pdf_page=i,
                    natural_width=max(1.0, rect.width * 96.0 / 72.0),
                    natural_height=max(1.0, rect.height * 96.0 / 72.0),
                )
            )
        return pages

    # --- рендер ---------------------------------------------------------
    def render_page(self, index: int, target_w: int = 800, target_h: int = 600):
        """Возвращает QImage страницы под целевой viewport или None для текста."""
        if not (0 <= index < len(self.pages)):
            return None
        page = self.pages[index]
        if page.kind in ("text", "html"):
            return None
        bw = max(64, (max(1, target_w) // 128) * 128)
        bh = max(64, (max(1, target_h) // 128) * 128)
        key = (page.kind, page.source_key, page.pdf_page, page.image_member, bw, bh)
        cached = self._image_cache.get(key)
        if cached is not None:
            return cached
        image = self._render_page_uncached(page, bw, bh, target_w, target_h)
        if image is not None and not image.isNull():
            self._image_cache.put(key, image)
        return image

    def _render_page_uncached(self, page: PageInfo, bw: int, bh: int, target_w: int, target_h: int):
        if page.kind == "pdf":
            if fitz is None:
                return None
            doc = self._pdf_docs.get(page.pdf_source)
            if doc is None:
                return None
            try:
                pdf_page = doc[page.pdf_page]
                rect = pdf_page.rect
                candidates = []
                if bw > 0 and rect.width > 0:
                    candidates.append(bw / rect.width)
                if bh > 0 and rect.height > 0:
                    candidates.append(bh / rect.height)
                scale = min(candidates) if candidates else 1.0
                # Не рендерим бессмысленно мелко/крупно:
                scale = max(0.1, min(scale, 6.0))
                pix = pdf_page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                return _fitz_pixmap_to_qimage(pix)
            except Exception:  # noqa: BLE001
                return None
        if page.kind == "svg":
            return self._render_svg(page, target_w, target_h)
        if page.kind == "image":
            data: bytes | None = None
            if page.image_member:  # страница внутри CBZ
                try:
                    with zipfile.ZipFile(self.path) as zf:
                        data = zf.read(page.image_member)
                except (OSError, zipfile.BadZipFile, KeyError):
                    data = None
            elif page.image_path is not None:
                try:
                    data = page.image_path.read_bytes()
                except OSError:
                    data = None
            if not data:
                return None
            image = decode_image_bytes(data)
            if image.isNull():
                return image
            # Кэшируем уменьшенную копию под целевой размер, а не оригинал:
            # иначе каждая пара соседних страниц держала бы картинку целиком.
            from PySide6.QtCore import Qt

            box_w = bw if bw > 0 else image.width()
            box_h = bh if bh > 0 else image.height()
            if image.width() > box_w or image.height() > box_h:
                # KeepAspectRatio впишет картинку в целевой прямоугольник;
                # при fit_width высота ограничена условно большим значением.
                image = image.scaled(box_w, box_h, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            return image
        return None

    def _render_svg(self, page: PageInfo, target_w: int, target_h: int):
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtGui import QImage, QPainter
            from PySide6.QtSvg import QSvgRenderer
        except ImportError:  # pragma: no cover
            return None
        path = page.image_path
        if path is None:
            return None
        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            return None
        size = renderer.defaultSize()
        nat_w = size.width() if size.width() > 0 else int(page.natural_width)
        nat_h = size.height() if size.height() > 0 else int(page.natural_height)
        scale = min(target_w / max(1, nat_w), target_h / max(1, nat_h), 4.0) if target_w and target_h else 1.0
        out_w = max(1, int(nat_w * scale))
        out_h = max(1, int(nat_h * scale))
        image = QImage(out_w, out_h, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        return image

    def prefetch_neighbours(self, index: int, target_w: int, target_h: int) -> None:
        """Предзагружает соседние страницы в LRU-кэш (вызывается после навигации)."""
        for neighbour in (index - 1, index + 1):
            if 0 <= neighbour < len(self.pages):
                self.render_page(neighbour, target_w, target_h)

    def clear_render_cache(self) -> None:
        self._image_cache.clear()

    # --- жизненный цикл ---------------------------------------------------
    def close(self) -> None:
        for doc in self._pdf_docs.values():
            try:
                doc.close()  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass
        self._pdf_docs.clear()
        self._pdf_streams.clear()
        self._image_cache.clear()
        if self.work_dir is not None:
            shutil.rmtree(self.work_dir, ignore_errors=True)
            self.work_dir = None


def _error_document(path: Path, message: str, warnings: list[str] | None = None) -> Document:
    warns = list(warnings or [])
    warns.append(message)
    text = f"{message}\n\nФайл: {path}\n\nПопробуйте открыть файл другим способом или установите LibreOffice для офисных форматов."
    return Document(
        path=path,
        title=path.name,
        format_label=path.suffix.lower().lstrip(".") or "файл",
        pages=[PageInfo(index=0, label="Ошибка открытия", kind="text", text=text)],
        warnings=warns,
    )


def _load_pdf(path: Path) -> Document:
    if fitz is None:
        return _error_document(path, "Для просмотра PDF нужен PyMuPDF (модуль fitz не установлен).")
    try:
        data = path.read_bytes()
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        return _error_document(path, f"Не удалось открыть PDF: {exc}")
    try:
        document = Document(
            path=path, title=path.name, format_label="pdf", pages=[]
        )
        document._register_pdf("main", doc, data)
        document.pages = document._pdf_pages("main", doc)
        if not document.pages:
            document.pages = [PageInfo(index=0, label="Пустой PDF", kind="text", text="PDF не содержит страниц.")]
        return document
    except Exception as exc:  # noqa: BLE001
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass
        return _error_document(path, f"Не удалось прочитать страницы PDF: {exc}")


def _load_image(path: Path) -> Document:
    suffix = path.suffix.lower()
    if suffix == ".svg":
        return Document(
            path=path,
            title=path.name,
            format_label="svg",
            pages=[PageInfo(index=0, label=path.name, kind="svg", image_path=path,
                            natural_width=800, natural_height=600)],
        )
    return Document(
        path=path,
        title=path.name,
        format_label=suffix.lstrip("."),
        pages=[PageInfo(index=0, label=path.name, kind="image", image_path=path)],
    )


def _load_cbz(path: Path) -> Document:
    try:
        with zipfile.ZipFile(path) as zf:
            members = [
                info for info in zf.infolist()
                if not info.is_dir()
                and Path(info.filename).suffix.lower() in IMAGE_EXTENSIONS - {".svg", ".ico"}
            ]
    except (OSError, zipfile.BadZipFile) as exc:
        return _error_document(path, f"Не удалось открыть CBZ-архив: {exc}")
    members.sort(key=lambda info: _natural_key(info.filename))
    pages = [
        PageInfo(index=i, label=info.filename, kind="image", image_member=info.filename)
        for i, info in enumerate(members)
    ]
    if not pages:
        return _error_document(path, "В CBZ-архиве не нашлось страниц-изображений.")
    return Document(path=path, title=path.name, format_label="cbz", pages=pages)


def _text_pages_to_infos(chunks: list[tuple[str, str]], *, monospace: bool = False, kind: str = "text") -> list[PageInfo]:
    infos: list[PageInfo] = []
    for i, (label, text) in enumerate(chunks):
        infos.append(PageInfo(index=i, label=label, kind=kind, text=text, monospace=monospace))
    return infos or [PageInfo(index=0, label="Пустой файл", kind="text", text="(пустой файл)")]


def _load_markdown(path: Path) -> Document:
    text = decode_bytes(path.read_bytes())
    plain = markdown_to_plain(text)
    if len(text) <= 200_000:
        # Короткий документ — одна HTML-страница (заголовки, списки, код).
        # page.text хранит plain-версию для поиска и миниатюр.
        return Document(
            path=path,
            title=path.name,
            format_label="markdown",
            pages=[PageInfo(index=0, label="Документ", kind="html", text=plain)],
            html_pages={0: markdown_to_html(text)},
        )
    # Длинный документ — постраничный plain-текст (HTML целиком в одну страницу не поместится).
    return Document(
        path=path, title=path.name, format_label="markdown",
        pages=_text_pages_to_infos(fallback.chunk_text(plain, "Страница", per_page=80)),
    )


def _load_textual(path: Path) -> Document:
    suffix = path.suffix.lower()
    data = path.read_bytes()
    if suffix in MARKDOWN_EXTENSIONS:
        return _load_markdown(path)
    if suffix in RTF_EXTENSIONS:
        text = rtf_to_text(data)
        return Document(path=path, title=path.name, format_label="rtf",
                        pages=_text_pages_to_infos(fallback.chunk_text(text), monospace=False))
    if suffix in CSV_EXTENSIONS:
        text = decode_bytes(data)
        lines = fallback.csv_rows_to_lines(text)
        body = "\n".join(lines)
        return Document(path=path, title=path.name, format_label=suffix.lstrip("."),
                        pages=_text_pages_to_infos(fallback.chunk_text(body, "Страница", per_page=60) if body else [("CSV", "(пустой файл)")], monospace=True))
    text = decode_bytes(data)
    return Document(path=path, title=path.name, format_label="txt",
                    pages=_text_pages_to_infos(fallback.chunk_text(text), monospace=True))


def _styled_office_pages(path: Path, suffix: str) -> list[tuple[str, str, str]]:
    """Стилизованный встроенный разбор (DOCX/XLSX/ODT/ODS) с HTML-оформлением."""
    try:
        if suffix == ".docx":
            return fallback.docx_styled_pages(path)
        if suffix == ".xlsx":
            return fallback.xlsx_styled_pages(path)
        if suffix in (".odt", ".ods"):
            return fallback.odt_styled_pages(path)
    except Exception:  # noqa: BLE001 - откатываемся к текстовому разбору
        return []
    return []


def _fallback_office_pages(path: Path, suffix: str) -> tuple[list[PageInfo], list[str], dict[int, str]]:
    warnings: list[str] = []
    html_pages: dict[int, str] = {}
    styled = _styled_office_pages(path, suffix)
    if styled:
        # Страницы с оформлением (заголовки, заливки, таблицы) вместо голого текста.
        pages = [
            PageInfo(index=i, label=label, kind="html", text=text)
            for i, (label, text, _html_text) in enumerate(styled)
        ]
        html_pages = {i: _html_text for i, (_label, _text, _html_text) in enumerate(styled)}
        return pages, warnings, html_pages
    try:
        if suffix in (".pptx",):
            chunks = fallback.pptx_pages(path)
        elif suffix in (".docx",):
            chunks = fallback.docx_pages(path)
        elif suffix in (".odt",):
            chunks = fallback.odt_pages(path)
        elif suffix in (".odp",):
            chunks = fallback.odp_pages(path)
        elif suffix in (".xlsx", ".ods"):
            chunks = fallback.xlsx_pages(path) if suffix == ".xlsx" else fallback.odt_pages(path)
        elif suffix in (".doc", ".ppt", ".xls"):
            chunks = fallback.binary_strings_pages(path, suffix)
        else:  # pragma: no cover
            chunks = []
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Встроенный разбор не удался: {exc}")
        chunks = []
    if not chunks:
        warnings.append("Встроенный парсер не извлёк текст из файла.")
        chunks = [("Ошибка открытия", "Не удалось извлечь содержимое документа ни через LibreOffice, ни встроенным парсером.")]
    pages: list[PageInfo] = []
    for i, (label, text) in enumerate(chunks):
        pages.append(PageInfo(index=i, label=label, kind="text", text=text,
                              monospace=suffix in (".xlsx", ".xls", ".csv")))
    return pages, warnings, html_pages


def _try_render_pptx(path: Path, cache: CacheManager, reason: str | None) -> Document | None:
    """Пытается отрендерить слайды PPTX картинками; None при неудаче."""
    try:
        from .pptx_render import render_pptx_slides

        work = cache.new_work_dir(path.stem + "-pptx-render")
        images = render_pptx_slides(path, work)
    except Exception:  # noqa: BLE001 - откатываемся к текстовому разбору
        return None
    if not images:
        return None
    chunks = fallback.pptx_pages(path)
    pages: list[PageInfo] = []
    for i, image_path in enumerate(images):
        text = chunks[i][1] if i < len(chunks) else ""
        pages.append(
            PageInfo(index=i, label=f"Слайд {i + 1}", kind="image",
                     text=text, image_path=image_path)
        )
    warnings: list[str] = []
    if reason:
        warnings.append(
            f"LibreOffice недоступен/не сконвертировал файл: {reason}. "
            "Показан встроенный рендер слайдов: без LibreOffice внешний вид "
            "может слегка отличаться от оригинала (шрифты, диаграммы, эффекты)."
        )
    return Document(
        path=path,
        title=path.name,
        format_label="pptx (встроенный рендер)",
        pages=pages,
        warnings=warnings,
        work_dir=work,
    )


def _load_office(path: Path, cache: CacheManager) -> Document:
    suffix = path.suffix.lower()
    from .office import convert_to_pdf

    pdf_path, reason = convert_to_pdf(path, cache)
    if pdf_path is not None and fitz is not None:
        try:
            doc = fitz.open(pdf_path)
            document = Document(
                path=path,
                title=path.name,
                format_label=f"{suffix.lstrip('.')} (LibreOffice → PDF)",
                pages=[],
                warnings=[f"Оригинал не изменяется: просмотр выполняется по копии в кэше ({pdf_path.name})."],
                work_dir=pdf_path.parent,
            )
            document._register_pdf("converted", doc)
            document.pages = document._pdf_pages("converted", doc)
            if document.pages:
                return document
            document.close()
        except Exception as exc:  # noqa: BLE001
            reason = f"Не удалось открыть сконвертированный PDF: {exc}"
    # PPTX без LibreOffice: встроенный рендер слайдов картинками
    # (фон/фигуры/текст/таблицы), а не голый текст. Текстовый слой
    # для поиска при этом сохраняется из fallback.pptx_pages.
    if suffix == ".pptx":
        rendered = _try_render_pptx(path, cache, reason)
        if rendered is not None:
            return rendered
    # Запасной встроенный парсер (стилизованный HTML при доступности).
    pages, warnings, html_pages = _fallback_office_pages(path, suffix)
    if reason:
        detail = "встроенный разбор с оформлением" if html_pages else "встроенный разбор текста"
        warnings.insert(0, f"LibreOffice недоступен/не сконвертировал файл: {reason}. Показан {detail}.")
    document = Document(
        path=path,
        title=path.name,
        format_label=f"{suffix.lstrip('.')} (встроенный разбор)",
        pages=pages,
        warnings=warnings,
        html_pages=html_pages,
    )
    return document


def load_document(path: Path | str, cache: CacheManager) -> Document:
    """Открывает документ любого поддерживаемого формата (только чтение)."""
    p = Path(path)
    suffix = p.suffix.lower()
    try:
        if suffix in PDF_EXTENSIONS:
            doc = _load_pdf(p)
        elif suffix in IMAGE_EXTENSIONS:
            doc = _load_image(p)
        elif suffix in COMIC_EXTENSIONS:
            doc = _load_cbz(p)
        elif suffix in OFFICE_EXTENSIONS:
            doc = _load_office(p, cache)
        elif suffix in TEXT_EXTENSIONS or suffix in MARKDOWN_EXTENSIONS or suffix in CSV_EXTENSIONS or suffix in RTF_EXTENSIONS:
            doc = _load_textual(p)
        else:
            doc = _error_document(p, f"Формат «{suffix or 'без расширения'}» не поддерживается.")
    except OSError as exc:
        return _error_document(p, f"Не удалось прочитать файл: {exc}")
    if not doc.pages:
        doc.pages = [PageInfo(index=0, label="Пустой документ", kind="text", text="(пустой документ)")]
    for i, page in enumerate(doc.pages):
        page.index = i
    return doc
