# apps-opener — память проекта

## Что это

Учебное Windows-приложение на Python (Tkinter): показывает установленные
приложения, позволяет отметить нужные галочками; кнопка **ПУСК** запускает
выбранные и закрывает невыбранные приложения из управляемого списка.

## Стек

- Python 3.14, Tkinter (`ttk`), `psutil 7.2.2`, `pywin32 312`.
- Зависимости: `requirements.txt`; виртуальное окружение в `.venv`.

## Структура

- `main.py` — точка входа, DPI-awareness.
- `gui.py` — интерфейс, потоки, `queue.Queue`.
- `discovery.py` — поиск ярлыков меню Пуск, фильтрация, дедупликация, кэш.
- `app_control.py` — модель приложения, запуск/закрытие, защита процессов.
- `controller.py` — сценарии ПУСК и «Проверить» (`dry_run`).
- `elevation.py` — запуск с повышенными правами (UAC).
- `storage.py` — чтение/запись `apps.json`, `settings.json`, кэша.
- `tests/` — unittest: `app_control`, `controller`, `discovery`, `elevation`,
  `storage`.
- `docs/ARCHITECTURE.md` — подробная архитектура и протоколы (читать по
  необходимости; содержимое в `project.md` не дублировать).
- `apps.json` — ручные записи, шаблоны исключений, `never_close_processes`.
- Генерируются и не коммитятся: `apps_cache.json`, `settings.json`, `app.log`.
- Кэш автопоиска: `CACHE_VERSION = 6` в `discovery.py`; увеличивать при
  изменении `AppInfo` или логики поиска.

## Команды

```powershell
# Проверка синтаксиса
.\.venv\Scripts\python.exe -m py_compile main.py gui.py discovery.py app_control.py

# Тесты
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Запуск (GUI — не блокирующе)
.\.venv\Scripts\python.exe main.py
```

Пересоздание окружения:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Конвенции

- Сначала план, потом изменения; сложное — в Plan-режиме.
- Tkinter-вызовы только из главного потока; фон общается с GUI через
  `queue.Queue`.
- COM в фоновом потоке: `pythoncom.CoInitialize()` / `CoUninitialize()`.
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
- Перед массовым закрытием — проверка плана через `dry_run`.
