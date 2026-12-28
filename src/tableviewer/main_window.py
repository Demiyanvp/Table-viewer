"""Главное окно в стиле SumatraPDF: вкладки, панель миниатюр, поиск, масштаб.

Функции печати в приложении нет намеренно: ни в меню, ни в тулбаре, ни в
горячих клавишах. Все документы открываются только для чтения.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut

# QAction/QShortcut в Qt6 живут в QtGui, а не в QtWidgets.
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .cache import CacheManager
from .documents import FILE_DIALOG_FILTER, SUPPORTED_EXTENSIONS, Document, PageInfo, load_document
from .icons import load_app_icon
from .settings import SettingsStore
from .themes import resolve_theme, stylesheet_for
from .widgets import PageView, SearchBar, ThumbnailSidebar

ZOOM_PRESETS = [
    ("По размеру страницы", "fit_page", 100.0),
    ("По ширине страницы", "fit_width", 100.0),
    ("50 %", "custom", 50.0),
    ("75 %", "custom", 75.0),
    ("100 %", "custom", 100.0),
    ("150 %", "custom", 150.0),
    ("200 %", "custom", 200.0),
    ("300 %", "custom", 300.0),
]


def _norm(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


class _LoadSignals(QObject):
    done = Signal(str, object)


class _LoadTask(QRunnable):
    def __init__(self, path: Path, cache: CacheManager, signals: _LoadSignals) -> None:
        super().__init__()
        self._path = path
        self._cache = cache
        self._signals = signals

    def run(self) -> None:
        try:
            document = load_document(self._path, self._cache)
        except Exception as exc:  # noqa: BLE001 - показываем ошибку открытия вкладкой
            document = Document(
                path=self._path,
                title=self._path.name,
                format_label="ошибка",
                pages=[PageInfo(index=0, label="Ошибка открытия", kind="text",
                                text=f"Не удалось открыть файл:\n{exc}")],
                warnings=[str(exc)],
            )
        self._signals.done.emit(str(self._path), document)


class DocumentTab(QWidget):
    """Вкладка одного документа: боковая панель + страница."""

    page_changed = Signal(int)
    zoom_changed = Signal(str, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.document: Document | None = None
        self.loading_path: Path | None = None
        self.current_page = 0
        self.zoom_mode = "fit_page"
        self.zoom = 100.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.sidebar = ThumbnailSidebar(self.splitter)
        self.sidebar.setAcceptDrops(False)
        self.page_view = PageView(self.splitter)
        self.page_view.setAcceptDrops(False)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.page_view)
        self.splitter.setSizes([220, 900])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setCollapsible(0, False)
        layout.addWidget(self.splitter)
        # Вкладка принимает фокус: после скрытия тулбара в fullscreen фокус
        # иначе уходит в QScrollArea и перехватывает клавиши прокруткой.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.sidebar.page_selected.connect(self.goto_page)
        self.page_view.zoom_wheel_requested.connect(self._on_wheel_zoom)

    # --- документ -------------------------------------------------------
    def set_loading(self, path: Path) -> None:
        self.loading_path = path
        placeholder = Document(
            path=path,
            title=path.name,
            format_label="загрузка…",
            pages=[PageInfo(index=0, label="Открывание…", kind="text",
                            text="Открывание файла…\n\nДля офисных форматов при наличии LibreOffice "
                                 "выполняется конвертация копии в PDF — это может занять несколько секунд.")],
        )
        self.set_document(placeholder, page=0, zoom_mode="fit_page", zoom=100.0)

    def set_document(self, document: Document, page: int = 0, zoom_mode: str = "fit_page", zoom: float = 100.0) -> None:
        self.document = document
        self.zoom_mode = zoom_mode
        self.zoom = zoom
        self.page_view.set_document(document)
        self.page_view.set_zoom(zoom_mode, zoom)
        self.sidebar.set_document(document)
        self.goto_page(page, emit=False)
        self.sidebar.set_current_page(self.current_page)

    def close_document(self) -> None:
        self.sidebar.stop()
        self.page_view.set_document(None)
        self.sidebar.set_document(None)
        if self.document is not None:
            self.document.close()
            self.document = None

    # --- навигация --------------------------------------------------------
    def goto_page(self, index: int, emit: bool = True) -> None:
        if self.document is None or self.document.page_count == 0:
            return
        index = max(0, min(index, self.document.page_count - 1))
        self.current_page = index
        self.page_view.show_page(index)
        self.sidebar.set_current_page(index)
        if emit:
            self.page_changed.emit(index)

    def next_page(self) -> None:
        self.goto_page(self.current_page + 1)

    def previous_page(self) -> None:
        self.goto_page(self.current_page - 1)

    def set_sidebar_visible(self, visible: bool) -> None:
        self.sidebar.setVisible(visible)
        # До первого показа размер вкладки ещё не задан — setSizes с шириной
        # около нуля оставлял бы сплиттер в неверной пропорции навсегда.
        if visible and self.width() > 440:
            self.splitter.setSizes([220, self.width() - 220])

    def set_zoom(self, mode: str, zoom: float, emit: bool = True) -> None:
        self.zoom_mode = mode
        self.zoom = max(50.0, min(300.0, float(zoom))) if mode == "custom" else float(zoom)
        self.page_view.set_zoom(mode, self.zoom)
        if emit:
            self.zoom_changed.emit(mode, self.zoom)

    def _on_wheel_zoom(self, direction: int) -> None:
        base = self.zoom if self.zoom_mode == "custom" else 100.0
        self.set_zoom("custom", base + (10.0 if direction > 0 else -10.0))

    def refresh(self) -> None:
        if self.sidebar.isVisible() and self.width() > 440 and self.page_view.width() < 240:
            self.splitter.setSizes([220, self.width() - 220])
        self.page_view.refresh()
        if self.document is not None:
            self.sidebar.set_current_page(self.current_page)


class MainWindow(QMainWindow):
    def __init__(
        self,
        cache: CacheManager,
        store: SettingsStore,
        initial_paths: list[str] | None = None,
    ) -> None:
        super().__init__()
        self._cache = cache
        self._store = store
        self._settings = store.data
        self._initial_paths = initial_paths or []
        self._initial_opened = False
        self._fullscreen = False
        self._pre_fullscreen_sidebar = True
        self._last_search_query = ""
        self._pending_save_tab: DocumentTab | None = None

        self.setWindowTitle("TableViewer")
        # Явная иконка окна: заголовок и кнопка на панели задач (быстрый
        # запуск), а не системный значок. Ресурсная иконка exe остаётся
        # для самих файлов .exe и ярлыков.
        self.setWindowIcon(load_app_icon())
        self.resize(self._settings.window_width, self._settings.window_height)
        self.setMinimumSize(640, 420)
        self.setAcceptDrops(True)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._flush_pending_save)

        self._load_signals = _LoadSignals(self)
        self._load_signals.done.connect(self._on_document_loaded)
        QThreadPool.globalInstance().setMaxThreadCount(2)

        self._build_ui()
        self._build_actions()
        self._build_shortcuts()
        self._refresh_recent_ui()
        self._sync_theme_actions(self._settings.theme)

    # --- построение интерфейса -------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._stack = QWidget(central)
        stack_layout = QVBoxLayout(self._stack)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        stack_layout.setSpacing(0)

        self._welcome = self._build_welcome()
        stack_layout.addWidget(self._welcome)

        self.tabs = QTabWidget(self._stack)
        self.tabs.setTabsClosable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(True)
        self.tabs.setAcceptDrops(False)
        self.tabs.tabCloseRequested.connect(self._close_tab_at)
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        stack_layout.addWidget(self.tabs)
        self.tabs.hide()

        root.addWidget(self._stack, 1)

        self.search_bar = SearchBar(central)
        self.search_bar.find_next.connect(lambda: self._do_find(True))
        self.search_bar.find_previous.connect(lambda: self._do_find(False))
        self.search_bar.closed.connect(self._hide_search)
        self.search_bar.edit.textChanged.connect(self._on_search_text_changed)
        self.search_bar.hide()
        root.addWidget(self.search_bar)
        self.setCentralWidget(central)

        self._build_toolbar()
        self._build_statusbar()

    def _build_welcome(self) -> QWidget:
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("TableViewer", widget)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = title.font()
        font.setPointSize(22)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)
        hint = QLabel(
            "Перетащите сюда файлы или откройте через кнопку ниже.\n"
            "Поддерживаются PDF, PPTX, DOCX, XLSX, TXT, MD, изображения, CBZ и другие форматы.\n"
            "Просмотр только для чтения — файлы не изменяются.",
            widget,
        )
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint)
        open_button = QPushButton("Открыть файлы…", widget)
        open_button.clicked.connect(self.open_files_dialog)
        layout.addWidget(open_button, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(QLabel("Недавние файлы:", widget))
        self._recent_list = QListWidget(widget)
        self._recent_list.setMaximumWidth(560)
        self._recent_list.setMaximumHeight(180)
        self._recent_list.itemDoubleClicked.connect(self._on_recent_item_activated)
        layout.addWidget(self._recent_list, 0, Qt.AlignmentFlag.AlignCenter)
        return widget

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("Основная панель", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        self._toolbar = toolbar

        self._act_open_tb = QAction("Открыть", self)
        self._act_open_tb.triggered.connect(self.open_files_dialog)
        toolbar.addAction(self._act_open_tb)

        self._act_sidebar_tb = QAction("Панель", self)
        self._act_sidebar_tb.setCheckable(True)
        self._act_sidebar_tb.setChecked(self._settings.sidebar_visible)
        self._act_sidebar_tb.triggered.connect(self._on_sidebar_toggled)
        toolbar.addAction(self._act_sidebar_tb)

        self._act_search_tb = QAction("Найти", self)
        self._act_search_tb.triggered.connect(self._show_search)
        toolbar.addAction(self._act_search_tb)

        toolbar.addSeparator()
        # Подписанные кнопки вместо голых ◀/▶-квадратиков: на доске
        # издали нечитаемы, а с текстом понятно без подсказки.
        self._prev_button = QPushButton("◀ Предыдущая", self)
        self._prev_button.setToolTip("Предыдущая страница (←)")
        self._prev_button.clicked.connect(self._go_previous)
        toolbar.addWidget(self._prev_button)
        self._next_button = QPushButton("Следующая ▶", self)
        self._next_button.setToolTip("Следующая страница (→)")
        self._next_button.clicked.connect(self._go_next)
        toolbar.addWidget(self._next_button)

        toolbar.addSeparator()
        toolbar.addWidget(QLabel("Масштаб:", self))
        self._zoom_combo = QComboBox(self)
        self._zoom_combo.setEditable(True)
        # Ширина с запасом под «По размеру страницы»: узкий комбобокс прокручивал
        # текст внутри lineEdit, и первая буква («П») уезжала за левый край.
        self._zoom_combo.setMinimumWidth(248)
        self._zoom_combo.setMinimumContentsLength(24)
        self._zoom_combo.lineEdit().setTextMargins(4, 0, 4, 0)
        for label, _mode, _zoom in ZOOM_PRESETS:
            self._zoom_combo.addItem(label)
        self._zoom_combo.setCurrentText(ZOOM_PRESETS[0][0])
        self._zoom_combo.lineEdit().setCursorPosition(0)
        self._zoom_combo.activated.connect(self._on_zoom_combo_activated)
        self._zoom_combo.lineEdit().editingFinished.connect(self._on_zoom_text_edited)
        toolbar.addWidget(self._zoom_combo)

        self._zoom_out_button = QPushButton("−", self)
        self._zoom_out_button.setToolTip("Уменьшить (Ctrl+-)")
        self._zoom_out_button.clicked.connect(self._zoom_out)
        toolbar.addWidget(self._zoom_out_button)
        self._zoom_in_button = QPushButton("+", self)
        self._zoom_in_button.setToolTip("Увеличить (Ctrl++)")
        self._zoom_in_button.clicked.connect(self._zoom_in)
        toolbar.addWidget(self._zoom_in_button)

        toolbar.addSeparator()
        self._act_fullscreen_tb = QAction("Во весь экран", self)
        self._act_fullscreen_tb.setCheckable(True)
        self._act_fullscreen_tb.triggered.connect(self._on_fullscreen_toggled)
        toolbar.addAction(self._act_fullscreen_tb)

        self._act_theme_tb = QAction("Тема", self)
        self._act_theme_tb.setToolTip("Переключить светлую/тёмную тему")
        self._act_theme_tb.triggered.connect(self._cycle_theme)
        toolbar.addAction(self._act_theme_tb)

    def _build_statusbar(self) -> None:
        status = QStatusBar(self)
        self.setStatusBar(status)
        self._status = status
        self._page_spin = QSpinBox(self)
        self._page_spin.setMinimum(1)
        self._page_spin.setPrefix("Стр. ")
        self._page_spin.valueChanged.connect(self._on_page_spin_changed)
        status.addWidget(self._page_spin)
        self._page_total_label = QLabel("/ 0", self)
        status.addWidget(self._page_total_label)
        self._doc_info_label = QLabel("", self)
        status.addWidget(self._doc_info_label, 1)

    def _build_actions(self) -> None:
        menubar = self.menuBar()
        file_menu = menubar.addMenu("Файл")
        act_open = QAction("Открыть…", self)
        act_open.setShortcut(QKeySequence("Ctrl+O"))
        act_open.triggered.connect(self.open_files_dialog)
        file_menu.addAction(act_open)
        act_close_tab = QAction("Закрыть вкладку", self)
        act_close_tab.setShortcut(QKeySequence("Ctrl+W"))
        act_close_tab.triggered.connect(self._close_current_tab)
        file_menu.addAction(act_close_tab)
        file_menu.addSeparator()
        self._recent_menu = file_menu.addMenu("Недавние файлы")
        file_menu.addSeparator()
        act_quit = QAction("Выход", self)
        act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        view_menu = menubar.addMenu("Вид")
        self._act_sidebar = QAction("Боковая панель миниатюр", self)
        self._act_sidebar.setCheckable(True)
        self._act_sidebar.setChecked(self._settings.sidebar_visible)
        self._act_sidebar.setShortcut(QKeySequence("F9"))
        self._act_sidebar.triggered.connect(self._on_sidebar_toggled)
        view_menu.addAction(self._act_sidebar)

        zoom_menu = view_menu.addMenu("Масштаб")
        for label, mode, zoom in ZOOM_PRESETS:
            action = QAction(label, self)
            action.triggered.connect(lambda _checked=False, m=mode, z=zoom: self._apply_zoom(m, z))
            zoom_menu.addAction(action)

        self._theme_actions: dict[str, QAction] = {}
        theme_menu = view_menu.addMenu("Тема")
        for name, label in (("dark", "Тёмная"), ("light", "Светлая"), ("system", "Системная")):
            action = QAction(label, self)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked=False, n=name: self.apply_theme(n))
            theme_menu.addAction(action)
            self._theme_actions[name] = action

        self._act_fullscreen = QAction("Во весь экран", self)
        self._act_fullscreen.setCheckable(True)
        # Без setShortcut: F11 вешается QShortcut'ом в _build_shortcuts —
        # шорткат менюбара не работает при скрытом менюбаре (fullscreen).
        self._act_fullscreen.triggered.connect(self._on_fullscreen_toggled)
        view_menu.addAction(self._act_fullscreen)

        nav_menu = menubar.addMenu("Навигация")
        # Стрелки/Home/End — оконные QShortcut в _build_shortcuts: шорткаты
        # действий менюбара не срабатывают, когда менюбар скрыт (fullscreen).
        nav_items = [
            ("Следующая страница", self._go_next),
            ("Предыдущая страница", self._go_previous),
            ("Первая страница", self._go_first),
            ("Последняя страница", self._go_last),
            ("Поиск по тексту", self._show_search),
        ]
        for label, slot in nav_items:
            action = QAction(label, self)
            if label == "Поиск по тексту":
                action.setShortcut(QKeySequence("Ctrl+F"))
            action.triggered.connect(slot)
            nav_menu.addAction(action)

        help_menu = menubar.addMenu("Справка")
        act_keys = QAction("Горячие клавиши", self)
        act_keys.triggered.connect(self._show_shortcuts)
        help_menu.addAction(act_keys)
        act_about = QAction("О программе", self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

    def _build_shortcuts(self) -> None:
        def add(sequence: str, slot) -> None:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)

        add("PageDown", self._go_next)
        add("PageUp", self._go_previous)
        add("Space", self._go_next)
        add("Right", self._go_next)
        add("Left", self._go_previous)
        add("Home", self._go_first)
        add("End", self._go_last)
        add("F11", lambda: self._on_fullscreen_toggled(not self._fullscreen))
        add("Ctrl++", self._zoom_in)
        add("Ctrl+=", self._zoom_in)
        add("Ctrl+-", self._zoom_out)
        add("Ctrl+0", lambda: self._apply_zoom("fit_page", 100.0))

    # --- тема -------------------------------------------------------------
    def apply_theme(self, name: str) -> None:
        self._settings.theme = name
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet_for(name))
        self._store.save()
        self._sync_theme_actions(name)

    def _sync_theme_actions(self, name: str) -> None:
        for key, action in self._theme_actions.items():
            action.setChecked(key == name)

    def _cycle_theme(self) -> None:
        current = resolve_theme(self._settings.theme)
        self.apply_theme("light" if current == "dark" else "dark")

    # --- вкладки / текущая вкладка -----------------------------------------
    def current_tab(self) -> DocumentTab | None:
        index = self.tabs.currentIndex()
        if index < 0:
            return None
        widget = self.tabs.widget(index)
        return widget if isinstance(widget, DocumentTab) else None

    def _show_tabs_or_welcome(self) -> None:
        if self.tabs.count() > 0:
            self._welcome.hide()
            self.tabs.show()
        else:
            self.tabs.hide()
            self._welcome.show()

    def _on_current_tab_changed(self, _index: int) -> None:
        self._show_tabs_or_welcome()
        tab = self.current_tab()
        if tab is not None:
            QTimer.singleShot(0, tab.refresh)
        self._sync_controls_from_tab()

    def _sync_controls_from_tab(self) -> None:
        tab = self.current_tab()
        self._page_spin.blockSignals(True)
        try:
            if tab is None or tab.document is None:
                self._page_spin.setRange(1, 1)
                self._page_spin.setValue(1)
                self._page_total_label.setText("/ 0")
                self._doc_info_label.setText("")
                self._zoom_combo.setCurrentText(ZOOM_PRESETS[0][0])
                self._zoom_combo.lineEdit().setCursorPosition(0)
                return
            count = tab.document.page_count
            self._page_spin.setRange(1, max(1, count))
            self._page_spin.setValue(tab.current_page + 1)
            self._page_total_label.setText(f"/ {count}")
            self._doc_info_label.setText(
                f"{tab.document.format_label} · {tab.document.title}"
            )
            self._zoom_combo.blockSignals(True)
            try:
                if tab.zoom_mode == "custom":
                    self._zoom_combo.setCurrentText(f"{int(tab.zoom)} %")
                elif tab.zoom_mode == "fit_width":
                    self._zoom_combo.setCurrentText(ZOOM_PRESETS[1][0])
                else:
                    self._zoom_combo.setCurrentText(ZOOM_PRESETS[0][0])
                # Курсор в начало: иначе lineEdit прокручивает текст и
                # первая буква («П» в «По размеру страницы») срезается.
                self._zoom_combo.lineEdit().setCursorPosition(0)
            finally:
                self._zoom_combo.blockSignals(False)
        finally:
            self._page_spin.blockSignals(False)

    # --- открытие файлов -----------------------------------------------------
    def open_files_dialog(self) -> None:
        start_dir = str(Path.home())
        if self._settings.recent:
            candidate = Path(self._settings.recent[0].path).parent
            if candidate.is_dir():
                start_dir = str(candidate)
        files, _selected = QFileDialog.getOpenFileNames(
            self, "Открыть документы", start_dir, FILE_DIALOG_FILTER
        )
        self.open_paths(files)

    def open_paths(self, paths) -> None:
        for raw in paths or []:
            path = Path(str(raw)).expanduser()
            if not path.is_absolute():
                path = Path.cwd() / path
            self.open_file(path)

    def open_file(self, path: Path) -> None:
        if not path.is_file():
            QMessageBox.warning(self, "Файл не найден", f"Файл не найден:\n{path}")
            self._settings.remove(str(path))
            self._refresh_recent_ui()
            self._store.save()
            return
        key = _norm(path)
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, DocumentTab):
                if widget.loading_path is not None and _norm(widget.loading_path) == key:
                    self.tabs.setCurrentIndex(index)
                    return
                if widget.document is not None and _norm(widget.document.path) == key:
                    self.tabs.setCurrentIndex(index)
                    return
        tab = DocumentTab(self.tabs)
        tab.set_sidebar_visible(self._settings.sidebar_visible)
        tab.page_changed.connect(lambda page, t=tab: self._on_page_changed(t, page))
        tab.zoom_changed.connect(lambda mode, zoom, t=tab: self._on_zoom_changed(t, mode, zoom))
        tab.set_loading(path)
        index = self.tabs.addTab(tab, f"{path.name} …")
        self.tabs.setTabToolTip(index, str(path))
        self.tabs.setCurrentIndex(index)
        self._show_tabs_or_welcome()
        self._sync_controls_from_tab()

        signals = self._load_signals
        task = _LoadTask(path, self._cache, signals)
        QThreadPool.globalInstance().start(task)

    def _on_document_loaded(self, path_text: str, document: object) -> None:
        if not isinstance(document, Document):
            return
        target_path = Path(path_text)
        key = _norm(target_path)
        found_tab: DocumentTab | None = None
        found_index = -1
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, DocumentTab) and widget.loading_path is not None and _norm(widget.loading_path) == key:
                found_tab = widget
                found_index = index
                break
        if found_tab is None:
            document.close()
            return
        position = self._settings.position_for(str(document.path))
        page = position.page if position else 0
        zoom_mode = position.zoom_mode if position else "fit_page"
        zoom = position.zoom if position else 100.0
        saved_query = found_tab.page_view.search_query()
        found_tab.loading_path = None
        found_tab.set_document(document, page=page, zoom_mode=zoom_mode, zoom=zoom)
        found_tab.page_view.set_search_query(saved_query)
        self.tabs.setTabText(found_index, document.title)
        self.tabs.setTabToolTip(found_index, str(document.path))
        self.setWindowTitle(f"TableViewer — {document.title}")
        self._settings.touch(str(document.path), page=found_tab.current_page,
                             zoom_mode=found_tab.zoom_mode, zoom=found_tab.zoom)
        self._store.save()
        self._refresh_recent_ui()
        if self.current_tab() is found_tab:
            self._sync_controls_from_tab()
        if document.warnings:
            self.statusBar().showMessage(document.warnings[0], 10000)

    # --- закрытие ------------------------------------------------------------
    def _close_tab_at(self, index: int) -> None:
        if not (0 <= index < self.tabs.count()):
            return
        widget = self.tabs.widget(index)
        self.tabs.removeTab(index)
        if isinstance(widget, DocumentTab):
            if widget.document is not None and widget.loading_path is None:
                self._settings.update_position(
                    str(widget.document.path), widget.current_page, widget.zoom_mode, widget.zoom
                )
                self._store.save()
            widget.close_document()
            widget.deleteLater()
        self._show_tabs_or_welcome()
        current = self.current_tab()
        if current is not None and current.document is not None:
            self.setWindowTitle(f"TableViewer — {current.document.title}")
        else:
            self.setWindowTitle("TableViewer")
        self._sync_controls_from_tab()

    def _close_current_tab(self) -> None:
        index = self.tabs.currentIndex()
        if index >= 0:
            self._close_tab_at(index)

    # --- навигация -------------------------------------------------------------
    def _go_next(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.next_page()

    def _go_previous(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.previous_page()

    def _go_first(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.goto_page(0)

    def _go_last(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.goto_page(tab.document.page_count - 1 if tab.document else 0)

    def _on_page_spin_changed(self, value: int) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.goto_page(value - 1)

    def _on_page_changed(self, tab: DocumentTab, page: int) -> None:
        if self.current_tab() is tab:
            self._page_spin.blockSignals(True)
            try:
                self._page_spin.setValue(page + 1)
            finally:
                self._page_spin.blockSignals(False)
            if tab.document is not None:
                self._doc_info_label.setText(f"{tab.document.format_label} · {tab.document.title}")
        self._schedule_save(tab)

    def _on_zoom_changed(self, tab: DocumentTab, mode: str, zoom: float) -> None:
        if self.current_tab() is tab:
            self._sync_controls_from_tab()
        self._schedule_save(tab)

    def _schedule_save(self, tab: DocumentTab) -> None:
        self._pending_save_tab = tab
        self._save_timer.start()

    def _flush_pending_save(self) -> None:
        tab = self._pending_save_tab
        self._pending_save_tab = None
        if tab is not None and tab.document is not None and tab.loading_path is None:
            self._settings.touch(str(tab.document.path), page=tab.current_page,
                                 zoom_mode=tab.zoom_mode, zoom=tab.zoom)
            self._store.save()
            self._refresh_recent_ui()

    # --- масштаб -----------------------------------------------------------------
    def _apply_zoom(self, mode: str, zoom: float) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.set_zoom(mode, zoom)

    def _zoom_in(self) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        base = tab.zoom if tab.zoom_mode == "custom" else 100.0
        tab.set_zoom("custom", base + 25.0)

    def _zoom_out(self) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        base = tab.zoom if tab.zoom_mode == "custom" else 100.0
        tab.set_zoom("custom", base - 25.0)

    def _on_zoom_combo_activated(self, text: str) -> None:
        self._apply_zoom_text(text)

    def _on_zoom_text_edited(self) -> None:
        self._apply_zoom_text(self._zoom_combo.currentText())

    def _apply_zoom_text(self, text: str) -> None:
        cleaned = text.strip().rstrip("%").strip()
        for label, mode, zoom in ZOOM_PRESETS:
            if text == label:
                self._apply_zoom(mode, zoom)
                return
        try:
            value = float(cleaned.replace(",", "."))
        except ValueError:
            self._sync_controls_from_tab()
            return
        self._apply_zoom("custom", max(50.0, min(300.0, value)))

    # --- боковая панель / полноэкранный режим --------------------------------------
    def _on_sidebar_toggled(self, checked: bool) -> None:
        self._settings.sidebar_visible = checked
        self._act_sidebar.setChecked(checked)
        self._act_sidebar_tb.setChecked(checked)
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, DocumentTab):
                widget.set_sidebar_visible(checked)
        self._store.save()

    def _on_fullscreen_toggled(self, checked: bool) -> None:
        if checked == self._fullscreen:
            return
        self._fullscreen = checked
        self._act_fullscreen.setChecked(checked)
        self._act_fullscreen_tb.setChecked(checked)
        tab = self.current_tab()
        if checked:
            self._pre_fullscreen_sidebar = self._settings.sidebar_visible
            self._search_was_visible = self.search_bar.isVisible()
            if tab is not None:
                tab.set_sidebar_visible(False)
            self.menuBar().hide()
            self._toolbar.hide()
            self.statusBar().hide()
            self.search_bar.hide()
            if self.tabs.count():
                self.tabs.tabBar().hide()
            self.showFullScreen()
        else:
            self.showNormal()
            self.menuBar().show()
            self._toolbar.show()
            self.statusBar().show()
            if getattr(self, "_search_was_visible", False):
                self.search_bar.show()
            if self.tabs.count():
                self.tabs.tabBar().show()
            if tab is not None:
                tab.set_sidebar_visible(self._pre_fullscreen_sidebar)
            if tab is not None:
                tab.refresh()
        # Фокус на текущую вкладку: иначе после скрытия тулбара/менюбара
        # фокус остаётся на невидимых виджетах, и стрелки не листают.
        focus_target = tab if tab is not None else self
        focus_target.setFocus(Qt.FocusReason.OtherFocusReason)

    def _exit_fullscreen(self) -> None:
        if self._fullscreen:
            self._on_fullscreen_toggled(False)

    # --- поиск ----------------------------------------------------------------------
    def _show_search(self) -> None:
        if self.current_tab() is None:
            return
        self.search_bar.show()
        self.search_bar.focus_input()
        if self.search_bar.query():
            self._do_find(True)

    def _hide_search(self) -> None:
        self.search_bar.hide()
        tab = self.current_tab()
        if tab is not None:
            tab.page_view.set_search_query("")
            tab.page_view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_search_text_changed(self, _text: str) -> None:
        tab = self.current_tab()
        if tab is not None and not self.search_bar.query():
            tab.page_view.set_search_query("")

    def _do_find(self, forward: bool) -> None:
        tab = self.current_tab()
        if tab is None or tab.document is None or tab.loading_path is not None:
            return
        query = self.search_bar.query()
        if not query:
            self.search_bar.set_count("")
            return
        same_query = query == self._last_search_query
        if forward:
            start = tab.current_page + (1 if same_query else 0)
        else:
            start = tab.current_page - (1 if same_query else 0)
        found = tab.document.find_text(query, start_page=start, forward=forward)
        self._last_search_query = query
        if found is None:
            self.search_bar.set_count("Не найдено")
            self.statusBar().showMessage(f"Текст «{query}» не найден в документе", 5000)
            return
        tab.goto_page(found)
        tab.page_view.set_search_query(query)
        if tab.document.page_count <= 400:
            total = tab.document.count_text(query)
            self.search_bar.set_count(f"Стр. {found + 1} · совпадений: {total}")
        else:
            self.search_bar.set_count(f"Стр. {found + 1}")

    # --- недавние файлы --------------------------------------------------------------
    def _rebuild_recent_menu(self) -> None:
        self._recent_menu.clear()
        recent = [r for r in self._settings.recent if Path(r.path).exists()]
        if not recent:
            action = QAction("(пусто)", self)
            action.setEnabled(False)
            self._recent_menu.addAction(action)
            return
        for entry in recent:
            label = Path(entry.path).name
            action = QAction(label, self)
            action.setToolTip(entry.path)
            action.triggered.connect(lambda _checked=False, p=entry.path: self.open_file(Path(p)))
            self._recent_menu.addAction(action)
        self._recent_menu.addSeparator()
        clear = QAction("Очистить список", self)
        clear.triggered.connect(self._clear_recent)
        self._recent_menu.addAction(clear)

    def _clear_recent(self) -> None:
        self._settings.recent = []
        self._store.save()
        self._refresh_recent_ui()

    def _refresh_recent_ui(self) -> None:
        self._rebuild_recent_menu()
        self._recent_list.clear()
        for entry in self._settings.recent:
            if not Path(entry.path).exists():
                continue
            item = QListWidgetItem(entry.path)
            item.setData(Qt.ItemDataRole.UserRole, entry.path)
            self._recent_list.addItem(item)

    def _on_recent_item_activated(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self.open_file(Path(str(path)))

    # --- справка ------------------------------------------------------------------------
    def _show_about(self) -> None:
        QMessageBox.information(
            self,
            "О программе",
            f"TableViewer {__version__}\n\n"
            "Лёгкий read-only просмотрщик документов: PDF, PPTX и другие "
            "презентации, DOCX, XLSX, CSV, TXT, Markdown, RTF, изображения и CBZ.\n\n"
            "Файлы не изменяются и не блокируются на запись: офисные документы "
            "при наличии LibreOffice конвертируются из копии в кэше "
            "(%TEMP%\\SumatraCombain), без LibreOffice используется встроенный "
            "текстовый разбор.\n"
            "Функции печати в приложении нет.",
        )

    def _show_shortcuts(self) -> None:
        QMessageBox.information(
            self,
            "Горячие клавиши",
            "Открыть файлы — Ctrl+O\n"
            "Закрыть вкладку — Ctrl+W\n"
            "Следующая / предыдущая страница — → / ←, PageDown / PageUp, Пробел\n"
            "Первая / последняя страница — Home / End\n"
            "Поиск по тексту — Ctrl+F\n"
            "Боковая панель — F9\n"
            "Во весь экран — F11, выход — Esc\n"
            "Масштаб — Ctrl+«+», Ctrl+«−», Ctrl+«0» (по размеру страницы), Ctrl+колесо мыши\n\n"
            "Печати нет ни в меню, ни по горячим клавишам.",
        )

    # --- события окна ----------------------------------------------------------------------
    def showEvent(self, event) -> None:  # noqa: N802 - API Qt
        super().showEvent(event)
        if not self._initial_opened:
            self._initial_opened = True
            if self._initial_paths:
                paths = list(self._initial_paths)
                self._initial_paths = []
                QTimer.singleShot(0, lambda: self.open_paths(paths))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - API Qt
        if event.key() == Qt.Key.Key_Escape:
            if self._fullscreen:
                self._exit_fullscreen()
                return
            if self.search_bar.isVisible():
                self._hide_search()
                return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - API Qt
        if self._has_supported_files(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - API Qt
        if self._has_supported_files(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - API Qt
        paths = self._paths_from_mime(event)
        if paths:
            self.open_paths(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    @staticmethod
    def _paths_from_mime(event) -> list[str]:
        mime = event.mimeData()
        if not mime.hasUrls():
            return []
        result: list[str] = []
        for url in mime.urls():
            if url.isLocalFile():
                result.append(url.toLocalFile())
        return result

    def _has_supported_files(self, event) -> bool:
        return any(
            Path(p).suffix.lower() in SUPPORTED_EXTENSIONS
            for p in self._paths_from_mime(event)
        )

    def closeEvent(self, event) -> None:  # noqa: N802 - API Qt
        self._flush_pending_save()
        if not self._fullscreen:
            self._settings.window_width = max(640, self.width())
            self._settings.window_height = max(420, self.height())
        tab = self.current_tab()
        if tab is not None:
            self._settings.sidebar_visible = tab.sidebar.isVisible()
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, DocumentTab):
                widget.close_document()
        self._cache.cleanup_session()
        self._store.save()
        super().closeEvent(event)
