# apps-opener — память проекта

## Что это

Учебное Windows-приложение на Python: показывает установленные приложения,
позволяет отметить нужные галочками; кнопка **ПУСК** запускает выбранные
и закрывает невыбранные приложения из управляемого списка. Qt — UI по
умолчанию с шага 8; Tkinter остаётся запасным через `--ui tk`. По `plan.md`
идёт развитие Qt-версии (статусы, группы, живой план, профили, визуальный
редизайн).

## Стек

- Python 3.14; Tkinter (`ttk`), `PySide6-Essentials 6.12.1`,
  `psutil 7.2.2`, `pywin32 312`.
- `gui_qt.py` — UI по умолчанию; Tkinter (`gui.py`) — запасной до релиза
  (`--ui tk`).
- Зависимости: `requirements.txt`; виртуальное окружение в `.venv`.

## Структура

- `main.py` — точка входа, DPI-awareness, выбор UI (`qt` по умолчанию,
  `--ui tk` — запасной Tk).
- `gui.py` — Tkinter-интерфейс, потоки, `queue.Queue`.
- `gui_qt.py` — Qt (PySide6): `AppTableModel`, `QTableView`, журнал,
  статусбар, `RunningAppsDialog`, `SettingsDialog`; без бизнес-логики.
- `ui/` — визуальный слой (шаг 18): `theme.py` (токены, темы, QSS),
  `icons.py`, `widgets.py`; не импортирует бизнес-модули.
- `assets/icons/` — будущие SVG-иконки статусов и действий.
- `discovery.py` — поиск ярлыков, фильтрация, дедупликация, кэш.
- `app_control.py` — модель приложения, запуск/закрытие, защита процессов.
- `controller.py` — состояние и сценарии: ПУСК, dry-run, статусы, профили.
- `elevation.py` — запуск с повышенными правами (UAC).
- `storage.py` — чтение/запись `apps.json`, `settings.json`, кэша.
- `tests/` — unittest: `app_control`, `controller`, `discovery`, `elevation`,
  `storage`, `gui_qt` (offscreen).
- `docs/ARCHITECTURE.md` — подробная архитектура и протоколы (читать по
  необходимости; содержимое в `project.md` не дублировать).
- `.opencode/memory/plan.md` — дорожная карта шагов 7–19 (локальный).
- `apps.json` — ручные записи, шаблоны исключений, `never_close_processes`.
- Генерируются и не коммитятся: `apps_cache.json`, `settings.json`, `app.log`.
- Кэш автопоиска: `CACHE_VERSION = 12` в `discovery.py`; повышать при
  изменении `AppInfo` или правил защиты (флаг `protected` кэшируется).
- Ручная запись, повторяющая UWP-приложение (те же процессы, без
  аргументов), отбрасывается `_merge_apps`; ручные процессы не блокируют
  UWP-поиск. Источник `portable` ищет папки с `unins*.exe` на локальных
  дисках (так находится GTA San Andreas без ярлыка).
- UI: колонки ✓ → статусы → действия → приложение → путь; таблица на всю
  ширину окна, все ширины меняются и сохраняются, заголовок скрыт без
  колонки «Путь», нижняя строка со счётчиками.

## Команды

```powershell
# Проверка синтаксиса
.\.venv\Scripts\python.exe -m py_compile main.py gui.py gui_qt.py discovery.py app_control.py

# Тесты (Qt — offscreen)
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Запуск (GUI — не блокирующе)
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe main.py --ui qt
```

Пересоздание окружения:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Конвенции

- Сначала план, потом изменения; сложное — в Plan-режиме.
- Tkinter/Qt-вызовы только из главного потока; фон общается с GUI через
  `queue.Queue` (в Qt — `QTimer`).
- COM в фоновом потоке: `pythoncom.CoInitialize()` / `CoUninitialize()`.
- `gui_qt.py` не импортирует `discovery`, `storage`, `apply_actions`,
  `running_process_snapshot`; только контроллер и модели представления.
- `ui/` подчиняется тому же запрету; цвета, отступы и шрифты — только
  через `ui/theme.py` (шаг 18).
- Статусы и профили — в `settings.json` (`app_state`, `profiles`, `ui`),
  по стабильному `app.id`; не в `apps.json` и не в git.
- Не добавлять зависимости без подтверждения.
- Небольшие логические коммиты; объяснять команды пользователю.
- GUI не запускать блокирующе из shell.

## Инварианты безопасности

- Закрываются только приложения из управляемого списка.
- Никогда не закрывать: собственный PID, его родителей, OpenCode,
  `PROTECTED_PROCESSES`, приложения из `never_close_processes`.
- Консоли (`cmd`, PowerShell, `pwsh`, Windows Terminal) входят в
  `SYSTEM_PROTECTED_EXECUTABLES`: видны и запускаются, но не закрываются.
- Родственные процессы определяются по префиксу имени (8 символов) **и**
  папке; «закрыть всё из папки» запрещено.
- Один exe с разными аргументами — отдельные строки, но одна группа
  (Riot Client / League / TFT).
- Защита монотонна: `protected` (система/`never_close`) нельзя снять;
  пользовательский `locked` только добавляет защиту.
- Скрытые приложения не участвуют в массовом ПУСК и живом плане, если не
  выбраны явно (например, профилем).
- Перед массовым закрытием — проверка плана через `dry_run`.
