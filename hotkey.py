"""Глобальная горячая клавиша Windows через RegisterHotKey.

Сочетание регистрируется для потока GUI и приходит сообщением WM_HOTKEY,
которое ловит QAbstractNativeEventFilter. Обработчик вызывается через
QTimer.singleShot(0, ...), чтобы не трогать окна прямо из фильтра событий.
"""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
WM_HOTKEY = 0x0312
HOTKEY_ID = 0x4150
DEFAULT_MODIFIERS = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
DEFAULT_VK = VK_SPACE

_USER32: object | None = None


def _user32() -> object | None:
    global _USER32
    if sys.platform != "win32":
        return None
    if _USER32 is not None:
        return _USER32
    try:
        from ctypes import wintypes

        library = ctypes.WinDLL("user32", use_last_error=True)
        library.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        library.RegisterHotKey.restype = wintypes.BOOL
        library.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        library.UnregisterHotKey.restype = wintypes.BOOL
    except (AttributeError, OSError, ImportError):
        return None
    _USER32 = library
    return library


def register_global_hotkey(
    hotkey_id: int = HOTKEY_ID,
    modifiers: int = DEFAULT_MODIFIERS,
    vk: int = DEFAULT_VK,
) -> bool:
    """Зарегистрировать сочетание; False — занято или платформа не Windows."""

    library = _user32()
    if library is None:
        return False
    try:
        return bool(library.RegisterHotKey(None, hotkey_id, modifiers, vk))
    except (AttributeError, OSError):
        return False


def unregister_global_hotkey(hotkey_id: int = HOTKEY_ID) -> bool:
    library = _user32()
    if library is None:
        return False
    try:
        return bool(library.UnregisterHotKey(None, hotkey_id))
    except (AttributeError, OSError):
        return False


class GlobalHotkey(QAbstractNativeEventFilter):
    """Фильтр нативного сообщения WM_HOTKEY с регистрацией сочетания."""

    def __init__(
        self,
        callback: object,
        *,
        hotkey_id: int = HOTKEY_ID,
        modifiers: int = DEFAULT_MODIFIERS,
        vk: int = DEFAULT_VK,
    ) -> None:
        super().__init__()
        self._callback = callback
        self.hotkey_id = hotkey_id
        self.modifiers = modifiers
        self.vk = vk
        self._registered = False

    @property
    def registered(self) -> bool:
        return self._registered

    def register(self) -> bool:
        if self._registered:
            return True
        self._registered = register_global_hotkey(
            self.hotkey_id, self.modifiers, self.vk
        )
        return self._registered

    def unregister(self) -> None:
        if not self._registered:
            return
        unregister_global_hotkey(self.hotkey_id)
        self._registered = False

    def nativeEventFilter(  # noqa: N802 - Qt API
        self, event_type: object, message: object
    ) -> tuple[bool, int]:
        if not self._registered or sys.platform != "win32":
            return False, 0
        try:
            name = bytes(event_type)
        except (TypeError, ValueError):
            name = str(event_type).encode("ascii", "ignore")
        if name not in (
            b"windows_generic_MSG",
            b"windows_dispatcher_MSG",
        ):
            return False, 0
        try:
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
        except (TypeError, ValueError, ctypes.ArgumentError):
            return False, 0
        if msg.message != WM_HOTKEY or int(msg.wParam) != self.hotkey_id:
            return False, 0
        QTimer.singleShot(0, self._callback)
        return True, 0
