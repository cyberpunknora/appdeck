"""Запуск и закрытие приложений, а также защитные проверки."""

from __future__ import annotations
from i18n import tr, trn

import ctypes
import ctypes.wintypes as wintypes
import os
import subprocess
import time
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Callable, Iterable

import psutil

from elevation import ProcessIdentity, close_elevated


# Эти процессы утилита не трогает вообще: не показывает, не запускает,
# не закрывает. Здесь только системные и собственные процессы Python.
PROTECTED_PROCESSES = {
    "system",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "explorer.exe",
    "dwm.exe",
    "python.exe",
    "pythonw.exe",
}

# «Чистые» UWP-приложения (Mail, Калькулятор, Фотографии) живут в окне
# Windows.UI.Core.CoreWindow. WM_CLOSE из другого процесса такое окно не
# закрывает: жизненным циклом управляет оболочка. Ждать его бессмысленно,
# поэтому процессы UWP завершаются принудительно, как «Снять задачу»
# в диспетчере задач. Состояние UWP сохраняется через suspend/resume.
UWP_WINDOW_CLASS = "Windows.UI.Core.CoreWindow"

# Системные компоненты, консоли и административные утилиты. Их видно в
# списке и можно запускать, но закрывать нельзя: это не рабочие приложения
# пользователя, а закрытие консоли может уронить запущенные в ней процессы.
# Это отдельный список — PROTECTED_PROCESSES вообще не показываются.
SYSTEM_PROTECTED_EXECUTABLES = {
    "cmd.exe",
    "powershell.exe",
    "powershell_ise.exe",
    "pwsh.exe",
    "windowsterminal.exe",
    "regedit.exe",
    "taskmgr.exe",
    "mmc.exe",
    "control.exe",
    "msconfig.exe",
    "msinfo32.exe",
    "dfrgui.exe",
    "cleanmgr.exe",
    "mdsched.exe",
    "recoverydrive.exe",
    "odbcad32.exe",
    "iscsicpl.exe",
    "eventvwr.exe",
    "perfmon.exe",
    "resmon.exe",
    "dcomcnfg.exe",
    "quickassist.exe",
    "msra.exe",
    "msdt.exe",
}


@dataclass(frozen=True)
class AppInfo:
    """Одно приложение, которым управляет утилита.

    ``name`` — эффективное имя (пользовательское, если есть);
    ``original_name`` — имя из автопоиска или apps.json; ``custom_name`` —
    пользовательское имя или пустая строка. ``protected`` — базовая защита
    (защищённые утилиты и never_close_processes), ``allow_protected_close`` —
    настройка, разрешающая закрывать такую базовую защиту, ``locked`` —
    пользовательский замок, ``system`` — компонент Windows (System32,
    SysWOW64 или защищённое имя). Расположение в System32 само по себе
    защитой не является: Блокнот можно закрыть, cmd.exe — нельзя без
    явного разрешения в настройках.
    """

    id: str
    name: str
    target: str
    args: tuple[str, ...] = ()
    processes: tuple[str, ...] = ()
    working_directory: str = ""
    source: str = "start_menu"
    protected: bool = False
    allow_protected_close: bool = False
    system: bool = False
    favorite: bool = False
    hidden: bool = False
    locked: bool = False
    run_as_admin: bool = False
    custom_name: str = ""
    original_name: str = ""
    icon_path: str = ""

    def __post_init__(self) -> None:
        if not self.original_name:
            object.__setattr__(self, "original_name", self.name)

    @property
    def system_protected(self) -> bool:
        """Системная защита от закрытия действует (не снята настройкой)."""

        return bool(self.protected and not self.allow_protected_close)

    @property
    def is_protected(self) -> bool:
        """Эффективная защита: системная (если действует) или замок."""

        return bool(self.system_protected or self.locked)

    @cached_property
    def process_names(self) -> frozenset[str]:
        names = {name.casefold() for name in self.processes if name}
        if not names:
            names = {Path(self.target).name.casefold()}
        return frozenset(names)

    @cached_property
    def target_dir(self) -> str:
        """Нормализованная папка exe (для shell: — сам адрес)."""

        target = str(self.target)
        if target.casefold().startswith("shell:"):
            return target.casefold()
        return _norm_dir(os.path.dirname(target))

    @cached_property
    def family_prefix(self) -> str:
        """Префикс имени для поиска родственных процессов."""

        return Path(self.target).stem.casefold()[:FAMILY_PREFIX_LENGTH]


# Сколько первых символов имени exe считаем «фамилией» приложения.
# RiotClientServices -> "riotclie", поэтому RiotClientCrashHandler тоже
# считается частью Riot Client. Для Git Bash ("git-bash") Git CMD
# ("git-cmd") не подходит, хотя exe лежат в одной папке.
FAMILY_PREFIX_LENGTH = 8


def app_family_prefix(app: AppInfo) -> str:
    """Общий префикс имени, по которому узнаём родственные процессы."""

    return app.family_prefix


def app_group_key(app: AppInfo) -> str:
    """Ключ группы: один exe может запускаться с разными аргументами.

    «Riot Client», «League of Legends» и «Teamfight Tactics» — это один
    RiotClientServices.exe с разными параметрами. Для закрытия они должны
    считаться одной группой, иначе выбор игры закрывал бы лаунчер.
    """

    if str(app.target).casefold().startswith("shell:"):
        return str(app.target).casefold()
    return os.path.normcase(os.path.abspath(app.target))


def _directories_related(
    first: str | os.PathLike[str], second: str | os.PathLike[str]
) -> bool:
    """Одна папка или одна вложена в другую."""

    first_dir = os.path.normcase(os.path.abspath(str(first)))
    second_dir = os.path.normcase(os.path.abspath(str(second)))
    if first_dir == second_dir:
        return True
    first_prefix = first_dir.rstrip(os.sep) + os.sep
    second_prefix = second_dir.rstrip(os.sep) + os.sep
    return first_prefix.startswith(second_prefix) or second_prefix.startswith(
        first_prefix
    )


def same_installation(
    target: str | os.PathLike[str], exe: str | os.PathLike[str]
) -> bool:
    """Один и тот же установленный exe, даже если пути не совпадают.

    Discord из ярлыка живёт в ``...\\Discord\\Discord.exe``, а рабочий
    процесс — в ``...\\Discord\\app-1.0.9271\\Discord.exe``. Имя файла
    совпадает, папки вложены — значит, это одно приложение, а не два.
    Соседние программы в общем каталоге (Git Bash и Git CMD) отсеиваются
    проверкой имени файла.
    """

    first = str(target)
    second = str(exe)
    if first.casefold().startswith("shell:") or second.casefold().startswith("shell:"):
        return first.casefold() == second.casefold()

    first_path = Path(first)
    second_path = Path(second)
    if first_path.name.casefold() != second_path.name.casefold():
        return False

    return _directories_related(first_path.parent, second_path.parent)


def same_app_family(
    target: str | os.PathLike[str], exe: str | os.PathLike[str]
) -> bool:
    """Родственный процесс приложения: та же папка и общий префикс имени.

    ``RiotClientCrashHandler.exe`` рядом с ``RiotClientServices.exe`` —
    часть Riot Client, а не отдельное приложение. Правило совпадает с тем,
    по которому утилита ищет процессы при закрытии.
    """

    if str(target).casefold().startswith("shell:"):
        return False

    target_path = Path(str(target))
    exe_path = Path(str(exe))
    if not _directories_related(target_path.parent, exe_path.parent):
        return False

    prefix = target_path.stem.casefold()[:FAMILY_PREFIX_LENGTH]
    return bool(prefix) and exe_path.stem.casefold().startswith(prefix)


def _norm_dir(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _normalized_arg(value: str) -> str:
    text = str(value).strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1].strip()
    return text.casefold()


def _args_cover(expected: Iterable[str], actual: Iterable[str]) -> bool:
    """Все аргументы приложения присутствуют в командной строке процесса."""

    wanted = {_normalized_arg(item) for item in expected if _normalized_arg(item)}
    if not wanted:
        return True
    have = {_normalized_arg(item) for item in actual if _normalized_arg(item)}
    return wanted <= have


@dataclass(frozen=True)
class SnapshotQuery:
    """Что именно нужно узнать о процессах сверх списка имён.

    ``argument_names`` — процессы лаунчеров с несколькими наборами
    аргументов (Riot Client / League / TFT); ``family_prefixes`` и
    ``wanted_dirs`` — родственные процессы в папках приложений. Имена
    процессов собираются всегда: это дешёвая часть снимка.
    """

    argument_names: frozenset[str] = frozenset()
    family_prefixes: tuple[str, ...] = ()
    wanted_dirs: frozenset[str] = frozenset()

    def needs_details(self, name: str) -> bool:
        if name in self.argument_names:
            return True
        return any(name.startswith(prefix) for prefix in self.family_prefixes)


def snapshot_query(apps: Iterable[AppInfo]) -> SnapshotQuery:
    """Собрать запрос деталей снимка по текущему списку приложений."""

    apps_list = list(apps)
    variants: dict[str, set[tuple[str, ...]]] = {}
    for app in apps_list:
        variants.setdefault(app_group_key(app), set()).add(app.args)
    argument_names: set[str] = set()
    prefixes: set[str] = set()
    wanted_dirs: set[str] = set()
    for app in apps_list:
        key = app_group_key(app)
        if app.args and len(variants.get(key, ())) > 1:
            argument_names |= app.process_names
        target = str(app.target)
        if target.casefold().startswith("shell:"):
            continue
        prefix = app_family_prefix(app)
        if prefix:
            prefixes.add(prefix)
        wanted_dirs.add(app.target_dir)
    return SnapshotQuery(
        argument_names=frozenset(argument_names),
        family_prefixes=tuple(sorted(prefixes)),
        wanted_dirs=frozenset(wanted_dirs),
    )


@dataclass(frozen=True)
class ProcessSnapshot:
    """Снимок процессов: имена, каталоги exe и аргументы командной строки.

    Нужен, чтобы за один проход по системе ответить, запущено ли каждое
    приложение, включая вспомогательные процессы с другим именем.
    ``arguments`` хранит аргументы каждого процесса (cmdline[1:]) по имени;
    пустой словарь — старый снимок без аргументов, для него работает
    прежнее сопоставление только по имени и каталогу.
    """

    names: set[str] = field(default_factory=set)
    by_dir: dict[str, tuple[str, ...]] = field(default_factory=dict)
    arguments: dict[str, tuple[tuple[str, ...], ...]] = field(
        default_factory=dict
    )

    def matches(
        self, app: AppInfo, siblings: Iterable[AppInfo] = ()
    ) -> bool:
        wanted = app.process_names
        if wanted & PROTECTED_PROCESSES:
            return False

        # Один exe с разными аргументами — разные режимы (Riot Client,
        # League of Legends, TFT). Если запущен только один режим, остальные
        # не должны выглядеть запущенными: сверяем аргументы процесса.
        if self.arguments and _is_launcher_preset(app, siblings):
            for name in wanted:
                for process_args in self.arguments.get(name, ()):
                    if _args_cover(app.args, process_args):
                        return True
            return False

        if wanted & self.names:
            return True

        dir_siblings = self.by_dir.get(app.target_dir)
        if not dir_siblings:
            return False

        prefix = app.family_prefix
        return any(name.startswith(prefix) for name in dir_siblings)


PLAN_RUNNING = "running"
PLAN_LAUNCH = "launch"
PLAN_CLOSE = "close"


@dataclass(frozen=True)
class PlannedAction:
    """Одна строка живого плана: что произойдёт с приложением.

    ``section`` — ``running`` (уже запущено), ``launch`` (запустится) или
    ``close`` (закроется). Строка хранит только стабильные поля, чтобы GUI
    мог рисовать панель без обращения к бизнес-логике.
    """

    app_id: str
    name: str
    section: str


@dataclass
class OperationResult:
    """Результат пробного или реального прогона."""

    planned_close: list[str] = field(default_factory=list)
    planned_launch: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)
    launched: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    protected_skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dry_run: bool = False
    elevated: bool = False
    graceful_closed: list[str] = field(default_factory=list)
    forced_closed: list[str] = field(default_factory=list)
    awaiting_user: list[str] = field(default_factory=list)
    close_only: bool = False
    plan_rows: list[PlannedAction] = field(default_factory=list)


DEFAULT_GRACEFUL_TIMEOUT = 5.0
TRAY_SETTLE_TIMEOUT = 0.5
ALREADY_RUNNING = "already running"
WM_CLOSE = 0x0010


@dataclass
class CloseOutcome:
    """Итог закрытия одного приложения.

    graceful_closed — приложение закрылось само после WM_CLOSE;
    forced_closed — процессы пришлось завершать принудительно;
    awaiting_user — окно осталось (скорее всего, диалог сохранения).
    """

    matched: int = 0
    errors: list[str] = field(default_factory=list)
    graceful_closed: bool = False
    forced_closed: bool = False
    awaiting_user: bool = False


def _protected_pids() -> set[int]:
    """PID самого приложения нельзя завершать: он всегда защищён."""

    return {os.getpid()}


def _create_time(process: psutil.Process) -> float:
    try:
        return process.create_time()
    except psutil.Error:
        return 0.0


def _process_name(process: psutil.Process, app: AppInfo) -> str:
    """Имя exe для идентификатора: из снимка psutil или из ярлыка."""

    try:
        name = (process.info or {}).get("name") if process.info else None
    except (AttributeError, TypeError):
        name = None
    return str(name) if name else Path(app.target).name


def _identity(process: psutil.Process, app: AppInfo) -> ProcessIdentity:
    return ProcessIdentity(
        pid=process.pid,
        create_time=_create_time(process),
        name=_process_name(process, app),
        app_name=app.name,
    )


def _iter_processes(attrs: list[str]):
    """Перебор процессов, устойчивый к гонкам.

    psutil может бросить NoSuchProcess/AccessDenied прямо из генератора,
    если процесс исчез между листингом и чтением атрибутов. Обычный for
    такие ошибки не ловит — оборачиваем получение каждого элемента.
    """

    iterator = psutil.process_iter(attrs)
    while True:
        try:
            process = next(iterator)
        except StopIteration:
            break
        except (psutil.Error, OSError):
            continue
        yield process


class _PROCESSENTRY32W(ctypes.Structure):
    """Структура Toolhelp для перечисления процессов Windows."""

    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


TH32CS_SNAPPROCESS = 0x00000002


def _toolhelp_processes() -> list[tuple[int, str]] | None:
    """Дешёвый список ``(pid, имя)`` через Win32 Toolhelp; None — не вышло.

    Toolhelp не открывает процессы и не читает их командные строки, поэтому
    первый проход по системе в разы легче ``psutil.process_iter`` с
    атрибутами ``exe``/``cmdline``.
    """

    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        kernel32 = windll.kernel32
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.CreateToolhelp32Snapshot.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        kernel32.Process32FirstW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESSENTRY32W),
        ]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESSENTRY32W),
        ]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snapshot or snapshot == wintypes.HANDLE(-1).value:
            return None
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        result: list[tuple[int, str]] = []
        try:
            ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                result.append(
                    (int(entry.th32ProcessID), str(entry.szExeFile).casefold())
                )
                ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
        return result
    except (OSError, ValueError):
        return None


def _snapshot_with_query(
    entries: list[tuple[int, str]], query: SnapshotQuery
) -> ProcessSnapshot:
    """Снимок по лёгкому списку имён: детали читаются только для нужных."""

    names: set[str] = set()
    by_dir: dict[str, list[str]] = {}
    arguments: dict[str, list[tuple[str, ...]]] = {}
    prefixes = query.family_prefixes
    wanted_dirs = query.wanted_dirs

    for pid, name in entries:
        if not name or name in PROTECTED_PROCESSES:
            continue
        names.add(name)
        if not query.needs_details(name):
            continue
        need_arguments = name in query.argument_names
        need_exe = bool(wanted_dirs) and any(
            name.startswith(prefix) for prefix in prefixes
        )
        if not need_arguments and not need_exe:
            continue
        try:
            process = psutil.Process(pid)
        except (psutil.Error, OSError):
            continue
        if need_exe:
            try:
                exe = str(process.exe() or "").strip()
            except (psutil.Error, OSError):
                exe = ""
            if exe:
                directory = _norm_dir(Path(exe).parent)
                if directory in wanted_dirs:
                    by_dir.setdefault(directory, []).append(name)
        if need_arguments:
            try:
                raw_cmdline = process.cmdline()
            except (psutil.Error, OSError):
                raw_cmdline = []
            process_args = (
                tuple(str(part) for part in raw_cmdline[1:])
                if raw_cmdline
                else ()
            )
            arguments.setdefault(name, []).append(process_args)

    return ProcessSnapshot(
        names=names,
        by_dir={
            directory: tuple(items) for directory, items in by_dir.items()
        },
        arguments={
            name: tuple(items) for name, items in arguments.items()
        },
    )


def running_process_snapshot(
    query: SnapshotQuery | None = None,
) -> ProcessSnapshot:
    """Снимок процессов: имена, каталоги exe и аргументы командной строки.

    Без ``query`` читает все атрибуты каждого процесса (совместимость и
    прямой вызов). С запросом сначала берёт только имена через Toolhelp, а
    ``exe``/``cmdline`` — лишь для лаунчеров с аргументами и проверки по
    папкам приложений. Если Toolhelp недоступен, откатывается на полный
    проход psutil.
    """

    if query is not None:
        entries = _toolhelp_processes()
        if entries is not None:
            return _snapshot_with_query(entries, query)

    names: set[str] = set()
    by_dir: dict[str, list[str]] = {}
    arguments: dict[str, list[tuple[str, ...]]] = {}

    for process in _iter_processes(["pid", "name", "exe", "cmdline"]):
        try:
            name = (process.info.get("name") or "").casefold()
            if not name or name in PROTECTED_PROCESSES:
                continue
            names.add(name)
            exe = process.info.get("exe")
            if exe:
                by_dir.setdefault(_norm_dir(Path(exe).parent), []).append(name)
            raw_cmdline = process.info.get("cmdline")
            process_args = (
                tuple(str(part) for part in raw_cmdline[1:])
                if raw_cmdline
                else ()
            )
            arguments.setdefault(name, []).append(process_args)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    return ProcessSnapshot(
        names=names,
        by_dir={directory: tuple(items) for directory, items in by_dir.items()},
        arguments={
            name: tuple(items) for name, items in arguments.items()
        },
    )


def running_ids_for_snapshot(
    snapshot: ProcessSnapshot,
    apps: Iterable[AppInfo],
    *,
    previous: ProcessSnapshot | None = None,
    previous_running_ids: Iterable[str] = (),
    previous_app_ids: Iterable[str] | None = None,
) -> set[str]:
    """Запущенные id приложений для снимка.

    При наличии предыдущего снимка сравнивает секции ``names``, ``by_dir``
    и ``arguments`` и вызывает ``matches()`` только для приложений, которых
    изменения могут коснуться; остальные сохраняют прежний статус.
    """

    app_list = list(apps)
    valid_ids = {app.id for app in app_list}
    if previous is None:
        return {
            app.id for app in app_list if snapshot.matches(app, app_list)
        }

    known_ids = (
        set(previous_app_ids) if previous_app_ids is not None else None
    )
    changed_names = previous.names ^ snapshot.names
    changed_dirs = {
        directory
        for directory in previous.by_dir.keys() | snapshot.by_dir.keys()
        if previous.by_dir.get(directory) != snapshot.by_dir.get(directory)
    }
    changed_arguments = {
        name
        for name in previous.arguments.keys() | snapshot.arguments.keys()
        if previous.arguments.get(name) != snapshot.arguments.get(name)
    }
    result = set(previous_running_ids) & valid_ids
    for app in app_list:
        affected = known_ids is None or app.id not in known_ids
        if not affected:
            names = app.process_names
            if names & changed_names:
                affected = True
            elif app.target_dir in changed_dirs:
                affected = True
            elif names & changed_arguments:
                affected = True
        if not affected:
            continue
        if snapshot.matches(app, app_list):
            result.add(app.id)
        else:
            result.discard(app.id)
    return result


def running_process_names() -> set[str]:
    """Только имена запущенных процессов (совместимость и быстрые проверки)."""

    return running_process_snapshot().names


@dataclass(frozen=True)
class RunningApplication:
    """Запущенный процесс или открытое окно для импорта в список.

    name — человекочитаемое имя (описание файла, имя без расширения или
    заголовок окна); app_name — имя exe так, как его показывает psutil.
    args — аргументы командной строки: нужны консольным программам, которые
    запускаются скриптом с длинным набором параметров.
    window_title — заголовок окна, если запись найдена через окно.
    """

    name: str
    exe: str
    pid: int
    app_name: str
    args: tuple[str, ...] = ()
    window_title: str = ""


_FILE_DESCRIPTIONS: dict[str, str] = {}


def _file_description(path: str) -> str:
    """Описание файла из ресурсов версии; нет ресурсов — пустая строка."""

    try:
        import win32api
    except ImportError:
        return ""

    try:
        translations = win32api.GetFileVersionInfo(
            path, "\\VarFileInfo\\Translation"
        )
    except Exception:
        return ""

    for language, codepage in translations:
        try:
            value = win32api.GetFileVersionInfo(
                path,
                f"\\StringFileInfo\\{language:04x}{codepage:04x}\\FileDescription",
            )
        except Exception:
            continue
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _display_name(path: str) -> str:
    """Имя для списка: описание файла, иначе имя без расширения."""

    key = os.path.normcase(path)
    cached = _FILE_DESCRIPTIONS.get(key)
    if cached is not None:
        return cached
    name = _file_description(path) or Path(path).stem
    _FILE_DESCRIPTIONS[key] = name
    return name


def display_name(path: str | os.PathLike[str]) -> str:
    """Публичная версия: FileDescription из ресурсов версии или имя файла."""

    return _display_name(str(path))


def _windows_root_dirs() -> tuple[str, ...]:
    roots: list[str] = []
    for variable in ("SystemRoot", "windir"):
        value = os.environ.get(variable)
        if not value:
            continue
        directory = _norm_dir(value)
        if directory not in roots:
            roots.append(directory)
    return tuple(roots)


def _inside_windows(path: str) -> bool:
    directory = _norm_dir(Path(path).parent)
    return any(
        directory == root or directory.startswith(root + os.sep)
        for root in _windows_root_dirs()
    )


def _inside_windows_apps(path: str) -> bool:
    """Пакеты Store живут в WindowsApps и запускаются по AUMID, а не путём."""

    return any(
        part.casefold() == "windowsapps" for part in Path(path).parent.parts
    )


def _is_service_process(process: psutil.Process) -> bool:
    """Служба или её потомок: среди родителей есть services.exe."""

    try:
        for parent in process.parents():
            if str(parent.name()).casefold() == "services.exe":
                return True
    except (psutil.Error, AttributeError, TypeError):
        return False
    return False


def list_running_applications(
    processes: Iterable[psutil.Process] | None = None,
) -> list[RunningApplication]:
    """Приложения из запущенных процессов для диалога импорта.

    Пропускает защищённые процессы, самого агента и его родителей,
    процессы без пути exe и всё, что лежит в папке Windows, кроме
    консольных утилит из ``SYSTEM_PROTECTED_EXECUTABLES`` (их можно
    запускать, но не закрывать). Один exe — одна строка: несколько
    процессов Chrome не дают несколько записей.
    ``processes`` нужен тестам; по умолчанию снимается система.
    """

    protected = _protected_pids()
    found: dict[str, RunningApplication] = {}
    source = processes if processes is not None else _iter_processes(
        ["pid", "name", "exe"]
    )

    for process in source:
        try:
            info = process.info or {}
            pid = int(info.get("pid", process.pid))
            app_name = str(info.get("name") or "").strip()
            exe = str(info.get("exe") or "").strip()
        except (AttributeError, TypeError, ValueError, psutil.Error):
            continue

        if pid in protected or not app_name:
            continue
        if app_name.casefold() in PROTECTED_PROCESSES:
            continue
        if not exe or not os.path.isabs(exe):
            continue
        if Path(exe).suffix.casefold() != ".exe":
            continue
        if _inside_windows_apps(exe):
            continue
        if (
            _inside_windows(exe)
            and app_name.casefold() not in SYSTEM_PROTECTED_EXECUTABLES
        ):
            continue
        if _is_service_process(process):
            continue

        path = os.path.normpath(os.path.abspath(exe))
        key = os.path.normcase(path)
        if key in found:
            continue

        arguments: tuple[str, ...] = ()
        if _is_console_executable(path):
            try:
                command_line = process.cmdline()
            except (psutil.Error, OSError):
                command_line = []
            if command_line:
                arguments = tuple(str(argument) for argument in command_line[1:])

        found[key] = RunningApplication(
            name=_display_name(path),
            exe=path,
            pid=pid,
            app_name=app_name,
            args=arguments,
        )

    return sorted(
        found.values(),
        key=lambda application: (application.name.casefold(), application.exe.casefold()),
    )


CONSOLE_HOSTS = {"conhost.exe", "openconsole.exe"}
CONSOLE_WINDOW_CLASSES = {"consolewindowclass"}
IMAGE_SUBSYSTEM_WINDOWS_CUI = 3
_CONSOLE_EXECUTABLES: dict[str, bool] = {}


def _is_console_executable(path: str | os.PathLike[str]) -> bool:
    """Консольная программа? Читается Subsystem из PE-заголовка.

    Нужно потому, что Windows Terminal хостит консоли: окно принадлежит
    ``WindowsTerminal.exe``, и аргументы командной строки иначе теряются.
    """

    key = os.path.normcase(str(path))
    cached = _CONSOLE_EXECUTABLES.get(key)
    if cached is not None:
        return cached

    result = False
    try:
        with open(path, "rb") as handle:
            header = handle.read(4096)
        if len(header) >= 0x40 and header[:2] == b"MZ":
            pe_offset = int.from_bytes(header[0x3C:0x40], "little")
            optional_offset = pe_offset + 24
            subsystem_offset = optional_offset + 68
            if optional_offset + 70 <= len(header):
                result = (
                    int.from_bytes(
                        header[subsystem_offset : subsystem_offset + 2], "little"
                    )
                    == IMAGE_SUBSYSTEM_WINDOWS_CUI
                )
    except OSError:
        result = False

    _CONSOLE_EXECUTABLES[key] = result
    return result


def _visible_windows() -> list[tuple[int, str, str]]:
    """Видимые top-level окна: (PID владельца, заголовок, класс окна).

    Свёрнутые окна тоже нужны: консольный пресет может быть запущен
    свёрнутым, но приложение при этом работает.
    """

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except (AttributeError, OSError):
        return []

    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [
        wintypes.HWND,
        wintypes.LPWSTR,
        ctypes.c_int,
    ]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [
        wintypes.HWND,
        wintypes.LPWSTR,
        ctypes.c_int,
    ]
    user32.GetClassNameW.restype = ctypes.c_int

    found: list[tuple[int, str, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _lparam: int) -> bool:
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True

            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            title = buffer.value.strip()
            if not title:
                return True

            class_buffer = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, class_buffer, 256)
            window_class = class_buffer.value.strip()

            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append((int(pid.value), title, window_class))
        except Exception:
            return True
        return True

    try:
        user32.EnumWindows(callback, 0)
    except OSError:
        return []
    return found


def has_listed_ancestor(
    pid: int, exe_paths: set[str], own_exe: str = ""
) -> bool:
    """Процесс — потомок приложения из списка.

    ``sing-box.exe`` запускает ``v2rayN.exe``, а ``browse.exe`` — OpenCode.
    Это части уже управляемых приложений, добавлять их отдельными строками
    незачем: при закрытии утилита и так обходит дерево процессов.

    Собственный exe пропускается: у Chrome десятки процессов с одним именем,
    и родитель-``chrome.exe`` не делает дочерний процесс «частью другого
    приложения».
    """

    if not exe_paths:
        return False

    own = os.path.normcase(os.path.normpath(own_exe)) if own_exe else ""

    try:
        parents = psutil.Process(pid).parents()
    except (psutil.Error, OSError, ValueError):
        return False

    for parent in parents:
        try:
            exe = parent.exe()
        except (psutil.Error, OSError):
            continue
        if not exe:
            continue
        normalized = os.path.normcase(os.path.normpath(exe))
        if own and normalized == own:
            continue
        if normalized in exe_paths:
            return True
    return False


def list_window_applications(
    windows: Iterable[tuple[int, str] | tuple[int, str, str]] | None = None,
    *,
    process_factory: Callable[[int], psutil.Process] = psutil.Process,
) -> list[RunningApplication]:
    """Приложения, у которых есть видимое окно.

    Консольные окна пропускаются: за окном консоли может стоять оболочка,
    батник или дочерний процесс, и угадывать, что именно добавить, хрупко.
    Такой процесс добавляется вручную из списка запущенных.
    ``windows`` и ``process_factory`` нужны тестам.
    """

    protected = _protected_pids()
    found: dict[str, RunningApplication] = {}
    source = _visible_windows() if windows is None else windows

    for entry in source:
        if len(entry) >= 3:
            owner_pid, title, window_class = entry[0], entry[1], entry[2]
        else:
            owner_pid, title = entry[0], entry[1]
            window_class = ""

        if str(window_class).casefold() in CONSOLE_WINDOW_CLASSES:
            continue

        try:
            process = process_factory(owner_pid)
        except (psutil.Error, OSError):
            continue

        try:
            pid = int(process.pid)
            app_name = str(process.name() or "").strip()
            exe = str(process.exe() or "").strip()
        except (psutil.Error, OSError, TypeError, ValueError):
            continue

        if pid in protected or not app_name:
            continue
        if app_name.casefold() in PROTECTED_PROCESSES:
            continue
        if app_name.casefold() in CONSOLE_HOSTS:
            continue
        if not exe or not os.path.isabs(exe):
            continue
        if Path(exe).suffix.casefold() != ".exe":
            continue
        if _inside_windows_apps(exe):
            continue
        if (
            _inside_windows(exe)
            and app_name.casefold() not in SYSTEM_PROTECTED_EXECUTABLES
        ):
            continue
        if _is_service_process(process):
            continue

        path = os.path.normpath(os.path.abspath(exe))
        key = os.path.normcase(path)
        if key in found:
            continue

        found[key] = RunningApplication(
            name=_display_name(path),
            exe=path,
            pid=pid,
            app_name=app_name,
            window_title=str(title).strip(),
        )

    return sorted(
        found.values(),
        key=lambda application: (application.name.casefold(), application.exe.casefold()),
    )


def _as_snapshot(
    running: ProcessSnapshot | set[str] | None,
) -> ProcessSnapshot | None:
    if running is None or isinstance(running, ProcessSnapshot):
        return running
    return ProcessSnapshot(names=set(running))


def is_running(
    app: AppInfo, running: ProcessSnapshot | set[str] | None = None
) -> bool:
    if app.process_names & PROTECTED_PROCESSES:
        return False
    snapshot = _as_snapshot(running)
    if snapshot is not None:
        return snapshot.matches(app)
    return bool(_matching_processes(app))


def _matching_processes(app: AppInfo) -> list[psutil.Process]:
    wanted = app.process_names
    if not wanted or wanted & PROTECTED_PROCESSES:
        return []

    target_dir = _norm_dir(Path(app.target).parent)
    prefix = app_family_prefix(app)

    result: list[psutil.Process] = []
    for process in _iter_processes(["pid", "name", "exe"]):
        try:
            name = (process.info.get("name") or "").casefold()
            if not name or name in PROTECTED_PROCESSES:
                continue

            if name in wanted:
                result.append(process)
                continue

            exe = process.info.get("exe")
            if not exe:
                continue
            if _norm_dir(Path(exe).parent) != target_dir:
                continue
            if name.startswith(prefix):
                result.append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return result


def _shell_error_text(code: int) -> str:
    messages = {
        2: tr("app_control.shell_error.file_not_found"),
        3: tr("app_control.shell_error.path_not_found"),
        5: tr("app_control.shell_error.cancelled_uac"),
        26: tr("app_control.shell_error.file_busy"),
        27: tr("app_control.shell_error.incomplete"),
        28: tr("app_control.shell_error.dde_timeout"),
        29: tr("app_control.shell_error.dde_failed"),
        30: tr("app_control.shell_error.dde_busy"),
        31: tr("app_control.shell_error.no_default_app"),
        32: tr("app_control.shell_error.dll_missing"),
        1223: tr("app_control.shell_error.cancelled"),
    }
    return messages.get(
        code, tr("app_control.shell_error.code", code=code)
    )


def _wait_until_running(app: AppInfo, timeout: float = 2.0) -> bool:
    """Подождать появления процесса после запуска через оболочку."""

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_running(app):
            return True
        time.sleep(0.2)
    return is_running(app)


def launch_app(app: AppInfo, allow_running: bool = False) -> tuple[bool, str]:
    """Запустить приложение, если оно ещё не запущено.

    ``allow_running`` нужен режимам лаунчера: Riot Client или Steam уже
    работают, но выбранный режим (конкретная игра) надо передать им
    аргументами. Повторный запуск того же exe без аргументов по-прежнему
    запрещён, чтобы не открывать вторую копию.

    Возвращает (успех, сообщение). Во втором элементе — ошибка при неудаче
    или пояснение при успехе (например, запрос UAC).
    """

    if app.process_names & PROTECTED_PROCESSES:
        return False, tr("app_control.launch.protected")

    if is_running(app) and not allow_running:
        return False, ALREADY_RUNNING

    target_text = str(app.target)
    if target_text.casefold().startswith("shell:"):
        # UWP/Store: запуск через оболочку по AUMID, файла на диске нет.
        try:
            os.startfile(target_text)
        except OSError as error:
            winerror = getattr(error, "winerror", 0) or 0
            return False, _shell_error_text(winerror) if winerror else str(error)
        # Ждём появления процесса, но ошибкой это не считается: оболочка
        # могла запустить приложение позже, статус обновится из снимка.
        _wait_until_running(app, timeout=10.0)
        return True, ""

    target = Path(target_text)
    if not target.exists():
        return False, tr("app_control.launch.file_not_found", target=target)

    working_directory = app.working_directory or str(target.parent)
    command = [str(target), *app.args]

    try:
        subprocess.Popen(
            command,
            cwd=working_directory,
            close_fds=True,
        )
        return True, ""
    except OSError as error:
        winerror = getattr(error, "winerror", None)
        errno = getattr(error, "errno", None)
        if winerror not in (5, 740) and errno != 740:
            return False, str(error)

    # Приложение требует прав администратора (манифест requireAdministrator
    # или highestAvailable). Popen так не умеет — запускаем через ShellExecute,
    # Windows покажет окно UAC.
    try:
        os.startfile(
            str(target),
            "open",
            subprocess.list2cmdline(list(app.args)),
            working_directory,
        )
    except OSError as error:
        return False, _shell_error_text(getattr(error, "winerror", 0) or 0)

    _wait_until_running(app)
    return True, tr("app_control.launch.admin_requested")


def _process_alive(process: psutil.Process) -> bool:
    try:
        return process.is_running()
    except psutil.Error:
        return False


def _wait_until_dead(process: psutil.Process, timeout: float = 1.5) -> bool:
    """Дождаться реального завершения процесса после kill.

    На Windows процесс может ещё числиться живым в psutil, хотя
    TerminateProcess уже выполнен (гонка выхода). Ждём ``wait`` и только
    если он не подтвердил выход — считаем процесс оставшимся.
    """

    if not _process_alive(process):
        return True
    try:
        process.wait(timeout=timeout)
        return True
    except psutil.TimeoutExpired:
        return not _process_alive(process)
    except psutil.Error:
        return not _process_alive(process)


def _window_handles(
    pids: set[int],
    *,
    non_iconic_only: bool = False,
) -> list[tuple[int, int]]:
    """(hwnd, pid) для видимых окон с заголовком, принадлежащих pids.

    Окна без заголовка — служебные: WM_CLOSE им ничего не даст, а трогать
    чужие окна нельзя вообще.

    ``non_iconic_only`` отбрасывает свёрнутые окна: приложение, свернувшееся
    в трей, для пользователя уже не показывает диалог.
    """

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except (AttributeError, OSError):
        return []

    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int

    found: list[tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _lparam: int) -> bool:
        try:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in pids:
                return True
            if not user32.IsWindowVisible(hwnd):
                return True
            if non_iconic_only and user32.IsIconic(hwnd):
                return True
            if user32.GetWindowTextLengthW(hwnd) <= 0:
                return True
            found.append((int(hwnd), int(pid.value)))
        except Exception:
            return True
        return True

    try:
        user32.EnumWindows(callback, 0)
    except OSError:
        return []
    return found


def _visible_window_handles(pids: set[int]) -> list[tuple[int, int]]:
    """Все видимые окна с заголовком: им можно отправить WM_CLOSE."""

    return _window_handles(pids)


def _blocking_window_handles(pids: set[int]) -> list[tuple[int, int]]:
    """Видимые окна, которые ещё требуют внимания пользователя.

    Свёрнутое окно (IsIconic) не считается: приложение могло свернуться
    в трей. Диалог сохранения обычно не свёрнут, поэтому он остаётся.
    """

    return _window_handles(pids, non_iconic_only=True)


def _uwp_window_pids(pids: set[int]) -> set[int]:
    """PID процессов, у которых среди окон есть UWP CoreWindow.

    Внешний WM_CLOSE такие окна не закрывает: UWP подчиняется оболочке.
    Для них мягкое закрытие пропускается, процесс завершается принудительно.
    """

    if not pids:
        return set()

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except (AttributeError, OSError):
        return set()

    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetClassNameW.argtypes = [
        wintypes.HWND,
        wintypes.LPWSTR,
        ctypes.c_int,
    ]
    user32.GetClassNameW.restype = ctypes.c_int

    found: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _lparam: int) -> bool:
        try:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in pids:
                return True
            buffer = ctypes.create_unicode_buffer(64)
            if user32.GetClassNameW(hwnd, buffer, len(buffer)) <= 0:
                return True
            if buffer.value == UWP_WINDOW_CLASS:
                found.add(int(pid.value))
        except Exception:
            return True
        return True

    try:
        user32.EnumWindows(callback, 0)
    except OSError:
        return set()
    return found


def _post_wm_close(handles: Iterable[int]) -> int:
    """Попросить окна закрыться нормально. Возвращает число окон."""

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except (AttributeError, OSError):
        return 0

    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL

    posted = 0
    for handle in handles:
        try:
            if user32.PostMessageW(handle, WM_CLOSE, 0, 0):
                posted += 1
        except OSError:
            continue
    return posted


def _wait_until_gone(processes: list[psutil.Process], timeout: float) -> None:
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        if not any(_process_alive(process) for process in processes):
            return
        time.sleep(0.1)


def _wait_until_closed(
    processes: list[psutil.Process],
    pids: set[int],
    timeout: float,
) -> None:
    """Ждать закрытия окон или процессов после WM_CLOSE.

    Свёрнутые окна не считаются открытыми: приложение могло уйти в трей.
    Если окон не осталось, а процесс жив, даём короткий шанс на штатный
    выход, чтобы не убивать его в момент сохранения.
    """

    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        if not any(_process_alive(process) for process in processes):
            return
        if not _blocking_window_handles(pids):
            remaining = max(0.0, deadline - time.monotonic())
            _wait_until_gone(processes, min(TRAY_SETTLE_TIMEOUT, remaining))
            return
        time.sleep(0.1)


def _force_terminate(
    processes: list[psutil.Process],
    app: AppInfo,
    denied: list[ProcessIdentity] | None,
    record_denied: Callable[[psutil.Process], None],
    errors: list[str],
) -> list[psutil.Process]:
    """Принудительное завершение оставшихся процессов.

    Возвращает процессы, которые остались живы после kill (не считая
    переданных повышенному помощнику через ``denied``).
    """

    denied_here: set[int] = set()
    for process in processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            denied_here.add(process.pid)
            record_denied(process)
            if denied is None:
                errors.append(
                    tr(
                        "app_control.force.no_rights",
                        name=app.name,
                        pid=process.pid,
                    )
                )
        except psutil.Error as error:
            errors.append(f"{app.name}: {error}")

    try:
        _, alive = psutil.wait_procs(processes, timeout=3)
    except psutil.Error:
        # wait_procs может бросить AccessDenied/NoSuchProcess, если процесс
        # завершился или недоступен. Не считаем это фатальной ошибкой:
        # просто проверяем, кто ещё жив, и добиваем.
        alive = [process for process in processes if _process_alive(process)]

    killed: list[psutil.Process] = []
    for process in alive:
        if process.pid in denied_here:
            continue
        try:
            process.kill()
            killed.append(process)
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            record_denied(process)
            if denied is None:
                errors.append(
                    tr(
                        "app_control.force.failed",
                        name=app.name,
                        pid=process.pid,
                    )
                )
        except psutil.Error as error:
            errors.append(f"{app.name}: {error}")

    unresolved: list[psutil.Process] = []
    if killed:
        try:
            _, still_alive = psutil.wait_procs(killed, timeout=2)
        except psutil.Error:
            still_alive = [
                process for process in killed if _process_alive(process)
            ]
        for process in still_alive:
            # TerminateProcess уже принят системой. Некоторые программы
            # (например, CPU-Z с драйвером) ещё какое-то время числятся
            # в таблице процессов, хотя окно закрыто и приложение
            # фактически завершено. Это не ошибка закрытия.
            if not _wait_until_dead(process):
                continue
    return unresolved


def close_app(
    app: AppInfo,
    denied: list[ProcessIdentity] | None = None,
    graceful: bool = True,
    graceful_timeout: float = DEFAULT_GRACEFUL_TIMEOUT,
    force_after_timeout: bool = False,
    close_tray_apps: bool = True,
    allow_locked: bool = False,
) -> CloseOutcome:
    """Закрыть все процессы приложения, включая дочерние.

    Сначала видимым окнам отправляется WM_CLOSE — приложение успевает
    сохранить состояние. Если окно осталось, это, скорее всего, диалог
    сохранения: по умолчанию процесс не убиваем, а помечаем awaiting_user.
    Окна UWP (``UWP_WINDOW_CLASS``) пропускаются: внешний WM_CLOSE их
    не закрывает, поэтому такие процессы завершаются принудительно.
    Если окно исчезло или свернулось (приложение ушло в трей), процесс
    принудительно завершается при ``close_tray_apps=True``.
    Процессы без окон и оставшиеся хвосты завершаются принудительно.
    Процессы, на которые не хватило прав, добавляются в ``denied`` — их
    потом одним заходом закроет повышенный помощник.
    ``allow_locked`` (только для профилей) снимает пользовательский замок,
    но не системную защиту. ``allow_protected_close`` в ``AppInfo`` —
    явное разрешение настройки закрывать системные утилиты и
    never_close_processes; собственный PID и ``PROTECTED_PROCESSES``
    не снимаются никогда.
    """

    outcome = CloseOutcome()

    if app.process_names & PROTECTED_PROCESSES:
        outcome.errors.append(
            tr("app_control.close.protected_list", name=app.name)
        )
        return outcome

    if (
        app.system_protected
        or (app.locked and not allow_locked)
        or (
            not app.allow_protected_close
            and app.process_names & SYSTEM_PROTECTED_EXECUTABLES
        )
    ):
        outcome.errors.append(
            tr("app_control.close.protected", name=app.name)
        )
        return outcome

    processes = _matching_processes(app)
    if not processes:
        return outcome

    targets: dict[int, psutil.Process] = {}
    denied_pids: set[int] = set()

    def record_denied(process: psutil.Process) -> None:
        if denied is None or process.pid in denied_pids:
            return
        denied_pids.add(process.pid)
        denied.append(_identity(process, app))

    for process in processes:
        try:
            for child in process.children(recursive=True):
                targets[child.pid] = child
            targets[process.pid] = process
        except psutil.NoSuchProcess:
            continue
        except psutil.Error as error:
            outcome.errors.append(f"{app.name}: {error}")

    # Защита применяется только к завершению: определять запущенные процессы
    # нужно честно, даже если консоль-хост оказался нашим предком.
    protected = _protected_pids()
    targets = {
        pid: process
        for pid, process in targets.items()
        if pid not in protected
    }

    ordered = sorted(targets.values(), key=_create_time, reverse=True)
    outcome.matched = len(targets)
    if not ordered:
        return outcome

    windows: list[tuple[int, int]] = []
    if graceful:
        visible = _visible_window_handles(
            {process.pid for process in ordered}
        )
        # UWP-окна не реагируют на WM_CLOSE: их процесс завершается ниже.
        uwp_pids = _uwp_window_pids({pid for _handle, pid in visible})
        windows = [
            (handle, pid)
            for handle, pid in visible
            if pid not in uwp_pids
        ]

    if windows:
        posted = _post_wm_close([handle for handle, _pid in windows])
        if posted == 0:
            windows = []

    if windows:
        windowed_pids = {pid for _handle, pid in windows}
        windowed = [process for process in ordered if process.pid in windowed_pids]
        _wait_until_closed(windowed, windowed_pids, graceful_timeout)
        alive_windowed = [process for process in windowed if _process_alive(process)]

        if alive_windowed:
            hidden_to_tray = close_tray_apps and not _blocking_window_handles(
                {process.pid for process in alive_windowed}
            )
            if hidden_to_tray:
                # Окно спряталось или свернулось в трей — приложение надо закрыть.
                outcome.forced_closed = True
            elif not force_after_timeout:
                outcome.awaiting_user = True
                return outcome
            else:
                outcome.forced_closed = True
        else:
            outcome.graceful_closed = True
    else:
        outcome.forced_closed = True

    remaining = [process for process in ordered if _process_alive(process)]
    if remaining:
        errors_before = len(outcome.errors)
        leftover = _force_terminate(
            remaining, app, denied, record_denied, outcome.errors
        )
        if leftover:
            outcome.forced_closed = False
            outcome.graceful_closed = False
            if len(outcome.errors) == errors_before:
                pids = ", ".join(str(process.pid) for process in leftover)
                outcome.errors.append(
                    tr(
                        "app_control.close.remaining",
                        name=app.name,
                        pids=pids,
                    )
                )

    return outcome


def _process_tree_pids(app: AppInfo) -> set[int]:
    """PID всех процессов приложения и его потомков."""

    pids: set[int] = set()
    for process in _matching_processes(app):
        try:
            pids.add(process.pid)
            pids.update(child.pid for child in process.children(recursive=True))
        except psutil.Error:
            continue
    return pids


def _running_dependent(
    close_target: AppInfo,
    running: Iterable[AppInfo],
) -> AppInfo | None:
    """Приложение из ``running``, которое работает внутри ``close_target``.

    Так ловим зависимости лаунчеров: нельзя закрывать Steam, если через него
    запущена выбранная игра; нельзя закрывать Riot Client, если от него
    зависит работающая League of Legends. Правило не привязано к конкретным
    программам — проверяется только родство процессов.
    """

    tree = _process_tree_pids(close_target)
    if not tree:
        return None

    for app in running:
        for process in _matching_processes(app):
            try:
                if any(parent.pid in tree for parent in process.parents()):
                    return app
            except psutil.Error:
                continue
    return None


def _is_launcher_preset(app: AppInfo, apps: Iterable[AppInfo]) -> bool:
    """True, если exe запускается в нескольких режимах (наборы аргументов).

    Это признак лаунчера: Riot Client/League/TFT — один exe с разными
    аргументами. Такой режим можно передать уже работающему лаунчеру.
    """

    if not app.args:
        return False
    key = app_group_key(app)
    variants = {other.args for other in apps if app_group_key(other) == key}
    return len(variants) > 1


def plan_actions(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    running: ProcessSnapshot | set[str] | None = None,
) -> tuple[list[AppInfo], list[AppInfo], list[AppInfo], list[AppInfo]]:
    """Вернуть четыре списка: закрыть, запустить, уже запущено и защищено.

    ПУСК теперь только запускает выбранное: ``to_close`` и
    ``protected_skipped`` всегда пусты. Списки сохранены в сигнатуре для
    совместимости с прежними вызовами и историей результата. Закрытие
    невыбранных живёт только в режиме СТОП (``plan_close_actions``).
    """

    selected = set(selected_ids)
    snapshot = _as_snapshot(running)
    if snapshot is None:
        snapshot = running_process_snapshot()

    groups: dict[str, list[AppInfo]] = {}
    for app in apps:
        groups.setdefault(app_group_key(app), []).append(app)

    to_launch: list[AppInfo] = []
    skipped: list[AppInfo] = []

    for group in groups.values():
        chosen = [app for app in group if app.id in selected]
        if not chosen:
            continue

        if not any(snapshot.matches(app, group) for app in group):
            # Запускаем только один вариант: самый конкретный (с аргументами).
            # При равенстве остаётся первый по порядку списка.
            to_launch.append(max(chosen, key=lambda app: len(app.args)))
            continue

        # Группа уже работает. Если это лаунчер с несколькими режимами
        # (Riot: клиент, League, TFT), выбранный режим нужно передать
        # работающему лаунчеру — он сам откроет игру.
        variants = {app.args for app in group}
        if len(variants) > 1:
            presets = [app for app in chosen if app.args]
            if presets:
                to_launch.append(max(presets, key=lambda app: len(app.args)))
                continue

        skipped.extend(chosen)

    return [], to_launch, skipped, []


def _close_allowed(app: AppInfo, *, ignore_lock: bool = False) -> bool:
    """Можно ли закрывать приложение: действующая защита запрещает это.

    ``ignore_lock`` снимает только пользовательский замок (для профилей):
    системная защита остаётся в силе, если не разрешена настройкой.
    """

    names = app.process_names
    if names & PROTECTED_PROCESSES:
        return False
    if app.system_protected:
        return False
    if app.locked and not ignore_lock:
        return False
    if not app.allow_protected_close and names & SYSTEM_PROTECTED_EXECUTABLES:
        return False
    return True


@dataclass
class PlanOverview:
    """План ПУСКА для живой панели.

    ПУСК только запускает выбранные приложения, поэтому ``to_close``
    всегда пуст. ``to_launch`` / ``skipped`` — что запустится и что уже
    работает. ``empty_selection`` — подсказка GUI: ничего не отмечено.
    """

    to_close: list[AppInfo] = field(default_factory=list)
    to_launch: list[AppInfo] = field(default_factory=list)
    skipped: list[AppInfo] = field(default_factory=list)
    protected_skipped: list[AppInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    rows: list[PlannedAction] = field(default_factory=list)
    empty_selection: bool = False
    missing: list[str] = field(default_factory=list)


@dataclass
class StopOverview:
    """План режима СТОП для живой панели.

    ``to_close`` — выбранные запущенные незащищённые приложения, которые
    действительно закроются (с учётом зависимости лаунчеров).
    """

    to_close: list[AppInfo] = field(default_factory=list)
    not_running: list[AppInfo] = field(default_factory=list)
    protected_skipped: list[AppInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class PlanPreview:
    """Оба сценария для панели проверки: ПУСК и СТОП."""

    start: PlanOverview = field(default_factory=PlanOverview)
    stop: StopOverview = field(default_factory=StopOverview)


def plan_rows(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    running: ProcessSnapshot | set[str] | None = None,
) -> PlanOverview:
    """Собрать живой план ПУСКА без выполнения.

    ПУСК запускает только выбранные приложения: секция «Закроется» для
    него всегда пуста. ``plan_actions`` — общий источник истины с реальным
    прогоном; защищённые и невыбранные приложения не трогаются.
    """

    selected = set(selected_ids)
    apps_list = list(apps)
    to_close, to_launch, skipped, protected_skipped = plan_actions(
        selected, apps_list, running=running
    )

    rows = [
        PlannedAction(app.id, app.name, PLAN_CLOSE) for app in to_close
    ]
    rows.extend(
        PlannedAction(app.id, app.name, PLAN_LAUNCH) for app in to_launch
    )
    rows.extend(
        PlannedAction(app.id, app.name, PLAN_RUNNING) for app in skipped
    )

    return PlanOverview(
        to_close=to_close,
        to_launch=to_launch,
        skipped=skipped,
        protected_skipped=protected_skipped,
        notes=[],
        rows=rows,
        empty_selection=not selected and bool(apps_list),
    )


def plan_close_actions(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    running: ProcessSnapshot | set[str] | None = None,
    *,
    ignore_lock: bool = False,
) -> tuple[list[AppInfo], list[AppInfo], list[AppInfo]]:
    """План режима СТОП: закрыть, не запущено и защищено.

    Закрываются только выбранные запущенные приложения. Невыбранные не
    трогаются, ничего не запускается. Группа (один exe с разными
    аргументами) закрывается один раз: процессы у вариантов общие.
    ``ignore_lock`` снимает пользовательский замок (для профилей).
    """

    selected = set(selected_ids)
    snapshot = _as_snapshot(running)
    if snapshot is None:
        snapshot = running_process_snapshot()

    groups: dict[str, list[AppInfo]] = {}
    for app in apps:
        groups.setdefault(app_group_key(app), []).append(app)

    to_close: list[AppInfo] = []
    not_running: list[AppInfo] = []
    protected_skipped: list[AppInfo] = []

    for group in groups.values():
        chosen = [app for app in group if app.id in selected]
        if not chosen:
            continue
        if not any(snapshot.matches(app, group) for app in group):
            not_running.extend(chosen)
            continue

        closable = [
            app for app in chosen if _close_allowed(app, ignore_lock=ignore_lock)
        ]
        if not closable:
            protected_skipped.extend(chosen)
            continue
        to_close.append(closable[0])

    return to_close, not_running, protected_skipped


def plan_stop_rows(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    running: ProcessSnapshot | set[str] | None = None,
    *,
    ignore_lock: bool = False,
) -> StopOverview:
    """Собрать план СТОПа без выполнения.

    Закрываются только выбранные запущенные незащищённые приложения.
    Лаунчер, от которого зависит оставленное открытым приложение, не
    показывается закрытым — ровно как в ``apply_close_actions``.
    ``ignore_lock`` снимает пользовательский замок (для профилей).
    """

    apps_list = list(apps)
    snapshot = _as_snapshot(running)
    if snapshot is None:
        snapshot = running_process_snapshot()

    to_close, not_running, protected_skipped = plan_close_actions(
        selected_ids,
        apps_list,
        running=snapshot,
        ignore_lock=ignore_lock,
    )

    closing_ids = {app.id for app in to_close}
    closing_groups = {app_group_key(app) for app in to_close}
    stay_open = [
        app
        for app in apps_list
        if app.id not in closing_ids
        and app_group_key(app) not in closing_groups
        and snapshot.matches(app, apps_list)
    ]

    notes: list[str] = []
    # Если открытых невыбранных приложений нет, зависимого лаунчера быть
    # не может: не тратим проход psutil на каждую цель СТОПа.
    if stay_open:
        for app in list(to_close):
            dependent = _running_dependent(app, stay_open)
            if dependent is not None:
                to_close.remove(app)
                notes.append(
                    tr(
                        "app_control.stop.dependency",
                        name=app.name,
                        dependent=dependent.name,
                    )
                )

    return StopOverview(
        to_close=to_close,
        not_running=not_running,
        protected_skipped=protected_skipped,
        notes=notes,
    )


def plan_profile_actions(
    app_ids: Iterable[str],
    close_ids: Iterable[str],
    close_mode: str,
    apps: Iterable[AppInfo],
    running: ProcessSnapshot | set[str] | None = None,
) -> PlanOverview:
    """Собрать план запуска профиля: что откроется и что закроется.

    ``close_mode``: ``none`` — ничего не закрывать; ``selected`` —
    закрыть перечисленные в ``close_ids``; ``all_others`` — все запущенные
    управляемые, кроме ``app_ids``; ``all_except`` — все запущенные
    управляемые, кроме ``app_ids`` и исключений ``close_ids``.
    Приложения из запуска не закрываются. Профиль игнорирует
    пользовательский замок (``locked``), но уважает действующую системную
    защиту (кроме явно разрешённой настройкой ``allow_protected_close``).
    Скрытые участвуют, если режим или список профиля их закрывает.
    Неизвестный режим трактуется как ``none``.
    """

    apps_list = list(apps)
    snapshot = _as_snapshot(running)
    if snapshot is None:
        snapshot = running_process_snapshot()

    known = {app.id for app in apps_list}
    launch_raw = list(dict.fromkeys(str(item) for item in app_ids))
    close_raw = list(dict.fromkeys(str(item) for item in close_ids))
    missing = [
        item
        for item in dict.fromkeys([*launch_raw, *close_raw])
        if item not in known
    ]
    launch_set = {item for item in launch_raw if item in known}
    close_set = {
        item for item in close_raw if item in known and item not in launch_set
    }

    _, to_launch, skipped, _ = plan_actions(
        launch_set, apps_list, running=snapshot
    )

    candidates: set[str] = set()
    if close_mode == "selected":
        candidates = set(close_set)
    elif close_mode == "all_others":
        candidates = {
            app.id
            for app in apps_list
            if app.id not in launch_set and snapshot.matches(app, apps_list)
        }
    elif close_mode == "all_except":
        excluded = launch_set | close_set
        candidates = {
            app.id
            for app in apps_list
            if app.id not in excluded and snapshot.matches(app, apps_list)
        }

    stop_overview = plan_stop_rows(
        candidates, apps_list, running=snapshot, ignore_lock=True
    )
    to_close = stop_overview.to_close

    rows = [
        PlannedAction(app.id, app.name, PLAN_CLOSE) for app in to_close
    ]
    rows.extend(
        PlannedAction(app.id, app.name, PLAN_LAUNCH) for app in to_launch
    )
    rows.extend(
        PlannedAction(app.id, app.name, PLAN_RUNNING) for app in skipped
    )

    return PlanOverview(
        to_close=to_close,
        to_launch=to_launch,
        skipped=skipped,
        protected_skipped=stop_overview.protected_skipped,
        notes=list(stop_overview.notes),
        rows=rows,
        missing=missing,
    )


def _close_denied(
    denied: list[ProcessIdentity], result: OperationResult
) -> None:
    """Один заход повышенного помощника после обычного закрытия."""

    try:
        elevation = close_elevated(denied)
    except Exception as error:  # помощник не должен срывать остальной прогон
        result.errors.append(
            tr("app_control.admin_close.failed", error=str(error))
        )
        return

    result.elevated = True
    names_by_pid = {identity.pid: identity.app_name for identity in denied}
    elevated_closed: list[str] = []

    for pid in elevation.closed:
        name = names_by_pid.get(pid, "")
        if not name or name in elevated_closed:
            continue
        elevated_closed.append(name)
        if name not in result.closed:
            result.closed.append(name)
        result.notes.append(
            tr("app_control.admin_close.success", name=name)
        )

    for failure in elevation.failed:
        result.errors.append(failure.message)
    result.errors.extend(elevation.errors)


def _close_apps(
    to_close: Iterable[AppInfo],
    result: OperationResult,
    denied_list: list[ProcessIdentity],
    *,
    graceful: bool,
    graceful_timeout: float,
    force_after_timeout: bool,
    close_tray_apps: bool,
    allow_locked: bool = False,
) -> None:
    """Общий цикл закрытия для ПУСК и СТОП: одна ошибка не срывает прогон."""

    for app in to_close:
        try:
            outcome = close_app(
                app,
                denied=denied_list,
                graceful=graceful,
                graceful_timeout=graceful_timeout,
                force_after_timeout=force_after_timeout,
                close_tray_apps=close_tray_apps,
                allow_locked=allow_locked,
            )
        except Exception as error:  # одна ошибка не должна срывать весь прогон
            result.errors.append(f"{app.name}: {error}")
            continue
        result.errors.extend(outcome.errors)
        if not outcome.matched:
            continue
        if outcome.awaiting_user:
            result.awaiting_user.append(app.name)
            continue
        if not outcome.graceful_closed and not outcome.forced_closed:
            # Процессы не подтвердили завершение: ошибки уже в result.errors,
            # закрытым приложение не считаем.
            continue
        result.closed.append(app.name)
        if outcome.forced_closed and not outcome.graceful_closed:
            result.forced_closed.append(app.name)
        else:
            result.graceful_closed.append(app.name)


def apply_actions(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    dry_run: bool = False,
    running: ProcessSnapshot | set[str] | None = None,
    denied: list[ProcessIdentity] | None = None,
    graceful: bool = True,
    graceful_timeout: float = DEFAULT_GRACEFUL_TIMEOUT,
    force_after_timeout: bool = False,
    close_tray_apps: bool = True,
) -> OperationResult:
    """ПУСК: запустить выбранные приложения, ничего не закрывая.

    Невыбранные приложения остаются открытыми. Аргументы закрытия
    сохранены в сигнатуре для совместимости с прежними вызовами, но
    закрывать теперь нечего; закрытие живёт в ``apply_close_actions``.
    """

    apps_list = list(apps)
    overview = plan_rows(selected_ids, apps_list, running=running)
    to_close = overview.to_close
    to_launch = overview.to_launch

    result = OperationResult(
        planned_close=[app.name for app in to_close],
        planned_launch=[app.name for app in to_launch],
        skipped=[app.name for app in overview.skipped],
        protected_skipped=[app.name for app in overview.protected_skipped],
        dry_run=dry_run,
        plan_rows=list(overview.rows),
    )
    # Лаунчер, внутри которого работает выбранное приложение, не закрывается:
    # иначе игра закроется вместе с ним. Это не ошибка, а объяснимая ситуация.
    result.notes.extend(overview.notes)

    if dry_run:
        return result

    denied_list = denied if denied is not None else []

    _close_apps(
        to_close,
        result,
        denied_list,
        graceful=graceful,
        graceful_timeout=graceful_timeout,
        force_after_timeout=force_after_timeout,
        close_tray_apps=close_tray_apps,
    )

    if denied_list:
        _close_denied(denied_list, result)

    _launch_apps(to_launch, apps_list, result)

    return result


def _launch_apps(
    to_launch: Iterable[AppInfo],
    apps_list: list[AppInfo],
    result: OperationResult,
) -> None:
    """Общий цикл запуска: одна ошибка не срывает остальной прогон."""

    for app in to_launch:
        try:
            ok, detail = launch_app(
                app,
                allow_running=_is_launcher_preset(app, apps_list),
            )
        except Exception as error:
            result.errors.append(f"{app.name}: {error}")
            continue
        if ok:
            result.launched.append(app.name)
            if detail:
                result.notes.append(f"{app.name}: {detail}")
        elif detail == ALREADY_RUNNING:
            # Гонка: приложение стартовало между планированием и запуском.
            # Это не ошибка и не повод показывать предупреждение.
            result.skipped.append(app.name)
        else:
            result.errors.append(f"{app.name}: {detail}")


def apply_profile_actions(
    app_ids: Iterable[str],
    close_ids: Iterable[str],
    close_mode: str,
    apps: Iterable[AppInfo],
    dry_run: bool = False,
    running: ProcessSnapshot | set[str] | None = None,
    denied: list[ProcessIdentity] | None = None,
    graceful: bool = True,
    graceful_timeout: float = DEFAULT_GRACEFUL_TIMEOUT,
    force_after_timeout: bool = False,
    close_tray_apps: bool = True,
) -> OperationResult:
    """Сценарий профиля: закрыть лишнее и запустить выбранное.

    Порядок как в ПУСК: сначала закрытие, затем запуск. Защита процессов
    и проверка зависимостей лаунчеров те же, что у обычных СТАРТ/СТОП.
    """

    apps_list = list(apps)
    overview = plan_profile_actions(
        app_ids, close_ids, close_mode, apps_list, running=running
    )
    to_close = overview.to_close
    to_launch = overview.to_launch

    result = OperationResult(
        planned_close=[app.name for app in to_close],
        planned_launch=[app.name for app in to_launch],
        skipped=[app.name for app in overview.skipped],
        protected_skipped=[app.name for app in overview.protected_skipped],
        dry_run=dry_run,
        plan_rows=list(overview.rows),
    )
    if overview.missing:
        result.notes.append(
            tr(
                "app_control.profile.missing",
                names=", ".join(overview.missing),
            )
        )
    result.notes.extend(overview.notes)

    if dry_run:
        return result

    denied_list = denied if denied is not None else []

    _close_apps(
        to_close,
        result,
        denied_list,
        graceful=graceful,
        graceful_timeout=graceful_timeout,
        force_after_timeout=force_after_timeout,
        close_tray_apps=close_tray_apps,
        allow_locked=True,
    )

    if denied_list:
        _close_denied(denied_list, result)

    _launch_apps(to_launch, apps_list, result)

    return result


def apply_close_actions(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    dry_run: bool = False,
    running: ProcessSnapshot | set[str] | None = None,
    denied: list[ProcessIdentity] | None = None,
    graceful: bool = True,
    graceful_timeout: float = DEFAULT_GRACEFUL_TIMEOUT,
    force_after_timeout: bool = False,
    close_tray_apps: bool = True,
) -> OperationResult:
    """Режим СТОП: закрыть только выбранные запущенные приложения.

    Ничего не запускается и невыбранные приложения не закрываются.
    Лаунчер не закрывается, если от него зависит работающее приложение,
    которое остаётся открытым: иначе игра закрылась бы без запроса.
    Процессы от администратора собираются в один запрос UAC.
    """

    apps_list = list(apps)
    snapshot = _as_snapshot(running)
    if snapshot is None:
        snapshot = running_process_snapshot()

    overview = plan_stop_rows(selected_ids, apps_list, running=snapshot)
    to_close = overview.to_close

    result = OperationResult(
        planned_close=[app.name for app in to_close],
        skipped=[app.name for app in overview.not_running],
        protected_skipped=[app.name for app in overview.protected_skipped],
        dry_run=dry_run,
        close_only=True,
    )
    result.notes.extend(overview.notes)

    if dry_run:
        return result

    denied_list = denied if denied is not None else []

    _close_apps(
        to_close,
        result,
        denied_list,
        graceful=graceful,
        graceful_timeout=graceful_timeout,
        force_after_timeout=force_after_timeout,
        close_tray_apps=close_tray_apps,
    )

    if denied_list:
        _close_denied(denied_list, result)

    return result
