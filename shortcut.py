"""Ярлык AppDeck на рабочем столе (Windows Shell Link ``.lnk``).

Для собранной версии ярлык ведёт на ``AppDeck.exe``, для запуска из
исходников — на ``pythonw.exe`` с ``main.py``. COM-вызовы выполняются
лениво и только по нажатию кнопки в настройках.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from i18n import tr

SHORTCUT_FILENAME = "AppDeck.lnk"
CSIDL_DESKTOPDIRECTORY = 0x0010


class ShortcutError(RuntimeError):
    """Не удалось определить рабочий стол или сохранить ярлык."""


def desktop_dir() -> Path:
    """Папка рабочего стола пользователя (с учётом переноса OneDrive)."""

    if sys.platform == "win32":
        try:
            buffer = ctypes.create_unicode_buffer(260)
            result = ctypes.windll.shell32.SHGetFolderPathW(
                None, CSIDL_DESKTOPDIRECTORY, None, 0, buffer
            )
            if result == 0 and buffer.value:
                return Path(buffer.value)
        except (AttributeError, OSError):
            pass
    profile = os.environ.get("USERPROFILE")
    if profile:
        return Path(profile) / "Desktop"
    return Path.home() / "Desktop"


def shortcut_target() -> tuple[str, str, str, str]:
    """Цель, аргументы, рабочая папка и ``IconLocation`` для ярлыка."""

    if getattr(sys, "frozen", False):
        executable = Path(sys.executable).resolve()
        return (
            str(executable),
            "",
            str(executable.parent),
            f"{executable},0",
        )

    root = Path(__file__).resolve().parent
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    if windowless.is_file():
        python = windowless
    main_script = root / "main.py"
    icon = root / "assets" / "app.ico"
    return (
        str(python),
        f'"{main_script}"',
        str(root),
        f"{icon},0" if icon.is_file() else f"{python},0",
    )


def _save_shortcut(
    link_path: Path,
    target: str,
    arguments: str,
    working_directory: str,
    icon_location: str,
) -> None:
    """Записать ``.lnk`` через ``WScript.Shell`` (pywin32)."""

    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    shell = None
    link = None
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        link = shell.CreateShortcut(str(link_path))
        link.TargetPath = target
        link.Arguments = arguments
        link.WorkingDirectory = working_directory
        link.IconLocation = icon_location
        link.Description = "AppDeck"
        link.Save()
    finally:
        # Отпускаем COM-объекты до CoUninitialize, иначе pywin32
        # ругается на освобождение IUnknown после закрытия квартиры.
        link = None
        shell = None
        pythoncom.CoUninitialize()


def create_desktop_shortcut(directory: Path | None = None) -> Path:
    """Создать (или обновить) ярлык AppDeck на рабочем столе."""

    folder = Path(directory) if directory is not None else desktop_dir()
    try:
        if not folder.is_dir():
            raise ShortcutError(
                tr("shortcut.error.desktop", path=str(folder))
            )
    except OSError as error:
        raise ShortcutError(str(error)) from error

    link_path = folder / SHORTCUT_FILENAME
    target, arguments, working_directory, icon_location = shortcut_target()
    try:
        _save_shortcut(
            link_path,
            target,
            arguments,
            working_directory,
            icon_location,
        )
    except Exception as error:
        raise ShortcutError(str(error)) from error
    if not link_path.is_file():
        raise ShortcutError(
            tr("shortcut.error.missing", path=str(link_path))
        )
    return link_path
