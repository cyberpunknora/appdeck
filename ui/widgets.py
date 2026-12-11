"""Контейнеры командной панели: капсулы с круглыми иконочными кнопками.

Только Qt и визуальные размеры: бизнес-модули сюда не импортируются.
Цвета и состояния задаются QSS в ``gui_qt.py`` по objectName.
"""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QToolButton,
    QWidget,
)

ROUND_BUTTON_SIZE = 30
PLAQUE_PADDING = 3
PLAQUE_HEIGHT = ROUND_BUTTON_SIZE + PLAQUE_PADDING * 2
BUTTON_ICON_SIZE = 16


def round_icon_button(icon: QIcon, tooltip: str) -> QToolButton:
    """Круглая кнопка только с иконкой: размеры и вид задаёт QSS."""

    button = QToolButton()
    button.setObjectName("roundIconButton")
    button.setIcon(icon)
    button.setIconSize(QSize(BUTTON_ICON_SIZE, BUTTON_ICON_SIZE))
    button.setFixedSize(ROUND_BUTTON_SIZE, ROUND_BUTTON_SIZE)
    button.setToolTip(tooltip)
    return button


class IconPlaque(QFrame):
    """Капсула, объединяющая круглые иконочные кнопки.

    Общий фон читается как одно целое, а наведение подсвечивает только
    круг под курсором: соседние кнопки не сливаются в одну широкую.
    """

    def __init__(
        self,
        buttons: list[QToolButton],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("iconPlaque")
        self.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(
            PLAQUE_PADDING, PLAQUE_PADDING, PLAQUE_PADDING, PLAQUE_PADDING
        )
        layout.setSpacing(2)
        self.buttons = buttons
        for button in buttons:
            button.setObjectName("roundIconButton")
            button.setFixedSize(ROUND_BUTTON_SIZE, ROUND_BUTTON_SIZE)
            layout.addWidget(button)
        self.setFixedHeight(PLAQUE_HEIGHT)
