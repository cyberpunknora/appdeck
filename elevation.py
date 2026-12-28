"""Закрытие процессов от администратора через один запрос UAC.

Обычный GUI не запускается с правами администратора: иначе Chrome, игры
и автообновления унаследовали бы повышенный токен. Когда закрыть процесс
не хватает прав, контроллер один раз запускает этот же файл с аргументом
``--elevated-close`` через ShellExecuteW("runas"). Помощник живёт несколько
секунд: читает идентификаторы процессов, завершает только совпавшие и пишет
результат обратно. Никаких имён приложений, путей и команд он не принимает —
только PID, время создания и имя процесса.
"""

from __future__ import annotations
from i18n import tr, trn

import ctypes
import ctypes.wintypes as wintypes
import json
import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import psutil

from storage import write_json_atomic

BASE_DIR = Path(__file__).resolve().parent
TEMP_DIR_NAME = "apps-opener"

RESULT_TIMEOUT = 20.0
CREATE_TIME_TOLERANCE = 0.01
KILL_WAIT_TIMEOUT = 3.0
POLL_INTERVAL = 0.1
STALE_AFTER_SECONDS = 3600
SW_HIDE = 0

# ShellExecuteW возвращает HINSTANCE: значения <= 32 — ошибки.
SHELL_EXECUTE_MIN_SUCCESS = 32
ERROR_ACCESS_DENIED = 5
ERROR_CANCELLED = 1223

TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProcessIdentity:
    """Процесс, который нельзя перепутать после переиспользования PID."""

    pid: int
    create_time: float
    name: str
    app_name: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "create_time": self.create_time,
            "name": self.name,
            "app_name": self.app_name,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ProcessIdentity | None":
        if not isinstance(data, dict):
            return None
        try:
            pid = int(data["pid"])
            create_time = float(data["create_time"])
            name = str(data["name"]).strip()
        except (KeyError, TypeError, ValueError):
            return None
        if pid <= 0 or not name:
            return None
        return cls(
            pid=pid,
            create_time=create_time,
            name=name,
            app_name=str(data.get("app_name", "")).strip(),
        )

    @property
    def label(self) -> str:
        return self.app_name or self.name or tr(
            "elevation.process.label", pid=self.pid
        )


@dataclass(frozen=True)
class FailedProcess:
    pid: int
    error: str
    app_name: str = ""

    @property
    def message(self) -> str:
        label = self.app_name or tr("elevation.process.label", pid=self.pid)
        return f"{label}: {self.error}"


@dataclass
class ElevationResult:
    closed: list[int] = field(default_factory=list)
    failed: list[FailedProcess] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    timed_out: bool = False


def is_elevated() -> bool:
    """Запущен ли текущий процесс с повышенными правами."""

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)
        ):
            return False
        try:
            elevation = wintypes.DWORD(0)
            returned = wintypes.DWORD(0)
            if not advapi32.GetTokenInformation(
                token,
                TOKEN_ELEVATION,
                ctypes.byref(elevation),
                ctypes.sizeof(elevation),
                ctypes.byref(returned),
            ):
                return False
            return bool(elevation.value)
        finally:
            kernel32.CloseHandle(token)
    except (AttributeError, OSError, ValueError):
        return False


def helper_directory() -> Path:
    """Папка для обмена файлами с повышенным помощником."""

    base = os.environ.get("TEMP") or os.environ.get("TMP")
    root = Path(base) if base else BASE_DIR
    return root / TEMP_DIR_NAME


def build_request(identities: Sequence[ProcessIdentity]) -> dict[str, Any]:
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "processes": [identity.as_dict() for identity in identities],
    }


def read_request(path: Path) -> list[ProcessIdentity]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(tr("elevation.error.no_object"))
    raw_processes = data.get("processes")
    if not isinstance(raw_processes, list):
        raise ValueError(tr("elevation.error.no_processes"))

    result: list[ProcessIdentity] = []
    for item in raw_processes:
        identity = ProcessIdentity.from_dict(item)
        if identity is not None:
            result.append(identity)
    return result


def write_result(path: Path, result: ElevationResult) -> None:
    write_json_atomic(
        Path(path),
        {
            "closed": list(result.closed),
            "failed": [
                {
                    "pid": failure.pid,
                    "error": failure.error,
                    "app_name": failure.app_name,
                }
                for failure in result.failed
            ],
            "errors": list(result.errors),
        },
    )


def result_from_dict(data: Any) -> ElevationResult:
    if not isinstance(data, dict):
        return ElevationResult(errors=[tr("elevation.error.invalid_result")])

    closed: list[int] = []
    raw_closed = data.get("closed", [])
    if isinstance(raw_closed, list):
        for pid in raw_closed:
            try:
                closed.append(int(pid))
            except (TypeError, ValueError):
                continue

    failed: list[FailedProcess] = []
    raw_failed = data.get("failed", [])
    if isinstance(raw_failed, list):
        for item in raw_failed:
            if not isinstance(item, dict):
                continue
            try:
                pid = int(item.get("pid", 0))
            except (TypeError, ValueError):
                continue
            failed.append(
                FailedProcess(
                    pid=pid,
                    error=str(item.get("error", tr("elevation.error.close_failed"))),
                    app_name=str(item.get("app_name", "")).strip(),
                )
            )

    errors = [str(message) for message in data.get("errors", []) if str(message).strip()]
    return ElevationResult(closed=closed, failed=failed, errors=errors)


def identity_matches(
    identity: ProcessIdentity,
    process: psutil.Process,
    tolerance: float = CREATE_TIME_TOLERANCE,
) -> bool:
    """Совпадает ли живой процесс с идентификатором из запроса."""

    try:
        create_time = process.create_time()
        name = process.name() or ""
    except psutil.Error:
        return False

    if abs(create_time - identity.create_time) > tolerance:
        return False
    return name.casefold() == identity.name.casefold()


def _is_alive(process: psutil.Process) -> bool:
    try:
        return process.is_running()
    except psutil.Error:
        return False


def terminate_processes(identities: Sequence[ProcessIdentity]) -> ElevationResult:
    """Завершить процессы, сверив идентичность. Используется и помощником."""

    result = ElevationResult()
    targets: list[tuple[ProcessIdentity, psutil.Process]] = []

    for identity in identities:
        try:
            process = psutil.Process(identity.pid)
        except psutil.NoSuchProcess:
            # Процесс уже завершился сам — цель достигнута.
            result.closed.append(identity.pid)
            continue
        except psutil.Error as error:
            result.failed.append(FailedProcess(identity.pid, str(error), identity.app_name))
            continue

        if not identity_matches(identity, process):
            result.failed.append(
                FailedProcess(
                    identity.pid,
                    tr("elevation.error.pid_reused"),
                    identity.app_name,
                )
            )
            continue

        try:
            process.terminate()
            targets.append((identity, process))
        except psutil.NoSuchProcess:
            result.closed.append(identity.pid)
        except psutil.AccessDenied:
            result.failed.append(
                FailedProcess(identity.pid, tr("elevation.error.no_rights_terminate"), identity.app_name)
            )
        except psutil.Error as error:
            result.failed.append(FailedProcess(identity.pid, str(error), identity.app_name))

    if not targets:
        return result

    processes = [process for _identity, process in targets]
    try:
        _, alive = psutil.wait_procs(processes, timeout=KILL_WAIT_TIMEOUT)
    except psutil.Error:
        alive = [process for process in processes if _is_alive(process)]

    alive_pids = {process.pid for process in alive}
    for identity, process in targets:
        if identity.pid not in alive_pids:
            result.closed.append(identity.pid)
            continue
        try:
            process.kill()
        except psutil.NoSuchProcess:
            result.closed.append(identity.pid)
            continue
        except psutil.AccessDenied:
            result.failed.append(
                FailedProcess(identity.pid, tr("elevation.error.force_failed"), identity.app_name)
            )
            continue
        except psutil.Error as error:
            result.failed.append(FailedProcess(identity.pid, str(error), identity.app_name))
            continue
        result.closed.append(identity.pid)

    return result


def _helper_executable() -> str:
    """pythonw.exe, если он есть рядом: помощник без лишнего окна консоли."""

    executable = Path(sys.executable)
    windowless = executable.with_name("pythonw.exe")
    if windowless.exists():
        return str(windowless)
    return str(executable)


def helper_command(request_path: Path, result_path: Path) -> tuple[str, str]:
    """Команда запуска помощника: из исходников или из собранного exe."""

    arguments = f'--elevated-close "{request_path}" "{result_path}"'
    if getattr(sys, "frozen", False):
        return sys.executable, arguments
    entry_point = BASE_DIR / "main.py"
    return _helper_executable(), f'"{entry_point}" {arguments}'


def _shell_execute(request_path: Path, result_path: Path) -> int:
    executable, parameters = helper_command(request_path, result_path)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteW.argtypes = [
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        ctypes.c_int,
    ]
    shell32.ShellExecuteW.restype = wintypes.HINSTANCE
    value = shell32.ShellExecuteW(
        None,
        "runas",
        executable,
        parameters,
        str(BASE_DIR),
        SW_HIDE,
    )
    return int(value or 0)


def _shell_error_text(code: int) -> str:
    messages = {
        ERROR_ACCESS_DENIED: tr("elevation.error.shell_no_rights"),
        ERROR_CANCELLED: tr("app_control.shell_error.cancelled"),
    }
    return messages.get(
        code, tr("elevation.error.shell_code", code=code)
    )


def _wait_for_result(path: Path, timeout: float) -> ElevationResult:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                # Файл ещё дописывается или повреждён — попробуем позже.
                time.sleep(POLL_INTERVAL)
                continue
            return result_from_dict(data)
        time.sleep(POLL_INTERVAL)

    return ElevationResult(
        timed_out=True,
        errors=[tr("elevation.error.wait_timeout", timeout=f"{timeout:g}")],
    )


def cleanup_stale_files(
    directory: Path, max_age: float = STALE_AFTER_SECONDS
) -> None:
    """Удалить запросы и результаты от упавших запусков."""

    try:
        entries = list(Path(directory).iterdir())
    except OSError:
        return

    now = time.time()
    for entry in entries:
        name = entry.name
        if not (name.startswith("close-") or name.startswith("result-")):
            continue
        try:
            if not entry.is_file():
                continue
            if now - entry.stat().st_mtime < max_age:
                continue
            entry.unlink()
        except OSError:
            continue


def close_elevated(
    identities: Sequence[ProcessIdentity],
    timeout: float = RESULT_TIMEOUT,
) -> ElevationResult:
    """Закрыть процессы с правами администратора. Один UAC на вызов."""

    requests = [identity for identity in identities if identity.pid]
    if not requests:
        return ElevationResult()

    if is_elevated():
        # Приложение уже запущено от администратора: помощник не нужен.
        return terminate_processes(requests)

    directory = helper_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return ElevationResult(
            errors=[tr("elevation.error.share_dir_failed", error=str(error))]
        )
    cleanup_stale_files(directory)

    request_path = directory / f"close-{uuid.uuid4().hex}.json"
    result_path = directory / f"result-{uuid.uuid4().hex}.json"

    try:
        try:
            write_json_atomic(request_path, build_request(requests))
        except OSError as error:
            return ElevationResult(
                errors=[
                    tr("elevation.error.request_prepare_failed", error=str(error))
                ]
            )

        code = _shell_execute(request_path, result_path)
        if code <= SHELL_EXECUTE_MIN_SUCCESS or code == ERROR_CANCELLED:
            result = ElevationResult(errors=[_shell_error_text(code)])
            result.cancelled = code in (ERROR_ACCESS_DENIED, ERROR_CANCELLED)
            return result

        return _wait_for_result(result_path, timeout)
    finally:
        for path in (request_path, result_path):
            try:
                path.unlink()
            except OSError:
                pass


def elevated_close_main(argv: Sequence[str]) -> int:
    """Точка входа повышенного помощника: main.py --elevated-close <req> <res>."""

    arguments = list(argv)
    if arguments[:1] == ["--elevated-close"]:
        arguments = arguments[1:]
    if len(arguments) != 2:
        return 2

    request_path = Path(arguments[0])
    result_path = Path(arguments[1])

    if not is_elevated():
        write_result(result_path, ElevationResult(errors=[tr("elevation.error.no_admin")]))
        return 1

    try:
        identities = read_request(request_path)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        write_result(
            result_path,
            ElevationResult(
                errors=[
                    tr(
                        "elevation.error.request_read_failed",
                        error=str(error),
                    )
                ]
            ),
        )
        return 1

    result = terminate_processes(identities)
    write_result(result_path, result)
    return 0
