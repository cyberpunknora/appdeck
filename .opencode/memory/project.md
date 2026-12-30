# apps-opener — память проекта

## Суть
Учебное Windows-приложение на Python: список установленных приложений с галочками. **СТАРТ** запускает только выбранные приложения, **СТОП** закрывает только отмеченные запущенные. Qt-интерфейс основной; Tkinter остаётся запасным (`--ui tk`) до решения на шаге 19.

## Стек
Python 3.14, PySide6-Essentials 6.12.1, psutil 7.2.2, pywin32 312, Tkinter (`ttk`) — запасной UI. Зависимости — `requirements.txt`; окружение — `.venv`.

## Структура
- `main.py` — точка входа, DPI-awareness, `--ui qt|tk` (`qt` по умолчанию), `--fresh` (временный профиль без чтения/записи реальных settings/apps/cache), `--profile`; один экземпляр (`SingleInstance`, кроме `--fresh`), `run_qt(..., manage_system=True)`.
- `gui_qt.py` — Qt UI: `AppTableModel`, таблица/delegate, шапка (включая кнопки `?` и шестерёнки), фильтры, нижний бар, pop-up «Журнал/Сводка», трей (`QSystemTrayIcon`, меню «Открыть/Свернуть | Профили | Настройки | Справка, Сообщить об ошибке | Выход», закрытие в трей), диалоги (`HelpDialog`, `SettingsDialog`, профили, запущенные), `HOTKEY_ENTRIES`/`help_html()` и `refresh_texts()`; без бизнес-логики.
- `single_instance.py` — mutex `Local\AppOpenerSingleInstance`.
- `window_activation.py` — PID-файл первого экземпляра, поиск окна по PID и активация через pywin32 (`find_window_for_pid`, `activate_window`), fallback `MessageBoxW`; активация при повторном запуске всегда включена.
- `autostart.py` — автозагрузка `HKCU\...\Run` + очистка `StartupApproved\Run`.
- `hotkey.py` — глобальная клавиша `Ctrl+Alt+Space` (`RegisterHotKey` + `QAbstractNativeEventFilter`).
- `ui/` — визуальный слой: `theme.py` (токены, светлая/тёмная темы, 5 акцентов, QSS), `icons.py`, `app_icons.py` (иконки приложений, LRU), `widgets.py` (чипы, сводка, капсулы, `ElidedLabel`, `TableCard`, `LogView`, диалоговые контролы).
- `gui.py` — запасной Tkinter-UI; не развивается.
- `controller.py` — состояние и сценарии: СТАРТ/СТОП, dry-run, статусы, сортировка, поиск, профили (`Profile` с `close_mode`, `plan_profile`/`plan_draft_profile`/`run_profile`, CRUD, очистка id), фоновый снимок процессов, `prefill_from_cache()`, `_SettingsWriter` (коалесценция `settings.json` при `deferred_saves=True`, `schedule_settings_save`/`flush_settings`).
- `app_control.py` — модель приложения (`AppInfo`, `icon_path`), запуск/закрытие, защита (`close_app(..., allow_locked=...)`, `_close_allowed(..., ignore_lock=...)`), планировщики действий (`plan_profile_actions` с `close_mode`), `snapshot_query`/Toolhelp-снимок.
- `discovery.py` — источники приложений, фильтрация, дедупликация, кэш (`CACHE_VERSION = 14`).
- `elevation.py` — запуск с повышением прав (UAC-помощник).
- `i18n.py` — локализация `ru`/`en`: `tr`, `trn`, `set_language`, `configure`, `resolve_language` (`system`), override-файл `%APPDATA%\apps-opener\strings_override.tsv`, валидация плейсхолдеров; `locales/ru.tsv` (из `docs/strings.tsv` через `tools/build_locales.py`) и `locales/en.tsv`; `gui_qt.refresh_texts()` пересчитывает строковые константы модуля.
- `storage.py` — `apps.json`, `settings.json`, кэш; `UI_DEFAULTS` (`show_path=True`), `SETTINGS_SCHEMA_VERSION = 11`, `LAUNCHER_DEFAULTS` (`close_to_tray=false`, `start_minimized=false`, `autostart=false`, `global_hotkey=true`, `tray_hint_shown=false`), `COLUMN_WIDTH_DEFAULTS` (50/120/320/600), `DIALOG_SIZE_DEFAULTS` (settings 940×480, profile_editor 700×400, profile_picker 780×440, running_apps 840×480, help 780×560), `SMALL_COLUMN_WIDTH_DEFAULTS` (50/200/324/209), `MAIN_WINDOW_*` (1280×720, min 760×560 — единый источник для gui_qt через controller), `normalize_dialog_sizes()`, `normalize_small_column_widths()` / `small_column_widths`, `normalize_launcher()`, `column_widths_custom`, `PROFILE_CLOSE_MODES`/`DEFAULT_PROFILE_CLOSE_MODE`, миграции `close_unselected` → `close_mode`, умолчания и сброс раскладки при схеме <8, показ «Путь» по умолчанию при схеме <10.
- `assets/icons/` — SVG статусов, действий, `help.svg`, fallback `app.svg`.
- `perf.py` — лёгкие тайминги `--profile`.
- `tests/` — unittest (Qt через `QT_QPA_PLATFORM=offscreen`); `tests/test_perf.py` — бюджеты на 500 приложениях (`APP_OPENER_PERF_REPORT=1`) и `StartupBudgetTest` (первый кадр < 500 мс); `tests/test_dpi.py` — DPI 1.0/1.25/1.5 через offscreen-субпроцессы; `tests/test_theme.py` — токены и WCAG-контраст; `tests/test_strings.py` — формат `docs/strings.tsv`, каталоги `locales/ru.tsv`/`en.tsv`, `i18n` (fallback, `trn`, override, плейсхолдеры); `tests/test_launcher.py` — настройки лаунчера, автозагрузка (моки), mutex, фильтр `WM_HOTKEY`, `WindowActivationTest` (PID-файл, поиск/активация окна через моки); `HotkeysTest` в `test_gui_qt.py` — S8 (список клавиш, справка, настройки, диалоги); `LauncherTrayTest` — трей/закрытие в трей/настройки.
- `locales/` — встроенные каталоги `ru.tsv` (из `docs/strings.tsv` через `tools/build_locales.py`) и `en.tsv`; override-файл пользователя — `%APPDATA%\apps-opener\strings_override.tsv`.
- `docs/strings.tsv` — каталог пользовательских строк (UTF-8 BOM, ключи стабильны, колонка «ваш вариант»); `docs/ARCHITECTURE.md` — архитектура и раздел 13 «Быстродействие»; `docs/UI.md` — подробное состояние UI; `docs/design/` — макеты: `brief.md`, `references.md`, история A/B/C и B2 (`concept-{a,b,c,d}.html/css`), общий `concept-demo.js`, утверждённый эталон **`final.html` + `final.css`** (B2 Graphite, 18.0b: почти чёрная тёмная тема, 5 пресетов акцента, карточка настроек «Внешний вид»); токены и описание — в `docs/design/README.md`.

## Текущее состояние
Шаги 15.5–16.5b, 17, S1–S8, 18.0a, 18.0b, 18a (`d0c897a`), 18b (`bab8ee2`), 18c (`7d7cdd5`), 18d (`cf84226`), 21 (`8810446`), 18e (проверки дизайна), 18.5a (режим лаунчера) и 18.5b (активация окна уже запущенного экземпляра) сделаны. 18d/21: диалоги, настройки, справка, багрепорт, InfoBar, журнал `LogView`, карточки, `TableCard` с `RADIUS_LG` 12 px, `show_path=True`, схема 10. 18e: контраст всех токенов (WCAG ≥ 4.5:1 текст/статусы/акценты, ≥ 3:1 `ICON_MUTED`), `ElidedLabel` для «Обновлено: …», вертикальный скроллбар всех таблиц на полную высоту от верха (`align_table_scrollbars`), `tests/test_dpi.py` (100/125/150 %), `StartupBudgetTest`, аудит диалогов на Windows-платформе, 30 временных скриншотов, старт до первого кадра ~0.67–0.68 с. 18.5a: трей с меню «Открыть/Свернуть | Профили | Настройки | Справка, Сообщить об ошибке | Выход», закрытие в трей (`close_to_tray=false` по умолчанию) и запуск свёрнутым, подсказка в трее один раз за всё время (`launcher.tray_hint_shown`), один экземпляр (mutex), автозагрузка `HKCU\...\Run` со сверкой `StartupApproved` (отключение в Task Manager снимает настройку), глобальная клавиша `Ctrl+Alt+Space`, вкладка «Трей и уведомления». 18.5b: повторный запуск всегда активирует окно первого экземпляра (скрытое показывает, свёрнутое разворачивает, поднимает на передний план; при отсутствии окна — `MessageBoxW`); настройки и схема `settings.json` не менялись (11); PID-файл в `%TEMP%`. `ui/mica.py` пока не подключён. Следующая — 19 (релиз), затем 20 (perf-аудит). Подробности — `plan.md`, `handoff.md`, `decisions.md`.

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
- Статусы/профили/UI/лаунчер — в `settings.json` (`app_state`, `profiles`, `ui`, `launcher`), не в `apps.json` и не в git. Системные интеграции (трей, автозагрузка, `RegisterHotKey`) — только при `manage_system=True` (не в тестах и `--fresh`). При изменении `AppInfo`/правил защиты повышать `CACHE_VERSION`.
- Пользовательские строки — в `docs/strings.tsv`; ключи стабильны, правки в колонке «ваш вариант» не теряются при дополнении каталога, формат проверяет `tests/test_strings.py`.
- Горячие клавиши фиксированы (`HOTKEY_ENTRIES` в `gui_qt.py`; переназначение не делать без решения); полный список — в справке (`F1`/`?`) и настройках; в модальных диалогах оконные шорткаты главного окна не срабатывают, у диалогов свои `Enter`/`Esc`/`Ctrl+F`/`F5`/`Space`.
- Tkinter не развивается: новые функции только в Qt. Зависимости без подтверждения не добавлять.
- Быстродействие (16.5a/b сделаны 2026-12-24; шаг 20 — после 17–19): главный поток ≤ 8–10 мс/действие; старт с таблицей ~0.6–1.0 с; снимок < 8 мс; 20 кликов/фильтров без задержки > ~30 мс. `deferred_saves=True` и `_SettingsWriter`; `fit_columns` только по смене списка/видимости; поиск debounce 140 мс; снимок в фоне 12 с; иконки — idle-прогрев и LRU 768; сводка ленивая (скрыта — только `_plan_dirty`); выбор/сортировка сохраняются с debounce (`_selection_save_timer` 250 мс, `_sort_apply_timer` 60 мс) с flush на операциях/закрытии. Подробности — `docs/ARCHITECTURE.md` раздел 13.

Полные правила — `AGENTS.md`; протоколы и детали — `docs/ARCHITECTURE.md`, `docs/UI.md`.
