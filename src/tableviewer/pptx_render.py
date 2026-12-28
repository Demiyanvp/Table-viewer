"""Встроенный рендер слайдов PPTX картинками (запасной путь без LibreOffice).

Рисует слайд средствами QPainter по геометрии фигур python-pptx: фон слайда
(с наследованием от макета и мастера), фигуры с заливками (однотонные —
включая цвета темы с модификаторами — градиенты и картинки), обводки, текст
с размером/цветом/жирностью/выравниванием/маркерами и авто-масштабом,
таблицы, картинки (с crop) и группы фигур с их трансформацией. Это
приближение внешнего вида — точные шрифты, диаграммы и эффекты остаются
за LibreOffice, — но слайд выглядит как слайд, а не как голый текст.
Текстовый слой для поиска берётся отдельно из fallback.pptx_pages.
"""

from __future__ import annotations

import html
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

EMU_PER_PT = 12700.0

_SCHEME_MAP = {
    "bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2",
    "hlink": "hlink", "folHlink": "folHlink",
}


def _pt(emu) -> float:
    try:
        return float(emu) / EMU_PER_PT if emu is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _qcolor_from_rgb(rgb):
    from PySide6.QtGui import QColor

    try:
        return QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))
    except Exception:  # noqa: BLE001
        return None


# --- цвета темы ---------------------------------------------------------


def _theme_colors(path: Path) -> dict[str, str]:
    """hex-строки цветовой схемы темы (dk1/lt1/accent1/... -> '4F81BD')."""
    colors: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as zf:
            names = sorted(
                n for n in zf.namelist()
                if n.startswith("ppt/theme/theme") and n.endswith(".xml")
            )
            if not names:
                return colors
            root = ET.fromstring(zf.read(names[0]))
    except Exception:  # noqa: BLE001
        return colors
    scheme = None
    for elem in root.iter():
        if _local(elem.tag) == "clrScheme":
            scheme = elem
            break
    if scheme is None:
        return colors
    for child in scheme:
        name = _local(child.tag)
        for sub in child:
            if _local(sub.tag) == "srgbClr":
                colors[name] = sub.get("val") or ""
            elif _local(sub.tag) == "sysClr":
                colors[name] = sub.get("lastClr") or ""
            break
    return colors


def _scheme_hex(name: str, theme: dict[str, str] | None) -> str | None:
    if not theme:
        return None
    return theme.get(_SCHEME_MAP.get(name, name))


def _blend(c1, c2, t: float):
    from PySide6.QtGui import QColor

    t = max(0.0, min(1.0, t))
    return QColor(
        round(c1.red() + (c2.red() - c1.red()) * t),
        round(c1.green() + (c2.green() - c1.green()) * t),
        round(c1.blue() + (c2.blue() - c1.blue()) * t),
        c1.alpha(),
    )


def _resolve_color_elem(elem, theme: dict[str, str] | None):
    """QColor из элемента srgbClr/schemeClr/sysClr с модификаторами."""
    from PySide6.QtGui import QColor

    if elem is None:
        return None
    tag = _local(elem.tag)
    rgb = None
    try:
        if tag == "srgbClr":
            val = elem.get("val") or ""
            rgb = (int(val[0:2], 16), int(val[2:4], 16), int(val[4:6], 16))
        elif tag == "sysClr":
            val = elem.get("lastClr") or ""
            rgb = (int(val[0:2], 16), int(val[2:4], 16), int(val[4:6], 16))
        elif tag == "schemeClr":
            hexval = _scheme_hex(elem.get("val") or "", theme)
            if hexval:
                rgb = (int(hexval[0:2], 16), int(hexval[2:4], 16), int(hexval[4:6], 16))
    except (TypeError, ValueError, IndexError):
        return None
    if rgb is None:
        return None
    color = QColor(*rgb)
    alpha = 1.0
    for mod in elem:
        mtag = _local(mod.tag)
        try:
            value = int(mod.get("val") or 0) / 100000.0
        except (TypeError, ValueError):
            continue
        if mtag == "tint":
            color = _blend(color, QColor(255, 255, 255, color.alpha()), value)
        elif mtag == "shade":
            color = _blend(color, QColor(0, 0, 0, color.alpha()), value)
        elif mtag in ("lumMod", "lumOff", "satMod", "satOff"):
            h, s, lum, a = color.getHslF()
            if mtag == "lumMod":
                lum = max(0.0, min(1.0, lum * value))
            elif mtag == "lumOff":
                lum = max(0.0, min(1.0, lum + value))
            elif mtag == "satMod":
                s = max(0.0, min(1.0, s * value))
            else:
                s = max(0.0, min(1.0, s + value))
            color = QColor.fromHslF(h if h >= 0 else 0.0, s, lum, a)
        elif mtag == "alpha":
            alpha = max(0.0, min(1.0, value))
    if alpha < 1.0:
        color.setAlphaF(alpha)
    return color


def _color_child(container):
    """Первый цветовой ребёнок (srgbClr/schemeClr/sysClr) контейнера."""
    if container is None:
        return None
    for child in container:
        if _local(child.tag) in ("srgbClr", "schemeClr", "sysClr"):
            return child
    return None


def _solid_fill_color(pr_elem, theme: dict[str, str] | None):
    """QColor однотонной заливки из spPr/tcPr/ln-элемента."""
    from pptx.oxml.ns import qn

    try:
        solid = pr_elem.find(qn("a:solidFill"))
    except Exception:  # noqa: BLE001
        return None
    if solid is None:
        return None
    return _resolve_color_elem(_color_child(solid), theme)


def _gradient_brush(grad_elem, theme, rect):
    from PySide6.QtGui import QLinearGradient

    if grad_elem is None:
        return None
    stops = []
    gs_lst = None
    for child in grad_elem:
        if _local(child.tag) == "gsLst":
            gs_lst = child
            break
    if gs_lst is None:
        return None
    for gs in gs_lst:
        if _local(gs.tag) != "gs":
            continue
        try:
            pos = int(gs.get("pos") or 0) / 100000.0
        except (TypeError, ValueError):
            pos = 0.0
        color = _resolve_color_elem(_color_child(gs), theme)
        if color is not None:
            stops.append((max(0.0, min(1.0, pos)), color))
    if len(stops) < 2:
        return None
    angle_deg = 0.0
    for child in grad_elem:
        if _local(child.tag) == "lin":
            try:
                angle_deg = int(child.get("ang") or 0) / 60000.0
            except (TypeError, ValueError):
                angle_deg = 0.0
            break
    import math

    rad = math.radians(angle_deg)
    dx, dy = math.cos(rad), math.sin(rad)
    cx, cy = rect.center().x(), rect.center().y()
    proj = 0.0
    for px, py in ((rect.left(), rect.top()), (rect.right(), rect.top()),
                   (rect.left(), rect.bottom()), (rect.right(), rect.bottom())):
        proj = max(proj, abs((px - cx) * dx + (py - cy) * dy))
    if proj <= 0:
        proj = max(rect.width(), rect.height()) / 2 or 1.0
    gradient = QLinearGradient(cx - dx * proj, cy - dy * proj, cx + dx * proj, cy + dy * proj)
    for pos, color in stops:
        gradient.setColorAt(pos, color)
    # PadSpread — дефолт QGradient в Qt (setSpreadMethod в PySide6 отсутствует).
    return gradient


def _picture_brush(blip_fill, part, rect):
    """QBrush из картинки заливки (blipFill), растянутой на rect."""
    from PySide6.QtGui import QBrush, QImage

    if blip_fill is None or part is None:
        return None
    blob = None
    embed = None
    src_rect = None
    for elem in blip_fill.iter():
        tag = _local(elem.tag)
        if tag == "blip" and embed is None:
            for attr, val in elem.attrib.items():
                if _local(attr) == "embed":
                    embed = val
        elif tag == "srcRect":
            src_rect = elem
    if embed is None:
        return None
    try:
        rel = part.rels[embed]
        blob = rel.target_part.blob
    except Exception:  # noqa: BLE001
        return None
    image = QImage.fromData(blob)
    if image.isNull():
        return None
    if src_rect is not None:
        def frac(name):
            try:
                return int(src_rect.get(name) or 0) / 100000.0
            except (TypeError, ValueError):
                return 0.0

        left = frac("l") * image.width()
        top = frac("t") * image.height()
        w = image.width() * max(0.01, 1.0 - frac("l") - frac("r"))
        h = image.height() * max(0.01, 1.0 - frac("t") - frac("b"))
        image = image.copy(int(left), int(top), int(w), int(h))
    tw = max(1, int(round(rect.width())))
    th = max(1, int(round(rect.height())))
    scaled = image.scaled(tw, th, 0, 1)  # IgnoreAspectRatio=0, Smooth=1
    if scaled.isNull():
        return None
    return QBrush(scaled)


def _fill_brush(pr_elem, theme, rect, scale, part=None):
    """QBrush заливки из spPr/tcPr (solid/gradient/picture/pattern-approx)."""
    from pptx.oxml.ns import qn
    from PySide6.QtGui import QBrush

    if pr_elem is None:
        return None
    try:
        for tag in ("a:noFill",):
            if pr_elem.find(qn(tag)) is not None:
                return None
        solid = pr_elem.find(qn("a:solidFill"))
        if solid is not None:
            color = _resolve_color_elem(_color_child(solid), theme)
            return QBrush(color) if color is not None else None
        grad = pr_elem.find(qn("a:gradFill"))
        if grad is not None:
            gradient = _gradient_brush(grad, theme, rect)
            return QBrush(gradient) if gradient is not None else None
        blip = pr_elem.find(qn("a:blipFill"))
        if blip is not None:
            return _picture_brush(blip, part, rect)
        patt = pr_elem.find(qn("a:pattFill"))
        if patt is not None:
            fg = patt.find(qn("a:fgClr"))
            color = _resolve_color_elem(_color_child(fg), theme)
            return QBrush(color) if color is not None else None
    except Exception:  # noqa: BLE001
        return None
    return None


def _pr_of_fill(fill):
    try:
        return fill._xPr
    except Exception:  # noqa: BLE001
        return None


def _solid_color(fill, theme: dict[str, str] | None = None):
    """QColor однотонной заливки (совместимость) или None."""
    if fill is None:
        return None
    if theme is not None:
        return _solid_fill_color(_pr_of_fill(fill), theme)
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


def _pen_for(shape, scale, theme: dict[str, str] | None = None):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QPen

    try:
        line = shape.line
        pr = _pr_of_fill(getattr(line, "fill", None))
    except Exception:  # noqa: BLE001
        return QPen(Qt.PenStyle.NoPen)
    brush = _fill_brush(pr, theme, None, scale) if pr is not None else None
    if brush is None:
        brush = _solid_color(getattr(line, "fill", None), theme)
        if brush is not None:
            brush = QBrush(brush)
    width_pt = None
    try:
        width_pt = line.width.pt if line.width is not None else None
    except Exception:  # noqa: BLE001
        width_pt = None
    if brush is None:
        # python-pptx: width задан без явной линии даёт дефолтную тонкую рамку
        # (чёрную у текстовых боксов) — на слайде её нет, не рисуем.
        return QPen(Qt.PenStyle.NoPen)
    pen = QPen(brush)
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


# --- геометрия фигур ----------------------------------------------------


def _custom_path(shape, rect):
    """QPainterPath из custGeom (FREEFORM и кастомная геометрия)."""
    from pptx.oxml.ns import qn
    from PySide6.QtGui import QPainterPath

    try:
        sp_pr = shape.element.spPr
        cust = sp_pr.find(qn("a:custGeom"))
    except Exception:  # noqa: BLE001
        return None
    if cust is None:
        return None
    path_lst = cust.find(qn("a:pathLst"))
    if path_lst is None or not len(path_lst):
        return None
    path_elem = path_lst[0]
    try:
        pw = float(path_elem.get("w") or 0)
        ph = float(path_elem.get("h") or 0)
    except (TypeError, ValueError):
        return None
    if pw <= 0 or ph <= 0:
        return None
    sx = rect.width() / pw
    sy = rect.height() / ph

    def pt_of(elem):
        try:
            return (rect.left() + float(elem.get("x") or 0) * sx,
                    rect.top() + float(elem.get("y") or 0) * sy)
        except (TypeError, ValueError):
            return None

    path = QPainterPath()
    started = False
    for cmd in path_elem:
        tag = _local(cmd.tag)
        if tag == "moveTo":
            pt = pt_of(cmd.find(qn("a:pt")))
            if pt is not None:
                path.moveTo(*pt)
                started = True
        elif tag == "lnTo":
            pt = pt_of(cmd.find(qn("a:pt")))
            if pt is not None:
                if not started:
                    path.moveTo(*pt)
                    started = True
                else:
                    path.lineTo(*pt)
        elif tag == "cubicBezTo":
            pts = [pt_of(p) for p in cmd.findall(qn("a:pt"))]
            if len(pts) == 3 and all(p is not None for p in pts):
                path.cubicTo(pts[0][0], pts[0][1], pts[1][0], pts[1][1], pts[2][0], pts[2][1])
                started = True
        elif tag == "quadBezTo":
            pts = [pt_of(p) for p in cmd.findall(qn("a:pt"))]
            if len(pts) == 2 and all(p is not None for p in pts):
                path.quadTo(pts[0][0], pts[0][1], pts[1][0], pts[1][1])
                started = True
        elif tag == "arcTo":
            pts = [pt_of(p) for p in cmd.findall(qn("a:pt"))]
            if pts and pts[-1] is not None:
                path.lineTo(*pts[-1])
                started = True
        elif tag == "close":
            path.closeSubpath()
    return path if started else None


def _poly(path, points) -> None:
    for i, (x, y) in enumerate(points):
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()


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
    left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
    cx, cy = rect.center().x(), rect.center().y()
    if "ROUNDED" in key:
        radius = min(w, h) * 0.16
        try:
            adj = float(shape.adjustments[0])
            if 0 < adj <= 0.5:
                radius = min(w, h) * adj
        except Exception:  # noqa: BLE001
            pass
        path.addRoundedRect(rect, radius, radius)
    elif "OVAL" in key or key == "ELLIPSE":
        path.addEllipse(rect)
    elif "DONUT" in key:
        inset = min(w, h) * 0.22
        path.setFillRule(QPainterPath.FillRule.OddEvenFill)
        path.addEllipse(rect)
        path.addEllipse(rect.adjusted(inset, inset, -inset, -inset))
    elif "REGULAR_PENTAGON" in key:
        import math

        pts = [
            (cx + (w / 2) * math.cos(-math.pi / 2 + i * 2 * math.pi / 5),
             cy + (h / 2) * math.sin(-math.pi / 2 + i * 2 * math.pi / 5))
            for i in range(5)
        ]
        _poly(path, pts)
    elif "HOME_PLATE" in key or key == "PENTAGON":
        notch = min(h * 0.5, w * 0.3)
        _poly(path, [(left, top), (right - notch, top), (right, cy), (right - notch, bottom), (left, bottom)])
    elif "HEXAGON" in key:
        notch = min(w * 0.25, h * 0.5)
        _poly(path, [(left + notch, top), (right - notch, top), (right, cy),
                     (right - notch, bottom), (left + notch, bottom), (left, cy)])
    elif "OCTAGON" in key:
        cut_x, cut_y = w * 0.29, h * 0.29
        _poly(path, [(left + cut_x, top), (right - cut_x, top), (right, top + cut_y),
                     (right, bottom - cut_y), (right - cut_x, bottom), (left + cut_x, bottom),
                     (left, bottom - cut_y), (left, top + cut_y)])
    elif "PARALLELOGRAM" in key:
        slant = min(w * 0.25, h * 0.6)
        _poly(path, [(left + slant, top), (right, top), (right - slant, bottom), (left, bottom)])
    elif "TRAPEZOID" in key:
        inset = w * 0.22
        _poly(path, [(left + inset, top), (right - inset, top), (right, bottom), (left, bottom)])
    elif "CROSS" in key or key == "PLUS":
        t = 0.32  # доля толщины рукава
        x1, x2 = left + w * (0.5 - t / 2), left + w * (0.5 + t / 2)
        y1, y2 = top + h * (0.5 - t / 2), top + h * (0.5 + t / 2)
        _poly(path, [(x1, top), (x2, top), (x2, y1), (right, y1), (right, y2), (x2, y2),
                     (x2, bottom), (x1, bottom), (x1, y2), (left, y2), (left, y1), (x1, y1)])
    elif "LIGHTNING" in key or "BOLT" in key:
        _poly(path, [(left + w * 0.55, top), (left + w * 0.25, top + h * 0.55),
                     (left + w * 0.45, top + h * 0.55), (left + w * 0.35, bottom),
                     (left + w * 0.75, top + h * 0.4), (left + w * 0.55, top + h * 0.4)])
    elif "HEART" in key:
        path.moveTo(cx, top + h * 0.85)
        path.cubicTo(left - w * 0.05, top + h * 0.45, left + w * 0.08, top + h * 0.02, cx, top + h * 0.28)
        path.cubicTo(right - w * 0.08, top + h * 0.02, right + w * 0.05, top + h * 0.45, cx, top + h * 0.85)
        path.closeSubpath()
    elif "SUN" in key:
        import math

        pts = []
        for i in range(24):
            angle = -math.pi / 2 + i * math.pi / 12
            r_scale = 1.0 if i % 2 == 0 else 0.72
            pts.append((cx + math.cos(angle) * (w / 2) * r_scale,
                        cy + math.sin(angle) * (h / 2) * r_scale))
        _poly(path, pts)
    elif "PIE" in key or "CHORD" in key:
        path.moveTo(cx, cy)
        path.arcTo(rect, 90.0, 270.0)
        path.closeSubpath()
    elif "DIAMOND" in key:
        _poly(path, [(cx, top), (right, cy), (cx, bottom), (left, cy)])
    elif "RIGHT_TRIANGLE" in key:
        _poly(path, [(left, top), (left, bottom), (right, bottom)])
    elif "TRIANGLE" in key:
        _poly(path, [(cx, top), (right, bottom), (left, bottom)])
    elif "RIGHT_ARROW" in key or key == "RIGHT_ARROW":
        head = min(h * 0.55, w * 0.45)
        x_head = right - head
        _poly(path, [(left, top + h * 0.25), (x_head, top + h * 0.25), (x_head, top),
                     (right, cy), (x_head, bottom), (x_head, bottom - h * 0.25),
                     (left, bottom - h * 0.25)])
    elif "LEFT_ARROW" in key:
        head = min(h * 0.55, w * 0.45)
        x_head = left + head
        _poly(path, [(right, top + h * 0.25), (x_head, top + h * 0.25), (x_head, top),
                     (left, cy), (x_head, bottom), (x_head, bottom - h * 0.25),
                     (right, bottom - h * 0.25)])
    elif "UP_ARROW" in key:
        head = min(w * 0.55, h * 0.45)
        y_head = top + head
        _poly(path, [(left + w * 0.25, bottom), (left + w * 0.25, y_head), (left, y_head),
                     (cx, top), (right, y_head), (right - w * 0.25, y_head), (right - w * 0.25, bottom)])
    elif "DOWN_ARROW" in key:
        head = min(w * 0.55, h * 0.45)
        y_head = bottom - head
        _poly(path, [(left + w * 0.25, top), (left + w * 0.25, y_head), (left, y_head),
                     (cx, bottom), (right, y_head), (right - w * 0.25, y_head), (right - w * 0.25, top)])
    elif "CHEVRON" in key:
        notch = min(h * 0.4, w * 0.25)
        _poly(path, [(left, top), (right - notch, top), (right, cy),
                     (right - notch, bottom), (left, bottom), (left + notch, cy)])
    elif "STAR" in key:
        import math

        pts = []
        for i in range(10):
            angle = -math.pi / 2 + i * math.pi / 5
            r_scale = 1.0 if i % 2 == 0 else 0.45
            pts.append((cx + math.cos(angle) * (w / 2) * r_scale,
                        cy + math.sin(angle) * (h / 2) * r_scale))
        _poly(path, pts)
    else:
        custom = _custom_path(shape, rect)
        if custom is not None:
            return custom
        path.addRect(rect)
    return path


# --- текст ----------------------------------------------------------------


def _run_color(run, default, theme: dict[str, str] | None = None):
    try:
        rgb = run.font.color.rgb
    except Exception:  # noqa: BLE001
        rgb = None
    color = _qcolor_from_rgb(rgb) if rgb is not None else None
    if color is not None:
        return color
    if theme is not None:
        try:
            from pptx.oxml.ns import qn

            r_pr = run._r.find(qn("a:rPr"))
            themed = _solid_fill_color(r_pr, theme) if r_pr is not None else None
            if themed is not None:
                return themed
        except Exception:  # noqa: BLE001
            pass
    return default


def _autofit_scale(text_frame) -> tuple[float, float]:
    """(fontScale, lineSpacingFactor) из bodyPr/normAutofit."""
    font_scale, line_factor = 1.0, 1.0
    try:
        from pptx.oxml.ns import qn

        tx_body = text_frame._txBody
        body_pr = tx_body.find(qn("a:bodyPr"))
        norm = body_pr.find(qn("a:normAutofit")) if body_pr is not None else None
        if norm is not None:
            fs = norm.get("fontScale")
            if fs:
                font_scale = max(0.1, min(1.0, int(fs) / 100000.0))
            red = norm.get("lnSpcReduction")
            if red:
                line_factor = max(0.1, 1.0 - int(red) / 100000.0)
    except Exception:  # noqa: BLE001
        pass
    return font_scale, line_factor


def _bullet_prefix(para, counters: dict) -> str:
    """Маркер абзаца из pPr: buChar/buAutoNum/buBlip."""
    try:
        p_pr = para._pPr
    except Exception:  # noqa: BLE001
        return ""
    if p_pr is None:
        return ""
    prefix = ""
    try:
        from pptx.oxml.ns import qn

        bu_char = p_pr.find(qn("a:buChar"))
        bu_auto = p_pr.find(qn("a:buAutoNum"))
        if p_pr.find(qn("a:buNone")) is not None:
            return ""
        level = 0
        try:
            level = int(para.level or 0)
        except Exception:  # noqa: BLE001
            level = 0
        if bu_char is not None:
            prefix = (bu_char.get("char") or "•") + "  "
        elif bu_auto is not None:
            key = (level, bu_auto.get("type") or "arabicPeriod")
            counters[key] = counters.get(key, 0) + 1
            prefix = f"{counters[key]}.  "
    except Exception:  # noqa: BLE001
        return ""
    return prefix


def _draw_text_frame(painter, text_frame, rect, scale, default_color, theme=None) -> None:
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

    font_scale, line_factor = _autofit_scale(text_frame)
    default_px = max(8.0, 18.0 * scale * font_scale)
    counters: dict = {}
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
                style += f"line-height:{float(para.line_spacing) * line_factor:.3f};"
        except Exception:  # noqa: BLE001
            pass
        prefix = _bullet_prefix(para, counters)
        _run_html: list[str] = []
        for run in para.runs:
            if not run.text:
                continue
            rstyle = ""
            try:
                size_px = (run.font.size.pt * scale * font_scale) if run.font.size is not None else default_px
            except Exception:  # noqa: BLE001
                size_px = default_px
            rstyle += f"font-size:{size_px:.1f}px;"
            color = _run_color(run, default_color, theme)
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
        body = (html.escape(prefix) if prefix else "") + "".join(_run_html)
        parts.append(f'<p style="{style}">{body}</p>')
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


# --- таблицы и картинки ---------------------------------------------------


def _draw_table(painter, shape, rect, scale, theme=None) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QPen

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
            tc_pr = None
            try:
                tc_pr = cell._tc.get_or_add_tcPr()
            except Exception:  # noqa: BLE001
                tc_pr = None
            brush = _fill_brush(tc_pr, theme, cell_rect, scale) if tc_pr is not None else None
            if brush is None:
                solid = _solid_color(getattr(cell, "fill", None), theme)
                brush = QBrush(solid) if solid is not None else None
            if brush is not None:
                painter.fillRect(cell_rect, brush)
            painter.setPen(border)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(cell_rect)
            fill_color = _solid_fill_color(tc_pr, theme) if tc_pr is not None else None
            if fill_color is None:
                fill_color = _solid_color(getattr(cell, "fill", None), theme)
            default = _qcolor_from_rgb((255, 255, 255)) if _is_dark(fill_color) else _qcolor_from_rgb((0, 0, 0))
            try:
                _draw_text_frame(painter, cell.text_frame, cell_rect, scale, default, theme)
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


def _draw_connector(painter, shape, scale, theme=None) -> bool:
    try:
        x1, y1 = _pt(shape.begin_x) * scale, _pt(shape.begin_y) * scale
        x2, y2 = _pt(shape.end_x) * scale, _pt(shape.end_y) * scale
    except Exception:  # noqa: BLE001
        return False
    painter.setPen(_pen_for(shape, scale, theme))
    painter.drawLine(x1, y1, x2, y2)
    return True


def _placeholder_idx(shape) -> int | None:
    try:
        if not shape.is_placeholder:
            return None
        return int(shape.placeholder_format.idx)
    except Exception:  # noqa: BLE001
        return None


def _draw_shape(painter, shape, scale, ctx=None) -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QTransform

    theme = (ctx or {}).get("theme")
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
                _draw_shape(painter, sub, scale, ctx)
        except Exception:  # noqa: BLE001
            pass
        painter.restore()
        return

    if shape_type == MSO_SHAPE_TYPE.LINE:
        _draw_connector(painter, shape, scale, theme)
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
        _draw_table(painter, shape, rect, scale, theme)
        return
    if shape_type == MSO_SHAPE_TYPE.PICTURE:
        _draw_picture(painter, shape, rect)
        return

    path = _shape_path(shape, rect)
    sp_pr = None
    part = None
    try:
        sp_pr = shape.element.spPr
        part = shape.part
    except Exception:  # noqa: BLE001
        pass
    brush = _fill_brush(sp_pr, theme, rect, scale, part) if sp_pr is not None else None
    fill_color = None
    if brush is not None:
        if brush.style() == Qt.BrushStyle.TexturePattern:
            painter.save()
            painter.translate(rect.left(), rect.top())
            painter.fillPath(path.translated(-rect.left(), -rect.top()), brush)
            painter.restore()
        else:
            painter.fillPath(path, brush)
        fill_color = _solid_fill_color(sp_pr, theme) if sp_pr is not None else None
    pen = _pen_for(shape, scale, theme)
    if pen.style() != Qt.PenStyle.NoPen:
        painter.strokePath(path, pen)

    try:
        has_text = bool(shape.has_text_frame)
    except Exception:  # noqa: BLE001
        has_text = False
    if has_text:
        text_frame = shape.text_frame
        if not (text_frame.text or "").strip() and ctx:
            idx = _placeholder_idx(shape)
            inherited = (ctx.get("ph_texts") or {}).get(idx) if idx is not None else None
            if inherited is not None:
                text_frame = inherited
        default = _qcolor_from_rgb((255, 255, 255)) if _is_dark(fill_color) else _qcolor_from_rgb((0, 0, 0))
        _draw_text_frame(painter, text_frame, rect, scale, default, theme)


def _background_brush(slide_like, theme, rect, scale):
    """Заливка фона слайда/макета/мастера (с определённой частью для картинок)."""
    try:
        fill = slide_like.background.fill
    except Exception:  # noqa: BLE001
        return None
    part = None
    try:
        part = slide_like.part
    except Exception:  # noqa: BLE001
        part = None
    brush = _fill_brush(_pr_of_fill(fill), theme, rect, scale, part)
    if brush is None:
        solid = _solid_color(fill, theme)
        if solid is not None:
            from PySide6.QtGui import QBrush

            brush = QBrush(solid)
    return brush


def _inherited_placeholder_texts(layout, master) -> dict[int, object]:
    """text_frame плейсхолдеров макета/мастера по idx (для пустых на слайде)."""
    texts: dict[int, object] = {}
    for source in (master, layout):
        if source is None:
            continue
        try:
            shapes = source.shapes
        except Exception:  # noqa: BLE001
            continue
        for shape in shapes:
            idx = _placeholder_idx(shape)
            if idx is None:
                continue
            try:
                tf = shape.text_frame
                if (tf.text or "").strip():
                    texts[idx] = tf
            except Exception:  # noqa: BLE001
                continue
    return texts


def _is_placeholder_shape(shape) -> bool:
    try:
        return bool(shape.is_placeholder)
    except Exception:  # noqa: BLE001
        return False


def render_pptx_slides(path: Path, output_dir: Path, target_width: int = 3840) -> list[Path] | None:
    """Рендерит слайды PPTX в PNG в output_dir. None при неудаче/нет библиотек.

    target_width по умолчанию 3840: школьные доски часто 4K, и рендер
    мельче ширины экрана при показе растягивается с мылом.
    """
    try:
        from pptx import Presentation
        from PySide6.QtCore import QRectF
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
    theme = _theme_colors(path)
    canvas_rect = QRectF(0, 0, canvas_w, canvas_h)

    rendered: list[Path] = []
    for idx, slide in enumerate(prs.slides, 1):
        image = QImage(canvas_w, canvas_h, QImage.Format.Format_ARGB32)
        image.fill(QColor(255, 255, 255))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        layout = None
        master = None
        try:
            layout = slide.slide_layout
            master = layout.slide_master if layout is not None else None
        except Exception:  # noqa: BLE001
            layout, master = None, None
        ctx = {"theme": theme, "ph_texts": _inherited_placeholder_texts(layout, master)}
        try:
            # Фон: слайд -> макет -> мастер.
            bg_brush = None
            for source in (slide, layout, master):
                if source is None:
                    continue
                bg_brush = _background_brush(source, theme, canvas_rect, scale)
                if bg_brush is not None:
                    break
            if bg_brush is not None:
                painter.fillRect(canvas_rect, bg_brush)
            # Унаследованные фигуры (фон/логотипы из мастера и макета),
            # плейсхолдеры рисует сам слайд.
            for source in (master, layout):
                if source is None:
                    continue
                try:
                    inherited_shapes = list(source.shapes)
                except Exception:  # noqa: BLE001
                    continue
                for shape in inherited_shapes:
                    if _is_placeholder_shape(shape):
                        continue
                    try:
                        _draw_shape(painter, shape, scale, ctx)
                    except Exception:  # noqa: BLE001
                        continue
            for shape in slide.shapes:
                try:
                    _draw_shape(painter, shape, scale, ctx)
                except Exception:  # noqa: BLE001 - одна битая фигура не валит слайд
                    continue
        finally:
            painter.end()
        target = output_dir / f"slide-{idx:04d}.png"
        if not image.save(str(target), "PNG"):
            return None
        rendered.append(target)
    return rendered or None
