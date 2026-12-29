"""SVG-иконки: загрузка, окрашивание и кэш.

Иконки лежат в `assets/icons/` и написаны с `stroke="currentColor"` /
`fill="currentColor"`. Qt SVG не гарантирует поддержку `currentColor`,
поэтому цвет подставляется в текст SVG до разбора. Результат кэшируется
по (имя, цвет, размер, DPI): иконки рисуются в таблице сотни раз.
"""

from __future__ import annotations
from i18n import tr, trn

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt  # noqa: F401
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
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

    ratio = device_pixel_ratio()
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


def checked_box_pixmap(
    fill: str, mark: str, size: int = 18
) -> QPixmap:
    """Отмеченный чекбокс для карточек: залитый квадрат с галочкой."""

    ratio = device_pixel_ratio()
    pixels = max(1, round(size * ratio))
    result = QPixmap(pixels, pixels)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        border = max(1.0, size * 0.09) * ratio
        rect = QRectF(
            border / 2.0,
            border / 2.0,
            pixels - border,
            pixels - border,
        )
        radius = size * 0.24 * ratio
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(rect, radius, radius)
        pen = QPen(QColor(mark))
        pen.setWidthF(max(1.4, size * 0.11) * ratio)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        path = QPainterPath()
        path.moveTo(pixels * 0.25, pixels * 0.52)
        path.lineTo(pixels * 0.43, pixels * 0.70)
        path.lineTo(pixels * 0.76, pixels * 0.32)
        painter.drawPath(path)
    finally:
        painter.end()
    result.setDevicePixelRatio(ratio)
    return result


def icon_with_gap(
    name: str,
    color: str,
    size: int = ICON_SIZE,
    gap: int = 4,
    disabled_color: str | None = None,
) -> QIcon:
    """Иконка кнопки с прозрачным отступом справа: расстояние до текста.

    QPushButton не умеет настраивать зазор между иконкой и подписью,
    поэтому пустые пиксели добавляются в саму картинку (iconSize шире).
    """

    def padded(source_color: str) -> QPixmap:
        base = pixmap(name, source_color, size)
        ratio = base.devicePixelRatio() or 1.0
        result = QPixmap(
            max(1, round((size + gap) * ratio)),
            max(1, round(size * ratio)),
        )
        result.setDevicePixelRatio(ratio)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        try:
            painter.drawPixmap(0, 0, base)
        finally:
            painter.end()
        return result

    result = QIcon(padded(color))
    if disabled_color:
        result.addPixmap(padded(disabled_color), QIcon.Mode.Disabled)
    return result


def icon(
    name: str,
    color: str,
    size: int = ICON_SIZE,
    disabled_color: str | None = None,
) -> QIcon:
    """QIcon для кнопок: та же отрисовка, что и в таблице.

    ``disabled_color`` добавляет отдельную картинку для неактивной кнопки:
    без неё Qt оставляет цвет значка прежним и кнопка выглядит доступной.
    """

    result = QIcon(pixmap(name, color, size))
    if disabled_color:
        result.addPixmap(
            pixmap(name, disabled_color, size), QIcon.Mode.Disabled
        )
    return result


def _svg_bytes(name: str, color: str) -> QByteArray:
    path = ICONS_DIR / f"{name}.svg"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise IconError(
            tr("icons.error.missing", name=name, error=str(error))
        ) from error
    if "<svg" not in text:
        raise IconError(tr("icons.error.not_svg", path=str(path)))
    return QByteArray(text.replace("currentColor", color).encode("utf-8"))


def device_pixel_ratio() -> float:
    app = QGuiApplication.instance()
    if app is None:
        return 1.0
    screen = app.primaryScreen()
    if screen is None:
        return 1.0
    return float(screen.devicePixelRatio()) or 1.0
