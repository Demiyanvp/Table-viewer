"""Smoke-тесты TableViewer.

Запуск без pytest:
    PYTHONPATH=src python -m unittest discover -s tests -v

Тесты не требуют дисплея (Qt работает в offscreen-режиме) и не требуют
LibreOffice: офисные форматы проверяются и через встроенные парсеры,
а полный путь load_document также работает при отсутствии LibreOffice
(срабатывает запасной разбор).
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
import zipfile  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import tableviewer  # noqa: E402
from tableviewer import fallback  # noqa: E402
from tableviewer.__main__ import parse_cli  # noqa: E402
from tableviewer.cache import CacheManager  # noqa: E402
from tableviewer.documents import load_document  # noqa: E402
from tableviewer.office import find_soffice  # noqa: E402
from tableviewer.settings import SettingsStore  # noqa: E402

_APP = None


def _ensure_app():
    """Полноценный QApplication (нужен для QWidget)."""
    global _APP
    if _APP is not None:
        from PySide6.QtWidgets import QApplication

        if isinstance(_APP, QApplication):
            return _APP
        raise unittest.SkipTest("QGuiApplication уже создан в этом процессе; QApplication создать нельзя")
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # например, в минимальном Linux-контейнере нет libGL
        raise unittest.SkipTest(f"QtWidgets недоступен в этом окружении: {exc}") from exc
    _APP = QApplication.instance() or QApplication([])
    return _APP


def _ensure_gui_app():
    """Приложение для QImage. Предпочитаем QApplication, чтобы позже шла GUI-проверка."""
    global _APP
    if _APP is not None:
        return _APP
    try:
        from PySide6.QtWidgets import QApplication

        _APP = QApplication([])
        return _APP
    except ImportError:
        pass
    try:
        from PySide6.QtGui import QGuiApplication
    except ImportError as exc:
        raise unittest.SkipTest(f"QtGui недоступен в этом окружении: {exc}") from exc
    _APP = QGuiApplication([])
    return _APP


def _png_bytes(rgb=(200, 40, 40)) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (32, 24), rgb).save(buf, format="PNG")
    return buf.getvalue()


class VersionCliTests(unittest.TestCase):
    def test_version_is_1_0_10(self):
        self.assertEqual(tableviewer.__version__, "1.0.10")

    def test_parse_cli(self):
        self.assertEqual(parse_cli(["--help"]), ("help", []))
        self.assertEqual(parse_cli(["-v"]), ("version", []))
        self.assertEqual(parse_cli(["--self-check"]), ("self-check", []))
        kind, files = parse_cli(["doc.pdf", "--unknown", "second.txt", "--", "-weird.pdf"])
        self.assertEqual(kind, "run")
        self.assertEqual(files, ["doc.pdf", "second.txt", "-weird.pdf"])

    def test_cli_subprocess_version_and_help(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        for args, needle in ((["--version"], "1.0.10"), (["--help"], "Использование")):
            proc = subprocess.run(
                [sys.executable, "-m", "tableviewer", *args],
                cwd=ROOT, env=env, capture_output=True, timeout=60,
            )
            # Не text=True: на Windows локаль cp1252 исказила бы UTF-8 вывод.
            stdout = proc.stdout.decode("utf-8", errors="replace")
            stderr = proc.stderr.decode("utf-8", errors="replace")
            self.assertEqual(proc.returncode, 0, stderr)
            self.assertIn(needle, stdout)

    def test_no_print_api_in_sources(self):
        forbidden = ("QPrinter", "QtPrintSupport", "printToPdf", "QPrintDialog", "Ctrl+P")
        for path in (SRC / "tableviewer").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, f"{token} найден в {path.name}")


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.cache = CacheManager()

    def tearDown(self):
        self.cache.cleanup_session()
        self._tmp.cleanup()

    def write(self, name: str, data) -> Path:
        path = self.dir / name
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_bytes(data)
        return path

    def all_text(self, doc) -> str:
        return "\n".join(doc.page_text(i) for i in range(doc.page_count))


class TextLoaderTests(TempDirTestCase):
    def test_txt(self):
        path = self.write("note.txt", "Привет из TXT\nВторая строка\n")
        doc = load_document(path, self.cache)
        self.assertGreaterEqual(doc.page_count, 1)
        self.assertIn("Привет из TXT", self.all_text(doc))

    def test_csv_cp1251_semicolon(self):
        raw = "Имя;Город\r\nИван;Краснодар\r\n".encode("cp1251")
        path = self.write("data.csv", raw)
        doc = load_document(path, self.cache)
        self.assertIn("Иван", self.all_text(doc))
        self.assertIn("Краснодар", self.all_text(doc))

    def test_markdown(self):
        path = self.write("readme.md", "# Заголовок\n\nОбычный **текст**.\n")
        doc = load_document(path, self.cache)
        self.assertEqual(doc.pages[0].kind, "html")
        self.assertIn("Заголовок", self.all_text(doc))

    def test_rtf(self):
        rtf = "{\\rtf1\\ansi\\ansicpg1251 {\\fonttbl {\\f0 Arial;}}\\f0\\fs24 \u041f\u0440\u0438\u0432\u0435\u0442 RTF\\par \u0412\u0442\u043e\u0440\u0430\u044f \u0441\u0442\u0440\u043e\u043a\u0430\\par}"
        path = self.write("doc.rtf", rtf.encode("cp1251"))
        doc = load_document(path, self.cache)
        self.assertIn("Привет RTF", self.all_text(doc))
        self.assertIn("Вторая строка", self.all_text(doc))


class OfficeFallbackTests(TempDirTestCase):
    def _make_docx_zip(self) -> Path:
        xml = (
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Privet DOCX smoke</w:t></w:r>"
            "<w:r><w:t> vtoraya chast</w:t></w:r></w:p></w:body></w:document>"
        )
        path = self.dir / "sample.docx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("word/document.xml", xml)
        return path

    def _make_odt_zip(self) -> Path:
        xml = (
            '<?xml version="1.0"?><office:document-content '
            'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "<office:body><office:text><text:p>Privet ODT smoke</text:p>"
            "</office:text></office:body></office:document-content>"
        )
        path = self.dir / "sample.odt"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("content.xml", xml)
        return path

    def test_docx_fallback(self):
        pages = fallback.docx_pages(self._make_docx_zip())
        self.assertTrue(pages)
        self.assertIn("Privet DOCX smoke", "\n".join(t for _l, t in pages))

    def test_odt_fallback(self):
        pages = fallback.odt_pages(self._make_odt_zip())
        self.assertTrue(pages)
        self.assertIn("Privet ODT smoke", "\n".join(t for _l, t in pages))

    def test_pptx_fallback(self):
        try:
            from pptx import Presentation
            from pptx.util import Inches
        except ImportError:
            self.skipTest("python-pptx не установлен")
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
        box.text_frame.text = "Privet PPTX smoke"
        path = self.dir / "sample.pptx"
        prs.save(str(path))
        pages = fallback.pptx_pages(path)
        self.assertTrue(pages)
        self.assertIn("Privet PPTX smoke", "\n".join(t for _l, t in pages))

    def test_xlsx_fallback(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl не установлен")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        ws["A1"] = "Privet XLSX"
        ws["B1"] = 42
        path = self.dir / "sample.xlsx"
        wb.save(str(path))
        pages = fallback.xlsx_pages(path)
        self.assertTrue(pages)
        self.assertIn("Privet XLSX", "\n".join(t for _l, t in pages))

    def test_docx_styled_pages(self):
        """Стилизованный DOCX: заголовок, жирное/цветное, заливка, таблица."""
        try:
            import docx
            from docx.oxml import OxmlElement
            from docx.oxml.ns import qn
            from docx.shared import RGBColor
        except ImportError:
            self.skipTest("python-docx не установлен")
        doc = docx.Document()
        doc.add_heading("Styled Title", level=1)
        para = doc.add_paragraph()
        run = para.add_run("red bold")
        run.bold = True
        run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
        shaded = doc.add_paragraph("shaded para")
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:fill"), "FFF2CC")
        shaded._p.get_or_add_pPr().append(shd)
        table = doc.add_table(rows=2, cols=2)
        for cell in table.rows[0].cells:
            tc_pr = cell._tc.get_or_add_tcPr()
            cell_shd = OxmlElement("w:shd")
            cell_shd.set(qn("w:val"), "clear")
            cell_shd.set(qn("w:fill"), "1F4E78")
            tc_pr.append(cell_shd)
        table.rows[0].cells[0].text = "Param"
        table.rows[1].cells[1].text = "Value"
        path = self.dir / "styled.docx"
        doc.save(str(path))
        pages = fallback.docx_styled_pages(path)
        self.assertTrue(pages)
        _label, plain, html_text = pages[0]
        low = html_text.lower()
        self.assertIn("<h1", low)
        self.assertIn("font-weight:bold", low)
        self.assertIn("#c00000", low)          # красный цвет прогона
        self.assertIn("#fff2cc", low)          # заливка абзаца (w:shd)
        self.assertIn("#1f4e78", low)          # заливка шапки таблицы
        self.assertIn("Styled Title", plain)   # текстовый слой для поиска цел
        self.assertIn("Value", plain)

    def test_xlsx_styled_pages(self):
        """Стилизованный XLSX: объединённая ячейка, заливки, форматы чисел."""
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill
        except ImportError:
            self.skipTest("openpyxl не установлен")
        from datetime import date

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        ws.merge_cells("A1:B1")
        ws["A1"] = "Report"
        ws["A1"].font = Font(bold=True, color="1F4E78")
        header = ws["A2"]
        header.value = "Share"
        header.font = Font(bold=True, color="FFFFFF")
        header.fill = PatternFill("solid", fgColor="1F4E78")
        ws["B2"] = "Date"
        ws["B2"].font = Font(bold=True, color="FFFFFF")
        ws["B2"].fill = PatternFill("solid", fgColor="1F4E78")
        ws["A3"] = 0.75
        ws["A3"].number_format = "0.0%"
        ws["B3"] = date(2026, 12, 28)
        ws["B3"].number_format = "dd.mm.yyyy"
        path = self.dir / "styled.xlsx"
        wb.save(str(path))
        pages = fallback.xlsx_styled_pages(path)
        self.assertTrue(pages)
        _label, plain, html_text = pages[0]
        low = html_text.lower()
        self.assertIn('colspan="2"', low)      # объединённая ячейка
        self.assertIn("#1f4e78", low)          # заливка шапки
        self.assertIn("75.0%", plain)          # процент по формату ячейки
        self.assertIn("28.12.2026", plain)     # дата по формату dd.mm.yyyy

    def test_pptx_chart_text(self):
        """Текст диаграммы попадает в поисковый слой, а не «[диаграмма]»."""
        try:
            from pptx import Presentation
            from pptx.chart.data import ChartData
            from pptx.enum.chart import XL_CHART_TYPE
            from pptx.util import Inches
        except ImportError:
            self.skipTest("python-pptx не установлен")
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        cd = ChartData()
        cd.categories = ["Янв", "Фев"]
        cd.add_series("Продажи", (4, 7))
        slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(6), Inches(4), cd)
        path = self.dir / "chart.pptx"
        prs.save(str(path))
        text = "\n".join(t for _l, t in fallback.pptx_pages(path))
        self.assertIn("Продажи", text)
        self.assertIn("Янв", text)
        self.assertIn("7", text)

    def test_load_document_pptx_end_to_end(self):
        # Работает с LibreOffice (конвертация) и без него (встроенный разбор).
        try:
            from pptx import Presentation
            from pptx.util import Inches
        except ImportError:
            self.skipTest("python-pptx не установлен")
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
        box.text_frame.text = "EndToEnd PPTX"
        path = self.dir / "e2e.pptx"
        prs.save(str(path))
        doc = load_document(path, self.cache)
        self.assertGreaterEqual(doc.page_count, 1)
        self.assertIn("EndToEnd PPTX", self.all_text(doc))
        doc.close()


class BinaryLoaderTests(TempDirTestCase):
    def test_pdf(self):
        _ensure_gui_app()
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        pdf_path = self.dir / "sample.pdf"
        doc_pdf = fitz.open()
        page = doc_pdf.new_page()
        page.insert_text((72, 72), "Hello PDF smoke")
        doc_pdf.save(str(pdf_path))
        doc_pdf.close()
        doc = load_document(pdf_path, self.cache)
        self.assertEqual(doc.page_count, 1)
        self.assertIn("Hello PDF smoke", doc.page_text(0))
        image = doc.render_page(0, 400, 300)
        self.assertIsNotNone(image)
        self.assertFalse(image.isNull())
        doc.close()

    def test_png_and_cbz(self):
        _ensure_gui_app()
        png = self.write("img.png", _png_bytes())
        doc = load_document(png, self.cache)
        self.assertEqual(doc.page_count, 1)
        image = doc.render_page(0, 200, 200)
        self.assertIsNotNone(image)
        self.assertFalse(image.isNull())
        doc.close()

        cbz = self.dir / "comic.cbz"
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("page2.png", _png_bytes((40, 200, 40)))
            zf.writestr("page10.png", _png_bytes((40, 40, 200)))
            zf.writestr("page1.png", _png_bytes())
        doc = load_document(cbz, self.cache)
        self.assertEqual(doc.page_count, 3)
        self.assertEqual(doc.pages[1].label, "page2.png")  # natural sort: 1, 2, 10
        image = doc.render_page(1, 200, 200)
        self.assertIsNotNone(image)
        self.assertFalse(image.isNull())
        doc.close()


class ThemeStyleTests(unittest.TestCase):
    """Активная вкладка и выбранная миниатюра должны читаться мгновенно."""

    def test_dark_selected_tab_has_accent_top_border_and_bold(self) -> None:
        from tableviewer.themes import DARK_QSS

        self.assertIn("QTabBar::tab:selected", DARK_QSS)
        self.assertIn("border-top: 3px solid #4ea8de", DARK_QSS)
        self.assertIn("font-weight: bold", DARK_QSS)
        # Фон выбранной вкладки светлее неактивной (#2d2d2d).
        self.assertIn("background: #3d444d", DARK_QSS)

    def test_dark_selected_thumbnail_has_accent_border(self) -> None:
        from tableviewer.themes import DARK_QSS

        self.assertIn("QListWidget::item:selected", DARK_QSS)
        self.assertIn("border: 2px solid #4ea8de", DARK_QSS)
        # :hover приглушён и не спорит с выбором.
        self.assertIn("QListWidget::item:hover", DARK_QSS)
        self.assertIn("border: 2px solid transparent", DARK_QSS)

    def test_light_theme_keeps_same_emphasis_with_darker_accent(self) -> None:
        from tableviewer.themes import LIGHT_QSS

        self.assertIn("border-top: 3px solid #0f6cbd", LIGHT_QSS)
        self.assertIn("border: 2px solid #0f6cbd", LIGHT_QSS)
        self.assertIn("font-weight: bold", LIGHT_QSS)


class InstallerScriptTests(unittest.TestCase):
    def test_inno_setup_script_consistent(self):
        script = ROOT / "packaging" / "TableViewer.iss"
        self.assertTrue(script.is_file(), "packaging/TableViewer.iss отсутствует")
        text = script.read_text(encoding="utf-8")
        self.assertIn('Source: "..\\dist\\TableViewer.exe"', text)
        self.assertIn("TableViewer-Setup-{#AppVersion}", text)
        self.assertIn('AppVersion "1.0.10"', text)  # fallback-значение совпадает с версией пакета
        self.assertIn("TableViewer.Document", text)  # регистрация ассоциаций файлов
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("TableViewer-Setup-", workflow)
        self.assertIn("innosetup", workflow)


class SettingsAndCacheTests(TempDirTestCase):
    def test_settings_roundtrip(self):
        store_path = self.dir / "settings.json"
        store = SettingsStore(store_path)
        store.load()
        target = self.write("a.txt", "hello")
        store.data.touch(str(target), page=3, zoom_mode="fit_width", zoom=125.0)
        store.data.theme = "light"
        store.save()
        reloaded = SettingsStore(store_path)
        loaded = reloaded.load()
        self.assertEqual(loaded.theme, "light")
        position = loaded.position_for(str(target))
        self.assertIsNotNone(position)
        self.assertEqual(position.page, 3)
        self.assertEqual(position.zoom_mode, "fit_width")

    def test_cache_session_cleanup(self):
        old_temp = os.environ.get("TMPDIR")
        old_temp_win = os.environ.get("TEMP")
        os.environ["TMPDIR"] = str(self.dir)
        os.environ["TEMP"] = str(self.dir)
        try:
            cache = CacheManager()
            session = cache.session_dir()
            self.assertTrue(session.is_dir())
            self.assertEqual(session.parent.name, "SumatraCombain")
            work = cache.new_work_dir("my doc")
            (work / "copy.pdf").write_bytes(b"%PDF")
            cache.cleanup_session()
            self.assertFalse(session.exists())
        finally:
            if old_temp is None:
                os.environ.pop("TMPDIR", None)
            else:
                os.environ["TMPDIR"] = old_temp
            if old_temp_win is None:
                os.environ.pop("TEMP", None)
            else:
                os.environ["TEMP"] = old_temp_win

    def test_find_soffice_returns_path_or_none(self):
        found = find_soffice()
        self.assertTrue(found is None or found.exists())


class PptxRenderTests(TempDirTestCase):
    """Встроенный рендер слайдов PPTX: фон, фигуры, текст, таблицы."""

    def _make_deck(self) -> Path:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt

        def solid(shape, rgb):
            shape.fill.solid()
            shape.fill.fore_color.rgb = rgb
            shape.line.fill.background()

        dark = RGBColor(0x16, 0x2B, 0x52)
        yellow = RGBColor(0xF2, 0xB8, 0x0C)
        red = RGBColor(0xC0, 0x39, 0x2B)
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        solid(slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height), dark)
        solid(slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7), Inches(3), Inches(3), Inches(1.5)), yellow)
        solid(slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(5), Inches(3), Inches(2), Inches(1.5)), red)
        box = slide.shapes.add_textbox(Inches(0.7), Inches(0.7), Inches(8), Inches(1))
        para = box.text_frame.paragraphs[0]
        para.text = "Заголовок"
        para.runs[0].font.size = Pt(36)
        para.runs[0].font.bold = True
        para.runs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        shape = slide.shapes.add_table(1, 2, Inches(0.7), Inches(5.2), Inches(6), Inches(1))
        shape.table.cell(0, 1).fill.solid()
        shape.table.cell(0, 1).fill.fore_color.rgb = red
        shape.table.cell(0, 1).text = "Ячейка"
        path = self.dir / "deck.pptx"
        prs.save(str(path))
        return path

    def test_pptx_renders_as_images_with_design(self) -> None:
        _ensure_app()
        from PIL import Image as PILImage  # проверка, что PNG валидный

        from tableviewer.documents import load_document

        doc = load_document(self._make_deck(), self.cache)
        try:
            self.assertEqual(doc.page_count, 1)
            page = doc.pages[0]
            self.assertEqual(page.kind, "image")  # не голый текст, как раньше
            self.assertIsNotNone(page.image_path)
            with PILImage.open(page.image_path) as img:
                self.assertEqual(img.size, (5120, 2880))
                px = img.load()
                self.assertEqual(px[96, 96][:3], (22, 43, 82))          # тёмный фон
                self.assertEqual(px[844, 1440][:3], (242, 184, 12))     # жёлтый rounded-rect
                self.assertEqual(px[2304, 1440][:3], (192, 57, 43))     # красный овал
                self.assertEqual(px[1996, 2188][:3], (192, 57, 43))     # красная ячейка таблицы
                # белый заголовок реально отрисован поверх тёмного фона
                white = 0
                total = 0
                for y in range(268, 652, 8):
                    for x in range(268, 3340, 8):
                        total += 1
                        if px[x, y][0] > 200 and px[x, y][1] > 200 and px[x, y][2] > 200:
                            white += 1
                self.assertGreater(white / total, 0.01)
            self.assertIn("Заголовок", doc.page_text(0))  # поисковый слой сохранён
        finally:
            doc.close()

    def test_pptx_theme_gradient_freeform(self) -> None:
        """Цвета темы с модификаторами, градиент и произвольная геометрия."""
        _ensure_app()
        from PIL import Image as PILImage
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import qn
        from pptx.util import Inches

        def set_theme_color(shape, scheme, lum_mod=None):
            sp_pr = shape.element.spPr
            solid_fill = sp_pr.find(qn("a:solidFill"))
            srgb = solid_fill.find(qn("a:srgbClr"))
            inner = f'<a:lumMod val="{lum_mod}"/>' if lum_mod else ""
            scheme_el = parse_xml(
                f'<a:schemeClr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                f'val="{scheme}">{inner}</a:schemeClr>'
            )
            solid_fill.remove(srgb)
            solid_fill.append(scheme_el)

        def set_gradient(shape):
            sp_pr = shape.element.spPr
            for tag in ("a:solidFill", "a:noFill", "a:gradFill", "a:blipFill", "a:pattFill", "a:grpFill"):
                el = sp_pr.find(qn(tag))
                if el is not None:
                    sp_pr.remove(el)
            grad = parse_xml(
                '<a:gradFill xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" rotWithShape="1">'
                '<a:gsLst>'
                '<a:gs pos="0"><a:srgbClr val="FF0000"/></a:gs>'
                '<a:gs pos="100000"><a:schemeClr val="accent1"/></a:gs>'
                '</a:gsLst><a:lin ang="0" scaled="1"/></a:gradFill>'
            )
            ln = sp_pr.find(qn("a:ln"))
            if ln is not None:
                ln.addprevious(grad)
            else:
                sp_pr.append(grad)

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
        bg.fill.solid()
        bg.fill.fore_color.rgb = RGBColor(0x16, 0x2B, 0x52)
        bg.line.fill.background()
        themed = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7), Inches(0.7), Inches(4.5), Inches(1.6))
        themed.fill.solid()
        themed.fill.fore_color.rgb = RGBColor(0, 0, 0)
        themed.line.fill.background()
        set_theme_color(themed, "accent1", 60000)  # accent1=4F81BD, lumMod 60% -> темнее
        gradient_shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.7), Inches(2.8), Inches(6), Inches(1.2))
        gradient_shape.line.fill.background()
        set_gradient(gradient_shape)
        builder = slide.shapes.build_freeform(Inches(8.5), Inches(0.7), scale=1.0)
        builder.add_line_segments([(Inches(10.5), Inches(0.7)), (Inches(10.5), Inches(2.2))], close=True)
        freeform = builder.convert_to_shape()
        freeform.fill.solid()
        freeform.fill.fore_color.rgb = RGBColor(0x27, 0xAE, 0x60)
        freeform.line.fill.background()
        path = self.dir / "quality.pptx"
        prs.save(str(path))

        from tableviewer.pptx_render import render_pptx_slides

        rendered = render_pptx_slides(path, self.dir / "out")
        self.assertIsNotNone(rendered)
        with PILImage.open(rendered[0]) as img:
            self.assertEqual(img.size, (5120, 2880))
            px = img.load()
            # тема: синее (b>r), темнее исходного accent1 (79,129,189)
            themed_px = px[int(5120 * 0.12), int(2880 * 0.17)][:3]
            self.assertGreater(themed_px[2], themed_px[0])
            self.assertLess(sum(themed_px), 79 + 129 + 189)
            # градиент: слева красный, справа синий (accent1)
            grad_left = px[int(5120 * 0.06), int(2880 * 0.44)][:3]
            grad_right = px[int(5120 * 0.48), int(2880 * 0.44)][:3]
            self.assertGreater(grad_left[0], 200)
            self.assertLess(grad_left[1], 80)
            self.assertGreater(grad_right[2], grad_right[0])
            # freeform-треугольник: внутри — зелёный, снаружи — фон слайда
            self.assertEqual(px[int(5120 * 0.76), int(2880 * 0.20)][:3], (39, 174, 96))
            self.assertEqual(px[int(5120 * 0.66), int(2880 * 0.26)][:3], (22, 43, 82))

    def test_pptx_master_styles_chart_table_shadow(self) -> None:
        """Стили мастера (размер/маркеры), диаграммы, стиль таблицы, тень."""
        _ensure_app()
        from PIL import Image as PILImage
        from pptx import Presentation
        from pptx.chart.data import ChartData
        from pptx.dml.color import RGBColor
        from pptx.enum.chart import XL_CHART_TYPE
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import qn
        from pptx.util import Inches

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        # Слайд 1: заголовок и пункты только из стилей мастера (44pt/32pt + буллеты).
        s1 = prs.slides.add_slide(prs.slide_layouts[1])
        s1.shapes.title.text_frame.text = "Заголовок из мастера"
        body_tf = s1.placeholders[1].text_frame
        body_tf.paragraphs[0].text = "Первый пункт списка"
        body_tf.add_paragraph().text = "Второй пункт списка"
        # Слайд 2: столбчатая диаграмма (2 ряда) и круговая.
        s2 = prs.slides.add_slide(prs.slide_layouts[6])
        cd = ChartData()
        cd.categories = ["Янв", "Фев", "Мар"]
        cd.add_series("Продажи", (4, 7, 5))
        cd.add_series("Затраты", (2, 3, 6))
        s2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.5), Inches(0.4), Inches(7), Inches(6.5), cd)
        cd2 = ChartData()
        cd2.categories = ["A", "B", "C", "D"]
        cd2.add_series("Доли", (5, 3, 2, 1))
        s2.shapes.add_chart(XL_CHART_TYPE.PIE, Inches(7.8), Inches(1.2), Inches(5), Inches(5), cd2)
        # Слайд 3: таблица дефолтным стилем + красная фигура с тенью вниз.
        s3 = prs.slides.add_slide(prs.slide_layouts[6])
        tbl = s3.shapes.add_table(3, 2, Inches(0.7), Inches(0.7), Inches(7), Inches(2.4)).table
        for r, row in enumerate((("Параметр", "Значение"), ("Скорость", "300"), ("Температура", "-5"))):
            for c, val in enumerate(row):
                tbl.cell(r, c).text = val
        shape = s3.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(3.5), Inches(2), Inches(1))
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor(0xC0, 0x39, 0x2B)
        shape.line.fill.background()
        effect = parse_xml(
            '<a:effectLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:outerShdw blurRad="50800" dist="381000" dir="5400000" algn="ctr" rotWithShape="0">'
            '<a:srgbClr val="000000"><a:alpha val="45000"/></a:srgbClr>'
            "</a:outerShdw></a:effectLst>"
        )
        ln = shape.element.spPr.find(qn("a:ln"))
        if ln is not None:
            ln.addnext(effect)
        else:
            shape.element.spPr.append(effect)
        path = self.dir / "quality2.pptx"
        prs.save(str(path))

        from tableviewer.pptx_render import render_pptx_slides

        rendered = render_pptx_slides(path, self.dir / "out2")
        self.assertIsNotNone(rendered)
        self.assertEqual(len(rendered), 3)

        def ix(v):  # дюймы -> пикселы 5120x2880
            return int(v / 13.333 * 5120)

        def iy(v):
            return int(v / 7.5 * 2880)

        def near(px, target, tol=35):
            return all(abs(int(a) - int(b)) <= tol for a, b in zip(px[:3], target))

        with PILImage.open(rendered[0]) as img:
            px = img.load()
            # Заголовок мастер-стиля 44pt: тёмные строки занимают >80px по высоте.
            # Сканируем всю ширину верхней полосы и кладём bbox в сообщение —
            # чтобы падение на другой платформе сразу показывало, где текст.
            min_x = min_y = None
            max_x = max_y = -1
            for y in range(0, iy(1.9), 3):
                for x in range(0, 3840, 6):
                    if sum(px[x, y][:3]) < 300:
                        if min_x is None or x < min_x:
                            min_x = x
                        if min_y is None or y < min_y:
                            min_y = y
                        max_x = max(max_x, x)
                        max_y = max(max_y, y)
            self.assertIsNotNone(min_x, "нет тёмного текста в верхней полосе слайда 1")
            span_y = max_y - min_y
            self.assertGreater(
                span_y, 80,
                f"title ink bbox x={min_x / 384:.2f}..{max_x / 384:.2f}in "
                f"y={min_y / 384:.2f}..{max_y / 384:.2f}in span_y={span_y}px")
            # Маркеры списка из bodyStyle: тёмные точки левее текста абзацев.
            bullet_ink = 0
            for y in range(iy(2.2), iy(4.6), 2):
                for x in range(ix(0.8), ix(1.35), 2):
                    if sum(px[x, y][:3]) < 300:
                        bullet_ink += 1
            self.assertGreater(bullet_ink, 30)

        with PILImage.open(rendered[1]) as img:
            px = img.load()

            def count_near(box, target):
                x0, y0, x1, y1 = box
                n = 0
                for y in range(y0, y1, 6):
                    for x in range(x0, x1, 6):
                        if near(px[x, y], target):
                            n += 1
                return n

            chart_box = (ix(0.6), iy(0.5), ix(7.4), iy(6.8))
            self.assertGreater(count_near(chart_box, (0x4F, 0x81, 0xBD)), 1000)  # accent1, ряд 1
            self.assertGreater(count_near(chart_box, (0xC0, 0x50, 0x4D)), 1000)  # accent2, ряд 2
            pie_box = (ix(8.2), iy(1.6), ix(12.6), iy(5.8))
            self.assertGreater(count_near(pie_box, (0x9B, 0xBB, 0x59)), 300)     # accent3, 3-й сектор

        with PILImage.open(rendered[2]) as img:
            px = img.load()
            header = px[ix(3.9), iy(0.95)][:3]  # шапка: accent1, затемнённая стилем таблицы
            self.assertGreater(header[2], header[0] + 25)
            self.assertTrue(25 <= header[0] <= 75, header)
            band = px[ix(3.5), iy(1.95)][:3]    # полосатая строка: светлый оттенок
            self.assertGreater(band[2], band[0])
            self.assertGreater(band[0], 170)
            shadow = px[ix(2.0), iy(4.72)][:3]  # под фигурой: серая тень на белом
            self.assertTrue(80 <= shadow[0] <= 215, shadow)
            self.assertLess(max(shadow) - min(shadow), 12)

    def test_pptx_table_merged_cells(self) -> None:
        """Объединённые ячейки таблицы: без внутренних границ, текст целиком."""
        _ensure_app()
        from PIL import Image as PILImage
        from pptx import Presentation
        from pptx.util import Inches, Pt

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        tbl = slide.shapes.add_table(3, 3, Inches(0.7), Inches(0.7), Inches(9), Inches(3)).table
        tbl.cell(0, 0).merge(tbl.cell(0, 2))
        tbl.cell(0, 0).text = "Объединённая шапка таблицы"
        tbl.cell(1, 0).merge(tbl.cell(2, 0))
        tbl.cell(1, 0).text = "Вертикальное объединение ячеек"
        tbl.cell(1, 1).text = "Ячейка A"
        tbl.cell(2, 2).text = "Ячейка D"
        for cell in (tbl.cell(0, 0), tbl.cell(1, 0)):
            for para in cell.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(24)
        path = self.dir / "merged.pptx"
        prs.save(str(path))

        from tableviewer.pptx_render import render_pptx_slides

        rendered = render_pptx_slides(path, self.dir / "merged_out")
        self.assertIsNotNone(rendered)
        with PILImage.open(rendered[0]) as img:
            width, height = img.size
            px = img.load()

            def ix(v):
                return int(v / 13.333 * width)

            def iy(v):
                return int(v / 7.5 * height)

            def is_gray_border(p):
                return (abs(int(p[0]) - 160) < 25 and abs(int(p[0]) - int(p[1])) < 12
                        and abs(int(p[1]) - int(p[2])) < 12)

            # Внутри объединённой шапки вертикальной границы между колонками нет...
            inner_v = sum(1 for yy in range(iy(0.8), iy(1.6), 7) if is_gray_border(px[ix(3.7), yy]))
            self.assertEqual(inner_v, 0)
            # ...внутри вертикального объединения горизонтальной границы нет...
            inner_h = sum(1 for xx in range(ix(3.0), ix(3.65), 7) if is_gray_border(px[xx, iy(2.7)]))
            self.assertEqual(inner_h, 0)
            # ...а настоящая граница между колонками в обычной строке есть.
            real_v = sum(1 for yy in range(iy(1.8), iy(2.6), 7) if is_gray_border(px[ix(6.7), yy]))
            self.assertGreater(real_v, 0)
            # Текст вертикальной ячейки не обрезан: есть чернила в нижней половине.
            ink_low = 0
            for yy in range(iy(2.75), iy(3.6), 3):
                for xx in range(ix(0.85), ix(3.5), 3):
                    if sum(px[xx, yy][:3]) < 300:
                        ink_low += 1
            self.assertGreater(ink_low, 100)

    def test_bundled_font_resolution_chain(self) -> None:
        """Цепочка шрифтов: системный -> встроенный аналог -> имя как есть."""
        _ensure_app()
        from PySide6.QtGui import QFontDatabase

        from tableviewer.pptx_render import (
            _font_available,
            _register_bundled_fonts,
            _resolve_font_name,
        )

        _register_bundled_fonts()
        # Встроенная база регистрируется в любом окружении (файлы в репозитории).
        self.assertTrue(QFontDatabase.hasFamily("Carlito"))
        self.assertTrue(QFontDatabase.hasFamily("Caladea"))
        for requested, bundled in (
            ("Calibri", "Carlito"),
            ("Cambria", "Caladea"),
            ("Times New Roman", "Tinos"),
            ("Courier New", "Cousine"),
            ("Georgia", "Gelasio"),
            ("Comic Sans MS", "Comic Neue"),
            ("Verdana", "DejaVu Sans"),
            ("Consolas", "DejaVu Sans Mono"),
        ):
            resolved = _resolve_font_name(requested, None)
            self.assertIn(resolved, (requested, bundled), (requested, resolved))
            if not _font_available(requested):
                self.assertEqual(resolved, bundled, requested)
        # Тематические +mj/+mn проходят через ту же цепочку.
        resolved = _resolve_font_name("+mj-lt", {"major": "Calibri", "minor": "Calibri"})
        self.assertIn(resolved, ("Calibri", "Carlito"))
        # Неизвестный шрифт возвращается как есть — Qt подберёт ближайший.
        self.assertEqual(_resolve_font_name("NoSuchFontXYZ", None), "NoSuchFontXYZ")


    def test_pptx_placeholder_picture_rendered(self) -> None:
        """<p:pic>-плейсхолдер (shape_type PLACEHOLDER) тоже рисуется."""
        _ensure_app()
        from PIL import Image as PILImage
        from pptx import Presentation
        from pptx.util import Inches

        img_path = self.dir / "pic.png"
        PILImage.new("RGB", (400, 300), (180, 30, 30)).save(str(img_path))

        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        pic = slide.shapes.add_picture(
            str(img_path), Inches(1), Inches(1), Inches(6), Inches(4))
        # Превращаем картинку в <p:pic>-плейсхолдер (ph idx=1), как в боевых файлах.
        from pptx.oxml.ns import qn

        nv_pr = pic._element.nvPicPr.nvPr
        nv_pr.append(nv_pr.makeelement(qn("p:ph"), {"idx": "1"}))
        path = self.dir / "ph_pic.pptx"
        prs.save(str(path))

        from tableviewer.pptx_render import render_pptx_slides

        rendered = render_pptx_slides(path, self.dir / "ph_pic_out")
        self.assertIsNotNone(rendered)
        with PILImage.open(rendered[0]) as img:
            width, height = img.size
            cx = int((pic.left + pic.width / 2) / prs.slide_width * width)
            cy = int((pic.top + pic.height / 2) / prs.slide_height * height)
            r, g, _b = img.convert("RGB").getpixel((cx, cy))[:3]
        self.assertGreater(r, 120)
        self.assertLess(g, 90)

    def test_pptx_exact_line_spacing_overflow(self) -> None:
        """Точный междустрочный интервал (spcPts) и видимый overflow текста."""
        _ensure_app()
        from PIL import Image as PILImage
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
        from pptx.util import Inches, Pt

        prs = Presentation()
        prs.slide_width = Inches(10)
        prs.slide_height = Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(0.5))
        tf = box.text_frame
        tf.word_wrap = True
        tf.auto_size = MSO_AUTO_SIZE.NONE
        tf.vertical_anchor = MSO_ANCHOR.TOP
        for i in range(8):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.line_spacing = Pt(17)
            run = para.add_run()
            run.text = f"Строка {i} текста для проверки переполнения"
            run.font.size = Pt(14)
            run.font.color.rgb = RGBColor(0, 0, 0)
        path = self.dir / "overflow.pptx"
        prs.save(str(path))

        from tableviewer.pptx_render import render_pptx_slides

        rendered = render_pptx_slides(path, self.dir / "overflow_out")
        self.assertIsNotNone(rendered)
        with PILImage.open(rendered[0]) as img:
            width, height = img.size
            px = img.convert("RGB").load()

            def ink(x0, y0, x1, y1):
                n = 0
                for yy in range(int(y0 / 7.5 * height), int(y1 / 7.5 * height), 2):
                    for xx in range(int(x0 / 10 * width), int(x1 / 10 * width), 2):
                        if sum(px[xx, yy]) < 300:
                            n += 1
                return n

            # Первая строка — внутри бокса, нижние строки — ниже него (overflow).
            self.assertGreater(ink(1.1, 1.05, 3.0, 1.45), 20)
            self.assertGreater(ink(1.1, 1.7, 3.0, 2.8), 50)

    def test_pptx_rotated_shape(self) -> None:
        """rotation фигуры поворачивает и заливку, и текст."""
        _ensure_app()
        from PIL import Image as PILImage
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.enum.text import PP_ALIGN
        from pptx.util import Inches, Pt

        prs = Presentation()
        prs.slide_width = Inches(10)
        prs.slide_height = Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        shp = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(2), Inches(2), Inches(4), Inches(2))
        shp.fill.solid()
        shp.fill.fore_color.rgb = RGBColor(0xC0, 0x00, 0x00)
        shp.rotation = 45
        tf = shp.text_frame
        tf.text = "ПОВОРОТ"
        para = tf.paragraphs[0]
        para.alignment = PP_ALIGN.CENTER
        run = para.runs[0]
        run.font.size = Pt(28)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        path = self.dir / "rotated.pptx"
        prs.save(str(path))

        from tableviewer.pptx_render import render_pptx_slides

        rendered = render_pptx_slides(path, self.dir / "rotated_out")
        self.assertIsNotNone(rendered)
        with PILImage.open(rendered[0]) as img:
            width, height = img.size
            px = img.convert("RGB").load()
            # Угол исходного (неповёрнутого) прямоугольника — теперь фон.
            corner = px[int(2.02 / 10 * width), int(2.02 / 7.5 * height)]
            self.assertGreater(min(corner), 240, corner)
            reds = 0
            for yy in range(int(2.7 / 7.5 * height), int(3.3 / 7.5 * height), 2):
                for xx in range(int(3.7 / 10 * width), int(4.3 / 10 * width), 2):
                    r_, g_, _b = px[xx, yy]
                    if r_ > 140 and g_ < 90:
                        reds += 1
            self.assertGreater(reds, 100)

    def test_pptx_smartart_fallback_text(self) -> None:
        """SmartArt: тексты узлов рисуются списком и попадают в поиск."""
        _ensure_app()
        import zipfile

        from PIL import Image as PILImage
        from pptx import Presentation

        prs = Presentation()
        prs.slides.add_slide(prs.slide_layouts[6])
        src = self.dir / "smart_base.pptx"
        prs.save(str(src))

        data_xml = (
            '<dgm:dataModel xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"'
            ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><dgm:ptLst>'
            '<dgm:pt modelId="1"><dgm:t><a:p><a:r><a:rPr lang="ru-RU"/>'
            '<a:t>Производство</a:t></a:r></a:p></dgm:t></dgm:pt>'
            '<dgm:pt modelId="2"><dgm:t><a:p><a:r><a:rPr lang="ru-RU"/>'
            '<a:t>Обмен</a:t></a:r></a:p></dgm:t></dgm:pt>'
            '</dgm:ptLst><dgm:cxnLst/></dgm:dataModel>'
        )
        frame = (
            '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="5" name="SmartArt"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
            '<p:nvPr/></p:nvGraphicFramePr>'
            '<p:xfrm><a:off x="914400" y="914400"/><a:ext cx="7315200" cy="3657600"/></p:xfrm>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">'
            '<dgm:relIds xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
            ' r:dm="rId5" r:lo="rId6" r:qs="rId7" r:cs="rId8"/>'
            '</a:graphicData></a:graphic></p:graphicFrame>'
        )
        dst = self.dir / "smart.pptx"
        with zipfile.ZipFile(src) as zin, \
                zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "ppt/slides/slide1.xml":
                    xml = data.decode("utf-8")
                    assert "</p:spTree>" in xml
                    xml = xml.replace("</p:spTree>", frame + "</p:spTree>")
                    data = xml.encode("utf-8")
                elif item.filename == "ppt/slides/_rels/slide1.xml.rels":
                    xml = data.decode("utf-8")
                    rel = ('<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/'
                           'officeDocument/2006/relationships/diagramData" '
                           'Target="../diagrams/data1.xml"/>')
                    xml = xml.replace("</Relationships>", rel + "</Relationships>")
                    data = xml.encode("utf-8")
                zout.writestr(item.filename, data)
            zout.writestr("ppt/diagrams/data1.xml", data_xml)

        from tableviewer.pptx_render import _diagram_texts_from_xml, render_pptx_slides

        self.assertEqual(
            _diagram_texts_from_xml(data_xml.encode("utf-8")), ["Производство", "Обмен"])

        from tableviewer.fallback import pptx_pages

        texts = "\n".join(body for _title, body in pptx_pages(dst))
        self.assertIn("Производство", texts)
        self.assertIn("Обмен", texts)

        rendered = render_pptx_slides(dst, self.dir / "smart_out")
        self.assertIsNotNone(rendered)
        with PILImage.open(rendered[0]) as img:
            width, height = img.size
            px = img.convert("RGB").load()
            ink = 0
            for yy in range(int(1 / 7.5 * height), int(5 / 7.5 * height), 3):
                for xx in range(int(1 / 10 * width), int(9 / 10 * width), 3):
                    if sum(px[xx, yy]) < 200:
                        ink += 1
            self.assertGreater(ink, 200)



class GuiSmokeTests(TempDirTestCase):
    def test_fullscreen_arrow_keys_flip_pages(self):
        """Регрессия: в fullscreen стрелки не перелистывали страницы
        (шорткаты висели на менюбаре, фокус уходил в QScrollArea)."""
        _ensure_app()
        import io
        import time
        import zipfile

        from PIL import Image as PILImage
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        from tableviewer.main_window import MainWindow

        def png_bytes(rgb) -> bytes:
            buf = io.BytesIO()
            PILImage.new("RGB", (200, 150), rgb).save(buf, format="PNG")
            return buf.getvalue()

        cbz = io.BytesIO()
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("1.png", png_bytes((22, 43, 82)))
            zf.writestr("2.png", png_bytes((192, 57, 43)))
        path = self.write("two.cbz", cbz.getvalue())
        store = SettingsStore(self.dir / "settings.json")
        store.load()
        window = MainWindow(self.cache, store, initial_paths=[str(path)])
        window.show()
        try:
            tab = None
            for _ in range(100):
                _APP.processEvents()
                tab = window.current_tab()
                if tab is not None and tab.loading_path is None and tab.document is not None \
                        and tab.document.page_count == 2:
                    break
                time.sleep(0.05)
            self.assertIsNotNone(tab)
            self.assertEqual(tab.document.page_count, 2)
            tab.goto_page(0)

            def key(k) -> None:
                QTest.keyClick(window, k)
                time.sleep(0.05)
                _APP.processEvents()

            key(Qt.Key.Key_Right)
            self.assertEqual(tab.current_page, 1)
            window._on_fullscreen_toggled(True)
            _APP.processEvents()
            self.assertTrue(window._fullscreen)
            key(Qt.Key.Key_Left)
            self.assertEqual(tab.current_page, 0)
            key(Qt.Key.Key_Right)
            self.assertEqual(tab.current_page, 1)
            key(Qt.Key.Key_F11)
            self.assertFalse(window._fullscreen)
        finally:
            if window._fullscreen:
                window._on_fullscreen_toggled(False)
            window.close()

    def test_image_page_render_target_uses_device_pixel_ratio(self):
        """HiDPI/4K: рендер целится в физические пиксели, пиксмап страницы
        несёт devicePixelRatio — иначе на досках всё мылится."""
        _ensure_app()
        import io
        import time

        from PIL import Image as PILImage

        from tableviewer.main_window import MainWindow

        buf = io.BytesIO()
        PILImage.new("RGB", (800, 600), (22, 43, 82)).save(buf, format="PNG")
        path = self.write("navy.png", buf.getvalue())
        store = SettingsStore(self.dir / "settings.json")
        store.load()
        window = MainWindow(self.cache, store, initial_paths=[str(path)])
        window.show()
        try:
            tab = None
            for _ in range(100):
                _APP.processEvents()
                tab = window.current_tab()
                if tab is not None and tab.loading_path is None and tab.document is not None:
                    break
                time.sleep(0.05)
            self.assertIsNotNone(tab)
            self.assertIsNotNone(tab.document)
            time.sleep(0.3)
            _APP.processEvents()
            page_view = tab.page_view
            vw, _vh = page_view._viewport_size()
            dpr = page_view._device_pixel_ratio()
            target_w, _target_h = page_view._render_target()
            self.assertGreaterEqual(target_w, int(round((vw - 24) * dpr)))
            pixmap = page_view.image_label.pixmap()
            self.assertFalse(pixmap.isNull())
            self.assertEqual(pixmap.devicePixelRatio(), page_view.scroll.viewport().devicePixelRatio())
        finally:
            window.close()

    def test_window_has_app_icon(self):
        """Заголовок окна и панель задач должны показывать иконку приложения."""
        _ensure_app()
        from tableviewer.icons import load_app_icon
        from tableviewer.main_window import MainWindow

        icon = load_app_icon()
        self.assertFalse(icon.isNull())
        self.assertFalse(icon.pixmap(32, 32).isNull())
        self.assertFalse(icon.pixmap(16, 16).isNull())
        store = SettingsStore(self.dir / "settings.json")
        store.load()
        window = MainWindow(self.cache, store)
        try:
            self.assertFalse(window.windowIcon().isNull())
        finally:
            window.close()

    def test_selected_thumbnail_icon_not_tinted(self):
        """Регрессия: выбранная миниатюра становилась розово-бордовой.

        Qt синтезирует Selected-вариант QIcon, смешивая пиксмап с палитровым
        Highlight; у нас Selected обязан совпадать с Normal пиксель-в-пиксель.
        """
        _ensure_app()
        import io
        import time

        from PIL import Image as PILImage
        from PySide6.QtGui import QIcon

        from tableviewer.documents import load_document
        from tableviewer.widgets import ThumbnailSidebar

        buf = io.BytesIO()
        PILImage.new("RGB", (400, 300), (22, 43, 82)).save(buf, format="PNG")
        path = self.write("navy.png", buf.getvalue())
        doc = load_document(path, self.cache)
        sidebar = ThumbnailSidebar()
        try:
            sidebar.set_document(doc)
            sidebar.show()
            for _ in range(100):
                _APP.processEvents()
                if 0 in sidebar._generated:
                    break
                time.sleep(0.02)
            self.assertIn(0, sidebar._generated)
            item = sidebar.list.item(0)
            self.assertIsNotNone(item)
            icon = item.icon()
            normal = icon.pixmap(64, 48, QIcon.Mode.Normal).toImage()
            selected = icon.pixmap(64, 48, QIcon.Mode.Selected).toImage()
            for pixmap_image in (normal, selected):
                color = pixmap_image.pixelColor(32, 24)
                self.assertEqual((color.red(), color.green(), color.blue()), (22, 43, 82))
        finally:
            sidebar.close()
            doc.close()

    def test_main_window_opens_text_file(self):
        _ensure_app()
        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtGui import QAction

        from tableviewer.main_window import MainWindow

        path = self.write("gui.txt", "GUI smoke text\n")
        store = SettingsStore(self.dir / "settings.json")
        store.load()
        window = MainWindow(self.cache, store, initial_paths=[str(path)])
        window.show()
        try:
            def pump_until_loaded():
                for _ in range(100):
                    _APP.processEvents()
                    tab = window.current_tab()
                    if tab is not None and tab.loading_path is None and tab.document is not None:
                        return True
                    QEventLoop()
                    import time

                    time.sleep(0.05)
                return False

            loaded = pump_until_loaded()
            self.assertTrue(loaded, "вкладка не загрузилась за отведённое время")
            tab = window.current_tab()
            self.assertIsNotNone(tab)
            self.assertEqual(window.tabs.count(), 1)
            self.assertIn("GUI smoke", tab.document.page_text(0))
            action_labels = [a.text() for a in window.findChildren(QAction)]
            self.assertFalse(any("Печат" in label for label in action_labels), action_labels)
            # Кнопки перелистывания подписаны текстом, а не голыми треугольниками.
            self.assertIn("Предыдущая", window._prev_button.text())
            self.assertIn("Следующая", window._next_button.text())
            # Регрессия: «По размеру страницы» раньше срезалась слева
            # (курсор в конце текста + узкий комбобокс).
            self.assertEqual(window._zoom_combo.currentText(), "По размеру страницы")
            self.assertEqual(window._zoom_combo.lineEdit().cursorPosition(), 0)
            self.assertGreaterEqual(window._zoom_combo.minimumWidth(), 240)
            # Регрессия: миниатюры в сайдбаре накладывались до смены темы.
            from PySide6.QtWidgets import QListWidget

            self.assertEqual(tab.sidebar.list.resizeMode(), QListWidget.ResizeMode.Adjust)
            QTimer.singleShot(0, window.close)
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
