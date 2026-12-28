# TableViewer

[![Release](https://github.com/Demiyanvp/Table-viewer/actions/workflows/release.yml/badge.svg)](https://github.com/Demiyanvp/Table-viewer/actions/workflows/release.yml)

Лёгкий нативный просмотрщик документов для Windows в духе SumatraPDF:
один «комбайн» для презентаций, документов, таблиц, текста, картинок и комиксов,
с вкладками, миниатюрами, поиском и масштабом — **только чтение и без функции печати**.
Итоговый артефакт — автономный `TableViewer.exe` (PyInstaller onefile)
и установщик Inno Setup, без веб-технологий.

![TableViewer: PDF с боковой панелью миниатюр](assets/screenshot.png)

Версия 1.0.5 · Файловая версия .exe: **1.0.5.0** · Windows 10/11 x64

Что нового в 1.0.5: кнопки перелистывания подписаны текстом
(«Предыдущая»/«Следующая») вместо голых треугольников. В 1.0.4: чёткая
картинка на 4K и HiDPI (школьные доски с
масштабом Windows 125–150%): страницы и миниатюры рендерятся с учётом
devicePixelRatio, встроенный рендер PPTX в 3840px; перелистывание
стрелками и F11 работают в полноэкранном режиме. В 1.0.3: иконка
приложения на панели задач и в заголовке окна (явная иконка окна +
AppUserModelID + упрощённый читаемый вариант для мелких размеров
16–32px). В 1.0.2: выбранная миниатюра больше не
окрашивается в розово-бордовый цвет системного акцента Windows (явный
Selected-вариант иконки миниатюры); встроенный рендер слайдов PPTX
в разрешении 2560px — чётче при масштабе выше 100%. В 1.0.1 добавлено
заметное выделение активной вкладки и выбранной миниатюры (акцентная
полоса/рамка, жирный текст).

## Форматы и пайплайн рендера

| Форматы | Как отображается |
|---|---|
| `.pdf` | Нативный быстрый рендер PyMuPDF с LRU-кэшем и предзагрузкой соседних страниц; текстовый слой для поиска |
| `.pptx`, `.ppt`, `.odp`, `.docx`, `.doc`, `.odt`, `.xlsx`, `.xls`, `.ods` | Сначала локальный LibreOffice headless конвертирует **копию** файла в PDF в кэше `%TEMP%\SumatraCombain` (точный вид слайдов/листов), оригинал не затрагивается. Если LibreOffice нет — встроенный разбор: PPTX рендерится собственными силами (фон, фигуры, текст, таблицы и картинки слайдов — приближение без точных тем/шрифтов LibreOffice), DOCX/ODT/ODP/XLSX через разбор ZIP+XML, устаревшие DOC/PPT/XLS — извлечение читаемых строк |
| `.txt`, `.csv`, `.tsv` | Текст постранично; кодировки UTF-8/UTF-16/CP1251; CSV с автоопределением разделителя (`,`/`;`/Tab/`\|`) |
| `.md` | Лёгкий Markdown-рендер (заголовки, списки, код, жирный/курсив) в обычном текстовом виджете Qt, без браузера |
| `.rtf` | Собственный RTF-парсер в текст |
| `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.gif`, `.tif`, `.tiff`, `.ico`, `.svg` | Картинки через Qt (SVG — QSvgRenderer), запасной декодер — Pillow |
| `.cbz` | ZIP-архив комикса: страница на изображение, естественная сортировка (1, 2, … 10) |

Подробнее об ограничениях — в разделе [Ограничения](#ограничения).

## Быстрый старт

1. Скачайте из релиза v1.0.5 установщик `TableViewer-Setup-1.0.5.exe`
   (ставит программу в `%LOCALAPPDATA%\Programs\TableViewer` без прав администратора,
   опционально создаёт ярлык и сопоставляет форматы файлов с TableViewer) —
   или портативный `TableViewer.exe` (или `.zip` + `SHA256SUMS.txt`), установка не требуется.
2. Запустите установщик или сам .exe.
3. Перетащите файлы в окно, откройте через **Файл → Открыть** (`Ctrl+O`) или запустите так:

```bat
TableViewer.exe "D:\Презентации\отчёт.pptx" "D:\Документы\readme.pdf"
```

Для ассоциации форматов при портативном запуске: правый клик на файле →
«Открыть с помощью» → «Выбрать другое приложение» → `TableViewer.exe`
(при необходимости — «Всегда»). Установщик делает это сам (галочка
«Ассоциации файлов» на этапе задач). Несколько аргументов командной
строки открываются несколькими вкладками.

Проверка скачанного файла (PowerShell):

```powershell
Get-FileHash .\TableViewer.exe -Algorithm SHA256
# сверьте со строкой TableViewer.exe в SHA256SUMS.txt
```

Файл не подписан цифровой подписью, поэтому SmartScreen может показать
предупреждение при первом запуске — сверьте SHA256.

### LibreOffice (рекомендуется для PPTX/DOCX/XLSX)

Для 100%-точного вида презентаций и офисных документов установите
[LibreOffice](https://www.libreoffice.org/) 7.x+. Приложение ищет
`soffice`/`libreoffice` в `PATH`, а на Windows также
в `Program Files\LibreOffice\program\soffice.exe` (и x86-вариант).
Конвертация идёт в тихом headless-режиме из копии файла в
`%TEMP%\SumatraCombain\session-…`; каталог удаляется по закрытии приложения,
устаревшие каталоги старше 7 дней чистятся при старте.

Без LibreOffice приложение не падает: включается встроенный текстовый разбор,
доступны чтение и поиск по тексту, но теряются оформление, картинки и точная
разбивка на страницы/слайды (для PPTX постраничная структура слайдов сохраняется).

## Интерфейс и горячие клавиши

| Действие | Как |
|---|---|
| Открыть файлы | `Ctrl+O`, кнопка на тулбаре, drag-and-drop в окно, аргументы командной строки |
| Закрыть вкладку | `Ctrl+W` или крестик на вкладке |
| Следующая / предыдущая страница или слайд | `→` / `←`, `PageDown` / `PageUp`, Пробел, кнопки ◀ ▶, колесо мыши |
| Перейти к странице | Поле «Стр.» в статус-баре, первая/последняя — `Home` / `End` |
| Боковая панель миниатюр | Кнопка «Панель», `F9`; миниатюры генерируются лениво, текущая подсвечена |
| Поиск по тексту | `Ctrl+F`, панель снизу: вперёд/назад, счётчик совпадений, `Esc` — закрыть |
| Масштаб | «По размеру страницы», «По ширине страницы», 50–300 % (комбобокс, кнопки −/+, `Ctrl++`, `Ctrl+-`, `Ctrl+0`, `Ctrl+колесо`) |
| Во весь экран | `F11` или кнопка; выход — `Esc`/`F11` (панели и вкладки скрываются) |
| Тема | Меню «Вид → Тема»: тёмная / светлая / системная, или кнопка «Тема» на тулбаре |
| Недавние файлы и позиция чтения | Меню «Файл → Недавние файлы»; страница/слайд и масштаб восстанавливаются при повторном открытии |

Настройки и история хранятся локально в `%APPDATA%\TableViewer\settings.json`
(тема, геометрия окна, недавние файлы, позиция чтения). Вкладки можно
перетаскивать, у текстовых страниц доступно выделение и копирование текста.

## Read-only и отсутствие печати

- В приложении **нет** печати: ни пункта меню, ни кнопки, ни сочетания
  клавиш, ни вызовов API печати Qt (`QtPrintSupport` не импортируется);
  дымовой тест проверяет отсутствие этих символов в исходниках.
- Документы открываются только для чтения: текстовые поля read-only,
  исходные файлы не перезаписываются. PDF открывается из потока байтов,
  офисные файлы конвертируются из копии в кэше — оригинал не блокируется
  на запись и может правиться другими программами параллельно.
- Контекстные меню на страницах минимальны (для текста — только «Копировать»).

## Сборка из исходников

Требуется Python 3.10+ (рекомендуется 3.12), на Windows — 64-битный.

```bat
:: Windows (PowerShell)
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r requirements-build.txt

:: Запуск из исходников
$env:PYTHONPATH = "src"
python main.py "path\to\file.pptx"

:: Сборка итогового .exe -> dist\TableViewer.exe
python build_exe.py
```

```bash
# Linux/macOS (для проверки; релизный .exe собирается на windows-latest)
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-build.txt
PYTHONPATH=src python main.py file.txt
python build_exe.py   # dist/TableViewer (без расширения вне Windows)
```

Точная команда PyInstaller, которую выполняет `build_exe.py` на Windows:

```bat
pyinstaller --onefile --windowed --clean --noconfirm ^
  --name TableViewer --paths src ^
  --icon assets\tableviewer.ico --version-file version_info.txt ^
  --collect-all pymupdf ^
  --hidden-import tableviewer.app --hidden-import tableviewer.main_window ^
  --hidden-import pptx --hidden-import docx --hidden-import openpyxl --hidden-import PIL ^
  main.py
```

- `version_info.txt` задаёт метаданные .exe: FileVersion/ProductVersion =
  `1.0.5.0`, CompanyName/ProductName = `TableViewer` (синхронны с
  `src/tableviewer/__init__.py` — workflow проверяет совпадение с тегом).
- `--paths src` и запуск через корневой `main.py` решают вопрос путей
  пакетов и в dev-режиме, и внутри onefile (ресурсная папка PyInstaller);
  собственных внешних ресурсных файлов у приложения нет — иконка вшивается
  флагом `--icon`, стили тем лежат в коде.
- CLI проверки после сборки: `TableViewer.exe --help`, `--version`,
  `--self-check` (импорты PySide6/PyMuPDF/pptx/docx/openpyxl/Pillow).

#### Установщик (Inno Setup)

```bat
choco install innosetup -y
iscc /DAppVersion=1.0.5 packaging\TableViewer.iss
:: результат: dist\installer\TableViewer-Setup-1.0.5.exe
```

Скрипт — [`packaging/TableViewer.iss`](packaging/TableViewer.iss): per-user
установка без администратора, ярлыки в меню «Пуск»/на рабочем столе
(опционально), регистрация ассоциаций форматов в HKCU и удаление через
«Программы и компоненты». В релизе workflow собирает установщик тем же
скриптом и прикрепляет его ассетом рядом с портативным .exe.

### Тесты и линтер

```bash
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
python -m compileall -q src tests main.py build_exe.py scripts
ruff check src tests main.py build_exe.py scripts
```

Дымовой набор (21 тест) проверяет версии/CLI, отсутствие API печати,
консистентность скрипта установщика и workflow,
загрузчики TXT/CSV(CP1251)/MD/RTF/PDF/PNG/CBZ, встроенные парсеры
DOCX/ODT/PPTX/XLSX, сквозное открытие PPTX, настройки, очистку кэша
`%TEMP%\SumatraCombain` и открытие файла в главном окне без дисплея.

## Структура проекта

```
.
├── main.py                     # точка входа (dev-запуск и PyInstaller)
├── build_exe.py                # сборка onefile .exe (PyInstaller)
├── version_info.txt            # метаданные .exe (версия 1.0.5.0)
├── requirements.txt            # PySide6, PyMuPDF, python-pptx/docx, openpyxl, Pillow
├── requirements-build.txt      # + PyInstaller, ruff, PyYAML
├── pyproject.toml              # метаданные пакета, конфиг ruff
├── assets/                     # иконка (.ico/.png/.svg), скриншот
├── scripts/make_icon.py        # генерация иконки из векторной идеи
├── packaging/TableViewer.iss   # Inno Setup: установщик TableViewer-Setup-<версия>.exe
├── src/tableviewer/
│   ├── __init__.py             # __version__ = "1.0.5" (без импорта Qt)
│   ├── __main__.py             # --help/--version/--self-check до GUI
│   ├── app.py                  # QApplication, тема, запуск
│   ├── main_window.py          # вкладки, меню, поиск, масштаб, recent, drag-and-drop
│   ├── widgets.py              # PageView (рендер страниц), панель миниатюр, SearchBar
│   ├── documents.py            # единая модель документа и загрузчики форматов
│   ├── office.py               # LibreOffice headless -> PDF (копия в кэше)
│   ├── fallback.py             # встроенные парсеры PPTX/DOCX/ODT/ODP/XLSX/DOC/PPT/XLS
│   ├── pptx_render.py          # встроенный рендер слайдов PPTX (без LibreOffice)
│   ├── textutil.py             # кодировки (UTF-8/16, CP1251), RTF, Markdown
│   ├── cache.py                # %TEMP%\SumatraCombain, %APPDATA%\TableViewer, LRU-кэш страниц
│   ├── settings.py             # settings.json: тема, recent, позиция чтения
│   └── themes.py               # тёмная/светлая темы (QSS)
├── tests/test_smoke.py         # unittest smoke-тесты (без pytest)
└── .github/workflows/release.yml
```

## Релиз v1.0.5 через GitHub Actions

Workflow [`.github/workflows/release.yml`](.github/workflows/release.yml)
запускается по тегу `v*` или вручную (`workflow_dispatch`) на `windows-latest`:

1. Устанавливает зависимости, проверяет, что тег совпадает с версией пакета,
   гоняет `compileall`, `ruff` и smoke-тесты.
2. Собирает `TableViewer.exe` (`--onefile --windowed`, иконка, version-info 1.0.5.0)
   и установщик `TableViewer-Setup-<версия>.exe` (Inno Setup, `packaging/TableViewer.iss`).
3. Проверяет артефакты: существуют, не пустые (>1 МБ), FileVersion =
   `<версия>.0` (для v1.0.5 — `1.0.5.0`), запускает `--version`, `--help`,
   `--self-check` замороженного .exe и требует код выхода 0.
4. Складывает в `dist` архив `TableViewer-<тег>-windows-x64.zip` (.exe + README)
   и `SHA256SUMS.txt` (включая установщик), загружает их как workflow-артефакт и публикует
   GitHub Release через `gh release create` / `gh release upload`
   с правами `contents: write`, прикрепляя `.exe`, установщик, `.zip` и `SHA256SUMS.txt`
   (после загрузки workflow проверяет состав ассетов релиза и падает,
   если хоть одного файла нет). При ручном запуске с несуществующим
   тегом `gh release create` создаст тег на выбранном коммите.

### Публикация релиза командами

> Перед постановкой тега код должен быть в коммите, который вы публикуете
> (обычно — вливания ветки в `main`). Тег нельзя «передвинуть» простой
> перестановкой без удаления (`git tag -d v1.0.5` + `git push origin :refs/tags/v1.0.5`),
> а релиз, созданный под тегом, может помешать; проверяйте внимательно.

```bash
# 1) Свежий клон и код в main (или в своей ветке — см. ручной запуск ниже)
git clone https://github.com/Demiyanvp/Table-viewer.git
cd Table-viewer
git checkout main && git pull

# 2) Тег и push — это запустит workflow сборки и публикации релиза
git tag -a v1.0.5 -m "TableViewer v1.0.5"
git push origin v1.0.5

# 3) Наблюдаем за workflow и проверяем релиз
gh run list --workflow release.yml --limit 3
gh run watch
gh release view v1.0.5 --json tagName,name,assets
```

Альтернатива без локального тега: GitHub → **Actions → Release → Run workflow**,
выбрать ветку с кодом, в поле `tag` оставить `v1.0.5` — workflow создаст тег
и релиз сам.

### Права, которые стоит проверить в репозитории

- **Settings → Actions → General → Workflow permissions**: должно быть
  «Read and write permissions» (иначе заданный в workflow `contents: write`
  не сработает и публикация упадёт с 403). Либо явный блок `permissions`
  в workflow переопределяет значение для этой работы — он уже задан.
- Токен `GITHUB_TOKEN` не нужно создавать вручную: GitHub выдаёт его
  автоматически на каждый запуск (секрет `secrets.GITHUB_TOKEN` в workflow).
- Если релиз собирает личный PAT через fork/PR — для `workflow_dispatch`
  и тегов нужен токен с правом **Contents: Read and write** на репозиторий.

## Ограничения

- **LibreOffice необязателен, но желателен** для PPTX/DOCX/XLSX/ODT/ODP:
  без него включается встроенный разбор (PPTX — собственный рендер слайдов:
  фон, фигуры, текст, таблицы, картинки; DOCX/ODT/ODP/XLSX — текст и таблицы
  без оформления; для старых .doc/.ppt/.xls извлекаются только читаемые строки).
  Установка LibreOffice не входит в .exe — это внешняя зависимость (~300 МБ).
- Поиск (`Ctrl+F`) работает там, где есть текстовый слой. Сканированные PDF
  и изображения не распознаются (OCR в v1.0.5 нет): поиск по ним не найдёт текст.
- `.ppt` (бинарный PowerPoint 97-2003) и `.doc` без LibreOffice показывают
  только извлечённые строки текста. Рекомендуется конвертировать такие файлы
  в .pptx/.docx или установить LibreOffice.
- Один .exe на PyInstaller onefile — относительно большой и медленный первый
  старт (распаковка в TEMP); файл не подписан (SmartScreen, возможны ложные
  срабатывания антивирусов).
- SVG рендерится QSvgRenderer: сложная SVG-графика (фильтры, внешние шрифты)
  может отличаться от браузерной.
- Нет редактирования, аннотаций и печати — это осознанный read-only просмотрщик.

## Чек-лист ручного теста

- [ ] Открыть `.pptx`: слайды видны с оформлением — точно (с LibreOffice) или
      приближённо, но с фоном/фигурами/текстом (без него); миниатюры не
      накладываются после добавления файла, стрелки листают слайды.
- [ ] Открыть `.pdf` (несколько страниц): соседние страницы предзагружаются,
      миниатюры появляются, переход по номеру в статус-баре работает.
- [ ] Открыть `.docx` и `.xlsx`: страницы/листы читаемы, таблица не «разъехалась».
- [ ] Открыть `.txt` в CP1251, `.csv`, `.md`, `.rtf`: кириллица без кракозябр.
- [ ] Открыть `.png` и `.cbz`: картинки на весь экран страницы, страницы CBZ в порядке.
- [ ] Drag-and-drop нескольких файлов сразу; переключение вкладок `Ctrl+Tab`/мышью,
      закрытие вкладки крестиком и `Ctrl+W`.
- [ ] Масштаб: Fit Page, Fit Width, 50% и 300%, `Ctrl+колесо`; колесо мыши скроллит.
- [ ] Поиск `Ctrl+F` по PDF и по PPTX без LibreOffice: находится и подсвечивается.
- [ ] `F9` прячет/показывает панель; `F11` — во весь экран, `Esc` выходит.
- [ ] Перезапуск: недавние файлы и позиция чтения (страница + масштаб) восстановились,
      тема сохранилась.
- [ ] Оригинал файла можно открыть в редакторе и сохранить **пока он открыт**
      в TableViewer (дата изменения исходника при просмотре не меняется).
- [ ] Печати нет: в меню «Файл» нет пункта печати, на тулбаре нет кнопки печати,
      `Ctrl+P` ничего не делает, контекстное меню страницы не содержит печати.
- [ ] CLI: `TableViewer.exe --version` печатает `TableViewer 1.0.5`, `--help` работает.

## Лицензия

MIT — см. [LICENSE](LICENSE).
