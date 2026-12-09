"""SVG-иконки: загрузка, окрашивание и кэш.

Иконки лежат в `assets/icons/` и написаны с `stroke="currentColor"` /
`fill="currentColor"`. Qt SVG не гарантирует поддержку `currentColor`,
поэтому цвет подставляется в текст SVG до разбора. Результат кэшируется
по (имя, цвет, размер, DPI): иконки рисуются в таблице сотни раз.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICONS_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"
ICON_SIZE = 16

_pixmap_cache: dict[tuple[str, str, int, float], QPixmap] = {}


class IconError(ValueError):
    """Иконки нет в assets/icons или файл не похож на SVG."""


def icon_names() -> tuple[str, ...]:
    """Имена доступных SVG-иконок без расширения."""

    return tuple(sorted(path.stem for path in ICONS_DIR.glob("*.svg")))


def clear_cache() -> None:
    """Сбросить кэш: пригодится при смене темы или DPI."""

    _pixmap_cache.clear()


def pixmap(name: str, color: str, size: int = ICON_SIZE) -> QPixmap:
    """Отрисовать иконку нужным цветом с учётом devicePixelRatio."""

    ratio = _device_pixel_ratio()
    key = (name, color, size, ratio)
    cached = _pixmap_cache.get(key)
    if cached is not None:
        return cached

    renderer = QSvgRenderer(_svg_bytes(name, color))
    pixels = max(1, round(size * ratio))
    result = QPixmap(pixels, pixels)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    try:
        renderer.render(painter, QRectF(0, 0, pixels, pixels))
    finally:
        painter.end()
    result.setDevicePixelRatio(ratio)
    _pixmap_cache[key] = result
    return result


def icon(name: str, color: str, size: int = ICON_SIZE) -> QIcon:
    """QIcon для кнопок: та же отрисовка, что и в таблице."""

    return QIcon(pixmap(name, color, size))


def _svg_bytes(name: str, color: str) -> QByteArray:
    path = ICONS_DIR / f"{name}.svg"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise IconError(f"Нет иконки {name}: {error}") from error
    if "<svg" not in text:
        raise IconError(f"{path} не похож на SVG")
    return QByteArray(text.replace("currentColor", color).encode("utf-8"))


def _device_pixel_ratio() -> float:
    app = QGuiApplication.instance()
    if app is None:
        return 1.0
    screen = app.primaryScreen()
    if screen is None:
        return 1.0
    return float(screen.devicePixelRatio()) or 1.0
