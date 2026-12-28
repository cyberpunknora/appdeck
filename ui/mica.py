"""Опциональный фон окна Windows 11 (Mica) и тёмный заголовок.

Макет B2 Graphite допускает Mica только как фон окна: контролы и таблица
остаются непрозрачными. Если система или DWM не поддерживают атрибуты,
функции тихо возвращают False — окно рисует обычный непрозрачный фон темы.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMSBT_MAINWINDOW = 2
DWMSBT_TABBEDWINDOW = 4


def _dwm_set(window: Any, attribute: int, value: int) -> bool:
    if sys.platform != "win32":
        return False
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        data = ctypes.c_int(value)
        result = ctypes.windll.dwmapi.DwmSetWindowAttribute(  # type: ignore[attr-defined]
            hwnd,
            ctypes.c_uint(attribute),
            ctypes.byref(data),
            ctypes.sizeof(data),
        )
        return result == 0
    except Exception:
        return False


def set_dark_title(window: Any, dark: bool) -> bool:
    """Тёмный/светлый системный заголовок окна (fallback — без изменений)."""

    return _dwm_set(
        window, DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0
    )


def set_backdrop(window: Any) -> bool:
    """Mica-подложка окна; False — используется непрозрачный фон темы."""

    return _dwm_set(window, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_MAINWINDOW)
