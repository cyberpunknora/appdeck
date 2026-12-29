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
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QRegion,
)
from PySide6.QtWidgets import (
    QAbstractButton,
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
# Высота кнопок капсулы профилей совпадает с кнопками второй строки.
PROFILE_CHIP_HEIGHT = 34
PROFILE_DOT_SIZE = 8
FILTER_CHIP_SHADOW_BLUR = 10
FILTER_CHIP_SHADOW_OFFSET_Y = 2
FILTER_CHIP_SHADOW_ALPHA = 150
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


def round_icon_button(icon: QIcon, tooltip: str) -> QToolButton:
    """Круглая кнопка только с иконкой: размеры и вид задаёт QSS."""

    button = QToolButton()
    button.setObjectName("roundIconButton")
    button.setIcon(icon)
    button.setIconSize(QSize(BUTTON_ICON_SIZE, BUTTON_ICON_SIZE))
    button.setFixedSize(ROUND_BUTTON_SIZE, ROUND_BUTTON_SIZE)
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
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
        self._timer.stop()
        if timeout_ms is None:
            timeout_ms = INFO_BAR_TIMEOUTS[severity]
        if timeout_ms > 0:
            self._timer.start(timeout_ms)

    def dismiss(self) -> None:
        self._timer.stop()
        self.setVisible(False)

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
    """Пивоты-вкладки B2: подпись без фона и короткое подчёркивание акцентом."""

    INDICATOR_WIDTH = 14
    INDICATOR_HEIGHT = 3
    INDICATOR_BOTTOM = 4

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Тонкая линия под вкладками вместо рамки QTabWidget::pane.
        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        index = self.currentIndex()
        if index >= 0:
            rect = self.tabRect(index)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.ACCENT))
            x = rect.center().x() - self.INDICATOR_WIDTH / 2
            y = (
                rect.bottom()
                - self.INDICATOR_BOTTOM
                - self.INDICATOR_HEIGHT
                + 1
            )
            painter.drawRoundedRect(
                QRectF(
                    x,
                    y,
                    self.INDICATOR_WIDTH,
                    self.INDICATOR_HEIGHT,
                ),
                1.5,
                1.5,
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
            painter.setBrush(QColor(theme.SURFACE_HOVER))
            rect = QRectF(opt.rect).adjusted(0.0, 0.0, 0.0, 0.0)
            painter.drawRoundedRect(rect, 6.0, 6.0)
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
        super().showPopup()
        view = self.view()
        view.setMouseTracking(True)
        container = view.window()
        if container is self:
            return
        container.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )
        self._apply_popup_mask(container)

    def _apply_popup_mask(self, container: QWidget) -> None:
        path = _rounded_rect_path(
            container.rect(), theme.RADIUS_MD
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
        knob_x = (
            self.width() - TOGGLE_KNOB_INSET - TOGGLE_KNOB_SIZE
            if checked
            else TOGGLE_KNOB_INSET
        )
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

        self.clear_button = QToolButton()
        self.clear_button.setObjectName("searchClearButton")
        self.clear_button.setIcon(
            icons.icon(
                "x",
                theme.ICON_TEXT,
                12,
                disabled_color=theme.ICON_DISABLED,
            )
        )
        self.clear_button.setIconSize(QSize(12, 12))
        self.clear_button.setFixedSize(
            SEARCH_CLEAR_BUTTON_SIZE, SEARCH_CLEAR_BUTTON_SIZE
        )
        self.clear_button.setToolTip(tr("common.search_clear"))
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
        self.clear_button.setIcon(
            icons.icon(
                "x",
                theme.ICON_TEXT,
                12,
                disabled_color=theme.ICON_DISABLED,
            )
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
        self._apply_mask()

    def paintEvent(self, _event: Any) -> None:
        """Своя рамка с антиалиасингом: на скруглениях линия не тускнеет."""

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(0.0, theme.RADIUS_CONTROL - 0.5)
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
        radius = max(0, theme.RADIUS_CONTROL - 1)
        path = _rounded_rect_path(inner, radius)
        if path.isEmpty():
            self.table.clearMask()
        else:
            self.table.setMask(
                QRegion(path.toFillPolygon().toPolygon())
            )

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if watched is self.table and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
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
            button.setCursor(Qt.CursorShape.PointingHandCursor)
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
