"""Сборка assets/app.ico из векторного описания (PySide6, без Pillow).

Иконка: тёмный скруглённый квадрат, внутри «колода» из четырёх плиток,
одна из которых акцентная с символом запуска. Запуск:

    $env:QT_QPA_PLATFORM = "offscreen"
    .\\.venv\\Scripts\\python.exe tools/build_icon.py
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
)

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "assets" / "app.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)

BACKGROUND = QColor("#17191c")
BORDER = QColor("#3b414a")
TILE = QColor("#e8eaed")
ACCENT = QColor("#cf8b57")


def render(size: int) -> QImage:
    scale = size / 256.0
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        painter.setBrush(BACKGROUND)
        painter.drawRoundedRect(
            QRectF(6 * scale, 6 * scale, 244 * scale, 244 * scale),
            54 * scale,
            54 * scale,
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        border_pen = QPen(BORDER)
        border_pen.setWidthF(max(1.0, 4 * scale))
        painter.setPen(border_pen)
        painter.drawRoundedRect(
            QRectF(8 * scale, 8 * scale, 240 * scale, 240 * scale),
            52 * scale,
            52 * scale,
        )

        painter.setPen(Qt.PenStyle.NoPen)
        tile_size = 58 * scale
        radius = 14 * scale
        positions = ((62, 62), (136, 62), (62, 136))
        painter.setBrush(TILE)
        for x, y in positions:
            painter.drawRoundedRect(
                QRectF(x * scale, y * scale, tile_size, tile_size),
                radius,
                radius,
            )

        painter.setBrush(ACCENT)
        painter.drawRoundedRect(
            QRectF(136 * scale, 136 * scale, tile_size, tile_size),
            radius,
            radius,
        )

        triangle = QPainterPath()
        triangle.moveTo(QPointF(157 * scale, 151 * scale))
        triangle.lineTo(QPointF(180 * scale, 165 * scale))
        triangle.lineTo(QPointF(157 * scale, 179 * scale))
        triangle.closeSubpath()
        painter.setBrush(BACKGROUND)
        painter.drawPath(triangle)
    finally:
        painter.end()
    return image


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def build_ico(sizes: tuple[int, ...] = SIZES) -> bytes:
    images = [png_bytes(render(size)) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries: list[bytes] = []
    for size, blob in zip(sizes, images):
        width = 0 if size >= 256 else size
        height = 0 if size >= 256 else size
        entries.append(
            struct.pack(
                "<BBBBHHII",
                width,
                height,
                0,
                0,
                1,
                32,
                len(blob),
                offset,
            )
        )
        offset += len(blob)
    return header + b"".join(entries) + b"".join(images)


def main() -> int:
    application = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    _ = application
    blob = build_ico()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_bytes(blob)
    print(f"{OUTPUT} ({len(blob)} bytes, {len(SIZES)} sizes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
