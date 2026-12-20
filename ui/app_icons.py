"""Иконки приложений для таблицы.

Для обычных файлов (``.exe`` и др.) иконку отдаёт оболочка Windows через
``QFileIconProvider``. Элементы ``shell:AppsFolder`` (UWP) и отсутствующие
файлы получают общую fallback-иконку. Кэш LRU по ``target`` живёт в
представлении: ``AppInfo`` и кэш автопоиска не меняются.
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import Any

from PySide6.QtCore import QFileInfo, QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFileIconProvider

from ui import icons, theme

APP_ICON_SIZE = 18
APP_ICON_CACHE_SIZE = 256
FALLBACK_ICON = "app"
FALLBACK_COLOR = theme.ICON_TEXT


class AppIconCache:
    """LRU-кэш иконок приложений, привязанный к экземпляру представления."""

    def __init__(
        self,
        provider: Any | None = None,
        *,
        size: int = APP_ICON_SIZE,
        max_entries: int = APP_ICON_CACHE_SIZE,
    ) -> None:
        self._provider = provider
        self._size = size
        self._max_entries = max(1, max_entries)
        self._cache: OrderedDict[tuple[str, int, float], QPixmap] = (
            OrderedDict()
        )

    def __len__(self) -> int:
        return len(self._cache)

    def clear(self) -> None:
        self._cache.clear()

    def pixmap(self, target: str, size: int | None = None) -> QPixmap:
        """Иконка приложения в логическом размере ``size`` с учётом DPI."""

        logical_size = self._size if size is None else size
        ratio = float(icons.device_pixel_ratio())
        text = (target or "").strip()
        key = (text, logical_size, ratio)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached

        result = self._load(text, logical_size, ratio)
        self._cache[key] = result
        if len(self._cache) > self._max_entries:
            self._cache.popitem(last=False)
        return result

    def _load(self, target: str, size: int, ratio: float) -> QPixmap:
        if self._is_file_target(target):
            icon = self._icon_provider().icon(QFileInfo(target))
            if not icon.isNull():
                pixels = max(1, round(size * ratio))
                pixmap = icon.pixmap(QSize(pixels, pixels))
                if not pixmap.isNull():
                    if (
                        pixmap.width() != pixels
                        or pixmap.height() != pixels
                    ):
                        pixmap = pixmap.scaled(
                            pixels,
                            pixels,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                    pixmap.setDevicePixelRatio(ratio)
                    return pixmap
        return self._fallback(size)

    def _is_file_target(self, target: str) -> bool:
        if (
            not target
            or target.casefold().startswith("shell:")
            or "::{" in target
        ):
            return False
        try:
            return Path(target).is_file()
        except (OSError, ValueError):
            return False

    def _icon_provider(self) -> Any:
        if self._provider is None:
            self._provider = QFileIconProvider()
        return self._provider

    @staticmethod
    def _fallback(size: int) -> QPixmap:
        return icons.pixmap(FALLBACK_ICON, FALLBACK_COLOR, size)
