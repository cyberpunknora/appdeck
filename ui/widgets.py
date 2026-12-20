"""Контейнеры командной панели: капсулы с круглыми иконочными кнопками.

Только Qt и визуальные размеры: бизнес-модули сюда не импортируются.
Цвета и состояния задаются QSS темы (``ui/theme.py``) по objectName.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QWidget,
)

ROUND_BUTTON_SIZE = 30
PLAQUE_PADDING = 3
PLAQUE_HEIGHT = ROUND_BUTTON_SIZE + PLAQUE_PADDING * 2
BUTTON_ICON_SIZE = 16
# Высота кнопок капсулы профилей совпадает с кнопками второй строки.
PROFILE_CHIP_HEIGHT = 34
PROFILE_DOT_SIZE = 8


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


class ProfileChip(QPushButton):
    """Кнопка профиля: цветная точка и имя в скруглённой пилюле."""

    def __init__(
        self,
        name: str,
        color: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.profile_name = name
        self.setObjectName("profileChip")
        self.setAccessibleName(name)
        self.setFixedHeight(PROFILE_CHIP_HEIGHT)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 0, 9, 0)
        layout.setSpacing(6)
        self.dot = QLabel()
        self.dot.setObjectName("profileDot")
        self.dot.setFixedSize(PROFILE_DOT_SIZE, PROFILE_DOT_SIZE)
        self.dot.setStyleSheet(
            f"background-color: {color}; border-radius: "
            f"{PROFILE_DOT_SIZE // 2}px;"
        )
        self.caption_label = QLabel(name)
        self.caption_label.setObjectName("profileChipCaption")
        for label in (self.dot, self.caption_label):
            label.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
            )
        layout.addWidget(self.dot)
        layout.addWidget(self.caption_label)
        self.setToolTip(f"Профиль «{name}»")

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        layout = self.layout()
        if layout is None:
            return hint
        layout_hint = layout.sizeHint()
        return QSize(
            max(hint.width(), layout_hint.width()),
            max(hint.height(), layout_hint.height()),
        )


class FilterChip(QPushButton):
    """Чип фильтра: подпись и счётчик в скруглённой пилюле.

    Подпись и число — отдельные QLabel внутри кнопки, поэтому счётчик
    можно оформить тише подписи, а активный чип подсветить целиком.
    """

    def __init__(self, caption: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.caption = caption
        self.setObjectName("filterChip")
        self.setCheckable(True)
        self.setAccessibleName(caption)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(5)
        self.caption_label = QLabel(caption)
        self.caption_label.setObjectName("filterChipCaption")
        self.count_label = QLabel("0")
        self.count_label.setObjectName("filterChipCount")
        for label in (self.caption_label, self.count_label):
            label.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
            )
            layout.addWidget(label)
        self.set_active(False)

    def set_count(self, count: int) -> None:
        self.count_label.setText(str(count))

    def set_active(self, active: bool) -> None:
        self.setChecked(active)
        for label in (self.caption_label, self.count_label):
            label.setProperty("active", active)
            style = label.style()
            if style is not None:
                style.unpolish(label)
                style.polish(label)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        layout = self.layout()
        if layout is None:
            return hint
        layout_hint = layout.sizeHint()
        return QSize(
            max(hint.width(), layout_hint.width()),
            max(hint.height(), layout_hint.height()),
        )
