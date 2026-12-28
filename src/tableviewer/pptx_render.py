"""Встроенный рендер слайдов PPTX картинками (запасной путь без LibreOffice).

Рисует слайд средствами QPainter по геометрии фигур python-pptx: фон слайда,
прямоугольники/скругления/овалы/стрелки с заливкой и обводкой, текст с
размером/цветом/жирностью/выравниванием, таблицы, картинки (с crop) и
группы фигур (с их трансформацией). Это приближение внешнего вида —
точные шрифты, темы и эффекты остаются за LibreOffice, — но слайд выглядит
как слайд (фон, блоки, заголовки), а не как голый текстовый список.
Текстовый слой для поиска берётся отдельно из fallback.pptx_pages.
"""

from __future__ import annotations

import html
from pathlib import Path

EMU_PER_PT = 12700.0


def _pt(emu) -> float:
    try:
        return float(emu) / EMU_PER_PT if emu is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _qcolor_from_rgb(rgb):
    from PySide6.QtGui import QColor

    try:
        return QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))
    except Exception:  # noqa: BLE001
        return None


def _solid_color(fill):
    """QColor однотонной заливки или None (тема/градиент/нет заливки)."""
    if fill is None:
        return None
    try:
        from pptx.enum.dml import MSO_FILL

        if fill.type != MSO_FILL.SOLID:
            return None
        return _qcolor_from_rgb(fill.fore_color.rgb)
    except Exception:  # noqa: BLE001
        return None


def _is_dark(color) -> bool:
    if color is None:
        return False
    lum = (0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()) / 255.0
    return lum < 0.4


def _pen_for(shape, scale):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPen

    try:
        line = shape.line
    except Exception:  # noqa: BLE001
        return QPen(Qt.PenStyle.NoPen)
    color = _solid_color(getattr(line, "fill", None))
    width_pt = None
    try:
        width_pt = line.width.pt if line.width is not None else None
    except Exception:  # noqa: BLE001
        width_pt = None
    if color is None and width_pt is None:
        return QPen(Qt.PenStyle.NoPen)
    # python-pptx: width задан без явной линии даёт дефолтную тонкую рамку
    # (чёрную у текстовых боксов) — на слайде её нет, не рисуем.
    if color is None:
        return QPen(Qt.PenStyle.NoPen)
    pen = QPen(color)
    pen.setWidthF(max(0.5, (width_pt if width_pt is not None else 0.75) * scale))
    try:
        dash = str(line.dash_style)
    except Exception:  # noqa: BLE001
        dash = ""
    if "DASH" in dash and "DOT" not in dash:
        pen.setDashPattern([6 * scale, 3 * scale])
    elif "DOT" in dash:
        pen.setDashPattern([1.5 * scale, 3 * scale])
    return pen


def _shape_path(shape, rect):
    from PySide6.QtGui import QPainterPath

    path = QPainterPath()
    key = ""
    try:
        auto = shape.auto_shape_type
        if auto is not None:
            key = str(getattr(auto, "name", auto)).upper()
    except Exception:  # noqa: BLE001
        key = ""
    w, h = rect.width(), rect.height()
    if "ROUNDED" in key:
        radius = min(w, h) * 0.16
        try:
            adj = float(shape.adjustments[0])
            if 0 < adj <= 0.5:
                radius = min(w, h) * adj
        except Exception:  # noqa: BLE001
            pass
        path.addRoundedRect(rect, radius, radius)
    elif "OVAL" in key or "OVAL" in key or key == "ELLIPSE":
        path.addEllipse(rect)
    elif "DIAMOND" in key:
        path.moveTo(rect.center().x(), rect.top())
        path.lineTo(rect.right(), rect.center().y())
        path.lineTo(rect.center().x(), rect.bottom())
        path.lineTo(rect.left(), rect.center().y())
        path.closeSubpath()
    elif "RIGHT_TRIANGLE" in key:
        path.moveTo(rect.left(), rect.top())
        path.lineTo(rect.left(), rect.bottom())
        path.lineTo(rect.right(), rect.bottom())
        path.closeSubpath()
    elif "TRIANGLE" in key:
        path.moveTo(rect.center().x(), rect.top())
        path.lineTo(rect.right(), rect.bottom())
        path.lineTo(rect.left(), rect.bottom())
        path.closeSubpath()
    elif "RIGHT_ARROW" in key or key == "RIGHT_ARROW":
        head = min(h * 0.55, w * 0.45)
        cx = rect.right() - head
        path.moveTo(rect.left(), rect.top() + h * 0.25)
        path.lineTo(cx, rect.top() + h * 0.25)
        path.lineTo(cx, rect.top())
        path.lineTo(rect.right(), rect.center().y())
        path.lineTo(cx, rect.bottom())
        path.lineTo(cx, rect.bottom() - h * 0.25)
        path.lineTo(rect.left(), rect.bottom() - h * 0.25)
        path.closeSubpath()
    elif "CHEVRON" in key:
        notch = min(h * 0.4, w * 0.25)
        path.moveTo(rect.left(), rect.top())
        path.lineTo(rect.right() - notch, rect.top())
        path.lineTo(rect.right(), rect.center().y())
        path.lineTo(rect.right() - notch, rect.bottom())
        path.lineTo(rect.left(), rect.bottom())
        path.lineTo(rect.left() + notch, rect.center().y())
        path.closeSubpath()
    elif "STAR" in key:
        cx, cy = rect.center().x(), rect.center().y()
        rx, ry = w / 2, h / 2
        for i in range(10):
            import math

            angle = -math.pi / 2 + i * math.pi / 5
            r_scale = 1.0 if i % 2 == 0 else 0.45
            x = cx + math.cos(angle) * rx * r_scale
            y = cy + math.sin(angle) * ry * r_scale
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        path.closeSubpath()
    else:
        path.addRect(rect)
    return path


def _run_color(run, default):
    try:
        rgb = run.font.color.rgb
    except Exception:  # noqa: BLE001
        rgb = None
    color = _qcolor_from_rgb(rgb) if rgb is not None else None
    return color if color is not None else default


def _draw_text_frame(painter, text_frame, rect, scale, default_color) -> None:
    from PySide6.QtGui import QFont, QTextDocument

    if not (text_frame.text or "").strip():
        return

    def margin(value, fallback_pt: float) -> float:
        try:
            return (_pt(value) if value is not None else fallback_pt) * scale
        except Exception:  # noqa: BLE001
            return fallback_pt * scale

    ml = margin(getattr(text_frame, "margin_left", None), 7.2)
    mr = margin(getattr(text_frame, "margin_right", None), 7.2)
    mt = margin(getattr(text_frame, "margin_top", None), 3.6)
    mb = margin(getattr(text_frame, "margin_bottom", None), 3.6)
    inner = rect.adjusted(ml, mt, -mr, -mb)
    if inner.width() < 8 or inner.height() < 8:
        return

    default_px = max(8.0, 18.0 * scale)
    parts: list[str] = []
    for para in text_frame.paragraphs:
        align = "left"
        try:
            name = getattr(para.alignment, "name", "") or ""
            align = {"CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify"}.get(name, "left")
        except Exception:  # noqa: BLE001
            align = "left"
        style = f"text-align:{align};"
        try:
            if para.space_before is not None:
                style += f"margin-top:{_pt(para.space_before) * scale:.1f}px;"
            if para.space_after is not None:
                style += f"margin-bottom:{_pt(para.space_after) * scale:.1f}px;"
            if para.line_spacing:
                style += f"line-height:{float(para.line_spacing)};"
        except Exception:  # noqa: BLE001
            pass
        _run_html: list[str] = []
        for run in para.runs:
            if not run.text:
                continue
            rstyle = ""
            try:
                size_px = (run.font.size.pt * scale) if run.font.size is not None else default_px
            except Exception:  # noqa: BLE001
                size_px = default_px
            rstyle += f"font-size:{size_px:.1f}px;"
            color = _run_color(run, default_color)
            rstyle += f"color:#{color.name()[1:]};"
            try:
                if run.font.bold:
                    rstyle += "font-weight:bold;"
                if run.font.italic:
                    rstyle += "font-style:italic;"
                if run.font.underline:
                    rstyle += "text-decoration:underline;"
                fname = (run.font.name or "").replace("'", "").replace('"', "")
                if fname:
                    rstyle += f"font-family:'{fname}';"
            except Exception:  # noqa: BLE001
                pass
            _run_html.append(f'<span style="{rstyle}">{html.escape(run.text)}</span>')
        if not _run_html:
            if (para.text or "").strip():
                _run_html.append(html.escape(para.text))
            else:
                parts.append(f'<p style="{style}"><br/></p>')
                continue
        parts.append(f'<p style="{style}">{"".join(_run_html)}</p>')
    if not parts:
        return

    doc = QTextDocument()
    font = QFont("Calibri")
    font.setPixelSize(int(default_px))
    doc.setDefaultFont(font)
    doc.setDefaultStyleSheet("p { margin: 0; }")
    doc.setHtml("".join(parts))
    doc.setTextWidth(inner.width())
    doc_height = doc.size().height()

    anchor_name = ""
    try:
        anchor_name = getattr(text_frame.vertical_anchor, "name", "") or ""
    except Exception:  # noqa: BLE001
        anchor_name = ""
    y = inner.y()
    if anchor_name == "MIDDLE":
        y += max(0.0, (inner.height() - doc_height) / 2)
    elif anchor_name == "BOTTOM":
        y += max(0.0, inner.height() - doc_height)

    painter.save()
    painter.setClipRect(rect)
    painter.translate(inner.x(), y)
    doc.drawContents(painter)
    painter.restore()


def _draw_table(painter, shape, rect, scale) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPen

    try:
        table = shape.table
        col_ws = [max(1.0, _pt(c.width) * scale) for c in table.columns]
        row_hs = [max(1.0, _pt(r.height) * scale) for r in table.rows]
    except Exception:  # noqa: BLE001
        return
    total_w = sum(col_ws) or 1.0
    col_ws = [w * rect.width() / total_w for w in col_ws]
    total_h = sum(row_hs) or 1.0
    row_hs = [h * rect.height() / total_h for h in row_hs]
    border = QPen(QColor(160, 160, 160))
    border.setWidthF(max(0.5, scale * 0.5))
    y = rect.y()
    for r, row in enumerate(table.rows):
        x = rect.x()
        for c, cell in enumerate(row.cells):
            cell_rect = rect.__class__(x, y, col_ws[c], row_hs[r])
            fill = _solid_color(getattr(cell, "fill", None))
            if fill is not None:
                painter.fillRect(cell_rect, fill)
            painter.setPen(border)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(cell_rect)
            default = _qcolor_from_rgb((255, 255, 255)) if _is_dark(fill) else _qcolor_from_rgb((0, 0, 0))
            try:
                _draw_text_frame(painter, cell.text_frame, cell_rect, scale, default)
            except Exception:  # noqa: BLE001
                pass
            x += col_ws[c]
        y += row_hs[r]


def _draw_picture(painter, shape, rect) -> None:
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage

    try:
        image = QImage.fromData(shape.image.blob)
        if image.isNull():
            return
        cl = float(shape.crop_left or 0.0)
        ct = float(shape.crop_top or 0.0)
        cr = float(shape.crop_right or 0.0)
        cb = float(shape.crop_bottom or 0.0)
        src = QRectF(
            cl * image.width(),
            ct * image.height(),
            image.width() * max(0.01, 1.0 - cl - cr),
            image.height() * max(0.01, 1.0 - ct - cb),
        )
        painter.drawImage(rect, image, src)
    except Exception:  # noqa: BLE001
        return


def _draw_connector(painter, shape, scale) -> bool:
    try:
        x1, y1 = _pt(shape.begin_x) * scale, _pt(shape.begin_y) * scale
        x2, y2 = _pt(shape.end_x) * scale, _pt(shape.end_y) * scale
    except Exception:  # noqa: BLE001
        return False
    painter.setPen(_pen_for(shape, scale))
    painter.drawLine(x1, y1, x2, y2)
    return True


def _draw_shape(painter, shape, scale) -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QBrush, QTransform

    try:
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except Exception:  # noqa: BLE001
        return
    try:
        shape_type = shape.shape_type
    except Exception:  # noqa: BLE001
        return

    if shape_type == MSO_SHAPE_TYPE.GROUP:
        painter.save()
        try:
            from pptx.oxml.ns import qn

            xfrm = shape.element.find(qn("p:grpSpPr")).find(qn("a:xfrm"))
            off, ext = xfrm.find(qn("a:off")), xfrm.find(qn("a:ext"))
            choff, chext = xfrm.find(qn("a:chOff")), xfrm.find(qn("a:chExt"))
            sx = (int(ext.get("cx")) / int(chext.get("cx"))) if int(chext.get("cx")) else 1.0
            sy = (int(ext.get("cy")) / int(chext.get("cy"))) if int(chext.get("cy")) else 1.0
            tx = (int(off.get("x")) - int(choff.get("x")) * sx) / EMU_PER_PT * scale
            ty = (int(off.get("y")) - int(choff.get("y")) * sy) / EMU_PER_PT * scale
            transform = QTransform().translate(tx, ty).scale(sx, sy)
            painter.setTransform(transform, True)
        except Exception:  # noqa: BLE001
            pass
        try:
            for sub in shape.shapes:
                _draw_shape(painter, sub, scale)
        except Exception:  # noqa: BLE001
            pass
        painter.restore()
        return

    if shape_type == MSO_SHAPE_TYPE.LINE:
        _draw_connector(painter, shape, scale)
        return

    try:
        rect = QRectF(
            _pt(shape.left) * scale,
            _pt(shape.top) * scale,
            _pt(shape.width) * scale,
            _pt(shape.height) * scale,
        )
    except Exception:  # noqa: BLE001
        return
    if rect.width() <= 0 or rect.height() <= 0:
        return

    if getattr(shape, "has_table", False):
        _draw_table(painter, shape, rect, scale)
        return
    if shape_type == MSO_SHAPE_TYPE.PICTURE:
        _draw_picture(painter, shape, rect)
        return
    if shape_type == MSO_SHAPE_TYPE.FREEFORM:
        return  # произвольный контур без разбора пути — пропускаем фигуру

    fill_color = _solid_color(getattr(shape, "fill", None))
    path = _shape_path(shape, rect)
    if fill_color is not None:
        painter.fillPath(path, QBrush(fill_color))
    pen = _pen_for(shape, scale)
    if pen.style() != Qt.PenStyle.NoPen:
        painter.strokePath(path, pen)

    try:
        has_text = bool(shape.has_text_frame)
    except Exception:  # noqa: BLE001
        has_text = False
    if has_text:
        default = _qcolor_from_rgb((255, 255, 255)) if _is_dark(fill_color) else _qcolor_from_rgb((0, 0, 0))
        _draw_text_frame(painter, shape.text_frame, rect, scale, default)


def render_pptx_slides(path: Path, output_dir: Path, target_width: int = 3840) -> list[Path] | None:
    """Рендерит слайды PPTX в PNG в output_dir. None при неудаче/нет библиотек.

    target_width по умолчанию 3840: школьные доски часто 4K, и рендер
    мельче ширины экрана при показе растягивается с мылом.
    """
    try:
        from pptx import Presentation
        from PySide6.QtGui import QColor, QImage, QPainter
    except Exception:  # noqa: BLE001
        return None
    try:
        prs = Presentation(str(path))
    except Exception:  # noqa: BLE001
        return None
    try:
        slide_w_pt = _pt(prs.slide_width) or 720.0
        slide_h_pt = _pt(prs.slide_height) or 405.0
    except Exception:  # noqa: BLE001
        return None
    canvas_w = max(64, int(target_width))
    canvas_h = max(64, int(round(canvas_w * slide_h_pt / slide_w_pt)))
    scale = canvas_w / slide_w_pt
    output_dir.mkdir(parents=True, exist_ok=True)

    rendered: list[Path] = []
    for idx, slide in enumerate(prs.slides, 1):
        image = QImage(canvas_w, canvas_h, QImage.Format.Format_ARGB32)
        bg = None
        try:
            bg = _solid_color(slide.background.fill)
        except Exception:  # noqa: BLE001
            bg = None
        image.fill(bg if bg is not None else QColor(255, 255, 255))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        try:
            for shape in slide.shapes:
                try:
                    _draw_shape(painter, shape, scale)
                except Exception:  # noqa: BLE001 - одна битая фигура не валит слайд
                    continue
        finally:
            painter.end()
        target = output_dir / f"slide-{idx:04d}.png"
        if not image.save(str(target), "PNG"):
            return None
        rendered.append(target)
    return rendered or None
