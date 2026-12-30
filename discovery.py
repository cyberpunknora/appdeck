"""Поиск приложений: меню Пуск, рабочий стол и UWP/Store."""

from __future__ import annotations
from i18n import tr, trn

import fnmatch
import hashlib
import json
import logging
import os
import re
import shlex
import subprocess
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:  # не Windows — реестр просто пропускается
    winreg = None

import paths
from app_control import (
    PROTECTED_PROCESSES,
    SYSTEM_PROTECTED_EXECUTABLES,
    AppInfo,
    display_name,
)

try:
    import pythoncom
    import win32com.client
except ImportError:  # pywin32 ещё не установлен
    pythoncom = None
    win32com = None


BASE_DIR = Path(__file__).resolve().parent
APPS_CONFIG_PATH = paths.DATA_DIR / "apps.json"
CACHE_PATH = paths.DATA_DIR / "apps_cache.json"
CACHE_VERSION = 14

# Группы источников автопоиска (ключи должны совпадать со
# storage.SCAN_SOURCE_KEYS). Ручные записи из apps.json загружаются всегда.
SCAN_SOURCE_KEYS = ("shortcuts", "registry", "uwp", "portable")

LOG = logging.getLogger(__name__)


# Системные пакеты и названия, которые показываем, но не закрываем.
# Набор exe-файлов живёт в app_control.SYSTEM_PROTECTED_EXECUTABLES:
# он нужен и перечислению окон, а не только автопоиску.
SYSTEM_PROTECTED_AUMIDS = (
    "windows.immersivecontrolpanel_",  # Параметры
    "microsoft.sechealthui_",          # Безопасность Windows
    "microsoftwindows.client.cbs_",    # Начало работы, Архивация
    "microsoftwindows.client.coreai_", # Click to Do
)

SYSTEM_PROTECTED_NAMES = {
    "settings",
    "параметры",
    "windows security",
    "безопасность windows",
    "windows tools",
    "control panel",
    "панель управления",
    "run",
    "выполнить",
}

SHELL_APPS_FOLDER = "shell:AppsFolder\\"

APP_PATHS_REGISTRY_PATH = r"Software\Microsoft\Windows\CurrentVersion\App Paths"
UNINSTALL_REGISTRY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"

# Реестр полон служебных записей: установщики, ярлыки на компоненты Windows
# и внутренние процессы пакетов. Это не приложения пользователя.
REGISTRY_NOISE_TARGETS = (
    r"*\WindowsApps\*",
    r"*\Windows\Installer\*",
    r"*\Package Cache\*",
    r"*\Internet Explorer\*",
    r"*\Windows Mail\*",
    r"*\microsoft shared\ink\*",
)

INSTALLER_NAME_PATTERNS = (
    "unins*",
    "uninst*",
    "uninstall*",
    "setup*",
    "install*",
    "update*",
    "arpproduct*",
    "msiexec.exe",
)

UNINSTALL_NOISE_RELEASE_TYPES = {
    "update",
    "hotfix",
    "security update",
}


class DiscoveryError(RuntimeError):
    """Ошибка поиска приложений."""


def _is_shell_target(target: str | os.PathLike[str]) -> bool:
    return str(target).casefold().startswith("shell:")


def normalize_target(target: str | os.PathLike[str]) -> str:
    if _is_shell_target(target):
        # shell:AppsFolder\<AUMID> — не путь на диске: abspath испортил бы id.
        return str(target).casefold()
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
        raise DiscoveryError(
            tr("common.file.read_failed", path=str(path), error=str(error))
        ) from error

    if not isinstance(data, dict):
        raise DiscoveryError(tr("common.file.read_not_object", path=str(path)))
    return data


def load_manual_config(path: Path | None = None) -> dict[str, Any]:
    """Ручные записи и шаблоны исключений; путь берётся из модуля.

    ``APPS_CONFIG_PATH`` читается при вызове, поэтому запуск ``--fresh``
    может временно перенаправить его в изолированную папку.
    """

    config_path = APPS_CONFIG_PATH if path is None else Path(path)
    data = _load_json(
        config_path,
        {
            "manual_apps": [],
            "never_close_processes": [],
            "exclude_name_patterns": [],
            "exclude_target_patterns": [],
            "exclude_aumid_patterns": [],
        },
    )
    data.setdefault("manual_apps", [])
    data.setdefault("never_close_processes", [])
    data.setdefault("exclude_name_patterns", [])
    data.setdefault("exclude_target_patterns", [])
    data.setdefault("exclude_aumid_patterns", [])
    return data


def _never_close_names(config: dict[str, Any]) -> set[str]:
    """Процессы из apps.json, которые показываем, но по умолчанию не закрываем."""

    return {
        str(value).strip().casefold()
        for value in config.get("never_close_processes", [])
        if str(value).strip()
    }


def is_system_protected(
    name: str, target: str | os.PathLike[str], processes: tuple[str, ...] = ()
) -> bool:
    """Системный компонент: показываем и запускаем, но не закрываем."""

    names = {process.casefold() for process in processes if process}
    if names & SYSTEM_PROTECTED_EXECUTABLES:
        return True
    if name.strip().casefold() in SYSTEM_PROTECTED_NAMES:
        return True
    target_folded = str(target).casefold()
    return any(prefix in target_folded for prefix in SYSTEM_PROTECTED_AUMIDS)


_is_system_protected = is_system_protected


def _system_directories() -> tuple[str, ...]:
    """Папки системных компонентов: System32 и SysWOW64."""

    root = os.environ.get("SystemRoot", r"C:\Windows").strip() or r"C:\Windows"
    directories: list[str] = []
    for name in ("System32", "SysWOW64"):
        directory = os.path.normcase(os.path.normpath(os.path.join(root, name)))
        if directory not in directories:
            directories.append(directory)
    return tuple(directories)


def is_system_target(target: str | os.PathLike[str]) -> bool:
    """Приложение лежит в System32 или SysWOW64."""

    if _is_shell_target(target):
        return False
    directory = os.path.normcase(os.path.normpath(str(Path(str(target)).parent)))
    return any(
        directory == system
        or directory.startswith(system + os.sep)
        for system in _system_directories()
    )


def is_system_component(
    name: str,
    target: str | os.PathLike[str],
    processes: tuple[str, ...] = (),
) -> bool:
    """Системный ли компонент: путь System32/SysWOW64 или защищённое имя."""

    return is_system_target(target) or is_system_protected(
        name, target, processes
    )


def _application_protection(
    name: str,
    target: str | os.PathLike[str],
    processes: tuple[str, ...],
    never_close: set[str],
) -> tuple[bool, bool]:
    """(protected, system) для результата поиска.

    ``system`` — компонент Windows (System32/SysWOW64 или защищённое имя),
    ``protected`` — его нельзя закрывать. Это разные вещи: Блокнот лежит в
    System32, но закрывается; cmd.exe защищён всегда.
    """

    inherent = is_system_protected(name, target, processes)
    system = is_system_target(target) or inherent
    protected = inherent or any(
        process.casefold() in never_close for process in processes if process
    )
    return protected, system


def _is_excluded(
    name: str, target: str | os.PathLike[str], config: dict[str, Any]
) -> bool:
    name_folded = name.casefold()
    target_folded = str(target).casefold()

    for pattern in config.get("exclude_name_patterns", []):
        if fnmatch.fnmatch(name_folded, str(pattern).casefold()):
            return True

    for pattern in config.get("exclude_target_patterns", []):
        if fnmatch.fnmatch(target_folded, str(pattern).casefold()):
            return True

    for pattern in config.get("exclude_aumid_patterns", []):
        if fnmatch.fnmatch(target_folded, str(pattern).casefold()):
            return True

    return False


def _shortcut_directories() -> list[tuple[Path, str]]:
    """Папки с ярлыками и источник: Пуск, панель задач или рабочий стол."""

    program_data = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
    app_data = Path(os.environ.get("APPDATA", ""))
    user_profile = Path(os.environ.get("USERPROFILE", str(Path.home())))
    public = Path(os.environ.get("PUBLIC", r"C:\Users\Public"))

    candidates: list[tuple[Path, str]] = [
        (
            program_data / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            "start_menu",
        ),
        (
            app_data / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            "start_menu",
        ),
        (
            app_data
            / "Microsoft"
            / "Internet Explorer"
            / "Quick Launch"
            / "User Pinned"
            / "TaskBar",
            "taskbar",
        ),
        (public / "Desktop", "desktop"),
        (user_profile / "Desktop", "desktop"),
    ]
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        base = os.environ.get(variable)
        if base:
            candidates.append((Path(base) / "Desktop", "desktop"))

    result: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for path, source in candidates:
        try:
            if not path.is_dir():
                continue
            key = str(path.resolve()).casefold()
        except OSError:
            continue
        if key in seen:
            continue
        seen.add(key)
        result.append((path, source))
    return result


SOURCE_PRIORITY = {
    "manual": 0,
    "taskbar": 1,
    "start_menu": 2,
    "desktop": 3,
    "registry_app_paths": 4,
    "registry_uninstall": 5,
    "portable": 6,
}


def _prefer(candidate: AppInfo, current: AppInfo) -> bool:
    """Из двух ярлыков на один exe выбрать более подходящий."""

    if len(candidate.args) != len(current.args):
        return len(candidate.args) < len(current.args)

    candidate_rank = SOURCE_PRIORITY.get(candidate.source, 99)
    current_rank = SOURCE_PRIORITY.get(current.source, 99)
    if candidate_rank != current_rank:
        return candidate_rank < current_rank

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


def _shortcut_icon_path(location: Any) -> str:
    """Путь к файлу иконки из IconLocation ярлыка (без индекса ``.ico,0``)."""

    text = os.path.expandvars(str(location or "").strip())
    if not text:
        return ""
    path_text = text
    comma = text.rfind(",")
    if comma != -1 and text[comma + 1 :].strip().isdigit():
        path_text = text[:comma]
    path_text = path_text.strip().strip('"')
    if not path_text:
        return ""
    try:
        path = Path(path_text)
        return str(path) if path.is_file() else ""
    except (OSError, ValueError):
        return ""


def _discover_shortcuts(
    config: dict[str, Any], never_close: set[str]
) -> list[AppInfo]:
    if pythoncom is None or win32com is None:
        raise DiscoveryError(
            tr("discovery.error.pywin32")
        )

    shell = win32com.client.Dispatch("WScript.Shell")
    found: dict[tuple[str, tuple[str, ...]], AppInfo] = {}

    for directory, source in _shortcut_directories():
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

                name = shortcut_path.stem.strip()
                if not name or _is_excluded(name, target, config):
                    continue

                process_name = target.name.casefold()
                if process_name in PROTECTED_PROCESSES:
                    continue

                arguments = parse_arguments(shortcut.Arguments)
                working_directory = (shortcut.WorkingDirectory or "").strip()
                protected, system = _application_protection(
                    name, target, (target.name,), never_close
                )
                app = AppInfo(
                    id=make_id(target, arguments),
                    name=name,
                    target=str(target),
                    args=arguments,
                    processes=(target.name,),
                    working_directory=working_directory or str(target.parent),
                    source=source,
                    protected=protected,
                    system=system,
                    icon_path=_shortcut_icon_path(shortcut.IconLocation),
                )

                key = (normalize_target(target), arguments)
                current = found.get(key)
                if current is None or _prefer(app, current):
                    found[key] = app
            except Exception as error:  # один битый ярлык не должен ломать скан
                LOG.warning(
                    "%s",
                    tr(
                        "discovery.log.shortcut_failed",
                        path=str(shortcut_path),
                        error=str(error),
                    ),
                )

    return _collapse_same_names(list(found.values()))


def _apps_folder_items() -> list[tuple[str, str]]:
    """Элементы shell:AppsFolder: (имя, AUMID или путь)."""

    if win32com is None:
        return []

    try:
        shell = win32com.client.Dispatch("Shell.Application")
        folder = shell.NameSpace("shell:AppsFolder")
        items = list(folder.Items())
    except Exception as error:  # COM может быть недоступен в урезанной среде
        LOG.warning(
            "%s",
            tr("discovery.log.apps_folder_failed", error=str(error)),
        )
        return []

    result: list[tuple[str, str]] = []
    for item in items:
        try:
            aumid = str(item.Path or "").strip()
            if aumid:
                result.append((str(item.Name).strip(), aumid))
        except Exception:
            continue
    return result


def _installed_packages() -> dict[str, str]:
    """PackageFamilyName -> InstallLocation для установленных пакетов."""

    command = [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "Get-AppxPackage | Select-Object PackageFamilyName,InstallLocation "
        "| ConvertTo-Json -Compress",
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as error:
        LOG.warning(
            "%s", tr("discovery.log.packages_failed", error=str(error))
        )
        return {}

    if completed.returncode != 0 or not completed.stdout.strip():
        LOG.warning(
            "%s",
            tr("discovery.log.packages_code", code=completed.returncode),
        )
        return {}

    try:
        data = json.loads(completed.stdout.lstrip("\ufeff"))
    except json.JSONDecodeError as error:
        LOG.warning(
            "%s", tr("discovery.log.packages_parse", error=str(error))
        )
        return {}

    if isinstance(data, dict):
        data = [data]

    result: dict[str, str] = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        family = str(item.get("PackageFamilyName") or "").strip()
        location = str(item.get("InstallLocation") or "").strip()
        if family and location:
            result[family] = location
    return result


_APPLICATION_TAG = re.compile(r"<Application\b[^>]*>", re.IGNORECASE)


def _xml_attribute(tag: str, name: str) -> str:
    match = re.search(rf'\b{re.escape(name)}="([^"]*)"', tag, re.IGNORECASE)
    return match.group(1).strip() if match else ""


def _manifest_executables(location: str | os.PathLike[str]) -> dict[str, str]:
    """Id приложения -> имя exe из AppxManifest.xml пакета."""

    path = Path(location) / "AppxManifest.xml"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}

    result: dict[str, str] = {}
    for match in _APPLICATION_TAG.finditer(text):
        tag = match.group(0)
        app_id = _xml_attribute(tag, "Id")
        executable = _xml_attribute(tag, "Executable")
        if app_id and executable:
            result[app_id] = Path(executable).name
    return result


def _discover_uwp_apps(
    config: dict[str, Any], reserved_processes: set[str]
) -> list[AppInfo]:
    """UWP/Store-приложения из меню Пуск (у них нет .lnk)."""

    items = _apps_folder_items()
    if not items:
        return []

    packages = _installed_packages()
    if not packages:
        return []

    manifest_cache: dict[str, dict[str, str]] = {}
    seen_names: set[str] = set()
    found: list[AppInfo] = []

    for name, aumid in items:
        if "!" not in aumid:
            continue

        family, app_id = aumid.split("!", 1)
        location = packages.get(family)
        if not location:
            continue

        executables = manifest_cache.get(location)
        if executables is None:
            executables = _manifest_executables(location)
            manifest_cache[location] = executables

        process = executables.get(app_id)
        if not process:
            continue

        process_folded = process.casefold()
        if process_folded in PROTECTED_PROCESSES:
            continue
        if process_folded in reserved_processes:
            continue
        if not name or _is_excluded(name, aumid, config):
            continue
        if name.casefold() in seen_names:
            continue

        target = f"{SHELL_APPS_FOLDER}{aumid}"
        seen_names.add(name.casefold())
        protected, system = _application_protection(
            name, target, (process,), set()
        )
        found.append(
            AppInfo(
                id=make_id(target),
                name=name,
                target=target,
                processes=(process,),
                working_directory="",
                source="uwp",
                protected=protected,
                system=system,
            )
        )

    return found


def _registry_roots() -> list[tuple[Any, str]]:
    if winreg is None:
        return []
    return [
        (winreg.HKEY_LOCAL_MACHINE, "HKLM"),
        (winreg.HKEY_CURRENT_USER, "HKCU"),
    ]


def _registry_paths(path: str) -> tuple[str, ...]:
    """64-битная ветка и Wow6432Node для 32-битных программ."""

    return (path, path.replace("Software", r"Software\Wow6432Node", 1))


def _registry_subkeys(root: Any, path: str) -> list[tuple[str, dict[str, Any]]]:
    """Подключи реестра и их значения. Только чтение."""

    if winreg is None:
        return []

    try:
        key = winreg.OpenKey(root, path)
    except OSError:
        return []

    result: list[tuple[str, dict[str, Any]]] = []
    index = 0
    try:
        while True:
            try:
                subkey_name = winreg.EnumKey(key, index)
            except OSError:
                break
            index += 1

            try:
                subkey = winreg.OpenKey(key, subkey_name)
            except OSError:
                continue

            values: dict[str, Any] = {}
            try:
                value_index = 0
                while True:
                    try:
                        name, value, _kind = winreg.EnumValue(subkey, value_index)
                    except OSError:
                        break
                    values[name] = value
                    value_index += 1
            finally:
                winreg.CloseKey(subkey)

            result.append((subkey_name, values))
    finally:
        winreg.CloseKey(key)

    return result


def _app_path_entries() -> list[tuple[str, str]]:
    """Пары (имя ключа, путь к exe) из App Paths."""

    result: list[tuple[str, str]] = []
    seen: set[str] = set()

    for root, _label in _registry_roots():
        for path in _registry_paths(APP_PATHS_REGISTRY_PATH):
            for name, values in _registry_subkeys(root, path):
                target = str(values.get("", "") or values.get("Path", "")).strip()
                target = os.path.expandvars(target).strip().strip('"')
                if not target:
                    continue
                key = target.casefold()
                if key in seen:
                    continue
                seen.add(key)
                result.append((name, target))

    return result


def _uninstall_entries() -> list[dict[str, Any]]:
    """Значения записей из веток Uninstall."""

    result: list[dict[str, Any]] = []
    for root, _label in _registry_roots():
        for path in _registry_paths(UNINSTALL_REGISTRY_PATH):
            for _name, values in _registry_subkeys(root, path):
                result.append(values)
    return result


def _clean_executable_path(value: Any) -> Path | None:
    text = os.path.expandvars(str(value or "").strip().strip('"'))
    if not text:
        return None
    path = Path(text)
    if path.suffix.casefold() != ".exe":
        return None
    return path


def _exe_from_display_icon(value: Any) -> Path | None:
    """Путь exe из DisplayIcon: убирает кавычки, индекс иконки и переменные."""

    text = str(value or "").strip()
    if not text:
        return None

    if text.startswith('"'):
        end = text.find('"', 1)
        text = text[1:end] if end != -1 else text[1:]
    else:
        text = text.split(",", 1)[0]

    return _clean_executable_path(text)


def _is_installer_executable(path: Path) -> bool:
    name = path.name.casefold()
    return any(
        fnmatch.fnmatch(name, pattern.casefold())
        for pattern in INSTALLER_NAME_PATTERNS
    )


def _is_noise_registry_target(path: Path) -> bool:
    """Служебные папки Windows и установщики — не приложения."""

    folded = str(path).casefold()
    if any(
        fnmatch.fnmatch(folded, pattern.casefold())
        for pattern in REGISTRY_NOISE_TARGETS
    ):
        return True

    system_root = os.environ.get("SystemRoot", r"C:\Windows").strip() or r"C:\Windows"
    try:
        path.resolve().relative_to(Path(system_root).resolve())
        return True
    except (OSError, ValueError):
        return False


def _is_uninstall_noise(entry: dict[str, Any]) -> bool:
    if str(entry.get("SystemComponent", "0")).strip() == "1":
        return True
    if str(entry.get("ParentKeyName", "")).strip():
        return True
    release_type = str(entry.get("ReleaseType", "")).strip().casefold()
    return release_type in UNINSTALL_NOISE_RELEASE_TYPES


def _registry_app(
    name: str,
    exe: Path,
    source: str,
    config: dict[str, Any],
    never_close: set[str],
) -> AppInfo | None:
    name = name.strip()
    if not name or _is_noise_registry_target(exe) or _is_installer_executable(exe):
        return None

    process = exe.name
    process_folded = process.casefold()
    if process_folded in PROTECTED_PROCESSES:
        return None
    if _is_excluded(name, exe, config):
        return None

    protected, system = _application_protection(
        name, exe, (process,), never_close
    )
    return AppInfo(
        id=make_id(exe),
        name=name,
        target=str(exe),
        processes=(process,),
        working_directory=str(exe.parent),
        source=source,
        protected=protected,
        system=system,
    )


def _uninstall_entry_to_app(
    entry: dict[str, Any],
    config: dict[str, Any],
    never_close: set[str],
) -> AppInfo | None:
    if _is_uninstall_noise(entry):
        return None

    name = str(entry.get("DisplayName", "")).strip()
    if not name:
        return None

    exe = _exe_from_display_icon(entry.get("DisplayIcon", ""))
    if exe is None or not exe.is_file():
        return None

    return _registry_app(name, exe, "registry_uninstall", config, never_close)


def _registry_entry_reserved(
    app: AppInfo,
    reserved_processes: set[str],
    reserved_names: set[str],
) -> bool:
    """Запись реестра не должна дублировать уже найденное приложение."""

    if app.name.casefold() in reserved_names:
        return True
    return any(
        process.casefold() in reserved_processes for process in app.process_names
    )


def _discover_app_paths(
    config: dict[str, Any],
    never_close: set[str],
    reserved_processes: set[str] | None = None,
    reserved_names: set[str] | None = None,
) -> list[AppInfo]:
    reserved_processes = reserved_processes if reserved_processes is not None else set()
    reserved_names = reserved_names if reserved_names is not None else set()
    found: dict[str, AppInfo] = {}

    for key_name, target_text in _app_path_entries():
        exe = _clean_executable_path(target_text)
        if exe is None or not exe.is_file():
            continue

        name = key_name.strip()
        if name.casefold().endswith(".exe"):
            name = name[:-4].strip()

        app = _registry_app(name, exe, "registry_app_paths", config, never_close)
        if app is None or _registry_entry_reserved(
            app, reserved_processes, reserved_names
        ):
            continue

        key = normalize_target(app.target)
        if key in found:
            continue
        found[key] = app
        reserved_processes.update(
            process.casefold() for process in app.process_names
        )
        reserved_names.add(app.name.casefold())

    return list(found.values())


def _discover_uninstall(
    config: dict[str, Any],
    never_close: set[str],
    reserved_processes: set[str] | None = None,
    reserved_names: set[str] | None = None,
) -> list[AppInfo]:
    reserved_processes = reserved_processes if reserved_processes is not None else set()
    reserved_names = reserved_names if reserved_names is not None else set()
    found: dict[str, AppInfo] = {}

    for entry in _uninstall_entries():
        app = _uninstall_entry_to_app(entry, config, never_close)
        if app is None or _registry_entry_reserved(
            app, reserved_processes, reserved_names
        ):
            continue

        key = normalize_target(app.target)
        if key in found:
            continue
        found[key] = app
        reserved_processes.update(
            process.casefold() for process in app.process_names
        )
        reserved_names.add(app.name.casefold())

    return list(found.values())


PORTABLE_SKIP_DIRECTORIES = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "users",
    "recovery",
    "perflogs",
    "config.msi",
    "documents and settings",
    "msocache",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
    "target",
    "bin",
    "obj",
    "temp",
    "cache",
    "logs",
}

# Папки с такими именами не дают полезного названия приложению.
GENERIC_FOLDER_NAMES = {
    "app",
    "apps",
    "application",
    "bin",
    "build",
    "dist",
    "game",
    "games",
    "program",
    "programs",
    "release",
    "retail",
    "win32",
    "win64",
    "x64",
    "x86",
}


def _fixed_drive_roots() -> list[Path]:
    """Корни локальных дисков. Сетевые и съёмные не сканируем."""

    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        mask = int(kernel32.GetLogicalDrives())
    except Exception:
        return []

    roots: list[Path] = []
    for index in range(26):
        if not mask & (1 << index):
            continue
        root = f"{chr(ord('A') + index)}:\\"
        try:
            if int(kernel32.GetDriveTypeW(root)) != 3:  # DRIVE_FIXED
                continue
        except Exception:
            continue
        roots.append(Path(root))
    return roots


def _portable_candidate_directories(root: Path) -> list[Path]:
    """Папки первого и второго уровня, где может лежать установленная игра."""

    result: list[Path] = []
    try:
        first_level = sorted(root.iterdir())
    except OSError:
        return result

    for first in first_level:
        if not first.is_dir():
            continue
        if first.name.casefold() in PORTABLE_SKIP_DIRECTORIES:
            continue
        result.append(first)
        try:
            second_level = sorted(first.iterdir())
        except OSError:
            continue
        for second in second_level:
            if not second.is_dir():
                continue
            if second.name.casefold() in PORTABLE_SKIP_DIRECTORIES:
                continue
            result.append(second)
    return result


def _has_uninstaller(folder: Path) -> bool:
    """В папке есть Inno Setup-подобный деинсталлятор: это установка."""

    try:
        files = list(folder.iterdir())
    except OSError:
        return False
    return any(
        path.is_file()
        and path.suffix.casefold() == ".exe"
        and path.name.casefold().startswith("unins")
        for path in files
    )


def _portable_executables(folder: Path) -> list[Path]:
    try:
        files = list(folder.iterdir())
    except OSError:
        return []
    result: list[Path] = []
    for path in files:
        if path.suffix.casefold() != ".exe" or not path.is_file():
            continue
        if _is_installer_executable(path):
            continue
        if "crash" in path.name.casefold():
            continue
        if path.name.casefold() in PROTECTED_PROCESSES:
            continue
        result.append(path)
    return result


def _portable_exe_score(folder: Path, exe: Path) -> tuple[int, int]:
    """Насколько имя exe похоже на имя папки; при равенстве — размер."""

    folder_key = re.sub(r"[^0-9a-z]+", "", folder.name.casefold())
    exe_key = re.sub(r"[^0-9a-z]+", "", exe.stem.casefold())
    try:
        size = exe.stat().st_size
    except OSError:
        size = 0
    if not folder_key or not exe_key:
        return (0, size)
    if exe_key == folder_key:
        return (3, size)
    if folder_key.startswith(exe_key) or exe_key.startswith(folder_key):
        return (2, size)
    common = os.path.commonprefix([folder_key, exe_key])
    if len(common) >= 3:
        return (1, size)
    return (0, size)


def _discover_portable(
    config: dict[str, Any],
    never_close: set[str],
    roots: list[Path] | None = None,
) -> list[AppInfo]:
    """Приложения в папках диска без ярлыка и записи реестра.

    Ищем папки с деинсталлятором: так находятся игры и программы, которые
    установили в произвольный каталог (например, ``D:\\GTA San Andreas``),
    но не создали ярлык. Из exe выбирается самый похожий по имени на папку,
    иначе — самый крупный; служебные и установочные exe отбрасываются.
    """

    found: dict[str, AppInfo] = {}
    for root in roots if roots is not None else _fixed_drive_roots():
        for folder in _portable_candidate_directories(root):
            if not _has_uninstaller(folder):
                continue
            executables = [
                exe
                for exe in _portable_executables(folder)
                if not _is_excluded(exe.stem, exe, config)
            ]
            if not executables:
                continue
            exe = max(
                executables, key=lambda item: _portable_exe_score(folder, item)
            )
            process = exe.name.casefold()
            if process in PROTECTED_PROCESSES:
                continue

            name = display_name(exe)
            if name.casefold() == exe.stem.casefold():
                folder_name = folder.name.strip()
                if folder_name.casefold() not in GENERIC_FOLDER_NAMES:
                    name = folder_name
            if not name:
                continue

            protected, system = _application_protection(
                name, exe, (exe.name,), never_close
            )
            app = AppInfo(
                id=make_id(exe),
                name=name,
                target=str(exe),
                processes=(exe.name,),
                working_directory=str(folder),
                source="portable",
                protected=protected,
                system=system,
            )
            found.setdefault(normalize_target(app.target), app)
    return list(found.values())


def _manual_apps(config: dict[str, Any], never_close: set[str]) -> list[AppInfo]:
    result: list[AppInfo] = []

    for index, item in enumerate(config.get("manual_apps", [])):
        if not isinstance(item, dict):
            LOG.warning(
                "%s", tr("discovery.log.manual_no_object", index=index)
            )
            continue

        name = str(item.get("name", "")).strip()
        target_text = str(item.get("target", "")).strip()
        if not name or not target_text:
            LOG.warning(
                "%s", tr("discovery.log.manual_required", index=index)
            )
            continue

        target = Path(os.path.expandvars(target_text))
        if target.suffix.casefold() != ".exe":
            LOG.warning(
                "%s", tr("discovery.log.manual_exe", index=index)
            )
            continue

        raw_processes = item.get("processes") or [target.name]
        if not isinstance(raw_processes, list):
            LOG.warning(
                "%s", tr("discovery.log.manual_processes", index=index)
            )
            continue

        processes = tuple(str(process).strip() for process in raw_processes if str(process).strip())
        if not processes:
            processes = (target.name,)

        if {process.casefold() for process in processes} & PROTECTED_PROCESSES:
            LOG.warning(
                "%s", tr("discovery.log.manual_protected", index=index)
            )
            continue

        raw_args = item.get("args") or []
        if not isinstance(raw_args, list):
            LOG.warning(
                "%s", tr("discovery.log.manual_args", index=index)
            )
            continue
        args = tuple(str(argument) for argument in raw_args)

        working_directory = str(item.get("working_directory", "")).strip()
        protected, system = _application_protection(
            name, target, processes, never_close
        )
        result.append(
            AppInfo(
                id=make_id(target, args),
                name=name,
                target=str(target),
                args=args,
                processes=processes,
                working_directory=working_directory or str(target.parent),
                source="manual",
                protected=protected,
                system=system,
            )
        )

    return result


def _manual_shadows_auto(manual: AppInfo, auto: AppInfo) -> bool:
    """Ручная запись повторяет автопоиск и не добавляет ничего нового.

    UWP-приложение может запускаться тем же exe, что и ручная запись по
    обычному пути: Notepad из Store и notepad.exe в System32 — одно
    приложение. Если набор процессов совпадает, ручная копия лишняя и
    должна уступить автонайденной: иначе в списке появляются два «Notepad»,
    один из которых удаляется как ручной.

    Ручная запись с дополнительными процессами (Riot Client и его crash
    handler) по-прежнему важнее автопоиска: она расширяет набор процессов.
    """

    if manual.args or auto.args:
        return False
    if not str(auto.target).casefold().startswith("shell:"):
        return False
    manual_processes = {name.casefold() for name in manual.processes if name}
    auto_processes = {name.casefold() for name in auto.processes if name}
    if not manual_processes or manual_processes != auto_processes:
        return False
    return normalize_target(manual.target) != normalize_target(auto.target)


def _merge_apps(auto_apps: list[AppInfo], manual_apps: list[AppInfo]) -> list[AppInfo]:
    merged: dict[tuple[str, tuple[str, ...]], AppInfo] = {}
    for app in auto_apps:
        key = (normalize_target(app.target), app.args)
        current = merged.get(key)
        if current is None or _prefer(app, current):
            merged[key] = app
    # Ручные записи выигрывают у автопоиска, кроме случая, когда они лишь
    # повторяют уже найденное приложение (см. _manual_shadows_auto).
    for app in manual_apps:
        if any(_manual_shadows_auto(app, current) for current in merged.values()):
            continue
        merged[(normalize_target(app.target), app.args)] = app
    return sorted(merged.values(), key=lambda app: app.name.casefold())


def normalize_scan_sources(sources: Any) -> set[str]:
    """Включённые группы источников; неизвестные ключи отбрасываются."""

    if sources is None:
        return set(SCAN_SOURCE_KEYS)
    if isinstance(sources, Mapping):
        return {
            key for key in SCAN_SOURCE_KEYS if bool(sources.get(key, False))
        }
    if isinstance(sources, str):
        sources = (sources,)
    try:
        items = list(sources)
    except TypeError:
        return set(SCAN_SOURCE_KEYS)
    return {str(item) for item in items if str(item) in SCAN_SOURCE_KEYS}


def discover_apps(
    config: dict[str, Any] | None = None,
    sources: Any = None,
) -> list[AppInfo]:
    """Скан выбранных групп источников и ручных записей.

    ``sources=None`` — все группы (ярлыки, реестр, UWP, портативные).
    Ручные записи из ``apps.json`` загружаются всегда.
    """

    config = config or load_manual_config()
    never_close = _never_close_names(config)
    manual_apps = _manual_apps(config, never_close)
    enabled = normalize_scan_sources(sources)

    auto_apps: list[AppInfo] = []
    if pythoncom is not None:
        pythoncom.CoInitialize()
    try:
        if "shortcuts" in enabled:
            auto_apps.extend(_discover_shortcuts(config, never_close))
        # Ручные записи не должны скрывать UWP-версию того же приложения:
        # иначе добавленный вручную notepad.exe навсегда вытесняет Store-
        # приложение Notepad из автопоиска. Дубликат затем отбросит
        # _merge_apps(), а UWP-строка останется.
        reserved_processes = {
            process.casefold()
            for app in auto_apps
            for process in app.process_names
        }
        reserved_names = {app.name.casefold() for app in [*manual_apps, *auto_apps]}

        if "uwp" in enabled:
            uwp_apps = _discover_uwp_apps(config, reserved_processes)
            auto_apps.extend(uwp_apps)
            for app in uwp_apps:
                reserved_processes.update(
                    process.casefold() for process in app.process_names
                )
                reserved_names.add(app.name.casefold())

        if "portable" in enabled:
            portable_apps = _discover_portable(config, never_close)
            auto_apps.extend(portable_apps)
            for app in portable_apps:
                reserved_processes.update(
                    process.casefold() for process in app.process_names
                )
                reserved_names.add(app.name.casefold())

        if "registry" in enabled:
            for discover in (_discover_app_paths, _discover_uninstall):
                found = discover(
                    config, never_close, reserved_processes, reserved_names
                )
                auto_apps.extend(found)
                for app in found:
                    reserved_processes.update(
                        process.casefold() for process in app.process_names
                    )
                    reserved_names.add(app.name.casefold())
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
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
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
        LOG.warning(
            "%s",
            tr(
                "discovery.log.cache_read_failed",
                path=str(CACHE_PATH),
                error=str(error),
            ),
        )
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
                    system=bool(item.get("system", False)),
                    original_name=str(item.get("original_name", "")),
                    icon_path=str(item.get("icon_path", "")),
                )
            )
        except (KeyError, TypeError):
            continue
    return result


def cache_refreshed_at() -> datetime | None:
    """Время последнего скана из apps_cache.json (UTC) или None.

    Подпись «обновлено N назад» должна показывать возраст именно кэша:
    при старте приложения скан не выполняется, и `now` был бы ложью.
    """

    if not CACHE_PATH.exists():
        return None

    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        LOG.warning(
            "%s",
            tr(
                "discovery.log.cache_read_failed",
                path=str(CACHE_PATH),
                error=str(error),
            ),
        )
        return None

    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        return None

    raw = data.get("discovered_at")
    if not isinstance(raw, str):
        return None
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def has_cache() -> bool:
    """Есть ли файл кэша автопоиска (без проверки его содержимого)."""

    return CACHE_PATH.exists()


def load_or_discover(
    force: bool = False,
    sources: Any = None,
) -> list[AppInfo]:
    """Загрузить кэш или выполнить скан. Ручные записи применяются всегда.

    ``sources`` используется только при реальном скане (``force`` или нет
    кэша): кэш уже содержит результат предыдущего скана.
    """

    config = load_manual_config()
    never_close = _never_close_names(config)

    if not force:
        cached = load_cache()
        if cached is not None:
            return _merge_apps(cached, _manual_apps(config, never_close))

    apps = discover_apps(config, sources)
    save_cache(apps)
    return apps
