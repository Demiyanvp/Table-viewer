"""Запасные встроенные парсеры офисных форматов (без LibreOffice).

Используются, когда LibreOffice не установлен или конвертация не удалась.
Это текстовый предпросмотр «по структуре файла»: для DOCX/ODT/ODP/XLSX —
разбор ZIP+XML стандартными средствами, для PPTX — python-pptx (если есть)
или разбор слайдов XML, для устаревших бинарных DOC/PPT/XLS — извлечение
читаемых строк. Точность ниже, чем у LibreOffice, но содержимое документа
остаётся доступным для чтения и поиска.
"""

from __future__ import annotations

import html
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
        lines.extend(_chart_text_lines(shape))
        return
    lines.extend(_smartart_text_lines(shape))


def _fmt_chart_value(value) -> str:
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return str(value)
    if fv == int(fv) and abs(fv) < 1e15:
        return str(int(fv))
    return f"{fv:.2f}".rstrip("0").rstrip(".")


def _smartart_text_lines(shape) -> list[str]:
    """Тексты узлов SmartArt (часть diagramData) для поиска."""
    try:
        data = None
        for rel in shape.part.rels.values():
            if "diagramData" in (rel.reltype or ""):
                data = rel.target_part.blob
                break
        if not data:
            return []
        import xml.etree.ElementTree as ET

        def _local(tag: str) -> str:
            return tag.rsplit("}", 1)[-1]

        lines: list[str] = []
        for pt in ET.fromstring(data).iter():
            if _local(pt.tag) != "pt":
                continue
            t_elem = None
            for child in pt:
                if _local(child.tag) == "t":
                    t_elem = child
                    break
            if t_elem is None:
                continue
            paras = []
            for para in t_elem.iter():
                if _local(para.tag) != "p":
                    continue
                joined = "".join(
                    n.text or "" for n in para.iter() if _local(n.tag) == "t" and n.text
                ).strip()
                if joined:
                    paras.append(joined)
            text = "\n".join(paras).strip()
            if text:
                lines.append(text)
        return lines
    except Exception:  # noqa: BLE001
        return []


def _chart_text_lines(shape) -> list[str]:
    """Текст диаграммы для поиска: название, категории, ряды со значениями."""
    try:
        chart = shape.chart
    except Exception:  # noqa: BLE001
        return ["[диаграмма]"]
    lines: list[str] = []
    try:
        if chart.has_title:
            title = (chart.chart_title.text_frame.text or "").strip()
            if title:
                lines.append(title)
    except Exception:  # noqa: BLE001
        pass
    try:
        for plot in chart.plots:
            try:
                cats = [str(c) for c in plot.categories]
            except Exception:  # noqa: BLE001
                cats = []
            if cats:
                lines.append("Категории: " + ", ".join(cats))
            for ser in plot.series:
                try:
                    name = str(ser.name or "")
                except Exception:  # noqa: BLE001
                    name = ""
                try:
                    values = ", ".join(_fmt_chart_value(v) for v in (ser.values or ()))
                except Exception:  # noqa: BLE001
                    values = ""
                if name or values:
                    lines.append(f"{name}: {values}" if values else name)
    except Exception:  # noqa: BLE001
        pass
    return lines or ["[диаграмма]"]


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


# --- Стилизованный разбор DOCX/XLSX/ODT/ODS (HTML для QTextEdit) -------------
#
# Те же данные, что у текстовых парсеров выше, но с оформлением: заголовки,
# жирный/цветной текст, заливки, таблицы с шириной колонок и изображением.
# Возвращают [(label, plain_text, html)] — plain нужен для поиска/миниатюр.


def _attr_local(elem, name: str) -> str:
    for key, val in elem.attrib.items():
        if _local(key) == name:
            return val
    return ""


def _chunk_styled(blocks: list[tuple[str, str]], label_prefix: str, breaks: set[int],
                  per_page: int = 120) -> list[tuple[str, str, str]]:
    """blocks: [(html, text)]; breaks — индексы, после которых страница кончается."""
    if not blocks:
        return []
    segments: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    for i, block in enumerate(blocks):
        current.append(block)
        if i in breaks or len(current) >= per_page:
            segments.append(current)
            current = []
    if current:
        segments.append(current)
    pages: list[tuple[str, str, str]] = []
    multi = len(segments) > 1
    for n, segment in enumerate(segments, 1):
        label = f"{label_prefix} {n}" if multi else label_prefix
        html_body = "\n".join(h for h, _t in segment)
        text_body = "\n".join(t for _h, t in segment)
        pages.append((label, text_body, html_body))
    return pages


_DOCX_HIGHLIGHT = {
    "YELLOW": "#ffff00", "GREEN": "#00ff00", "CYAN": "#00ffff",
    "MAGENTA": "#ff00ff", "BLUE": "#0000ff", "RED": "#ff0000",
    "DARK_BLUE": "#00008b", "DARK_CYAN": "#008b8b", "DARK_GRAY": "#a9a9a9",
    "DARK_RED": "#8b0000", "DARK_YELLOW": "#808000", "DARK_GREEN": "#006400",
    "DARK_MAGENTA": "#8b008b", "BLACK": "#000000", "WHITE": "#ffffff",
    "LIGHT_GRAY": "#d3d3d3",
}


def _docx_run_html(run, doc) -> str:
    parts: list[str] = []
    text = run.text or ""
    if text:
        style_bits: list[str] = []
        try:
            if run.bold:
                style_bits.append("font-weight:bold;")
            if run.italic:
                style_bits.append("font-style:italic;")
            if run.underline:
                style_bits.append("text-decoration:underline;")
            if run.font.size is not None:
                style_bits.append(f"font-size:{run.font.size.pt:.1f}pt;")
            if run.font.name:
                style_bits.append(f"font-family:'{run.font.name}';")
            try:
                rgb = run.font.color.rgb
            except Exception:  # noqa: BLE001
                rgb = None
            if rgb is not None:
                style_bits.append(f"color:#{rgb};")
            try:
                hl = run.font.highlight_color
            except Exception:  # noqa: BLE001
                hl = None
            if hl is not None and str(hl).upper() in _DOCX_HIGHLIGHT:
                style_bits.append(f"background-color:{_DOCX_HIGHLIGHT[str(hl).upper()]};")
        except Exception:  # noqa: BLE001
            style_bits = []
        escaped = html.escape(text).replace("\t", "&nbsp;" * 4)
        if text != text.strip() or "  " in text:
            escaped = escaped.replace(" ", "&nbsp;")
        inner = f'<span style="{"".join(style_bits)}">{escaped}</span>' if style_bits else escaped
        try:
            if run.font.superscript:
                inner = f"<sup>{inner}</sup>"
            elif run.font.subscript:
                inner = f"<sub>{inner}</sub>"
        except Exception:  # noqa: BLE001
            pass
        parts.append(inner)
    # Картинки в прогоне (inline shapes).
    import base64

    try:
        for blip in run._r.iter():
            if _local(blip.tag) != "blip":
                continue
            rid = _attr_local(blip, "embed")
            if not rid:
                continue
            try:
                part = doc.part.related_parts[rid]
                blob = part.blob
                mime = getattr(part, "content_type", "") or "image/png"
            except Exception:  # noqa: BLE001
                continue
            width_attr = ""
            for ext in run._r.iter():
                if _local(ext.tag) == "ext" and ext.get("cx"):
                    try:
                        width_px = int(int(ext.get("cx")) / 914400 * 96)
                    except (TypeError, ValueError):
                        width_px = 0
                    if width_px > 900:
                        width_attr = ' width="900"'
                    elif width_px > 0:
                        width_attr = f' width="{width_px}"'
                    break
            b64 = base64.b64encode(blob).decode("ascii")
            parts.append(f'<img src="data:{mime};base64,{b64}"{width_attr} />')
    except Exception:  # noqa: BLE001
        pass
    return "".join(parts)


def _docx_para_inner(para, doc) -> str:
    return "".join(_docx_run_html(run, doc) for run in para.runs)


def _docx_para_block(para, doc, list_counter: dict) -> tuple[str, str]:
    """(html, plain_text) одного абзаца DOCX."""
    text = para.text.strip()
    inner = _docx_para_inner(para, doc)
    style_name = ""
    try:
        style_name = para.style.name or ""
    except Exception:  # noqa: BLE001
        style_name = ""
    low = style_name.lower()
    style_bits: list[str] = []
    try:
        align = para.alignment
        align_name = str(align).rsplit(".", 1)[-1].upper() if align is not None else ""
        if align_name in ("CENTER", "RIGHT", "JUSTIFY"):
            style_bits.append(f"text-align:{align_name.lower()};")
    except Exception:  # noqa: BLE001
        pass
    # Заливка абзаца (w:shd в pPr).
    try:
        from docx.oxml.ns import qn

        shd = para._p.get_or_add_pPr().find(qn("w:shd"))
        fill_val = _attr_local(shd, "fill") if shd is not None else ""
        if fill_val and fill_val != "auto":
            style_bits.append(f"background-color:#{fill_val};")
    except Exception:  # noqa: BLE001
        pass
    style_attr = f' style="{"".join(style_bits)}"' if style_bits else ""
    if not inner.strip():
        return "", text
    heading_level = 0
    if low.startswith("heading"):
        digits = "".join(c for c in low if c.isdigit())
        heading_level = int(digits) if digits else 1
    if low == "title":
        return f'<p{style_attr}><span style="font-size:26pt;font-weight:bold;">{inner}</span></p>', text
    if heading_level:
        level = max(1, min(6, heading_level))
        return f"<h{level}{style_attr}>{inner}</h{level}>", text
    if "quote" in low:
        return f"<blockquote{style_attr}>{inner}</blockquote>", text
    if "bullet" in low or "list" in low:
        if "number" in low:
            list_counter["n"] = list_counter.get("n", 0) + 1
            prefix = f"{list_counter['n']}.&nbsp;&nbsp;"
        else:
            list_counter["n"] = 0
            prefix = "•&nbsp;&nbsp;"
        return f"<p{style_attr}>{prefix}{inner}</p>", text
    list_counter["n"] = 0
    return f"<p{style_attr}>{inner}</p>", text


def _docx_table_block(table, doc) -> tuple[str, str]:
    lines: list[str] = []
    # rowspan из vMerge: ячейка с vMerge restart + последующие continue.
    spans: dict[tuple[int, int], int] = {}
    covered: set[tuple[int, int]] = set()
    rows = table.rows
    for r, row in enumerate(rows):
        for c, cell in enumerate(row.cells):
            try:
                tc_pr = cell._tc.get_or_add_tcPr()
                v_merge = tc_pr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}vMerge")
            except Exception:  # noqa: BLE001
                v_merge = None
            if v_merge is None:
                continue
            val = v_merge.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")
            if val == "restart":
                spans[(r, c)] = 1
            else:
                covered.add((r, c))
                if (r, c) in spans:
                    del spans[(r, c)]
    # Подсчёт rowspan для restart-ячеек.
    rowspan: dict[tuple[int, int], int] = {}
    for (r, c) in list(spans.keys()):
        count = 1
        rr = r + 1
        while (rr, c) in covered:
            count += 1
            rr += 1
        rowspan[(r, c)] = count
    parts = ['<table border="1" cellspacing="0" cellpadding="4" style="border-collapse:collapse;">']
    try:
        cols = []
        for col in table.columns:
            if col.width is not None:
                cols.append(f'<col style="width:{col.width.pt:.1f}pt;" />')
        if cols:
            parts.append("<colgroup>" + "".join(cols) + "</colgroup>")
    except Exception:  # noqa: BLE001
        pass
    for r, row in enumerate(rows):
        parts.append("<tr>")
        cell_texts: list[str] = []
        for c, cell in enumerate(row.cells):
            if (r, c) in covered:
                continue
            attrs = ""
            try:
                grid_span = cell._tc.get_or_add_tcPr().find(
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}gridSpan")
                if grid_span is not None and grid_span.get(
                        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val"):
                    attrs += f' colspan="{grid_span.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")}"'
            except Exception:  # noqa: BLE001
                pass
            if rowspan.get((r, c), 1) > 1:
                attrs += f' rowspan="{rowspan[(r, c)]}"'
            try:
                from docx.oxml.ns import qn

                shd = cell._tc.get_or_add_tcPr().find(qn("w:shd"))
                fill_val = _attr_local(shd, "fill") if shd is not None else ""
                if fill_val and fill_val != "auto":
                    attrs += f' bgcolor="#{fill_val}"'
            except Exception:  # noqa: BLE001
                pass
            cell_html_parts: list[str] = []
            for para in cell.paragraphs:
                inner = _docx_para_inner(para, doc)
                if inner.strip():
                    cell_html_parts.append(inner)
            parts.append(f"<td{attrs}>" + "<br/>".join(cell_html_parts) + "</td>")
            cell_texts.append(cell.text.strip().replace("\n", " "))
        parts.append("</tr>")
        if any(t.strip() for t in cell_texts):
            lines.append(" | ".join(cell_texts))
    parts.append("</table>")
    return "".join(parts), "\n".join(lines)


def docx_styled_pages(path: Path) -> list[tuple[str, str, str]]:
    """DOCX с оформлением: (label, plain_text, html) постранично."""
    try:
        import docx
    except ImportError:
        return []
    try:
        doc = docx.Document(str(path))
    except Exception:  # noqa: BLE001
        return []
    blocks: list[tuple[str, str]] = []
    breaks: set[int] = set()
    list_counter: dict = {"n": 0}
    try:
        children = list(doc.element.body.iterchildren())
    except Exception:  # noqa: BLE001
        children = []
    for child in children:
        tag = _local(child.tag)
        try:
            if tag == "p":
                from docx.text.paragraph import Paragraph

                para = Paragraph(child, doc)
                block_html, plain = _docx_para_block(para, doc, list_counter)
                if block_html:
                    blocks.append((block_html, plain))
                # Явный разрыв страницы в прогонах.
                for node in child.iter():
                    if _local(node.tag) == "br" and _attr_local(node, "type") == "page":
                        if blocks:
                            breaks.add(len(blocks) - 1)
                        break
            elif tag == "tbl":
                from docx.table import Table

                table = Table(child, doc)
                block_html, plain = _docx_table_block(table, doc)
                if block_html:
                    blocks.append((block_html, plain))
                    list_counter["n"] = 0
        except Exception:  # noqa: BLE001 - один битый блок не валит документ
            continue
    return _chunk_styled(blocks, "Страница", breaks)


def _openpyxl_color_css(color) -> str | None:
    try:
        rgb = getattr(color, "rgb", None) if color is not None else None
    except Exception:  # noqa: BLE001
        return None
    if not rgb or not isinstance(rgb, str):
        return None
    if len(rgb) == 8:  # AARRGGBB
        rgb = rgb[2:]
    if len(rgb) == 6:
        try:
            int(rgb, 16)
        except ValueError:
            return None
        return f"#{rgb}"
    return None


def _excel_date_format(fmt: str) -> str:
    """Перевод Excel-формата даты (dd.mm.yyyy hh:mm) в strftime-формат.

    'mm' в дате — месяц, в чистом времени — минуты (как в Excel).
    Один проход regex'ом: последовательные replace портили бы вставленные %Y.
    """
    low = fmt.lower()
    has_date = ("d" in low) or ("y" in low)
    month_token = "%m" if has_date else "%M"
    mapping = {
        "yyyy": "%Y", "yy": "%y", "mmmm": "%B", "mmm": "%b",
        "mm": month_token, "m": month_token,
        "dd": "%d", "d": "%d", "hh": "%H", "h": "%H", "ss": "%S", "s": "%S",
    }
    pattern = re.compile(r"yyyy|mmmm|mmm|yy|dd|hh|ss|mm|[mdhsy]")
    return pattern.sub(lambda m: mapping[m.group(0)], low)


def _xlsx_cell_text(cell) -> str:
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    fmt = getattr(cell, "number_format", "") or ""
    # Даты/время: openpyxl уже отдал datetime/date/time.
    import datetime as _dt

    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        if fmt and fmt != "General":
            translated = _excel_date_format(fmt)
            try:
                return value.strftime(translated)
            except Exception:  # noqa: BLE001
                pass
        return str(value)
    if isinstance(value, float):
        if "%" in fmt:
            decimals = 0
            dot = fmt.find(".")
            if dot != -1:
                for ch in fmt[dot + 1:]:
                    if ch == "0":
                        decimals += 1
                    else:
                        break
            return f"{value * 100:.{decimals}f}%"
        if fmt in ("#,##0.00", "0.00"):
            return f"{value:,.2f}"
        if fmt in ("#,##0", "0"):
            return f"{value:,.0f}"
        if value == int(value) and abs(value) < 1e15:
            return str(int(value))
        return repr(round(value, 10))
    return str(value)


def xlsx_styled_pages(path: Path) -> list[tuple[str, str, str]]:
    """XLSX с оформлением ячеек: (label, plain_text, html) постранично."""
    try:
        import openpyxl
    except ImportError:
        return []
    try:
        wb = openpyxl.load_workbook(str(path), data_only=True)
    except Exception:  # noqa: BLE001
        return []
    pages: list[tuple[str, str, str]] = []
    try:
        for ws in wb.worksheets:
            max_row = min(int(ws.max_row or 0), 3000)
            max_col = min(int(ws.max_column or 0), 64)
            if max_row == 0 or max_col == 0:
                continue
            merged_top: dict[tuple[int, int], tuple[int, int]] = {}
            covered: set[tuple[int, int]] = set()
            for rng in ws.merged_cells.ranges:
                merged_top[(rng.min_row, rng.min_col)] = (rng.max_row - rng.min_row + 1, rng.max_col - rng.min_col + 1)
                for r in range(rng.min_row, rng.max_row + 1):
                    for c in range(rng.min_col, rng.max_col + 1):
                        if (r, c) != (rng.min_row, rng.min_col):
                            covered.add((r, c))
            rows_html: list[tuple[str, str]] = []
            truncated = int(ws.max_row or 0) > 3000
            for r in range(1, max_row + 1):
                cells_html: list[str] = []
                row_texts: list[str] = []
                for c in range(1, max_col + 1):
                    if (r, c) in covered:
                        row_texts.append("")
                        continue
                    cell = ws.cell(row=r, column=c)
                    text = _xlsx_cell_text(cell)
                    row_texts.append(text)
                    attrs = ""
                    span = merged_top.get((r, c))
                    if span:
                        if span[1] > 1:
                            attrs += f' colspan="{span[1]}"'
                        if span[0] > 1:
                            attrs += f' rowspan="{span[0]}"'
                    style_bits: list[str] = []
                    try:
                        font = cell.font
                        if font is not None:
                            if font.b:
                                style_bits.append("font-weight:bold;")
                            if font.i:
                                style_bits.append("font-style:italic;")
                            if font.sz:
                                style_bits.append(f"font-size:{float(font.sz):.1f}pt;")
                            fcolor = _openpyxl_color_css(getattr(font, "color", None))
                            if fcolor:
                                style_bits.append(f"color:{fcolor};")
                        fill = cell.fill
                        if fill is not None and getattr(fill, "patternType", None) == "solid":
                            bgcolor = _openpyxl_color_css(getattr(fill, "fgColor", None))
                            if bgcolor:
                                attrs += f' bgcolor="{bgcolor}"'
                        align = cell.alignment
                        if align is not None and align.horizontal in ("center", "right", "left"):
                            style_bits.append(f"text-align:{align.horizontal};")
                    except Exception:  # noqa: BLE001
                        pass
                    style_attr = f' style="{"".join(style_bits)}"' if style_bits else ""
                    cells_html.append(f"<td{attrs}{style_attr}>{html.escape(text)}</td>")
                while row_texts and row_texts[-1] == "":
                    row_texts.pop()
                if any(row_texts):
                    rows_html.append(("<tr>" + "".join(cells_html) + "</tr>", "\t".join(row_texts)))
            if truncated:
                rows_html.append(("<tr><td>… (показаны первые 3000 строк)</td></tr>", "… (показаны первые 3000 строк)"))
            if not rows_html:
                pages.append((f"Лист «{ws.title}»", f"Лист «{ws.title}»\n(пустой лист)", f"<p>Лист «{html.escape(str(ws.title))}» (пустой)</p>"))
                continue
            colgroup = ""
            try:
                cols: list[str] = []
                for c in range(1, max_col + 1):
                    letter = openpyxl.utils.get_column_letter(c)
                    dim = ws.column_dimensions.get(letter)
                    if dim is not None and dim.width:
                        cols.append(f'<col style="width:{int(dim.width * 7 + 6)}px;" />')
                    else:
                        cols.append("<col />")
                colgroup = "<colgroup>" + "".join(cols) + "</colgroup>"
            except Exception:  # noqa: BLE001
                colgroup = ""
            table_open = '<table border="1" cellspacing="0" cellpadding="3" style="border-collapse:collapse;">' + colgroup
            # Строки группируются в таблицы постранично (по 80 строк).
            label_prefix = f"Лист «{ws.title}»"
            multi = len(rows_html) > 80
            for start in range(0, len(rows_html), 80):
                chunk = rows_html[start:start + 80]
                number = start // 80 + 1
                label = f"{label_prefix} {number}" if multi else label_prefix
                page_html = table_open + "".join(h for h, _t in chunk) + "</table>"
                page_text = "\n".join(t for _h, t in chunk)
                pages.append((label, page_text, page_html))
    finally:
        wb.close()
    return pages


def _odt_style_map(zf: zipfile.ZipFile) -> dict[str, str]:
    """style:name -> CSS из automatic styles (content.xml + styles.xml)."""
    styles: dict[str, str] = {}

    def collect(root) -> None:
        if root is None:
            return
        for elem in root.iter():
            if _local(elem.tag) != "style":
                continue
            name = _attr_local(elem, "name")
            if not name:
                continue
            bits: list[str] = []
            for child in elem:
                ctag = _local(child.tag)
                if ctag == "text-properties":
                    weight = _attr_local(child, "font-weight")
                    if weight:
                        bits.append(f"font-weight:{weight};")
                    fstyle = _attr_local(child, "font-style")
                    if fstyle:
                        bits.append(f"font-style:{fstyle};")
                    fsize = _attr_local(child, "font-size")
                    if fsize:
                        bits.append(f"font-size:{fsize};")
                    fcolor = _attr_local(child, "color")
                    if fcolor:
                        bits.append(f"color:{fcolor};")
                    bgc = _attr_local(child, "background-color")
                    if bgc and bgc != "transparent":
                        bits.append(f"background-color:{bgc};")
                    if _attr_local(child, "underline-style") not in ("", "none"):
                        bits.append("text-decoration:underline;")
                elif ctag == "paragraph-properties":
                    align = _attr_local(child, "text-align")
                    if align in ("center", "right", "justify"):
                        bits.append(f"text-align:{align};")
                    bgc = _attr_local(child, "background-color")
                    if bgc and bgc != "transparent":
                        bits.append(f"background-color:{bgc};")
            if bits:
                styles[name] = "".join(bits)

    collect(_read_zip_xml(zf, "content.xml"))
    collect(_read_zip_xml(zf, "styles.xml"))
    return styles


def _odt_inline_html(elem, style_map: dict[str, str]) -> str:
    parts: list[str] = []
    if elem.text:
        parts.append(html.escape(elem.text))
    for child in elem:
        tag = _local(child.tag)
        inner = _odt_inline_html(child, style_map)
        if tag == "span":
            css = style_map.get(_attr_local(child, "style-name"), "")
            parts.append(f'<span style="{css}">{inner}</span>' if css else inner)
        elif tag == "a":
            parts.append(f'<span style="color:#0563c1;text-decoration:underline;">{inner}</span>')
        elif tag == "tab":
            parts.append("&nbsp;" * 4)
        elif tag == "s":
            count = 1
            try:
                count = int(_attr_local(child, "c") or 1)
            except ValueError:
                count = 1
            parts.append("&nbsp;" * count)
        elif tag == "line-break":
            parts.append("<br/>")
        else:
            parts.append(inner)
        if child.tail:
            parts.append(html.escape(child.tail))
    return "".join(parts)


def _odt_table_html(table_elem, style_map: dict[str, str]) -> tuple[str, str]:
    parts = ['<table border="1" cellspacing="0" cellpadding="3" style="border-collapse:collapse;">']
    lines: list[str] = []
    for row in table_elem:
        if _local(row.tag) != "table-row":
            continue
        parts.append("<tr>")
        texts: list[str] = []
        for cell in row:
            ctag = _local(cell.tag)
            if ctag not in ("table-cell", "covered-table-cell"):
                continue
            if ctag == "covered-table-cell":
                texts.append("")
                continue
            attrs = ""
            colspan = _attr_local(cell, "number-columns-spanned")
            rowspan = _attr_local(cell, "number-rows-spanned")
            if colspan and colspan != "1":
                attrs += f' colspan="{colspan}"'
            if rowspan and rowspan != "1":
                attrs += f' rowspan="{rowspan}"'
            css = style_map.get(_attr_local(cell, "style-name"), "")
            # Фон ячейки может лежать в table-cell-properties парного стиля.
            style_attr = f' style="{css}"' if css else ""
            cell_parts: list[str] = []
            cell_texts: list[str] = []
            for para in cell:
                if _local(para.tag) in ("p", "h"):
                    cell_parts.append(_odt_inline_html(para, style_map))
                    cell_texts.append("".join(n.text or "" for n in para.iter() if _local(n.tag) in ("span", "a") or n is para).strip()
                                      or "".join(n.text or "" for n in para.iter()).strip())
            parts.append(f"<td{attrs}{style_attr}>" + "<br/>".join(cell_parts) + "</td>")
            texts.append(" ".join(t for t in cell_texts if t))
        parts.append("</tr>")
        if any(texts):
            lines.append(" | ".join(texts))
    parts.append("</table>")
    return "".join(parts), "\n".join(lines)


def odt_styled_pages(path: Path) -> list[tuple[str, str, str]]:
    """ODT/ODS с оформлением: (label, plain_text, html) постранично."""
    try:
        with zipfile.ZipFile(path) as zf:
            root = _read_zip_xml(zf, "content.xml")
            if root is None:
                return []
            style_map = _odt_style_map(zf)
    except (OSError, zipfile.BadZipFile):
        return []
    body = None
    for elem in root.iter():
        if _local(elem.tag) == "text":
            body = elem
            break
    spreadsheet = None
    for elem in root.iter():
        if _local(elem.tag) == "spreadsheet":
            spreadsheet = elem
            break
    blocks: list[tuple[str, str]] = []
    if spreadsheet is not None:
        pages: list[tuple[str, str, str]] = []
        for table_elem in spreadsheet:
            if _local(table_elem.tag) != "table":
                continue
            name = _attr_local(table_elem, "name") or "Лист"
            table_html, plain = _odt_table_html(table_elem, style_map)
            if plain.strip():
                pages.append((f"Лист «{name}»", plain, table_html))
        return pages
    if body is None:
        return []
    for elem in body:
        tag = _local(elem.tag)
        try:
            if tag in ("p", "h"):
                inner = _odt_inline_html(elem, style_map)
                if not inner.strip():
                    continue
                plain = "".join(n.text or "" for n in elem.iter()).strip()
                css = style_map.get(_attr_local(elem, "style-name"), "")
                style_attr = f' style="{css}"' if css else ""
                if tag == "h":
                    digits = "".join(c for c in _attr_local(elem, "outline-level") if c.isdigit())
                    level = max(1, min(6, int(digits) if digits else 1))
                    blocks.append((f"<h{level}{style_attr}>{inner}</h{level}>", plain))
                else:
                    blocks.append((f"<p{style_attr}>{inner}</p>", plain))
            elif tag == "table":
                table_html, plain = _odt_table_html(elem, style_map)
                if table_html:
                    blocks.append((table_html, plain))
        except Exception:  # noqa: BLE001
            continue
    return _chunk_styled(blocks, "Страница", set())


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
