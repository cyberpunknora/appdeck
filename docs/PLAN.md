# План работ

План рассчитан на несколько сессий. Каждый этап заканчивается зелёными тестами
и отдельным коммитом. Не переходить к следующему этапу, пока не выполнен
критерий готовности предыдущего.

---

## Этап 0. Проверка базы

### Задачи

- [ ] `git status` — дерево чистое.
- [ ] `git log --oneline -5` — последний коммит `af6915c`.
- [ ] Запустить тесты.
- [ ] Запустить GUI и убедиться, что список строится.

### Команды

```powershell
Set-Location C:\Dev\apps-opener
git status
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Критерий

43 теста проходят, GUI открывается.

---

## Этап 1. Рефакторинг: `controller.py` + `storage.py`

### Цель

Убрать из `gui.py` состояние и бизнес-логику. Поведение не меняется.

### Новые файлы

`storage.py`:

- `load_settings(path) -> dict`
- `save_settings(path, settings)`
- `load_apps_config(path) -> dict`
- `save_apps_config(path, config)`
- `add_manual_app(path, entry) -> bool` (обновить существующую или добавить)
- атомарная запись через временный файл и `os.replace`.

`controller.py`:

- `AppController` с полями `apps`, `selected_ids`, `settings`, `busy`.
- `load_apps(force)`, `plan()`, `run()`, `toggle()`, `select_all()`,
  `clear_all()`, `refresh_snapshot()`, `list_running_apps()`.
- события `ControllerEvent(kind, payload)` через `queue.Queue`.
- фоновые потоки внутри контроллера, чтобы GUI не блокировался.

### Изменения

- `gui.py`: удалить `load_settings`, `save_settings`, хранение `apps` и
  `selected_ids`; оставить отрисовку, диалоги, чтение очереди.
- `main.py`: создать контроллер, передать в `App`.
- `tests/test_controller.py`: новые тесты на выбор, pruning, plan/run
  с подменёнными функциями.

### Что проверить

- [ ] выбор сохраняется между запусками;
- [ ] `selected_ids` очищается от исчезнувших приложений;
- [ ] dry-run не вызывает `close_app`/`launch_app`;
- [ ] ошибка загрузки приходит в GUI как событие, а не падает в потоке;
- [ ] статусы обновляются одним снимком.

### Коммит

```text
Extract controller and storage from GUI
```

---

## Этап 2. Закрытие приложений от администратора

### Цель

Вариант B: обычный GUI + повышенный помощник, один UAC на ПУСК.

### Новые файлы

`elevation.py`:

- `ProcessIdentity(pid, create_time, name, app_name)`.
- `is_elevated() -> bool`.
- `close_elevated(requests, timeout=20) -> ElevationResult`.
- `elevated_close_main(argv) -> int`.
- запись/чтение JSON в `%TEMP%\apps-opener`.
- `ShellExecuteW(..., "runas", ...)`.
- проверка `pid` + `create_time` + `name` перед завершением.

### Изменения

- `app_control.close_app(app, denied=None)`: при `AccessDenied` добавлять
  identity в `denied`.
- `app_control.apply_actions(..., denied=None)`: после закрытия, если есть
  denied и процесс не elevated, вызвать `close_elevated` один раз.
- `OperationResult`: добавить `elevated: bool` и, при необходимости,
  `elevation_errors: list[str]`.
- `main.py`: обработать `--elevated-close` до создания Tk.
- `tests/test_elevation.py`: сериализация, проверка identity, отмена UAC,
  таймаут, успешный результат.

### Сценарии

1. Обычное приложение — закрывается как раньше, UAC нет.
2. Revo/WinRAR от администратора — `AccessDenied`, затем один UAC,
   помощник закрывает, в журнале «закрыто с правами администратора».
3. Пользователь отменил UAC — остальные приложения уже обработаны,
   в журнале понятная ошибка.
4. `create_time` не совпал — помощник процесс не трогает.

### Критерий

- [ ] один UAC на ПУСК, не на каждое приложение;
- [ ] отказ в UAC не срывает прогон;
- [ ] защищённые процессы не попадают в запрос;
- [ ] в собранном exe помощник запускается тем же файлом.

### Коммит

```text
Close elevated apps through a single UAC helper
```

---

## Этап 2b. Мягкое закрытие приложений

### Цель

Дать приложениям шанс сохранить состояние перед завершением. Для Chrome это
убирает «аварийное» восстановление вкладок; для Блокнота, Word и игр —
снижает риск потери данных.

### Изменения `app_control.py`

- `ProcessIdentity` вынести сюда или импортировать из `elevation.py`
  (лучше держать в `app_control.py`, чтобы не было циклического импорта).
- `_visible_window_handles(pids) -> list[int]`:
  - `EnumWindows`, `GetWindowThreadProcessId`, `IsWindowVisible`;
  - учитывать только окна, чей PID входит в целевые;
  - не трогать окна без заголовка (служебные).
- `_post_wm_close(handles)`:
  - `PostMessageW(hwnd, WM_CLOSE, 0, 0)`.
- `close_app(..., graceful=True, graceful_timeout=5.0,
  force_after_timeout=False)`:
  1. собрать процессы и детей;
  2. отправить `WM_CLOSE`;
  3. подождать;
  4. оставшиеся:
     - без окон → принудительно;
     - с окнами и `force_after_timeout=False` → `awaiting_user`;
     - с окнами и `force_after_timeout=True` → принудительно.
- `OperationResult`: `graceful_closed`, `forced_closed`, `awaiting_user`.
- `plan_actions`/`apply_actions` передают настройки мягкого закрытия.

### Настройки

В `settings.json`:

```json
{
  "graceful_close": true,
  "graceful_timeout_seconds": 5,
  "force_close_after_timeout": false
}
```

`force_close_after_timeout=false` — безопасный режим по умолчанию:
если приложение показывает диалог сохранения, оно остаётся открытым.

### Тесты

- [x] процесс с окном получает `WM_CLOSE` и завершается — `graceful_closed`;
- [x] процесс с окном не реагирует — `awaiting_user`, процесс жив;
- [x] `force_after_timeout=True` — `forced_closed`;
- [x] процесс без окон — принудительное завершение;
- [x] `AccessDenied` попадает в `denied`, а не в общий текст;
- [x] dry-run не отправляет `WM_CLOSE`.

### Живая проверка

- Chrome: открыть 3 вкладки, закрыть через утилиту, открыть снова.
  Ожидание: нет предложения «восстановить страницы после сбоя»
  (если в Chrome не включено «Продолжать с того же места»).
- Блокнот с несохранённым текстом: появляется диалог сохранения,
  утилита не убивает процесс, в журнале «ожидает подтверждения».

### Коммит

```text
Close applications gracefully before forcing them
```

---

## Этап 2c. Приложения, уходящие в трей

### Цель

Закрывать приложения, которые на `WM_CLOSE` не завершаются, а прячут окно
в трей (Discord, Telegram, Steam, qBittorrent и подобные). При этом нельзя
убивать приложение, которое показывает диалог «Сохранить изменения?».

### Изменения `app_control.py`

- `TRAY_SETTLE_TIMEOUT = 0.5` — короткая пауза после исчезновения окна.
- `_wait_until_closed(processes, pids, timeout)`:
  - ждёт завершения процессов **или** исчезновения видимых окон;
  - если окна исчезли, а процесс жив, ждёт ещё немного.
- `close_app(..., close_tray_apps=True)`:
  - окно осталось видимым → `awaiting_user` (диалог сохранения);
  - окно исчезло, процесс жив → `forced_closed` (трей);
  - `force_after_timeout` продолжает управлять случаем с видимым окном.
- `apply_actions(..., close_tray_apps=True)` передаёт флаг в `close_app`.
- `controller.close_options()` читает `close_tray_apps` из `settings.json`.

### Настройка

```json
{
  "close_tray_apps": true
}
```

`false` возвращает старое поведение: приложение в трее остаётся
`awaiting_user` и не убивается.

### Тесты

- [x] скрытое в трей окно + живой процесс → `forced_closed`;
- [x] видимое окно (диалог) → `awaiting_user`, процесс жив;
- [x] обычное закрытие → `graceful_closed`;
- [x] `close_tray_apps=False` → `awaiting_user`;
- [x] `apply_actions` передаёт флаг;
- [x] настройка читается контроллером.

### Живая проверка

Синтетический WinForms-процесс `TrayTest.exe` в temp:

- обычный режим → `graceful_closed`, процесс завершился;
- режим `tray` (скрывает окно) → `forced_closed`, процесс завершился;
- режим `dialog` (показывает «Сохранить изменения?») → `awaiting_user`,
  процесс остался жив и был удалён только тестовым cleanup.

### Коммит

```text
Close applications that hide to the tray
```

---

## Этап 2d. Свёрнутые окна и зависимости лаунчеров

### Цель

1. Приложение, которое свернулось в трей, должно закрываться так же, как
   спрятавшееся.
2. Выбранная игра должна запускаться, даже если её лаунчер уже работает.
3. Лаунчер, от которого зависит выбранная работающая игра, нельзя закрывать.
4. Такие ситуации не должны выглядеть как ошибки и требовать лишних
   подтверждений.

### Изменения `app_control.py`

- `_window_handles(..., non_iconic_only=False)`; `_blocking_window_handles`
  отбрасывает окна с `IsIconic`.
- `_wait_until_closed` ждёт исчезновения несвёрнутых окон, а не всех окон.
- `close_app`: свёрнутое окно при живом процессе → `forced_closed`.
- `launch_app(..., allow_running=False)`: режим лаунчера можно передать
  работающему exe; обычный повторный запуск по-прежнему запрещён.
- `_is_launcher_preset`: один exe с несколькими наборами аргументов.
- `_running_dependent`: выбранное работающее приложение является потомком
  закрываемого → закрытие отменяется, пишется пояснение в `notes`.
- `apply_actions`: проверка зависимостей до закрытия, в том числе в dry-run;
  «уже запущено» → `skipped`, а не `errors`.

### Тесты

- [x] `IsIconic` отбрасывается для «блокирующих» окон;
- [x] свёрнутое в трей окно + живой процесс → `forced_closed`;
- [x] обычное видимое окно остаётся блокирующим;
- [x] preset уходит работающему лаунчеру с `allow_running=True`;
- [x] обычное приложение не запускается повторно;
- [x] «уже запущено» → `skipped`, ошибок нет;
- [x] потомок отменяет закрытие родителя и даёт пояснение;
- [x] независимое приложение не отменяет закрытие;
- [x] dry-run показывает скорректированный план.

### Живая проверка

- `TrayTest.exe`: режимы `close`, `tray`, `minimize`, `dialog` —
  `graceful_closed`, `forced_closed`, `forced_closed`, `awaiting_user`.
- Riot Client запущен, выбран League of Legends: preset передан клиенту,
  `launched`, ошибок нет, второй `RiotClientServices.exe` не появился.
- `ParentTest.exe` запускает `ChildTest.exe`; выбран дочерний, родитель
  не выбран → родитель не закрыт, в журнале
  «ParentTest не закрыт: от него зависит ChildTest».

### Коммит

```text
Respect launcher dependencies and minimized tray windows
```

---

## Этап 3. Ярлыки рабочего стола

### Цель

Находить приложения, у которых ярлык есть только на рабочем столе.

### Изменения `discovery.py`

- `_shortcut_directories()` возвращает `list[tuple[Path, str]]`:
  - общее меню Пуск → `start_menu`;
  - пользовательское меню Пуск → `start_menu`;
  - общий рабочий стол → `desktop`;
  - пользовательский рабочий стол → `desktop`.
- `_discover_shortcuts` (переименовать из `_discover_start_menu`) использует
  источник из пары.
- Приоритет источников: `manual > start_menu > desktop > registry...`.
- `CACHE_VERSION` увеличить до 5: версия 4 уже занята UWP-сканом.

### Тесты

- [ ] одинаковый ярлык в Пуске и на рабочем столе даёт одну запись;
- [ ] при конфликте выбирается `start_menu`;
- [ ] ярлык только на рабочем столе появляется в списке;
- [ ] битый ярлык не ломает скан.

### Коммит

```text
Discover applications from desktop shortcuts
```

---

## Этап 4. Реестр: `App Paths` и `Uninstall`

### Цель

Находить приложения без ярлыков.

### Изменения `discovery.py`

- `_discover_app_paths(config, never_close)`.
- `_discover_uninstall(config, never_close)`.
- чистые helper-функции для тестов:
  - `_exe_from_display_icon(value) -> Path | None`;
  - `_uninstall_entry_to_app(entry, ...) -> AppInfo | None`;
  - `_is_uninstall_noise(entry) -> bool`.
- фильтры:
  - `SystemComponent == 1` → пропустить;
  - есть `ParentKeyName` → пропустить;
  - `ReleaseType` из `Update`, `Hotfix`, `Security Update` → пропустить;
  - `DisplayIcon` не `.exe` или файл не существует → пропустить;
  - имя/путь под `exclude_*` → пропустить;
  - деинсталлятор → пропустить.
- `source`: `registry_app_paths`, `registry_uninstall`.
- Дополнительно в реализации `cca31c1`:
  - чтение `HKLM`/`HKCU` и `Wow6432Node`;
  - пропуск `%SystemRoot%`, `WindowsApps`, `Windows\Installer`,
    `Package Cache`, Internet Explorer, Windows Mail и `TabTip`;
  - дедупликация по цели, имени процесса и отображаемому имени, чтобы
    версионные пути (Edge) и записи `Uninstall` (Rockstar) не создавали дубль;
  - `CACHE_VERSION` увеличить до 6.

### Тесты

- [x] `DisplayIcon` с `,0` и кавычками очищается;
- [x] `DisplayIcon` на `.dll` пропускается;
- [x] запись с `SystemComponent=1` пропускается;
- [x] деинсталлятор пропускается;
- [x] `App Paths` с существующим exe добавляется;
- [x] дубликат с меню Пуск не создаёт вторую строку;
- [x] при конфликте приоритет у меню Пуск.

### Коммит

```text
Discover applications from App Paths and Uninstall registry
```

---

## Этап 5. «Добавить приложение…»

### Цель

Добавлять любое `.exe` вручную, без редактирования JSON.

### GUI

- Кнопка «Добавить приложение…».
- `filedialog.askopenfilename(filetypes=[("Приложения", "*.exe")])`.
- `simpledialog.askstring` для имени, по умолчанию — имя файла без `.exe`.
- Проверка: файл существует, расширение `.exe`, процесс не защищён.
- После добавления — перезагрузка списка и сообщение в журнале.

### Контроллер и storage

- `controller.add_manual_app(name, target, args=(), working_directory="")`.
- `storage.add_manual_app`:
  - если `(target, args)` уже есть — обновить имя/рабочую папку;
  - иначе добавить;
  - сохранить атомарно.
- `working_directory` по умолчанию — папка exe.
- `processes` по умолчанию — имя exe.

### Тесты

- [ ] добавление создаёт запись в `apps.json`;
- [ ] повторное добавление не создаёт дубликат;
- [ ] защищённый процесс отклоняется;
- [ ] несуществующий файл отклоняется;
- [ ] после добавления приложение появляется в списке.

### Коммит

```text
Add manual application dialog
```

---

## Этап 6. «Добавить из запущенных процессов»

### Цель

Добавлять портативные приложения, которые уже запущены.

### `app_control.py`

Новая функция:

```python
@dataclass(frozen=True)
class RunningApplication:
    name: str
    exe: str
    pid: int
    app_name: str

def list_running_applications() -> list[RunningApplication]:
    ...
```

Правила:

- пропускать защищённые процессы и собственный PID;
- пропускать процессы без `exe`;
- пропускать `C:\Windows` (системные);
- дедупликация по нормализованному пути exe;
- сортировка по имени.

### GUI

- Кнопка «Из запущенных…».
- `Toplevel` с `Treeview` (`selectmode="extended"`), колонки «Имя», «Путь».
- Кнопки «Добавить», «Отмена».
- Для каждого выбранного — `controller.add_manual_app`.
- Уже добавленные приложения можно показывать, но помечать «уже в списке».

### Тесты

- [ ] защищённые процессы не попадают в список;
- [ ] дубликаты по пути схлопываются;
- [ ] добавление выбранного создаёт ручную запись;
- [ ] повторное добавление не дублирует.

### Коммит

```text
Add running applications import
```

---

## Этап 7. Документация, проверки, упаковка

### Документация

- [ ] README: новые источники, UAC-помощник, ручное добавление,
      ограничения.
- [ ] AGENTS.md: обновить структуру (`controller.py`, `storage.py`,
      `elevation.py`), правила тестов.
- [ ] HANDOFF.md: обновить состояние и следующий шаг.

### Проверки

- [ ] `py_compile` всех модулей.
- [ ] Все юнит-тесты.
- [ ] Живые сценарии из `docs/ARCHITECTURE.md`, раздел 8.
- [ ] `git status`, `git diff --staged`, коммит.

### Упаковка

- [ ] Решить: `--onedir` или `--onefile`.
- [ ] Установить PyInstaller в venv (с подтверждением пользователя).
- [ ] Собрать, проверить запуск, UAC-помощник, чтение `apps.json`.
- [ ] Проверить, что `apps.json`, `settings.json` и кэш создаются рядом
      с exe или в `%APPDATA%` (решение зафиксировать).

### Коммит

```text
Document new discovery and elevation flows
```

---

## Сводная таблица

| Этап | Что | Риск | Коммит |
|---|---|---|---|
| 0 | Проверка базы | низкий | — |
| 1 | Controller + storage | средний | `Extract controller and storage from GUI` |
| 2 | UAC-помощник | высокий | `Close elevated apps through a single UAC helper` |
| 2b | Мягкое закрытие (`WM_CLOSE`) | средний | `Close applications gracefully before forcing them` |
| 2c | Приложения в трее | средний | `Close applications that hide to the tray` |
| 2d | Свёрнутые окна и зависимости лаунчеров | высокий | `Respect launcher dependencies and minimized tray windows` |
| 3a | UWP/Store из меню Пуск | средний | `Discover packaged apps from the Start Menu` |
| 3 | Рабочий стол | низкий | `Discover applications from desktop shortcuts` |
| 4 | Реестр | средний | `Discover applications from App Paths and Uninstall registry` |
| 5 | Добавить приложение | низкий | `Add manual application dialog` |
| 6 | Из запущенных | низкий | `Add running applications import` |
| 7 | Документация и exe | средний | `Document new discovery and elevation flows` |

---

## Правила работы

- Один этап — один коммит.
- Сначала тесты на новое поведение, потом реализация, если возможно.
- Не ослаблять защиту процессов ради удобства.
- Не смешивать рефакторинг и фичи.
- После каждого этапа показывать `git diff` и команду проверки.
- Перед `git push` спрашивать отдельно.
