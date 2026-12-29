"""Иконки приложений для таблицы.

Для обычных файлов (``.exe`` и др.) иконку отдаёт оболочка Windows через
``QFileIconProvider``. Элементы ``shell:AppsFolder`` (UWP) и отсутствующие
файлы получают общую fallback-иконку. Кэш LRU по ``target`` живёт в
представлении: ``AppInfo`` и кэш автопоиска не меняются.
"""

from __future__ import annotations
from i18n import tr, trn

import hashlib
import os
from collections import OrderedDict
from pathlib import Path
from typing import Any

from PySide6.QtCore import QFileInfo, QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFileIconProvider

from ui import icons, theme

APP_ICON_SIZE = 20
# Общий LRU на процесс: хватает на таблицу, сводку и диалоги без повторных
# обращений к оболочке Windows при переключении окон.
APP_ICON_CACHE_SIZE = 768
FALLBACK_ICON = "app"
FALLBACK_COLOR = theme.ICON_TEXT


class AppIconCache:
    """LRU-кэш иконок приложений.

    ``lookup`` — горячий путь отрисовки: только чтение кэша без файловых
    проверок и вызовов оболочки. ``pixmap`` загружает иконку при промахе
    (idle-прогрев, диалоги и тесты). Результат ``Path.is_file()`` кэшируется
    отдельно, включая отрицательный, чтобы не проверять диск повторно.
    """

    def __init__(
        self,
        provider: Any | None = None,
        *,
        size: int = APP_ICON_SIZE,
        max_entries: int = APP_ICON_CACHE_SIZE,
        cache_dir: str | Path | None = None,
    ) -> None:
        self._provider = provider
        self._size = size
        self._max_entries = max(1, max_entries)
        self._cache_dir = Path(cache_dir) if cache_dir else None
        self._cache: OrderedDict[tuple[str, int, float], QPixmap] = (
            OrderedDict()
        )
        self._file_state: dict[str, bool] = {}

    def __len__(self) -> int:
        return len(self._cache)

    def clear(self) -> None:
        self._cache.clear()
        self._file_state.clear()

    def lookup(self, target: str, size: int | None = None) -> QPixmap | None:
        """Только кэш: None, если иконка ещё не загружена."""

        logical_size = self._size if size is None else size
        ratio = float(icons.device_pixel_ratio())
        text = (target or "").strip()
        key = (text, logical_size, ratio)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
        return cached

    def fallback_pixmap(self, size: int | None = None) -> QPixmap:
        """Общая иконка-заглушка, пока настоящая ещё не прогрета."""

        return self._fallback(self._size if size is None else size)

    def is_file_target(self, target: str) -> bool:
        """Есть ли файл для ``target``; результат проверки кэшируется."""

        text = (target or "").strip()
        cached = self._file_state.get(text)
        if cached is not None:
            return cached
        if (
            not text
            or text.casefold().startswith("shell:")
            or "::{" in text
        ):
            result = False
        else:
            try:
                result = Path(text).is_file()
            except (OSError, ValueError):
                result = False
        self._file_state[text] = result
        return result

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

        disk_path = self._disk_path(text, logical_size, ratio)
        if disk_path is not None and disk_path.is_file():
            cached = QPixmap(str(disk_path))
            if not cached.isNull():
                cached.setDevicePixelRatio(ratio)
                self._store(key, cached)
                return cached

        result = self._load(text, logical_size, ratio)
        self._store(key, result)
        if disk_path is not None:
            self._save_disk(disk_path, result)
        return result

    def _store(self, key: tuple[str, int, float], pixmap: QPixmap) -> None:
        self._cache[key] = pixmap
        self._cache.move_to_end(key)
        if len(self._cache) > self._max_entries:
            self._cache.popitem(last=False)

    def _disk_path(
        self, target: str, size: int, ratio: float
    ) -> Path | None:
        """Путь PNG в дисковом кэше с учётом mtime и размера файла."""

        if self._cache_dir is None or not self.is_file_target(target):
            return None
        try:
            stat = os.stat(target)
        except OSError:
            return None
        raw = (
            f"{target.casefold()}|{stat.st_mtime_ns}|{stat.st_size}|"
            f"{size}|{ratio:.3f}"
        )
        digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()
        return self._cache_dir / f"{digest}.png"

    @staticmethod
    def _save_disk(path: Path, pixmap: QPixmap) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            if pixmap.save(str(temp), "PNG"):
                os.replace(temp, path)
        except OSError:
            pass

    def _load(self, target: str, size: int, ratio: float) -> QPixmap:
        if self.is_file_target(target):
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

    def _icon_provider(self) -> Any:
        if self._provider is None:
            self._provider = QFileIconProvider()
        return self._provider

    @staticmethod
    def _fallback(size: int) -> QPixmap:
        return icons.pixmap(FALLBACK_ICON, theme.ICON_TEXT, size)
