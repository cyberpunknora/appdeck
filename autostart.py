"""Автозагрузка App Opener при входе в Windows.

Запись живёт в HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
текущего пользователя. Для выключения запись удаляется, а отметка
Task Manager (StartupApproved) очищается, чтобы включение снова работало
сразу. Модуль не трогает реестр на других платформах.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

try:
    import winreg
except ImportError:  # не Windows
    winreg = None  # type: ignore[assignment]

LOG = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Explorer"
    r"\StartupApproved\Run"
)
VALUE_NAME = "App Opener"


def build_command(
    *,
    executable: str | Path | None = None,
    script: str | Path | None = None,
) -> str:
    """Команда запуска для реестра: путь к pythonw/EXE и main.py в кавычках."""

    if executable is None and getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'

    exe = Path(executable) if executable is not None else Path(sys.executable)
    if executable is None:
        pythonw = exe.with_name("pythonw.exe")
        if pythonw.exists():
            exe = pythonw
    target = (
        Path(script)
        if script is not None
        else Path(__file__).resolve().with_name("main.py")
    )
    return f'"{exe.resolve()}" "{target.resolve()}"'


def _normalize(text: object) -> str:
    return str(text).strip().casefold()


def current_command() -> str | None:
    """Значение записи автозагрузки или None, если её нет."""

    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _kind = winreg.QueryValueEx(key, VALUE_NAME)
    except OSError:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    return value


def is_registered() -> bool:
    return current_command() is not None


def startup_approved_value() -> bytes | None:
    """Значение StartupApproved\\Run для App Opener (Task Manager)."""

    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as key:
            data, _kind = winreg.QueryValueEx(key, VALUE_NAME)
    except OSError:
        return None
    if isinstance(data, (bytes, bytearray)) and data:
        return bytes(data)
    return None


def is_startup_disabled() -> bool:
    """True — пользователь выключил автозагрузку в Task Manager."""

    data = startup_approved_value()
    if not data:
        return False
    if len(data) >= 4:
        return int.from_bytes(data[:4], "little") == 3
    return data[0] == 3


def is_enabled() -> bool:
    """Автозагрузка включена и в реестре, и в Task Manager."""

    return is_registered() and not is_startup_disabled()


def _clear_approved() -> None:
    if winreg is None:
        return
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, VALUE_NAME)
    except OSError:
        pass


def set_registered(enabled: bool) -> bool:
    """Включить или выключить автозагрузку. False — не удалось записать."""

    if winreg is None:
        return False
    try:
        if enabled:
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER,
                RUN_KEY,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.SetValueEx(
                    key, VALUE_NAME, 0, winreg.REG_SZ, build_command()
                )
            _clear_approved()
        else:
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
                ) as key:
                    winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
            _clear_approved()
    except OSError as error:
        LOG.warning("autostart: %s", error)
        return False
    return True


def sync_registered(enabled: bool) -> bool:
    """Привести запись реестра к настройке при старте приложения."""

    if enabled:
        if _normalize(current_command() or "") == _normalize(build_command()):
            return True
        return set_registered(True)
    if not is_registered():
        return True
    return set_registered(False)
