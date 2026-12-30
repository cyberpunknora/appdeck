"""Контейнеры командной панели: капсулы с круглыми иконочными кнопками.

Только Qt и визуальные размеры: бизнес-модули сюда не импортируются.
Цвета и состояния задаются QSS темы (``ui/theme.py``) по objectName.
"""

from __future__ import annotations
from i18n import tr, trn

from typing import Any, Callable

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QRegion,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import icons, theme

ROUND_BUTTON_SIZE = 30
PLAQUE_PADDING = 3
PLAQUE_HEIGHT = ROUND_BUTTON_SIZE + PLAQUE_PADDING * 2
BUTTON_ICON_SIZE = 16
HISTORY_BUTTON_SIZE = 26
HISTORY_ICON_SIZE = 14
# Высота кнопок капсулы профилей совпадает с кнопками второй строки.
PROFILE_CHIP_HEIGHT = 34
PROFILE_DOT_SIZE = 8
FILTER_CHIP_SHADOW_BLUR = 18
FILTER_CHIP_SHADOW_OFFSET_Y = 1
FILTER_CHIP_SHADOW_ALPHA = 55
FILTER_SCROLL_WHEEL_STEP = 96
SUMMARY_COLUMN_WIDTH = 260
SUMMARY_COLUMN_GAP = 24
SUMMARY_ROW_HEIGHT = 26
SUMMARY_ICON_SIZE = 16
BUSY_SPINNER_SIZE = 40
BUSY_SPINNER_WIDTH = 3
BUSY_SPINNER_SWEEP = 280
BUSY_SPINNER_STEP_DEG = 9
BUSY_SPINNER_FRAME_MS = 16
BUSY_OVERLAY_FADE_MS = 160
HOVER_ICON_GROW = 2
HOVER_ICON_MS = 110
DIALOG_FADE_MS = 140
MENU_FADE_MS = 90
INFO_BAR_FADE_MS = 160
TOGGLE_ANIM_MS = 120
COMBO_POPUP_GAP = 4


class ElidedLabel(QLabel):
    """Однострочная подпись с многоточием, когда не хватает ширины.

    Полный текст остаётся в ``text()``: тесты и логика видят исходную
    строку, а paintEvent рисует её усечённой по фактической ширине.
    """

    def __init__(
        self,
        text: str = "",
        parent: QWidget | None = None,
        *,
        mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight,
    ) -> None:
        super().__init__(text, parent)
        self._elide_mode = mode
        self.setMinimumWidth(0)
        self.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Preferred,
        )

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(
            self.text(), self._elide_mode, rect.width()
        )
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        painter.drawText(rect, self.alignment(), text)


def fade_in_window(widget: QWidget, duration: int = DIALOG_FADE_MS) -> None:
    """Плавное появление окна/меню через нативную прозрачность (дёшево)."""

    animation = getattr(widget, "_fade_in_animation", None)
    if animation is None:
        animation = QPropertyAnimation(widget, b"windowOpacity", widget)
        widget._fade_in_animation = animation  # type: ignore[attr-defined]
    animation.stop()
    animation.setDuration(duration)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.start()


def install_popup_fade(menu: QWidget, duration: int = MENU_FADE_MS) -> None:
    """Один раз подключить плавное появление popup-меню."""

    if menu.property("fadeInstalled"):
        return
    menu.setProperty("fadeInstalled", True)
    menu.aboutToShow.connect(
        lambda: QTimer.singleShot(0, lambda: fade_in_window(menu, duration))
    )


class HoverIconButton(QToolButton):
    """Иконочная кнопка с плавным hover: подсветка и рост иконки.

    QSS-фон для этих кнопок прозрачный, поэтому цвет подсветки рисуется
    здесь: альфа интерполируется по прогрессу (поверх родителя получается
    оттенок из той же палитры), а иконка масштабируется дробно в paintEvent
    — без смены iconSize, шагов и дрожания. Анимация одна на кнопку и тикает
    только во время перехода.
    """

    def __init__(
        self,
        tooltip: str = "",
        parent: QWidget | None = None,
        hover_radius: float = 15.0,
    ) -> None:
        super().__init__(parent)
        self._icon_name = ""
        self._icon_color = ""
        self._icon_disabled: str | None = None
        self._base_icon_size = BUTTON_ICON_SIZE
        self._hover_radius = float(hover_radius)
        self._pixmap: QPixmap | None = None
        self._disabled_pixmap: QPixmap | None = None
        self._hover_progress = 0.0
        if tooltip:
            self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._hover_animation = QVariantAnimation(self)
        self._hover_animation.setDuration(HOVER_ICON_MS)
        self._hover_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_animation.valueChanged.connect(self._on_hover_progress)

    def set_hover_radius(self, radius: float) -> None:
        self._hover_radius = float(radius)
        self.update()

    def set_tinted_icon(
        self,
        name: str,
        color: str,
        size: int = BUTTON_ICON_SIZE,
        disabled_color: str | None = None,
    ) -> None:
        self._icon_name = name
        self._icon_color = color
        self._icon_disabled = disabled_color
        self._base_icon_size = size
        render = size + HOVER_ICON_GROW * 2
        self._pixmap = icons.pixmap(name, color, render)
        self._disabled_pixmap = (
            icons.pixmap(name, disabled_color, render)
            if disabled_color
            else None
        )
        result = icons.icon(name, color, size)
        if disabled_color:
            result.addPixmap(
                icons.pixmap(name, disabled_color, size),
                QIcon.Mode.Disabled,
            )
        super().setIcon(result)
        self.setIconSize(QSize(size, size))
        self.update()

    def set_icon_object(
        self, icon: QIcon, size: int = BUTTON_ICON_SIZE
    ) -> None:
        self._icon_name = ""
        self._base_icon_size = size
        render = size + HOVER_ICON_GROW * 2
        self._pixmap = icon.pixmap(QSize(render, render))
        self._disabled_pixmap = None
        super().setIcon(icon)
        self.setIconSize(QSize(size, size))
        self.update()

    def setIcon(self, icon: QIcon) -> None:  # noqa: N802
        if icon.isNull() and self._icon_name:
            return
        self._icon_name = ""
        self._pixmap = icon.pixmap(
            QSize(
                self._base_icon_size + HOVER_ICON_GROW * 2,
                self._base_icon_size + HOVER_ICON_GROW * 2,
            )
        )
        self._disabled_pixmap = None
        super().setIcon(icon)
        self.update()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        progress = self._hover_progress if self.isEnabled() else 0.0
        if progress > 0.001:
            color = QColor(
                theme.SURFACE_PRESSED
                if self.isDown()
                else theme.SURFACE_HOVER
            )
            color.setAlphaF(min(1.0, progress))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            radius = min(
                self._hover_radius,
                self.width() / 2.0,
                self.height() / 2.0,
            )
            painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        pixmap = self._pixmap
        if pixmap is not None and not pixmap.isNull():
            if not self.isEnabled() and self._disabled_pixmap is not None:
                pixmap = self._disabled_pixmap
            base = max(1, self._base_icon_size)
            scale = 1.0 + (HOVER_ICON_GROW / base) * progress
            size = base * scale
            target = QRectF(
                (self.width() - size) / 2.0,
                (self.height() - size) / 2.0,
                size,
                size,
            )
            painter.drawPixmap(
                target, pixmap, QRectF(pixmap.rect())
            )
        painter.end()

    def enterEvent(self, event: Any) -> None:
        if self.isEnabled():
            self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        super().mousePressEvent(event)
        self.update()

    def mouseReleaseEvent(self, event: Any) -> None:
        super().mouseReleaseEvent(event)
        self.update()

    def changeEvent(self, event: Any) -> None:
        if event.type() == QEvent.Type.EnabledChange:
            if not self.isEnabled():
                self._hover_progress = 0.0
                self._hover_animation.stop()
            self.update()
        super().changeEvent(event)

    def _animate_hover(self, target: float) -> None:
        self._hover_animation.stop()
        self._hover_animation.setStartValue(float(self._hover_progress))
        self._hover_animation.setEndValue(float(target))
        self._hover_animation.start()

    def _on_hover_progress(self, value: Any) -> None:
        self._hover_progress = float(value)
        self.update()


def round_icon_button(
    icon: QIcon,
    tooltip: str,
    size: int = ROUND_BUTTON_SIZE,
    icon_size: int = BUTTON_ICON_SIZE,
    *,
    icon_name: str = "",
    icon_color: str = "",
    disabled_color: str | None = None,
) -> HoverIconButton:
    """Круглая кнопка только с иконкой: размеры и вид задаёт QSS."""

    button = HoverIconButton(tooltip, hover_radius=size / 2.0)
    button.setObjectName("roundIconButton")
    button.setFixedSize(size, size)
    if icon_name:
        button.set_tinted_icon(icon_name, icon_color, icon_size, disabled_color)
    else:
        button.set_icon_object(icon, icon_size)
    return button


INFO_BAR_TIMEOUTS = {
    "info": 6000,
    "success": 5000,
    "warning": 9000,
    "error": 0,
}


class InfoBar(QFrame):
    """Неблокирующая полоса уведомлений B2: результат или ошибка."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("infoBar")
        self.setProperty("severity", "info")
        self._severity = "info"
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._fade_effect: QGraphicsOpacityEffect | None = None
        self._fade_animation: QPropertyAnimation | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 8, 8)
        layout.setSpacing(8)
        self.label = QLabel("")
        self.label.setObjectName("infoBarText")
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.label, 1)
        self.close_button = QToolButton()
        self.close_button.setObjectName("infoBarClose")
        self.close_button.setIcon(icons.icon("x", theme.ICON_MUTED, 14))
        self.close_button.setIconSize(QSize(14, 14))
        self.close_button.setFixedSize(24, 24)
        self.close_button.setToolTip(tr("common.close"))
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.dismiss)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        self.setVisible(False)

    @property
    def severity(self) -> str:
        return self._severity

    def show_message(
        self,
        message: str,
        severity: str = "info",
        timeout_ms: int | None = None,
    ) -> None:
        if severity not in INFO_BAR_TIMEOUTS:
            severity = "info"
        self._severity = severity
        self.label.setText(message)
        self.setVisible(True)
        self._start_fade_in()
        self._timer.stop()
        if timeout_ms is None:
            timeout_ms = INFO_BAR_TIMEOUTS[severity]
        if timeout_ms > 0:
            self._timer.start(timeout_ms)

    def dismiss(self) -> None:
        self._timer.stop()
        self._stop_fade()
        self.setVisible(False)

    def _start_fade_in(self) -> None:
        self._stop_fade()
        effect = QGraphicsOpacityEffect(self)
        effect.setOpacity(0.0)
        self.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(INFO_BAR_FADE_MS)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(self._finish_fade_in)
        self._fade_effect = effect
        self._fade_animation = animation
        animation.start()

    def _finish_fade_in(self) -> None:
        if self._fade_effect is not None:
            self.setGraphicsEffect(None)
        self._fade_effect = None
        self._fade_animation = None

    def _stop_fade(self) -> None:
        if self._fade_animation is not None:
            self._fade_animation.stop()
        if self._fade_effect is not None:
            self.setGraphicsEffect(None)
        self._fade_effect = None
        self._fade_animation = None

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        color = {
            "info": theme.ACCENT,
            "success": theme.SUCCESS,
            "warning": theme.WARNING,
            "error": theme.DANGER,
        }.get(self._severity, theme.ACCENT)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        height = max(0, self.height() - 16)
        painter.drawRoundedRect(QRectF(2.0, 8.0, 3.0, height), 1.5, 1.5)
        painter.end()


class PivotTabBar(QTabBar):
    """Вкладки-чипы B2: скруглённые пилюли, выбранная — акцентом."""

    CHIP_HEIGHT = 30
    CHIP_GAP = 6
    CHIP_PADDING = 12
    CHIP_RADIUS = 15

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setMouseTracking(True)
        self._hover_index = -1

    def _chip_font(self, selected: bool) -> QFont:
        font = QFont(self.font())
        font.setPointSizeF(9.5)
        font.setWeight(
            QFont.Weight.DemiBold if selected else QFont.Weight.Medium
        )
        return font

    def tabSizeHint(self, index: int) -> QSize:
        metrics = QFontMetrics(self._chip_font(False))
        text = self.tabText(index)
        width = (
            metrics.horizontalAdvance(text)
            + 2 * self.CHIP_PADDING
            + self.CHIP_GAP
        )
        return QSize(width, self.CHIP_HEIGHT)

    def mouseMoveEvent(self, event: Any) -> None:
        index = self.tabAt(event.position().toPoint())
        if index != self._hover_index:
            self._hover_index = index
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        if self._hover_index != -1:
            self._hover_index = -1
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for index in range(self.count()):
            rect = self.tabRect(index)
            if rect.isEmpty():
                continue
            chip = QRectF(rect).adjusted(
                0.0, 0.0, -float(self.CHIP_GAP), 0.0
            ).adjusted(0.5, 0.5, -0.5, -0.5)
            selected = index == self.currentIndex()
            hovered = index == self._hover_index
            if selected:
                background = theme.SELECTION_BG
                border = theme.ACCENT_BORDER
                text_color = theme.TEXT
            else:
                background = (
                    theme.SURFACE_HOVER if hovered else theme.SURFACE_ALT
                )
                border = (
                    theme.ACCENT_BORDER if hovered else theme.BORDER_STRONG
                )
                text_color = theme.TEXT
            painter.setPen(QPen(QColor(border), 1))
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(
                chip, self.CHIP_RADIUS, self.CHIP_RADIUS
            )
            painter.setFont(self._chip_font(selected))
            painter.setPen(QColor(text_color))
            painter.drawText(
                chip.toRect(),
                int(
                    Qt.AlignmentFlag.AlignCenter
                ),
                self.tabText(index),
            )
        painter.end()


TOGGLE_SWITCH_WIDTH = 36
TOGGLE_SWITCH_HEIGHT = 19
TOGGLE_KNOB_SIZE = 13
TOGGLE_KNOB_INSET = 2


class ComboItemDelegate(QStyledItemDelegate):
    """Пункт выпадающего списка: скруглённая подсветка как в меню B2."""

    def paint(
        self,
        painter: QPainter,
        option: Any,
        index: Any,
    ) -> None:
        opt = QStyleOptionViewItem(option)
        highlighted = bool(
            opt.state
            & (
                QStyle.StateFlag.State_Selected
                | QStyle.StateFlag.State_MouseOver
            )
        )
        opt.state &= ~(
            QStyle.StateFlag.State_Selected
            | QStyle.StateFlag.State_MouseOver
        )
        opt.palette.setColor(
            QPalette.ColorRole.Text, QColor(theme.TEXT)
        )
        if highlighted:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.MENU_HOVER))
            rect = QRectF(opt.rect).adjusted(0.0, 0.0, 0.0, 0.0)
            painter.drawRoundedRect(rect, 9.0, 9.0)
            painter.restore()
        super().paint(painter, opt, index)


class StyledComboBox(QComboBox):
    """QComboBox с выпадающим списком в стиле B2 Graphite.

    Штатный контейнер popup — прямоугольный QComboBoxPrivateContainer
    с непрозрачным фоном; здесь он делается прозрачным и обрезается по
    скруглённому контуру, а сам список рисует QSS с рамкой и радиусом.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setItemDelegate(ComboItemDelegate(self))

    def showPopup(self) -> None:
        view = self.view()
        container = view.window()
        if container is not self:
            # Готовим прозрачный контейнер ДО показа: иначе на Windows
            # успевает отрисоваться чёрная подложка над и под списком.
            container.setWindowFlags(
                container.windowFlags()
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.NoDropShadowWindowHint
            )
            container.setAttribute(
                Qt.WidgetAttribute.WA_TranslucentBackground, True
            )
            container.setAutoFillBackground(False)
        super().showPopup()
        view = self.view()
        view.setMouseTracking(True)
        container = view.window()
        if container is self:
            return
        container.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )
        container.setAutoFillBackground(False)
        self._position_popup(container)
        self._apply_popup_mask(container)

    def _position_popup(self, container: QWidget) -> None:
        """Поставить список под полем (или над ним) по его левому краю.

        Fusion по умолчанию накрывает popup само поле выбора; здесь список
        выравнивается по ширине поля и открывается рядом с ним.
        """

        screen = self.screen() or QApplication.primaryScreen()
        top_left = self.mapToGlobal(QPoint(0, 0))
        width = self.width()
        height = container.height()
        x = top_left.x()
        below = top_left.y() + self.height() + COMBO_POPUP_GAP
        above = top_left.y() - height - COMBO_POPUP_GAP
        y = below
        if screen is not None:
            area = screen.availableGeometry()
            space_below = area.bottom() - (top_left.y() + self.height())
            space_above = top_left.y() - area.top()
            if space_below < height and space_above > space_below:
                y = above
            y = max(area.top(), min(y, area.bottom() - height + 1))
            x = max(area.left(), min(x, area.right() - width + 1))
        container.setGeometry(x, y, width, height)

    def _apply_popup_mask(self, container: QWidget) -> None:
        path = _rounded_rect_path(
            container.rect(), theme.RADIUS_POPUP
        )
        if path.isEmpty():
            container.clearMask()
        else:
            container.setMask(
                QRegion(path.toFillPolygon().toPolygon())
            )


class ToggleSwitch(QAbstractButton):
    """Переключатель-пилюля B2 Graphite (как mini-switch в final.css).

    QAbstractButton даёт ``isChecked``/``setChecked``/``toggled``/``clicked``
    и переключение с клавиатуры (Space). Рисуется в ``paintEvent`` по
    текущим токенам темы, поэтому смена темы и акцента применяется сразу.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        checked: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(bool(checked))
        self.setFixedSize(TOGGLE_SWITCH_WIDTH, TOGGLE_SWITCH_HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._knob = 1.0 if self.isChecked() else 0.0
        self._toggle_animation = QVariantAnimation(self)
        self._toggle_animation.setDuration(TOGGLE_ANIM_MS)
        self._toggle_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._toggle_animation.valueChanged.connect(
            self._on_toggle_progress
        )
        self.toggled.connect(self._animate_toggle)

    def _animate_toggle(self, checked: bool) -> None:
        self._toggle_animation.stop()
        self._toggle_animation.setStartValue(float(self._knob))
        self._toggle_animation.setEndValue(1.0 if checked else 0.0)
        self._toggle_animation.start()

    def _on_toggle_progress(self, value: Any) -> None:
        self._knob = float(value)
        self.update()

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        enabled = self.isEnabled()
        checked = self.isChecked()
        hovered = self.underMouse()
        if not enabled:
            track = QColor(theme.SURFACE_ALT)
            border = QColor(theme.BORDER)
            knob = QColor(theme.TEXT_DISABLED)
        elif checked:
            track = QColor(
                theme.ACCENT_HOVER if hovered else theme.ACCENT
            )
            border = QColor(theme.ACCENT)
            knob = QColor(theme.ON_ACCENT)
        else:
            track = QColor(
                theme.SURFACE_HOVER if hovered else theme.SURFACE_ALT
            )
            border = QColor(
                theme.ACCENT if hovered or self.hasFocus() else theme.BORDER_STRONG
            )
            knob = QColor(theme.TEXT_MUTED)
        painter.setPen(QPen(border, 1))
        painter.setBrush(track)
        painter.drawRoundedRect(rect, radius, radius)
        knob_travel = self.width() - 2 * TOGGLE_KNOB_INSET - TOGGLE_KNOB_SIZE
        knob_x = TOGGLE_KNOB_INSET + self._knob * knob_travel
        knob_top = (self.height() - TOGGLE_KNOB_SIZE) / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(knob)
        painter.drawEllipse(
            QRectF(knob_x, knob_top, TOGGLE_KNOB_SIZE, TOGGLE_KNOB_SIZE)
        )
        painter.end()


SEARCH_CLEAR_BUTTON_SIZE = 24


class FocusCursorLineEdit(QLineEdit):
    """Поле ввода: при наведении палец, ``IBeam`` — только в активном поле."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.installEventFilter(self)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if watched is self:
            if event.type() == QEvent.Type.FocusIn:
                self.setCursor(Qt.CursorShape.IBeamCursor)
            elif event.type() == QEvent.Type.FocusOut:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
        return super().eventFilter(watched, event)


class SearchField(QFrame):
    """Общая капсула поиска: лупа, поле ввода и своя SVG-кнопка очистки.

    Крестик — иконка ``x`` из ``assets/icons``, а не системный
    ``setClearButtonEnabled``: так он одинаково выглядит на всех таблицах
    и в диалогах. Капсула показывает фокус и переводит его в поле по клику
    в любом месте; само поле ввода оставляет курсор ``IBeam``.
    """

    def __init__(
        self,
        placeholder: str = "",
        tooltip: str = "",
        parent: QWidget | None = None,
        *,
        object_name: str = "searchInput",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("searchField")
        self.setProperty("focused", False)
        self.setFixedHeight(PLAQUE_HEIGHT)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 4, 0)
        layout.setSpacing(4)

        self.icon_label = QLabel()
        self.icon_label.setObjectName("searchIcon")
        self.icon_label.setFixedSize(16, 16)
        self.icon_label.setPixmap(
            icons.pixmap("search", theme.ICON_MUTED, 14)
        )
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        layout.addWidget(
            self.icon_label, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self.edit = FocusCursorLineEdit()
        self.edit.setObjectName(object_name)
        self.edit.setPlaceholderText(placeholder)
        if tooltip:
            self.edit.setToolTip(tooltip)
        self.edit.setClearButtonEnabled(False)
        self.edit.installEventFilter(self)
        layout.addWidget(self.edit, 1)

        self.clear_button = HoverIconButton(
            tr("common.search_clear"), hover_radius=11.0
        )
        self.clear_button.setObjectName("searchClearButton")
        self.clear_button.set_tinted_icon(
            "x", theme.ICON_TEXT, 12, theme.ICON_DISABLED
        )
        self.clear_button.setFixedSize(
            SEARCH_CLEAR_BUTTON_SIZE, SEARCH_CLEAR_BUTTON_SIZE
        )
        self.clear_button.setAccessibleName(tr("common.search_clear"))
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setVisible(False)
        self.clear_button.clicked.connect(self.clear)
        layout.addWidget(
            self.clear_button, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self.edit.textChanged.connect(self._on_text_changed)
        self.installEventFilter(self)

    def text(self) -> str:
        return self.edit.text()

    def refresh_theme(self) -> None:
        """Обновить иконки после смены темы или акцента."""

        self.icon_label.setPixmap(
            icons.pixmap("search", theme.ICON_MUTED, 14)
        )
        self.clear_button.set_tinted_icon(
            "x", theme.ICON_TEXT, 12, theme.ICON_DISABLED
        )

    def clear(self) -> None:
        self.edit.clear()

    def focus_edit(self) -> None:
        """Перевести фокус в поле и выделить запрос (Ctrl+F в диалогах)."""

        self.edit.setFocus()
        self.edit.selectAll()

    def _on_text_changed(self, text: str) -> None:
        self.clear_button.setVisible(bool(text))

    def _set_focused(self, focused: bool) -> None:
        if bool(self.property("focused")) == focused:
            return
        self.setProperty("focused", focused)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if watched is self.edit:
            if event.type() == QEvent.Type.FocusIn:
                self._set_focused(True)
            elif event.type() == QEvent.Type.FocusOut:
                self._set_focused(False)
            elif (
                event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape
                and self.edit.text()
            ):
                # Первый Esc очищает запрос, не закрывая диалог; второй
                # (при пустом поле) доходит до диалога и закрывает его.
                self.edit.clear()
                return True
        elif watched is self:
            if (
                event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                self.edit.setFocus(Qt.FocusReason.MouseFocusReason)
                return True
        return super().eventFilter(watched, event)


def _rounded_rect_path(rect: Any, radius: float) -> QPainterPath:
    x0, y0 = float(rect.x()), float(rect.y())
    width, height = float(rect.width()), float(rect.height())
    path = QPainterPath()
    if width <= 0 or height <= 0:
        return path
    r = min(float(radius), width / 2, height / 2)
    if r <= 0:
        path.addRect(x0, y0, width, height)
        return path
    x1, y1 = x0 + width, y0 + height
    path.moveTo(x0 + r, y0)
    path.lineTo(x1 - r, y0)
    path.arcTo(QRectF(x1 - 2 * r, y0, 2 * r, 2 * r), 90, -90)
    path.lineTo(x1, y1 - r)
    path.arcTo(QRectF(x1 - 2 * r, y1 - 2 * r, 2 * r, 2 * r), 0, -90)
    path.lineTo(x0 + r, y1)
    path.arcTo(QRectF(x0, y1 - 2 * r, 2 * r, 2 * r), 270, -90)
    path.lineTo(x0, y0 + r)
    path.arcTo(QRectF(x0, y0, 2 * r, 2 * r), 180, -90)
    path.closeSubpath()
    return path


def _top_rounded_path(rect: Any, radius: float) -> QPainterPath:
    """Прямоугольник со скруглёнными только верхними углами (маска заголовка)."""

    path = QPainterPath()
    width = float(rect.width())
    height = float(rect.height())
    if width <= 0 or height <= 0:
        return path
    x0, y0 = float(rect.x()), float(rect.y())
    x1, y1 = x0 + width, y0 + height
    r = min(float(radius), width / 2.0, height / 2.0)
    if r <= 0:
        path.addRect(x0, y0, width, height)
        return path
    path.moveTo(x0, y1)
    path.lineTo(x0, y0 + r)
    path.arcTo(QRectF(x0, y0, 2 * r, 2 * r), 180, -90)
    path.lineTo(x1 - r, y0)
    path.arcTo(QRectF(x1 - 2 * r, y0, 2 * r, 2 * r), 90, -90)
    path.lineTo(x1, y1)
    path.closeSubpath()
    return path


class TableCard(QFrame):
    """Скруглённая карточка таблицы: рамка и клип содержимого по радиусу.

    QTableView рисует header и полосы прокрутки прямоугольными поверх
    QSS-рамки, поэтому таблица кладётся внутрь карточки и маскируется по
    внутреннему скруглённому контуру: бордер и углы остаются ровными.
    """

    def __init__(
        self, table: QWidget, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("tableCard")
        self.table = table
        layout = QVBoxLayout(self)
        # 1 px — под собственную рамку: таблица начинается на внутреннем
        # контуре и не перекрывает линию, нарисованную карточкой.
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        layout.addWidget(table)
        table.installEventFilter(self)
        header_getter = getattr(table, "horizontalHeader", None)
        self._header = (
            header_getter() if callable(header_getter) else None
        )
        if self._header is not None:
            self._header.installEventFilter(self)
        self._apply_mask()

    def paintEvent(self, _event: Any) -> None:
        """Своя рамка с антиалиасингом: на скруглениях линия не тускнеет."""

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(0.0, theme.RADIUS_LG - 0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.fillPath(path, QColor(theme.SURFACE))
        pen = QPen(QColor(theme.BORDER_STRONG), 1.2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(path)
        painter.end()

    def _apply_mask(self) -> None:
        inner = self.table.rect()
        radius = max(0, theme.RADIUS_LG - 1)
        path = _rounded_rect_path(inner, radius)
        if path.isEmpty():
            self.table.clearMask()
        else:
            self.table.setMask(
                QRegion(path.toFillPolygon().toPolygon())
            )
        header = getattr(self, "_header", None)
        if header is not None:
            header_path = _top_rounded_path(header.rect(), radius)
            if header_path.isEmpty():
                header.clearMask()
            else:
                header.setMask(
                    QRegion(header_path.toFillPolygon().toPolygon())
                )

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if watched in (self.table, getattr(self, "_header", None)) and (
            event.type()
            in (QEvent.Type.Resize, QEvent.Type.Show)
        ):
            self._apply_mask()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._apply_mask()


class IconPlaque(QFrame):
    """Капсула, объединяющая круглые иконочные кнопки.

    Общий фон читается как одно целое, а наведение подсвечивает только
    круг под курсором: соседние кнопки не сливаются в одну широкую.
    """

    def __init__(
        self,
        buttons: list[QToolButton],
        parent: QWidget | None = None,
        button_size: int = ROUND_BUTTON_SIZE,
        icon_size: int = BUTTON_ICON_SIZE,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("iconPlaque")
        compact = button_size != ROUND_BUTTON_SIZE
        self.setProperty("compact", compact)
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
            button.setProperty("compact", compact)
            if isinstance(button, HoverIconButton):
                button.set_hover_radius(button_size / 2.0)
            button.setIconSize(QSize(icon_size, icon_size))
            button.setFixedSize(button_size, button_size)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(button)
        self.setFixedHeight(button_size + PLAQUE_PADDING * 2)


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
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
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
        self.setToolTip(tr("app.profiles.chip.accessible", name=name))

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


def _apply_chip_shadow(widget: QWidget) -> None:
    """Мягкая тень под чипом, чтобы он читался поверх строк таблицы."""

    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(FILTER_CHIP_SHADOW_BLUR)
    shadow.setOffset(0, FILTER_CHIP_SHADOW_OFFSET_Y)
    color = QColor(theme.SHADOW)
    color.setAlpha(FILTER_CHIP_SHADOW_ALPHA)
    shadow.setColor(color)
    widget.setGraphicsEffect(shadow)


class FilterChip(QPushButton):
    """Чип фильтра: подпись и счётчик в скруглённой пилюле.

    Подпись и число — отдельные QLabel внутри кнопки, поэтому счётчик
    можно оформить тише подписи, а активный чип подсветить целиком.
    Чип не сжимается: при нехватке ширины его прокручивает полоса фильтров.
    """

    def __init__(self, caption: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.caption = caption
        self.setObjectName("filterChip")
        self.setCheckable(True)
        self.setAccessibleName(caption)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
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
        self._active: bool | None = None
        self._apply_shadow()
        self.set_active(False)

    def _apply_shadow(self) -> None:
        _apply_chip_shadow(self)

    def set_count(self, count: int) -> None:
        text = str(count)
        if self.count_label.text() == text:
            return
        self.count_label.setText(text)
        self.updateGeometry()

    def set_active(self, active: bool) -> None:
        if self.isChecked() != active:
            self.setChecked(active)
        if self._active == active:
            return
        self._active = active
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


class FilterClearChip(QPushButton):
    """Круглый чип с крестиком: сбросить фильтр и скрыть полосу чипов."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("filterClearChip")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("app.filters.clear.tooltip"))
        self.setToolTip(tr("app.filters.clear.tooltip"))
        self.setIcon(icons.icon("x", theme.ICON_TEXT, 14))
        self.setIconSize(QSize(14, 14))
        self.setFixedSize(ROUND_BUTTON_SIZE, ROUND_BUTTON_SIZE)
        self.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        _apply_chip_shadow(self)


class FilterChipScroll(QScrollArea):
    """Горизонтальная прокрутка чипов фильтров без видимой полосы.

    Чипы не сжимаются: когда места не хватает, они уходят за край, а
    достать их можно колесом мыши. Над не переполненной полосой колесо
    не прокручивает ничего.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("filterScroll")
        self.setWidgetResizable(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.viewport().setObjectName("filterViewport")
        self.viewport().setAutoFillBackground(False)
        self._content: QWidget | None = None

    def set_content(self, widget: QWidget) -> None:
        widget.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._content = widget
        self.setWidget(widget)

    def refresh_content(self) -> None:
        """Пересчитать ширину содержимого после смены счётчиков."""

        if self._content is not None:
            self._content.adjustSize()

    def ensure_visible(self, widget: QWidget, margin: int = 12) -> None:
        if self._content is not None:
            self.ensureWidgetVisible(widget, margin, 0)

    def wheelEvent(self, event: Any) -> None:
        bar = self.horizontalScrollBar()
        if bar.maximum() <= bar.minimum():
            event.ignore()
            return
        delta = event.angleDelta().y()
        if not delta:
            delta = event.angleDelta().x()
        if not delta:
            pixel = event.pixelDelta()
            delta = pixel.y() or pixel.x()
        if delta:
            step = round(delta * FILTER_SCROLL_WHEEL_STEP / 120)
            bar.setValue(bar.value() - step)
        event.accept()


class SummaryColumn(QFrame):
    """Колонка сводки: заголовок со счётчиком, подпись и список текстом."""

    def __init__(
        self,
        title: str,
        icon: QIcon,
        subtitle: str,
        empty_text: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("summaryColumn")
        self.setFixedWidth(SUMMARY_COLUMN_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        icon_label = QLabel()
        icon_label.setObjectName("summaryColumnIcon")
        icon_label.setFixedSize(BUTTON_ICON_SIZE, BUTTON_ICON_SIZE)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(icon.pixmap(14, 14))
        self.title_label = QLabel(title)
        self.title_label.setObjectName("summaryColumnTitle")
        self.count_label = QLabel("0")
        self.count_label.setObjectName("summaryColumnCount")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(icon_label)
        head.addWidget(self.title_label)
        head.addStretch(1)
        head.addWidget(self.count_label)
        layout.addLayout(head)

        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("summaryColumnSubtitle")
        layout.addWidget(self.subtitle_label)

        self.list = QListWidget()
        self.list.setObjectName("summaryList")
        self.list.setIconSize(QSize(SUMMARY_ICON_SIZE, SUMMARY_ICON_SIZE))
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(
            QListWidget.SelectionMode.NoSelection
        )
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setVerticalScrollMode(
            QListWidget.ScrollMode.ScrollPerPixel
        )
        self.list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setSpacing(0)
        self.list.setMouseTracking(False)
        layout.addWidget(self.list, 1)

        self.empty_label = QLabel(empty_text)
        self.empty_label.setObjectName("summaryEmpty")
        self.empty_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label, 1)
        self._item_names: list[str] = []
        self._item_targets: list[str] = []
        self._item_keys: list[int] = []
        self._has_items: bool | None = None
        self.set_items([])

    def _apply_rows(
        self,
        names: list[str],
        targets: list[str],
        icons: list[QIcon],
    ) -> None:
        keys = [
            icon.cacheKey() if not icon.isNull() else 0 for icon in icons
        ]
        has_items = bool(names)
        if self._has_items is not None:
            if (
                names == self._item_names
                and targets == self._item_targets
                and keys == self._item_keys
            ):
                return
        scroll = self.list.verticalScrollBar().value()
        count = len(names)
        while self.list.count() > count:
            self.list.takeItem(self.list.count() - 1)
        for index in range(count):
            name = names[index]
            if index < self.list.count():
                item = self.list.item(index)
                if item.text() != name:
                    item.setText(name)
                    item.setToolTip(name)
                old_key = (
                    self._item_keys[index]
                    if index < len(self._item_keys)
                    else None
                )
                if old_key != keys[index]:
                    item.setIcon(icons[index])
            else:
                item = QListWidgetItem(icons[index], name)
                item.setToolTip(name)
                item.setSizeHint(QSize(0, SUMMARY_ROW_HEIGHT))
                self.list.addItem(item)
        self._item_names = names
        self._item_targets = targets
        self._item_keys = keys
        count_text = str(count)
        if self.count_label.text() != count_text:
            self.count_label.setText(count_text)
        if self._has_items != has_items:
            self._has_items = has_items
            self.list.setVisible(has_items)
            self.empty_label.setVisible(not has_items)
        if has_items:
            self.list.verticalScrollBar().setValue(scroll)

    def set_items(self, items: list[tuple[str, QIcon]]) -> None:
        names = [name for name, _icon in items]
        icons = [icon for _name, icon in items]
        self._apply_rows(names, ["" for _ in items], icons)

    def set_entries(
        self,
        entries: list[tuple[str, str]],
        icon_for: Callable[[str], QIcon],
    ) -> None:
        """Заполнить список по парам «имя, цель» с иконками из горячего пути.

        ``icon_for`` не должен обращаться к диску: он берёт готовую иконку из
        LRU или fallback. Настоящие иконки догружает окно idle-таймером.
        """

        names = [name for name, _target in entries]
        targets = [target for _name, target in entries]
        icons = [icon_for(target) for target in targets]
        self._apply_rows(names, targets, icons)

    def set_item_icon(self, row: int, icon: QIcon) -> bool:
        """Обновить иконку одной строки, не перестраивая список."""

        if not (0 <= row < self.list.count()) or row >= len(self._item_keys):
            return False
        key = icon.cacheKey() if not icon.isNull() else 0
        if self._item_keys[row] == key:
            return False
        item = self.list.item(row)
        if item is None:
            return False
        self._item_keys[row] = key
        item.setIcon(icon)
        return True

    def target_at(self, row: int) -> str | None:
        """Цель приложения строки (для фоновой догрузки иконки)."""

        if 0 <= row < len(self._item_targets):
            return self._item_targets[row]
        return None


class HotkeyKeys(QWidget):
    """Сочетание клавиш как ряд отдельных «клавиш»-капсул."""

    def __init__(
        self, sequence: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.sequence = sequence
        self.setObjectName("hotkeyKeys")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        parts = sequence.split("+") if "+" in sequence else [sequence]
        for index, part in enumerate(parts):
            if index:
                plus = QLabel("+")
                plus.setObjectName("hotkeyPlus")
                plus.setAlignment(Qt.AlignmentFlag.AlignCenter)
                layout.addWidget(plus)
            key = QLabel(part)
            key.setObjectName("hotkeyKey")
            key.setAlignment(Qt.AlignmentFlag.AlignCenter)
            key.setMinimumHeight(22)
            layout.addWidget(key)
        layout.addStretch(0)


LOG_TIME_ROLE = int(Qt.ItemDataRole.UserRole) + 1
LOG_LEVEL_ROLE = int(Qt.ItemDataRole.UserRole) + 2


class LogEntryDelegate(QStyledItemDelegate):
    """Строка современного журнала: точка уровня, время и сообщение."""

    ROW_HEIGHT = 28
    DOT_SIZE = 6
    TIME_WIDTH = 58
    LEFT_PAD = 12

    def sizeHint(self, option: Any, index: Any) -> QSize:
        return QSize(0, self.ROW_HEIGHT)

    def paint(self, painter: QPainter, option: Any, index: Any) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(option.rect).adjusted(4.0, 1.5, -4.0, -1.5)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.SURFACE_HOVER))
            painter.drawRoundedRect(rect, 7.0, 7.0)
        level = str(index.data(LOG_LEVEL_ROLE) or "info")
        if level == "error":
            level_color = theme.DANGER
        elif level == "warning":
            level_color = theme.WARNING
        elif level == "success":
            level_color = theme.SUCCESS
        else:
            level_color = theme.ICON_MUTED
        center_y = rect.center().y()
        dot_x = rect.left() + self.LEFT_PAD
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(level_color))
        painter.drawEllipse(
            QRectF(
                dot_x,
                center_y - self.DOT_SIZE / 2.0,
                self.DOT_SIZE,
                self.DOT_SIZE,
            )
        )
        time_font = QFont(option.font)
        time_font.setPointSizeF(8.5)
        time_font.setFamily(theme.MONO_FAMILY.split(",")[0].strip('"'))
        painter.setFont(time_font)
        painter.setPen(QColor(theme.TEXT_MUTED))
        time_rect = QRectF(
            dot_x + self.DOT_SIZE + 8.0,
            rect.top(),
            self.TIME_WIDTH,
            rect.height(),
        )
        painter.drawText(
            time_rect,
            int(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            ),
            str(index.data(LOG_TIME_ROLE) or ""),
        )
        message_font = QFont(option.font)
        message_font.setPointSizeF(9.5)
        painter.setFont(message_font)
        painter.setPen(QColor(level_color if level != "info" else theme.TEXT))
        message_left = time_rect.right() + 6.0
        message_rect = QRectF(
            message_left,
            rect.top(),
            max(10.0, rect.right() - message_left - 6.0),
            rect.height(),
        )
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        metrics = QFontMetrics(message_font)
        painter.drawText(
            message_rect,
            int(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            ),
            metrics.elidedText(
                text, Qt.TextElideMode.ElideRight, int(message_rect.width())
            ),
        )
        painter.restore()


class LogView(QListWidget):
    """Журнал главного окна: список строк с hover-подсветкой и заглушкой."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("logView")
        self.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setUniformItemSizes(True)
        self.setItemDelegate(LogEntryDelegate(self))
        self._placeholder = ""

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.viewport().update()

    def clear_entries(self, placeholder: str = "") -> None:
        self.clear()
        self.set_placeholder(placeholder)

    def _add_row(self, timestamp: str, message: str, level: str) -> None:
        item = QListWidgetItem(message)
        item.setData(LOG_TIME_ROLE, timestamp)
        item.setData(LOG_LEVEL_ROLE, level)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.addItem(item)

    def set_entries(
        self, entries: list[tuple[str, str, str]], placeholder: str = ""
    ) -> None:
        self.clear()
        self.set_placeholder(placeholder)
        for timestamp, message, level in entries:
            self._add_row(timestamp, message, level)
        self.scrollToBottom()

    def append_entry(
        self, timestamp: str, message: str, level: str
    ) -> None:
        self._placeholder = ""
        self._add_row(timestamp, message, level)
        self.scrollToBottom()

    def toPlainText(self) -> str:
        lines: list[str] = []
        for row in range(self.count()):
            item = self.item(row)
            if item is None:
                continue
            lines.append(
                f"[{item.data(LOG_TIME_ROLE)}] {item.text()}"
            )
        return "\n".join(lines)

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        if self.count() == 0 and self._placeholder:
            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            font = QFont(self.font())
            font.setPointSizeF(9.5)
            painter.setFont(font)
            painter.setPen(QColor(theme.TEXT_DISABLED))
            painter.drawText(
                self.viewport().rect(),
                int(Qt.AlignmentFlag.AlignCenter),
                self._placeholder,
            )
            painter.end()


class BusyOverlay(QWidget):
    """Оверлей загрузки поверх таблицы: круговая анимация и причина.

    Полностью закрывает строки непрозрачным фоном, пока идёт скан или
    обновление, и плавно исчезает после завершения. Отрисовка своя, без
    тяжёлых виджетов: дуга поворачивается таймером 16 мс.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("busyOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._angle = 0
        self._message = ""
        self._active = False
        self._hide_after = False
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)
        self._animation = QPropertyAnimation(
            self._opacity, b"opacity", self
        )
        self._animation.setDuration(BUSY_OVERLAY_FADE_MS)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._animation.finished.connect(self._on_fade_finished)
        self._timer = QTimer(self)
        self._timer.setInterval(BUSY_SPINNER_FRAME_MS)
        self._timer.timeout.connect(self._advance)
        self.hide()

    @property
    def active(self) -> bool:
        """Оверлей запрошен показывать (включая затухание)."""

        return self._active

    def message(self) -> str:
        return self._message

    def set_message(self, message: str) -> None:
        text = message or ""
        if text == self._message:
            return
        self._message = text
        if self.isVisible():
            self.update()

    def start(self, message: str | None = None) -> None:
        """Показать оверлей (с плавным появлением) и запустить анимацию."""

        if message is not None:
            self.set_message(message)
        self._active = True
        if not self._timer.isActive():
            self._timer.start()
        if not self.isVisible():
            self._opacity.setOpacity(0.0)
            self.show()
        self.raise_()
        self._fade_to(1.0, hide_after=False)

    def stop(self) -> None:
        """Плавно скрыть оверлей и остановить анимацию."""

        self._active = False
        self._timer.stop()
        if not self.isVisible():
            return
        self._fade_to(0.0, hide_after=True)

    def _fade_to(self, target: float, *, hide_after: bool) -> None:
        self._animation.stop()
        self._hide_after = hide_after
        current = self._opacity.opacity()
        if abs(current - target) < 0.01:
            self._opacity.setOpacity(target)
            if hide_after:
                self.hide()
            return
        self._animation.setStartValue(current)
        self._animation.setEndValue(target)
        self._animation.start()

    def _on_fade_finished(self) -> None:
        if self._hide_after and not self._active:
            self.hide()
            self._opacity.setOpacity(0.0)

    def _advance(self) -> None:
        self._angle = (self._angle + BUSY_SPINNER_STEP_DEG) % 360
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(theme.SURFACE))

        width = self.width()
        height = self.height()
        has_message = bool(self._message)
        center_y = height / 2 - (14 if has_message else 0)
        radius = BUSY_SPINNER_SIZE / 2
        box = QRectF(
            width / 2 - radius,
            center_y - radius,
            BUSY_SPINNER_SIZE,
            BUSY_SPINNER_SIZE,
        )
        track = QPen(
            QColor(theme.BORDER),
            BUSY_SPINNER_WIDTH,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        painter.setPen(track)
        painter.drawEllipse(box)

        arc = QPen(
            QColor(theme.ACCENT),
            BUSY_SPINNER_WIDTH,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        painter.setPen(arc)
        start_angle = int((90 - self._angle) * 16)
        span_angle = int(-BUSY_SPINNER_SWEEP * 16)
        painter.drawArc(box, start_angle, span_angle)

        if has_message:
            painter.setPen(QColor(theme.TEXT_MUTED))
            text_rect = QRectF(
                16,
                center_y + radius + 12,
                max(0, width - 32),
                24,
            )
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                self._message,
            )
        painter.end()


class SummaryPanel(QWidget):
    """Вкладка «Сводка»: две колонки-списка или одно пустое состояние."""

    def __init__(
        self, empty_selection_text: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("summaryPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._notice_label = QLabel("")
        self._notice_label.setObjectName("summaryNotice")
        self._notice_label.setWordWrap(True)
        self._notice_label.setVisible(False)
        layout.addWidget(self._notice_label)
        self._notice_text = ""

        self.empty_label = QLabel(empty_selection_text)
        self.empty_label.setObjectName("summaryEmptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label, 1)

        self.columns = QWidget()
        columns_layout = QHBoxLayout(self.columns)
        columns_layout.setContentsMargins(0, 0, 0, 0)
        columns_layout.setSpacing(SUMMARY_COLUMN_GAP)
        self.open_column = SummaryColumn(
            tr("summary.open.title"),
            icons.icon("play", theme.ICON_RUNNING, 14),
            tr("summary.open.subtitle"),
            tr("dialog.profile.edit.empty_list"),
        )
        self.close_column = SummaryColumn(
            tr("summary.close.title"),
            icons.icon("stop", theme.ICON_DANGER, 14),
            tr("summary.close.subtitle"),
            tr("summary.close.empty"),
        )
        columns_layout.addWidget(self.open_column)
        columns_layout.addWidget(self.close_column)
        columns_layout.addStretch(1)
        layout.addWidget(self.columns, 1)
        self._empty: bool | None = None
        self.set_empty(True)

    def set_notice(self, text: str) -> None:
        """Показать предупреждение о снятой настройкой защите над планом."""

        notice = text.strip()
        if notice == self._notice_text:
            return
        self._notice_text = notice
        self._notice_label.setText(notice)
        self._notice_label.setVisible(bool(notice))

    def set_empty(self, empty: bool) -> None:
        if self._empty == empty:
            return
        self._empty = empty
        self.empty_label.setVisible(empty)
        self.columns.setVisible(not empty)

    def set_plan(
        self,
        open_entries: list[tuple[str, str]],
        close_entries: list[tuple[str, str]],
        *,
        empty_selection: bool,
        icon_for: Callable[[str], QIcon],
    ) -> None:
        if empty_selection:
            self.open_column.set_items([])
            self.close_column.set_items([])
            self.set_empty(True)
            return
        self.set_empty(False)
        self.open_column.set_entries(open_entries, icon_for)
        self.close_column.set_entries(close_entries, icon_for)
