# apps-opener — память проекта

## Суть
Учебное Windows-приложение на Python: список установленных приложений с галочками. **СТАРТ** запускает только выбранные приложения, **СТОП** закрывает только отмеченные запущенные. Qt-интерфейс основной; Tkinter остаётся запасным (`--ui tk`) до решения на шаге 19.

## Стек
Python 3.14, PySide6-Essentials 6.12.1, psutil 7.2.2, pywin32 312, Tkinter (`ttk`) — запасной UI. Зависимости — `requirements.txt`; окружение — `.venv`.

## Структура
- `main.py` — точка входа, DPI-awareness, `--ui qt|tk` (`qt` по умолчанию).
- `gui_qt.py` — Qt UI: `AppTableModel`, таблица/delegate, шапка, фильтры, нижняя панель, диалоги; без бизнес-логики.
- `ui/` — визуальный слой: `icons.py`, `app_icons.py` (иконки приложений, LRU), `widgets.py`; `theme.py` — тёмная тема (токены, `QPalette`, общий QSS); светлая/переключатель — шаг 18.
- `gui.py` — запасной Tkinter-UI; не развивается.
- `controller.py` — состояние и сценарии: СТАРТ/СТОП, dry-run, статусы, сортировка, поиск, профили (`Profile`, CRUD, очистка id, событие `profiles`), фоновый снимок процессов.
- `app_control.py` — модель приложения, запуск/закрытие, защита, планировщики действий.
- `discovery.py` — источники приложений, фильтрация, дедупликация, кэш (`CACHE_VERSION = 12`).
- `elevation.py` — запуск с повышением прав (UAC-помощник).
- `storage.py` — `apps.json`, `settings.json`, кэш; `UI_DEFAULTS`, `SORT_DEFAULTS`, `FILTER_KEYS`, нормализация.
- `assets/icons/` — SVG статусов, действий, fallback `app.svg`.
- `tests/` — unittest (Qt через `QT_QPA_PLATFORM=offscreen`).
- `docs/ARCHITECTURE.md`, `docs/design/` — подробная архитектура и утверждённый макет (`final.html`, `final.css`, `README.md`).

## Текущее состояние UI
Плоская таблица «Выбор / Состояние / Приложение / Путь»; шапка в две строки (поиск, обновление/добавление, настройки, «Фильтры», капсула профилей, «СТАРТ / СТОП»); чипы фильтров под таблицей; нижняя панель «Проверка и журнал». Сортировка кликом по заголовкам (по умолчанию `status`, `descending=true`); поиск с операторами `is:running|favorite|hidden|system`; иконки приложений; действия в «•••» (одна строка) и ПКМ (все отмеченные); undo/redo до 50 снимков. Профили (шаг 16): `Profile` (`app_ids` запуск, `close_app_ids` закрытие, `close_unselected`, `color`) в `settings.json → profiles`, очистка несуществующих id, 10 цветов `PROFILE_COLORS`, капсула «Создать профиль»/чипы 34 px+«+» с цветом профиля, ПКМ — переименовать/дублировать/удалить; `ProfileEditorDialog` (2026-12-20): шаг 1 — название, цвет, таблица открываемых, галочка «Закрывать все остальные приложения» (вкл. «Сохранить» сразу; выкл. «Далее» → шаг 2 закрываемые → шаг 3 сводка); таблицы с сортировкой как в главной, ширинами по содержимому и «Снять выбор»; запуск — шаг 17. Вся Qt-версия оформлена тёмной темой (`ui/theme.py`: `QPalette` + QSS для окон, диалогов, меню, таблиц и полей); переключение светлая/тёмная — шаг 18.

## Команды
```powershell
.\.venv\Scripts\python.exe -m py_compile main.py gui.py gui_qt.py discovery.py app_control.py
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v   # долго: лучше классами
.\.venv\Scripts\python.exe main.py                            # Qt
.\.venv\Scripts\python.exe main.py --ui tk                    # запасной Tk
```

## Инварианты
- `gui_qt.py` и `ui/` не импортируют `discovery`, `storage`, `apply_actions`, `running_process_snapshot` — только контроллер и модели представления.
- В Qt psutil только через `controller.request_snapshot()` и событие `snapshot`; синхронный `refresh_snapshot()` — для Tk/тестов. COM в фоне: `CoInitialize`/`CoUninitialize`.
- Закрываются только приложения управляемого списка; никогда — свои PID/родители, OpenCode, `PROTECTED_PROCESSES`, `never_close_processes`, защищённые утилиты и консоли. Родство — по имени (8 символов) **и** папке. Один exe с разными аргументами — одна группа закрытия и отдельные строки статуса. Защита монотонна: системную/`protected` снять нельзя, `locked` только добавляет. Скрытые не участвуют в массовых сценариях без явного выбора.
- Массовые статусы — одним вызовом контроллера; состояние и действия не дублируются; ручное удаление записи — с подтверждением.
- Цвета, отступы, шрифты — только из `ui/theme.py`; литералы цветов в `gui_qt.py` запрещены. Новые иконки — в `assets/icons/` (без `QIcon.fromTheme`).
- Статусы/профили/UI — в `settings.json` (`app_state` по `AppInfo.id`, `profiles`, `ui`), не в `apps.json` и не в git. `apps_cache.json`, `settings.json`, `app.log` генерируются. При изменении `AppInfo`/правил защиты повышать `CACHE_VERSION`.
- Tkinter не развивается: новые функции только в Qt. Зависимости без подтверждения не добавлять.

Полные правила — `AGENTS.md`; протоколы и детали — `docs/ARCHITECTURE.md`.
