"""Поиск установленных приложений по ярлыкам меню Пуск."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import os
import shlex
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app_control import NEVER_CLOSE_PROCESSES, AppInfo, PROTECTED_PROCESSES

try:
    import pythoncom
    import win32com.client
except ImportError:  # pywin32 ещё не установлен
    pythoncom = None
    win32com = None


BASE_DIR = Path(__file__).resolve().parent
APPS_CONFIG_PATH = BASE_DIR / "apps.json"
CACHE_PATH = BASE_DIR / "apps_cache.json"
CACHE_VERSION = 3

LOG = logging.getLogger(__name__)


class DiscoveryError(RuntimeError):
    """Ошибка поиска приложений."""


def normalize_target(target: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(str(target)))).casefold()


def make_id(target: str | os.PathLike[str], args: tuple[str, ...] = ()) -> str:
    """Стабильный id. Аргументы входят в id: у одного exe бывают режимы.

    «Riot Client» и «League of Legends» — один и тот же RiotClientServices.exe
    с разными аргументами, поэтому id должен различаться.
    """

    normalized = normalize_target(target)
    if args:
        normalized = normalized + "\x00" + "\x1f".join(str(arg) for arg in args)
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]


def parse_arguments(arguments: str | None) -> tuple[str, ...]:
    """Разобрать аргументы ярлыка на простые токены."""

    text = (arguments or "").strip()
    if not text:
        return ()

    try:
        parts = shlex.split(text, posix=False)
    except ValueError:
        parts = text.split()

    result: list[str] = []
    for part in parts:
        if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'":
            part = part[1:-1]
        if part:
            result.append(part)
    return tuple(result)


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DiscoveryError(f"Не удалось прочитать {path}: {error}") from error

    if not isinstance(data, dict):
        raise DiscoveryError(f"{path}: ожидался JSON-объект")
    return data


def load_manual_config(path: Path = APPS_CONFIG_PATH) -> dict[str, Any]:
    data = _load_json(
        path,
        {
            "manual_apps": [],
            "never_close_processes": [],
            "exclude_name_patterns": [],
            "exclude_target_patterns": [],
        },
    )
    data.setdefault("manual_apps", [])
    data.setdefault("never_close_processes", [])
    data.setdefault("exclude_name_patterns", [])
    data.setdefault("exclude_target_patterns", [])
    return data


def _never_close_names(config: dict[str, Any]) -> set[str]:
    """Процессы, которые показываем, но никогда не закрываем."""

    names = {
        str(value).strip().casefold()
        for value in config.get("never_close_processes", [])
        if str(value).strip()
    }
    return NEVER_CLOSE_PROCESSES | names


def _system_root() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows"))


def _is_system_target(target: Path) -> bool:
    try:
        target.resolve().relative_to(_system_root().resolve())
        return True
    except (OSError, ValueError):
        return False


def _is_excluded(name: str, target: Path, config: dict[str, Any]) -> bool:
    name_folded = name.casefold()
    target_folded = str(target).casefold()

    for pattern in config.get("exclude_name_patterns", []):
        if fnmatch.fnmatch(name_folded, str(pattern).casefold()):
            return True

    for pattern in config.get("exclude_target_patterns", []):
        if fnmatch.fnmatch(target_folded, str(pattern).casefold()):
            return True

    return False


def _shortcut_directories() -> list[Path]:
    program_data = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
    app_data = Path(os.environ.get("APPDATA", ""))
    candidates = [
        program_data / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    return [path for path in candidates if path.is_dir()]


def _prefer(candidate: AppInfo, current: AppInfo) -> bool:
    """Из двух ярлыков на один exe выбрать более простой."""

    if len(candidate.args) != len(current.args):
        return len(candidate.args) < len(current.args)
    if len(candidate.name) != len(current.name):
        return len(candidate.name) < len(current.name)
    return candidate.name.casefold() < current.name.casefold()


def _collapse_same_names(apps: list[AppInfo]) -> list[AppInfo]:
    """Один exe с одинаковым названием — одна строка.

    Discord регистрирует два ярлыка: обычный и через --processStart.
    Это не два приложения, поэтому оставляем вариант без аргументов.
    """

    by_key: dict[tuple[str, str], AppInfo] = {}
    for app in apps:
        key = (normalize_target(app.target), app.name.casefold())
        current = by_key.get(key)
        if current is None or _prefer(app, current):
            by_key[key] = app
    return list(by_key.values())


def _discover_start_menu(
    config: dict[str, Any], never_close: set[str]
) -> list[AppInfo]:
    if pythoncom is None or win32com is None:
        raise DiscoveryError(
            "Для поиска приложений нужен pywin32. "
            "Установите его командой: .\\.venv\\Scripts\\python.exe -m pip install pywin32"
        )

    shell = win32com.client.Dispatch("WScript.Shell")
    found: dict[tuple[str, tuple[str, ...]], AppInfo] = {}

    for directory in _shortcut_directories():
        for shortcut_path in directory.rglob("*.lnk"):
            try:
                shortcut = shell.CreateShortcut(str(shortcut_path))
                target_text = os.path.expandvars((shortcut.TargetPath or "").strip())
                if not target_text:
                    continue

                target = Path(target_text)
                if target.suffix.casefold() != ".exe":
                    continue
                if not target.is_file():
                    continue
                if _is_system_target(target):
                    continue

                name = shortcut_path.stem.strip()
                if not name or _is_excluded(name, target, config):
                    continue

                process_name = target.name.casefold()
                if process_name in PROTECTED_PROCESSES:
                    continue

                arguments = parse_arguments(shortcut.Arguments)
                working_directory = (shortcut.WorkingDirectory or "").strip()
                app = AppInfo(
                    id=make_id(target, arguments),
                    name=name,
                    target=str(target),
                    args=arguments,
                    processes=(target.name,),
                    working_directory=working_directory or str(target.parent),
                    source="start_menu",
                    protected=process_name in never_close,
                )

                key = (normalize_target(target), arguments)
                current = found.get(key)
                if current is None or _prefer(app, current):
                    found[key] = app
            except Exception as error:  # один битый ярлык не должен ломать скан
                LOG.warning("Не удалось прочитать ярлык %s: %s", shortcut_path, error)

    return _collapse_same_names(list(found.values()))


def _manual_apps(config: dict[str, Any], never_close: set[str]) -> list[AppInfo]:
    result: list[AppInfo] = []

    for index, item in enumerate(config.get("manual_apps", [])):
        if not isinstance(item, dict):
            LOG.warning("manual_apps[%s]: ожидался объект", index)
            continue

        name = str(item.get("name", "")).strip()
        target_text = str(item.get("target", "")).strip()
        if not name or not target_text:
            LOG.warning("manual_apps[%s]: нужны поля name и target", index)
            continue

        target = Path(os.path.expandvars(target_text))
        if target.suffix.casefold() != ".exe":
            LOG.warning("manual_apps[%s]: target должен указывать на .exe", index)
            continue

        raw_processes = item.get("processes") or [target.name]
        if not isinstance(raw_processes, list):
            LOG.warning("manual_apps[%s]: processes должен быть списком", index)
            continue

        processes = tuple(str(process).strip() for process in raw_processes if str(process).strip())
        if not processes:
            processes = (target.name,)

        if {process.casefold() for process in processes} & PROTECTED_PROCESSES:
            LOG.warning("manual_apps[%s]: защищённый процесс, запись пропущена", index)
            continue

        raw_args = item.get("args") or []
        if not isinstance(raw_args, list):
            LOG.warning("manual_apps[%s]: args должен быть списком", index)
            continue
        args = tuple(str(argument) for argument in raw_args)

        working_directory = str(item.get("working_directory", "")).strip()
        result.append(
            AppInfo(
                id=make_id(target, args),
                name=name,
                target=str(target),
                args=args,
                processes=processes,
                working_directory=working_directory or str(target.parent),
                source="manual",
                protected=bool(
                    {process.casefold() for process in processes} & never_close
                ),
            )
        )

    return result


def _merge_apps(auto_apps: list[AppInfo], manual_apps: list[AppInfo]) -> list[AppInfo]:
    merged: dict[tuple[str, tuple[str, ...]], AppInfo] = {
        (normalize_target(app.target), app.args): app for app in auto_apps
    }
    for app in manual_apps:
        merged[(normalize_target(app.target), app.args)] = app
    return sorted(merged.values(), key=lambda app: app.name.casefold())


def discover_apps(config: dict[str, Any] | None = None) -> list[AppInfo]:
    """Полный скан: меню Пуск + ручные записи."""

    config = config or load_manual_config()
    never_close = _never_close_names(config)
    manual_apps = _manual_apps(config, never_close)

    if pythoncom is not None:
        pythoncom.CoInitialize()
    try:
        auto_apps = _discover_start_menu(config, never_close)
    finally:
        if pythoncom is not None:
            pythoncom.CoUninitialize()

    return _merge_apps(auto_apps, manual_apps)


def save_cache(apps: list[AppInfo]) -> None:
    payload = {
        "version": CACHE_VERSION,
        "discovered_at": datetime.now(timezone.utc).isoformat(),
        "apps": [asdict(app) for app in apps],
    }
    CACHE_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_cache() -> list[AppInfo] | None:
    if not CACHE_PATH.exists():
        return None

    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        LOG.warning("Не удалось прочитать кэш %s: %s", CACHE_PATH, error)
        return None

    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        return None

    raw_apps = data.get("apps")
    if not isinstance(raw_apps, list):
        return None

    result: list[AppInfo] = []
    for item in raw_apps:
        if not isinstance(item, dict):
            continue
        try:
            processes = tuple(str(value) for value in item.get("processes", []))
            if {process.casefold() for process in processes} & PROTECTED_PROCESSES:
                continue
            result.append(
                AppInfo(
                    id=str(item["id"]),
                    name=str(item["name"]),
                    target=str(item["target"]),
                    args=tuple(str(value) for value in item.get("args", [])),
                    processes=processes,
                    working_directory=str(item.get("working_directory", "")),
                    source=str(item.get("source", "cache")),
                    protected=bool(item.get("protected", False)),
                )
            )
        except (KeyError, TypeError):
            continue
    return result


def load_or_discover(force: bool = False) -> list[AppInfo]:
    """Загрузить кэш или выполнить скан. Ручные записи применяются всегда."""

    config = load_manual_config()
    never_close = _never_close_names(config)

    if not force:
        cached = load_cache()
        if cached is not None:
            return _merge_apps(cached, _manual_apps(config, never_close))

    apps = discover_apps(config)
    save_cache(apps)
    return apps
