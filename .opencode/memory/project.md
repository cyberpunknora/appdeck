# apps-opener — память проекта

## Что это

Учебное Windows-приложение на Python: показывает установленные приложения,
позволяет отметить нужные галочками; кнопка **ПУСК** запускает выбранные
и закрывает невыбранные приложения из управляемого списка. Сейчас UI на
Tkinter; по `plan.md` идёт переход на Qt и новые возможности (статусы,
группы, живой план, профили).

## Стек

- Python 3.14, Tkinter (`ttk`) — текущий UI; `psutil 7.2.2`,
  `pywin32 312`.
- Планируется `PySide6-Essentials 6.12.1` и `gui_qt.py`; Tkinter остаётся
  запасным до финального релиза.
- Зависимости: `requirements.txt`; виртуальное окружение в `.venv`.

## Структура

- `main.py` — точка входа, DPI-awareness, выбор UI.
- `gui.py` — текущий Tkinter-интерфейс, потоки, `queue.Queue`.
- `gui_qt.py` — будущий Qt-интерфейс (PySide6), без бизнес-логики.
- `assets/icons/` — будущие SVG-иконки статусов и действий.
- `discovery.py` — поиск ярлыков, фильтрация, дедупликация, кэш.
- `app_control.py` — модель приложения, запуск/закрытие, защита процессов.
- `controller.py` — состояние и сценарии: ПУСК, dry-run, статусы, профили.
- `elevation.py` — запуск с повышенными правами (UAC).
- `storage.py` — чтение/запись `apps.json`, `settings.json`, кэша.
- `tests/` — unittest: `app_control`, `controller`, `discovery`, `elevation`,
  `storage`; после шага 7 — тесты модели Qt (offscreen).
- `docs/ARCHITECTURE.md` — подробная архитектура и протоколы (читать по
  необходимости; содержимое в `project.md` не дублировать).
- `.opencode/memory/plan.md` — дорожная карта шагов 7–18 (локальный).
- `apps.json` — ручные записи, шаблоны исключений, `never_close_processes`.
- Генерируются и не коммитятся: `apps_cache.json`, `settings.json`, `app.log`.
- Кэш автопоиска: `CACHE_VERSION = 7` в `discovery.py`; на шаге 12
  увеличить до 8 при изменении `AppInfo`.

## Команды

```powershell
# Проверка синтаксиса (после шага 7 добавить gui_qt.py)
.\.venv\Scripts\python.exe -m py_compile main.py gui.py discovery.py app_control.py

# Тесты
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Запуск (GUI — не блокирующе)
.\.venv\Scripts\python.exe main.py
```

После шага 7:

```powershell
.\.venv\Scripts\python.exe main.py --ui qt
$env:QT_QPA_PLATFORM = "offscreen"   # для тестов модели без окна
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
- Статусы и профили — в `settings.json` (`app_state`, `profiles`, `ui`),
  по стабильному `app.id`; не в `apps.json` и не в git.
- Не добавлять зависимости без подтверждения.
- Небольшие логические коммиты; объяснять команды пользователю.
- GUI не запускать блокирующе из shell.

## Инварианты безопасности

- Закрываются только приложения из управляемого списка.
- Никогда не закрывать: собственный PID, его родителей, OpenCode,
  `PROTECTED_PROCESSES`, приложения из `never_close_processes`.
- Родственные процессы определяются по префиксу имени (8 символов) **и**
  папке; «закрыть всё из папки» запрещено.
- Один exe с разными аргументами — отдельные строки, но одна группа
  (Riot Client / League / TFT).
- Защита монотонна: `protected` (система/`never_close`) нельзя снять;
  пользовательский `locked` только добавляет защиту.
- Скрытые приложения не участвуют в массовом ПУСК и живом плане, если не
  выбраны явно (например, профилем).
- Перед массовым закрытием — проверка плана через `dry_run`.
