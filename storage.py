"""Чтение и запись пользовательских данных AppDeck.

Модуль ничего не знает про интерфейс и процессы: только JSON-файлы в
папке данных пользователя (``%APPDATA%\\AppDeck``). Все записи атомарные,
чтобы сбой питания или падение приложения не оставило полузаписанный файл.
"""

from __future__ import annotations
from i18n import tr, trn

import json
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any

import paths

BASE_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = paths.DATA_DIR / "settings.json"
APPS_CONFIG_PATH = paths.DATA_DIR / "apps.json"

SETTINGS_SCHEMA_VERSION = 11

# Ширины колонок: стандартизированные значения (кратны 10 px), снятые с
# ручной настройки; пользователь может менять каждую
# перетаскиванием. Запас — под шеврон сортировки.
COLUMN_WIDTH_DEFAULTS: dict[str, int] = {
    "check": 50,
    "status": 120,
    "name": 320,
    "path": 600,
}
MIN_COLUMN_WIDTH = 40
MAX_COLUMN_WIDTH = 4000

# Последние размеры диалогов (ширина, высота). Ключи — стабильные имена
# диалогов; при открытии применяются сохранённые размеры, после закрытия
# запоминаются последние. Все таблицы выбора дополнительных окон одного
# размера — по примеру таблицы запускаемых приложений профиля «1».
DIALOG_SIZE_DEFAULTS: dict[str, tuple[int, int]] = {
    "settings": (940, 480),
    "profile_editor": (700, 400),
    "profile_picker": (780, 440),
    "running_apps": (840, 480),
    "help": (780, 560),
}
MIN_DIALOG_SIDE = 200
MAX_DIALOG_SIDE = 4000

# Ширины колонок общих малых таблиц выбора (пикер профиля, «Из запущенных
# и окон»): Выбор / Приложение / Путь (+ «Окно» в запущенных). Ключи те же,
# что в ui.small_column_widths; применяются, когда эта секция пуста (колонки
# ещё не подгонялись пользователем вручную).
SMALL_COLUMN_WIDTH_DEFAULTS: dict[str, int] = {
    "check": 50,
    "name": 200,
    "path": 324,
    "window": 209,
}

# Стартовый размер главного окна (когда геометрия ещё не сохранена) и его
# минимальный размер. Единственный источник правды: gui_qt получает значения
# через controller.
MAIN_WINDOW_WIDTH = 1280
MAIN_WINDOW_HEIGHT = 720
MAIN_WINDOW_MIN_WIDTH = 760
MAIN_WINDOW_MIN_HEIGHT = 560

# Сортировка списка: ключ колонки и направление. По умолчанию — приложение
# по алфавиту (шеврон вниз).
SORT_DEFAULTS: dict[str, Any] = {"key": "name", "descending": True}
SORT_KEYS: tuple[str, ...] = ("name", "status", "check", "path")

# Настройки интерфейса: ключ → безопасное умолчание. Тип умолчания задаёт
# допустимый тип значения. Список расширяется следующими шагами (фильтры,
# тема), старые файлы без секции ui получают умолчания при загрузке.
UI_DEFAULTS: dict[str, Any] = {
    "show_path": True,
    "show_checkboxes": True,
    "column_widths": dict(COLUMN_WIDTH_DEFAULTS),
    # Ширины из column_widths применяются при старте (умолчания или ручные);
    # умолчания или ручные); false — подгонка колонок по содержимому.
    "column_widths_custom": True,
    # Нижняя панель «Проверка и журнал» раскрыта; по умолчанию свёрнута.
    "details_open": False,
    # Полоса фильтров-чипов под таблицей; по умолчанию скрыта до «Фильтров».
    "filters_open": False,
    # Активный чип фильтра; «Все» не показывает скрытые.
    "active_filter": "all",
    # Сортировка списка.
    "sort": dict(SORT_DEFAULTS),
    # Геометрия окна (base64 от QMainWindow.saveGeometry). Пустая строка —
    # использовать стартовый размер из gui_qt.
    "geometry": "",
    # Последние размеры диалогов; отсутствующие ключи — к умолчаниям.
    "dialog_sizes": dict(DIALOG_SIZE_DEFAULTS),
    # Ширины колонок общих таблиц выбора (пикер профиля, запущенные окна);
    # пусто — колонки подгоняются по содержимому.
    "small_column_widths": {},
    # Язык, тема и акцент оформления (шаги S7 и 18a).
    "language": "system",
    "theme": "dark",
    "accent": "mono",
}

# Допустимые значения ui.language, ui.theme и ui.accent.
LANGUAGE_KEYS: tuple[str, ...] = ("system", "ru", "en", "zh")
THEME_KEYS: tuple[str, ...] = ("system", "dark", "light")
ACCENT_KEYS: tuple[str, ...] = ("mono", "copper", "brass", "plum", "sage")

# Настройки безопасности. По умолчанию системная защита и список
# never_close_processes из apps.json действуют; разрешение можно включить
# только явно — тогда их можно закрывать (кроме собственного PID и
# PROTECTED_PROCESSES).
SECURITY_DEFAULTS: dict[str, Any] = {
    "allow_close_system_protected": False,
}

# Режим лаунчера (шаг 18.5a): трей, свёрнутый старт, автозагрузка и
# глобальная клавиша. Закрытие в трей по умолчанию выключено: обычный
# крестик закрывает приложение, пока пользователь не включит настройку.
LAUNCHER_DEFAULTS: dict[str, bool] = {
    "close_to_tray": False,
    "start_minimized": False,
    "autostart": False,
    "global_hotkey": True,
    "tray_hint_shown": False,
}

# Источники автопоиска приложений. Ключи совпадают с
# discovery.SCAN_SOURCE_KEYS; ручные записи из apps.json загружаются всегда.
SCAN_SOURCE_DEFAULTS: dict[str, bool] = {
    "shortcuts": True,
    "registry": True,
    "uwp": True,
    "portable": True,
}

# Допустимые значения ui.active_filter: ключ чипа.
FILTER_KEYS: tuple[str, ...] = (
    "all",
    "running",
    "favorite",
    "system",
    "protected",
    "admin",
    "hidden",
)
MAX_GEOMETRY_LENGTH = 4096

# Пользовательские статусы приложений. Хранятся в settings.json → app_state
# по стабильному AppInfo.id, а не в apps.json и не в кэше автопоиска.
APP_STATE_DEFAULTS: dict[str, Any] = {
    "favorite": False,
    "hidden": False,
    "locked": False,
    "run_as_admin": False,
    "name": "",
}
APP_STATUS_FIELDS = ("favorite", "hidden", "locked", "run_as_admin")
MAX_APP_NAME_LENGTH = 200

# Профили: именованные наборы приложений. Порядок в списке задаёт порядок
# показа; поле order нормализуется в 0..N-1. app_ids (запуск) и close_app_ids
# (закрытие/исключения) чистятся от нестроковых и повторяющихся значений,
# пересечение решается в пользу запуска; несуществующие id убирает
# контроллер после загрузки. Цвет профиля — только из палитры, иначе
# подставляется по позиции.
PROFILE_NAME_MAX_LENGTH = 80
PROFILE_ID_MAX_LENGTH = 64
PROFILE_CLOSE_MODES: tuple[str, ...] = (
    "none",
    "selected",
    "all_others",
    "all_except",
)
DEFAULT_PROFILE_CLOSE_MODE = "all_others"
PROFILE_COLORS: tuple[str, ...] = (
    "#2e6bf5",
    "#8a5cf6",
    "#0f7b8a",
    "#c19c00",
    "#c42b1c",
    "#0f7b0f",
    "#d1477a",
    "#d97706",
    "#6b7280",
    "#8d6e63",
)
PROFILE_DEFAULTS: dict[str, Any] = {
    "id": "",
    "name": "",
    "app_ids": [],
    "close_app_ids": [],
    "close_mode": DEFAULT_PROFILE_CLOSE_MODE,
    "color": PROFILE_COLORS[0],
    "order": 0,
}

DEFAULT_APPS_CONFIG: dict[str, Any] = {
    "manual_apps": [],
    "never_close_processes": [],
    "exclude_name_patterns": [],
    "exclude_target_patterns": [],
}

LOG = logging.getLogger(__name__)


class StorageError(RuntimeError):
    """Ошибка чтения или записи пользовательских данных."""


def _read_json(path: Path) -> dict[str, Any]:
    """Прочитать JSON-объект. Файла нет — пустой словарь."""

    if not path.exists():
        return {}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise StorageError(
            tr("common.file.read_failed", path=str(path), error=str(error))
        ) from error

    if not isinstance(data, dict):
        raise StorageError(tr("common.file.read_not_object", path=str(path)))
    return data


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    """Записать JSON во временный файл рядом и подменить им старый.

    os.replace на Windows атомарен в пределах одной папки, поэтому временный
    файл создаётся именно в папке назначения, а не в системном temp.
    """

    path.parent.mkdir(parents=True, exist_ok=True)

    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def load_settings(path: Path = SETTINGS_PATH) -> dict[str, Any]:
    """Настройки. Битый файл не должен мешать запуску приложения."""

    try:
        return _read_json(Path(path))
    except StorageError as error:
        LOG.warning(
            "%s", tr("storage.read_settings_failed", error=str(error))
        )
        return {}


def normalize_column_widths(value: Any) -> dict[str, int]:
    """Ширины колонок: известные ключи, целые пиксели в разумных границах.

    Неизвестные ключи отбрасываются, мусор заменяется умолчаниями: файл
    настроек может быть испорчен вручную или записан другой версией.
    """

    widths = dict(COLUMN_WIDTH_DEFAULTS)
    if not isinstance(value, dict):
        return widths

    for key, default in COLUMN_WIDTH_DEFAULTS.items():
        width = value.get(key)
        if isinstance(width, int) and not isinstance(width, bool):
            widths[key] = min(max(width, MIN_COLUMN_WIDTH), MAX_COLUMN_WIDTH)
    return widths


SMALL_COLUMN_KEYS = ("check", "name", "path", "window")


def normalize_small_column_widths(value: Any) -> dict[str, int]:
    """Ширины колонок малых таблиц: только известные ключи в границах."""

    if not isinstance(value, dict):
        return {}
    widths: dict[str, int] = {}
    for key in SMALL_COLUMN_KEYS:
        raw = value.get(key)
        if type(raw) is not int or isinstance(raw, bool):
            continue
        widths[key] = min(max(raw, MIN_COLUMN_WIDTH), MAX_COLUMN_WIDTH)
    return widths


def normalize_dialog_sizes(value: Any) -> dict[str, tuple[int, int]]:
    """Последние размеры диалогов: известные ключи, целые стороны в границах."""

    sizes = dict(DIALOG_SIZE_DEFAULTS)
    if not isinstance(value, dict):
        return sizes

    for key, default in DIALOG_SIZE_DEFAULTS.items():
        raw = value.get(key, default)
        if not isinstance(raw, (list, tuple)) or len(raw) != 2:
            continue
        width, height = raw
        if (
            type(width) is not int
            or type(height) is not int
        ):
            continue
        sizes[key] = (
            min(max(width, MIN_DIALOG_SIDE), MAX_DIALOG_SIDE),
            min(max(height, MIN_DIALOG_SIDE), MAX_DIALOG_SIDE),
        )
    return sizes


def normalize_app_state(value: Any) -> dict[str, dict[str, Any]]:
    """Состояние приложений: известные поля, правильные типы, без мусора.

    Запись приложения хранит только значения, отличные от умолчаний.
    Пустые записи, незнакомые поля и значения неверного типа отбрасываются:
    файл настроек может быть испорчен вручную.
    """

    result: dict[str, dict[str, Any]] = {}
    if not isinstance(value, dict):
        return result

    for raw_id, raw_state in value.items():
        app_id = str(raw_id).strip()
        if not app_id or not isinstance(raw_state, dict):
            continue

        state: dict[str, Any] = {}
        for key, default in APP_STATE_DEFAULTS.items():
            item = raw_state.get(key, default)
            if type(item) is not type(default):
                item = default
            elif isinstance(item, str):
                item = item.strip()[:MAX_APP_NAME_LENGTH]
            if item != default:
                state[key] = item
        if state:
            result[app_id] = state
    return result


def get_app_state(settings: dict[str, Any], app_id: str) -> dict[str, Any]:
    """Полное состояние приложения с умолчаниями для отсутствующих полей."""

    state = dict(APP_STATE_DEFAULTS)
    raw_state = settings.get("app_state")
    if not isinstance(raw_state, dict):
        return state
    saved = raw_state.get(str(app_id))
    if not isinstance(saved, dict):
        return state
    for key, default in APP_STATE_DEFAULTS.items():
        item = saved.get(key, default)
        if type(item) is type(default):
            state[key] = item
    return state


def set_app_state_value(
    settings: dict[str, Any], app_id: str, key: str, value: Any
) -> bool:
    """Изменить одно поле состояния приложения прямо в settings.

    False — неизвестное поле, неверный тип или пустой id. Запись с одними
    умолчаниями удаляется, чтобы файл не разрастался.
    """

    if key not in APP_STATE_DEFAULTS:
        return False
    if type(value) is not type(APP_STATE_DEFAULTS[key]):
        return False
    app_id = str(app_id).strip()
    if not app_id:
        return False

    raw_state = settings.get("app_state")
    states = raw_state if isinstance(raw_state, dict) else {}
    if states is not raw_state:
        settings["app_state"] = states
    saved = states.get(app_id)
    state = dict(APP_STATE_DEFAULTS)
    if isinstance(saved, dict):
        for field, default in APP_STATE_DEFAULTS.items():
            item = saved.get(field, default)
            if type(item) is type(default):
                state[field] = item
    state[key] = value
    compact = {
        field: item
        for field, item in state.items()
        if item != APP_STATE_DEFAULTS[field]
    }
    if compact:
        states[app_id] = compact
    else:
        states.pop(app_id, None)
    return True


def normalize_profiles(value: Any) -> list[dict[str, Any]]:
    """Профили: список словарей с известными полями и правильными типами.

    Мусор отбрасывается, отсутствующий/повторный id заменяется новым,
    пустое имя — «Профиль», app_ids дедуплицируются с сохранением порядка.
    Профили сортируются по order и получают последовательные номера.
    """

    if not isinstance(value, list):
        return []

    seen_ids: set[str] = set()
    prepared: list[tuple[int, int, dict[str, Any]]] = []
    for index, raw in enumerate(value):
        if not isinstance(raw, dict):
            continue

        raw_id = raw.get("id")
        profile_id = raw_id.strip() if isinstance(raw_id, str) else ""
        profile_id = profile_id[:PROFILE_ID_MAX_LENGTH]
        if not profile_id or profile_id in seen_ids:
            profile_id = f"profile-{uuid.uuid4().hex[:12]}"
            while profile_id in seen_ids:
                profile_id = f"profile-{uuid.uuid4().hex[:12]}"
        seen_ids.add(profile_id)

        raw_name = raw.get("name")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        name = name[:PROFILE_NAME_MAX_LENGTH]
        if not name:
            name = tr("storage.profile_default_name")

        app_ids: list[str] = []
        raw_apps = raw.get("app_ids")
        if isinstance(raw_apps, list):
            for item in raw_apps:
                if not isinstance(item, str):
                    continue
                app_id = item.strip()
                if app_id and app_id not in app_ids:
                    app_ids.append(app_id)

        close_app_ids: list[str] = []
        raw_close = raw.get("close_app_ids")
        if isinstance(raw_close, list):
            for item in raw_close:
                if not isinstance(item, str):
                    continue
                app_id = item.strip()
                if (
                    app_id
                    and app_id not in app_ids
                    and app_id not in close_app_ids
                ):
                    close_app_ids.append(app_id)

        raw_close_mode = raw.get("close_mode")
        if raw_close_mode in PROFILE_CLOSE_MODES:
            close_mode = raw_close_mode
        else:
            # Миграция прежнего флага: true → all_others, false → selected.
            legacy = raw.get("close_unselected", True)
            close_mode = (
                "selected"
                if legacy is False
                else DEFAULT_PROFILE_CLOSE_MODE
            )
        if close_mode in ("none", "all_others"):
            close_app_ids = []

        raw_color = raw.get("color")
        color = raw_color.strip().lower() if isinstance(raw_color, str) else ""
        if color not in PROFILE_COLORS:
            color = ""

        raw_order = raw.get("order", index)
        order = (
            raw_order
            if isinstance(raw_order, int) and not isinstance(raw_order, bool)
            else index
        )
        prepared.append(
            (
                order,
                index,
                {
                    "id": profile_id,
                    "name": name,
                    "app_ids": app_ids,
                    "close_app_ids": close_app_ids,
                    "close_mode": close_mode,
                    "color": color,
                    "order": order,
                },
            )
        )

    prepared.sort(key=lambda item: (item[0], item[1]))
    result: list[dict[str, Any]] = []
    for order, (_ignored_order, _ignored_index, profile) in enumerate(prepared):
        profile["order"] = order
        if not profile["color"]:
            profile["color"] = PROFILE_COLORS[order % len(PROFILE_COLORS)]
        result.append(profile)
    return result


def normalize_geometry(value: Any) -> str:
    """Геометрия окна: base64-строка от Qt или пустая строка.

    Формат Qt-геометрии — base64 из бинарного QByteArray. Содержимое
    проверять незачем: restoreGeometry сам вернёт False на мусоре. Здесь
    только тип и разумная длина, чтобы файл настроек не разрастался.
    """

    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > MAX_GEOMETRY_LENGTH:
        return ""
    return text


def normalize_filter_key(value: Any) -> str:
    """Ключ активного фильтра: только известные чипы, иначе «Все»."""

    if isinstance(value, str) and value in FILTER_KEYS:
        return value
    return "all"


def normalize_sort(value: Any) -> dict[str, Any]:
    """Сортировка списка: известный ключ и булево направление.

    Мусор в файле настроек заменяется умолчанием: приложение по алфавиту
    (шеврон вниз).
    """

    sort = dict(SORT_DEFAULTS)
    if not isinstance(value, dict):
        return sort
    key = value.get("key")
    if isinstance(key, str) and key in SORT_KEYS:
        sort["key"] = key
    descending = value.get("descending")
    if type(descending) is bool:
        sort["descending"] = descending
    return sort


def normalize_security(value: Any) -> dict[str, Any]:
    """Настройки безопасности: известные булевы поля, мусор — умалчивание."""

    result = dict(value) if isinstance(value, dict) else {}
    for key, default in SECURITY_DEFAULTS.items():
        item = result.get(key, default)
        result[key] = item if type(item) is type(default) else default
    return result


def normalize_launcher(value: Any) -> dict[str, bool]:
    """Настройки лаунчера: известные булевы ключи, иначе умолчания."""

    result = dict(LAUNCHER_DEFAULTS)
    if not isinstance(value, dict):
        return result
    for key, default in LAUNCHER_DEFAULTS.items():
        item = value.get(key, default)
        result[key] = item if type(item) is bool else default
    return result


def normalize_scan_sources(value: Any) -> dict[str, bool]:
    """Источники сканирования: известные булевы ключи, по умолчанию всё включено."""

    result = dict(SCAN_SOURCE_DEFAULTS)
    if not isinstance(value, dict):
        return result
    for key, default in SCAN_SOURCE_DEFAULTS.items():
        item = value.get(key, default)
        result[key] = item if type(item) is bool else default
    return result


def normalize_settings(data: dict[str, Any]) -> dict[str, Any]:
    """Привести настройки к текущей схеме, не теряя незнакомые ключи.

    Секция ``ui`` получает недостающие умолчания, значения неверного типа
    заменяются умолчаниями. ``app_state`` нормализуется по приложениям;
    ``security`` получает безопасное умолчание запрета закрытия защищённых.
    Ключи, которых эта версия ещё не знает, сохраняются: файл может быть
    записан более новой версией приложения. ``schema_version`` не понижается.
    """

    normalized = dict(data)
    raw_version = normalized.get("schema_version")
    old_schema = (
        not isinstance(raw_version, int)
        or isinstance(raw_version, bool)
        or raw_version < 2
    )
    # Схема 8: финальные умолчания оформления: окно 1280×720, колонки
    # 50/120/320/600, малые диалоги 720×480, настройки 900×600. Один раз
    # сбрасываем раскладку; остальные настройки сохраняются.
    reset_layout = (
        not isinstance(raw_version, int)
        or isinstance(raw_version, bool)
        or raw_version < 8
    )
    # Схема 10: колонка «Путь» показывается по умолчанию.
    show_path_default = reset_layout or raw_version < 10

    raw_ui = normalized.get("ui")
    ui = dict(raw_ui) if isinstance(raw_ui, dict) else {}
    # Настройка шага 14.5a: колонка «Действия» заменена кнопкой «⋯»,
    # переключатель больше не нужен. Старое значение убираем из файла.
    ui.pop("actions_in_context_menu", None)
    # Старая раскладка: правая колонка «Проверка/Журнал» с двумя сплиттерами
    # и сворачиваемые группы списка. В шаге 15.5a колонка и группы убраны,
    # ключи от прежних версий только мешали бы нормализации.
    for obsolete in (
        "splitter_sizes",
        "plan_splitter_sizes",
        "body_splitter_sizes",
        "side_splitter_sizes",
        "collapsed_groups",
        "show_plan",
        "show_log",
        "sort_pinned",
    ):
        ui.pop(obsolete, None)
    for key, default in UI_DEFAULTS.items():
        value = ui.get(key, default)
        ui[key] = value if type(value) is type(default) else default
    if show_path_default:
        ui["show_path"] = True
    raw_widths = ui.get("column_widths")
    if reset_layout:
        raw_widths = None
        ui["column_widths_custom"] = UI_DEFAULTS["column_widths_custom"]
        ui["geometry"] = ""
        ui["filters_open"] = UI_DEFAULTS["filters_open"]
        ui["dialog_sizes"] = dict(DIALOG_SIZE_DEFAULTS)
    if isinstance(raw_widths, dict) and "check" not in raw_widths:
        # Старая схема хранила только status/name/path; после перехода на
        # ручные ширины всех колонок начинаем с умолчаний.
        raw_widths = None
    ui["column_widths"] = normalize_column_widths(raw_widths)
    ui["active_filter"] = normalize_filter_key(ui.get("active_filter"))
    if ui.get("language") not in LANGUAGE_KEYS:
        ui["language"] = UI_DEFAULTS["language"]
    if ui.get("theme") not in THEME_KEYS:
        ui["theme"] = UI_DEFAULTS["theme"]
    if ui.get("accent") not in ACCENT_KEYS:
        ui["accent"] = UI_DEFAULTS["accent"]
    raw_sort = ui.get("sort")
    if (
        old_schema
        and isinstance(raw_sort, dict)
        and raw_sort.get("key") == "status"
        and raw_sort.get("descending") is True
    ):
        # Схема 1 хранила прежнее умолчание (сортировка по состоянию).
        # Один раз переводим его на новое умолчание — по приложению.
        raw_sort = dict(SORT_DEFAULTS)
    ui["sort"] = normalize_sort(raw_sort)
    ui["geometry"] = (
        "" if reset_layout else normalize_geometry(ui.get("geometry"))
    )
    ui["dialog_sizes"] = normalize_dialog_sizes(ui.get("dialog_sizes"))
    ui["small_column_widths"] = normalize_small_column_widths(
        ui.get("small_column_widths")
    )
    normalized["ui"] = ui

    normalized["app_state"] = normalize_app_state(
        normalized.get("app_state")
    )
    normalized["profiles"] = normalize_profiles(normalized.get("profiles"))
    normalized["security"] = normalize_security(normalized.get("security"))
    normalized["launcher"] = normalize_launcher(normalized.get("launcher"))
    normalized["scan_sources"] = normalize_scan_sources(
        normalized.get("scan_sources")
    )

    version = normalized.get("schema_version")
    if (
        not isinstance(version, int)
        or isinstance(version, bool)
        or version < SETTINGS_SCHEMA_VERSION
    ):
        version = SETTINGS_SCHEMA_VERSION
    normalized["schema_version"] = version
    return normalized


def save_settings(path: Path, settings: dict[str, Any]) -> bool:
    """Сохранить настройки. False — запись не удалась, приложение работает дальше."""

    try:
        write_json_atomic(Path(path), settings)
    except OSError as error:
        LOG.warning(
            "%s", tr("storage.save_settings_failed", error=str(error))
        )
        return False
    return True


def load_apps_config(path: Path = APPS_CONFIG_PATH) -> dict[str, Any]:
    """Конфигурация приложений с заполненными по умолчанию ключами.

    В отличие от настроек, битый apps.json — это ошибка: молча потерять
    ручные записи и защищённые процессы нельзя.
    """

    data = _read_json(Path(path))
    for key, default in DEFAULT_APPS_CONFIG.items():
        data.setdefault(key, list(default))
    return data


def save_apps_config(path: Path, config: dict[str, Any]) -> None:
    """Сохранить конфигурацию приложений. Ошибка — StorageError."""

    try:
        write_json_atomic(Path(path), config)
    except OSError as error:
        raise StorageError(
            tr("common.file.save_failed", path=str(path), error=str(error))
        ) from error


def _target_key(target: str) -> str:
    """Нормализованный путь запуска: как в discovery.normalize_target.

    Своя копия вместо импорта discovery: storage не должен тянуть за собой
    pywin32 и сканирование ярлыков.
    """

    expanded = os.path.expandvars(str(target))
    return os.path.normcase(os.path.normpath(os.path.abspath(expanded))).casefold()


def entry_key(entry: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
    """Ключ уникальности ручной записи: путь плюс аргументы."""

    raw_args = entry.get("args") or []
    if not isinstance(raw_args, (list, tuple)):
        raw_args = [raw_args]
    return _target_key(str(entry.get("target", ""))), tuple(str(arg) for arg in raw_args)


def add_manual_app(path: Path, entry: dict[str, Any]) -> bool:
    """Добавить ручную запись или обновить существующую.

    True — запись добавлена, False — уже была и обновлена. Дубликат
    определяется по (target, args): один exe с разными аргументами — это
    разные приложения (Riot Client и League of Legends).
    """

    config = load_apps_config(Path(path))
    manual = config.get("manual_apps")
    if not isinstance(manual, list):
        manual = []
        config["manual_apps"] = manual

    key = entry_key(entry)
    for index, item in enumerate(manual):
        if isinstance(item, dict) and entry_key(item) == key:
            merged = dict(item)
            merged.update(entry)
            manual[index] = merged
            save_apps_config(Path(path), config)
            return False

    manual.append(dict(entry))
    save_apps_config(Path(path), config)
    return True


def remove_manual_app(
    path: Path, target: str, args: tuple[str, ...] = ()
) -> bool:
    """Удалить ручную запись из apps.json по пути и аргументам.

    True — запись найдена и удалена, False — такой записи нет. Ошибка
    чтения или записи — StorageError: молча потерять остальные ручные
    записи нельзя.
    """

    config = load_apps_config(Path(path))
    manual = config.get("manual_apps")
    if not isinstance(manual, list):
        return False

    key = entry_key({"target": target, "args": list(args)})
    for index, item in enumerate(manual):
        if isinstance(item, dict) and entry_key(item) == key:
            del manual[index]
            save_apps_config(Path(path), config)
            return True
    return False
