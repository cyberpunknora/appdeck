# AppDeck (репозиторий apps-opener) — память проекта

## Суть
Windows-приложение на Python: список установленных приложений с галочками. **СТАРТ** запускает только выбранные, **СТОП** закрывает только отмеченные запущенные. Релиз 1.0.0 на GitHub: `https://github.com/cyberpunknora/appdeck`. Только Qt (Tk удалён на шаге 19).

## Стек и данные
Python 3.14, PySide6-Essentials 6.12.1, psutil 7.2.2, pywin32 312. Зависимости — `requirements.txt`; окружение — `.venv`. Пользовательские данные — `%APPDATA%\AppDeck` (`settings.json`, `apps.json`, `apps_cache.json`, `app.log`, `icons_cache/`, `strings_override.tsv`); перенос старых файлов из папки программы и `%APPDATA%\apps-opener` — `paths.migrate_legacy_data()`.

## Структура
- `main.py` — точка входа, DPI-awareness, `--fresh` (временный профиль), `--profile`; один экземпляр (`SingleInstance`, кроме `--fresh`), `run_qt(..., manage_system=True)`; `--elevated-close` для UAC-помощника.
- `version.py` — `APP_NAME='AppDeck'`, `APP_VERSION='1.0.0'`, `GITHUB_URL`, `ISSUES_URL` (`/issues/new`), `APP_DATA_DIR`.
- `paths.py` — `BASE_DIR`, `DATA_DIR`, `executable_dir()`, `ensure_data_dir()`, `migrate_legacy_data()`.
- `gui_qt.py` — Qt UI: `AppTableModel`, таблица/delegate, шапка (кнопки `?`, багрепорт, шестерёнка), фильтры, нижний бар, pop-up «Журнал/Сводка», трей (`Открыть/Свернуть | Профили | Настройки | Справка, Сообщить об ошибке | Выход`), диалоги (`HelpDialog`, `SettingsDialog`, профили, запущенные, `ReportDialog`), `HOTKEY_ENTRIES`, `refresh_texts()`; без бизнес-логики.
- `ui/` — `theme.py` (токены, светлая/тёмная темы, 5 акцентов, QSS), `icons.py`, `app_icons.py` (LRU), `widgets.py`.
- `controller.py` — состояние и сценарии: СТАРТ/СТОП, dry-run, статусы, сортировка, поиск, профили (`Profile`, `close_mode`, `plan_profile`/`run_profile`, CRUD), снимок процессов в фоне, `_SettingsWriter`.
- `app_control.py` — `AppInfo`, запуск/закрытие, защита, планы действий, `snapshot_query`/Toolhelp-снимок.
- `discovery.py` — источники приложений, фильтрация, дедупликация, кэш (`CACHE_VERSION = 14`).
- `storage.py` — `settings.json`, `apps.json`; `SETTINGS_SCHEMA_VERSION = 11`, `UI_DEFAULTS` (`show_path=True`, `language='system'`), `LANGUAGE_KEYS=('system','ru','en','zh')`, темы/акценты, лаунчер, профили.
- `i18n.py` — `ru`/`en`/`zh`: `tr`, `trn`, `set_language`, `configure`, `resolve_language` (`system` → язык Windows, fallback `en`; неизвестное → `en`), override `%APPDATA%\AppDeck\strings_override.tsv`; `locales/ru.tsv` (из `docs/strings.tsv` через `tools/build_locales.py`), `locales/en.tsv`, `locales/zh.tsv`; флаг `assets/icons/flag-zh.svg`.
- `single_instance.py` — mutex `Local\AppDeckSingleInstance`; `window_activation.py` — PID-файл `AppDeckSingleInstance.pid`, поиск/активация окна, `MessageBoxW`.
- `autostart.py` — `HKCU\...\Run` значение `AppDeck`, `StartupApproved`; `hotkey.py` — `Ctrl+Alt+Space`; `shortcut.py` — ярлык `AppDeck.lnk` на рабочем столе (WScript.Shell COM, `ShortcutError`); `elevation.py` — UAC-помощник (`%TEMP%\appdeck`).
- `perf.py` — тайминги `--profile`; `assets/icons/` — SVG; `assets/app.ico` — иконка (генерируется `tools/build_icon.py`).
- Сборка: `AppDeck.spec` (PyInstaller `--onedir`, excludes tkinter/tests/PIL), `tools/build_exe.ps1` (locales → icon → PyInstaller), результат `dist\AppDeck\AppDeck.exe`.
- `docs/strings.tsv` (UTF-8 BOM, 5 колонок, ключи стабильны), `docs/ARCHITECTURE.md` (раздел 13 «Быстродействие»), `docs/UI.md`, `docs/RELEASE.md` (правила релиза: установщик Inno Setup, portable zip, документация, публикация), `docs/GITHUB.md` (памятка по GitHub-документации), `README.md`/`README.en.md`/`README.zh-CN.md`, `docs/design/` (эталон `final.html`/`final.css`, B2 Graphite), `LICENSE`.
- `tests/` — unittest (Qt offscreen): `test_perf` (бюджеты 500 приложений), `test_dpi`, `test_theme`, `test_strings`, `test_launcher` (лаунчер, окно, mutex, hotkey), `test_shortcut`, `test_paths`, `test_gui_qt` (`HotkeysTest`, `LocalizationTest`, `LauncherTrayTest`), `test_gui_qt`/`test_app_control`/`test_controller`/`test_elevation` явно ставят `i18n.set_language('ru')` (discover не грузит `tests/__init__.py`).

## Команды
```powershell
.\.venv\Scripts\python.exe -m py_compile main.py gui_qt.py paths.py version.py discovery.py app_control.py controller.py
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v   # ~40 c, 1000 тестов
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe main.py --profile
.\.venv\Scripts\python.exe main.py --fresh
.\tools\build_exe.ps1 -Clean
```

## Инварианты
- `gui_qt.py` и `ui/` не импортируют `discovery`, `storage`, `apply_actions`, `running_process_snapshot` — только контроллер и модели представления.
- В Qt psutil только через `controller.request_snapshot()` и событие `snapshot`; COM в фоне: `CoInitialize`/`CoUninitialize`.
- Закрываются только приложения управляемого списка; никогда — свои PID/родители, OpenCode, `PROTECTED_PROCESSES`, `never_close_processes`, консоли (без явной настройки `allow_close_system_protected`). Родство — по имени (8 символов) **и** папке. Защита монотонна. Профиль игнорирует пользовательский `locked`, но уважает системную `protected`.
- Массовые статусы — одним вызовом контроллера; удаление ручной записи — с подтверждением.
- Цвета/отступы/шрифты — только из `ui/theme.py`; новые иконки — в `assets/icons/` (без `QIcon.fromTheme`).
- Статусы/профили/UI/лаунчер — в `settings.json`; системные интеграции — только при `manage_system=True` (не в тестах и `--fresh`). При изменении `AppInfo`/правил защиты повышать `CACHE_VERSION`.
- Пользовательские строки — в `docs/strings.tsv`; правки в колонке «ваш вариант» приоритетны; формат проверяет `tests/test_strings.py`; после правок — `tools/build_locales.py`.
- Горячие клавиши фиксированы (`HOTKEY_ENTRIES`); полный список — в справке (`F1`/`?`) и настройках.
- Зависимости без подтверждения не добавлять. Tkinter удалён; новые функции только в Qt.

## Текущее состояние
Шаги 15.5–18.5b, **19 (релиз)**, исправления после тестирования exe и подготовка к шагу 22 (китайский язык `zh` — 583 строки в `ru/en/zh`; онбординг из 4 шагов с выбором языка перед приветствием и живым переключением; README трёх языков; `docs/RELEASE.md` и `docs/GITHUB.md`; план шага 22 в `plan.md`) сделаны: AppDeck 1.0.0, Qt-only, тексты 583 строки RU/EN/ZH, `ui.language='system'` с fallback `en`, данные в `%APPDATA%\AppDeck` с миграцией, `%APPDATA%` override, иконка/версия, `AppDeck.spec` и `tools/build_exe.ps1`, `dist\AppDeck\AppDeck.exe` пересобран (с `zh.tsv`/`flag-zh.svg`) и запускается; полный `unittest discover` — 1001 OK; py_compile OK. Шаг 20 (повторный perf-аудит, 2026-12-30) закрыт: отчёт «до/после» в `docs/ARCHITECTURE.md` раздел 13 (`test_perf` — 5 тестов + 500 приложений; пикер/снимок/undo/тема оптимизированы, см. `plan.md` и `handoff.md`). Исправления: `main.close_logging()` перед очисткой `--fresh` и на выходе (устранён `PermissionError` на `app.log` при закрытии); иконка трея из мультиразмерного `assets/app.ico`; в «Настройки → Общие» карточка «Ярлык на рабочем столе» (`shortcut.py`, статус в диалоге и журнал); popup `StyledComboBox` открывается под/над полем по левому краю и ширине; во всех таблицах курсор `IBeam`; `tools/build_exe.ps1` не стартует, пока запущен `AppDeck.exe` из проекта (защита `dist` от удаления под работающим exe); выход из трея отложен (`QTimer.singleShot(0, ...)`) и защищён от ошибок. Следующая — **22 (публикация на GitHub и релиз v1.0.0)**. Подробности — `plan.md`, `handoff.md`, `decisions.md`.

Полные правила — `AGENTS.md`; протоколы и детали — `docs/ARCHITECTURE.md`, `docs/UI.md`.
