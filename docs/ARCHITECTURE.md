# Архитектура AppDeck

Документ описывает архитектуру релиза 1.0.0. Исторические разделы с
пометками шагов сохранены как журнал решений; актуальные сведения о запуске,
сборке и данных — в начале документа и в `README.md`.

---

## 1. Цели и границы

### Цели

- Управлять классическими Windows-приложениями: показывать, запускать,
  закрывать.
- Не требовать ручных правил под каждое приложение.
- Безопасно работать с процессами: не закрывать лишнее и защищённое.
- Закрывать приложения, запущенные от администратора, через один UAC.
- Находить приложения из нескольких источников: меню Пуск, рабочий стол,
  реестр, ручное добавление, запущенные процессы.
- Единый Qt-интерфейс без бизнес-логики в представлении.

### Вне границ

- UWP/Microsoft Store.
- Библиотеки Steam/Epic и запуск игр через `steam://`.
- Античит-игры и обход их защиты.
- Кроссплатформенность: только Windows.

---

## 2. Слои

```text
main.py
  └─ composition root: DPI, одиночный экземпляр, разбор служебных аргументов
       │
       ├─ controller.py   — состояние и сценарии, без GUI
       │    ├─ storage.py — settings.json, apps.json, атомарная запись
       │    ├─ discovery.py — источники приложений и кэш
       │    ├─ app_control.py — процессы: снимок, запуск, закрытие
       │    └─ elevation.py — повышенный помощник закрытия
       │
       ├─ gui_qt.py       — Qt-представление (PySide6-Essentials)
       │    └─ ui/        — тема, токены, общие виджеты
       └─ paths.py, version.py, i18n.py — данные, метаданные, локализация
```

Правило зависимостей:

- `gui_qt.py` знает про `controller.py`, но не наоборот.
- `ui/` знает только Qt и не импортирует бизнес-модули — то же правило,
  что для `gui_qt.py`.
- `controller.py` не импортирует ни `tkinter`, ни `PySide6`.
- Tkinter-представление (`gui.py`) удалено на шаге 19.
- `discovery.py` и `app_control.py` не знают ни про GUI, ни про контроллер.
- `elevation.py` не знает про GUI; это клиент + серверная функция.

---

## 3. Модули и ответственность

### `main.py`

- Включает DPI-awareness.
- Если первый аргумент `--elevated-close` — запускает повышенный помощник
  и выходит, не создавая окно.
- Разбирает `--fresh` и `--profile`, создаёт `AppController` и запускает
  `run_qt()`. Перед этим `paths.migrate_legacy_data()` переносит старые
  файлы в `%APPDATA%\AppDeck`, лог пишется в `%APPDATA%\AppDeck\app.log`.
  С `--fresh` временная папка (`tempfile.TemporaryDirectory`) хранит
  `settings.json`, `apps.json` и `apps_cache.json`: `fresh_environment()`
  перенаправляет `discovery.CACHE_PATH`/`APPS_CONFIG_PATH` и
  `i18n.OVERRIDE_PATH` (с восстановлением), а `AppController` получает
  временные `settings_path`/`apps_path`; реальные файлы пользователя не
  читаются и не меняются. В собранном exe (`sys.frozen`) `paths.py` берёт
  ресурсы из `sys._MEIPASS`, а данные — из `%APPDATA%\AppDeck`.
- `--profile` включает лёгкий модуль `perf.py`: тайминги импорта
  контроллера/Qt, создания окна, первого кадра (`Paint` viewport),
  загрузки списка, снимка и его применения, фильтра/поиска и записи
  `settings.json` печатаются в stderr как `[profile] … ms` и попадают в
  `perf.marks()`.

### `controller.py`

Класс `AppController` — единственное место, где живёт состояние приложения.

Поля:

```python
apps: list[AppInfo]                # результаты поиска + app_state
selected_ids: set[str]
profiles: list[Profile]            # именованные наборы приложений
settings: dict[str, Any]
busy: bool
last_refresh_at: datetime | None   # возраст кэша для подписи у кнопки
_base_apps: list[AppInfo]          # список до наложения статусов
```

Публичные методы:

```python
start()                       # первичная загрузка
load_apps(force: bool)        # async: скан или кэш
refresh_snapshot()            # снимок процессов для статусов
toggle(app_id)                # изменить выбор + сохранить
select_all(visible_ids)
clear_all(visible_ids)
plan() -> OperationResult     # dry-run
plan_preview(running=None) -> PlanPreview | None  # СТАРТ и СТОП для панели
run()                         # реальный СТАРТ, async
stop()                        # СТОП: закрыть выбранные запущенные, async
add_manual_app(...)           # запись в apps.json + перезагрузка списка
running_applications()        # процессы + открытые окна для импорта
find_by_target(target)        # AppInfo по пути запуска или None
is_listed(target, args=())    # есть ли такая запись в списке
add_running_apps(entries)     # импорт выбранных, аргументы сохраняются
ui_settings()                 # настройки интерфейса с умолчаниями
set_ui_setting(key, value)    # изменить и сразу сохранить
get_profiles()                # копия списка профилей
profile(profile_id)           # Profile по id или None
save_profile(name, app_ids, close_mode="all_others", *,
             close_app_ids=(), color="", profile_id=None)
delete_profile(profile_id)
duplicate_profile(profile_id)
run_profile(profile_id)          # async: план закрытия/запуска профиля
plan_profile(profile_id, running=None) # предпросмотр без выполнения
plan_draft_profile(app_ids, close_app_ids, close_mode, running=None)
sort_apps(apps, ...)          # сортировка списка (name/status/check/path)
set_app_status(id, key, bool) # favorite/hidden/locked/run_as_admin + сохранить
rename_app(id, name)          # пользовательское имя + сохранить
reset_name(id)                # вернуть имя автопоиска
launch_one(app_id)            # async: запуск одной строки, событие app_action
close_one(app_id)             # async: закрытие одной строки (защита проверяется)
remove_manual_app(app_id)     # удалить ручную запись и закрыть её процесс
app_busy(app_id)              # занятость конкретной строки
```

Статусы приложения хранятся в `settings.app_state` по `AppInfo.id`.
`_base_apps` — последний результат поиска без пользовательских статусов.
Методы статусов меняют запись в `settings`, вызывают `_remerge_apps()` и
испускают событие `"apps"`; список не сканируется заново. `selected_ids`
от переименования и смены статуса не меняются. `visible_apps(query="",
filter_key=None, running_ids=())` разбирает запрос через
`parse_search_query()`: известные операторы `is:running`, `is:favorite`,
`is:hidden`, `is:system` (без учёта регистра) становятся условиями И,
неизвестный `is:…` остаётся текстом. Текст через `app_matches_search()`
ищется без учёта регистра в `name`, `original_name`, `target` и
`process_names`. При заданном `filter_key` (`all`, `running`, `favorite`,
`system`, `protected`, `admin`, `hidden`)
применяет правило чипа через `matches_filter()`: скрытые видны только в
`hidden`, остальные чипы их исключают, `running` сверяется с переданным
множеством запущенных id. Явный оператор `is:hidden` передаёт
`allow_hidden=True` и показывает скрытые даже в чипе «Все».
`filter_key=None` сохраняет прежнее поведение Tk-версии (без фильтра чипа).
Для поиска и сортировки контроллер при смене списка `apps` один раз строит
`_search_haystacks` (строка `имя\0исходное\0путь\0процессы` в `casefold`),
`_sort_names` и `_sort_targets`; `visible_apps`/`count_visible` проверяют
подстроку в готовом haystack, а `sort_apps` получает предвычисленные ключи
(вне контроллера `_sort_text` кэшируется через `lru_cache`). Сортировка
вынесена в `sort_apps(apps, key="name", descending=True, running_ids=(),
selected_ids=(), name_keys=None, target_keys=None)` (и метод контроллера с
тем же контрактом): ключи `name` (без учёта регистра, `casefold`, «ё»
приравнена к «е»), `status` (кортеж активных статусов: запущено,
избранное, скрыто, защита, админ), `check` (отмеченные выше) и `path`;
сортировка стабильная. Профиль/массовые сценарии по-прежнему работают с
`selected_ids`: скрытые не попадают в выбор при скрытии и загрузке, но явно
отмеченные (например, в чипе «Скрытые» или профилем) участвуют.

`add_manual_app` отклоняет запись, если приложение с такими же
`(target, args)` уже есть в списке (`ManualAppError` с текстом «уже есть
в списке»). Дубль бесполезен: список и так содержит это приложение.
Системные утилиты (`SYSTEM_PROTECTED_EXECUTABLES`) при добавлении получают
`protected=True`.

События для представления (через `queue.Queue`):

```python
@dataclass
class ControllerEvent:
    kind: str          # "apps" | "result" | "error" | "log" | "busy"
                       # | "app_action" | "snapshot" | "profiles"
    payload: Any
```

`profiles` приходит после сохранения/удаления/дублирования профиля и после
загрузки приложений, если из профилей вычищены несуществующие id.

`app_action` — результат быстрого действия над одной строкой:
`{app_id, action: "launch"|"close", busy: bool, ok: bool, message: str}`.
Сначала приходит `busy=True`, затем итог; занятость хранится в
`_app_busy` и не блокирует остальные строки. `launch_one` считает
`ALREADY_RUNNING` успехом. `close_one` отказывает защищённым.
`remove_manual_app` разрешён только для `source == "manual"` и
незащищённых записей: удаляет запись из `apps.json`, снимает галочку,
пересобирает список и в фоне закрывает процесс; ошибки закрытия только
пишутся в журнал и не отменяют удаление.

Почему очередь, а не прямые вызовы: Tkinter можно трогать только из главного
потока. Контроллер выполняет долгие операции в фоне и кладёт события в очередь.
GUI опрашивает очередь через `root.after`. При переходе на Qt меняется только
тот, кто читает очередь.

### `storage.py`

- `load_settings()` / `save_settings()`.
- `normalize_settings()`: заполняет секцию `ui` умолчаниями из
  `UI_DEFAULTS` (`show_path`, `show_checkboxes`, `column_widths`,
  `column_widths_custom`, `details_open`, `filters_open`, `active_filter`,
  `sort`, `geometry`, `dialog_sizes`, `small_column_widths`), удаляет
  устаревшие ключи прежних групп и
  раскладки, нормализует `app_state` и `profiles`, отбрасывает значения
  неверного типа, сохраняет незнакомые ключи и не понижает
  `schema_version` (`SETTINGS_SCHEMA_VERSION = 8`). `load_settings()`
  остаётся «сырым»: нормализация — забота контроллера. При переходе со
  схемы 1 старое сохранённое умолчание сортировки `status/true` один раз
  заменяется на `name/true`. При переходе со схемы < 8 (и без
  `schema_version`) раскладка один раз сбрасывается к умолчаниям
  умолчаниям: `column_widths` — 50/120/320/600, `column_widths_custom=true`,
  `geometry=""`, `filters_open=false`, `dialog_sizes` — умолчания; остальные
  настройки (`show_path`, `show_checkboxes`, `active_filter`, `sort`,
  `details_open`) сохраняются. На схеме 8 пользовательские ширины, геометрия
  и размеры диалогов сохраняются.
- `DIALOG_SIZE_DEFAULTS` и `normalize_dialog_sizes()`: последние размеры
  диалогов (`settings`, `profile_editor`, `profile_picker`, `running_apps`)
  в `ui.dialog_sizes`; стороны целые, 200…4000 px, мусор и отсутствующие
  ключи заменяются умолчаниями.
- `normalize_small_column_widths()`: ширины колонок общих таблиц выбора
  (`check`, `name`, `path`, `window`) в `ui.small_column_widths`,
  40…4000 px; пустой словарь — стандартные ширины малых таблиц
  (`SMALL_COLUMN_WIDTH_DEFAULTS`: 50/200/440, «Окно» 240).
- `app_state` — словарь `{app_id: {favorite, hidden, locked, run_as_admin,
  name}}`, только известные статусы и непустые имена; умолчания не пишутся,
  пустые записи удаляются (`get_app_state`, `set_app_state_value`,
  `normalize_app_state`).
- `profiles` — список `{id, name, app_ids, close_app_ids, close_mode,
  color, order}`: `normalize_profiles()` отбрасывает мусор, чинит
  пустые/повторные id и пустые имена, дедуплицирует `app_ids` и
  `close_app_ids`, исключает пересечение (приоритет у запуска), проверяет
  `close_mode` по `PROFILE_CLOSE_MODES` (`none`, `selected`, `all_others`,
  `all_except`; при отсутствии мигрирует старый `close_unselected`:
  `true` → `all_others`, `false` → `selected`), для `none`/`all_others`
  очищает `close_app_ids`, проверяет `color` по палитре `PROFILE_COLORS`
  (без цвета — по позиции), сортирует по `order` и перенумеровывает
  0..N-1. Несуществующие id приложений убирает контроллер после загрузки
  списка.
- `load_apps_config()` / `save_apps_config()`.
- `add_manual_app(entry)` с обновлением существующей записи по
  `(target, args)` вместо создания дубликата. Контроллер вызывает его только
  после проверки на дубль, поэтому «обновление» остаётся внутренним
  предохранителем.
- `remove_manual_app(path, target, args=())` удаляет запись по тому же
  ключу `(target, args)`; отсутствие записи возвращает `False`, битый
  `apps.json` — `StorageError` (файл не перезаписывается).
- Атомарная запись: сначала временный файл в той же папке, затем `os.replace`.
- Сохранение `ensure_ascii=False`, отступ 2 пробела.

### `discovery.py`

Отвечает только за поиск и слияние источников.

Источники и приоритет при одинаковом `(target, args)`:

```text
manual             — высокий, но копия UWP-приложения отбрасывается
taskbar            — ярлык, закреплённый на панели задач
start_menu         — основной источник
desktop            — ярлык на рабочем столе
registry_app_paths — App Paths
registry_uninstall — Uninstall/DisplayIcon
portable           — папка с unins*.exe на локальном диске
cache              — только как сохранённый результат, не источник при force
```

Функции:

```python
discover_apps(config, sources=None) -> list[AppInfo]
load_or_discover(force=False, sources=None) -> list[AppInfo]
has_cache() -> bool                        # есть ли файл кэша
normalize_scan_sources(value) -> set[str]
cache_refreshed_at() -> datetime | None   # discovered_at из кэша, UTC
is_system_target(target) -> bool           # System32 / SysWOW64
is_system_component(name, target, ...)     # путь или защищённое имя
add_manual_app(...)      # через storage
```

Группы источников (`SCAN_SOURCE_KEYS`, S6): `shortcuts` (меню Пуск, рабочий
стол, панель задач), `registry` (App Paths + Uninstall), `uwp`
(`shell:AppsFolder`), `portable` (папки с деинсталлятором — долгий скан).
`sources=None` — все группы; словарь вида `{"shortcuts": true, ...}`
учитывает только включённые значения (выключенные пункты настроек реально
пропускаются); ручные записи из `apps.json` (`manual_apps`) загружаются
всегда. `load_or_discover()` передаёт `sources` только при
реальном скане (`force` или нет кэша). Настройка — `settings.json →
scan_sources` (все `true` по умолчанию).

`CACHE_VERSION = 14`; при изменении `AppInfo` или правил защиты версия
повышается, старый кэш игнорируется. `system` и `protected` вычисляются при
поиске и кэшируются, пользовательские статусы в кэш не попадают.
`AppInfo.icon_path` хранит путь к иконке из `IconLocation` ярлыка
(`_shortcut_icon_path()` отбрасывает `,index` и проверяет существование
файла); представление использует `icon_path or target`.

`_discover_portable()` закрывает случай «игра установлена в произвольную
папку без ярлыка и записи реестра». На локальных дисках смотрятся папки
первого и второго уровня; если в папке есть `unins*.exe`, из неё берётся
основной exe (похожий по имени на папку, иначе самый крупный). Служебные
`crash`, `unins*`, `setup*`, `update*` и защищённые процессы пропускаются.
Имя — FileDescription, а если его нет — имя папки. Так `D:\GTA San Andreas`
превращается в строку `GTA San Andreas` (`source=portable`).

`_merge_apps()` отбрасывает ручную запись, если она повторяет
автонайденное UWP-приложение: разные цели (`C:\...\notepad.exe` и
`shell:AppsFolder\...`), одинаковый набор процессов и нет аргументов. Так
Notepad остаётся одной автонайденной строкой с системным именем, а не
ручной копией «Блокнот» с корзиной. Ручные пресеты с аргументами и
дополнительными процессами сохраняются. Контроллер использует то же
правило в `find_by_target()`, `is_listed()` и `add_manual_app()`, чтобы
диалоги добавления не создавали дубль.

Поиск ярлыков:

- общее меню Пуск;
- пользовательское меню Пуск;
- закреплённые на панели задач
  (`%APPDATA%\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar`);
- общий рабочий стол;
- пользовательский рабочий стол.

Для каждого `.lnk`: цель, аргументы, рабочая папка, имя, `icon_path` из
`IconLocation` (если файл иконки существует). Отбрасываются:
не `.exe`, несуществующие файлы, системные каталоги, защищённые процессы,
шаблоны исключений.

Реестр:

- `HKCU\Software\Microsoft\Windows\CurrentVersion\App Paths`
- `HKLM\Software\Microsoft\Windows\CurrentVersion\App Paths`
- `HKLM\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths`
- аналогичные три ветки `...\Uninstall`

Фильтры для `Uninstall`:

- есть `DisplayName`;
- `SystemComponent` не равен 1;
- нет `ParentKeyName`;
- `ReleaseType` не `Update`/`Hotfix`/`Security Update`;
- `DisplayIcon` после очистки указывает на существующий `.exe`;
- имя и путь не попадают под `exclude_*`;
- это не деинсталлятор (`unins*`, `uninstall*`, `setup*`).

Если `DisplayIcon` указывает на `.dll` или на папку — запись пропускается.
Это сознательное ограничение первого этапа: лучше меньше мусора.

### `app_control.py`

Отвечает только за процессы и модель приложения.

```python
@dataclass(frozen=True)
class AppInfo:
    id: str
    name: str
    target: str
    args: tuple[str, ...] = ()
    processes: tuple[str, ...] = ()
    working_directory: str = ""
    source: str = "start_menu"
    protected: bool = False   # защищённая утилита или never_close (базово)
    allow_protected_close: bool = False  # настройка разрешает закрытие базовой защиты
    system: bool = False      # System32, SysWOW64 или защищённое имя
    favorite: bool = False
    hidden: bool = False
    locked: bool = False      # пользовательский замок
    run_as_admin: bool = False
    custom_name: str = ""
    original_name: str = ""   # имя автопоиска; name — эффективное
```

`system_protected` — свойство: `protected and not allow_protected_close`
(действующая системная защита). `is_protected` — свойство:
`system_protected or locked`. `system` — только признак компонента Windows:
расположение в `System32` само по себе защитой не является (Блокнот
закрывается, `cmd.exe` по умолчанию нет). `protected` вычисляется по
`is_system_protected` и `never_close_processes` из `apps.json`.
`allow_protected_close` — признак включённой настройки
`security.allow_close_system_protected` (по умолчанию `false`), который
контроллер проставляет при пересборке `AppInfo`. `close_app` и
`plan_close_actions` учитывают `system_protected`, `PROTECTED_PROCESSES`
остаются запрещены всегда; собственный PID всегда исключается, защита
родительских PID убрана. `plan_actions` (СТАРТ) только планирует запуск
выбранных: закрытие невыбранных удалено, поэтому его `to_close` и
`protected_skipped` пусты.

Ключевые функции:

```python
running_process_snapshot() -> ProcessSnapshot
is_running(app, running=None) -> bool
launch_app(app) -> tuple[bool, str]
close_app(app, denied=None) -> tuple[int, list[str]]
plan_actions(...) -> ([], to_launch, skipped, [])  # СТАРТ только запускает
plan_rows(...) -> PlanOverview          # план СТАРТА + notes
plan_stop_rows(...) -> StopOverview     # цели СТОПа с зависимостью лаунчеров
apply_actions(...) -> OperationResult   # запуск выбранных, без закрытий
plan_close_actions(...) -> (to_close, not_running, protected_skipped)
apply_close_actions(..., denied=None) -> OperationResult
```

`close_app` при `AccessDenied` добавляет в `denied` не просто PID, а
`ProcessIdentity(pid, create_time, name, app_name)`. Это нужно помощнику,
чтобы не убить чужой процесс, если PID успел переиспользоваться.

`ProcessSnapshot` хранит `names`, `by_dir` и `arguments` (аргументы
`cmdline[1:]` процессов по имени). `running_process_snapshot(query=None)`
без запроса заполняет все три прежним полным проходом psutil (совместимость
и тесты); с `SnapshotQuery` сначала берёт только имена через дешёвый Win32
Toolhelp (`_toolhelp_processes`), а `exe`/`cmdline` читает лишь для
лаунчеров с несколькими наборами аргументов (`argument_names`) и процессов,
чья «фамилия» совпадает с приложениями и чья папка входит в `wanted_dirs`.
`snapshot_query(apps)` собирает этот запрос; при недоступности Toolhelp
выполняется полный проход. `running_ids_for_snapshot(snapshot, apps,
previous=..., previous_running_ids=..., previous_app_ids=...)` сравнивает
предыдущий и новый снимок по секциям `names`/`by_dir`/`arguments` и
вызывает `matches()` только для затронутых приложений, сохраняя статус
остальных.

`matches(app, siblings=())` для группы одного exe с разными аргументами
(`_is_launcher_preset`) сверяет аргументы приложения с командной строкой
процесса: Riot Client без аргументов считается запущенным при любом
процессе `RiotClientServices.exe`, а League/TFT — только когда в командной
строке есть их `--launch-product`/`--launch-patchline`. Для одиночного exe
с аргументами (Chrome-ярлык) действует прежнее правило по имени; старый
снимок без `arguments` тоже работает по имени. Вызовы `snapshot.matches()`
в `plan_actions`, `plan_close_actions`, `plan_stop_rows` и GUI передают
список приложений/группу, чтобы правило вариантов знало соседей.

Массовые запуск и закрытие — последовательная очередь в одном фоновом
worker контроллера: `_close_apps` и цикл `launch_app` в `apply_actions`
обрабатывают приложения по одному, ошибка одного не срывает остальные.
После `kill()` `_force_terminate` ждёт завершения (`wait_procs`) и
возвращает оставшиеся живые процессы; `close_app` тогда не считает
приложение закрытым и добавляет ошибку, `_close_apps` — не пишет его в
`closed`.

### `elevation.py`

Клиент и серверная часть для закрытия с правами администратора.

Клиент:

```python
is_elevated() -> bool
close_elevated(requests, timeout=20) -> ElevationResult
```

Сервер:

```python
elevated_close_main(argv) -> int
```

Протокол описан ниже.

### `gui.py` (удалён на шаге 19)

Запасной Tkinter-интерфейс удалён вместе с флагом `--ui tk`; в сборке и
тестах остался только Qt. Диалог «Из запущенных и окон» живёт в `gui_qt.py`
и использует те же функции `app_control`/контроллера.

Импорт из запущенных (`app_control`):

```python
list_running_applications() -> list[RunningApplication]   # процессы
list_window_applications()  -> list[RunningApplication]   # открытые окна
display_name(path) -> str                                 # FileDescription
same_installation(target, exe) -> bool                    # один exe, вложенные папки
same_app_family(target, exe) -> bool                      # родственный процесс
has_listed_ancestor(pid, paths, own_exe="") -> bool       # потомок приложения из списка
```

- Процессы: абсолютные `.exe` вне `C:\Windows` и `WindowsApps`, без
  защищённых, своего PID и служб. Исключение —
  `SYSTEM_PROTECTED_EXECUTABLES` (`cmd.exe`, `powershell.exe`,
  `windowsterminal.exe` и подобные): показываются и импортируются как
  защищённые.
- Окна: `EnumWindows` → PID владельца → процесс. Консольные окна
  пропускаются: за окном консоли может стоять оболочка, батник или дочерний
  процесс, и угадывать, что именно добавить, — хрупко. `conhost.exe`/
  `openconsole.exe` и класс `ConsoleWindowClass` не разбираются «хитрыми»
  путями; такой процесс добавляется вручную или из списка запущенных.
- В списке запущенных процессов аргументы командной строки сохраняются у
  консольных программ — подсистема `IMAGE_SUBSYSTEM_WINDOWS_CUI` читается
  из PE-заголовка. Так пресет (`general (ALT11).bat` → `winws2.exe`)
  добавляется с параметрами, а не пустым.
- `controller.running_applications()` объединяет оба списка по
  `(путь, args)`; запись с заголовком окна предпочитается; потомки
  приложений из списка отбрасываются.
- Дубль определяется по `same_installation` (тот же exe, папки вложены) или
  `same_app_family` (общий префикс имени в той же папке). Если у запущенной
  записи нет аргументов, аргументы ярлыка не сравниваются: у Chrome на
  панели задач `--source-shortcut-location=taskbar`, но это тот же Chrome.
- Диалог перечитывает список по кнопке **Обновить список** (F5); загрузчик
  передаётся в `RunningAppsDialog` как callable, поэтому представление не
  трогает psutil напрямую.

---

## 4. Потоки данных

### Загрузка списка

```text
GUI: пользователь нажал кнопку-иконку обновления
  → controller.load_apps(force=True) в фоне
      → discovery.discover_apps()
          → меню Пуск + рабочий стол + реестр
          → слияние с manual_apps
          → дедупликация и сортировка
      → save_cache()
      → selected_ids пересекается с новыми id
      → last_refresh_at = now
  → событие "apps"
  → GUI перерисовывает таблицу и подпись «обновлено только что»
```

При старте контроллер читает `discovered_at` из `apps_cache.json`:
`last_refresh_at` показывает возраст кэша, а не время запуска. После
принудительного скана ставится текущее время; подпись пересчитывается
раз в 30 секунд, точное локальное время — в tooltip.

### Обновление статусов

```text
GUI каждые 3 секунды
  → controller.refresh_snapshot()
      → app_control.running_process_snapshot()  # один проход psutil
  → GUI для каждой строки: snapshot.matches(app)
```

Один снимок на все приложения, а не отдельный проход на каждое.

### СТАРТ

```text
GUI: пустой выбор → подсказка, СТАРТ не выполняется; подтверждений нет
  → controller.run() в фоне
      → snapshot = running_process_snapshot()
      → plan_actions(selected, apps, snapshot)   # только to_launch/skipped
      → для to_launch: launch_app(app)
          работающий лаунчер получает выбранный режим (allow_running)
      → для уже запущенных: skipped, ничего не делаем
  → событие "result"
  → GUI показывает журнал и ошибки
```

Невыбранные приложения не закрываются и UAC не запрашивается: закрытие
живёт только в режиме СТОП.

### Живой план и проверка

```text
GUI: выбор/статусы → debounce 275 мс
  → controller.plan_preview(последний снимок)
      → PlanPreview
          start = plan_rows(selected, apps, snapshot)
              → plan_actions(...) → PlannedAction(section=...)
          stop  = plan_stop_rows(selected, apps, snapshot)
              → plan_close_actions(...) + зависимость лаунчеров
  → pop-up «Сводка» нижнего бара: «Откроется» (при нажатии на СТАРТ) и
    «Закроется» (при нажатии на СТОП) двумя колонками-списками

тот же снимок процессов обновляется раз в 3 секунды; при busy сводка
не пересчитывается и остаётся в прежнем состоянии.
```

`apply_actions` использует тот же `plan_rows`, а `apply_close_actions` —
`plan_stop_rows`, поэтому сводка не может разойтись с реальными
действиями. Защищённые приложения не попадают в закрытие; лаунчер с
зависимым выбранным приложением тоже не считается закрываемым. Пустой
выбор помечается в `PlanOverview.empty_selection`, GUI показывает только
надпись «запускать нечего» без колонок.

Старый `controller.plan()` с `dry_run=True` сохранён для совместимости;
`close_elevated` в пробном режиме не вызывается.

### СТОП

```text
GUI: кнопка активна, если среди выбранных есть запущенные незащищённые
  → controller.stop() в фоне
      → snapshot = running_process_snapshot()
      → plan_close_actions(selected, apps, snapshot)
          выбираются только выбранные запущенные; невыбранные не трогаются
          группа (один exe с разными аргументами) закрывается один раз
      → защищённые (по умолчанию; при `security.allow_close_system_protected`
        защита системных утилит/`never_close_processes` снята, но
        `PROTECTED_PROCESSES` и собственный PID по-прежнему пропускаются)
      → лаунчер не закрывается, если от него зависит оставленное открытым
        приложение (заметка в результате)
      → для to_close: общий с СТАРТ цикл close_app(app, denied)
      → один UAC, если есть denied
  → событие "result" с close_only=True
```

Ничего не запускается, подтверждений и порога в 5 приложений нет,
невыбранные приложения остаются открытыми. Кнопка `СТОП` стоит рядом
с `СТАРТ`, вторичный стиль, tooltip называет число целей.

---

## 5. Мягкое закрытие

Сейчас `close_app` вызывает `psutil.Process.terminate()`. На Windows это
`TerminateProcess` — процесс не получает возможности сохранить состояние.
Chrome после такого завершения считает сессию аварийной и предлагает
восстановить вкладки. Это не ошибка утилиты, а следствие жёсткого закрытия.

### Целевое поведение

1. Собрать целевые процессы и их дочерние процессы (как сейчас).
2. Найти среди них видимые top-level окна и отправить каждому `WM_CLOSE`
   (`0x0010`) через `PostMessageW`.
3. Подождать `graceful_timeout` секунд (по умолчанию 5), пока закроются
   окна или завершатся сами процессы.
4. Для оставшихся процессов:
   - если у процесса не было видимых окон — это фоновый процесс, его можно
     завершить принудительно;
   - если окно исчезло или свернулось (`IsIconic`), а процесс жив —
     приложение ушло в трей. Дать ему короткую паузу
     (`TRAY_SETTLE_TIMEOUT`, 0,5 с) и завершить принудительно при
     `close_tray_apps=True` (по умолчанию);
   - если видимое несвёрнутое окно осталось — вероятно, показывается диалог
     сохранения. По умолчанию **не убивать**, а записать в журнал «ожидает
     подтверждения»;
   - принудительное завершение при оставшемся окне — только если включена
     настройка `force_close_after_timeout`.
5. `AccessDenied` собирать в `denied` для повышенного помощника.

### Почему `WM_CLOSE`, а не `taskkill`

- `taskkill` без `/F` тоже отправляет `WM_CLOSE`, но ведёт себя по-разному
  для консольных приложений и возвращает локализованный текст ошибки.
- Свой `EnumWindows` + `PostMessageW` даёт контроль: мы точно знаем, каким
  PID принадлежит окно, и не трогаем чужие окна.
- Для консольных приложений без окон остаётся принудительное завершение;
  это ожидаемо.

### Важные нюансы

- Chrome: `WM_CLOSE` нужно отправить всем видимым окнам браузера. Когда
  закрывается последнее, Chrome завершается нормально и сохраняет сессию.
  Если у пользователя включено «Продолжать с того же места», вкладки
  откроются сами; если нет — это уже настройка Chrome, а не потеря данных.
- Приложения в трее на `WM_CLOSE` скрывают окно или сворачивают его, но
  процесс остаётся. Утилита отличает это от диалога сохранения: если
  видимых несвёрнутых окон больше нет, процесс завершается принудительно
  (`forced_closed`). Отключить поведение можно настройкой
  `close_tray_apps=false`; тогда такие приложения останутся в
  `awaiting_user`.
- Диалог «Сохранить изменения?» нельзя закрывать автоматически: это решение
  пользователя. Поэтому при оставшемся видимом окне по умолчанию — не убивать.
- Для браузеров и игр мягкое закрытие может занимать несколько секунд.
  Это нормальная плата за сохранение состояния.
- После принудительного `kill()` утилита ждёт завершения процесса (до 2 с);
  если процесс остался жив, он попадает в ошибки и не считается закрытым.

### Зависимости лаунчеров

Лаунчер и его игры могут быть одним exe с разными аргументами (Riot Client,
League of Legends, TFT) или разными exe (Steam и игра). Закрывать лаунчер,
пока через него работает выбранное приложение, нельзя: закроется и игра.

- Если один exe имеет несколько наборов аргументов, выбранный режим
  передаётся уже работающему лаунчеру: `launch_app(app, allow_running=True)`.
  Повторный запуск того же exe без аргументов по-прежнему запрещён.
- Перед закрытием проверяется родство процессов: если процесс выбранного
  и уже работающего приложения является потомком закрываемого, закрытие
  отменяется, а в журнал пишется «X не закрыт: от него зависит Y». Это не
  ошибка и не показывает предупреждение.
- Если запуск всё же пропущен из-за гонки («уже запущено»), это попадает
  в `skipped`, а не в `errors`.

### API

```python
def close_app(
    app: AppInfo,
    denied: list[ProcessIdentity] | None = None,
    graceful: bool = True,
    graceful_timeout: float = 5.0,
    force_after_timeout: bool = False,
    close_tray_apps: bool = True,
) -> CloseOutcome:
    ...
```

`OperationResult` дополняется:

```python
graceful_closed: list[str]   # закрылись после WM_CLOSE
forced_closed: list[str]     # пришлось завершать принудительно
awaiting_user: list[str]     # остались с видимым диалогом
```

### Тесты

- окно получает `WM_CLOSE`, процесс завершается — `graceful_closed`;
- окно спряталось в трей, процесс жив — `forced_closed`, процесс завершён;
- окно свернулось (`IsIconic`), процесс жив — `forced_closed`;
- окно не реагирует и остаётся видимым, `force_after_timeout=False` —
  `awaiting_user`, процесс жив;
- окно не реагирует, `force_after_timeout=True` — `forced_closed`;
- процесс без окон — сразу принудительное завершение;
- `AccessDenied` попадает в `denied`, а не в общий текст ошибки;
- режим лаунчера передаётся работающему exe с `allow_running=True`;
- работающий потомок отменяет закрытие родителя и даёт пояснение в журнале;
- гонка «уже запущено» не попадает в ошибки.

---

## 6. Протокол повышения прав

### Почему не весь GUI elevated

Если запустить `pythonw.exe main.py` с правами администратора, все дочерние
процессы унаследуют повышенный токен. Chrome, Discord и игры стартуют
elevated: drag&drop из Проводника может перестать работать, автообновление
и античит могут вести себя непредсказуемо. Поэтому elevated только помощник,
который ничего не запускает, а только завершает процессы.

### Запрос

Файл `%TEMP%\appdeck\close-<uuid>.json`:

```json
{
  "created_at": "2026-12-06T12:00:00+00:00",
  "processes": [
    {
      "pid": 12596,
      "create_time": 1765000000.123,
      "name": "RevoUnin.exe",
      "app_name": "Revo Uninstaller"
    }
  ]
}
```

### Результат

Файл `%TEMP%\appdeck\result-<uuid>.json`:

```json
{
  "closed": [12596],
  "failed": [
    {"pid": 12596, "error": "AccessDenied"}
  ],
  "errors": []
}
```

### Запуск помощника

```text
ShellExecuteW(
  None,
  "runas",
  sys.executable,
  "main.py --elevated-close <request> <result>",  # из исходников
  # или "--elevated-close <request> <result>"      # из собранного exe
  cwd,
  SW_HIDE,
)
```

- Возврат `<= 32` — ошибка; `5` и `1223` — пользователь отменил UAC.
- Клиент ждёт появления файла результата до 20 секунд.
- Помощник проверяет `is_elevated()`; если прав нет — пишет ошибку.
- Для каждого PID: открыть процесс, сверить `pid`, `create_time`
  (допуск 0.01 с) и имя. Несовпадение — пропустить, не убивать.
- Сначала `terminate()`, затем `wait_procs(timeout=3)`, затем `kill()`.
- Помощник не принимает имена приложений, пути или команды — только PID
  с идентификатором, который нельзя подделать переиспользованием PID.

### Ограничения

- UAC показывается один раз на СТАРТ, если есть хотя бы один denied-процесс.
- Если пользователь отменил UAC, остальной прогон уже выполнен; в журнале
  появляется понятная ошибка.
- Если приложение защищено античит-драйвером, даже elevated может не помочь.
  Это честная ошибка, а не зависание.

---

## 7. Поиск приложений: детали

### Ярлыки

Для каждого `.lnk`:

- `TargetPath` должен существовать и иметь расширение `.exe`;
- `Arguments` разбираются на токены;
- `WorkingDirectory` сохраняется, если указана;
- имя — имя файла ярлыка без расширения;
- `source` — `start_menu` или `desktop`.

Дедупликация:

- ключ `(normalize_target(target), args)`;
- при совпадении выбирается запись с более высоким приоритетом источника;
- внутри одного источника — более простое имя и меньше аргументов;
- одинаковые имя+цель+аргументы схлопываются в одну строку.

### Реестр `App Paths`

- Имя подключа — обычно `chrome.exe`.
- Значение по умолчанию — путь к exe.
- Имя приложения: имя файла без `.exe` (или `FileDescription`, если позже
  добавим чтение версии).
- `source = "registry_app_paths"`.

### Реестр `Uninstall`

- `DisplayName` — имя.
- `DisplayIcon` — путь к exe, иногда с `,0` или `,-123`.
- Очистка: убрать кавычки, обрезать суффикс после последней запятой, если
  это число, раскрыть переменные окружения.
- Если после очистки это не существующий `.exe` — пропустить.
- `source = "registry_uninstall"`.

---

## 8. Безопасность

Инварианты, которые нельзя нарушать:

1. Закрываются только приложения из управляемого списка.
2. Собственный PID и `PROTECTED_PROCESSES` не закрываются никогда. Защита
   родительских PID убрана.
3. `PROTECTED_PROCESSES` не попадают в список и не запускаются.
4. `never_close_processes` (только из `apps.json`, без встроенного OpenCode)
   видны и запускаются, но по умолчанию не закрываются. Консоли
   (`cmd.exe`, `powershell.exe`, `pwsh.exe`, `windowsterminal.exe`) входят в
   `SYSTEM_PROTECTED_EXECUTABLES` и тоже защищены по умолчанию: закрытие
   терминала убило бы запущенные в нём процессы.
5. Родственные процессы ищутся только в папке приложения и только с тем же
   префиксом имени. Нельзя переходить к «закрыть всё из папки».
6. Elevated-помощник принимает только PID + create_time + имя. Никаких
   произвольных команд.
7. Ошибка одного приложения не срывает весь прогон.
8. Перед массовым закрытием доступен dry-run.
9. Мягкое закрытие не подтверждает диалоги за пользователя. Если приложение
   спрашивает «Сохранить изменения?», оно остаётся открытым, пока пользователь
   не ответит.
10. Лаунчер не закрывается, если от него зависит выбранное и уже работающее
    приложение: иначе игра закроется вместе с ним.
11. Импорт из окон не ослабляет защиту: окна служб, `WindowsApps` и
    `Windows\System32` (кроме `SYSTEM_PROTECTED_EXECUTABLES`) отбрасываются,
    а добавленные системные утилиты получают `protected=True`.
12. Дубль не создаётся: проверяются вложенные папки одного exe и родственные
    процессы; потомки уже управляемых приложений в список не попадают.
13. `settings.json` → `security.allow_close_system_protected` (по умолчанию
    `false`) — единственный способ разрешить закрытие
    `SYSTEM_PROTECTED_EXECUTABLES` и `never_close_processes`. Включение
    требует подтверждения в настройках, пишется предупреждением в журнал и
    «Сводку»; профили подчиняются той же настройке, но по-прежнему
    игнорируют пользовательский `locked`.

---

## 9. Тестирование

### Юнит-тесты без Windows-зависимостей

- `app_control`: матчер, группы, защита, изоляция ошибок, denied-сбор,
  мягкое закрытие (`WM_CLOSE`, таймаут, `awaiting_user`), перечисление окон
  с подменённым `process_factory` (консоль, службы, `WindowsApps`).
- `discovery`: парсинг аргументов, дедупликация, приоритет источников
  (включая ярлык на панели задач), очистка `DisplayIcon`, фильтры `Uninstall`.
- `storage`: атомарная запись, обновление существующей ручной записи,
  отказ защищённым процессам.
- `elevation`: сериализация запроса, проверка identity, обработка отмены UAC,
  таймаут результата.
- `controller`: выбор, pruning, plan/run с подменёнными discovery/control.

### Живые проверки

- Блокнот: запуск, закрытие, dry-run.
- Chrome: множество процессов, нормальное закрытие без «аварийного»
  восстановления вкладок.
- Riot: helper-процесс и группа лаунчера.
- CPU-Z: запуск через UAC.
- Revo/WinRAR от администратора: закрытие через помощник, один UAC.
- Портативное приложение: добавление вручную и из запущенных.
- Портативное приложение, закреплённое на панели задач: находится автопоиском.
- Консольный пресет (`general (ALT11).bat` → `winws2.exe`): находится в
  списке запущенных процессов и добавляется вручную с аргументами; из окон
  консольные процессы не импортируются.
- Discord: процесс из `app-1.0.9271` не создаёт дубль ярлыка.
- Кнопка «Обновить список»: новое приложение, открытое при открытом диалоге,
  появляется после обновления.
- Ярлык только на рабочем столе: появляется после скана.
- Приложение только в реестре: появляется после скана.

---

## 10. Упаковка

- `--onedir` — выбранный вариант: папка `dist\AppDeck` с `AppDeck.exe` и
  `_internal`. Быстрый старт, меньше ложных срабатываний антивируса.
- Сборка — `tools\build_exe.ps1`: пересобирает локали и `assets/app.ico`
  (`tools/build_icon.py`), затем запускает PyInstaller со спеком
  `AppDeck.spec`. Иконка exe и окна — `assets/app.ico`.
- `--onefile` не используется: распаковка в `%TEMP%` замедляет старт и
  чаще вызывает вопросы антивирусов.
- `--uac-admin` не нужен: elevated только помощник, а не всё приложение.
- В собранном exe помощник запускается тем же файлом с аргументом
  `--elevated-close`, отдельный helper.exe не нужен.
- Пользовательские файлы (`settings.json`, `apps.json`, `apps_cache.json`,
  `icons_cache/`, `app.log`, `strings_override.tsv`) живут в
  `%APPDATA%\AppDeck`; в exe и `_internal` — только значения по умолчанию.
  При первом запуске `paths.migrate_legacy_data()` копирует старые файлы из
  папки программы или `%APPDATA%\apps-opener`, не перезаписывая новые.

---

## 11. Qt-интерфейс и новые возможности

Схема релиза 1.0.0:

```text
main.py
  ├─ controller.py
  └─ gui_qt.py    (PySide6-Essentials, единственный интерфейс)
```

Tkinter-представление и флаг `--ui` удалены на шаге 19. В `gui_qt.py`
только виджеты, модель таблицы, delegate и реакция на события контроллера.

Историческая справка (состояние на 2026-12-23): работают поиск, плоская
таблица с галочками, статусами и
иконками приложений, СТАРТ,
журнал, ручное добавление `.exe` (`QFileDialog`), импорт из запущенных и
окон (`RunningAppsDialog`: таблица выбора с галочками, поиск,
«Выбрано: N», «Снять выбор», «Обновить список»/F5, «Отмена» и неактивная
без выбора «Добавить»; уже добавленные строки приглушены с подсказкой
«Уже в списке»; двойной клик не добавляет),
обновление списка и настройки интерфейса. Результаты и ошибки
показываются модальными окнами, как в Tk. Колонки: выбор → состояние →
приложение → путь; путь скрыт по умолчанию. Строка заголовков
видна всегда и названа: «Выбор», «Состояние», «Приложение», «Путь»; все
четыре сортируются кликом. Групп, заголовков-категорий и правой колонки
больше нет. Под таблицей в обычном потоке — нижний бар (36 px)
с кнопкой обновления слева и сводкой «Обновлено / Найдено / Запущено»,
справа кнопка «Дополнительно»; над баром поверх таблицы (pop-up, таблица
не сжимается) открывается карточка «Журнал и сводка» (200 px). Над баром
(а при открытой карточке — над ней) поверх таблицы плавает плашка
фильтров-чипов «Все / Запущенные / Избранное / Системные / Защищённые / От
администратора / Скрытые» со счётчиками.
Окно по умолчанию 1280×720 (минимум 760×560); диалоги центрируются через
`CenteredDialog` (умолчания и минимумы: настройки 940×480 / min 460×320,
редактор профиля 700×400 / min 540×400, пикер 780×440 / min 600×420,
импорт запущенных 840×480 / min 560×400). Последние размеры диалогов
хранятся в `ui.dialog_sizes` и применяются в `App` перед `exec()`;
исключение — пикер из редактора профиля: его размеры редактор передаёт
через `dialog_sizes`/`on_dialog_size`. Содержимое и футер диалогов строятся
общими помощниками `build_dialog_layout`/`build_dialog_footer`, кнопки —
`dialog_button` высоты `DIALOG_BUTTON_HEIGHT` (34 px) с курсором-пальцем.

Кнопка обновления — `refresh_button` с иконкой и текстом «Обновить список»
в нижнем баре слева от подписей; возраст и точное время показываются в её
tooltip, а текущий возраст — подписью «Обновлено: …» там же. В окне
«Добавить из запущенных и окон» такая же кнопка слева внизу тоже с иконкой.
Кнопка `refresh_age_value`: возраст
берётся из `controller.last_refresh_at`, при старте из `apps_cache.json`,
после принудительного скана — текущее время.

### Первый запуск и источники сканирования (S6)

- Первый запуск определяется контроллером (`AppController.is_first_run`):
  на момент создания нет ни `settings.json`, ни кэша автопоиска (при
  `--fresh` — всегда). `main.run_qt()` до создания главного окна показывает
  `FirstRunWindow` — отдельное окно-онбординг (720×740, мин. 600×640) из
  четырёх шагов с точками прогресса, «Назад»/«Далее» и плавной сменой:
  1) язык — `ChoiceCard`-карточки `ru`/`en`/`zh` с флагами; выбор сразу
     вызывает `i18n.set_language()` + `refresh_texts()` и пересобирает
     страницы, чтобы приветствие и остальные шаги были на выбранном языке;
  2) знакомство — 2×2 карточки возможностей (`featureCard`: иконка, заголовок,
     описание);
  3) тема — `ChoiceCard`-карточки `dark`/`light` (выбор сохраняется в `ui.theme`);
  4) источники — 4 кликабельные карточки (`ChoiceCard`: клик в любом месте
     переключает галочку, Space/Enter тоже, hover и `selected=true`),
     по умолчанию все включены, кнопка «Начать».
  «Начать» сохраняет язык, тему и `scan_sources` (`controller.set_ui_setting`,
  `set_scan_sources`), после чего открывается главное окно и запускается скан;
  закрытие окна отменяет запуск. `main.first_run_sources()` возвращает
  `{"scan_sources", "language", "theme"}` или `None`.
- В `SettingsDialog` — секция «Сканирование» с теми же 4 чекбоксами
  (`scan_source_changed` → `set_scan_sources`). Без диалогов и без
  автоматического пересканирования: изменения применятся при следующем
  нажатии «Обновить список».
- Причина `busy` хранится в `controller.busy_reason` («Сканирование
  источников…», «Обновление списка…», «Запуск выбранных приложений…» и т. п.)
  и очищается в `_set_idle()`. `controller.busy_hides_rows` — `True` у
  загрузки/скана/обновления (таблица закрывается оверлеем), `False` у
  СТАРТ/СТОП/профиля (строки остаются видны).
- Оверлей загрузки — `BusyOverlay` (`ui/widgets.py`, дочерний виджет
  `table.viewport()`): непрозрачный фон `SURFACE`, по центру круговая
  анимация (`QPainter`, дуга `ACCENT`, таймер 16 мс) и причина/статус под
  ней; плавное появление/исчезновение (`QGraphicsOpacityEffect`,
  `QPropertyAnimation` 160 мс). Полоса `busyProgress` из нижнего бара убрана.
- Иконки: `AppIconCache(cache_dir=controller.icon_cache_dir())` —
  дисковый PNG-кэш в `icons_cache/` рядом с `apps_cache.json` (ключ — путь,
  mtime, размер, логический размер и DPR; `icons_cache/` в `.gitignore`,
  при `--fresh` — во временной папке). После события `apps`/`prefill`
  `App._start_icon_preload()` ставит в очередь все недостающие иконки и
  грузит их порциями в главном потоке (бюджет `ICON_PRELOAD_BUDGET_MS = 7` мс
  на тик); во время скана/обновления оверлей остаётся до конца предзагрузки
  и показывает «Загрузка значков… N из M», затем плавно исчезает — таблица
  открывается сразу со значками, прокрутка не подгружает их на ходу.

### Настройки интерфейса

- Кнопка-шестерёнка (`assets/icons/settings.svg`, `QToolButton` 36×36)
  открывает `SettingsDialog`: секция «Сканирование» (4 источника; смена
  просто сохраняется, окно не показывается), «Показывать колонку „Путь“»,
  «Показывать колонку с галочками», «Разрешить закрывать защищённые системные
  утилиты, консоли и never_close_processes». Содержимое прокручивается
  (`settingsScroll`), футер остаётся на месте. В `ui` добавлены `language`
  (`system`/`ru`/`en`/`zh`, умолчание `system`) и `theme`
  (`system`/`dark`/`light`, умолчание `dark`).
- Изменения живые: диалог только испускает `setting_changed`, окно вызывает
  `controller.set_ui_setting()`, скрывает/показывает колонку пути и колонку
  «✓». Те же `show_path`/`show_checkboxes` применяются к таблицам пикера и
  окна запущенных через `CheckableTable.set_column_visibility()` (скрытие
  во view, индексы модели не меняются; `App` передаёт настройки диалогам,
  редактор — пикеру). В таблицах выбора «Путь» по умолчанию скрыт. Кнопка
  «•••» встроена в ячейку названия, поэтому отдельной настройки для неё нет.
- Опасная настройка `security.allow_close_system_protected` (по умолчанию
  `false`) переключается отдельным сигналом `security_setting_changed`:
  включение требует подтверждения `QMessageBox.warning` (кнопки Yes/Cancel;
  Cancel возвращает чекбокс), затем `controller.set_security_setting()`
  пересобирает список, сохраняет `settings.json`, пишет предупреждение в
  журнал и сбрасывает подпись плана. Пока настройка включена, «Сводка»
  показывает строку-предупреждение `summaryNotice`. `PROTECTED_PROCESSES` и
  собственный PID остаются защищены всегда.
- Кнопка «Сбросить оформление к умолчаниям» (`reset_ui_button`,
  сигнал `reset_ui_requested`) после подтверждения `QMessageBox.question`
  вызывает `controller.reset_ui_settings()` (откат при ошибке записи),
  `App._apply_ui_settings()`, `apply_saved_column_widths()`, меняет размер
  окна на 1280×720 и синхронизирует `SettingsDialog.sync_ui_settings()`.
- `settings.json` → `ui.show_path` (`false`), `ui.show_checkboxes`
  (`true`), `ui.column_widths`
  (`{"check": 50, "status": 120, "name": 320, "path": 600}` —
  умолчания), `ui.column_widths_custom` (`true` — ширины
  применяются при старте),
  `ui.details_open` (`false` — pop-up «Журнал и сводка» скрыт),
  `ui.filters_open` (`false` — плашка чипов скрыта до «Фильтров»),
  `ui.active_filter` (`"all"`), `ui.sort` (`{"key": "name",
  "descending": true}`), `ui.geometry` (base64 от `saveGeometry()`, по
  умолчанию пусто), `ui.dialog_sizes` (умолчания диалогов),
  `ui.small_column_widths` (ширины колонок малых таблиц; пусто —
  стандартные 50/200/440 ± «Окно» 240),
  `security.allow_close_system_protected` (`false`),
  `schema_version = 8`.
  `storage.normalize_settings()` заполняет умолчания, проверяет типы
  и сохраняет незнакомые ключи; `schema_version` не понижается.
  Устаревшая настройка `ui.actions_in_context_menu` удаляется при
  нормализации; ширины удалённых колонок (`actions`, `more`) игнорируются.
  Устаревшие ключи раскладки `ui.splitter_sizes`, `ui.plan_splitter_sizes`,
  `ui.body_splitter_sizes`, `ui.side_splitter_sizes`, `ui.collapsed_groups`,
  `ui.show_plan`, `ui.show_log` и `ui.sort_pinned` удаляются при
  нормализации.
- `storage.normalize_column_widths()` оставляет только известные колонки,
  требует целые пиксели (bool — не число) и ограничивает 40…4000 px.
- `storage.normalize_geometry()` принимает только строку разумной длины
  (битый base64 отбрасывает сам `restoreGeometry`).
- `storage.normalize_filter_key()` оставляет только известные ключи
  `FILTER_KEYS` (`all`, `running`, `favorite`, `system`, `protected`,
  `admin`, `hidden`), иначе возвращает `all`.
- `storage.normalize_sort()` оставляет только известные ключи `SORT_KEYS`
  (`name`, `status`, `check`, `path`) и булево `descending`; мусор
  заменяется умолчанием «приложение по алфавиту, шеврон вниз»
  (`name`, `descending=true`). При `schema_version < 2` точное старое
  умолчание `status/true` один раз меняется на `name/true`; остальные
  сохранённые сортировки не трогаются.
- При `schema_version < 8` раскладка один раз сбрасывается к умолчаниям:
  `column_widths` — 50/120/320/600, `column_widths_custom=true`,
  `geometry=""`, `filters_open=false`, `dialog_sizes` — `DIALOG_SIZE_DEFAULTS`;
  `show_path`, `show_checkboxes`, `active_filter`, `sort` и `details_open`
  сохраняются. При схеме 8 пользовательские ширины, геометрия и размеры
  диалогов сохраняются.
- `set_ui_setting()` принимает только ключи из `UI_DEFAULTS` (список
  расширяется шагом 18), проверяет тип (ширины нормализует, геометрию
  обрезает, `active_filter` сверяет с `FILTER_KEYS`, `sort` требует
  известный ключ и булево направление, `dialog_sizes` нормализует
  `normalize_dialog_sizes`, лишние поля отбрасывает) и пишет
  файл сразу. `reset_ui_settings()` заменяет `settings["ui"]` копией
  нормализованных `UI_DEFAULTS`, сохраняет файл и откатывает прежнее
  значение при ошибке.
  `gui_qt.py` не импортирует `storage`: всё идёт через контроллер.
- Все колонки в режиме `Interactive`: ширину любой можно перетаскивать.
  По умолчанию `ui.column_widths_custom=true` и при старте применяются
  умолчания ширины из `ui.column_widths` (`CHECK_COLUMN_WIDTH = 50`,
  `COLUMN_WIDTH_DEFAULTS` совпадают с `storage.COLUMN_WIDTH_DEFAULTS`).
  Во всех таблицах выбора (`ProfileAppsTable`, `RunningAppsTable`) колонка
  «Выбор» получает единую ширину по умолчанию `CHECK_COLUMN_WIDTH` (50 px)
  после подгонки остальных колонок и остаётся перетаскиваемой.
  При `ui.column_widths_custom=false` колонки подгоняются под самую
  длинную строку/заголовок (`fit_columns_to_contents`, `TABLE_CELL_PADDING =
  12`) при старте и при смене состава строк. Перетаскивание запускает
  `_save_column_widths()` (через 500 мс и при закрытии окна) и оставляет
  `ui.column_widths_custom=true`. Двойной щелчок по границе заголовка
  (`sectionHandleDoubleClicked`) подгоняет одну колонку под содержимое:
  `AppItemDelegate.sizeHint()` знает
  реальную ширину галочки и рядов иконок, иначе Qt мерил только текст.
  Таблица занимает всю ширину окна и растягивается вместе с ним; под ней
  в потоке расположена нижняя панель, при раскрытии pop-up она не сжимает
  таблицу.
- Границы столбцов бледные (`GRID_LINE`): вертикальные линии рисует
  delegate справа от каждой реальной ячейки, включая последнюю видимую
  колонку перед заглушкой; у заголовков — `border-right` в QSS. У самой
  заглушки линии нет; ширина последней реальной колонки по-прежнему
  тянется за границу в заголовке. То же правило (`_paint_separator`)
  действует в пикере профиля и окне «Из запущенных и окон».
- Диалог закрывается кнопкой «Закрыть», без OK/Cancel: к этому моменту
  изменения уже применены и сохранены.

### Командная панель и массовые статусы

- Верхняя строка — капсулы `IconPlaque` из `ui/widgets.py`: слева отмена
  и повтор (`history_back`, `history_forward`, иконки undo/redo,
  `Ctrl+Z`/`Ctrl+Y`); круглые кнопки — 30 px, контролы высотой 36 px.
  По центру поле поиска 380 px (`search_field` — общий `SearchField` из
  `ui/widgets.py`, `QFrame#searchField`): серая лупа-иконка
  `QLabel#searchIcon` (слева), прозрачный `QLineEdit#searchInput` и своя
  кнопка очистки `QToolButton#searchClearButton` с SVG-иконкой `x`
  (появляется при тексте; системный `setClearButtonEnabled` не используется).
  Тот же `SearchField` используется в пикере профиля и окне «Из запущенных».
  Клик по любому месту капсулы (включая лупу и зазоры) фокусирует ввод, при
  наведении капсула слегка выделяется фоном и рамкой, при фокусе рамка
  акцентная. Курсор на капсуле/кнопках/строках таблиц — `PointingHand`, в
  текстовых полях — `IBeam`.
  Круглая кнопка добавления (`add_button`) — отдельная и стоит слева от
  капсулы; у неё нет штатного `QMenu`/`InstantPopup` и шеврона: нажатие
  вызывает `_on_add_menu()` и открывает `add_menu` через `popup()`. Кнопка
  обновления (`refresh_button`) — в нижнем баре; у правого края настройки.
  При первом показе окна фокус ставится на таблицу, а не на поиск
  (капсула поиска не выглядит активной при запуске).
  Наведение подсвечивает только круг под курсором.
- Вторая строка: слева капсула-переключатель «Фильтры» (`filters_button`,
  `filtersToggle`, показывает/скрывает плашку чипов), справа подпись
  «Выбрано:» (`selected_caption`) с числом (`selected_count`), отдельная
  капсула «Снять выбор» (`clear_selection_button`, `ghostPill`) и капсула
  `commandPlaque` с «СТАРТ» (`primaryPill`) и «СТОП» (`ghostPill`).
  Во время операции число скрывается, а подпись показывает «Запуск…»,
  «Закрытие…» или «Ошибка».
- Массовых кнопок в шапке нет. ПКМ по отмеченной строке вызывает
  `_menu_targets(app, "row")` и применяет меню ко всем отмеченным;
  «•••» передаёт источник `"more"` и всегда работает с одной строкой.
  `_build_menu` добавляет сверху заголовок-подпись
  (`_add_menu_header`: выключенный `QWidgetAction` с `QLabel#menuHeader`,
  без `QMenu.addSection`) и сразу линию-разделитель под ним:
  «Выделенные приложения: N» или название строки.
- `mass_row_actions(apps, running_ids)` собирает массовые пункты в порядке
  запуск/закрытие | избранное, скрытие, замок, админ-запуск | «Снять выбор».
  Зеркальные подписи и иконки берутся по `status_aggregate`: у всех включён —
  действие снятия и активная контурная иконка с полупрозрачной заливкой,
  иначе включение и полая. Замок
  пропускается, если среди целей нет незащищённых; пользовательский `locked`
  не считается системной защитой и снимается массово.
- `AppController.set_apps_status(ids, key, value)` меняет статус пачкой:
  проверяет ключ и тип, сохраняет `settings.json` один раз и испускает
  одно событие `apps`. Избранное и скрытие взаимоисключающие; `hidden=True`
  снимает галочки; `locked` меняется только у незащищённых записей.
  Возвращает `StatusSnapshot` (прежние состояния и весь набор галочек) с
  флагом `changed`.
- Кнопка `СТАРТ` (`start_button`, `primaryPill`) активна только при
  отмеченных приложениях (`_update_start_button()`, как у СТОП); без
  выбора tooltip просит отметить приложения.
- Кнопка `СТОП` (`stop_button`, `ghostPill`) стоит рядом со `СТАРТ`.
  Активна только при выбранных запущенных незащищённых приложениях;
  tooltip называет число целей. Нажатие вызывает `controller.stop()` без
  подтверждений; кнопка гаснет на время общего `busy`.
- Кнопки «Отменить»/«Повторить» (`history_back`, `history_forward`)
  работают с историей изменений статусов: `_undo_stack` и `_redo_stack`
  хранят до `HISTORY_LIMIT = 50` снимков `StatusSnapshot`. Любое изменение
  статуса (одиночное и массовое) идёт через `set_apps_status` и кладёт
  снимок в историю; новое изменение очищает «Повторить».
  `restore_apps_state(snapshot)` возвращает снимок состояния до
  восстановления — он же служит шагом для «Повторить». Статусы и галочки
  возвращаются одним сохранением и одним событием.
- Shift+клик в `AppTableView` собирает диапазон от якоря (`_anchor_id`,
  хранится id, а не номер строки) до текущей строки и испускает
  `rows_range_toggled`; заголовки групп и занятые строки пропускаются.
  `Ctrl+A` отмечает `visible_ids`, `Esc` снимает выбор. `Ctrl+F` переводит
  фокус в поиск, `Esc` в поле поиска очищает запрос и возвращает фокус
  таблице (`eventFilter`). Клик мимо поля поиска тоже снимает с него фокус:
  фильтр на `QApplication` видит нажатия на фон, заголовки и панели и
  передаёт фокус таблице; клик по самому полю и его кнопке очистки фокус
  сохраняет. Клик по внешним полям капсулы поиска фокусирует `search_edit`
  и ставит курсор в конец. При первом `showEvent` фокус явно ставится на
  `table` (`_initial_focus_done`).
- Геометрия окна восстанавливается в `_restore_geometry()` до показа окна
  и сохраняется в `_save_geometry()` при закрытии в `ui.geometry`; состояние
  нижней панели пишется в `ui.details_open` при каждом переключении.
  Сплиттеров и их пропорций больше нет.

### Фильтры-чипы

- Плавающая плашка над нижним баром (а при открытой карточке «Журнал и
  сводка» — над ней) поверх таблицы: `filter_host` (прозрачный
  `QWidget#overlayHost`), внутри `filter_scroll` (`FilterChipScroll`,
  `QScrollArea#filterScroll`, высота `FILTER_DOCK_HEIGHT = 44`) с
  контейнером `filterChips`. Общего фона у плашки нет; у каждого чипа —
  `QGraphicsDropShadowEffect`. Кнопка `filters_button` («Фильтры»)
  переключает `ui.filters_open` (по умолчанию `false` — полоса скрыта);
  при ошибке сохранения состояние кнопки откатывается и пишется запись в
  журнал.
  `_apply_filters_state()` прячет или показывает `filter_host`,
  синхронизирует `checked` кнопки и пересчитывает оверлеи.
- Чипы — `FilterChip` из `ui/widgets.py` (`QPushButton` с подписями и
  счётчиком-`QLabel`), объект `QPushButton#filterChip`, фиксированной
  ширины по содержимому (`QSizePolicy.Fixed`): при нехватке места они не
  сжимаются, а уходят за край. Семь ключей и подписей заданы в
  `FILTER_DEFINITIONS`: `all` «Все», `running` «Запущенные», `favorite`
  «Избранное», `system` «Системные», `protected` «Защищённые», `admin` «От
  администратора», `hidden` «Скрытые». Активный чип один, подсвечен
  акцентом (`:checked` и property `active` у подписей); ключ хранится в
  `ui.active_filter`, по умолчанию `all`. Клик пишет настройку через
  `controller.set_ui_setting()`; при ошибке остаётся прежний фильтр, запись —
  в журнал.
- Горизонтальная полоса прокрутки скрыта (`ScrollBarAlwaysOff`); чипы
  прокручиваются колесом мыши в `FilterChipScroll.wheelEvent()`
  (`FILTER_SCROLL_WHEEL_STEP = 96` на щелчок). Над плашкой без переполнения
  колесо игнорируется. Активный чип при выборе и восстановлении настроек
  подкручивается в видимую область (`ensureWidgetVisible`).
- Фильтрация идёт в контроллере: `visible_apps(query, filter_key,
  running_ids)` и `matches_filter()`. «Все» не показывает скрытые; скрытые
  видны только в чипе «Скрытые»; остальные чипы скрытые исключают.
  «Запущенные» использует `model.running_ids` из снимка процессов,
  «Защищённые» — `app.is_protected` (базовая защита или замок),
  «От администратора» — `app.run_as_admin`.
  `_apply_filter()` вызывает `visible_apps(self.search_edit.text(),
  self._active_filter, self.model.running_ids)` и остаётся единственным
  местом перестроения плоской модели.
- Поле поиска (`search_edit`) ищет по имени, исходному имени, пути и
  именам процессов; подсказка и tooltip перечисляют операторы
  `is:running`, `is:favorite`, `is:hidden`, `is:system`. Оператор
  `is:hidden` явно показывает скрытые в чипе «Все»; сочетание с активным
  чипом — пересечение условий. Счётчики чипов строку поиска не учитывают.
- `_sync_filter_chips()` пересчитывает счётчики чипов по данным контроллера
  (каждый ключ, без учёта строки поиска) и обновляет активность. Счётчики
  обновляются после событий `apps`, смены статусов, снимка процессов и
  переключения фильтра. `found_label` «Найдено: N» следует активному
  фильтру и поиску (`model.rowCount()`).
- «Выбрано: N» показывает общее число выбранных и, если часть из них вне
  текущего фильтра или поиска, добавляет «(M вне фильтра)»; tooltip
  поясняет. Выбранные вне фильтра не сбрасываются. `Ctrl+A` отмечает
  только `visible_ids` (строки активного фильтра и поиска). Скрытые не
  попадают в массовый выбор при скрытии/загрузке, но явно отмеченные
  участвуют в сценариях.
- `_refresh_running()` обновляет счётчики и сводку, а при активном чипе
  «Запущенные» и изменившемся наборе запущенных перестраивает список;
  вызов из `_apply_filter(take_snapshot=True)` идёт с `reapply=False`,
  чтобы не было рекурсии.
- Пустое состояние при активном фильтре и непустом списке приложений
  показывает «В этом фильтре нет приложений».

### Сортировка

- Заголовок таблицы (`QHeaderView`) кликабелен и показывает индикатор
  сортировки (`setSortIndicatorShown(True)`); `sectionClicked` вызывает
  `_on_header_clicked(section)`, `sectionHandleDoubleClicked` — подгонку
  одной колонки под содержимое. ПКМ по заголовку сортировку не меняет.
  Последняя пустая колонка-заглушка есть во всех таблицах выбора (индексы
  `COLUMN_FILLER`, `PROFILE_TABLE_FILLER`, `RUNNING_TABLE_FILLER`) и
  растягивается `QHeaderView.Stretch`; `fit_column_to_contents` её
  пропускает.
  Сортируемые колонки — «Выбор» (`check`), «Состояние» (`status`),
  «Приложение» (`name`) и «Путь» (`path`), сопоставление
  `SORT_COLUMN_KEYS` / `SORT_KEY_COLUMNS`; заполнитель не сортирует.
  Первый клик по новой колонке включает `descending=True` (шеврон вниз):
  `check` — отмеченные выше, `status` — больше статусов, `name`/`path` —
  по алфавиту. Каждый следующий клик меняет направление на обратное;
  сброса к умолчанию третьим кликом или ПКМ нет.
  `_update_sort_indicator()` ставит стрелку на колонку и направление из
  `self._sort`.
- Семантика ключей (`controller.sort_apps`): `descending=True` — основной
  порядок (вниз), `descending=False` — обратный. `check` ставит отмеченные
  выше; `status` считает количество активных статусов (запущено, избранное,
  скрытое, защита, админ) и при равенстве сортирует по имени в направлении
  текущего шеврона. `name` — по имени без учёта регистра и «ё»/«е»; `path` —
  по полному `target` по алфавиту с добором по имени. Для `check`/`status`
  имя сортируется стабильно до групповой сортировки, поэтому внутри группы
  порядок по имени сохраняется. Сортировка стабильная, исходный список не
  меняется.
- Автоперекомпоновки при смене выбора, статусов или переименовании нет ни
  для одной активной колонки: `_refresh_selection_views` только
  перерисовывает галочки, а `_mark_state_changed()` при активной сортировке
  `check`/`status` выставляет `_sort_stale`. Смена статусов, undo/redo,
  снимок процессов и событие `apps` с тем же набором id вызывают
  `_apply_filter(sort=False)`, который сохраняет текущий порядок строк
  (новые видимые строки дописываются в конце). В `_handle_event("apps")`
  `sort=source_changed` и `fit_columns=source_changed`, поэтому сортировка
  пересчитывается только при смене набора id (новый источник), а не при
  изменении свойств тех же строк. Клик по той же колонке при `_sort_stale`
  заново сортирует в первичном порядке (`descending=True`), а не
  переворачивает направление.
- `_apply_filter()` после `visible_apps()` при `sort=True` (фильтр, поиск,
  обновление списка) вызывает `controller.sort_apps(apps, key=...,
  descending=..., running_ids=self.model.running_ids)` (для `check`
  контроллер сам берёт `selected_ids`) — сортировка идёт после
  фильтра/поиска и перед перестроением модели. При смене набора запущенных
  `_refresh_running()` перестраивает список без сортировки только если
  активен чип «Запущенные».
- Быстродействие: `_on_header_clicked` → `_set_sort(sort, defer=True)`
  сразу меняет `self._sort` и стрелку (`_update_sort_indicator`), а
  пересортировку видимых строк откладывает на `_sort_apply_timer`
  (`SORT_APPLY_DEBOUNCE_MS = 60` мс, `_apply_pending_sort` →
  `_apply_sort_only`). `_apply_sort_only()` пересортировывает уже видимые
  строки модели без повторного фильтра/поиска и без пересчёта счётчиков
  чипов, запоминает применённую сортировку в `_applied_sort` и сбрасывает
  `_sort_stale`; при возврате к `_applied_sort` без `_sort_stale` reorder
  пропускается. `_set_sort` не сбрасывает `_sort_stale`: клик по той же
  колонке после смены выбора/статусов (`_sort_stale`) всё равно применяет
  пересортировку. Запись `ui.sort` через
  `controller.set_ui_setting("sort", ...)` откладывается таймером
  `_sort_save_timer` (`SORT_SAVE_DELAY_MS = 200` мс) и склеивает серию
  быстрых кликов; перед сохранением, СТАРТ/СТОП/профилем и в `closeEvent`
  отложенная сортировка сбрасывается (`_flush_pending_sort`), поэтому
  порядок строк не отстаёт от сохранённого клика. При ошибке сохранения
  сортировка и индикатор откатываются к последнему сохранённому значению
  (`_saved_sort`), запись — в журнал.
- `ui.sort_pinned` удалён: флажка и приоритета избранных/запущенных нет;
  ключ вычищается из старых `settings.json` при нормализации.
- `_apply_ui_settings()` восстанавливает сортировку и индикатор из
  настроек при запуске.
- Ширины по умолчанию (`CHECK_COLUMN_WIDTH`, `COLUMN_WIDTH_DEFAULTS`)
  умолчания (50/120/320/600, с запасом под шеврон сортировки) и
  совпадают со значениями `storage.COLUMN_WIDTH_DEFAULTS`; при старте они
  применяются как `column_widths_custom=true`, а при `column_widths_custom=false`
  колонки подгоняются под содержимое. В таблицах выбора колонка «Выбор» —
  единая ширина по умолчанию 50 px.

### Иконки приложений

- `ui/app_icons.py` (`AppIconCache`) отдаёт иконку 18 px перед названием.
  Источник — `app.icon_path` (иконка из `IconLocation` ярлыка) или
  `app.target`; для существующего файла иконку берёт
  `QFileIconProvider` оболочки Windows; для `shell:AppsFolder` (UWP),
  отсутствующих файлов и пустой иконки провайдера используется общая
  fallback-иконка `assets/icons/app.svg` (цвет `FALLBACK_COLOR`).
- Кэш LRU (`APP_ICON_CACHE_SIZE = 768`) один на главное окно: его получают
  `AppItemDelegate`, сводка и оба диалога (`ProfileEditorDialog` →
  `ProfileAppPickerDialog`, `RunningAppsDialog`). Ключ — путь иконки
  (`icon_path or target`), логический размер и devicePixelRatio. Результат
  `Path.is_file()` кэшируется отдельно (включая отрицательный), а горячий
  путь отрисовки `lookup()` только читает кэш и ничего не проверяет на диске.
  Снимок процессов для подсветки запущенных строк приходит из фонового
  `request_snapshot`, поэтому отрисовка и прокрутка не ждут psutil. При
  отрисовке запрашивается `round(size * DPR)` физических пикселей, поэтому
  иконка остаётся чёткой при масштабе 125/150 %.
- Idle-прогрев: `AppTableView`/`CheckableTable` по таймеру (0 мс, 1–3 иконки
  за тик, бюджет ~4 мс) вызывают `prewarm_visible_icons()` для видимых строк;
  delegate в `paint()` рисует fallback, пока `lookup()` пуст, и просит
  прогрев. Загрузка идёт вне `paint()`, с обновлением только ячейки
  названия; при прокрутке/смене модели прогрев перезапускается.
- `AppItemDelegate._paint_name()` рисует иконку слева с отступом
  `NAME_CELL_PADDING = 6`, текст сдвигается на `APP_ICON_SLOT = 26`
  (18 px иконка + зазор 8 px), справа остаётся запас под «•••»; elide и
  tooltip колонок сохраняются. Строка таблицы — 28 px. Редактор
  переименования начинается после иконки (`updateEditorGeometry`).
  `sizeHint()` учитывает слот иконки при подгонке ширины колонки.

### Зависимость и поток событий

- `PySide6-Essentials==6.12.1`; wheel `cp310-abi3`, Python 3.14 подходит.
- Контроллер по-прежнему кладёт события в `queue.Queue`; `QTimer`
  опрашивает очередь из главного потока. Виджеты не трогаются из фоновых
  потоков.
- Снимок процессов — раз в 3 секунды, в фоне: GUI вызывает
  `controller.request_snapshot()`, контроллер делает один проход psutil в
  рабочем потоке (одновременно не больше одного запроса) и присылает
  событие `snapshot` с `ProcessSnapshot`; `_on_snapshot()` применяет его к
  статусам строк. `refresh_snapshot()` остался синхронным для тестов,
  но в Qt главный поток его не вызывает — иначе интерфейс подвисал бы на
  каждом обновлении и после каждой операции.
- Дорогие операции (скан, СТАРТ, закрытие, запуск одного приложения) — в
  фоне контроллера.

### Модель таблицы и статусы

- `QAbstractTableModel` + кастомный `QStyledItemDelegate`; иконки рядов
  рисуются в ячейках, а не отдельными виджетами. Галочку колонки «Выбор»
  delegate рисует сам ровно по центру ячейки (`_paint_check_indicator`):
  штатный вариант прижимает её влево. Текст строки перекрашивается только
  у запущенных приложений — `RUNNING_TEXT = "#1f883d"` (цвет кнопки
  СТАРТ); защищённые строки отдельного цвета больше не имеют.
- Колонки: выбор → состояние → приложение → путь. В «Приложении» перед
  названием рисуется иконка приложения (см. «Иконки приложений»). Путь
  скрыт по
  умолчанию, колонку «✓» можно скрыть настройкой `show_checkboxes` (по
  умолчанию видна). Строка заголовков видна всегда; названия заданы в
  `HEADERS`, но у колонки «Выбор» во всех таблицах вместо текста
  нейтральная контурная иконка `assets/icons/checkbox.svg` (`DecorationRole`,
  `ICON_MUTED`), сортировка и tooltip сохранены. При клике/обновлении модели
  и счётчиков `setCurrentIndex` не сдвигает горизонтальную и вертикальную
  прокрутку (`_set_current_keep_scroll`, сохранение в `_apply_filter` и
  `CheckableTable._on_model_reset`). Длинный текст обрезается справа
  (`ElideRight`). Tooltip ячейки
  кратко называет колонку и горячие клавиши: «Активные статусы; клик по
  иконке меняет состояние», «Название приложения (F2 — переименовать;
  «•••» справа — действия)», «Расположение файла»; над иконкой delegate
  показывает конкретное действие.
- «•••» — встроенная кнопка меню в правом краю ячейки названия
  (`app_more_action`, `more_rect`), а не отдельная колонка. Клик по ней
  испускает `row_menu_requested` и не переключает галочку; клик по тексту
  названия по-прежнему выбирает строку. Точки видны только у строки под
  мышью (`hover_row`, `more_button_visible`); `leaveEvent` и
  `AppTableView.update_hover_at` перерисовывают строку при уходе курсора.
  Место `MORE_BUTTON_WIDTH` и запас справа под текст зарезервированы всегда.
  Вне наведения точки не рисуются; при показе — `ICON_MUTED`, ярче у
  наведённой/выбранной строки; при занятости строки меню не открывается.
- `AppTableModel.set_apps()` не сбрасывает модель, если id/порядок строк те же
  (статусы, undo, массовые действия): он рассылает `dataChanged` только по
  изменившимся строкам; при перестановке тех же строк — `layoutChanged` с
  переносом persistent-индексов; `beginResetModel` остаётся для смены набора
  строк фильтром/поиском.
- Меню «•••» и ПКМ строит `_row_menu`/`_build_menu` из `app_row_actions`
  или `mass_row_actions`: заголовок (`_add_menu_header`) — подпись
  `QLabel#menuHeader` в выключенном `QWidgetAction`, под ней сразу
  `menu.addSeparator()`; группы `[Запуск/Закрытие] | [Статусы: избранное,
  скрытие, замок, админ, переименование] | [Открыть расположение, удалить] |
  [Снять выбор]` разделяются линиями между непустыми группами. Текст
  пунктов отделён от иконок отступом `QMenu::item` (`6px 28px 6px 16px`,
  `ui/theme.py`), сами иконки сдвинуты от края через `QMenu::icon`
  (`padding-left: 10px`). Статусы — зеркальные переключатели: активный пункт снимает
  статус, неактивный включает. Активное действие рисуется цветной контурной
  иконкой (`*-filled`: `stroke` + полупрозрачная заливка `fill-opacity=0.28`),
  неактивное — полой приглушённой (`ICON_MUTED`); удаление — `ICON_DANGER`.
  Системно защищённый замок не предлагается к снятию. Меню недоступно для
  занятой строки и во время общей операции.
- Выбор строки: нажатие в любом месте строки (кроме статусов и точек
  «•••») переключает выбор; чекбокс делает то же самое. Таблица в режиме
  `NoSelection`: собственное выделение Qt отключено, потому что при быстрых
  кликах оно сбивалось и подсвечивало не те строки. Подсветку рисует
  delegate по `SELECTED_ROLE` (`controller.is_selected`),
  `_sync_view_selection` просто перерисовывает viewport. `Space` дублирует
  выбор с клавиатуры. `Enter` вызывает тот же сценарий, что кнопка СТАРТ,
  `F2` переименовывает.
- Статусы: `favorite`, `locked`, `hidden`, `run_as_admin`; переименование
  через `custom_name`; запуск/закрытие — действия, а не статусы.
  Переименование идёт прямо в ячейке «Приложение» (`table.edit()` и
  `QLineEdit` из delegate): Enter или уход из ячейки сохраняют, Esc
  отменяет, пустое поле вызывает `controller.reset_name()`. После
  сохранения карандаш переезжает в конец «Состояния»; повторное нажатие
  сразу сбрасывает пользовательское имя (как и пункт «Сбросить название»),
  а `F2`/«Переименовать» снова открывают редактор. Карандаш исчезает
  только после сброса имени пустым полем или действием сброса. Модель
  обновляет строку сразу, не дожидаясь события контроллера.
- `AppInfo.system` — компонент Windows (System32/SysWOW64 или защищённое
  имя), `AppInfo.protected` — запрет закрытия, `locked` — пользовательский
  замок. Эффективная защита `is_protected = protected or locked`. Путь в
  `System32` сам по себе защитой не является; консоли и административные
  утилиты защищены списком.
- Статусы хранятся в `settings.json` → `app_state` по `AppInfo.id`.
  Кэш `AppInfo` не содержит пользовательских статусов; контроллер
  применяет их после поиска. При изменении `AppInfo` — `CACHE_VERSION++`.
- Ряд статусов рисует `AppItemDelegate`: иконка 16 px (`ACTION_ICON_SIZE`),
  шаг 18 px, поля 4 px. `app_status_actions()` — активные статусы в порядке
  стоп, избранное/скрытое, защита, админ, переименование, с контурными
  иконками `*-filled` (цвет статуса, полупрозрачная заливка
  `fill-opacity=0.28`). `app_row_actions()` — зеркальные переключатели для
  меню «•••»/ПКМ в порядке запуск или закрытие, избранное, скрытие, замок
  (нет при `app.protected`), админ, переименование, затем расположение файла
  и удаление; неактивные — полые иконки `ICON_MUTED`, активные — цветные
  контурные с полупрозрачной заливкой. `mass_row_actions()` агрегирует
  статусы: у всех включён — подпись снятия и активная иконка, иначе включение
  и полая. Статусы центрируются, точки «•••» стоят в правом краю названия.
  `action_icon_color()`: статусы всегда своего цвета; в меню цвет берётся
  из `RowAction.color`, иначе `ICON_TEXT`, а удаление — `ICON_DANGER`;
  недоступные пункты выключены. Текст пункта меню — `RowAction.label` или
  `tooltip`.
- Папка «открыть расположение файла» выводится только при
  `location_available(app)`: обычный файловый путь с существующей папкой.
  Для `shell:AppsFolder` и UWP пункта нет.
- Ширины колонок берутся из `ui.column_widths`
  (`apply_saved_column_widths()`, только при `ui.column_widths_custom=true`;
  по умолчанию — умолчания значения) или подгоняются под содержимое при
  `column_widths_custom=false`. Геометрию
  (`action_rects`) использует и представление для hit-testing, и отрисовка.
  Таблица занимает всю ширину окна; при расширении окна растягивается она,
  а не отдельные колонки.
- Быстрый статус — зеркальный переключатель: включение из меню меняет пункт
  на действие снятия с активной контурной иконкой, а повторное нажатие в
  «Состоянии» или пункт снятия возвращает прежнее состояние и полую иконку.
- Запуск и закрытие выполняются контроллером в фоне; на время операции
  `BUSY_ROLE` гасит иконки конкретной строки. «Открыть расположение
  файла» — `QDesktopServices.openUrl` на папку exe.
- `favorite` и `hidden` взаимоисключающие: `controller.set_app_status`
  при включении одного статуса снимает второй и сохраняет оба изменения
  одним вызовом.
- Смена статуса и галочки не сбрасывает выбор: `selected_ids` живёт
  в контроллере. `AppTableModel.update_apps` обновляет плоский список без
  reset, а `refresh_check` перерисовывает одну галочку. Порядок строк не
  зависит от статусов, поэтому перегруппировки и перестроения модели нет.
- Кроме иконок и меню, те же команды доступны с горячих клавиш (S8,
  фиксированный набор `HOTKEY_ENTRIES`). `WidgetShortcut` на таблице:
  `F2`, `Ctrl+L`, `Ctrl+H`, `Ctrl+Shift+A`, `Ctrl+Z`, `Ctrl+Y`, `Return`
  (СТАРТ — тот же `_on_start`), `Delete`, `Space`, `Ctrl+A`, `Esc`;
  `WindowShortcut` на главном окне: `Ctrl+F`, `F5` (обновить список), `F1`
  (справка) и `Ctrl+,` (настройки). В модальных диалогах шорткаты главного
  окна не активны: у них свои `F5`/`Ctrl+F` (пикер и окно запущенных), `Esc`
  (в `SearchField` сначала очищает запрос, затем закрывает диалог), `Enter`
  (кнопка по умолчанию) и `Space` (переключить текущую строку в таблице
  выбора).
- Пустые состояния: `AppTableView.set_empty_text()` показывает заглушку
  «Список приложений пуст», «В этом фильтре нет приложений» или «Ничего не
  найдено по запросу …» поверх viewport; кликам она не мешает.

### Плоский список и выбор

- Групп, заголовков-категорий, `GroupHeader`, `GROUP_ROLE`, `group_apps`
  и `collapsed_groups` больше нет (шаг 15.5a): модель хранит только
  `self.apps`, строки — реальные приложения. Порядок задаёт контроллер;
  фильтры-чипы (шаг 15.5b) сужают плоский список и не меняют модель.
- Галочка строки рисуется delegate в колонке «Выбор» по центру ячейки
  (`_paint_check_indicator`); колонку можно скрыть настройкой
  `show_checkboxes`.
- Выбор строк — в `AppTableView.mousePressEvent`/`mouseMoveEvent`:
  первое нажатие задаёт целевое состояние (`_drag_target`), и все
  пройденные строки выставляются в него же (начал отмечать — только
  отмечает, начал снимать — только снимает). Между двумя событиями
  движения обрабатывается весь диапазон строк (`_drag_to_row`), поэтому
  быстрые проходы не пропускают строки; пачка идёт одним сигналом
  `rows_dragged` (`controller.select_all`/`clear_all`). У верхнего/нижнего
  края таблицы (`DRAG_SCROLL_MARGIN` = 44 px) таймер
  (`DRAG_SCROLL_INTERVAL_MS` = 16 мс) плавно прокручивает таблицу по
  пикселям (`ScrollPerPixel`), скорость растёт ближе к краю, а строки под
  курсором обрабатываются на каждом тике. Таймер стартует только после
  смещения курсора на `DRAG_SCROLL_START_DISTANCE` (6 px) с зажатой ЛКМ:
  простой клик у края таблицу не сдвигает. Запись `settings.json` и
  пересортировка (при сортировке по «Выбору») отложены до отпускания ЛКМ
  (`_selection_save_timer`, сигнал `drag_finished`) — во время протяжки
  только перерисовка viewport и счётчиков.
  Штатный delegate не используется: его область галочки не совпадала
  с нарисованным квадратом.
- `load_apps` и `set_app_status(hidden=True)` убирают скрытое из
  `selected_ids` при загрузке и скрытии. `Ctrl+A` отмечает все строки
  активного фильтра и поиска, `Esc` снимает выбор.
- Счётчик выбранных — подпись «Выбрано:» и число (`selected_caption`,
  `selected_count`) во второй строке; выбранные вне фильтра показываются
  как «N (M вне фильтра)». Рядом отдельная капсула «Снять выбор». Возраст
  списка — в tooltip кнопки обновления (`refresh_age_value`,
  `refresh_tooltip`). `QStatusBar` не используется.
- `_refresh_running` обновляет множество запущенных, счётчики чипов, сводку
  и отложенный пересчёт плана; при активном фильтре «Запущенные» список
  перестраивается.

### Журнал и сводка

- Под таблицей в обычном потоке — нижний бар `bottom_bar`
  (`QFrame#bottomBar`, высота `BOTTOM_BAR_HEIGHT = 36`): слева
  `refresh_button` (`bottomRefreshButton`, иконка и текст «Обновить список»),
  затем `updated_label` («Обновлено: …»), `found_label` («Найдено: N») и
  `running_label` («Запущено: N») через разделители; справа —
  `details_toggle_button` (`panelToggle`) с шевроном «Дополнительно».
  Бар виден всегда.
- Над баром поверх таблицы открывается pop-up `details_popup`
  (`QFrame#detailsPopup`, `DETAILS_POPUP_HEIGHT = 200`) с тенью; таблица
  при этом не меняет размер. В контейнере `popup_host` (с полем
  `DETAILS_POPUP_SHADOW_PAD = 12` под тень) он позиционируется по
  геометрии viewport таблицы и бара (`_layout_overlays`): ширина карточки
  равна ширине viewport, левый край совпадает с viewport, низ —
  `min(низ viewport, верх бара − DETAILS_POPUP_GAP)`, где
  `DETAILS_POPUP_GAP = 10`. Высота хоста и панели фиксирована
  (`DETAILS_POPUP_HEIGHT + 2 * DETAILS_POPUP_SHADOW_PAD` и
  `DETAILS_POPUP_HEIGHT`), геометрия и маска задаются до показа, чтобы
  первый кадр не дёргался. `popup_host` замаскирован по прямоугольнику
  карточки (`_apply_popup_mask`): прозрачные поля тени не принимают мышь,
  поэтому полосы прокрутки таблицы под ними остаются рабочими. В шапке
  `detailsHead` (36 px, поля
  `DETAILS_HEAD_MARGINS = (12, 0, 6, 0)`) вкладки `detailsTab` «Журнал»
  (`log_tab_button`, по умолчанию) и «Сводка» (`summary_tab_button`),
  справа `details_close_button` (`panelClose`, «×», 30×30). Выбранная
  вкладка не сохраняется. Тело `detailsBody` — поля
  `DETAILS_BODY_MARGINS = (16, 10, 16, 14)`; внутри `_details_stack`
  (`QStackedWidget`) лежат `summary_box` и `log_box`, переключение — через
  `setCurrentWidget` без пересборки layout.
- `_on_details_toggled` пишет `ui.details_open` через контроллер; при
  ошибке сохранения состояние не меняется и пишется запись в журнал.
  `_apply_details_state(animate=...)` переключает вкладку стека, обновляет
  шеврон (вверх — открыть, вниз — свернуть) и подсказку; при
  пользовательском переключении запускается `_animate_popup`
  (`POPUP_ANIMATION_MS = 170`): заранее созданный `_popup_opacity`
  (`QGraphicsOpacityEffect`, не пересоздаётся при первом открытии) и
  `QParallelAnimationGroup` делают только fade в конечной геометрии, без
  вертикального слайда. При закрытии pop-up скрывается после окончания
  анимации; повторный клик прерывает текущую анимацию. Позиции
  пересчитываются в `resizeEvent`/`showEvent` и по `eventFilter`
  таблицы/viewport/бара (`_layout_overlays`), при открытом pop-up плашка
  чипов поднимается над ним (`FILTER_DOCK_GAP = 4`).
- «Сводка» — `SummaryPanel` из `ui/widgets.py` (`QWidget#summaryPanel`):
  две прозрачные колонки `SummaryColumn` (`QFrame#summaryColumn`) без
  карточек, прижатые к левому краю (справа `addStretch(1)`): «Откроется»
  (подпись «При нажатии на СТАРТ», иконка play) и «Закроется» (подпись
  «При нажатии на СТОП», иконка stop). Колонки фиксированной ширины 260 px
  (`SUMMARY_COLUMN_WIDTH`), зазор 24 px (`SUMMARY_COLUMN_GAP`), в каждой:
  заголовок с иконкой, счётчик, подпись и `QListWidget#summaryList` без
  рамки и фона (иконки приложений 16 px из `table.app_delegate.app_icons`,
  строки 26 px, с прокруткой по пикселям, подсказкой полного имени и
  сохранением позиции прокрутки). Пустой «Закроется» пишет «Среди
  выбранных нет запущенных». При `start.empty_selection` вместо колонок
  показывается только надпись `summaryEmptyState` «Ничего не выбрано:
  запускать нечего.» (счётчики колонок обнуляются, колонки скрыты).
- «Журнал» — `QPlainTextEdit` (`log_text`, `QPlainTextEdit#logView`) в
  поле с фоном, рамкой и отступами; последние 2000 строк.
- Полоса фильтров (`_build_filter_dock`) — `filter_host` внутри
  `table.viewport()` (координаты viewport): скроллбары таблицы находятся
  вне viewport и не перекрываются, а клики по промежуткам/пустым местам
  полосы всплывают к viewport и срабатывают по строкам таблицы. Наведение
  в пустых местах и между чипами пробрасывается в
  `AppTableView.update_hover_at` (`_forward_filter_hover`), поэтому строка
  под полосой подсвечивается как обычный hover. `AppTableView.scrolled`
  (из `scrollContentsBy`) вызывает `_layout_overlays`, и полоса остаётся
  на месте при прокрутке таблицы. Высота
  `FILTER_DOCK_HEIGHT = 42` (`FILTER_CHIP_HEIGHT = 30` +
  `FILTER_DOCK_PADDING_Y = 6` сверху/снизу), боковой отступ
  `FILTER_DOCK_PADDING_X = 12`, зазор между чипами 6 px. Слева — первым,
  вне прокрутки — `FilterClearChip` (`QPushButton#filterClearChip`, круг
  30 px, иконка `x` 14 px, тень), правее растягивается `FilterChipScroll`
  (`scroll.setFixedHeight`); `_on_filter_clear_clicked` пишет
  `ui.active_filter="all"` и `ui.filters_open=false` (при ошибке откатывает
  фильтр и пишет в журнал), скрывает полосу и перестраивает список.
  Позиция полосы: `y = viewport.height() - FILTER_DOCK_HEIGHT`, а при
  открытом pop-up — `viewport.height() - DETAILS_POPUP_HEIGHT - FILTER_DOCK_GAP - FILTER_DOCK_HEIGHT`.
- `app_control.plan_rows()` и `plan_stop_rows()` — источники истины;
  `controller.plan_preview()` возвращает `PlanPreview` с обоими
  сценариями. `apply_actions` использует `plan_rows`, а
  `apply_close_actions` — `plan_stop_rows`, поэтому сводка совпадает с
  реальными действиями.
- Пересчёт — `plan_timer` (275 мс, single shot), запускается из
  `_update_counts` и `_refresh_running`. Сводка ленивая: пока вкладка
  «Сводка» не видна (pop-up закрыт или открыт «Журнал»),
  `_schedule_plan_update`/`_update_plan_panel` только ставят
  `_plan_dirty = True` и не вызывают `plan_preview`, не наполняют списки
  и не трогают иконки; при открытии «Сводки» план обновляется один раз.
  Иконки сводки берутся из LRU/fallback (`_plan_icon_for`, кэш `QIcon` до
  1024), а реальные догружаются idle-таймером `_plan_icon_timer`
  (`_start_plan_icons`/`_prewarm_plan_icons_step`, 1–3 за тик, бюджет
  `ICON_PREWARM_BUDGET_MS = 4` мс) и останавливаются при скрытии/сворачивании.
  При видимой сводке обновление инкрементальное: `SummaryColumn` переиспользует
  элементы и меняет только изменившиеся строки (`_apply_rows`/`set_item_icon`).
  Возраст в баре и подсказке
  обновляет `age_timer` раз в 30 с (`DETAILS_AGE_UPDATE_MS`) без нового
  снимка процессов. Запущенность берётся из `_last_snapshot` — того же
  снимка раз в 3 с, что и статусы, поэтому клик по галочке не делает
  лишний проход psutil. При `busy` сводка заморожена; после завершения
  операции обновляется.
- Выбор галочек: `_on_row_toggled`, массовое «Снять выбор»/`Ctrl+A`,
  Shift-клик и протяжка вызывают `toggle/select_all/clear_all(..., save=False)`
  и ставят `_selection_dirty`; запись `settings.json` откладывается на
  `_selection_save_timer` (`SELECTION_SAVE_DELAY_MS = 250` мс). Протяжка
  сохраняет один раз на отпускании (`_on_drag_finished(moved=True)`), простой
  клик — по debounce; счётчики/кнопки коалесцируются через `_counts_timer`
  (0 мс) и обновляются один раз на серию. Перед СТАРТ/СТОП/профилем и в
  `closeEvent` накопленный выбор сбрасывается (`_flush_selection_save`).

### Профили

- `Profile`: id, name, `app_ids` (что запускается, порядок сохраняется),
  `close_mode` (`none` — ничего не закрывать; `selected` — закрыть
  `close_app_ids`; `all_others` — все запущенные управляемые, кроме
  `app_ids`; `all_except` — все запущенные управляемые, кроме `app_ids` и
  исключений `close_app_ids`; по умолчанию `all_others`), `close_app_ids`
  (включаемые для `selected` или исключения для `all_except`; для
  `none`/`all_others` очищается), `color` (из `PROFILE_COLORS` в
  `storage.py`, дублируется в `controller`), `order`. Пересечение
  `app_ids`/`close_app_ids` решается в пользу запуска; приложения из
  `app_ids` профиль не закрывает. Профиль игнорирует пользовательский
  `locked` (замок — только для главной таблицы), уважает действующую
  системную защиту (`system_protected`) и защищённые списки процессов;
  при включённой настройке `security.allow_close_system_protected`
  системные утилиты и `never_close_processes` закрываются и профилем.
  Галочки и фильтры главной
  таблицы на профиль не влияют; скрытые приложения участвуют, если режим
  или список профиля их закрывает. Старый `close_unselected` мигрирует:
  `true` → `all_others`, `false` → `selected` (в storage и контроллере).
  Хранение — `settings.json` → `profiles`.
- `AppController` загружает профили при старте; после загрузки приложений
  вычищает несуществующие id из `app_ids` и `close_app_ids`, сохраняет файл
  и испускает `profiles`, если что-то изменилось. `save_profile` создаёт/
  обновляет профиль (пустое имя, неверные режим/типы и чужой цвет
  отклоняются, id приложений после загрузки фильтруются; для
  `none`/`all_others` список закрытия пустой; пустой цвет — прежний или по
  позиции), `delete_profile` удаляет и перенумеровывает, `duplicate_profile`
  делает копию со всеми полями (включая `close_mode`) и уникальным именем
  «Имя (копия)», «Имя (копия 2)». При ошибке записи изменения откатываются.
- `run_profile` запускает сценарий асинхронно; пустой профиль выполняется,
  если есть хотя бы один существующий id запуска или режим реально что-то
  закрывает: `all_others`/`all_except` — всегда, `selected` — при непустом
  списке закрытия, `none` — никогда. План строится в
  `app_control.plan_profile_actions` (запуск — `plan_actions`, закрытие —
  `plan_stop_rows` с `ignore_lock=True`); `plan_profile` и
  `plan_draft_profile` возвращают тот же `PlanOverview` без выполнения —
  для «Сводки» и предпросмотра в редакторе. `apply_profile_actions` сначала
  закрывает вычисленные приложения (`allow_locked=True`), затем запускает
  выбранные; dry-run ничего не меняет.
- Капсула профилей — вторая строка после «Фильтров»: без профилей одна
  кнопка «Создать профиль»; с профилями — `ProfileChip` (цветная точка
  цвета профиля + имя) и круглая «+». Высота кнопок капсулы — 34 px, как у
  кнопок строки. Клик запускает `run_profile` (при открытой «Сводке»
  показывается точный план профиля), «+» открывает `ProfileEditorDialog`,
  ПКМ — контекстное меню профиля с заголовком-подписью без верхней линии:
  «Редактировать» → «Дублировать» → разделитель → «Удалить» (через
  `QInputDialog`/редактор; удаление с подтверждением); действия идут через
  контроллер и перестраивают капсулу.
- Редактор `ProfileEditorDialog` — одно компактное окно без шагов и
  внутреннего заголовка; заголовок окна «Новый профиль» / «Редактирование
  профиля». Первая строка: круглая кнопка цвета (`profileColorButton`, 30 px)
  с popup-палитрой `PROFILE_COLORS` из 10 цветов (свотчи 26 px,
  `profileColorSwatch`) и поле названия. Ниже — секции «Открыть при запуске» и
  «Закрыть при запуске»: краткие списки (до 5 имён, остальное — «и ещё N»,
  полный список в tooltip). У закрытия — выпадающий список
  `close_mode_combo` (`profileModeCombo`) из четырёх режимов; для `selected`
  подпись «Закрыть эти приложения:» и кнопка «Выбрать приложения», для
  `all_except` — «Не закрывать эти приложения:» и «Выбрать исключения»;
  счётчик показывает число для режимов со списком, «—» для `none`, «все»
  для `all_others`; для `none`/`all_others` кнопка выбора скрыта, вместо
  списка — короткая подсказка. Под секциями — строка предпросмотра
  `preview_label` (`profilePreview`), обновляемая через `preview`-callback
  контроллера (`plan_draft_profile`) по текущему снимку процессов: «Откроется»,
  «Закроется», «Нет в списке» или «Нечего запускать или закрывать». Внизу —
  «Отмена»/«Сохранить». Название обязательно (inline-ошибка не закрывает
  окно). Изменения идут через `save_profile`, callback получает `close_mode`.
- `ProfileAppPickerDialog` — отдельное модальное окно выбора приложений:
  общий `SearchField`, «Выбрано: N» и «Снять выбор» над таблицей,
  «Отмена»/«Сохранить» внизу; «Отмена» не меняет выбор редактора. Таблица
  `ProfileAppsTable` + `ProfileAppsModel` + `ProfileAppsDelegate` повторяет
  основную (колонки «Выбор», «Приложение», «Путь» — «Путь» по умолчанию
  скрыт, видимость следует `show_path`/`show_checkboxes`, редактор передаёт
  их пикеру; иконка 16 px, строка 28 px, hover,
  разделители, клик и протяжка зажатой ЛКМ с автопрокруткой у края
  `ScrollPerPixel` по обеим осям: одна протяжка только отмечает или только
  снимает; сортировка кликом по заголовкам через `controller.sort_apps`, по
  умолчанию `name`/`descending` — «Приложение» по алфавиту; повторный клик
  меняет направление (сброса третьим кликом/ПКМ нет); при изменении
  отметок строки не переезжают, а `sort_stale` заставляет следующий клик по
  «Выбору» заново отсортировать в первичном порядке; ширины колонок
  подгоняются по содержимому (`fit_columns_to_contents`), дальше
  регулируются вручную, двойной клик по границе заголовка подгоняет
  колонку снова). Скрытые приложения видны. Поиск фильтрует таблицу, не теряя
  отметок. Приложения из противоположного списка профиля передаются как
  `excluded_ids`: строки приглушены (`PROFILE_EXCLUDED_ROLE`), не
  переключаются кликом/протяжкой и не попадают в результат — одна
  программа не может быть в обоих списках.
  `ProfileAppsTable` и `RunningAppsTable` окна «Добавить из запущенных и
  окон» наследуют общий `CheckableTable` (клик/протяжка/автопрокрутка/
  сортировка/подгонка колонок) и делегатор `ProfileAppsDelegate`; у
  `RunningAppsDialog` колонки «Выбор / Приложение / Путь / Окно» (те же
  `show_path`/`show_checkboxes`, «Путь» скрыт по умолчанию), общий
  `SearchField`, «Выбрано: N», «Снять выбор», внизу «Обновить список» с иконкой `refresh`
  (или F5), «Отмена» и неактивная без выбора «Добавить»; уже добавленные
  строки исключены (`RUNNING_EXCLUDED_ROLE`), приглушены, их tooltip —
  «Уже в списке», двойной клик не добавляет,
  перечитывание сохраняет отметки (`running_app_key`).
- Запуск профиля идёт через общий `run_profile`/`apply_profile_actions`:
  правила закрытия, защиты и UAC не дублируются; `locked` профилю не указ,
  системная защита остаётся, пока её не разрешит настройка
  `security.allow_close_system_protected`.

### Локализация (S7)

- `i18n.py` — лёгкий модуль без тяжёлых импортов: `tr(key, **kwargs)`,
  `trn(base_key, count, **kwargs)` (суффиксы `.one/.few/.many`; для `en`
  `one` при 1, иначе `few`; для `zh` — `.many`), `set_language()`, `configure()`,
  `resolve_language()` (`ru`/`en`/`zh`, `system` → язык ОС, неизвестное значение
  и отсутствие нужного каталога → fallback `en`), `load_override()`,
  `validate_placeholders()`. Встроенные каталоги —
  `locales/ru.tsv`, `locales/en.tsv` и `locales/zh.tsv` (2 колонки `key`/`text`, `\n` —
  литерал перевода строки). При отсутствии ключа в активном каталоге берётся
  русский каталог, затем сам ключ; отсутствующий плейсхолдер не роняет
  интерфейс.
- Русский каталог генерируется из `docs/strings.tsv` скриптом
  `tools/build_locales.py`: заполненный «ваш вариант» приоритетнее
  «текущего текста». Английский каталог ведётся в `locales/en.tsv` с тем же
  набором ключей и плейсхолдеров (проверяется тестом).
- Все пользовательские литералы в `gui_qt.py`, `controller.py`,
  `app_control.py`, `discovery.py`, `storage.py`, `elevation.py`, `main.py`,
  `ui/widgets.py`, `ui/icons.py` заменены на `tr(...)`/`trn(...)`. Строковые
  константы модуля `gui_qt` (заголовки, подписи фильтров, статусы,
  онбординг) пересчитываются `gui_qt.refresh_texts()` после смены языка
  (например, после выбора английского в онбординге).
- `main.configure_language(controller)` включает `ui.language` до создания
  окна (по умолчанию `system`); `main.run_qt()` после онбординга переключает
  язык и вызывает `refresh_texts()`. Смена языка в `SettingsDialog` (комбобокс
  «Язык интерфейса»: «Системный», «Русский», «English») только сохраняет
  `ui.language` и пишет подсказку «язык применится после перезапуска
  приложения» в диалог и журнал — без live-перевода виджетов.
- Override: `%APPDATA%\AppDeck\strings_override.tsv` (при `--fresh` —
  во временной папке) поверх активного языка. Поддерживаются 2-колоночный
  (`key`/`text`) и 5-колоночный форматы; ключ должен существовать в базовом
  каталоге, набор плейсхолдеров — совпадать, иначе строка игнорируется с
  предупреждением. Встроенного редактора текстов нет (по решению
  пользователя — отдельным запросом позже).
- `AppInfo`/правила защиты не менялись; строки журнала и ошибок также идут
  через `tr` в момент события.

### Горячие клавиши и справка (S8)

- Полный список — `HOTKEY_ENTRIES` в `gui_qt.py` (пары «сочетание — ключ
  строки `hotkeys.*`»); пересобирается в `refresh_texts()` и используется
  и справкой, и секцией «Горячие клавиши» в настройках, поэтому списки не
  расходятся. Набор фиксирован, переназначения нет; глобальная
  `Ctrl+Alt+Space` — в шаге 18.5.
- `HelpDialog` (`CenteredDialog`, размер `help` 640×560 из `dialog_sizes`,
  `QTextBrowser#helpBrowser`) показывает `help_html()` — таблицу клавиш с
  описаниями; в шаге 18d окно получит темы и справку по функциям.
  Открывается кнопкой `?` (`helpButton` слева от `settingsButton`, иконка
  `assets/icons/help.svg`) и `F1` (`WindowShortcut` главного окна).
- В `SettingsDialog` после секции интерфейса добавлена секция «Горячие
  клавиши» (`QLabel#hotkeyKeys` и `QLabel#hotkeyDescription`) внутри
  `settingsScroll`.
- В диалогах: `SearchField` по `Esc` очищает непустой запрос (пустой `Esc`
  закрывает диалог); `Ctrl+F` (`search_shortcut`) фокусирует поиск в пикере
  и окне запущенных; `CheckableTable` по `Space` переключает текущую строку
  (`currentIndex` обновляется кликом с сохранением прокрутки), а `Enter`
  игнорирует, чтобы событие дошло до кнопки по умолчанию. `Esc` в главной
  таблице снимает выбор, `Enter` — СТАРТ (`_on_start`).
- Тесты: `HotkeysTest` (полный список, область действия шорткатов, `F5`,
  `F1`, `Ctrl+,`, кнопка `?`, состав справки и настроек, переключение языка,
  `Esc`/`Space`/`Enter`/`Ctrl+F` в диалогах, `Ctrl+Z` в поле имени профиля не
  трогает историю главного окна, шорткаты окна не срабатывают в активном
  диалоге) и новые тесты `RunningAppsDialogTest`. `docs/strings.tsv` — 543
  строки (добавлены `app.help.tooltip`, `dialog.help.*`,
  `dialog.settings.hotkeys.*`, `hotkeys.*`).

### Тексты (S5)

- `docs/strings.tsv` — каталог всех пользовательских строк после S1–S8 и
  шага 19 (569 строк): Qt-интерфейс (`gui_qt.py`, `ui/`), диалоги, меню,
  подсказки, журнал, сообщения контроллера/`app_control`/`storage`/
  `discovery`/`elevation`, справка, багрепорт, трей и настройки. Кодировка —
  UTF-8 с BOM, разделитель — табуляция; колонки: `key`, `экран/контекст`,
  `тип`, `текущий текст`, `ваш вариант`. Строки Tk (`tk.*`), `--ui` и
  заглушка ярлыка профиля удалены.
- Ключи стабильны и нормализованы по областям (`common.*`, `app.*`,
  `dialog.running.*`, `dialog.settings.*`, `dialog.profile.*`, `summary.*`,
  `controller.*`, `app_control.*`, `storage.*`, `discovery.*`, `elevation.*`,
  `icons.*`). При последующих дополнениях существующие ключи и заполненные
  «ваш вариант» не меняются — новые строки только добавляются с новыми
  ключами; в шаге 19 тексты вычитаны (AppDeck, «…», единые термины, справка
  синхронизирована с UI).
- В «текущем тексте» `\n` — литерал перевода строки, `{имя}` — именованная
  подстановка; плюральные формы разведены суффиксами `.one`/`.few`/`.many`.
  Пустой «ваш вариант» означает «оставить текущий текст».
- Формат (BOM, заголовок, 5 колонок, уникальность и синтаксис ключей,
  именованные плейсхолдеры) проверяется `tests/test_strings.py`. Покрытие
  строк из кода сверялось скриптом по AST; невидимые внутренние литералы
  (`ё`/`е` для сортировки, названия системных элементов `SYSTEM_PROTECTED_NAMES`
  и т. п.) в каталог не входят.

### Этапы

1. Qt-каркас и основной экран.
2. Qt-паритет и переключение по умолчанию.
3. Обновление: иконка + «обновлено N назад» — сделано.
4. Настройки: журнал событий и секция `ui` — сделано.
5. Колонки и опциональный путь — сделано.
6. Статусы: данные и хранение — сделано.
7. Статусы в колонке «Состояние», действия в «•••» ячейки названия и ПКМ — сделано.
8. Разделённые списки и счётчики.
9. Живая панель плана.
10. Профили: модель и редактор.
11. Профили: запуск.
12. Визуальный редизайн (Fluent 2).
13. Релиз: документация, живые проверки, упаковка — сделано (шаг 19).

Подробный порядок и открытые вопросы — в `.opencode/memory/plan.md`.

### Упаковка релиза

- PyInstaller `--onedir`, `--windowed` (см. `tools/build_exe.ps1` и
  `AppDeck.spec`): `assets/icons/` и `assets/app.ico`, `locales/`, `ui/`;
  лишние Qt-модули исключаются.
- Пользовательские файлы (`settings.json`, `apps.json`, `apps_cache.json`,
  `icons_cache/`, `app.log`, `strings_override.tsv`) — в
  `%APPDATA%\AppDeck`; при первом запуске `paths.migrate_legacy_data()`
  копирует старые файлы из папки программы, `%APPDATA%\apps-opener` и
  `%APPDATA%\App Opener`, не перезаписывая существующие.
- Иконка окна и трея — `assets/app.ico`; версия и ссылки — `version.py`
  (`1.0.0`, `https://github.com/cyberpunknora/appdeck`).
- Elevated-помощник запускается тем же exe с `--elevated-close`.

---

## 12. Визуальный слой (шаг 18)

Направление — **B2 Graphite** (18a): почти чёрная тёмная тема без синевы,
тёплая светлая, приглушённые акценты, выделение строк нейтральным
высветлением + полоса 4 px акцентом со скруглёнными концами (непрерывна у
группы подряд идущих строк). `PySide6-Fluent-Widgets` не
используется (GPLv3, лишние зависимости, слабая помощь с delegate).

### Пакет `ui/`

```text
ui/
  ├─ theme.py     — токены B2 Graphite, темы, 5 акцентов, QSS, применение
  ├─ icons.py     — SVG, перекраска, кэш по (имя, размер, цвет)
  ├─ widgets.py   — капсулы, поиск, чипы, сводка, TableCard, BusyOverlay
  ├─ app_icons.py — иконки приложений, LRU и дисковый кэш
  └─ mica.py      — задел: опциональные DWM backdrop и тёмный заголовок
```

- `ui/` импортирует только Qt; бизнес-модули (`discovery`, `storage`,
  `apply_actions`) запрещены — как и в `gui_qt.py`.
- `gui_qt.py` не содержит литеральных цветов: всё берётся из `theme.py`.

### Токены (18a)

| Токен | Светлая | Тёмная |
|---|---|---|
| page / bg | `#e8e6e2` / `#f6f5f3` | `#060607` / `#0d0d0e` |
| surface / solid / alt | `#fcfcfb` / `#ffffff` / `#f0eeea` | `#131314` / `#18181a` / `#1a1a1c` |
| border / strong | `#dcd8d1` / `#bcb7af` | `#2c2c2d` / `#474748` |
| text / muted / disabled | `#1b1a18` / `#5d5b56` / `#8c8982` | `#f0f0f0` / `#a3a3a4` / `#6e6e6f` |
| selection / hover row | `#ded9d1` / `#f0ede8` | `#272728` / `#1b1b1c` |
| accent (mono) | `#3b3936` | `#c7c4be` (on-accent `#141415`) |
| success / danger / warning | `#4a7357` / `#a24b40` / `#8c6a2f` | `#8fae96` / `#cf8a80` / `#c2a067` |

- Пресеты акцента: `mono`, `copper`, `brass`, `plum`, `sage`; у каждого свои
  `accent`, `accent_hover/pressed/soft/border`, `on_accent` для обеих тем.
  С 2026-12-29 (после 18c) акценты приглушены под тему: сплошные, менее
  контрастные с фоном, контраст `on_accent`/`accent` ≥ 4.5 (`mono` светлая
  `#3b3936`, тёмная `#c7c4be`).
- Отступы 4 / 8 / 12 / 16; радиусы 6 / 10 / 12 / 16 / 18 (`RADIUS_CONTROL`
  — верхние капсулы и таблица) / pill.

### Тема

- `settings.json` → `ui.theme` = `system` | `light` | `dark` (неизвестное →
  `dark`), `ui.accent` (неизвестное → `mono`); применяется вживую через
  `theme.apply`/`gui_qt.refresh_theme` без перезапуска.
- Системная тема — `QStyleHints.colorScheme()` + сигнал `colorSchemeChanged`.
- Смена темы перестраивает QSS и `QPalette`; delegate берёт цвета из токенов.

### Каркас главного окна

- Шапка — две строки с полями 16 px; вторая строка: иерархия размеров —
  «Фильтры»/«Снять выбор» 30 px без фона и рамки без наведения,
  «СТАРТ/СТОП» и профили 34 px в плашках 40 px.
- Таблица — внутри `TableCard` с боковыми полями 12 px от краёв окна
  (`TABLE_SIDE_MARGIN`), радиус `RADIUS_CONTROL` = 18 px; содержимое
  отступает на 1 px под рамку и маскируется по внутреннему скруглённому
  контуру. Рамку рисует `TableCard.paintEvent` (антиалиасинг, перо 1.2 px
  `BORDER_STRONG`), чтобы на скруглениях не тускнела; QSS `#tableCard` —
  прозрачный фон, `border: none`. Тот же `TableCard` у таблиц пикера и
  окна «Из запущенных».
- Строки и таблица (18c): высота строки 31 px, заголовок 30 px шрифтом
  10 pt (как названия), пустой заголовок «Выбор», шеврон сортировки 12 px
  после текста (`CenteredCheckHeader`); иконка приложения 20 px без
  подложки; чекбокс 16 px со скруглением 4 px (`paint_check_box`, заливка
  `accent`, галочка `on_accent`); пустое состояние `EmptyStateLabel`
  (иконка-лупа в круге 44 px, заголовок и пояснение).
- Отмеченные строки во всех таблицах: `SELECTION_BG` + полоса 4 px
  `theme.ACCENT` со скруглёнными концами слева (`paint_selection_strip`,
  непрерывна у группы подряд идущих строк); при смене галочки
  перерисовываются и соседние строки (±1). При скрытой колонке «Выбор»
  полоса переносится на первую видимую колонку
  (`ProfileAppsDelegate`/`RunningAppsDelegate`).
- Меню (18c): `surface_solid`, пункты радиус 6, hover `surface_hover`,
  заголовок 8.5 pt, пункты 9.5 pt; иконки active/inactive — контурные
  цветные/полые `ICON_MUTED`.
- Диалоги (18d-начало): общая карточка `make_dialog_card()`
  (`QFrame#dialogCard`, `surface`, рамка `border`, радиус 12, поля 16/14)
  для редактора профиля и секций настроек; `dialog_button` получает
  `objectName=dialogButton` (радиус 17, высота 34), глобальные
  `QPushButton/QToolButton` — 15 px (пилюли для `QMessageBox`, высота 30).
- Скроллбары (18c, обновлено 18e): вертикальный скроллбар всех таблиц
  (`align_table_scrollbars`) растянут на полную высоту таблицы от самого
  верха (включая область заголовка), чтобы прокрутка доходила до верхнего
  края; заголовок занимает ширину viewport без полосы скроллбара, поэтому
  Stretch-заглушка не создаёт лишнюю горизонтальную прокрутку.
- Нижняя полоса — прозрачная (без фона/рамки), высота 44 px, контент с
  полями 20 px, кнопки 30 px; скруглённые нижние углы таблицы образуют
  «полумесяц» под ней. Pop-up «Журнал/Сводка»: 200 px, радиус 18, отступы
  16 px от боков и низа таблицы; маска тени и fade сохранены.
- Загрузка — `BusyOverlay` поверх `table.viewport()`.
- `ui/mica.py` пока не подключён к окну; тёмный заголовок/Mica — задел.

### Проверки

- `tests/test_theme.py`: токены тем/акцентов, `system`, `stylesheet`,
  применение, WCAG-контраст текста, статусов, акцентов и `ICON_MUTED`.
- `tests/test_gui_qt.py`: раскладка (полоса, карточка таблицы, скроллбары),
  иерархия высот второй строки, отступы pop-up, единая полоса выделения,
  переключение темы, `TableCard`-маска.
- `tests/test_dpi.py`: offscreen-субпроцессы при `QT_SCALE_FACTOR`
  1.0 / 1.25 / 1.5 (DPR, размер pixmap, логическая геометрия 1280×720 и
  760×560, нижний бар, `ElidedLabel`).
- Вёрстка проверена на Windows-платформе при `QT_SCALE_FACTOR` 1.0 / 1.25 /
  1.5: главное окно 1280×720 и 760×560 и все диалоги в умолчаниях и минимуме
  без обрезания текста; подробности — раздел 18e ниже.
- Регрессии: `py_compile`, `unittest`, `git diff --check`.

## 13. Быстродействие (шаг 16.5 и шаг 20)

### Причины фризов до 16.5a (замеры 2026-12-24, 111 приложений, тёплый кэш)

- Импорты до окна ~455 мс (`controller` 247 + `QtWidgets` 114 + `gui_qt` 95);
  данные и кэш быстрые (`load_cache` 1.8 мс, `cache_refreshed_at` 0.9 мс),
  снимок psutil 27 мс, `matches()` ×111 3.5 мс.
- Окно показывает пустую таблицу, события забираются `event_timer` раз в
  100 мс, затем приходит `apps`, затем отдельно `snapshot` — визуально
  «прогружается на ходу».
- `_apply_filter()` → `modelReset` → `_on_model_reset()` →
  `apply_saved_column_widths()` → `fit_columns_to_contents()` по всем
  строкам × колонкам на каждый поиск/фильтр/статус (только при
  `column_widths_custom=false`, например после миграции/сброса), плюс
  `controller.ui_settings()` с полной нормализацией настроек.
- `_on_snapshot()` каждые 3 с даже при неизменном `running_ids` вызывает
  `_sync_filter_chips()` (7 × `visible_apps` + `adjustSize`/`polish`),
  `_update_summary()`, пересборку `SummaryPanel`; `set_running()` эмитит
  `dataChanged` на всю таблицу и 4 роли; `_on_model_data_changed` →
  `_update_counts()` → `_stop_targets()`.
- Синхронная запись `settings.json` с `fsync` (замер ~3.3 мс на этом диске,
  на HDD/антивирусе хуже) в `toggle`/`select_all`/`set_ui_setting`/статусах.
- Быстрые/массовые клики: `_refresh_selection_views()` и
  `_on_model_data_changed()` дублируют `_update_counts()` и
  `viewport.update()`, `refresh_checks` шлёт диапазон от первой до последней
  строки; смена фильтра/сортировки/undo — полный `modelReset`.
- Иконки грузятся лениво в `paint()` (`QFileIconProvider.icon` +
  `Path.is_file()`); LRU 256 в каждом представлении свой.

### Сделано в 16.5a (Session 1, 2026-12-24)

- **Снимок процессов**: `_on_snapshot` при совпадении `running_ids` обновляет
  только `_last_snapshot` и выходит; `AppTableModel.set_running` эмитит
  `dataChanged` только по изменившимся строкам (непрерывными группами).
  `controller.count_visible()` считает совпадения без сборки списков;
  `_sync_filter_chips` кэширует счётчики и обновляет вид чипа/полировку
  только при реальном изменении (`FilterChip.set_count/set_active`),
  `refresh_content` — только при смене чисел. `_update_summary`,
  `_update_refresh_tooltip`, `_update_counts` и кнопки сравнивают подписи/
  состояния и не трогают виджеты без изменений. `SummaryColumn` переиспользует
  `QListWidgetItem` и пропускает перерисовку при том же плане; `_update_plan_panel`
  сравнивает подпись плана до создания иконок. Когда окно скрыто/свёрнуто,
  `snapshot_timer` переходит с 3 с на 12 с (`showEvent`/`hideEvent`/
  `changeEvent`).
- **Старт**: `AppController.prefill_from_cache()` читает кэш синхронно (при
  стандартном `load_or_discover`; в тестах с подменённым discover кэш не
  подмешивается), GUI применяет список до `show()` — первый кадр уже с
  таблицей; ручные записи/скан доделывает прежний фоновый `load_apps`.
  Очередь событий Qt опрашивается таймером 16 мс (`EVENT_POLL_INTERVAL_MS`)
  вместо 100 мс; в Tk остаётся прежняя очередь.
- **Поиск и колонки**: поиск с debounce 140 мс (`SEARCH_DEBOUNCE_MS`,
  `_apply_search`/`_flush_search`), повторный текст не фильтруется.
  `fit_columns_to_contents()` вызывается только при смене исходного списка
  приложений (`apps` с другой подписью id), при смене видимости колонок в
  настройках и при первом заполнении после пустого окна — не на каждый
  `modelReset` из поиска/фильтра/статуса. `controller.ui_settings()` отдаёт
  копию уже нормализованной секции `ui` без `normalize_settings()` всего файла.
- **Запись настроек**: `_SettingsWriter` — один фоновый поток с коалесценцией
  (новый снимок заменяет ещё не записанный), `flush_settings()` ждёт сброса;
  при `deferred_saves=True` (`main.py` для Qt) `toggle`/`select_all`/`clear_all`/
  `set_ui_setting`/статусы/сохранение выбора протяжки идут через
  `_persist_settings()`/`schedule_settings_save()`, без `fsync` в GUI-потоке.
  Профили/переименования/ручные записи остаются синхронными (откат при
  ошибке), но пишутся под тем же `write_lock`. `closeEvent` и `main()` вызывают
  `flush_settings()`, `main()` дополнительно останавливает поток; Tk и тесты по
  умолчанию остаются синхронными (`deferred_saves=False`).
- **Быстрые клики и протяжка**: `_on_model_data_changed` и `_refresh_selection_views`
  инвалидируют только прямоугольники изменившихся строк (`_invalidate_rows`),
  `refresh_checks` шлёт `dataChanged` только по изменившимся строкам
  (непрерывными группами), счётчики/кнопки обновляются один раз на серию
  (`_counts_timer` 0 мс) и кэшируются; во время активной протяжки счётчики/план
  не дёргаются на каждое движение — только при отпускании (`_on_drag_finished`).
  Повторный `apps`-событие после уже применённого статуса не делает
  `modelReset`, если отфильтрованный список совпал (`same_rows`).
  Фильтр/сортировка/undo остаются одиночным быстрым reset'ом (обработчик
  фильтра ~1.3–1.5 мс), а не отложенным — отклик предсказуем и укладывается
  в бюджет.

#### Замеры 16.5a (500 приложений, offscreen, тёплый кэш)

| Действие | До | После |
| --- | --- | --- |
| Первый кадр (500 приложений) | 610.7 мс, строк 0 | 713.3 мс, строк 500 сразу (111 приложений — 697.1 мс) |
| Применение снимка (смена 150 запущенных) | 7.62 мс | 3.76 мс |
| 20 быстрых кликов по строкам (выбор) | 221.8 мс (11.1 мс/клик) | 7.0 мс (~0.35 мс/клик, deferred-запись) |
| 20 быстрых переключений фильтров (с `processEvents`) | 460–463 мс (23.1 мс/переключение) | 212–215 мс (10.6 мс/переключение; обработчик ~1.4 мс, остальное — отрисовка Qt; без показанного окна серия ~28 мс) |
| `_apply_filter` (активный фильтр «Скрытые») | 4.39 мс | 0.97 мс |

Бюджеты: главный поток ≤ 8–10 мс на действие (обработчики в замерах уложились;
отрисовка Qt после `processEvents` — отдельная составляющая), старт до первого
кадра с таблицей ≤ 1.0 с, снимок < 8 мс на 500 приложениях, отклик серии кликов
≤ 30 мс на действие.

### Сделано в 16.5b (Session 2, 2026-12-24)

- **Иконки**: `AppIconCache` получил `lookup()` (только кэш, без диска),
  `fallback_pixmap()`, кэш результатов `is_file()` (включая отрицательный)
  и общий LRU 768 на окно (таблица, сводка, пикер профиля, импорт
  запущенных). Delegate в `paint()` не грузит иконки: рисует fallback и
  просит прогрев. `prewarm_visible_icons()` в таймере таблиц (0 мс) грузит
  1–3 иконки за тик в пределах ~4 мс, обновляя только ячейки названия.
- **Снимок процессов**: `snapshot_query(apps)` описывает нужные детали;
  `running_process_snapshot(query)` сначала получает имена через Win32
  Toolhelp, а `exe`/`cmdline` читает только для лаунчеров с аргументами и
  проверки по папкам. При недоступности Toolhelp — прежний полный проход.
  `running_ids_for_snapshot()` сравнивает секции снимка с предыдущим и
  вызывает `matches()` только для затронутых приложений.
- **Модель и поиск**: `AppTableModel.set_apps()` при том же наборе/порядке
  строк рассылает `dataChanged` только по изменившимся строкам, при
  перестановке — `layoutChanged` с persistent-индексами, reset остаётся для
  смены набора строк. Контроллер предвычисляет haystack поиска и
  сортировочные строки при смене `apps`; `_sort_text` кэшируется `lru_cache`.
- **Контроль**: `perf.py` + флаг `--profile` (импорт → первый кадр →
  загрузка → снимок → применение → фильтр/поиск → сохранение);
  `tests/test_perf.py` проверяет бюджеты на 500 приложениях (offscreen).
  Замеры 16.5b (500 приложений, offscreen): поиск ~0.24 мс, сортировка
  ~0.02 мс, обработчик фильтра ~0.38 мс (макс 0.46), клик выбора ~0.38 мс
  (макс 0.62), два применения снимка ~14.85 мс суммарно; реальный снимок
  на 111 приложениях: запрос с деталями 11.2 мс против 28.5 мс полного
  прохода (совпадение `matches()` одинаковое).

### Исправления после 16.5b (2026-12-24): отклик кликов, сортировки, сводки и pop-up

- **Сводка не пересчитывается, пока скрыта**: при скрытом pop-up или вкладке «Журнал»
  пересчёт плана только выставляет `_plan_dirty` (без `plan_preview`,
  `QListWidgetItem` и синхронных `AppIconCache.pixmap`). При открытии
  «Сводки» план строится один раз; иконки — LRU/fallback, реальные
  догружаются idle-таймером 1–3/тик (~4 мс). Замер до/после на 500
  приложениях: обновление скрытой сводки после select all ~58 мс → ~0.1 мс.
- **Счётчики и запись выбора**: простой клик и массовые действия выбора
  не пишут `settings.json` каждый раз (`toggle(..., save=False)`); запись
  откладывается на 250 мс и сбрасывается на СТАРТ/СТОП/профиле/закрытии;
  протяжка сохраняет один раз на отпускании. Счётчики/кнопки — на следующем
  тике `_counts_timer`.
- **Сортировка**: стрелка меняется сразу, reorder — по debounce 60 мс
  (`_sort_apply_timer`); при возврате к `_applied_sort` без `_sort_stale`
  перестановки нет; перед сохранением/операциями/закрытием pending
  сбрасывается. Замер: клик по заголовку ~15–16 мс → ~0.05 мс (обработчик),
  20 быстрых кликов не перерисовывают таблицу.
- **Pop-up**: фиксированная высота хоста/панели, заранее созданный
  `QGraphicsOpacityEffect`, `QStackedWidget` для вкладок, layout/маска до
  показа, fade-only в конечной геометрии (слайд 14 px убран).
- **Тесты/бюджеты**: `tests/test_perf.py` добавляет скрытую сводку
  (`hidden_summary_avg` ~0.10 мс, max ~0.24) и быстрый клик по заголовку
  (`header_click_avg` ~0.05 мс, max ~0.11); `tests/test_gui_qt.py` —
  debounce/возврат сортировки, ленивую сводку и idle-иконки, отложенную
  запись простого клика/массового снятия и flush на СТАРТ/закрытии,
  fade-only pop-up.

### Шаг 20 — повторный perf-аудит (2026-12-30)

Профилированы 500 приложений (offscreen): старт/первый кадр, клики, массовое
выделение, протяжка, фильтры/поиск/сортировка, снимок процессов, массовые
статусы и undo/redo, открытие диалогов, смена темы/акцента, оверлей загрузки,
план профиля. Найдены и исправлены регрессии и горячие точки:

- **Пикер профиля**: `CheckableTable.fit_columns_to_contents()` больше не
  вызывает `sizeHintForColumn()` по всем строкам, если ширины уже заданы
  сохранёнными значениями или `SMALL_COLUMN_WIDTH_DEFAULTS` (подгонка нужна
  только для колонок без ширины). Открытие пикера на 500 приложениях:
  init 112–125 → 17–28 мс, показ ~95 → ~8–19 мс.
- **Массовые статусы и undo/redo**: `storage.set_app_state_value()` обновляет
  только запись приложения и не нормализует весь `app_state` на каждый вызов
  (было квадратично). Пара undo/redo на 100 приложениях: 97.1 → 27.2–33.8 мс;
  массовый статус 100 приложений ~5.7 мс, 400 — ~16.9 мс.
- **Тема/акцент**: `ui/theme.py::apply()` не пересоздаёт стиль `Fusion`
  (~36 мс) и не ставит ту же палитру повторно; `App.eventFilter` один раз
  берёт тип события и сразу выходит для необрабатываемых типов (массовые
  Polish/StyleChange при смене темы). Смена темы/акцента 205–235 → 145–172 мс;
  остаток (~140 мс) — переполировка QSS ~249 виджетов внутри Qt, она
  неизбежна при смене цветов QSS.
- **Снимок процессов**: `AppInfo` кэширует `process_names`, `target_dir`,
  `family_prefix` (frozen dataclass + `cached_property`). Применение снимка
  со сменой 150 запущенных из 500: 6.9–7.7 → 1.1–1.5 мс; два снимка в
  `test_perf`: 15.25 → 6.57 мс.
- **Тесты**: `tests/test_perf.py` — новый
  `test_heavy_snapshot_and_history_budgets()` (снимок 150, массовый статус,
  undo/redo, открытие пикера); `StartupBudgetTest` детерминированно
  дожидается события `apps` (без кэша `discover` подменён).

Замеры после (500 приложений, offscreen): импорты 493–513 мс,
`window_init` 108–111 мс, показ + первый кадр 76–90 мс (итого ~690–710 мс,
в бюджете ≤ 1.0 с; база 18e 674–682 мс); клик 0.13–0.18 мс (max 0.5);
массовый выбор/снятие 400 — 0.5–0.6 мс; протяжка 20×10 — 2.4 мс;
обработчик фильтра 0.5–0.6 мс (с `processEvents` 11.3–11.9 мс, max 18–22);
поиск 0.6–0.8 мс; клик по заголовку сортировки 0.04–0.11 мс; оверлей
загрузки 0.6 мс; диалоги (создание + показ + закрытие): настройки ~92–95 мс,
справка 34–35, багрепорт 38, запущенные 44–48, редактор профиля 41, пикер
46–47 мс; план профиля ~0.00 мс. Бюджеты шага 16.5 соблюдены; остаточные
величины — смена темы (~150 мс, Qt QSS) и первое открытие настроек (~95 мс,
сборка 7 вкладок).

### Бюджеты

- Главный поток: ≤ 8–10 мс на действие, ноль периодических фризов.
- Старт до первого кадра с таблицей: ~0.6–1.0 с (в основном импорты
  Python/PySide6; Rust-версия 2.0 ориентировочно 0.05–0.15 с).
- Применение снимка: < 8 мс на 500 приложениях.
- Серия из 20 быстрых кликов/переключений фильтров: задержка отклика
  ≤ ~30 мс.
- Память и размер: Python/PySide6 — базовые ~100–200 МБ и десятки–сотни МБ
  поставки; Rust-версия 2.0 ориентировочно 30–80 МБ и 5–15 МБ exe.

### Выбор GUI

Qt остаётся для v1: альтернативы (egui, Slint, Tauri/WebView2, WinUI 3,
Avalonia) либо не для Python, либо тяжелее по памяти/рантайму. Переезд
означает переписывание визуального слоя (делегаты, диалоги, меню, темы,
drag&drop) при переносимой бизнес-логике. Для 2.0 после шага 20 —
опциональный Rust-спайк на egui/Slint с замерами старта/RAM/размера.

### 18d: диалоги, настройки, справка, багрепорт

- `ui/widgets.py`: `ToggleSwitch`, `StyledComboBox` + `ComboItemDelegate`, `PivotTabBar`, `InfoBar`. `QMenu`/попапы комбобоксов — скругление 10 px через прозрачный фон/маску.
- `SettingsDialog`: вкладки (`QTabWidget#settingsTabs`), кнопка сброса оформления в футере, акцент — `accent_combo`.
- `HelpDialog`: список тем `topics_list` + `browser`, `help_html(topic)` (по умолчанию `hotkeys` для совместимости), темы в `dialog.help.topic.*`.
- `ReportDialog` + `bugButton` (`BUG_REPORT_URL = ""` — кнопка GitHub неактивна до указания URL); отчёт: тип, описание, шаги, опционально системные сведения и хвост журнала (50 строк).
- `App.info_bar` — неблокирующие уведомления вместо модальных `QMessageBox` для результатов/ошибок; `RunningAppsDialog.info_bar` — для ошибок загрузки/добавления. Журнал хранит `_log_entries` и раскрашивает строки по уровню (`_log_level`/`_render_log`), `log_clear_button` очищает.
- Правки QSS: `min-height` кнопок под радиус, приглушённые неактивные кнопки, `#helpTopics`, `#reportEdit`, `#infoBar`, `#detailsClearButton`, `#bugButton`. Строк в `docs/strings.tsv`/`locales` — 608.

### 18e: проверки дизайна

- **Контраст**: `tests/test_theme.py` проверяет WCAG-контраст для обеих тем и всех 5 акцентов на всех поверхностях (`page`, `bg`, `surface`, `surface_solid`, `surface_alt`, `surface_hover`, `surface_pressed`, `selection_bg`, `hover_row`, `accent_soft`): `text`/`text_muted`, `accent`, `success`, `danger`, `warning` ≥ 4.5:1; `on_accent` на `accent`/`accent_hover`/`accent_pressed` ≥ 4.5:1; `ICON_MUTED` ≥ 3:1. В `ui/theme.py` скорректированы светлые статусы (`success #486852`, `danger #974a3f`, `warning`/`favorite #795b2d`), светлые и тёмные состояния акцентов (минимум для текста на `surface_hover`/`selection_bg`/`accent_soft` и `on_accent` на `pressed`), `ICON_MUTED` (`#7e7a73` светлая, `#727273` тёмная). `text_disabled` — неактивный текст, исключён из порога 4.5.
- **Минимальная ширина**: в `ui/widgets.py` добавлен `ElidedLabel` (paintEvent рисует `elidedText`, `.text()` сохраняет полную строку); `updated_label` нижнего бара переведён на него с растяжением `1`, поэтому на 760×560 подпись «Обновлено: …» усекается многоточием без наезда на «Найдено».
- **DPI 100/125/150**: `tests/test_dpi.py` запускает offscreen-субпроцессы с `QT_SCALE_FACTOR` 1.0/1.25/1.5 и проверяет DPR, размеры pixmap (1280×720, 1600×900, 1920×1080), неизменность логической геометрии 1280×720 / 760×560 и нижний бар. На Windows-платформе проверены главное окно (1280×720 и 760×560) и диалоги настроек (все вкладки), справки, багрепорта, запущенных, редактора/пикера профиля и первого запуска — 0 обрезаний на всех трёх масштабах. Временные скриншоты: 2 темы × 5 акцентов × 3 масштаба (30 PNG, 1280×720/1600×900/1920×1080), средняя яркость тёмной 0.087, светлой 0.958, акцент присутствует в каждой паре; в репозиторий не коммитились.
- **Быстродействие**: `tests/test_perf.py` → `StartupBudgetTest` (первый кадр с 500 приложениями offscreen < 500 мс). Замер полного старта до первого кадра (500 приложений, offscreen): 674.7 / 681.9 / 669.3 мс (импорты ~456 мс, `QApplication` ~15, сборка окна ~111, показ ~90) — не медленнее базовых 713.3 мс из 16.5a и в бюджете ≤ 1.0 с; новых зависимостей нет.

### 18.5a: режим лаунчера (трей, один экземпляр, автозагрузка, горячая клавиша)

- **Настройки**: секция `settings.json → launcher` (`storage.LAUNCHER_DEFAULTS`, схема 11): `close_to_tray` (по умолчанию `false`), `start_minimized` (`false`), `autostart` (`false`), `global_hotkey` (`true`), `tray_hint_shown` (`false`). Контроллер: `launcher_settings()` / `set_launcher_setting(key, bool)`; `gui_qt` не импортирует `storage`, значения получает через контроллер.
- **Трей** (`gui_qt.py`): `QSystemTrayIcon` создаётся в `App._setup_launcher()` только при `QSystemTrayIcon.isSystemTrayAvailable()` и при `manage_system=True` (в тестах/offscreen системные интеграции не трогаются). Иконка рисуется в `tray_icon()` из токенов `ui/theme.py` (акцентная скруглённая плашка + `app`), обновляется в `_apply_theme()`. Контекстное меню (`style_popup_menu`): «Открыть/Свернуть» | подменю «Профили» (пункты с цветной точкой, клик вызывает `controller.run_profile(profile_id)`, без профилей — неактивный «Нет профилей») | «Настройки» | «Справка», «Сообщить об ошибке» | «Выход». Подменю пересобирается при изменении профилей и перед показом меню; надпись «Открыть/Свернуть» обновляется по видимости окна. Клик по иконке переключает окно. «Настройки»/«Справка»/«Сообщить об ошибке» из трея сначала показывают главное окно.
- **Закрытие в трей**: при включённом `close_to_tray` и наличии трея `closeEvent` сохраняет отложенные настройки/геометрию и скрывает окно; balloon-подсказка (`tray.message.hidden.*`) показывается один раз за всё время: флаг `launcher.tray_hint_shown` сохраняется в `settings.json` и проверяется вместе с сессионным `_tray_hint_shown`, поэтому повторные закрытия и следующие запуски её не показывают. Выход через меню трея ставит `_quitting`, вызывает обычное закрытие, снимает трей/горячую клавишу и завершает `QApplication`. Без трея или при выключенной настройке крестик закрывает приложение как раньше. `start_minimized` учитывается в `main.run_qt`: окно не показывается до первого открытия из трея/по клавише (при отсутствии трея игнорируется).
- **Один экземпляр**: `single_instance.SingleInstance` — именованный mutex `Local\AppDeckSingleInstance` (`CreateMutexW`, `ERROR_ALREADY_EXISTS`). `main.main()` берёт его для обычного запуска (не `--fresh`) до создания контроллера; поведение второго экземпляра — в разделе 18.5b.
- **Горячая клавиша**: `hotkey.GlobalHotkey` (`QAbstractNativeEventFilter`) регистрирует `Ctrl+Alt+Space` (`RegisterHotKey`, `MOD_CONTROL|MOD_ALT|MOD_NOREPEAT`, `HOTKEY_ID 0x4150`), ловит `WM_HOTKEY` (`windows_generic_MSG`/`windows_dispatcher_MSG`) и вызывает переключатель окна через `QTimer.singleShot(0, ...)`. Включена по умолчанию (`global_hotkey=true`); при неудачной регистрации пишет `app.log.error.global_hotkey` и переключатель в настройках возвращается; `Ctrl+Alt+Space` добавлен в `HOTKEY_ENTRIES`. Переключение из трея: видимое и активное окно — скрыть, иначе показать и активировать.
- **Автозагрузка**: `autostart.py` пишет команду в `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (`AppDeck`, путь к `pythonw.exe`/собранному EXE и `main.py` в кавычках; для frozen-exe — сам exe) и очищает `StartupApproved\Run`; при старте `sync_registered()` приводит запись к настройке. `startup_approved_value()`/`is_startup_disabled()` читают флаг Task Manager (`StartupApproved\Run`, первый little-endian DWORD `3` — отключено), `is_enabled()` = запись в `Run` есть и Task Manager не отключил её. Если при запуске настройка `autostart=true`, а в Task Manager автозагрузка выключена, приложение уважает выбор пользователя: снимает настройку (`autostart=false`) и удаляет запись. Перед открытием настроек `_refresh_autostart_from_system()` сверяет переключатель с фактическим `is_enabled()`, поэтому внешнее отключение/удаление сразу отражается в UI. Системные изменения выполняются только при `manage_system=True` (`main.run_qt`, кроме `--fresh`), поэтому `--fresh` и тесты не трогают реестр. При ошибке записи настройка откатывается и пишется `app.log.error.autostart`.
- **Вкладка «Трей и уведомления»**: четыре `ToggleSwitch` (`close_to_tray_checkbox`, `start_minimized_checkbox`, `autostart_checkbox`, `global_hotkey_checkbox`) с подсказками; `SettingsDialog.launcher_setting_changed(key, bool)` → `App._on_launcher_setting_changed`, при ошибке автозапуска/регистрации клавиши переключатель возвращается. Строки: `dialog.settings.{close_to_tray,start_minimized,autostart,global_hotkey}(.hint)`, `tray.menu.*`, `tray.message.hidden.*`, `hotkeys.global_toggle`.
- **Тесты**: `tests/test_launcher.py` (настройки/нормализация, автозагрузка через моки, mutex, фильтр `WM_HOTKEY`), `tests/test_main.py` (второй экземпляр не создаёт контроллер), `LauncherTrayTest` в `test_gui_qt.py` (меню и порядок пунктов, запуск профиля, открыть/свернуть, закрытие в трей и подсказка один раз, отсутствие трея, настройки и откат при ошибке, `start_minimized`). Живая проверка: mutex и `RegisterHotKey`/`UnregisterHotKey` на Windows — успешно. Без новых зависимостей.

### 18.5b: активация окна уже запущенного экземпляра

- **`window_activation.py`**: первый экземпляр после захвата mutex пишет PID в `%TEMP%\AppDeckSingleInstance.pid` и очищает файл при выходе (только если в нём всё ещё его PID). pywin32 импортируется лениво. `find_window_for_pid()` перебирает верхнеуровневые окна (`EnumWindows`, `GetWindowThreadProcessId`): приоритет — активное окно этого PID, затем видимое окно с заголовком (главное `AppDeck` не свёрнуто), затем скрытое главное окно из трея. `activate_window()` разворачивает свёрнутое (`SW_RESTORE`), показывает скрытое (`SW_SHOW`) и вызывает `SetForegroundWindow` с fallback через `AttachThreadInput`/`BringWindowToTop`. `notify_already_running()` показывает `MessageBoxW`, если окно не найдено.
- **`main.py`**: `handle_second_instance()` всегда пытается активировать окно первого экземпляра (успех — `app.log.single_instance_activated`), иначе пишет `app.log.single_instance` и показывает уведомление `dialog.single_instance.title/message`. `--fresh` по-прежнему не берёт mutex и не пишет PID-файл.
- **Настройки/UI**: настройка не вводится и переключателя в настройках нет — активация включена всегда; схема `settings.json` остаётся 11 (шаг 19 добавляет только значения `ui.language`, включая `system` по умолчанию).
- **Тесты**: `WindowActivationTest` в `test_launcher.py` (выбор окна по PID/видимости/свёрнутости/foreground, `SW_RESTORE`/`SW_SHOW`, fallback активации, PID-файл, отсутствие настройки активации), `test_main.py` (активация, уведомление, запись/очистка PID-файла). Живая проверка Windows: реальное окно PySide6 найдено по PID, скрытое показано, свёрнутое развёрнуто.
