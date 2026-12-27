"""Запасные встроенные парсеры офисных форматов (без LibreOffice).

Используются, когда LibreOffice не установлен или конвертация не удалась.
Это текстовый предпросмотр «по структуре файла»: для DOCX/ODT/ODP/XLSX —
разбор ZIP+XML стандартными средствами, для PPTX — python-pptx (если есть)
или разбор слайдов XML, для устаревших бинарных DOC/PPT/XLS — извлечение
читаемых строк. Точность ниже, чем у LibreOffice, но содержимое документа
остаётся доступным для чтения и поиска.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .textutil import decode_bytes

MAX_TEXT_CHARS = 2_000_000


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _elem_text(elem) -> str:
    return "".join(node.text or "" for node in elem.iter() if _local(node.tag) == "t")


def _nam_key(name: str):
    parts = re.split(r"(\d+)", name)
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def _read_zip_xml(zf: zipfile.ZipFile, member: str):
    try:
        data = zf.read(member)
    except KeyError:
        return None
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def _docx_xml_pages(path: Path) -> list[tuple[str, str]]:
    try:
        with zipfile.ZipFile(path) as zf:
            root = _read_zip_xml(zf, "word/document.xml")
    except (OSError, zipfile.BadZipFile):
        return []
    if root is None:
        return []
    lines: list[str] = []
    for elem in root.iter():
        if _local(elem.tag) != "p":
            continue
        parts: list[str] = []
        for run in elem.iter():
            local = _local(run.tag)
            if local == "t":
                parts.append(run.text or "")
            elif local == "tab":
                parts.append("\t")
            elif local == "br":
                parts.append("\n")
        text = "".join(parts).strip()
        if text:
            lines.append(text)
    if not lines:
        return []
    return _chunk_lines(lines, "Страница")


def _docx_python_docx_pages(path: Path) -> list[tuple[str, str]]:
    try:
        import docx  # python-docx
    except ImportError:
        return []
    try:
        doc = docx.Document(str(path))
    except Exception:  # noqa: BLE001 - битый/нестандартный файл
        return []
    lines: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            lines.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
    return _chunk_lines(lines, "Страница") if lines else []


def docx_pages(path: Path) -> list[tuple[str, str]]:
    return _docx_xml_pages(path) or _docx_python_docx_pages(path)


def _odt_like_pages(path: Path, *, per_page_element: str | None) -> list[tuple[str, str]]:
    """ODT: страницы = куски текста; ODP: страница = draw:page."""
    try:
        with zipfile.ZipFile(path) as zf:
            root = _read_zip_xml(zf, "content.xml")
    except (OSError, zipfile.BadZipFile):
        return []
    if root is None:
        return []
    pages: list[tuple[str, str]] = []

    def block_lines(container) -> list[str]:
        lines: list[str] = []
        for elem in container.iter():
            if _local(elem.tag) in ("p", "h"):
                text = "".join(
                    (node.text or "") + ("\t" if _local(node.tag) == "tab" else " " if _local(node.tag) == "s" else "")
                    for node in elem.iter()
                    if _local(node.tag) in ("span", "a", "tab", "s") or node is elem
                )
                if not text.strip():
                    text = "".join(n.text or "" for n in elem.iter())
                text = text.strip()
                if text:
                    lines.append(text)
        return lines

    if per_page_element:
        containers = [e for e in root.iter() if _local(e.tag) == per_page_element]
        for idx, container in enumerate(containers, 1):
            lines = block_lines(container)
            pages.append((f"Слайд {idx}", "\n".join(lines) or f"Слайд {idx}"))
        return pages
    lines = block_lines(root)
    return _chunk_lines(lines, "Страница")


def odt_pages(path: Path) -> list[tuple[str, str]]:
    return _odt_like_pages(path, per_page_element=None)


def odp_pages(path: Path) -> list[tuple[str, str]]:
    return _odt_like_pages(path, per_page_element="page")


# --- PPTX -------------------------------------------------------------------


def _shape_texts(shape, lines: list[str]) -> None:
    if getattr(shape, "shape_type", None) is not None and str(shape.shape_type) == "GROUP (6)":
        for sub in shape.shapes:
            _shape_texts(sub, lines)
        return
    if hasattr(shape, "shapes"):  # group shape без совпадения по типу
        try:
            for sub in shape.shapes:
                _shape_texts(sub, lines)
            return
        except Exception:  # noqa: BLE001
            pass
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
        return
    text_frame = getattr(shape, "text_frame", None)
    if text_frame is not None:
        text = text_frame.text.strip()
        if text:
            lines.append(text)
        return
    if getattr(shape, "has_chart", False):
        lines.append("[диаграмма]")


def _pptx_python_pptx_pages(path: Path) -> list[tuple[str, str]]:
    try:
        from pptx import Presentation
    except ImportError:
        return []
    try:
        prs = Presentation(str(path))
    except Exception:  # noqa: BLE001
        return []
    pages: list[tuple[str, str]] = []
    for idx, slide in enumerate(prs.slides, 1):
        lines: list[str] = []
        title = ""
        try:
            if slide.shapes.title is not None:
                title = (slide.shapes.title.text or "").strip()
        except Exception:  # noqa: BLE001
            title = ""
        for shape in slide.shapes:
            _shape_texts(shape, lines)
        try:
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
        except Exception:  # noqa: BLE001
            notes = ""
        if notes:
            lines.extend(["", "--- Заметки докладчика ---", notes])
        header = title or f"Слайд {idx}"
        body = "\n".join(lines).strip()
        if body and not body.startswith(header):
            body = f"{header}\n{body}" if title else body
        pages.append((f"Слайд {idx}", body or f"Слайд {idx}\n(пустой слайд)"))
    return pages


def _pptx_xml_pages(path: Path) -> list[tuple[str, str]]:
    try:
        with zipfile.ZipFile(path) as zf:
            names = [
                n for n in zf.namelist()
                if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)
            ]
            names.sort(key=_nam_key)
            roots = [_read_zip_xml(zf, n) for n in names]
    except (OSError, zipfile.BadZipFile):
        return []
    pages: list[tuple[str, str]] = []
    for idx, root in enumerate(roots, 1):
        if root is None:
            continue
        lines: list[str] = []
        for elem in root.iter():
            local = _local(elem.tag)
            if local == "sp":
                text = " ".join(
                    (n.text or "") for n in elem.iter() if _local(n.tag) == "t"
                ).strip()
                # подзаголовки/абзацы a:p лучше разделять; грубо — по a:p
                paras = []
                for p in elem.iter():
                    if _local(p.tag) == "p":
                        t = "".join((n.text or "") for n in p.iter() if _local(n.tag) == "t").strip()
                        if t:
                            paras.append(t)
                lines.extend(paras or ([text] if text else []))
            elif local == "tbl":
                for tr in elem.iter():
                    if _local(tr.tag) == "tr":
                        cells = [
                            "".join((n.text or "") for n in tc.iter() if _local(n.tag) == "t").strip()
                            for tc in tr.iter() if _local(tc.tag) == "tc"
                        ]
                        if any(cells):
                            lines.append(" | ".join(cells))
        pages.append((f"Слайд {idx}", "\n".join(lines) or f"Слайд {idx}\n(пустой слайд)"))
    return pages


def pptx_pages(path: Path) -> list[tuple[str, str]]:
    return _pptx_python_pptx_pages(path) or _pptx_xml_pages(path)


# --- XLSX -------------------------------------------------------------------


def _xlsx_openpyxl_pages(path: Path) -> list[tuple[str, str]]:
    try:
        import openpyxl
    except ImportError:
        return []
    try:
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        return []
    pages: list[tuple[str, str]] = []
    try:
        for ws in wb.worksheets:
            lines: list[str] = []
            for row in ws.iter_rows(values_only=True):
                values = ["" if v is None else str(v) for v in row]
                while values and values[-1] == "":
                    values.pop()
                if any(values):
                    lines.append("\t".join(values))
            pages.extend(_chunk_lines(lines, f"Лист «{ws.title}»", per_page=80))
    finally:
        wb.close()
    return pages


def _xlsx_xml_pages(path: Path) -> list[tuple[str, str]]:
    try:
        with zipfile.ZipFile(path) as zf:
            shared_root = _read_zip_xml(zf, "xl/sharedStrings.xml")
            shared: list[str] = []
            if shared_root is not None:
                for si in shared_root:
                    if _local(si.tag) == "si":
                        shared.append("".join((n.text or "") for n in si.iter() if _local(n.tag) == "t"))
            sheet_names = sorted(
                (n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                key=_nam_key,
            )
            pages: list[tuple[str, str]] = []
            for idx, name in enumerate(sheet_names, 1):
                root = _read_zip_xml(zf, name)
                if root is None:
                    continue
                lines: list[str] = []
                for row in root.iter():
                    if _local(row.tag) != "row":
                        continue
                    cells: list[str] = []
                    for c in row.iter():
                        if _local(c.tag) != "c":
                            continue
                        v_text = ""
                        is_text = c.get("t") == "s"
                        for child in c:
                            if _local(child.tag) == "v":
                                v_text = child.text or ""
                            elif _local(child.tag) == "is":
                                v_text = "".join((n.text or "") for n in child.iter() if _local(n.tag) == "t")
                        if is_text:
                            try:
                                v_text = shared[int(v_text)]
                            except (ValueError, IndexError):
                                v_text = ""
                        cells.append(v_text)
                    if any(cells):
                        lines.append("\t".join(cells))
                pages.extend(_chunk_lines(lines, f"Лист {idx}", per_page=80))
            return pages
    except (OSError, zipfile.BadZipFile):
        return []
    return []


def xlsx_pages(path: Path) -> list[tuple[str, str]]:
    return _xlsx_openpyxl_pages(path) or _xlsx_xml_pages(path)


# --- Устаревшие бинарные форматы и общие помощники --------------------------


def binary_strings_pages(path: Path, label: str) -> list[tuple[str, str]]:
    """Извлекает читаемые строки из бинарного DOC/PPT/XLS (последний запасной вариант)."""
    try:
        data = path.read_bytes()
    except OSError:
        return []
    chunks: list[str] = []
    for decoded in (decode_bytes(data), data.decode("utf-16le", errors="ignore")):
        runs = re.findall(r"[^\x00-\x08\x0b-\x1f\x7f]{4,}", decoded)
        cleaned = [re.sub(r"\s+", " ", r).strip() for r in runs]
        cleaned = [c for c in cleaned if len(c) >= 4 and any(ch.isalpha() for ch in c)]
        if len(cleaned) > len(chunks):
            chunks = cleaned
    # Убираем соседние дубли и ограничиваем объём.
    deduped: list[str] = []
    seen: set[str] = set()
    for line in chunks:
        if line in seen:
            continue
        seen.add(line)
        deduped.append(line)
    text = "\n".join(deduped)[:MAX_TEXT_CHARS]
    if not text.strip():
        return []
    note = f"{label}: извлечён текстовый слой без форматирования (LibreOffice не установлен).\n\n"
    return _chunk_lines((note + text).splitlines(), "Страница")


def _chunk_lines(lines: list[str], label_prefix: str, per_page: int = 160) -> list[tuple[str, str]]:
    if not lines:
        return []
    pages: list[tuple[str, str]] = []
    for start in range(0, len(lines), per_page):
        chunk = lines[start : start + per_page]
        number = start // per_page + 1
        label = f"{label_prefix} {number}" if len(lines) > per_page else label_prefix
        pages.append((label, "\n".join(chunk)))
    return pages


def chunk_text(text: str, label_prefix: str = "Страница", per_page: int = 160) -> list[tuple[str, str]]:
    return _chunk_lines(text.splitlines(), label_prefix, per_page=per_page)


def csv_rows_to_lines(text: str) -> list[str]:
    import csv
    import io

    sample_lines = [ln for ln in text.splitlines() if ln.strip()][:5]
    delimiter = ","
    best = -1
    for cand in (",", ";", "\t", "|"):
        count = sum(ln.count(cand) for ln in sample_lines)
        if count > best:
            best = count
            delimiter = cand
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    lines: list[str] = []
    for row in reader:
        values = [cell.strip() for cell in row]
        if any(values):
            lines.append("\t".join(values))
    return lines
