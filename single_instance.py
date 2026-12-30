"""Защита от запуска второго экземпляра приложения.

На Windows используется именованный mutex в локальной сессии. Второй
экземпляр видит ERROR_ALREADY_EXISTS и завершается, не создавая
контроллер и не трогая settings.json. `--fresh` этот замок не берёт,
поэтому временный профиль можно открыть рядом с основным окном.
"""

from __future__ import annotations

import ctypes
import sys

ERROR_ALREADY_EXISTS = 183
DEFAULT_MUTEX_NAME = "Local\\AppOpenerSingleInstance"


class SingleInstance:
    """Контекстный менеджер владения именованным mutex."""

    def __init__(self, name: str = DEFAULT_MUTEX_NAME) -> None:
        self.name = name
        self._handle: int | None = None
        self._kernel32: object | None = None

    def acquire(self) -> bool:
        """True — мы первый экземпляр; False — уже запущен другой."""

        if self._handle is not None:
            return True
        if sys.platform != "win32":
            return True
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_wchar_p,
            ]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_int
            handle = kernel32.CreateMutexW(None, False, self.name)
        except (AttributeError, OSError):
            return True
        if not handle:
            return True
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = int(handle)
        self._kernel32 = kernel32
        return True

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        kernel32 = self._kernel32
        self._kernel32 = None
        if handle is None or kernel32 is None:
            return
        try:
            kernel32.CloseHandle(handle)
        except (AttributeError, OSError):
            pass

    def __enter__(self) -> "SingleInstance":
        self.acquire()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()
