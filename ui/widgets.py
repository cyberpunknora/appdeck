"""Контейнеры командной панели: капсулы с круглыми иконочными кнопками.

Только Qt и визуальные размеры: бизнес-модули сюда не импортируются.
Цвета и состояния задаются QSS темы (``ui/theme.py``) по objectName.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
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
        self.clear_button.setToolTip("Очистить поиск")
        self.clear_button.setAccessibleName("Очистить поиск")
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

    def clear(self) -> None:
        self.edit.clear()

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
        elif watched is self:
            if (
                event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                self.edit.setFocus(Qt.FocusReason.MouseFocusReason)
                return True
        return super().eventFilter(watched, event)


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
        self.setAccessibleName("Сбросить фильтр и скрыть чипы")
        self.setToolTip("Сбросить фильтр и скрыть полосу чипов")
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
            "Откроется",
            icons.icon("play", theme.ICON_RUNNING, 14),
            "При нажатии на СТАРТ",
            "Ничего не выбрано",
        )
        self.close_column = SummaryColumn(
            "Закроется",
            icons.icon("stop", theme.ICON_DANGER, 14),
            "При нажатии на СТОП",
            "Среди выбранных нет запущенных",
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
