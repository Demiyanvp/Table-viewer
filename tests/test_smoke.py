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
    def test_version_is_1_0_0(self):
        self.assertEqual(tableviewer.__version__, "1.0.0")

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
        for args, needle in ((["--version"], "1.0.0"), (["--help"], "Использование")):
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


class InstallerScriptTests(unittest.TestCase):
    def test_inno_setup_script_consistent(self):
        script = ROOT / "packaging" / "TableViewer.iss"
        self.assertTrue(script.is_file(), "packaging/TableViewer.iss отсутствует")
        text = script.read_text(encoding="utf-8")
        self.assertIn('Source: "..\\dist\\TableViewer.exe"', text)
        self.assertIn("TableViewer-Setup-{#AppVersion}", text)
        self.assertIn('AppVersion "1.0.0"', text)  # fallback-значение совпадает с версией пакета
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


class GuiSmokeTests(TempDirTestCase):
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
            QTimer.singleShot(0, window.close)
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
