"""Запуск и закрытие приложений, а также защитные проверки."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import psutil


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
    "opencode.exe",
}


@dataclass(frozen=True)
class AppInfo:
    """Одно приложение, которым управляет утилита."""

    id: str
    name: str
    target: str
    args: tuple[str, ...] = ()
    processes: tuple[str, ...] = ()
    working_directory: str = ""
    source: str = "start_menu"

    @property
    def process_names(self) -> set[str]:
        names = {name.casefold() for name in self.processes if name}
        if not names:
            names = {Path(self.target).name.casefold()}
        return names


@dataclass
class OperationResult:
    """Результат пробного или реального прогона."""

    planned_close: list[str] = field(default_factory=list)
    planned_launch: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)
    launched: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dry_run: bool = False


def _protected_pids() -> set[int]:
    """PID самого приложения и его родителей нельзя завершать."""

    pids = {os.getpid()}
    try:
        pids.update(parent.pid for parent in psutil.Process(os.getpid()).parents())
    except psutil.Error:
        pass
    return pids


def _create_time(process: psutil.Process) -> float:
    try:
        return process.create_time()
    except psutil.Error:
        return 0.0


def running_process_names() -> set[str]:
    """Один проход по процессам: имена всех запущенных приложений."""

    protected = _protected_pids()
    names: set[str] = set()
    for process in psutil.process_iter(["pid", "name"]):
        try:
            if process.info["pid"] in protected:
                continue
            name = (process.info.get("name") or "").casefold()
            if name and name not in PROTECTED_PROCESSES:
                names.add(name)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return names


def is_running(app: AppInfo, running_names: set[str] | None = None) -> bool:
    if app.process_names & PROTECTED_PROCESSES:
        return False
    if running_names is not None:
        return bool(app.process_names & running_names)
    return bool(_matching_processes(app))


def _matching_processes(app: AppInfo) -> list[psutil.Process]:
    wanted = app.process_names
    if not wanted or wanted & PROTECTED_PROCESSES:
        return []

    protected = _protected_pids()
    result: list[psutil.Process] = []
    for process in psutil.process_iter(["pid", "name"]):
        try:
            if process.info["pid"] in protected:
                continue
            name = (process.info.get("name") or "").casefold()
            if name in PROTECTED_PROCESSES:
                continue
            if name in wanted:
                result.append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return result


def launch_app(app: AppInfo) -> tuple[bool, str]:
    """Запустить приложение, если оно ещё не запущено."""

    if app.process_names & PROTECTED_PROCESSES:
        return False, "процесс входит в защищённый список"

    if is_running(app):
        return False, "уже запущено"

    target = Path(app.target)
    if not target.exists():
        return False, f"файл не найден: {target}"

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
        return False, str(error)


def close_app(app: AppInfo) -> tuple[int, list[str]]:
    """Закрыть все процессы приложения, включая дочерние."""

    if app.process_names & PROTECTED_PROCESSES:
        return 0, [f"{app.name}: процесс входит в защищённый список"]

    processes = _matching_processes(app)
    if not processes:
        return 0, []

    errors: list[str] = []
    targets: dict[int, psutil.Process] = {}

    for process in processes:
        try:
            for child in process.children(recursive=True):
                targets[child.pid] = child
            targets[process.pid] = process
        except psutil.NoSuchProcess:
            continue
        except psutil.Error as error:
            errors.append(f"{app.name}: {error}")

    ordered = sorted(targets.values(), key=_create_time, reverse=True)

    for process in ordered:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            errors.append(f"{app.name}: нет прав на процесс {process.pid}")
        except psutil.Error as error:
            errors.append(f"{app.name}: {error}")

    if ordered:
        _, alive = psutil.wait_procs(ordered, timeout=3)
        for process in alive:
            try:
                process.kill()
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied:
                errors.append(f"{app.name}: не удалось принудительно закрыть {process.pid}")
            except psutil.Error as error:
                errors.append(f"{app.name}: {error}")

    return len(targets), errors


def plan_actions(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    running_names: set[str] | None = None,
) -> tuple[list[AppInfo], list[AppInfo], list[AppInfo]]:
    """Вернуть три списка: закрыть, запустить, уже запущено и выбрано."""

    selected = set(selected_ids)
    names = running_names if running_names is not None else running_process_names()

    to_close: list[AppInfo] = []
    to_launch: list[AppInfo] = []
    skipped: list[AppInfo] = []

    for app in apps:
        running = bool(app.process_names & names)
        if app.id in selected:
            if running:
                skipped.append(app)
            else:
                to_launch.append(app)
        elif running:
            to_close.append(app)

    return to_close, to_launch, skipped


def apply_actions(
    selected_ids: Iterable[str],
    apps: Iterable[AppInfo],
    dry_run: bool = False,
    running_names: set[str] | None = None,
) -> OperationResult:
    """Закрыть невыбранные приложения и запустить выбранные."""

    apps_list = list(apps)
    to_close, to_launch, skipped = plan_actions(
        selected_ids, apps_list, running_names=running_names
    )

    result = OperationResult(
        planned_close=[app.name for app in to_close],
        planned_launch=[app.name for app in to_launch],
        skipped=[app.name for app in skipped],
        dry_run=dry_run,
    )

    if dry_run:
        return result

    for app in to_close:
        closed_count, errors = close_app(app)
        if closed_count:
            result.closed.append(app.name)
        result.errors.extend(errors)

    for app in to_launch:
        ok, error = launch_app(app)
        if ok:
            result.launched.append(app.name)
        else:
            result.errors.append(f"{app.name}: {error}")

    return result
