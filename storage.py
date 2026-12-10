"""Чтение и запись пользовательских данных App Opener.

Модуль ничего не знает про интерфейс и процессы: только JSON-файлы рядом
с приложением. Все записи атомарные, чтобы сбой питания или падение
приложения не оставило полузаписанный файл.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = BASE_DIR / "settings.json"
APPS_CONFIG_PATH = BASE_DIR / "apps.json"

SETTINGS_SCHEMA_VERSION = 1

# Ширины колонок: пользователь может менять каждую перетаскиванием.
COLUMN_WIDTH_DEFAULTS: dict[str, int] = {
    "check": 44,
    "status": 148,
    "name": 320,
    "path": 300,
}
MIN_COLUMN_WIDTH = 40
MAX_COLUMN_WIDTH = 4000

# Группы списка приложений. Порядок — порядок вывода в таблице; правило
# принадлежности живёт в controller, здесь только имена ключей и состояние
# свёрнутости по умолчанию. «Все» — не корзина приложений, а общий
# заголовок над остальными группами.
ALL_GROUP_KEY = "all"
APP_GROUP_KEYS = (
    "running",
    "favorite",
    "other",
    "system",
    "hidden",
)
COLLAPSED_GROUP_DEFAULTS: dict[str, bool] = {
    ALL_GROUP_KEY: False,
    **{key: key == "hidden" for key in APP_GROUP_KEYS},
}

# Настройки интерфейса: ключ → безопасное умолчание. Тип умолчания задаёт
# допустимый тип значения. Список расширяется следующими шагами (тема),
# старые файлы без секции ui получают умолчания при загрузке.
UI_DEFAULTS: dict[str, Any] = {
    "show_log": True,
    "show_plan": True,
    "show_path": False,
    "show_checkboxes": True,
    "column_widths": dict(COLUMN_WIDTH_DEFAULTS),
    "collapsed_groups": dict(COLLAPSED_GROUP_DEFAULTS),
    # Геометрия окна (base64 от QMainWindow.saveGeometry) и размеры частей
    # сплиттеров: «таблица / правая колонка» (ширины) и «проверка / журнал»
    # (высоты). Пустые значения — использовать стартовые размеры из gui_qt.
    "geometry": "",
    "body_splitter_sizes": [],
    "side_splitter_sizes": [],
}

MAX_GEOMETRY_LENGTH = 4096
MAX_SPLITTER_SIZE = 10_000
SPLITTER_PARTS = 2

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
        raise StorageError(f"Не удалось прочитать {path}: {error}") from error

    if not isinstance(data, dict):
        raise StorageError(f"{path}: ожидался JSON-объект")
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
        LOG.warning("Не удалось прочитать настройки: %s", error)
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

    state = get_app_state(settings, app_id)
    state[key] = value
    raw_state = settings.get("app_state")
    states = dict(raw_state) if isinstance(raw_state, dict) else {}
    compact = {
        field: item
        for field, item in state.items()
        if item != APP_STATE_DEFAULTS[field]
    }
    if compact:
        states[app_id] = compact
    else:
        states.pop(app_id, None)
    settings["app_state"] = normalize_app_state(states)
    return True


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


def normalize_splitter_sizes(value: Any) -> list[int]:
    """Размеры частей сплиттера: два неотрицательных целых в пикселях."""

    if not isinstance(value, list):
        return []
    sizes: list[int] = []
    for item in value[:SPLITTER_PARTS]:
        if isinstance(item, int) and not isinstance(item, bool):
            sizes.append(min(max(item, 0), MAX_SPLITTER_SIZE))
        else:
            return []
    return sizes if len(sizes) == SPLITTER_PARTS else []


def normalize_collapsed_groups(value: Any) -> dict[str, bool]:
    """Состояние свёрнутости групп: известные ключи, только bool.

    Файл настроек мог быть записан старой версией без этой секции или
    испорчен вручную. Недостающие группы получают умолчание (свёрнуты
    только «Скрытые»), неизвестные ключи отбрасываются.
    """

    collapsed = dict(COLLAPSED_GROUP_DEFAULTS)
    if not isinstance(value, dict):
        return collapsed
    for key, default in COLLAPSED_GROUP_DEFAULTS.items():
        item = value.get(key, default)
        if type(item) is bool:
            collapsed[key] = item
    return collapsed


def normalize_settings(data: dict[str, Any]) -> dict[str, Any]:
    """Привести настройки к текущей схеме, не теряя незнакомые ключи.

    Секция ``ui`` получает недостающие умолчания, значения неверного типа
    заменяются умолчаниями. ``app_state`` нормализуется по приложениям.
    Ключи, которых эта версия ещё не знает, сохраняются: файл может быть
    записан более новой версией приложения. ``schema_version`` не понижается.
    """

    normalized = dict(data)

    raw_ui = normalized.get("ui")
    ui = dict(raw_ui) if isinstance(raw_ui, dict) else {}
    # Настройка шага 14.5a: колонка «Действия» заменена кнопкой «⋯»,
    # переключатель больше не нужен. Старое значение убираем из файла.
    ui.pop("actions_in_context_menu", None)
    # До переделки раскладки существовали вертикальный «таблица / журнал»
    # и горизонтальный «таблица / план». Теперь это body/side — старые
    # размеры неприменимы и только путали бы восстановление.
    ui.pop("splitter_sizes", None)
    ui.pop("plan_splitter_sizes", None)
    for key, default in UI_DEFAULTS.items():
        value = ui.get(key, default)
        ui[key] = value if type(value) is type(default) else default
    raw_widths = ui.get("column_widths")
    if isinstance(raw_widths, dict) and "check" not in raw_widths:
        # Старая схема хранила только status/name/path; после перехода на
        # ручные ширины всех колонок начинаем с умолчаний.
        raw_widths = None
    ui["column_widths"] = normalize_column_widths(raw_widths)
    ui["collapsed_groups"] = normalize_collapsed_groups(
        ui.get("collapsed_groups")
    )
    ui["geometry"] = normalize_geometry(ui.get("geometry"))
    ui["body_splitter_sizes"] = normalize_splitter_sizes(
        ui.get("body_splitter_sizes")
    )
    ui["side_splitter_sizes"] = normalize_splitter_sizes(
        ui.get("side_splitter_sizes")
    )
    normalized["ui"] = ui

    normalized["app_state"] = normalize_app_state(
        normalized.get("app_state")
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
        LOG.warning("Не удалось сохранить настройки: %s", error)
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
        raise StorageError(f"Не удалось сохранить {path}: {error}") from error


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
