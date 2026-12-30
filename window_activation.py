"""Активация окна уже работающего экземпляра App Opener.

Первый экземпляр после захвата mutex пишет свой PID в файл во временной
папке и удаляет его при выходе. Второй экземпляр при повторном запуске
читает PID, находит окно этого процесса через pywin32 и показывает/поднимает
его. Если окно не найдено, показывается системное уведомление.

Импорт pywin32 выполняется лениво: модуль лёгкий и безопасен для тестов
без Windows и offscreen-Qt.
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from pathlib import Path

INSTANCE_PID_FILENAME = "AppOpenerSingleInstance.pid"
DEFAULT_WINDOW_TITLE = "App Opener"
MESSAGEBOX_ICON_INFORMATION = 0x00000040
MESSAGEBOX_SET_FOREGROUND = 0x00010000


def pid_file_path() -> Path:
    """Путь файла с PID первого экземпляра (во временной папке)."""

    return Path(tempfile.gettempdir()) / INSTANCE_PID_FILENAME


def write_instance_pid(
    pid: int | None = None, path: Path | None = None
) -> bool:
    """Запомнить PID работающего экземпляра; ошибки не роняют запуск."""

    target = Path(path) if path is not None else pid_file_path()
    value = os.getpid() if pid is None else int(pid)
    try:
        target.write_text(str(value), encoding="utf-8")
        return True
    except OSError:
        return False


def read_instance_pid(path: Path | None = None) -> int | None:
    """Прочитать PID первого экземпляра; None — файла нет или он испорчен."""

    target = Path(path) if path is not None else pid_file_path()
    try:
        raw = target.read_text(encoding="utf-8").strip()
        value = int(raw)
    except (OSError, ValueError):
        return None
    return value if value > 0 else None


def clear_instance_pid(
    pid: int | None = None, path: Path | None = None
) -> None:
    """Удалить PID-файл, только если он всё ещё принадлежит нашему PID."""

    target = Path(path) if path is not None else pid_file_path()
    expected = os.getpid() if pid is None else int(pid)
    try:
        if read_instance_pid(target) not in (None, expected):
            return
        target.unlink(missing_ok=True)
    except OSError:
        pass


def _win32_modules() -> tuple[object, object, object] | None:
    if sys.platform != "win32":
        return None
    try:
        import win32con
        import win32gui
        import win32process
    except ImportError:
        return None
    return win32con, win32gui, win32process


def list_top_level_windows() -> list[int]:
    modules = _win32_modules()
    if modules is None:
        return []
    _, win32gui, _ = modules
    windows: list[int] = []
    try:
        win32gui.EnumWindows(
            lambda hwnd, _extra: windows.append(int(hwnd)), None
        )
    except Exception:
        pass
    return windows


def window_process_id(hwnd: int) -> int:
    modules = _win32_modules()
    if modules is None:
        return 0
    _, _, win32process = modules
    try:
        return int(win32process.GetWindowThreadProcessId(hwnd)[1])
    except Exception:
        return 0


def window_title(hwnd: int) -> str:
    modules = _win32_modules()
    if modules is None:
        return ""
    _, win32gui, _ = modules
    try:
        return str(win32gui.GetWindowText(hwnd))
    except Exception:
        return ""


def window_is_visible(hwnd: int) -> bool:
    modules = _win32_modules()
    if modules is None:
        return False
    _, win32gui, _ = modules
    try:
        return bool(win32gui.IsWindowVisible(hwnd))
    except Exception:
        return False


def window_is_minimized(hwnd: int) -> bool:
    modules = _win32_modules()
    if modules is None:
        return False
    _, win32gui, _ = modules
    try:
        return bool(win32gui.IsIconic(hwnd))
    except Exception:
        return False


def foreground_window() -> int:
    modules = _win32_modules()
    if modules is None:
        return 0
    _, win32gui, _ = modules
    try:
        return int(win32gui.GetForegroundWindow())
    except Exception:
        return 0


def find_window_for_pid(
    pid: int, preferred_title: str = DEFAULT_WINDOW_TITLE
) -> int | None:
    """Найти главное окно процесса ``pid`` (видимое, скрытое или свёрнутое)."""

    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        handles = list_top_level_windows()
    except Exception:
        return None
    candidates: list[tuple[int, str, bool, bool]] = []
    for handle in handles:
        hwnd = int(handle)
        try:
            if window_process_id(hwnd) != pid:
                continue
            title = str(window_title(hwnd) or "")
            visible = bool(window_is_visible(hwnd))
            minimized = bool(window_is_minimized(hwnd))
        except Exception:
            continue
        if not title and not visible:
            continue
        candidates.append((hwnd, title, visible, minimized))
    if not candidates:
        return None
    try:
        foreground = foreground_window()
    except Exception:
        foreground = 0
    if foreground:
        for candidate in candidates:
            if candidate[0] == foreground:
                return candidate[0]
    titled_visible = [
        item for item in candidates if item[2] and item[1]
    ]
    if titled_visible:
        main_visible = [
            item
            for item in titled_visible
            if item[1] == preferred_title and not item[3]
        ]
        if main_visible:
            return main_visible[0][0]
        normal = [item for item in titled_visible if not item[3]]
        if normal:
            return normal[0][0]
        return titled_visible[0][0]
    main_hidden = [
        item for item in candidates if item[1] == preferred_title
    ]
    if main_hidden:
        return main_hidden[0][0]
    titled = [item for item in candidates if item[1]]
    if titled:
        return titled[0][0]
    return candidates[0][0]


def _force_foreground(
    hwnd: int, win32gui: object, win32process: object
) -> None:
    """Обойти ограничение Windows на смену активного окна."""

    try:
        import win32api

        current_thread = int(win32api.GetCurrentThreadId())
    except Exception:
        current_thread = 0
    try:
        foreground = int(win32gui.GetForegroundWindow())
    except Exception:
        foreground = 0
    thread_ids: list[int] = []
    for window in (foreground, hwnd):
        if not window:
            continue
        try:
            thread_id = int(
                win32process.GetWindowThreadProcessId(window)[0]
            )
        except Exception:
            thread_id = 0
        if (
            thread_id
            and thread_id != current_thread
            and thread_id not in thread_ids
        ):
            thread_ids.append(thread_id)
    attached: list[int] = []
    for thread_id in thread_ids:
        try:
            win32process.AttachThreadInput(current_thread, thread_id, True)
            attached.append(thread_id)
        except Exception:
            pass
    try:
        win32gui.BringWindowToTop(hwnd)
        win32gui.SetForegroundWindow(hwnd)
    finally:
        for thread_id in attached:
            try:
                win32process.AttachThreadInput(
                    current_thread, thread_id, False
                )
            except Exception:
                pass


def activate_window(hwnd: int) -> bool:
    """Показать, развернуть и поднять окно на передний план."""

    modules = _win32_modules()
    if modules is None or not hwnd:
        return False
    win32con, win32gui, win32process = modules
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        elif not win32gui.IsWindowVisible(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            _force_foreground(hwnd, win32gui, win32process)
        return True
    except Exception:
        return False


def activate_running_instance(
    preferred_title: str = DEFAULT_WINDOW_TITLE,
    *,
    pid: int | None = None,
) -> bool:
    """Активировать окно первого экземпляра по его PID."""

    if pid is None:
        pid = read_instance_pid()
    if not pid:
        return False
    hwnd = find_window_for_pid(pid, preferred_title)
    if not hwnd:
        return False
    return activate_window(hwnd)


def notify_already_running(title: str, message: str) -> None:
    """Системное уведомление, если окно работающего приложения не найдено."""

    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        user32.MessageBoxW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_uint,
        ]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(
            None,
            str(message),
            str(title),
            MESSAGEBOX_ICON_INFORMATION | MESSAGEBOX_SET_FOREGROUND,
        )
    except Exception:
        pass
