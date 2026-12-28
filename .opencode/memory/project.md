# apps-opener — память проекта

## Суть
Учебное Windows-приложение на Python: список установленных приложений с галочками. **СТАРТ** запускает только выбранные приложения, **СТОП** закрывает только отмеченные запущенные. Qt-интерфейс основной; Tkinter остаётся запасным (`--ui tk`) до решения на шаге 19.

## Стек
Python 3.14, PySide6-Essentials 6.12.1, psutil 7.2.2, pywin32 312, Tkinter (`ttk`) — запасной UI. Зависимости — `requirements.txt`; окружение — `.venv`.

## Структура
- `main.py` — точка входа, DPI-awareness, `--ui qt|tk` (`qt` по умолчанию), `--fresh` (временный профиль без чтения/записи реальных settings/apps/cache), `--profile`.
- `gui_qt.py` — Qt UI: `AppTableModel`, таблица/delegate, шапка (включая кнопки `?` и шестерёнки), фильтры, нижний бар, pop-up «Журнал/Сводка», диалоги (`HelpDialog`, `SettingsDialog`, профили, запущенные), `HOTKEY_ENTRIES`/`help_html()` и `refresh_texts()`; без бизнес-логики.
- `ui/` — визуальный слой: `theme.py` (токены, тёмная тема, QSS), `icons.py`, `app_icons.py` (иконки приложений, LRU), `widgets.py` (чипы, сводка, капсулы).
- `gui.py` — запасной Tkinter-UI; не развивается.
- `controller.py` — состояние и сценарии: СТАРТ/СТОП, dry-run, статусы, сортировка, поиск, профили (`Profile` с `close_mode`, `plan_profile`/`plan_draft_profile`/`run_profile`, CRUD, очистка id), фоновый снимок процессов, `prefill_from_cache()`, `_SettingsWriter` (коалесценция `settings.json` при `deferred_saves=True`, `schedule_settings_save`/`flush_settings`).
- `app_control.py` — модель приложения (`AppInfo`, `icon_path`), запуск/закрытие, защита (`close_app(..., allow_locked=...)`, `_close_allowed(..., ignore_lock=...)`), планировщики действий (`plan_profile_actions` с `close_mode`), `snapshot_query`/Toolhelp-снимок.
- `discovery.py` — источники приложений, фильтрация, дедупликация, кэш (`CACHE_VERSION = 14`).
- `elevation.py` — запуск с повышением прав (UAC-помощник).
- `i18n.py` — локализация `ru`/`en`: `tr`, `trn`, `set_language`, `configure`, `resolve_language` (`system`), override-файл `%APPDATA%\apps-opener\strings_override.tsv`, валидация плейсхолдеров; `locales/ru.tsv` (из `docs/strings.tsv` через `tools/build_locales.py`) и `locales/en.tsv`; `gui_qt.refresh_texts()` пересчитывает строковые константы модуля.
- `storage.py` — `apps.json`, `settings.json`, кэш; `UI_DEFAULTS`, `SETTINGS_SCHEMA_VERSION = 8`, `COLUMN_WIDTH_DEFAULTS` (50/120/320/600), `DIALOG_SIZE_DEFAULTS` (settings 940×480, profile_editor 700×400, profile_picker 780×440, running_apps 840×480, help 640×560), `SMALL_COLUMN_WIDTH_DEFAULTS` (50/200/440, window 240), `MAIN_WINDOW_*` (1280×720, min 760×560 — единый источник для gui_qt через controller), `normalize_dialog_sizes()`, `normalize_small_column_widths()` / `small_column_widths`, `column_widths_custom`, `PROFILE_CLOSE_MODES`/`DEFAULT_PROFILE_CLOSE_MODE`, миграции `close_unselected` → `close_mode`, умолчания и сброс раскладки при схеме <8.
- `assets/icons/` — SVG статусов, действий, `help.svg`, fallback `app.svg`.
- `perf.py` — лёгкие тайминги `--profile`.
- `tests/` — unittest (Qt через `QT_QPA_PLATFORM=offscreen`); `tests/test_perf.py` — бюджеты на 500 приложениях (`APP_OPENER_PERF_REPORT=1`); `tests/test_strings.py` — формат `docs/strings.tsv`, каталоги `locales/ru.tsv`/`en.tsv`, `i18n` (fallback, `trn`, override, плейсхолдеры); `HotkeysTest` в `test_gui_qt.py` — S8 (список клавиш, справка, настройки, диалоги).
- `locales/` — встроенные каталоги `ru.tsv` (из `docs/strings.tsv` через `tools/build_locales.py`) и `en.tsv`; override-файл пользователя — `%APPDATA%\apps-opener\strings_override.tsv`.
- `docs/strings.tsv` — каталог пользовательских строк (UTF-8 BOM, ключи стабильны, колонка «ваш вариант»); `docs/ARCHITECTURE.md` — архитектура и раздел 13 «Быстродействие»; `docs/UI.md` — подробное состояние UI; `docs/design/` — утверждённый макет.

## Текущее состояние
Шаги 15.5–16.5b, 17, S1–S8 сделаны. S8 (2026-12-28, не закоммичено): фиксированный набор `HOTKEY_ENTRIES` (`Ctrl+Z/Y`, `Ctrl+F`, `Esc`, `F2`, `Enter`, `F5`, `Space`, `Ctrl+A`, `F1`, `Ctrl+,`, а также `Ctrl+L/H`, `Ctrl+Shift+A`, `Delete`), `HelpDialog` (`QTextBrowser#helpBrowser`, `help_html()`) с кнопкой `?` (`helpButton`, `help.svg`) слева от шестерёнки и по `F1`, секция «Горячие клавиши» (`hotkey_labels`) в `SettingsDialog`, `F5`/`Ctrl+,` — оконные шорткаты главного окна, `SearchField` `Esc` очищает запрос до закрытия диалога, `Ctrl+F` в пикере и `RunningAppsDialog`, `CheckableTable`: `Space` переключает текущую строку, `Enter` передаётся кнопке по умолчанию; `DIALOG_SIZE_DEFAULTS["help"]` (640×560); `docs/strings.tsv` — 543 строки. S7 (коммит `bb67a74`): локализация `ru`/`en` (`i18n.py`, `locales/ru.tsv`/`en.tsv`, `tools/build_locales.py`), все пользовательские литералы на `tr`/`trn`, `gui_qt.refresh_texts()`, выбор языка в настройках с подсказкой о перезапуске (без live-перевода), override `%APPDATA%\apps-opener\strings_override.tsv` (2/5 колонок, валидация плейсхолдеров, temp при `--fresh`), редактор текстов отложен по решению пользователя. S6 (коммит `6870196`): группы источников `shortcuts`/`registry`/`uwp`/`portable` (`discovery.SCAN_SOURCE_KEYS`, `discover_apps(config, sources)`, `load_or_discover(force, sources)`, `has_cache()`), `settings.json → scan_sources` (`SCAN_SOURCE_DEFAULTS`, `normalize_scan_sources`), `ui.language`/`ui.theme`, `controller.scan_sources()/set_scan_sources()/is_first_run/busy_reason/busy_hides_rows/icon_cache_dir()`, `ChoiceCard` и `FirstRunWindow` (онбординг 720×740: 2×2 карточки возможностей → язык/тема → источники, `WizardDots`, «Назад»/«Далее»/«Начать»), `main.first_run_sources()` возвращает `scan_sources`/язык/тему, секция «Сканирование» в `SettingsDialog` без диалогов, `BusyOverlay` по центру `table.viewport()` вместо полосы `busyProgress`, предзагрузка всех иконок под оверлеем (`_start_icon_preload`, бюджет 7 мс/тик) и дисковый PNG-кэш `icons_cache/` (`AppIconCache(cache_dir=...)`, в `.gitignore`). S5 (коммит `23ab0e0`): `docs/strings.tsv`. S4b (коммиты `df41ebf`, `7aa5586`): единый порядок меню, зеркальные статусы и контурные иконки, «•••» только по наведению, сортировка без пересчёта по статусам. S4a (коммиты `fc317a5`, `84ff14b`): `SearchField`, видимость колонок во всех таблицах, нейтральный заголовок «Выбор», курсоры, стабильная горизонтальная прокрутка, общий каркас диалогов. S3 (коммиты `104c506`, `d870384`): умолчания 1280×720, колонки 50/120/320/600, `show_path=false`, диалоги 940×480 / 700×400 / 780×440 / 840×480, малые таблицы 50/200/440, `SETTINGS_SCHEMA_VERSION=8`, сброс оформления; S1 (`fae8694`) — `close_mode`; S2 (`5f1b2c9`) — `security.allow_close_system_protected=false`, `CACHE_VERSION=14`. Далее по плану — дизайн 18.0a/b и 18a–e, лаунчер 18.5, релиз 19, perf-аудит 20. Подробности — `plan.md`, свежие факты — `handoff.md`, причины — `decisions.md`.

## Команды
```powershell
.\.venv\Scripts\python.exe -m py_compile main.py gui.py gui_qt.py discovery.py app_control.py
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v   # долго: лучше классами
.\.venv\Scripts\python.exe main.py                            # Qt
.\.venv\Scripts\python.exe main.py --profile                  # тайминги в stderr
.\.venv\Scripts\python.exe main.py --ui tk                    # запасной Tk
$env:QT_QPA_PLATFORM="offscreen"; .\.venv\Scripts\python.exe -m unittest tests.test_perf -v
```

## Инварианты
- `gui_qt.py` и `ui/` не импортируют `discovery`, `storage`, `apply_actions`, `running_process_snapshot` — только контроллер и модели представления.
- В Qt psutil только через `controller.request_snapshot()` и событие `snapshot`; синхронный `refresh_snapshot()` — для Tk/тестов. COM в фоне: `CoInitialize`/`CoUninitialize`.
- Закрываются только приложения управляемого списка; никогда — свои PID/родители, OpenCode, `PROTECTED_PROCESSES`, `never_close_processes`, консоли (правила действуют до S2). Родство — по имени (8 символов) **и** папке. Один exe с разными аргументами — одна группа закрытия и отдельные строки статуса. Защита монотонна. Скрытые не участвуют в массовых сценариях главной таблицы без явного выбора, но в профиле участвуют по режиму/списку. Профиль игнорирует пользовательский `locked`, но уважает системную `protected`.
- Массовые статусы — одним вызовом контроллера; состояние и действия не дублируются; удаление ручной записи — с подтверждением.
- Цвета/отступы/шрифты — только из `ui/theme.py`; литералы цветов в `gui_qt.py` запрещены. Новые иконки — в `assets/icons/` (без `QIcon.fromTheme`).
- Статусы/профили/UI — в `settings.json` (`app_state`, `profiles`, `ui`), не в `apps.json` и не в git. При изменении `AppInfo`/правил защиты повышать `CACHE_VERSION`.
- Пользовательские строки — в `docs/strings.tsv`; ключи стабильны, правки в колонке «ваш вариант» не теряются при дополнении каталога, формат проверяет `tests/test_strings.py`.
- Горячие клавиши фиксированы (`HOTKEY_ENTRIES` в `gui_qt.py`; переназначение не делать без решения); полный список — в справке (`F1`/`?`) и настройках; в модальных диалогах оконные шорткаты главного окна не срабатывают, у диалогов свои `Enter`/`Esc`/`Ctrl+F`/`F5`/`Space`.
- Tkinter не развивается: новые функции только в Qt. Зависимости без подтверждения не добавлять.
- Быстродействие (16.5a/b сделаны 2026-12-24; шаг 20 — после 17–19): главный поток ≤ 8–10 мс/действие; старт с таблицей ~0.6–1.0 с; снимок < 8 мс; 20 кликов/фильтров без задержки > ~30 мс. `deferred_saves=True` и `_SettingsWriter`; `fit_columns` только по смене списка/видимости; поиск debounce 140 мс; снимок в фоне 12 с; иконки — idle-прогрев и LRU 768; сводка ленивая (скрыта — только `_plan_dirty`); выбор/сортировка сохраняются с debounce (`_selection_save_timer` 250 мс, `_sort_apply_timer` 60 мс) с flush на операциях/закрытии. Подробности — `docs/ARCHITECTURE.md` раздел 13.

Полные правила — `AGENTS.md`; протоколы и детали — `docs/ARCHITECTURE.md`, `docs/UI.md`.
