"""Встроенный рендер слайдов PPTX картинками (запасной путь без LibreOffice).

Рисует слайд средствами QPainter по геометрии фигур python-pptx: фон слайда
(с наследованием от макета и мастера), фигуры с заливками (однотонные —
включая цвета темы с модификаторами — градиенты и картинки), обводки и тени,
текст с наследованием стилей мастера/макета (txStyles: размер, цвет темы,
шрифт темы, выравнивание, маркеры, авто-масштаб), таблицы включая стили
таблиц темы, диаграммы (столбцы/бары/линии/области/круг/кольцо/точки),
картинки (с crop) и группы фигур с их трансформацией. Это приближение
внешнего вида — точные шрифты, SmartArt и сложные эффекты остаются
за LibreOffice, — но слайд выглядит как слайд, а не как голый текст.
Текстовый слой для поиска берётся отдельно из fallback.pptx_pages.
"""

from __future__ import annotations

import html
import sys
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


def _theme_fonts(path: Path) -> dict[str, str]:
    """Шрифты темы: {'major': latin главных, 'minor': latin второстепенных}."""
    fonts: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as zf:
            names = sorted(
                n for n in zf.namelist()
                if n.startswith("ppt/theme/theme") and n.endswith(".xml")
            )
            if not names:
                return fonts
            root = ET.fromstring(zf.read(names[0]))
    except Exception:  # noqa: BLE001
        return fonts
    scheme = None
    for elem in root.iter():
        if _local(elem.tag) == "fontScheme":
            scheme = elem
            break
    if scheme is None:
        return fonts
    for group_name, key in (("majorFont", "major"), ("minorFont", "minor")):
        for child in scheme:
            if _local(child.tag) != group_name:
                continue
            for sub in child:
                if _local(sub.tag) == "latin":
                    fonts[key] = sub.get("typeface") or ""
                    break
            break
    return fonts


# --- встроенные шрифты и цепочка выбора -------------------------------------
#
# Порядок выбора шрифта для текста слайда:
#   1) шрифт, уже установленный на компьютере пользователя (системный);
#   2) встроенный в программу свободный шрифт с той же метрикой
#      (Carlito = Calibri, Caladea = Cambria, Tinos = Times New Roman и т.д.);
#   3) имя как есть — Qt сам подберёт ближайший похожий.
# Встроенные файлы лежат в assets/fonts (в exe — sys._MEIPASS/fonts).

_BUNDLED_FONT_ALIASES = {
    "calibri": "Carlito",
    "calibri light": "Carlito",
    "cambria": "Caladea",
    "cambria math": "Caladea",
    "times new roman": "Tinos",
    "times": "Tinos",
    "courier new": "Cousine",
    "courier": "Cousine",
    "georgia": "Gelasio",
    "comic sans ms": "Comic Neue",
    "comic sans": "Comic Neue",
    "verdana": "DejaVu Sans",
    "tahoma": "DejaVu Sans",
    "microsoft sans serif": "DejaVu Sans",
    "trebuchet ms": "DejaVu Sans",
    "franklin gothic medium": "DejaVu Sans",
    "lucida sans unicode": "DejaVu Sans",
    "helvetica": "DejaVu Sans",
    "segoe ui": "Carlito",
    "consolas": "DejaVu Sans Mono",
    "lucida console": "DejaVu Sans Mono",
    "garamond": "DejaVu Serif",
    "book antiqua": "DejaVu Serif",
    "palatino linotype": "DejaVu Serif",
}

_bundled_fonts_registered = False


def _bundled_fonts_dir() -> Path | None:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "fonts")
    try:
        candidates.append(Path(__file__).resolve().parents[2] / "assets" / "fonts")
    except Exception:  # noqa: BLE001
        pass
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except Exception:  # noqa: BLE001
            continue
    return None


def _register_bundled_fonts() -> None:
    """Регистрирует встроенные TTF в Qt (идемпотентно)."""
    global _bundled_fonts_registered
    if _bundled_fonts_registered:
        return
    _bundled_fonts_registered = True
    try:
        from PySide6.QtGui import QFontDatabase
    except Exception:  # noqa: BLE001
        return
    fonts_dir = _bundled_fonts_dir()
    if fonts_dir is None:
        return
    for font_file in sorted(fonts_dir.glob("*.ttf")):
        try:
            QFontDatabase.addApplicationFont(str(font_file))
        except Exception:  # noqa: BLE001
            continue


def _font_available(name: str | None) -> bool:
    if not name:
        return False
    try:
        from PySide6.QtGui import QFontDatabase

        return QFontDatabase.hasFamily(name)
    except Exception:  # noqa: BLE001
        return False


def _resolve_font_name(name, theme_fonts: dict[str, str] | None) -> str | None:
    """Шрифт по цепочке: системный -> встроенный аналог -> как есть (Qt подберёт)."""
    if not name:
        return None
    if name.startswith("+"):
        themed = None
        if theme_fonts:
            if name.startswith("+mj"):
                themed = theme_fonts.get("major")
            elif name.startswith("+mn"):
                themed = theme_fonts.get("minor")
        if themed and not themed.startswith("+"):
            return _resolve_font_name(themed, theme_fonts)
        return None
    clean = name.strip().strip("'\"")
    if not clean:
        return None
    if _font_available(clean):
        return clean
    alias = _BUNDLED_FONT_ALIASES.get(clean.lower())
    if alias and _font_available(alias):
        return alias
    return clean


def _scheme_color(scheme_name: str, theme: dict[str, str] | None):
    """QColor имени схемы темы (accent1 и т.п.) или None."""
    from PySide6.QtGui import QColor

    hexval = _scheme_hex(scheme_name, theme)
    if not hexval:
        return None
    try:
        return QColor(int(hexval[0:2], 16), int(hexval[2:4], 16), int(hexval[4:6], 16))
    except (TypeError, ValueError, IndexError):
        return None


def _apply_lum(color, mod: float | None = None, off: float | None = None):
    """lumMod/lumOff над готовым QColor (как в _resolve_color_elem)."""
    from PySide6.QtGui import QColor

    h, s, lum, a = color.getHslF()
    if mod is not None:
        lum = max(0.0, min(1.0, lum * mod))
    if off is not None:
        lum = max(0.0, min(1.0, lum + off))
    return QColor.fromHslF(h if h >= 0 else 0.0, s, lum, a)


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


# --- стили текста мастеров и макетов (txStyles / lstStyle) -----------------
#
# Реальные презентации почти никогда не задают размер/цвет текста прямо
# в прогонах: всё берётся из стилей мастера (titleStyle/bodyStyle/otherStyle)
# и lstStyle макетов. Без этого встроенный рендер рисовал бы текст 18pt —
# здесь разбираем эти уровни и подмешиваем недостающие свойства.


def _bool_attr(elem, name: str):
    val = elem.get(name)
    if val is None:
        return None
    if val in ("1", "true", "on"):
        return True
    if val in ("0", "false", "off"):
        return False
    return None


def _parse_level_style(p_pr) -> dict:
    """Словарь свойств абзацного уровня из a:lvlNpPr (пустые ключи = не задано)."""
    style: dict = {}
    if p_pr is None:
        return style
    try:
        from pptx.oxml.ns import qn

        def child_of(parent, tag):
            return parent.find(qn(tag)) if parent is not None else None

        algn = p_pr.get("algn")
        if algn in ("l", "ctr", "r", "just", "dist"):
            style["algn"] = {"l": "left", "ctr": "center", "r": "right",
                             "just": "justify", "dist": "justify"}[algn]
        def_rpr = child_of(p_pr, "a:defRPr")
        if def_rpr is not None:
            sz = def_rpr.get("sz")
            if sz:
                try:
                    style["sz_pt"] = int(sz) / 100.0
                except (TypeError, ValueError):
                    pass
            style["b"] = _bool_attr(def_rpr, "b")
            style["i"] = _bool_attr(def_rpr, "i")
            u_val = def_rpr.get("u")
            if u_val is not None:
                style["u"] = u_val != "none"
            solid = child_of(def_rpr, "a:solidFill")
            if solid is not None:
                style["color_elem"] = _color_child(solid)
            latin = child_of(def_rpr, "a:latin")
            if latin is not None and latin.get("typeface"):
                style["latin"] = latin.get("typeface")
        ln_spc = child_of(p_pr, "a:lnSpc")
        if ln_spc is not None:
            pct = child_of(ln_spc, "a:spcPct")
            if pct is not None and pct.get("val"):
                try:
                    style["ln_spc"] = int(pct.get("val")) / 100000.0
                except (TypeError, ValueError):
                    pass
        for key, tag in (("spc_bef_pt", "a:spcBef"), ("spc_aft_pt", "a:spcAft")):
            holder = child_of(p_pr, tag)
            if holder is None:
                continue
            pts = child_of(holder, "a:spcPts")
            if pts is not None and pts.get("val"):
                try:
                    style[key] = int(pts.get("val")) / 100.0
                except (TypeError, ValueError):
                    pass
            elif key == "spc_bef_pt" and style.get("sz_pt"):
                pct = child_of(holder, "a:spcPct")
                if pct is not None and pct.get("val"):
                    try:
                        style[key] = int(pct.get("val")) / 100000.0 * style["sz_pt"]
                    except (TypeError, ValueError):
                        pass
        if p_pr.find(qn("a:buNone")) is not None:
            style["bu_kind"] = "none"
        else:
            bu_char = p_pr.find(qn("a:buChar"))
            bu_auto = p_pr.find(qn("a:buAutoNum"))
            if bu_char is not None:
                style["bu_kind"] = "char"
                style["bu_char"] = bu_char.get("char") or "•"
            elif bu_auto is not None:
                style["bu_kind"] = "auto"
                style["bu_type"] = bu_auto.get("type") or "arabicPeriod"
    except Exception:  # noqa: BLE001
        return style
    return {k: v for k, v in style.items() if v is not None}


def _levels_from_container(container) -> list[dict]:
    """lvl1pPr..lvl9pPr из lstStyle/titleStyle/... в список по уровням."""
    levels: list[dict] = []
    if container is None:
        return levels
    for child in container:
        tag = _local(child.tag)
        if tag.startswith("lvl") and tag.endswith("pPr"):
            digits = "".join(c for c in tag if c.isdigit())
            idx = (int(digits) - 1) if digits else len(levels)
            while len(levels) <= idx:
                levels.append({})
            levels[idx] = _parse_level_style(child)
    return levels


def _shape_level_styles(shape) -> list[dict] | None:
    """Уровни из lstStyle текстового фрейма фигуры (None, если lstStyle нет)."""
    try:
        from pptx.oxml.ns import qn

        lst = shape.text_frame._txBody.find(qn("a:lstStyle"))
    except Exception:  # noqa: BLE001
        return None
    if lst is None:
        return None
    levels = _levels_from_container(lst)
    return levels or None


def _master_tx_styles(master) -> dict[str, list[dict]]:
    """txStyles мастера: {'title': [...], 'body': [...], 'other': [...]}."""
    result: dict[str, list[dict]] = {"title": [], "body": [], "other": []}
    if master is None:
        return result
    try:
        from pptx.oxml.ns import qn

        tx_styles = master._element.find(qn("p:txStyles"))
    except Exception:  # noqa: BLE001
        return result
    if tx_styles is None:
        return result
    name_map = {"titleStyle": "title", "bodyStyle": "body", "otherStyle": "other"}
    for child in tx_styles:
        key = name_map.get(_local(child.tag))
        if key:
            result[key] = _levels_from_container(child)
    return result


def _merge_level_styles(base: list[dict], override: list[dict] | None) -> list[dict]:
    """Поуровневый мердж: непустые поля override выигрывают."""
    if not override:
        return list(base)
    merged: list[dict] = []
    for i in range(max(len(base), len(override))):
        level = {}
        if i < len(base):
            level.update(base[i])
        if i < len(override):
            level.update(override[i])
        merged.append(level)
    return merged


def _placeholder_kind(shape) -> str:
    """'title'/'body'/'other' по типу плейсхолдера (для выбора txStyles)."""
    try:
        if not shape.is_placeholder:
            return "other"
        ph_type = str(shape.placeholder_format.type).split(" ")[0].upper()
    except Exception:  # noqa: BLE001
        return "other"
    if ph_type in ("TITLE", "CENTER_TITLE"):
        return "title"
    if ph_type in ("BODY", "OBJECT", "SUBTITLE"):
        return "body"
    return "other"


def _shape_style_levels(shape, ctx) -> list[dict] | None:
    """Итоговые уровни стиля текста фигуры: мастер -> макет -> фигура."""
    if not ctx:
        return None
    tx_styles = ctx.get("tx_styles") or {}
    levels = list(tx_styles.get(_placeholder_kind(shape)) or [])
    idx = _placeholder_idx(shape)
    layout_lst = ctx.get("layout_lst") or {}
    if idx is not None and idx in layout_lst:
        levels = _merge_level_styles(levels, layout_lst[idx])
    own = _shape_level_styles(shape)
    if own:
        levels = _merge_level_styles(levels, own)
    return levels or None


def _layout_level_styles(layout) -> dict[int, list[dict]]:
    """lstStyle плейсхолдеров макета по idx."""
    result: dict[int, list[dict]] = {}
    if layout is None:
        return result
    try:
        shapes = list(layout.shapes)
    except Exception:  # noqa: BLE001
        return result
    for shape in shapes:
        idx = _placeholder_idx(shape)
        if idx is None:
            continue
        levels = _shape_level_styles(shape)
        if levels:
            result[idx] = levels
    return result


# --- текст ----------------------------------------------------------------


def _run_explicit_color(run, theme: dict[str, str] | None = None):
    """Явный цвет прогона (RGB или тема в rPr) или None, если не задан."""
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
    return None


def _run_color(run, default, theme: dict[str, str] | None = None):
    color = _run_explicit_color(run, theme)
    return color if color is not None else default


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


def _bullet_prefix(para, counters: dict, lvl_style: dict | None = None) -> str:
    """Маркер абзаца: явный buChar/buAutoNum из pPr или из стиля уровня."""
    level = 0
    try:
        level = int(para.level or 0)
    except Exception:  # noqa: BLE001
        level = 0

    def numbered(kind: str) -> str:
        key = (level, kind)
        counters[key] = counters.get(key, 0) + 1
        return f"{counters[key]}.  "

    p_pr = None
    try:
        p_pr = para._pPr
    except Exception:  # noqa: BLE001
        p_pr = None
    if p_pr is not None:
        try:
            from pptx.oxml.ns import qn

            if p_pr.find(qn("a:buNone")) is not None:
                return ""
            bu_char = p_pr.find(qn("a:buChar"))
            bu_auto = p_pr.find(qn("a:buAutoNum"))
            if bu_char is not None:
                return (bu_char.get("char") or "•") + "  "
            if bu_auto is not None:
                return numbered(bu_auto.get("type") or "arabicPeriod")
        except Exception:  # noqa: BLE001
            pass
    if lvl_style:
        kind = lvl_style.get("bu_kind")
        if kind == "none":
            return ""
        if kind == "char":
            return (lvl_style.get("bu_char") or "•") + "  "
        if kind == "auto":
            return numbered(lvl_style.get("bu_type") or "arabicPeriod")
    return ""


def _draw_text_frame(painter, text_frame, rect, scale, default_color, theme=None,
                     style_levels=None, theme_fonts=None, bold_default=None,
                     anchor_override=None, overflow_visible: bool = False) -> None:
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
        lvl: dict = {}
        if style_levels:
            try:
                para_level = int(para.level or 0)
            except Exception:  # noqa: BLE001
                para_level = 0
            idx = max(0, min(para_level, len(style_levels) - 1))
            lvl = style_levels[idx] or {}
        align = "left"
        try:
            name = getattr(para.alignment, "name", "") or ""
            align_map = {"CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify"}
            if name in align_map:
                align = align_map[name]
            elif lvl.get("algn"):
                align = lvl["algn"]
        except Exception:  # noqa: BLE001
            align = lvl.get("algn") or "left"
        style = f"text-align:{align};"
        try:
            if para.space_before is not None:
                style += f"margin-top:{_pt(para.space_before) * scale:.1f}px;"
            elif lvl.get("spc_bef_pt") is not None:
                style += f"margin-top:{lvl['spc_bef_pt'] * scale:.1f}px;"
            if para.space_after is not None:
                style += f"margin-bottom:{_pt(para.space_after) * scale:.1f}px;"
            elif lvl.get("spc_aft_pt") is not None:
                style += f"margin-bottom:{lvl['spc_aft_pt'] * scale:.1f}px;"
            line_spacing = para.line_spacing or lvl.get("ln_spc")
            if line_spacing:
                if isinstance(line_spacing, float):
                    # Множитель междустрочного интервала (1.5 и т.п.).
                    style += f"line-height:{line_spacing * line_factor:.3f};"
                else:
                    # Точное значение a:lnSpc/a:spcPts — python-pptx отдаёт
                    # Length в EMU; Qt понимает line-height в % от кегля.
                    try:
                        _ls_pt = float(line_spacing) / 12700.0
                    except (TypeError, ValueError):
                        _ls_pt = 0.0
                    if _ls_pt > 0:
                        # % считаем от максимального кегля абзаца (Qt берёт
                        # line-height в % от шрифта абзаца).
                        _base_pt = 18.0
                        try:
                            _sizes = [
                                r.font.size.pt for r in para.runs if r.font.size is not None
                            ]
                            if _sizes:
                                _base_pt = max(_sizes)
                        except Exception:  # noqa: BLE001
                            pass
                        _pct = _ls_pt * line_factor / _base_pt * 100.0
                        style += f"line-height:{_pct:.0f}%;"
        except Exception:  # noqa: BLE001
            pass
        prefix = _bullet_prefix(para, counters, lvl)
        _run_html: list[str] = []
        for run in para.runs:
            if not run.text:
                continue
            rstyle = ""
            try:
                if run.font.size is not None:
                    size_px = run.font.size.pt * scale * font_scale
                elif lvl.get("sz_pt"):
                    size_px = lvl["sz_pt"] * scale * font_scale
                else:
                    size_px = default_px
            except Exception:  # noqa: BLE001
                size_px = default_px
            rstyle += f"font-size:{size_px:.1f}px;"
            color = _run_explicit_color(run, theme)
            if color is None and lvl.get("color_elem") is not None:
                color = _resolve_color_elem(lvl["color_elem"], theme)
            if color is None:
                color = default_color
            rstyle += f"color:#{color.name()[1:]};"
            try:
                bold = run.font.bold
                if bold is None:
                    bold = lvl.get("b", bold_default)
                if bold:
                    rstyle += "font-weight:bold;"
                italic = run.font.italic
                if italic is None:
                    italic = lvl.get("i")
                if italic:
                    rstyle += "font-style:italic;"
                underline = run.font.underline
                if underline is None:
                    underline = lvl.get("u")
                if underline:
                    rstyle += "text-decoration:underline;"
                fname = run.font.name or _resolve_font_name(lvl.get("latin"), theme_fonts)
                fname = (fname or "").replace("'", "").replace('"', "")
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

    # wrap="none": текст в одну строку без переноса (как в PowerPoint,
    # длинная строка просто выходит за пределы фигуры).
    wrap_none = False
    try:
        from pptx.oxml.ns import qn as _qn

        _body_pr = text_frame._txBody.find(_qn("a:bodyPr"))
        wrap_none = _body_pr is not None and _body_pr.get("wrap") == "none"
    except Exception:  # noqa: BLE001
        wrap_none = False
    first_align = "left"
    if wrap_none:
        for _para in text_frame.paragraphs:
            if (_para.text or "").strip():
                try:
                    _nm = getattr(_para.alignment, "name", "") or ""
                except Exception:  # noqa: BLE001
                    _nm = ""
                first_align = {"CENTER": "center", "RIGHT": "right"}.get(_nm, "left")
                break

    doc = QTextDocument()
    font = QFont(_resolve_font_name("Calibri", theme_fonts) or "Calibri")
    font.setPixelSize(int(default_px))
    doc.setDefaultFont(font)
    doc.setDefaultStyleSheet("p { margin: 0; }")
    if wrap_none:
        from PySide6.QtGui import QTextOption

        _opt = QTextOption()
        _opt.setWrapMode(QTextOption.WrapMode.NoWrap)
        doc.setDefaultTextOption(_opt)
        doc.setTextWidth(1000000.0)
    doc.setHtml("".join(parts))
    if not wrap_none:
        doc.setTextWidth(inner.width())
    doc_height = doc.size().height()

    anchor_name = anchor_override or ""
    if not anchor_name:
        try:
            anchor_name = getattr(text_frame.vertical_anchor, "name", "") or ""
        except Exception:  # noqa: BLE001
            anchor_name = ""
    y = inner.y()
    if anchor_name == "MIDDLE":
        _off = (inner.height() - doc_height) / 2
        y += _off if overflow_visible else max(0.0, _off)
    elif anchor_name == "BOTTOM":
        _off = inner.height() - doc_height
        y += _off if overflow_visible else max(0.0, _off)
    x = inner.x()
    if wrap_none:
        _doc_w = doc.size().width()
        if first_align == "center":
            x += (inner.width() - _doc_w) / 2
        elif first_align == "right":
            x += inner.width() - _doc_w

    painter.save()
    if not overflow_visible:
        painter.setClipRect(rect)
    painter.translate(x, y)
    doc.drawContents(painter)
    painter.restore()


# --- стили таблиц темы ------------------------------------------------------
#
# Таблица в файле часто не задаёт заливки ячеек, а ссылается на стиль темы
# (a:tblStyleLst, напр. Medium Style 2 Accent 1): шапка и полосатая
# раскраска берутся оттуда. Парсим стили из темы; если темы без стилей
# (как у python-pptx по умолчанию) — приближаем дефолтный стиль по его GUID.

_DEFAULT_TABLE_GUID = "5C22544A7EE64342B04885BDC9FD1C3A"  # Medium Style 2 Accent 1
_TABLE_REGIONS = ("tcStyle", "firstRow", "lastRow", "firstCol", "lastCol",
                  "band1H", "band2H", "band1V", "band2V")


def _norm_guid(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isalnum()).upper()


def _theme_table_styles(path: Path) -> dict[str, dict]:
    """tblStyleLst темы: guid -> {'regions': {имя: {fill, font_b, font_color}}}.

    fill/font_color: ('elem', элемент) или ('color', QColor) или None.
    """
    styles: dict[str, dict] = {}
    try:
        with zipfile.ZipFile(path) as zf:
            names = sorted(
                n for n in zf.namelist()
                if n.startswith("ppt/theme/theme") and n.endswith(".xml")
            )
            if not names:
                return styles
            root = ET.fromstring(zf.read(names[0]))
    except Exception:  # noqa: BLE001
        return styles
    lst = None
    for elem in root.iter():
        if _local(elem.tag) == "tblStyleLst":
            lst = elem
            break
    if lst is None:
        return styles
    for tbl_style in lst:
        if _local(tbl_style.tag) != "tblStyle":
            continue
        guid = _norm_guid(tbl_style.get("styleId") or "")
        if not guid:
            continue
        regions: dict[str, dict] = {}
        for region_elem in tbl_style:
            rname = _local(region_elem.tag)
            if rname not in _TABLE_REGIONS:
                continue
            region: dict = {"fill": None, "font_b": None, "font_color": None}
            for child in region_elem:
                ctag = _local(child.tag)
                if ctag in ("cellFill", "fill"):
                    region["fill"] = ("elem", child)
                elif ctag == "font":
                    b_val = child.get("b")
                    if b_val is not None:
                        region["font_b"] = b_val in ("1", "true", "on")
                    sz_val = child.get("sz")
                    if sz_val:
                        try:
                            region["font_sz"] = int(sz_val) / 100.0
                        except (TypeError, ValueError):
                            pass
                    for sub in child:
                        if _local(sub.tag) == "solidFill":
                            color_elem = _color_child(sub)
                            if color_elem is not None:
                                region["font_color"] = ("elem", color_elem)
                elif ctag in ("solidFill", "gradFill", "noFill", "blipFill", "pattFill"):
                    region["fill"] = ("elem", region_elem)
            regions[rname] = region
        styles[guid] = {"regions": regions}
    return styles


def _default_medium2_regions(theme) -> dict:
    """Приближение Medium Style 2 Accent 1, когда в теме нет tblStyleLst."""
    from PySide6.QtGui import QColor

    accent = _scheme_color("accent1", theme) or _accent_cycle_color(0, theme)
    bg1 = _scheme_color("bg1", theme) or QColor(255, 255, 255)
    return {
        "tcStyle": {"fill": ("color", bg1), "font_b": None, "font_color": None},
        "firstRow": {
            "fill": ("color", _apply_lum(accent, mod=0.6)),
            "font_b": True,
            "font_color": ("color", QColor(255, 255, 255)),
        },
        "band1H": {"fill": ("color", _apply_lum(accent, mod=0.2, off=0.8)), "font_b": None, "font_color": None},
        "band2H": {"fill": ("color", bg1), "font_b": None, "font_color": None},
    }


def _region_fill(region, theme, cell_rect, scale):
    """(QBrush|None, QColor|None) заливки региона стиля таблицы."""
    from PySide6.QtGui import QBrush

    if not region:
        return None, None
    fill = region.get("fill")
    if not fill:
        return None, None
    kind, value = fill
    if kind == "color":
        return QBrush(value), value
    brush = _fill_brush(value, theme, cell_rect, scale)
    color = _solid_fill_color(value, theme)
    return brush, color


def _region_font_color(region, theme):
    if not region:
        return None
    font_color = region.get("font_color")
    if not font_color:
        return None
    kind, value = font_color
    if kind == "color":
        return value
    return _resolve_color_elem(value, theme)


# --- таблицы и картинки ---------------------------------------------------


def _draw_table(painter, shape, rect, scale, theme=None, table_styles=None) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QPen

    try:
        table = shape.table
        col_ws = [max(1.0, _pt(c.width) * scale) for c in table.columns]
        row_hs = [max(1.0, _pt(r.height) * scale) for r in table.rows]
        n_rows = len(table.rows)
        n_cols = len(table.columns)
    except Exception:  # noqa: BLE001
        return
    total_w = sum(col_ws) or 1.0
    col_ws = [w * rect.width() / total_w for w in col_ws]
    total_h = sum(row_hs) or 1.0
    row_hs = [h * rect.height() / total_h for h in row_hs]

    # Стиль таблицы из темы (tblPr: флаги и GUID стиля).
    regions: dict = {}
    flags = {"firstRow": False, "lastRow": False, "firstCol": False,
             "lastCol": False, "bandRow": False, "bandCol": False}
    try:
        tbl_pr = None
        for child in shape.table._tbl:
            if _local(child.tag) == "tblPr":
                tbl_pr = child
                break
        if tbl_pr is not None:
            for name in flags:
                flags[name] = tbl_pr.get(name) in ("1", "true", "on")
            style_id = ""
            for child in tbl_pr:
                if _local(child.tag) == "tableStyleId":
                    style_id = child.text or ""
                    break
            guid = _norm_guid(style_id)
            if table_styles and guid in table_styles:
                regions = table_styles[guid].get("regions") or {}
            elif guid == _DEFAULT_TABLE_GUID:
                regions = _default_medium2_regions(theme)
    except Exception:  # noqa: BLE001
        regions = {}

    def region_for(r: int, c: int) -> dict:
        region: dict = {}
        if "tcStyle" in regions:
            region = regions["tcStyle"]
        if flags["bandRow"]:
            band_idx = r - (1 if flags["firstRow"] else 0)
            band_name = "band1H" if band_idx % 2 == 0 else "band2H"
            if band_name in regions:
                region = regions[band_name]
        if flags["bandCol"]:
            band_name = "band1V" if c % 2 == 0 else "band2V"
            if band_name in regions:
                region = regions[band_name]
        if flags["firstCol"] and c == 0 and "firstCol" in regions:
            region = regions["firstCol"]
        if flags["lastCol"] and c == n_cols - 1 and "lastCol" in regions:
            region = regions["lastCol"]
        if flags["lastRow"] and r == n_rows - 1 and "lastRow" in regions:
            region = regions["lastRow"]
        if flags["firstRow"] and r == 0 and "firstRow" in regions:
            region = regions["firstRow"]
        return region

    border = QPen(QColor(160, 160, 160))
    border.setWidthF(max(0.5, scale * 0.5))

    # Объединённые ячейки (a:tc gridSpan/hMerge/vMerge): спаннутые части не
    # рисуем вовсе, а ячейку-источник растягиваем на всю область — иначе текст
    # сжимался в одну под-ячейку и внутри области оставались лишние границы.
    def cell_span(r: int, c: int):
        """(colspan, rowspan, is_spanned) для ячейки (r, c) или (1, 1, False)."""
        try:
            tc = table.cell(r, c)._tc
            grid_span = int(tc.get("gridSpan") or 1)
            h_merge = tc.get("hMerge") in ("1", "true")
            v_merge_raw = tc.get("vMerge")
        except Exception:  # noqa: BLE001
            return 1, 1, False
        if h_merge or v_merge_raw in ("1", "true"):
            return max(1, grid_span), 1, True
        # Источник вертикального объединения: vMerge="restart" ставят не все
        # генераторы (python-pptx опускает атрибут), поэтому просто считаем
        # подряд идущие под ячейкой vMerge-продолжения.
        rowspan = 1
        rr = r + 1
        while rr < n_rows:
            try:
                below = table.cell(rr, c)._tc.get("vMerge")
            except Exception:  # noqa: BLE001
                break
            if below in ("1", "true"):
                rowspan += 1
                rr += 1
            else:
                break
        return max(1, grid_span), rowspan, False

    col_x = [rect.x()]
    for col_w in col_ws:
        col_x.append(col_x[-1] + col_w)
    row_y = [rect.y()]
    for row_h in row_hs:
        row_y.append(row_y[-1] + row_h)

    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            colspan, rowspan, is_spanned = cell_span(r, c)
            if is_spanned:
                continue
            cell_rect = rect.__class__(
                col_x[c], row_y[r],
                col_x[min(c + colspan, n_cols)] - col_x[c],
                row_y[min(r + rowspan, n_rows)] - row_y[r],
            )
            tc_pr = None
            try:
                tc_pr = cell._tc.get_or_add_tcPr()
            except Exception:  # noqa: BLE001
                tc_pr = None
            brush = _fill_brush(tc_pr, theme, cell_rect, scale) if tc_pr is not None else None
            fill_color = _solid_fill_color(tc_pr, theme) if tc_pr is not None else None
            if brush is None:
                solid = _solid_color(getattr(cell, "fill", None), theme)
                brush = QBrush(solid) if solid is not None else None
                if fill_color is None:
                    fill_color = solid
            region = region_for(r, c)
            if brush is None and region:
                brush, region_color = _region_fill(region, theme, cell_rect, scale)
                if fill_color is None:
                    fill_color = region_color
            if brush is not None:
                painter.fillRect(cell_rect, brush)
            painter.setPen(border)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(cell_rect)
            default = _region_font_color(region, theme)
            if default is None:
                default = (_qcolor_from_rgb((255, 255, 255)) if _is_dark(fill_color)
                           else _qcolor_from_rgb((0, 0, 0)))
            # По умолчанию текст в ячейках PowerPoint центрирует по вертикали.
            cell_anchor = "MIDDLE"
            try:
                va = cell.vertical_anchor
                if va is not None:
                    cell_anchor = getattr(va, "name", "MIDDLE") or "MIDDLE"
            except Exception:  # noqa: BLE001
                cell_anchor = "MIDDLE"
            cell_levels = None
            if region and region.get("font_sz"):
                cell_levels = [{"sz_pt": region["font_sz"]}]
            try:
                _draw_text_frame(painter, cell.text_frame, cell_rect, scale, default, theme,
                                 style_levels=cell_levels,
                                 bold_default=region.get("font_b") if region else None,
                                 anchor_override=cell_anchor)
            except Exception:  # noqa: BLE001
                pass


def _draw_picture(painter, shape, rect) -> None:
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage

    blob = None
    try:
        blob = shape.image.blob
    except Exception:  # noqa: BLE001
        try:
            from pptx.oxml.ns import qn

            blip = shape.element.find(".//" + qn("a:blip"))
            rid = blip.get(qn("r:embed")) if blip is not None else None
            if rid:
                blob = shape.part.rels[rid].target_part.blob
        except Exception:  # noqa: BLE001
            blob = None
    if not blob:
        return
    try:
        image = QImage.fromData(blob)
        if image.isNull():
            return
        cl = ct = cr = cb = 0.0
        try:
            from pptx.oxml.ns import qn

            src_rect = shape.element.find(".//" + qn("a:srcRect"))
            if src_rect is not None:
                cl = int(src_rect.get("l") or 0) / 100000.0
                ct = int(src_rect.get("t") or 0) / 100000.0
                cr = int(src_rect.get("r") or 0) / 100000.0
                cb = int(src_rect.get("b") or 0) / 100000.0
            else:
                cl = float(shape.crop_left or 0.0)
                ct = float(shape.crop_top or 0.0)
                cr = float(shape.crop_right or 0.0)
                cb = float(shape.crop_bottom or 0.0)
        except Exception:  # noqa: BLE001
            pass
        src = QRectF(
            cl * image.width(),
            ct * image.height(),
            image.width() * max(0.01, 1.0 - cl - cr),
            image.height() * max(0.01, 1.0 - ct - cb),
        )
        painter.drawImage(rect, image, src)
    except Exception:  # noqa: BLE001
        return


# --- диаграммы ------------------------------------------------------------

_CHART_ACCENT_FALLBACK = ["4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5", "70AD47"]


def _accent_cycle_color(idx: int, theme):
    from PySide6.QtGui import QColor

    names = ["accent1", "accent2", "accent3", "accent4", "accent5", "accent6"]
    color = _scheme_color(names[idx % 6], theme)
    if color is not None:
        return color
    hexval = _CHART_ACCENT_FALLBACK[idx % 6]
    return QColor(int(hexval[0:2], 16), int(hexval[2:4], 16), int(hexval[4:6], 16))


def _ser_sp_pr(ser_elem):
    if ser_elem is None:
        return None
    for child in ser_elem:
        if _local(child.tag) == "spPr":
            return child
    return None


def _series_solid_color(ser_elem, theme, idx: int):
    sp_pr = _ser_sp_pr(ser_elem)
    color = _solid_fill_color(sp_pr, theme) if sp_pr is not None else None
    return color if color is not None else _accent_cycle_color(idx, theme)


def _point_colors(ser_elem, theme, count: int) -> list:
    """Цвета точек (c:dPt) или цикл акцентов по умолчанию."""
    pts: dict[int, object] = {}
    if ser_elem is not None:
        for child in ser_elem:
            if _local(child.tag) != "dPt":
                continue
            pidx = None
            psp = None
            for sub in child:
                stag = _local(sub.tag)
                if stag == "idx":
                    try:
                        pidx = int(sub.get("val") or -1)
                    except (TypeError, ValueError):
                        pidx = None
                elif stag == "spPr":
                    psp = sub
            if pidx is not None and pidx >= 0:
                pts[pidx] = _solid_fill_color(psp, theme)
    return [pts.get(i) or _accent_cycle_color(i, theme) for i in range(count)]


def _nice_max(value: float) -> float:
    import math

    if value <= 0:
        return 1.0
    exp = math.floor(math.log10(value))
    frac = value / (10 ** exp)
    for nice in (1, 2, 2.5, 5, 10):
        if frac <= nice:
            return nice * (10 ** exp)
    return 10 * (10 ** exp)


def _fmt_num(value) -> str:
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return str(value)
    if fv == int(fv) and abs(fv) < 1e15:
        return f"{int(fv):,}"
    return f"{fv:.2f}".rstrip("0").rstrip(".")


def _draw_chart(painter, shape, rect, scale, ctx=None) -> None:
    """Диаграмма python-pptx: столбцы/бары/линии/области/круг/кольцо/точки."""
    import math

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainterPath, QPen

    theme = (ctx or {}).get("theme")
    try:
        chart = shape.chart
        chart_type = str(chart.chart_type.name).upper()
    except Exception:  # noqa: BLE001
        return
    series: list[dict] = []
    categories: list[str] = []
    has_data_labels = False
    try:
        for plot in chart.plots:
            try:
                if not categories:
                    categories = [str(c) for c in plot.categories]
            except Exception:  # noqa: BLE001
                pass
            try:
                has_data_labels = has_data_labels or bool(plot.has_data_labels)
            except Exception:  # noqa: BLE001
                pass
            for ser in plot.series:
                values: list[float] = []
                for v in (ser.values or ()):
                    try:
                        values.append(float(v))
                    except (TypeError, ValueError):
                        values.append(0.0)
                xvalues = None
                try:
                    xv = ser.xvalues
                    if xv is not None:
                        xvalues = [float(x) for x in xv]
                except Exception:  # noqa: BLE001
                    xvalues = None
                try:
                    sname = str(ser.name or "")
                except Exception:  # noqa: BLE001
                    sname = ""
                series.append({
                    "name": sname,
                    "values": values,
                    "xvalues": xvalues,
                    "elem": getattr(ser, "_ser", None),
                })
    except Exception:  # noqa: BLE001
        return
    if not series:
        return

    is_pie = chart_type.startswith("PIE") or chart_type.startswith("DOUGHNUT")
    is_doughnut = chart_type.startswith("DOUGHNUT")
    is_scatter = "SCATTER" in chart_type
    is_bar = chart_type.startswith("BAR_")
    is_line = chart_type.startswith("LINE")
    is_area = chart_type.startswith("AREA")
    is_stacked = "STACKED" in chart_type and not is_pie and not is_scatter
    is_pct = "100" in chart_type

    ncat = max([len(categories)] + [len(s["values"]) for s in series] or [0])
    if is_pct and ncat:
        for ci in range(ncat):
            total = sum(abs(s["values"][ci]) if ci < len(s["values"]) else 0.0 for s in series) or 1.0
            for s in series:
                if ci < len(s["values"]):
                    s["values"][ci] = s["values"][ci] / total * 100.0
    # Stacked для столбцов/баров накапливается при отрисовке ниже,
    # для линий/областей — там же по ходу отрисовки серий.

    bg_color = _scheme_color("bg1", theme) or QColor(255, 255, 255)
    tx_color = _scheme_color("tx1", theme) or QColor(0, 0, 0)
    painter.fillRect(rect, QBrush(bg_color))
    border_pen = QPen(QColor(200, 200, 200))
    border_pen.setWidthF(max(0.5, 0.75 * scale))
    painter.setPen(border_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(rect)

    chart_font_name = _resolve_font_name("Calibri", (ctx or {}).get("theme_fonts")) or "Calibri"

    def make_font(pt_size: float, bold: bool = False) -> QFont:
        font = QFont(chart_font_name)
        font.setPixelSize(max(6, int(round(pt_size * scale))))
        font.setBold(bold)
        return font

    def draw_centered(text: str, cx: float, cy: float, pt_size: float, bold: bool = False) -> None:
        font = make_font(pt_size, bold)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        w = metrics.horizontalAdvance(text)
        h = metrics.height()
        painter.setPen(tx_color)
        painter.drawText(int(cx - w / 2), int(cy - h / 2), text)

    # Заголовок диаграммы.
    top_used = 10 * scale
    try:
        if chart.has_title:
            title_text = (chart.chart_title.text_frame.text or "").strip()
            if title_text:
                draw_centered(title_text, rect.center().x(), rect.top() + 16 * scale, 13, bold=True)
                top_used = 26 * scale
    except Exception:  # noqa: BLE001
        pass

    has_legend = False
    try:
        has_legend = bool(chart.has_legend)
    except Exception:  # noqa: BLE001
        has_legend = False
    bottom_used = 12 * scale + (20 * scale if has_legend else 0)

    def draw_legend(entries) -> None:
        if not entries:
            return
        font = make_font(9.5)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        swatch = 10 * scale
        gap = 14 * scale
        widths = [swatch + 4 * scale + metrics.horizontalAdvance(label) for _c, label in entries]
        total_w = sum(widths) + gap * (len(entries) - 1)
        x = rect.center().x() - total_w / 2
        cy = rect.bottom() - 11 * scale
        is_line_like = is_line or is_area or is_scatter
        for (color, label), w in zip(entries, widths):
            if is_line_like:
                pen = QPen(color)
                pen.setWidthF(max(1.0, 2 * scale))
                painter.setPen(pen)
                painter.drawLine(int(x), int(cy), int(x + swatch), int(cy))
            else:
                painter.setPen(QColor(120, 120, 120))
                painter.setBrush(QBrush(color))
                painter.drawRect(int(x), int(cy - swatch / 2), int(swatch), int(swatch))
            painter.setPen(tx_color)
            painter.drawText(int(x + swatch + 4 * scale), int(cy + metrics.ascent() / 2), label)
            x += w + gap

    if is_pie:
        first = series[0]
        values = first["values"]
        total = sum(abs(v) for v in values)
        plot_rect = rect.adjusted(10 * scale, top_used, -10 * scale, -bottom_used)
        cx, cy = plot_rect.center().x(), plot_rect.center().y()
        radius = min(plot_rect.width(), plot_rect.height()) / 2 * 0.94
        if total <= 0 or radius <= 0:
            return
        colors = _point_colors(first["elem"], theme, len(values))
        # Индивидуальная заливка ряда перекрывает цикл акцентов, если задана.
        ser_color = _series_solid_color(first["elem"], theme, 0)
        ser_sp_pr = _ser_sp_pr(first["elem"])
        has_dpt = first["elem"] is not None and any(
            _local(c.tag) == "dPt" for c in first["elem"])
        if ser_sp_pr is not None and _solid_fill_color(ser_sp_pr, theme) is not None and not has_dpt:
            colors = [ser_color] * len(values)
        inner_r = radius * 0.52 if is_doughnut else 0.0
        exploded = radius * 0.05 if "EXPLODED" in chart_type else 0.0
        angle = -math.pi / 2  # старт сверху, дальше по часовой (y вниз)
        slices = []
        for i, v in enumerate(values):
            sweep = abs(v) / total * 2 * math.pi
            slices.append((angle, sweep, i))
            angle += sweep

        def arc_path(a0, a1, ccx, ccy) -> QPainterPath:
            path = QPainterPath()
            steps = max(2, int(abs(a1 - a0) / math.radians(2)) + 1)
            path.moveTo(ccx, ccy)
            for k in range(steps + 1):
                a = a0 + (a1 - a0) * k / steps
                path.lineTo(ccx + radius * math.cos(a), ccy + radius * math.sin(a))
            path.closeSubpath()
            if inner_r > 0:
                hole = QPainterPath()
                for k in range(steps + 1):
                    a = a1 - (a1 - a0) * k / steps
                    xh, yh = ccx + inner_r * math.cos(a), ccy + inner_r * math.sin(a)
                    if k == 0:
                        hole.moveTo(xh, yh)
                    else:
                        hole.lineTo(xh, yh)
                hole.closeSubpath()
                path = path.subtracted(hole)
            return path

        for a0, sweep, i in slices:
            mid = a0 + sweep / 2
            offx = exploded * math.cos(mid)
            offy = exploded * math.sin(mid)
            painter.setPen(QColor(255, 255, 255))
            painter.setBrush(QBrush(colors[i]))
            painter.fillPath(arc_path(a0, a0 + sweep, cx + offx, cy + offy), QBrush(colors[i]))
            painter.strokePath(arc_path(a0, a0 + sweep, cx + offx, cy + offy),
                               QPen(QBrush(QColor(255, 255, 255)), max(0.75, 1 * scale)))
            if has_data_labels:
                label = values[i]
                text = _fmt_num(label)
                lx = cx + (radius + 12 * scale) * math.cos(mid)
                ly = cy + (radius + 12 * scale) * math.sin(mid)
                draw_centered(text, lx, ly, 10)
        if has_legend:
            labels = categories if categories else [s["name"] for s in series]
            draw_legend([(colors[i], labels[i] if i < len(labels) else f"Ряд {i + 1}")
                         for i in range(len(values))])
        return

    # Декартовы диаграммы.
    left_m = (58 if not is_bar else 78) * scale
    plot_rect = rect.adjusted(left_m, top_used, -12 * scale, -bottom_used)
    if plot_rect.width() < 20 or plot_rect.height() < 20:
        return

    vmin_data = 0.0
    vmax_data = 0.0
    xmin_data = None
    xmax_data = None
    all_vals = [v for s in series for v in s["values"]]
    if all_vals:
        vmax_data = max(all_vals)
        vmin_data = min(0.0, min(all_vals))
    if is_scatter:
        xs = [x for s in series if s["xvalues"] for x in s["xvalues"]]
        if xs:
            xmin_data, xmax_data = min(xs), max(xs)
    try:
        vmax_axis = chart.value_axis.maximum_scale
        if vmax_axis is not None:
            vmax_data = float(vmax_axis)
        vmin_axis = chart.value_axis.minimum_scale
        if vmin_axis is not None:
            vmin_data = float(vmin_axis)
    except Exception:  # noqa: BLE001
        pass
    if is_pct:
        vmax_data = max(vmax_data, 100.0)
        vmin_data = min(vmin_data, 0.0)
    vmax = _nice_max(vmax_data) if vmax_data > 0 else 1.0
    vmin = -_nice_max(-vmin_data) if vmin_data < 0 else 0.0
    if vmax_data and vmax_data == _nice_max(vmax_data):
        vmax = float(vmax_data)
    if vmin_data and vmin_data == -_nice_max(-vmin_data):
        vmin = float(vmin_data)

    grid_pen = QPen(QColor(217, 217, 217))
    grid_pen.setWidthF(max(0.5, 0.75 * scale))
    axis_pen = QPen(QColor(160, 160, 160))
    axis_pen.setWidthF(max(0.5, 1 * scale))
    tick_font = make_font(9)
    tick_metrics = QFontMetrics(tick_font)
    n_ticks = 5

    def value_pos(v: float) -> float:
        span = (vmax - vmin) or 1.0
        frac = (v - vmin) / span
        if is_bar:
            return plot_rect.left() + frac * plot_rect.width()
        return plot_rect.bottom() - frac * plot_rect.height()

    for ti in range(n_ticks + 1):
        tv = vmin + (vmax - vmin) * ti / n_ticks
        pos = value_pos(tv)
        painter.setPen(grid_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if is_bar:
            painter.drawLine(int(pos), int(plot_rect.top()), int(pos), int(plot_rect.bottom()))
            text = _fmt_num(tv)
            tw = tick_metrics.horizontalAdvance(text)
            painter.setPen(tx_color)
            painter.setFont(tick_font)
            painter.drawText(int(pos - tw / 2), int(plot_rect.bottom() + 14 * scale), text)
        else:
            painter.drawLine(int(plot_rect.left()), int(pos), int(plot_rect.right()), int(pos))
            text = _fmt_num(tv)
            tw = tick_metrics.horizontalAdvance(text)
            painter.setPen(tx_color)
            painter.setFont(tick_font)
            painter.drawText(int(plot_rect.left() - tw - 5 * scale), int(pos + tick_metrics.ascent() / 2), text)

    zero_pos = value_pos(0.0)
    painter.setPen(axis_pen)
    if is_bar:
        painter.drawLine(int(zero_pos), int(plot_rect.top()), int(zero_pos), int(plot_rect.bottom()))
    else:
        painter.drawLine(int(plot_rect.left()), int(zero_pos), int(plot_rect.right()), int(zero_pos))

    series_colors = [_series_solid_color(s["elem"], theme, i) for i, s in enumerate(series)]
    label_font = make_font(9.5)
    label_metrics = QFontMetrics(label_font)

    def cat_label(ci: int, cx: float, cy: float, max_w: float, horizontal: bool = True) -> None:
        if ci >= len(categories):
            return
        text = categories[ci]
        if horizontal:
            text = label_metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(max_w))
            tw = label_metrics.horizontalAdvance(text)
            painter.setPen(tx_color)
            painter.setFont(label_font)
            painter.drawText(int(cx - tw / 2), int(cy + label_metrics.ascent() / 2), text)
        else:
            tw = label_metrics.horizontalAdvance(text)
            painter.setPen(tx_color)
            painter.setFont(label_font)
            painter.drawText(int(cx - tw - 5 * scale), int(cy + label_metrics.ascent() / 2), text)

    if is_scatter:
        if xmin_data is None:
            xmin_data, xmax_data = 0.0, 1.0
        if xmax_data == xmin_data:
            xmax_data = xmin_data + 1.0
        for si, s in enumerate(series):
            color = series_colors[si]
            painter.setBrush(QBrush(color))
            painter.setPen(QColor(255, 255, 255))
            xs = s["xvalues"] or []
            for xi, yi in zip(xs, s["values"]):
                px = plot_rect.left() + (xi / xmax_data if xmax_data else 0) * plot_rect.width()
                py = value_pos(yi)
                r = 4 * scale
                painter.drawEllipse(int(px - r), int(py - r), int(2 * r), int(2 * r))
    elif is_bar:
        n = max(ncat, 1)
        group_h = plot_rect.height() / n
        bar_h = group_h * 0.72 / max(len(series), 1)
        step = 1
        if n > 10:
            step = math.ceil(n / 10)
        for ci in range(n):
            # первая категория — внизу (как в Office)
            gy_top = plot_rect.bottom() - group_h * (ci + 1) + group_h * 0.14
            if ci % step == 0:
                cat_label(ci, plot_rect.left(), gy_top + group_h * 0.36, 0, horizontal=False)
            cumulative = 0.0
            for si, s in enumerate(series):
                v = s["values"][ci] if ci < len(s["values"]) else 0.0
                y = gy_top + si * bar_h
                x0 = value_pos(cumulative if is_stacked else 0.0)
                x1 = value_pos(cumulative + v if is_stacked else v)
                painter.setPen(QColor(255, 255, 255))
                painter.setBrush(QBrush(series_colors[si]))
                painter.drawRect(int(min(x0, x1)), int(y), int(max(1.0, abs(x1 - x0))), int(max(1.0, bar_h * 0.86)))
                if is_stacked:
                    cumulative += v
                if has_data_labels:
                    draw_centered(_fmt_num(v), (x0 + x1) / 2, y + bar_h * 0.43, 9)
    elif is_line or is_area:
        n = max(ncat, 1)
        if n == 1:
            xs = [plot_rect.center().x()]
        else:
            step_x = plot_rect.width() / (n - 1)
            xs = [plot_rect.left() + i * step_x for i in range(n)]
        # Значения для отрисовки: при stacked — с накоплением начиная с первой серии.
        display: list[list[float]] = []
        bases = [0.0] * n
        for s in series:
            vals = []
            for ci in range(n):
                v = s["values"][ci] if ci < len(s["values"]) else 0.0
                if is_stacked:
                    vals.append(bases[ci] + v)
                    bases[ci] += v
                else:
                    vals.append(v)
            display.append(vals)
        if is_area:
            order = range(len(series)) if is_stacked else range(len(series) - 1, -1, -1)
            for si in order:
                vals = display[si]
                path = QPainterPath()
                base_y = value_pos(0.0)
                path.moveTo(xs[0], base_y)
                for ci, v in enumerate(vals):
                    path.lineTo(xs[ci], value_pos(v))
                path.lineTo(xs[-1], base_y)
                path.closeSubpath()
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(series_colors[si]))
                painter.fillPath(path, QBrush(series_colors[si]))
        for si, s in enumerate(series):
            points = [(xs[ci], value_pos(v)) for ci, v in enumerate(display[si])]
            if len(points) < 2:
                continue
            pen = QPen(series_colors[si])
            pen.setWidthF(max(1.0, 2.25 * scale))
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            path.moveTo(*points[0])
            for pt in points[1:]:
                path.lineTo(*pt)
            painter.strokePath(path, pen)
            painter.setBrush(QBrush(series_colors[si]))
            painter.setPen(QColor(255, 255, 255))
            r = 3.25 * scale
            for px, py in points:
                painter.drawEllipse(int(px - r), int(py - r), int(2 * r), int(2 * r))
            if has_data_labels:
                for (px, py), v in zip(points, s["values"][:n]):
                    draw_centered(_fmt_num(v), px, py - 10 * scale, 9)
        step = 1
        if n > 10:
            step = math.ceil(n / 10)
        group_w = plot_rect.width() / max(n, 1)
        for ci in range(ncat):
            if ci % step == 0 and ci < len(xs):
                cat_label(ci, xs[ci], plot_rect.bottom() + 12 * scale, group_w * 0.95)
    else:  # столбцы (вертикальные)
        n = max(ncat, 1)
        group_w = plot_rect.width() / n
        bar_w = group_w * 0.78 / max(len(series), 1)
        step = 1
        if n > 10:
            step = math.ceil(n / 10)
        for ci in range(n):
            gx = plot_rect.left() + group_w * ci + (group_w - bar_w * len(series)) / 2
            cumulative = 0.0
            for si, s in enumerate(series):
                v = s["values"][ci] if ci < len(s["values"]) else 0.0
                y_bottom = value_pos(cumulative if is_stacked else 0.0)
                y_top = value_pos(cumulative + v if is_stacked else v)
                x = gx + si * bar_w
                painter.setPen(QColor(255, 255, 255))
                painter.setBrush(QBrush(series_colors[si]))
                painter.drawRect(int(x), int(min(y_top, y_bottom)),
                                 int(max(1.0, bar_w * 0.86)), int(max(1.0, abs(y_bottom - y_top))))
                if is_stacked:
                    cumulative += v
                if has_data_labels:
                    draw_centered(_fmt_num(v), x + bar_w * 0.43, min(y_top, y_bottom) - 7 * scale, 9)
            if ci % step == 0:
                cat_label(ci, plot_rect.left() + group_w * (ci + 0.5),
                          plot_rect.bottom() + 12 * scale, group_w * 0.95)

    if has_legend:
        draw_legend([(series_colors[i], s["name"] or f"Ряд {i + 1}") for i, s in enumerate(series)])


def _draw_connector(painter, shape, scale, theme=None) -> bool:
    try:
        x1, y1 = _pt(shape.begin_x) * scale, _pt(shape.begin_y) * scale
        x2, y2 = _pt(shape.end_x) * scale, _pt(shape.end_y) * scale
    except Exception:  # noqa: BLE001
        return False
    painter.setPen(_pen_for(shape, scale, theme))
    painter.drawLine(x1, y1, x2, y2)
    return True


def _shape_effects(sp_pr, theme) -> dict:
    """Тень (outerShdw) и свечение (glow) из a:effectLst в spPr.

    Тень: (dx_pt, dy_pt, blur_pt, QColor); свечение: (rad_pt, QColor).
    Размытие тени при отрисовке имитируется несколькими проходами.
    """
    import math

    from PySide6.QtGui import QColor

    result: dict = {"shadow": None, "glow": None}
    if sp_pr is None:
        return result
    try:
        from pptx.oxml.ns import qn

        effect_lst = sp_pr.find(qn("a:effectLst"))
    except Exception:  # noqa: BLE001
        return result
    if effect_lst is None:
        return result
    for child in effect_lst:
        tag = _local(child.tag)
        try:
            if tag == "outerShdw":
                dist = int(child.get("dist") or 0) / EMU_PER_PT
                direction = int(child.get("dir") or 5400000) / 60000.0
                blur = int(child.get("blurRad") or 0) / EMU_PER_PT
                color = _resolve_color_elem(_color_child(child), theme)
                if color is None:
                    color = QColor(0, 0, 0, 110)
                elif color.alpha() >= 255:
                    color.setAlpha(110)
                rad = math.radians(direction)
                result["shadow"] = (dist * math.cos(rad), dist * math.sin(rad), blur, color)
            elif tag == "glow":
                rad_pt = int(child.get("rad") or 0) / EMU_PER_PT
                color = _resolve_color_elem(_color_child(child), theme)
                if color is not None and rad_pt > 0:
                    result["glow"] = (rad_pt, color)
        except (TypeError, ValueError):
            continue
    return result


def _placeholder_idx(shape) -> int | None:
    try:
        if not shape.is_placeholder:
            return None
        return int(shape.placeholder_format.idx)
    except Exception:  # noqa: BLE001
        return None


def _is_picture_shape(shape) -> bool:
    """Картинка: <p:pic> (в т.ч. плейсхолдер) или graphicFrame с картинкой."""
    try:
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        tag = shape.element.tag.rsplit("}", 1)[-1]
    except Exception:  # noqa: BLE001
        return False
    if tag == "pic":
        return True
    if tag == "graphicFrame":
        try:
            return "2006/picture" in shape.element.xml
        except Exception:  # noqa: BLE001
            return False
    return False


def _diagram_texts_from_xml(data: bytes) -> list[str]:
    """Тексты узлов SmartArt из части diagramData (по порядку узлов)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(data)
    except Exception:  # noqa: BLE001
        return []
    texts: list[str] = []
    for pt in root.iter():
        if _local(pt.tag) != "pt":
            continue
        t_elem = None
        for child in pt:
            if _local(child.tag) == "t":
                t_elem = child
                break
        if t_elem is None:
            continue
        paras: list[str] = []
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
            texts.append(text)
    return texts


def _smartart_texts(shape) -> list[str]:
    try:
        rels = shape.part.rels
    except Exception:  # noqa: BLE001
        return []
    for rel in rels.values():
        if "diagramData" in (rel.reltype or ""):
            try:
                return _diagram_texts_from_xml(rel.target_part.blob)
            except Exception:  # noqa: BLE001
                return []
    return []


def _is_diagram_shape(shape) -> bool:
    try:
        if shape.element.tag.rsplit("}", 1)[-1] != "graphicFrame":
            return False
    except Exception:  # noqa: BLE001
        return False
    return bool(_smartart_texts(shape))


def _draw_smartart_fallback(painter, shape, rect, scale, ctx=None) -> None:
    """SmartArt: полная отрисовка недоступна — показываем тексты узлов списком."""
    import html as _html

    from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPen, QTextDocument

    texts = _smartart_texts(shape)
    if not texts:
        return
    theme = (ctx or {}).get("theme")
    text_color = _scheme_color("tx1", theme)
    if text_color is None or text_color.lightness() > 200:
        text_color = QColor(26, 26, 26)
    font_name = _resolve_font_name("Calibri", (ctx or {}).get("theme_fonts")) or "Calibri"
    inner_w = rect.width() * 0.92

    def build_doc(size_pt: float):
        size_px = max(8.0, size_pt * scale)
        doc = QTextDocument()
        font = QFont(font_name)
        font.setPixelSize(int(size_px))
        doc.setDefaultFont(font)
        doc.setDefaultStyleSheet("p { margin: 0; }")
        color_hex = f"#{text_color.name()[1:]}"
        paras = []
        for text in texts:
            body = "<br/>".join(_html.escape(part) for part in text.split("\n"))
            paras.append(
                f'<p style="text-align:center;color:{color_hex};'
                f'font-size:{size_px:.1f}px;margin-bottom:{0.35 * size_px:.1f}px;">'
                f"• {body}</p>"
            )
        doc.setHtml("".join(paras))
        doc.setTextWidth(inner_w)
        return doc

    doc = None
    for size_pt in (20.0, 16.0, 13.0, 11.0, 9.0, 7.5):
        doc = build_doc(size_pt)
        if doc.size().height() <= rect.height() * 0.92:
            break
    if doc is None:
        return
    # Подложка: без неё список теряется на пёстром фоне слайда.
    plate = QPainterPath()
    plate.addRoundedRect(rect.adjusted(2, 2, -2, -2), 12 * scale, 12 * scale)
    painter.fillPath(plate, QBrush(QColor(255, 255, 255, 242)))
    painter.strokePath(plate, QPen(QColor(160, 160, 160), max(1.0, 1.2 * scale)))
    painter.save()
    painter.setClipRect(rect)
    x = rect.x() + (rect.width() - inner_w) / 2
    y = rect.y() + max(0.0, (rect.height() - doc.size().height()) / 2)
    painter.translate(x, y)
    doc.drawContents(painter)
    painter.restore()


def _draw_shape(painter, shape, scale, ctx=None) -> None:
    """Поворот фигуры (rotation в градусах) вокруг её центра + делегирование."""
    rot = 0.0
    try:
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        if shape.shape_type != MSO_SHAPE_TYPE.LINE:
            rot = float(shape.rotation or 0.0) % 360.0
    except Exception:  # noqa: BLE001
        rot = 0.0
    if not rot:
        _draw_shape_unrotated(painter, shape, scale, ctx)
        return
    from PySide6.QtCore import QRectF

    try:
        rect = QRectF(
            _pt(shape.left) * scale,
            _pt(shape.top) * scale,
            _pt(shape.width) * scale,
            _pt(shape.height) * scale,
        )
    except Exception:  # noqa: BLE001
        _draw_shape_unrotated(painter, shape, scale, ctx)
        return
    painter.save()
    try:
        center = rect.center()
        painter.translate(center.x(), center.y())
        painter.rotate(rot)
        painter.translate(-center.x(), -center.y())
        _draw_shape_unrotated(painter, shape, scale, ctx)
    finally:
        painter.restore()


def _draw_shape_unrotated(painter, shape, scale, ctx=None) -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QPen, QTransform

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
        _draw_table(painter, shape, rect, scale, theme, (ctx or {}).get("table_styles"))
        return
    if _is_picture_shape(shape):
        _draw_picture(painter, shape, rect)
        return
    if getattr(shape, "has_chart", False):
        _draw_chart(painter, shape, rect, scale, ctx)
        return
    if _is_diagram_shape(shape):
        _draw_smartart_fallback(painter, shape, rect, scale, ctx)
        return

    path = _shape_path(shape, rect)
    sp_pr = None
    part = None
    try:
        sp_pr = shape.element.spPr
        part = shape.part
    except Exception:  # noqa: BLE001
        pass
    # Свечение и тень — под заливкой фигуры.
    effects = _shape_effects(sp_pr, theme)
    glow = effects.get("glow")
    if glow is not None:
        rad_pt, glow_color = glow
        soft = QColor(glow_color)
        soft.setAlphaF(min(1.0, soft.alphaF() * 0.55))
        glow_pen = QPen(QBrush(soft), max(1.0, rad_pt * 2 * scale))
        painter.strokePath(path, glow_pen)
    shadow = effects.get("shadow")
    if shadow is not None:
        dx_pt, dy_pt, blur_pt, shadow_color = shadow
        # Мягкий радиент тени: 10 полупрозрачных проходов со сдвигом и
        # растущей непрозрачностью ближе к фигуре (имитация blurRad).
        steps = 10
        for step in range(steps):
            frac = (step + 1) / steps
            soft = QColor(shadow_color)
            soft.setAlphaF(max(0.0, min(1.0, shadow_color.alphaF() * (0.10 + 0.22 * frac))))
            painter.fillPath(
                path.translated(dx_pt * scale * frac, dy_pt * scale * frac), QBrush(soft))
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
        _draw_text_frame(
            painter, text_frame, rect, scale, default, theme,
            style_levels=_shape_style_levels(shape, ctx),
            theme_fonts=(ctx or {}).get("theme_fonts"),
            overflow_visible=True,
        )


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


def render_pptx_slides(path: Path, output_dir: Path, target_width: int = 5120) -> list[Path] | None:
    """Рендерит слайды PPTX в PNG в output_dir. None при неудаче/нет библиотек.

    target_width по умолчанию 5120: с запасом под 4K-доски и телевизоры —
    рендер мельче экрана при показе растягивается с мылом, а небольшой
    запас даёт резкую картинку и при даунскейле в окне.
    """
    try:
        from pptx import Presentation
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QImage, QPainter
    except Exception:  # noqa: BLE001
        return None
    _register_bundled_fonts()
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
    theme_fonts = _theme_fonts(path)
    table_styles = _theme_table_styles(path)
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
        ctx = {
            "theme": theme,
            "ph_texts": _inherited_placeholder_texts(layout, master),
            "theme_fonts": theme_fonts,
            "tx_styles": _master_tx_styles(master),
            "layout_lst": _layout_level_styles(layout),
            "table_styles": table_styles,
        }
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
