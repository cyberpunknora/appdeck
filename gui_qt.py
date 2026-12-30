"""Qt-представление AppDeck.

Здесь только виджеты, модель таблицы и реакция на события контроллера.
Бизнес-логика (что запускать и что закрывать) живёт в controller.py.
Фоновые операции контроллера приходят через queue.Queue, а QTimer
опрашивает её из главного потока: виджеты никогда не трогаются из
фонового потока.
"""

from __future__ import annotations
import i18n
from i18n import tr, trn

import logging
import os
import platform
import queue
import sys
import threading
from urllib.parse import urlencode
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from html import escape as html_escape
from pathlib import Path
from typing import Any, Callable, Iterable

import PySide6

import version

from PySide6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QEasingCurve,
    QEvent,
    QModelIndex,
    QObject,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRegion,
    QShortcut,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionHeader,
    QStyleOptionViewItem,
    QSizePolicy,
    QTableView,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

import autostart
import hotkey
import perf
import shortcut
from app_control import (
    AppInfo,
    OperationResult,
    PlanOverview,
    ProcessSnapshot,
    RunningApplication,
    display_name,
    running_ids_for_snapshot,
)
from controller import (
    AppController,
    COLUMN_WIDTH_DEFAULTS,
    ControllerEvent,
    DEFAULT_PROFILE_CLOSE_MODE,
    DIALOG_SIZE_DEFAULTS,
    LAUNCHER_DEFAULTS,
    MAIN_WINDOW_HEIGHT,
    MAIN_WINDOW_MIN_HEIGHT,
    MAIN_WINDOW_MIN_WIDTH,
    MAIN_WINDOW_WIDTH,
    MAX_DIALOG_SIDE,
    MIN_COLUMN_WIDTH,
    MIN_DIALOG_SIDE,
    ManualAppError,
    PROFILE_CLOSE_MODES,
    PROFILE_COLORS,
    Profile,
    SCAN_SOURCE_DEFAULTS,
    SMALL_COLUMN_WIDTH_DEFAULTS,
    StatusSnapshot,
    sort_apps,
)
from ui import icons, theme
from ui.app_icons import APP_ICON_SIZE, AppIconCache
from ui.widgets import (
    BusyOverlay,
    ElidedLabel,
    FilterChip,
    FilterChipScroll,
    FilterClearChip,
    FocusCursorLineEdit,
    HISTORY_BUTTON_SIZE,
    HISTORY_ICON_SIZE,
    HotkeyKeys,
    HoverIconButton,
    IconPlaque,
    InfoBar,
    LogView,
    PLAQUE_HEIGHT,
    PivotTabBar,
    PROFILE_CHIP_HEIGHT,
    ProfileChip,
    SearchField,
    StyledComboBox,
    SummaryPanel,
    TableCard,
    ToggleSwitch,
    fade_in_window,
    install_popup_fade,
    round_icon_button,
)

LOG = logging.getLogger(__name__)

COLUMN_CHECK = 0
COLUMN_STATUS = 1
COLUMN_NAME = 2
COLUMN_PATH = 3
COLUMN_FILLER = 4

HEADERS = (tr("common.table.header.check"), tr("app.table.header.status"), tr("common.table.header.name"), tr("common.table.header.path"), "")
ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "icons"
APP_ICON_PATH = ASSETS_DIR.parent / "app.ico"
SEARCH_FIELD_WIDTH = 380
COMMAND_BUTTON_HEIGHT = 34
COMMAND_PLAQUE_HEIGHT = COMMAND_BUTTON_HEIGHT + 6
DIALOG_BUTTON_HEIGHT = COMMAND_BUTTON_HEIGHT
DIALOG_CONTENT_MARGINS = (16, 16, 16, 12)
DIALOG_CONTENT_SPACING = 10
DIALOG_FOOTER_SPACING = 8
CHECK_COLUMN_WIDTH = COLUMN_WIDTH_DEFAULTS["check"]
ICON_PRELOAD_BUDGET_MS = 7.0
ICON_PRELOAD_INTERVAL_MS = 0
# Осознанный размер онбординга: 720×740 (мин. 600×640) — 2×2 карточки
# знакомства и 4 карточки источников помещаются с воздухом, при этом окно
# не выходит за рабочую область 1080p при масштабе 125% (1536×864).
FIRST_RUN_SIZE = (720, 740)
FIRST_RUN_MIN_SIZE = (600, 640)
FIRST_RUN_MARGINS = (64, 40, 64, 32)
FIRST_RUN_FEATURE_OPTIONS = (
    (
        "checkbox-checked",
        theme.ACCENT,
        tr("first_run.welcome.feature1.title"),
        tr("first_run.welcome.point1"),
    ),
    (
        "play",
        theme.ICON_RUNNING,
        tr("first_run.welcome.feature2.title"),
        tr("first_run.welcome.point2"),
    ),
    (
        "stop",
        theme.ICON_DANGER,
        tr("first_run.welcome.feature3.title"),
        tr("first_run.welcome.point3"),
    ),
    (
        "settings",
        theme.ACCENT,
        tr("first_run.welcome.feature4.title"),
        tr("first_run.welcome.point4"),
    ),
)
FIRST_RUN_SOURCE_OPTIONS = (
    ("shortcuts", tr("first_run.source.shortcuts"), tr("first_run.source.shortcuts.hint")),
    ("registry", tr("first_run.source.registry"), tr("first_run.source.registry.hint")),
    ("uwp", tr("first_run.source.uwp"), tr("first_run.source.uwp.hint")),
    (
        "portable",
        tr("first_run.source.portable"),
        tr("first_run.source.portable.hint"),
    ),
)
FIRST_RUN_LANGUAGE_OPTIONS = (
    ("ru", tr("first_run.language.ru"), tr("first_run.language.ru.hint")),
    ("en", tr("first_run.language.en"), tr("first_run.language.en.hint")),
    ("zh", tr("first_run.language.zh"), tr("first_run.language.zh.hint")),
)
FIRST_RUN_LANGUAGE_FLAGS = {"ru": "flag-ru", "en": "flag-us", "zh": "flag-zh"}
FIRST_RUN_THEME_OPTIONS = (
    ("dark", tr("first_run.theme.dark"), tr("first_run.theme.dark.hint")),
    ("light", tr("first_run.theme.light"), tr("first_run.theme.light.hint")),
)
FIRST_RUN_STEPS = 4
FIRST_RUN_DOT_SIZE = 8
FIRST_RUN_DOT_GAP = 8
FIRST_RUN_CARD_MARGINS = (18, 12, 18, 12)
FIRST_RUN_HINT_INDENT = 22
FIRST_RUN_START_HEIGHT = 44
FIRST_RUN_START_MIN_WIDTH = 180
FIRST_RUN_BACK_MIN_WIDTH = 110
FIRST_RUN_TRANSITION_MS = 140

# Ключи ui.dialog_sizes (значения-умолчания — в storage через controller).
DIALOG_SETTINGS = "settings"
DIALOG_PROFILE_EDITOR = "profile_editor"
DIALOG_PROFILE_PICKER = "profile_picker"
DIALOG_RUNNING_APPS = "running_apps"
DIALOG_HELP = "help"
BUG_REPORT_URL = version.ISSUES_URL
BUG_REPORT_LOG_LINES = 50
COLUMN_WIDTH_SAVE_DELAY_MS = 500
SORT_SAVE_DELAY_MS = 200
SORT_APPLY_DEBOUNCE_MS = 60
SELECTION_SAVE_DELAY_MS = 250
SEARCH_DEBOUNCE_MS = 140
EVENT_POLL_INTERVAL_MS = 16
SNAPSHOT_ACTIVE_INTERVAL_MS = 3000
SNAPSHOT_BACKGROUND_INTERVAL_MS = 12000
# Idle-прогрев иконок видимых строк: 1–3 штуки за тик не дольше ~4 мс.
ICON_PREWARM_INTERVAL_MS = 0
ICON_PREWARM_MAX_BATCH = 3
ICON_PREWARM_BUDGET_MS = 4.0
# Протяжка с зажатой ЛКМ у края таблицы: автопрокрутка идёт по таймеру,
# не дожидаясь следующего движения мыши, и по пикселям (ScrollPerPixel).
DRAG_SCROLL_INTERVAL_MS = 16
DRAG_SCROLL_MARGIN = 44
DRAG_SCROLL_MAX_STEP = 16
# Автопрокрутка стартует только после реального движения с зажатой ЛКМ:
# обычный клик у края таблицу не сдвигает.
DRAG_SCROLL_START_DISTANCE = 6
# Кнопка «•••» живёт в правой части ячейки названия.
MORE_BUTTON_WIDTH = 30
MORE_DOT_SIZE = 3
MORE_DOT_STEP = 5
# Иконка приложения перед названием: отступ 12 px от края колонки,
# мягкая плашка под иконкой и зазор 8 px до текста (B2 Graphite).
NAME_CELL_PADDING = 12
APP_ICON_GAP = 8
APP_ICON_SLOT = APP_ICON_SIZE + APP_ICON_GAP
MAIN_TABLE_ROW_HEIGHT = 31
TABLE_HEADER_HEIGHT = 30

CELL_TOOLTIPS = {
    COLUMN_STATUS: tr("app.table.cell.status.tooltip"),
    COLUMN_NAME: tr("app.table.cell.name.tooltip"),
    COLUMN_PATH: tr("app.table.cell.path.tooltip"),
}

SORT_HINT = (
    tr("common.sort_hint")
)

HEADER_TOOLTIPS = {
    COLUMN_CHECK: tr("app.table.header.check.tooltip"),
    COLUMN_STATUS: tr("app.table.header.status.tooltip"),
    COLUMN_NAME: tr("app.table.header.name.tooltip"),
    COLUMN_PATH: tr("app.table.header.path.tooltip"),
}

# Колонки с сортировкой и ключи ui.sort.
SORT_COLUMN_KEYS = {
    COLUMN_CHECK: "check",
    COLUMN_STATUS: "status",
    COLUMN_NAME: "name",
    COLUMN_PATH: "path",
}
SORT_KEY_COLUMNS = {key: column for column, key in SORT_COLUMN_KEYS.items()}
SORT_DEFAULTS = {"key": "name", "descending": True}

# «Состояние» — активные статусы по центру ячейки, «•••» — кнопка меню
# действий в правом краю ячейки названия. Отдельной колонки действий нет.
ACTION_ICON_SIZE = 20
ACTION_SPACING = 2
ACTION_CELL_PADDING = 4
ACTION_STEP = ACTION_ICON_SIZE + ACTION_SPACING


def icon_column_width(count: int) -> int:
    """Ширина колонки-ряда под ``count`` иконок (0 — колонка пуста)."""

    if count <= 0:
        return 0
    return ACTION_CELL_PADDING * 2 + count * ACTION_STEP

APP_ROLE = int(Qt.ItemDataRole.UserRole) + 1
RUNNING_ROLE = APP_ROLE + 1
BUSY_ROLE = APP_ROLE + 2
SELECTED_ROLE = APP_ROLE + 3

ICON_TEXT = theme.ICON_TEXT
ICON_MUTED = theme.ICON_MUTED
ICON_DISABLED = theme.ICON_DISABLED
ICON_FAVORITE = theme.ICON_FAVORITE
ICON_HIDDEN = theme.ICON_HIDDEN
ICON_LOCK = theme.ICON_LOCK
ICON_ADMIN = theme.ICON_ADMIN
ICON_RUNNING = theme.ICON_RUNNING
RUNNING_TEXT = theme.RUNNING_TEXT
ICON_DANGER = theme.ICON_DANGER
ICON_RENAME = theme.ICON_RENAME
ICON_HOVER_BG = theme.ICON_HOVER_BG
SELECTION_BG = theme.SELECTION_BG
HOVER_ROW_BG = theme.HOVER_ROW_BG
GRID_LINE = theme.GRID_LINE
# Галочка строки: размер; положение — ровно по центру ячейки.
CHECK_BOX_SIZE = 16
CHECK_BOX_RADIUS = 4
CHECK_BOX_BORDER = 1.5
CHECK_MARK_WIDTH = 1.8
SELECTION_STRIP_WIDTH = 4


def paint_check_box(
    painter: QPainter,
    box: QRect,
    *,
    checked: bool,
    hovered: bool = False,
    hover_progress: float | None = None,
    enabled: bool = True,
) -> None:
    """Кастомный чекбокс B2 Graphite: 16 px, радиус 4, заливка акцентом."""

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if not enabled:
        painter.setOpacity(0.4)
    progress = (
        (1.0 if hovered else 0.0)
        if hover_progress is None
        else max(0.0, min(1.0, float(hover_progress)))
    )
    rect = QRectF(box).adjusted(
        CHECK_BOX_BORDER / 2,
        CHECK_BOX_BORDER / 2,
        -CHECK_BOX_BORDER / 2,
        -CHECK_BOX_BORDER / 2,
    )
    if checked:
        border = QColor(theme.ACCENT)
        painter.setBrush(border)
    else:
        base_border = QColor(theme.BORDER_STRONG)
        accent = QColor(theme.ACCENT)
        border = QColor(
            int(
                base_border.red()
                + (accent.red() - base_border.red()) * progress
            ),
            int(
                base_border.green()
                + (accent.green() - base_border.green()) * progress
            ),
            int(
                base_border.blue()
                + (accent.blue() - base_border.blue()) * progress
            ),
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(border, CHECK_BOX_BORDER))
    painter.drawRoundedRect(rect, CHECK_BOX_RADIUS, CHECK_BOX_RADIUS)
    if checked:
        mark = QPen(QColor(theme.ON_ACCENT), CHECK_MARK_WIDTH)
        mark.setCapStyle(Qt.PenCapStyle.RoundCap)
        mark.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(mark)
        x = box.left()
        y = box.top()
        w = box.width()
        h = box.height()
        path = QPainterPath()
        path.moveTo(x + 0.22 * w, y + 0.52 * h)
        path.lineTo(x + 0.42 * w, y + 0.72 * h)
        path.lineTo(x + 0.78 * w, y + 0.30 * h)
        painter.drawPath(path)
    painter.restore()


def paint_selection_strip(
    painter: QPainter,
    view: QTableView,
    option: Any,
    index: QModelIndex,
    selected_role: int,
) -> None:
    """Полоса выделения слева: 4 px, скруглённые концы, непрерывна у группы."""

    model = index.model()
    if model is None:
        return
    row = index.row()
    row_count = model.rowCount()
    column = index.column()

    def selected_at(other: int) -> bool:
        if other < 0 or other >= row_count:
            return False
        return bool(
            model.index(other, column).data(selected_role)
        )

    above = selected_at(row - 1)
    below = selected_at(row + 1)
    rect = option.rect
    radius = SELECTION_STRIP_WIDTH / 2
    top = rect.top() - (radius if above else 0)
    bottom = rect.top() + rect.height() + (radius if below else 0)
    painter.save()
    painter.setClipRect(rect)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.ACCENT))
    painter.drawRoundedRect(
        QRectF(rect.left(), top, SELECTION_STRIP_WIDTH, bottom - top),
        radius,
        radius,
    )
    painter.restore()
NAME_EDITOR_OBJECT = "inlineRenameEditor"

# Массовые статусы в ПКМ-меню по отмеченным строкам. Ключ, подпись когда
# статус включён не у всех, подпись когда включён у всех, иконка и цвет.
# Порядок фиксирован: избранное, скрытие, защита, админ-запуск.
MASS_STATUS_ACTIONS = (
    (
        "favorite",
        tr("app.action.favorite.add"),
        tr("app.status.favorite.remove"),
        "star",
        ICON_FAVORITE,
    ),
    ("hidden", tr("app.action.hidden.hide"), tr("app.action.hidden.show"), "eye-off", ICON_HIDDEN),
    ("locked", tr("app.action.lock.lock"), tr("app.action.lock.unlock"), "lock", ICON_LOCK),
    (
        "run_as_admin",
        tr("app.action.admin.enable_tooltip"),
        tr("app.action.admin.disable"),
        "shield",
        ICON_ADMIN,
    ),
)
# Активное состояние зеркального переключателя рисуется закрашенной
# цветной иконкой, неактивное — полой приглушённой.
FILLED_STATUS_ICONS = {
    "star": "star-filled",
    "eye-off": "eye-off-filled",
    "lock": "lock-filled",
    "shield": "shield-filled",
    "pencil": "pencil-filled",
}
# Сколько шагов истории статусов хранится для кнопок «Назад»/«Вперёд».
HISTORY_LIMIT = 50

# Нижняя панель: постоянный нижний бар в потоке и два pop-up поверх таблицы
# (чипы фильтров и карточка «Сводка / Журнал»). Pop-up'ы не сжимают таблицу.
PLAN_UPDATE_DELAY_MS = 275
PLAN_EMPTY_SELECTION_WARNING = (
    tr("summary.empty_selection")
)
SECURITY_SUMMARY_NOTICE = (
    tr("summary.security_notice")
)
BOTTOM_BAR_HEIGHT = 44
BOTTOM_BAR_SIDE_PADDING = 20
TABLE_SIDE_MARGIN = 12
SECONDARY_BUTTON_HEIGHT = 30
DETAILS_POPUP_HEIGHT = 200
DETAILS_POPUP_GAP = 16
DETAILS_POPUP_SIDE_INSET = 16
DETAILS_HEAD_HEIGHT = 36
DETAILS_HEAD_MARGINS = (12, 0, 6, 0)
DETAILS_BODY_MARGINS = (16, 10, 16, 14)
DETAILS_POPUP_SHADOW_PAD = 12
POPUP_ANIMATION_MS = 170
DETAILS_AGE_UPDATE_MS = 30_000

# Полоса фильтров-чипов — pop-up над нижним баром (или над карточкой
# «Журнал / Сводка»). Чипы не сжимаются, а прокручиваются колесом мыши;
# крестик-чип слева сбрасывает фильтр и скрывает полосу.
FILTER_CHIP_HEIGHT = 30
FILTER_DOCK_PADDING_X = 12
FILTER_DOCK_PADDING_Y = 6
FILTER_DOCK_CLEAR_GAP = 6
FILTER_DOCK_GAP = 4
FILTER_DOCK_HEIGHT = FILTER_CHIP_HEIGHT + 2 * FILTER_DOCK_PADDING_Y
FILTER_DEFINITIONS = (
    ("all", tr("app.filters.chip.all")),
    ("running", tr("app.filters.chip.running")),
    ("favorite", tr("app.filters.chip.favorite")),
    ("system", tr("app.filters.chip.system")),
    ("protected", tr("app.filters.chip.protected")),
    ("admin", tr("app.filters.chip.admin")),
    ("hidden", tr("app.filters.chip.hidden")),
)

# Фиксированный набор горячих клавиш (S8): показывается в справке и
# настройках, переназначения пока нет. Порядок — от частых к остальным.
HOTKEY_ENTRIES: tuple[tuple[str, str], ...] = (
    ("Ctrl+Z", tr("hotkeys.undo")),
    ("Ctrl+Y", tr("hotkeys.redo")),
    ("Ctrl+F", tr("hotkeys.search")),
    ("Esc", tr("hotkeys.escape")),
    ("F2", tr("hotkeys.rename")),
    ("Enter", tr("hotkeys.start")),
    ("F5", tr("hotkeys.refresh")),
    ("Space", tr("hotkeys.toggle")),
    ("Ctrl+A", tr("hotkeys.select_all")),
    ("F1", tr("hotkeys.help")),
    ("Ctrl+,", tr("hotkeys.settings")),
    ("Ctrl+Alt+Space", tr("hotkeys.global_toggle")),
    ("Ctrl+L", tr("hotkeys.locked")),
    ("Ctrl+H", tr("hotkeys.hidden")),
    ("Ctrl+Shift+A", tr("hotkeys.admin")),
    ("Delete", tr("hotkeys.remove")),
)

# Капсула профилей и редактор. Палитра цветов профиля — из controller
# (хранится в settings.json); здесь только оформление.
PROFILE_ACCENT = theme.PROFILE_ACCENT
PROFILE_ERROR = theme.PROFILE_ERROR
PROFILE_NAME_MAX_LENGTH = 80

# Таблицы редактора профиля: те же колонки-выбор, иконка приложения 16 px,
# строки 28 px и разделители, что у основной таблицы.
PROFILE_TABLE_CHECK = 0
PROFILE_TABLE_NAME = 1
PROFILE_TABLE_PATH = 2
PROFILE_TABLE_FILLER = 3
PROFILE_TABLE_HEADERS = (tr("common.table.header.check"), tr("common.table.header.name"), tr("common.table.header.path"), "")
PROFILE_CLOSE_MODE_LABELS: tuple[tuple[str, str], ...] = (
    ("all_others", tr("dialog.profile.edit.mode.all_others")),
    ("selected", tr("dialog.profile.edit.mode.selected")),
    ("all_except", tr("dialog.profile.edit.mode.all_except")),
    ("none", tr("dialog.profile.edit.mode.none")),
)
PROFILE_TABLE_ROW_HEIGHT = 28
# Единая стандартизированная ширина колонки «Выбор» во всех таблицах:
# в будущем заголовок заменится чекбоксом, поэтому колонка уже основной.
PROFILE_TABLE_CHECK_WIDTH = CHECK_COLUMN_WIDTH
PROFILE_SORT_COLUMN_KEYS = {
    PROFILE_TABLE_CHECK: "check",
    PROFILE_TABLE_NAME: "name",
    PROFILE_TABLE_PATH: "path",
}
PROFILE_SORT_KEY_COLUMNS = {
    key: column for column, key in PROFILE_SORT_COLUMN_KEYS.items()
}
PROFILE_SORT_DEFAULTS = {"key": "name", "descending": True}
PROFILE_APP_ROLE = int(Qt.ItemDataRole.UserRole) + 20
PROFILE_CHECKED_ROLE = PROFILE_APP_ROLE + 1
PROFILE_EXCLUDED_ROLE = PROFILE_CHECKED_ROLE + 1

# Таблица «Из запущенных и окон» повторяет таблицы выбора профиля:
# галочка, приложение с иконкой, путь и заголовок окна.
RUNNING_TABLE_CHECK = 0
RUNNING_TABLE_NAME = 1
RUNNING_TABLE_PATH = 2
RUNNING_TABLE_WINDOW = 3
RUNNING_TABLE_FILLER = 4
RUNNING_TABLE_HEADERS = (tr("common.table.header.check"), tr("common.table.header.name"), tr("common.table.header.path"), tr("common.table.header.window"), "")
RUNNING_SORT_COLUMN_KEYS = {
    RUNNING_TABLE_CHECK: "check",
    RUNNING_TABLE_NAME: "name",
    RUNNING_TABLE_PATH: "path",
    RUNNING_TABLE_WINDOW: "window",
}
RUNNING_SORT_DEFAULTS = {"key": "name", "descending": True}
RUNNING_ITEM_ROLE = int(Qt.ItemDataRole.UserRole) + 30
RUNNING_CHECKED_ROLE = RUNNING_ITEM_ROLE + 1
RUNNING_EXCLUDED_ROLE = RUNNING_CHECKED_ROLE + 1


def running_app_key(application: RunningApplication) -> str:
    """Стабильный ключ строки запущенного приложения (exe + аргументы)."""

    path = os.path.normcase(os.path.abspath(application.exe))
    return path + "\x1e" + "\x1f".join(application.args)


def status_aggregate(apps: Iterable[AppInfo], key: str) -> str:
    """Агрегат статуса по выбранным приложениям: all, partial или none.

    Для ``locked`` системно защищённые записи не считаются: снять их
    защиту нельзя, поэтому кнопка «Защита» работает только с остальными.
    """

    items = list(apps)
    if key == "locked":
        items = [app for app in items if not app.protected]
    if not items:
        return "none"
    enabled = sum(1 for app in items if bool(getattr(app, key, False)))
    if enabled == len(items):
        return "all"
    return "partial" if enabled else "none"


def _plural(count: int, one: str, few: str, many: str) -> str:
    """Русская форма слова для числа: 1 минуту, 2 минуты, 5 минут."""

    if count % 10 == 1 and count % 100 != 11:
        return one
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return few
    return many


def refresh_age_text(
    moment: datetime | None, now: datetime | None = None
) -> str:
    """Подпись у кнопки обновления: «обновлено только что / N минут назад»."""

    if moment is None:
        return tr("app.refresh.never")
    if now is None:
        now = datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=now.tzinfo or timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=moment.tzinfo)

    seconds = max(0, int((now - moment).total_seconds()))
    if seconds < 60:
        return tr("app.refresh.just_now")

    minutes = seconds // 60
    if minutes < 60:
        return trn("app.refresh.minutes", minutes, minutes=minutes)

    hours = seconds // 3600
    if hours < 24:
        return trn("app.refresh.hours", hours, hours=hours)

    days = seconds // 86400
    return trn("app.refresh.days", days, days=days)


def refresh_age_value(
    moment: datetime | None, now: datetime | None = None
) -> str:
    """Возраст кэша без слова «обновлено»: для подсказки обновления."""

    if moment is None:
        return tr("app.refresh.never")
    if now is None:
        now = datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=now.tzinfo or timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=moment.tzinfo)

    seconds = max(0, int((now - moment).total_seconds()))
    if seconds < 60:
        return tr("app.refresh_short.just_now")
    minutes = seconds // 60
    if minutes < 60:
        return trn("app.refresh_short.minutes", minutes, minutes=minutes)
    hours = seconds // 3600
    if hours < 24:
        return trn("app.refresh_short.hours", hours, hours=hours)
    days = seconds // 86400
    return trn("app.refresh_short.days", days, days=days)


def refresh_tooltip(moment: datetime | None) -> str:
    """Точное локальное время обновления для tooltip."""

    if moment is None:
        return tr("app.refresh.tooltip.unknown")
    local = moment.astimezone() if moment.tzinfo else moment
    return tr(
        "app.refresh.tooltip.updated",
        date=f"{local:%d.%m.%Y %H:%M:%S}",
    )


def app_status_text(app: AppInfo, is_running: bool) -> str:
    """Текст колонки «Статусы» для tooltip и доступности."""

    parts: list[str] = []
    if is_running:
        parts.append(tr("app.status_text.running"))
    if app.favorite:
        parts.append("★")
    if app.hidden:
        parts.append(tr("app.status_text.hidden"))
    if app.is_protected:
        parts.append("🔒")
    if app.run_as_admin:
        parts.append(tr("app.status_text.admin"))
    return " ".join(parts) or "—"


@dataclass(frozen=True)
class RowAction:
    """Иконка в колонке «Состояние» или кнопка меню «⋯».

    ``color`` — цвет активного статуса; None — обычное действие, рисуется
    серым. ``enabled`` — можно ли нажать.
    """

    key: str
    icon: str
    tooltip: str
    color: str | None = None
    enabled: bool = True
    destructive: bool = False
    label: str = ""


def filled_status_icon(icon: str) -> str:
    """Закрашенный вариант иконки статуса для активного переключателя."""

    return FILLED_STATUS_ICONS.get(icon, icon)


def app_more_action() -> RowAction:
    """Единственная кнопка колонки «⋯»: открыть меню действий строки."""

    return RowAction("more", "more", tr("app.status.more"))


def app_status_actions(app: AppInfo, is_running: bool) -> list[RowAction]:
    """Активные статусы строки — то, что показывается в колонке «Статусы».

    Порядок: стоп, избранное/скрытое, защита, админ, переименование.
    Избранное и скрытие взаимоисключающие, поэтому одновременно в ряду не
    встречаются. Карандаш в конце ряда означает, что у приложения есть
    пользовательское имя; нажатие снова открывает редактор, а исчезает он
    только после сброса имени.
    """

    statuses: list[RowAction] = []

    if is_running:
        statuses.append(
            RowAction(
                "close",
                "stop",
                (
                    tr("app.status.close.protected")
                    if app.is_protected
                    else tr("app.status.close")
                ),
                color=ICON_RUNNING,
                enabled=not app.is_protected,
            )
        )
    if app.favorite:
        statuses.append(
            RowAction(
                "favorite",
                "star-filled",
                tr("app.status.favorite.remove"),
                color=ICON_FAVORITE,
            )
        )
    if app.hidden:
        statuses.append(
            RowAction(
                "hidden",
                "eye-off-filled",
                tr("app.status.hidden.show"),
                color=ICON_HIDDEN,
            )
        )
    if app.is_protected:
        statuses.append(
            RowAction(
                "locked",
                "lock-filled",
                _lock_tooltip(app),
                color=ICON_LOCK,
                enabled=not app.protected,
            )
        )
    if app.run_as_admin:
        statuses.append(
            RowAction(
                "run_as_admin",
                "shield-filled",
                tr("app.status.admin.toggle"),
                color=ICON_ADMIN,
            )
        )
    if app.custom_name:
        statuses.append(
            RowAction(
                "rename",
                "pencil-filled",
                tr("app.status.rename.reset"),
                color=ICON_RENAME,
            )
        )
    return statuses


def location_available(app: AppInfo) -> bool:
    """Можно ли открыть папку с файлом приложения в проводнике.

    UWP и ярлыки из ``shell:AppsFolder`` не имеют обычного пути: папку
    такого приложения показать нельзя, поэтому иконка не выводится.
    """

    return _location_available((app.target or "").strip())


@lru_cache(maxsize=2048)
def _location_available(target: str) -> bool:
    if not target or target.casefold().startswith("shell:") or "::{" in target:
        return False
    try:
        return Path(target).parent.is_dir()
    except OSError:
        return False


def app_row_actions(app: AppInfo, is_running: bool) -> list[RowAction]:
    """Действия строки для меню «⋯» и по правому клику.

    Порядок: запуск или закрытие | статусы (избранное, скрытие, замок,
    админ, переименование) | открытие расположения, удаление. Статусы —
    зеркальные переключатели: активный пункт снимает статус, неактивный
    включает. Системно защищённый замок не предлагается снять.
    """

    actions: list[RowAction] = []
    if is_running:
        actions.append(
            RowAction(
                "close",
                "stop",
                (
                    tr("app.action.close.protected")
                    if app.is_protected
                    else tr("app.action.close")
                ),
                enabled=not app.is_protected,
            )
        )
    else:
        actions.append(RowAction("launch", "play", tr("app.action.launch")))

    favorite = bool(app.favorite)
    actions.append(
        RowAction(
            "favorite",
            "star-filled" if favorite else "star",
            tr("app.status.favorite.remove") if favorite else tr("app.action.favorite.add"),
            color=ICON_FAVORITE if favorite else ICON_MUTED,
            label=(
                tr("app.status.favorite.remove")
                if favorite
                else tr("app.action.favorite.add")
            ),
        )
    )

    hidden = bool(app.hidden)
    actions.append(
        RowAction(
            "hidden",
            "eye-off-filled" if hidden else "eye-off",
            tr("app.status.hidden.show") if hidden else tr("app.action.hidden.hide_tooltip"),
            color=ICON_HIDDEN if hidden else ICON_MUTED,
            label=tr("app.action.hidden.show") if hidden else tr("app.action.hidden.hide"),
        )
    )

    if not app.protected:
        locked = bool(app.locked)
        actions.append(
            RowAction(
                "locked",
                "lock-filled" if locked else "lock",
                _lock_tooltip(app),
                color=ICON_LOCK if locked else ICON_MUTED,
                label=tr("app.action.lock.unlock") if locked else tr("app.action.lock.lock"),
            )
        )

    admin = bool(app.run_as_admin)
    actions.append(
        RowAction(
            "run_as_admin",
            "shield-filled" if admin else "shield",
            (
                tr("app.status.admin.toggle")
                if admin
                else tr("app.action.admin.enable_tooltip")
            ),
            color=ICON_ADMIN if admin else ICON_MUTED,
            label=(
                tr("app.action.admin.disable")
                if admin
                else tr("app.action.admin.enable_tooltip")
            ),
        )
    )

    custom = bool(app.custom_name)
    actions.append(
        RowAction(
            "rename",
            "pencil-filled" if custom else "pencil",
            tr("app.status.rename.reset") if custom else tr("app.action.rename"),
            color=ICON_RENAME if custom else ICON_MUTED,
            label=tr("app.status.rename.reset") if custom else tr("app.action.rename"),
        )
    )

    if location_available(app):
        actions.append(
            RowAction("open_location", "folder", tr("app.action.open_location"))
        )
    if app.source == "manual" and not app.is_protected:
        actions.append(
            RowAction(
                "remove",
                "trash",
                tr("app.action.remove"),
                destructive=True,
            )
        )
    return actions


def mass_row_actions(
    apps: Iterable[AppInfo],
    running_ids: set[str],
) -> list[RowAction]:
    """Действия ПКМ-меню для нескольких отмеченных приложений.

    Статус выставляется всем сразу: если он уже включён у всех, пункт
    снимает его, иначе включает недостающим — частичное состояние
    добирается до полного, а не сбрасывается.
    """

    items = list(apps)
    if len(items) < 2:
        return []

    actions: list[RowAction] = []
    launchable = [app for app in items if app.id not in running_ids]
    stoppable = [
        app
        for app in items
        if app.id in running_ids and not app.is_protected
    ]
    if launchable:
        actions.append(
            RowAction(
                "launch",
                "play",
                tr("app.action.mass.launch", count=len(launchable)),
            )
        )
    if stoppable:
        actions.append(
            RowAction(
                "close",
                "stop",
                tr("app.action.mass.close", count=len(stoppable)),
            )
        )

    for key, off_label, on_label, icon, color in MASS_STATUS_ACTIONS:
        targets = items
        if key == "locked":
            targets = [app for app in items if not app.protected]
            if not targets:
                continue
        active = status_aggregate(targets, key) == "all"
        label = on_label if active else off_label
        actions.append(
            RowAction(
                key,
                filled_status_icon(icon) if active else icon,
                label,
                color=color if active else ICON_MUTED,
                label=label,
            )
        )

    actions.append(
        RowAction(
            "clear_selection",
            "x",
            tr("common.clear_selection.tooltip", count=len(items)),
            destructive=False,
        )
    )
    return actions


_MENU_RUN_KEYS = frozenset({"launch", "close"})
_MENU_STATUS_KEYS = frozenset(
    {"favorite", "hidden", "locked", "run_as_admin", "rename"}
)


def _menu_action_group(key: str) -> str:
    if key in _MENU_RUN_KEYS:
        return "run"
    if key in _MENU_STATUS_KEYS:
        return "status"
    if key in ("open_location", "remove"):
        return "actions"
    return "other"


def action_icon_color(
    action: RowAction,
    *,
    enabled: bool,
    highlighted: bool,
    active_hover: bool,
) -> str:
    """Цвет иконки: статусы цветные всегда, действия — при внимании.

    ``highlighted`` — строка выбрана или под курсором. Без этого обычные
    действия бледные, чтобы ряд не перетягивал внимание со статусов.
    """

    if not enabled:
        return ICON_DISABLED
    if action.color is not None:
        return action.color
    if not highlighted:
        return ICON_DISABLED
    if active_hover and action.destructive:
        return ICON_DANGER
    return ICON_TEXT


def _lock_tooltip(app: AppInfo) -> str:
    if app.protected:
        return tr("app.status.lock.protected")
    if app.locked:
        return tr("app.status.lock.unlock")
    return tr("app.status.lock.lock")


def center_dialog_on_screen(dialog: QDialog) -> None:
    """Поставить диалог по центру экрана, не выходя за его рабочую область."""

    screen = dialog.screen() or QApplication.primaryScreen()
    if screen is None:
        return
    area = screen.availableGeometry()
    width = min(max(dialog.width(), dialog.minimumWidth()), area.width())
    height = min(max(dialog.height(), dialog.minimumHeight()), area.height())
    dialog.resize(width, height)
    dialog.move(
        area.x() + (area.width() - width) // 2,
        area.y() + (area.height() - height) // 2,
    )


def apply_dialog_size(
    dialog: QDialog, sizes: Any, key: str
) -> None:
    """Применить сохранённый размер диалога или умолчание для ключа."""

    default_width, default_height = DIALOG_SIZE_DEFAULTS.get(
        key, DIALOG_SIZE_DEFAULTS[DIALOG_SETTINGS]
    )
    width, height = default_width, default_height
    if isinstance(sizes, dict):
        raw = sizes.get(key)
        if isinstance(raw, (list, tuple)) and len(raw) == 2:
            raw_width, raw_height = raw
            if type(raw_width) is int and type(raw_height) is int:
                width = min(
                    max(raw_width, MIN_DIALOG_SIDE), MAX_DIALOG_SIDE
                )
                height = min(
                    max(raw_height, MIN_DIALOG_SIDE), MAX_DIALOG_SIDE
                )
    dialog.resize(width, height)


def dialog_normal_size(dialog: QDialog) -> tuple[int, int]:
    """Ширина и высота диалога без учёта разворачивания на весь экран."""

    normal = dialog.normalGeometry()
    width = normal.width() or dialog.width()
    height = normal.height() or dialog.height()
    return width, height


def build_dialog_layout(
    dialog: QDialog, *, spacing: int = DIALOG_CONTENT_SPACING
) -> QVBoxLayout:
    """Общий каркас содержимого диалога: поля и шаг одинаковы везде."""

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(*DIALOG_CONTENT_MARGINS)
    layout.setSpacing(spacing)
    return layout


def build_dialog_footer(
    layout: QVBoxLayout, leading: Iterable[QWidget] = ()
) -> QHBoxLayout:
    """Общий футер диалога: кнопки действий справа, ведущие — слева."""

    footer = QHBoxLayout()
    footer.setSpacing(DIALOG_FOOTER_SPACING)
    for widget in leading:
        footer.addWidget(widget)
    footer.addStretch(1)
    layout.addLayout(footer)
    return footer


def make_dialog_card() -> tuple[QFrame, QVBoxLayout]:
    """Карточка-секция диалога в едином стиле B2 Graphite."""

    card = QFrame()
    card.setObjectName("dialogCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(8)
    return card, layout


def make_switch_row(
    label_text: str,
    switch: ToggleSwitch,
    *,
    hint_text: str = "",
    tooltip: str = "",
) -> QWidget:
    """Строка настройки: подпись слева, переключатель справа."""

    row = QWidget()
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(0, 2, 0, 2)
    row_layout.setSpacing(12)
    text_layout = QVBoxLayout()
    text_layout.setContentsMargins(0, 0, 0, 0)
    text_layout.setSpacing(2)
    label = QLabel(label_text)
    label.setWordWrap(True)
    if tooltip:
        label.setToolTip(tooltip)
        switch.setToolTip(tooltip)
    text_layout.addWidget(label)
    if hint_text:
        hint = QLabel(hint_text)
        hint.setObjectName("settingsHint")
        hint.setWordWrap(True)
        text_layout.addWidget(hint)
    row_layout.addLayout(text_layout, 1)
    row_layout.addWidget(
        switch, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
    )
    return row


def set_dialog_tab_order(*widgets: QWidget) -> None:
    """Явный Tab-порядок диалога (включая focus-виджеты внутри капсул)."""

    ordered = [widget for widget in widgets if widget is not None]
    for first, second in zip(ordered, ordered[1:]):
        QWidget.setTabOrder(first, second)


def tray_icon() -> QIcon:
    """Значок трея: мультиразмерный app.ico, иначе рисованный акцентный."""

    if APP_ICON_PATH.is_file():
        app_icon = QIcon(str(APP_ICON_PATH))
        if not app_icon.isNull():
            return app_icon
    size = 32
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), 8, 8)
        icons.icon("app", theme.ON_ACCENT, 18).paint(
            painter, QRect(7, 7, 18, 18)
        )
    finally:
        painter.end()
    return QIcon(pixmap)


def profile_dot_icon(color: str, size: int = 14) -> QIcon:
    """Цветная точка профиля для пункта меню трея."""

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        inset = 2.0
        painter.drawEllipse(
            QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
        )
    finally:
        painter.end()
    return QIcon(pixmap)


def style_popup_menu(menu: QMenu) -> QMenu:
    """Скруглённое popup-меню B2: прозрачный фон под QSS border-radius."""

    # На Windows без FramelessWindowHint/NoDropShadowWindowHint углы окна
    # меню остаются непрозрачными и из-под скругления торчат чёрные углы.
    menu.setWindowFlags(
        menu.windowFlags()
        | Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.NoDropShadowWindowHint
    )
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    menu.setAutoFillBackground(False)
    install_popup_fade(menu)
    return menu


def dialog_button(
    text: str,
    *,
    primary: bool = False,
    icon: QIcon | None = None,
    tooltip: str = "",
    object_name: str = "",
) -> QPushButton:
    """Кнопка диалога единой высоты с курсором-пальцем."""

    button = QPushButton(text)
    if object_name:
        button.setObjectName(object_name)
    elif primary:
        button.setObjectName("primary")
    else:
        button.setObjectName("dialogButton")
    if icon is not None:
        button.setIcon(icon)
        button.setIconSize(QSize(14, 14))
    if tooltip:
        button.setToolTip(tooltip)
    button.setFixedHeight(DIALOG_BUTTON_HEIGHT)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def apply_pointing_cursors(root: QWidget) -> None:
    """Курсор-палец на кнопках, капсулах-переключателях и комбобоксах."""

    for widget in root.findChildren(QWidget):
        if isinstance(widget, (QPushButton, QToolButton, QComboBox)) and not (
            isinstance(widget, QCheckBox)
        ):
            widget.setCursor(Qt.CursorShape.PointingHandCursor)


CHECK_HEADER_ICON_SIZE = 15


@lru_cache(maxsize=1)
def check_header_icon() -> QIcon:
    """Нейтральная иконка чекбокса для заголовка колонки «Выбор»."""

    return icons.icon("checkbox", ICON_MUTED, CHECK_HEADER_ICON_SIZE)


class EmptyStateLabel(QLabel):
    """Пустое состояние таблицы: иконка в круге, заголовок и подсказка."""

    ICON_CIRCLE = 44
    ICON_GLYPH = 20
    TEXT_MAX_WIDTH = 360

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        lines = self.text().split("\n")
        title = lines[0] if lines else ""
        body = "\n".join(lines[1:]) if len(lines) > 1 else ""
        width = min(max(180, rect.width() - 64), self.TEXT_MAX_WIDTH)
        title_font = QFont(self.font())
        title_font.setPointSizeF(10.5)
        title_font.setWeight(QFont.Weight.DemiBold)
        body_font = QFont(self.font())
        body_font.setPointSizeF(9.5)
        title_metrics = QFontMetrics(title_font)
        body_metrics = QFontMetrics(body_font)
        flags = (
            Qt.AlignmentFlag.AlignHCenter
            | Qt.AlignmentFlag.AlignTop
            | Qt.TextFlag.TextWordWrap
        )
        title_rect = (
            title_metrics.boundingRect(
                QRect(0, 0, width, 10000), Qt.TextFlag.TextWordWrap, title
            )
            if title
            else QRect()
        )
        body_rect = (
            body_metrics.boundingRect(
                QRect(0, 0, width, 10000), Qt.TextFlag.TextWordWrap, body
            )
            if body
            else QRect()
        )
        gap = 12
        text_gap = 6 if title and body else 0
        total = (
            self.ICON_CIRCLE
            + gap
            + (title_rect.height() if title else 0)
            + text_gap
            + (body_rect.height() if body else 0)
        )
        y = max(8, (rect.height() - total) // 2)
        cx = rect.center().x()
        circle = QRectF(
            cx - self.ICON_CIRCLE / 2, y, self.ICON_CIRCLE, self.ICON_CIRCLE
        )
        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.setBrush(QColor(theme.SURFACE))
        painter.drawEllipse(circle)
        pixmap = icons.pixmap("search", theme.ICON_MUTED, self.ICON_GLYPH)
        ratio = pixmap.devicePixelRatio() or 1.0
        glyph_w = pixmap.width() / ratio
        glyph_h = pixmap.height() / ratio
        painter.drawPixmap(
            QPoint(
                round(cx - glyph_w / 2),
                round(y + self.ICON_CIRCLE / 2 - glyph_h / 2),
            ),
            pixmap,
        )
        y += self.ICON_CIRCLE + gap
        if title:
            painter.setFont(title_font)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(
                QRect(round(cx - width / 2), y, width, title_rect.height()),
                flags,
                title,
            )
            y += title_rect.height() + text_gap
        if body:
            painter.setFont(body_font)
            painter.setPen(QColor(theme.TEXT_MUTED))
            painter.drawText(
                QRect(round(cx - width / 2), y, width, body_rect.height()),
                flags,
                body,
            )
        painter.end()


def align_table_scrollbars(view: QTableView) -> None:
    """Вертикальный скроллбар на всю высоту таблицы, от самого верха.

    Заголовок занимает ширину viewport (без полосы скроллбара), чтобы
    Stretch-заглушка не получала лишние 12 px и не появлялась горизонтальная
    прокрутка при помещающихся колонках. Сама полоса прокрутки идёт от
    верхнего края таблицы до нижнего, а не начинается под заголовком.
    """

    if getattr(view, "_aligning_scrollbars", False):
        return
    header = view.horizontalHeader()
    vbar = view.verticalScrollBar()
    viewport = view.viewport()
    view._aligning_scrollbars = True
    try:
        if header is not None and not header.isHidden():
            height = header.height()
            if header.width() != viewport.width():
                header.setGeometry(0, 0, viewport.width(), height)
        if vbar is not None:
            height = max(0, view.height())
            container = vbar.parentWidget()
            if container is not None and container is not view:
                # Qt6 держит скроллбар внутри qt_scrollarea_vcontainer:
                # растягиваем контейнер на всю высоту таблицы, полоса — в (0, 0).
                container.setGeometry(
                    view.width() - container.width(),
                    0,
                    container.width(),
                    height,
                )
                vbar.setGeometry(0, 0, container.width(), height)
            else:
                vbar.setGeometry(
                    view.width() - vbar.width(),
                    0,
                    vbar.width(),
                    height,
                )
    finally:
        view._aligning_scrollbars = False


class CenteredCheckHeader(QHeaderView):
    """Заголовок в стиле B2: чекбокс по центру, шеврон сортировки у текста."""

    SORT_ICON_SIZE = 12
    TEXT_PADDING = 6

    def __init__(
        self,
        orientation: Qt.Orientation = Qt.Orientation.Horizontal,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(orientation, parent)
        self.check_column = 0
        self._hover_section = -1
        self.setMouseTracking(True)

    def _header_text(self, logical_index: int) -> str:
        model = self.model()
        if model is None:
            return ""
        value = model.headerData(
            logical_index,
            Qt.Orientation.Horizontal,
            Qt.ItemDataRole.DisplayRole,
        )
        return str(value) if value is not None else ""

    def _paint_sort_chevron(
        self, painter: QPainter, rect: QRect, logical_index: int
    ) -> None:
        if (
            not self.isSortIndicatorShown()
            or self.sortIndicatorSection() != logical_index
            or self.isSectionHidden(logical_index)
        ):
            return
        text = self._header_text(logical_index)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        name = (
            "chevron-down"
            if self.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
            else "chevron-up"
        )
        pixmap = icons.pixmap(name, ICON_MUTED, self.SORT_ICON_SIZE)
        ratio = pixmap.devicePixelRatio() or 1.0
        width = pixmap.width() / ratio
        height = pixmap.height() / ratio
        if text:
            x = (
                rect.left()
                + self.TEXT_PADDING
                + metrics.horizontalAdvance(text)
                + 4
            )
            if x + width > rect.right():
                return
        else:
            x = rect.center().x() - width / 2
        painter.drawPixmap(
            QPoint(
                round(x),
                round(rect.center().y() - height / 2),
            ),
            pixmap,
        )

    def _has_visible_after(self, logical_index: int) -> bool:
        for index in range(logical_index + 1, self.count()):
            if not self.isSectionHidden(index):
                return True
        return False

    def paintSection(
        self, painter: QPainter, rect: QRect, logicalIndex: int
    ) -> None:
        painter.save()
        hovered = self._hover_section == logicalIndex
        painter.fillRect(
            rect,
            QColor(theme.SURFACE_HOVER if hovered else theme.SURFACE_ALT),
        )
        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.drawLine(
            rect.left(), rect.bottom(), rect.right(), rect.bottom()
        )
        # Разделитель после «Выбор» не рисуем: вместе с «Состоянием» это
        # одна визуальная группа.
        if (
            logicalIndex != self.check_column
            and self._has_visible_after(logicalIndex)
        ):
            painter.setPen(QPen(QColor(theme.GRID_LINE), 1))
            painter.drawLine(
                rect.right(), rect.top(), rect.right(), rect.bottom()
            )

        text = self._header_text(logicalIndex)
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        text_width = metrics.horizontalAdvance(text) if text else 0
        show_chevron = (
            self.isSortIndicatorShown()
            and self.sortIndicatorSection() == logicalIndex
            and not self.isSectionHidden(logicalIndex)
        )
        chevron_pixmap = None
        chevron_width = 0.0
        chevron_height = 0.0
        if show_chevron:
            name = (
                "chevron-down"
                if self.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
                else "chevron-up"
            )
            chevron_pixmap = icons.pixmap(
                name, ICON_MUTED, self.SORT_ICON_SIZE
            )
            ratio = chevron_pixmap.devicePixelRatio() or 1.0
            chevron_width = chevron_pixmap.width() / ratio
            chevron_height = chevron_pixmap.height() / ratio
        gap = 4.0 if text and show_chevron else 0.0
        total = text_width + gap + chevron_width
        x = rect.center().x() - total / 2.0
        if text:
            painter.setPen(
                QColor(theme.TEXT if hovered else theme.TEXT_MUTED)
            )
            text_rect = QRectF(
                x, float(rect.top()), float(text_width), float(rect.height())
            )
            painter.drawText(
                text_rect,
                int(
                    Qt.AlignmentFlag.AlignLeft
                    | Qt.AlignmentFlag.AlignVCenter
                ),
                text,
            )
            x += text_width + gap
        if chevron_pixmap is not None:
            painter.drawPixmap(
                QPoint(
                    round(x),
                    round(rect.center().y() - chevron_height / 2.0),
                ),
                chevron_pixmap,
            )
        painter.restore()

    def mouseMoveEvent(self, event: Any) -> None:
        section = self.logicalIndexAt(event.position().toPoint())
        if section != self._hover_section:
            self._hover_section = section
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        if self._hover_section != -1:
            self._hover_section = -1
            self.viewport().update()
        super().leaveEvent(event)


class CenteredDialog(QDialog):
    """Модальный диалог, который при первом показе центрируется на экране."""

    initial_focus_widget: QWidget | None = None

    def showEvent(self, event: Any) -> None:
        if not getattr(self, "_centered_once", False):
            self._centered_once = True
            center_dialog_on_screen(self)
        super().showEvent(event)
        fade_in_window(self)
        if (
            not getattr(self, "_initial_focus_done", False)
            and self.initial_focus_widget is not None
        ):
            self._initial_focus_done = True
            self.initial_focus_widget.setFocus(
                Qt.FocusReason.OtherFocusReason
            )


class ChoiceCard(QFrame):
    """Кликабельная карточка с галочкой: клик в любом месте переключает.

    Для групп с одним выбором ``radio=True``: повторный клик не снимает
    отметку, переключение выполняет владелец группы.
    """

    def __init__(
        self,
        caption: str,
        hint_text: str = "",
        *,
        checked: bool = False,
        radio: bool = False,
        flag_icon: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("choiceCard")
        self.setProperty("selected", bool(checked))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._radio = radio

        self.checkbox = QCheckBox(caption)
        self.checkbox.setObjectName("firstRunSource")
        if flag_icon:
            self.checkbox.setIcon(icons.icon(flag_icon, theme.TEXT, 24))
            self.checkbox.setIconSize(QSize(24, 24))
        self.checkbox.setChecked(bool(checked))
        # Клик по галочке не должен обрабатываться дважды: карточка ловит
        # нажатие целиком, а галочка только показывает состояние.
        self.checkbox.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.checkbox.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.checkbox.toggled.connect(self._sync_selected)

        if hint_text:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(*FIRST_RUN_CARD_MARGINS)
            layout.setSpacing(2)
            layout.addWidget(self.checkbox)
            hint = QLabel(hint_text)
            hint.setObjectName("firstRunSourceHint")
            hint.setContentsMargins(FIRST_RUN_HINT_INDENT, 0, 0, 0)
            hint.setWordWrap(True)
            layout.addWidget(hint)
        else:
            layout = QHBoxLayout(self)
            layout.setContentsMargins(*FIRST_RUN_CARD_MARGINS)
            layout.setSpacing(0)
            layout.addWidget(
                self.checkbox, 0, Qt.AlignmentFlag.AlignVCenter
            )

    def isChecked(self) -> bool:
        return self.checkbox.isChecked()

    def setChecked(self, checked: bool) -> None:
        self.checkbox.setChecked(bool(checked))

    def _sync_selected(self, checked: bool) -> None:
        self.setProperty("selected", bool(checked))
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)

    def toggle(self) -> None:
        if self._radio:
            if not self.checkbox.isChecked():
                self.checkbox.setChecked(True)
        else:
            self.checkbox.setChecked(not self.checkbox.isChecked())

    def mouseReleaseEvent(self, event: Any) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.toggle()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: Any) -> None:
        if event.key() in (
            Qt.Key.Key_Space,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            self.toggle()
            event.accept()
            return
        super().keyPressEvent(event)


class WizardDots(QWidget):
    """Точки прогресса шагов онбординга."""

    def __init__(self, count: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._count = max(1, count)
        self._current = 0
        self.setFixedSize(
            self._count * FIRST_RUN_DOT_SIZE
            + (self._count - 1) * FIRST_RUN_DOT_GAP,
            FIRST_RUN_DOT_SIZE,
        )

    def set_current(self, index: int) -> None:
        if index != self._current:
            self._current = index
            self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(self._count):
            color = (
                theme.ACCENT if index == self._current else theme.BORDER_STRONG
            )
            painter.setBrush(QColor(color))
            x = index * (FIRST_RUN_DOT_SIZE + FIRST_RUN_DOT_GAP)
            painter.drawEllipse(x, 0, FIRST_RUN_DOT_SIZE, FIRST_RUN_DOT_SIZE)
        painter.end()


class FirstRunWindow(CenteredDialog):
    """Многошаговый экран первого запуска.

    Шаги: знакомство → язык и тема (заглушки выбора, сохраняются в
    settings) → источники сканирования. Внизу «Назад»/«Далее», на
    последнем шаге — «Начать». Закрытие окна отменяет запуск.
    """

    def __init__(
        self,
        sources: dict[str, Any] | None = None,
        parent: QWidget | None = None,
        *,
        ui: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        ui_values = ui if isinstance(ui, dict) else {}
        application = QApplication.instance()
        if application is not None:
            theme.apply(
                application,
                ui_values.get("theme", "dark"),
                ui_values.get("accent", "mono"),
            )
            refresh_theme()
        self.setWindowTitle(tr("app.window_title"))
        self.setObjectName("firstRunWindow")
        self.setModal(True)
        self.resize(*FIRST_RUN_SIZE)
        self.setMinimumSize(*FIRST_RUN_MIN_SIZE)
        resolved_language = i18n.resolve_language(
            ui_values.get("language", "system")
        )
        self._language = (
            resolved_language
            if resolved_language in dict(
                (key, True) for key, _cap, _hint in FIRST_RUN_LANGUAGE_OPTIONS
            )
            else resolved_language
        )
        self._theme_choice = (
            ui_values.get("theme")
            if ui_values.get("theme") in dict(
                (key, True) for key, _cap, _hint in FIRST_RUN_THEME_OPTIONS
            )
            else "dark"
        )
        self.current_step = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*FIRST_RUN_MARGINS)
        layout.setSpacing(0)

        self.step_stack = QStackedWidget()
        self.step_stack.setObjectName("firstRunStack")
        self._stack_opacity = QGraphicsOpacityEffect(self.step_stack)
        self._stack_opacity.setOpacity(1.0)
        self.step_stack.setGraphicsEffect(self._stack_opacity)
        self._transition = QPropertyAnimation(
            self._stack_opacity, b"opacity", self
        )
        self._transition.setDuration(FIRST_RUN_TRANSITION_MS)
        self._transition.setEasingCurve(QEasingCurve.Type.OutCubic)
        layout.addWidget(self.step_stack, 1)

        self._pending_sources = dict(sources) if isinstance(sources, dict) else {}
        self.language_page = self._build_language_page()
        self.welcome_page = self._build_welcome_page()
        self.appearance_page = self._build_appearance_page()
        self.sources_page = self._build_sources_page(self._pending_sources)
        for page in (
            self.language_page,
            self.welcome_page,
            self.appearance_page,
            self.sources_page,
        ):
            self.step_stack.addWidget(page)

        dots_row = QHBoxLayout()
        dots_row.addStretch(1)
        self.step_dots = WizardDots(FIRST_RUN_STEPS)
        dots_row.addWidget(self.step_dots)
        dots_row.addStretch(1)
        layout.addSpacing(18)
        layout.addLayout(dots_row)
        layout.addSpacing(18)

        footer = QHBoxLayout()
        footer.setSpacing(DIALOG_FOOTER_SPACING)
        self.back_button = QPushButton(tr("first_run.back"))
        self.back_button.setObjectName("firstRunBack")
        self.back_button.setFixedHeight(FIRST_RUN_START_HEIGHT)
        self.back_button.setMinimumWidth(FIRST_RUN_BACK_MIN_WIDTH)
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self._on_back)
        footer.addWidget(self.back_button)
        footer.addStretch(1)

        self.next_button = QPushButton(tr("first_run.next"))
        self.next_button.setObjectName("firstRunStart")
        self.next_button.setFixedHeight(FIRST_RUN_START_HEIGHT)
        self.next_button.setMinimumWidth(FIRST_RUN_START_MIN_WIDTH)
        self.next_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_button.clicked.connect(self._on_next)
        footer.addWidget(self.next_button)

        self.start_button = QPushButton(tr("first_run.start"))
        self.start_button.setObjectName("firstRunStart")
        self.start_button.setFixedHeight(FIRST_RUN_START_HEIGHT)
        self.start_button.setMinimumWidth(FIRST_RUN_START_MIN_WIDTH)
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.accept)
        footer.addWidget(self.start_button)
        layout.addLayout(footer)
        apply_pointing_cursors(self)
        self._go_to_step(0, animate=False)

    @staticmethod
    def _new_page() -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setObjectName("firstRunPage")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        return page, page_layout

    @staticmethod
    def _centered_label(text: str, object_name: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName(object_name)
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        label.setWordWrap(True)
        return label

    def _build_language_page(self) -> QWidget:
        page, page_layout = self._new_page()
        page_layout.addStretch(1)
        page_layout.addWidget(
            self._centered_label(
                tr("first_run.language.title"), "firstRunTitle"
            )
        )
        page_layout.addSpacing(8)
        page_layout.addWidget(
            self._centered_label(
                tr("first_run.language.subtitle"), "firstRunSubtitle"
            )
        )
        page_layout.addSpacing(26)

        self.language_cards: dict[str, ChoiceCard] = {}
        language_row = QHBoxLayout()
        language_row.setSpacing(10)
        for key, caption, hint_text in FIRST_RUN_LANGUAGE_OPTIONS:
            card = ChoiceCard(
                caption,
                hint_text,
                checked=key == self._language,
                radio=True,
                flag_icon=FIRST_RUN_LANGUAGE_FLAGS.get(key, ""),
            )
            card.checkbox.toggled.connect(
                lambda checked, group="language", choice=key: (
                    self._on_radio_toggled(group, choice, checked)
                )
            )
            self.language_cards[key] = card
            language_row.addWidget(card, 1)
        page_layout.addLayout(language_row)
        page_layout.addStretch(1)
        return page

    def _build_welcome_page(self) -> QWidget:
        page, page_layout = self._new_page()
        page_layout.addStretch(1)
        page_layout.addWidget(
            self._centered_label(
                tr("first_run.title"), "firstRunTitle"
            )
        )
        page_layout.addSpacing(8)
        page_layout.addWidget(
            self._centered_label(
                tr("first_run.welcome.subtitle"),
                "firstRunSubtitle",
            )
        )
        page_layout.addSpacing(26)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for index, (icon_name, color, title, text) in enumerate(
            FIRST_RUN_FEATURE_OPTIONS
        ):
            card = QFrame()
            card.setObjectName("featureCard")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(16, 14, 16, 14)
            card_layout.setSpacing(12)

            badge = QLabel()
            badge.setObjectName("featureIcon")
            badge.setFixedSize(36, 36)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if icon_name == "checkbox-checked":
                badge.setPixmap(
                    icons.checked_box_pixmap(
                        theme.ACCENT, theme.ON_ACCENT, 20
                    )
                )
            else:
                badge.setPixmap(icons.pixmap(icon_name, color, 18))
            card_layout.addWidget(
                badge, 0, Qt.AlignmentFlag.AlignTop
            )

            text_layout = QVBoxLayout()
            text_layout.setContentsMargins(0, 0, 0, 0)
            text_layout.setSpacing(3)
            title_label = QLabel(title)
            title_label.setObjectName("featureTitle")
            title_label.setWordWrap(True)
            description = QLabel(text)
            description.setObjectName("featureText")
            description.setWordWrap(True)
            text_layout.addWidget(title_label)
            text_layout.addWidget(description)
            text_layout.addStretch(1)
            card_layout.addLayout(text_layout, 1)
            grid.addWidget(card, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        page_layout.addLayout(grid)
        page_layout.addStretch(1)
        return page

    def _build_appearance_page(self) -> QWidget:
        page, page_layout = self._new_page()
        page_layout.addStretch(1)
        page_layout.addWidget(
            self._centered_label(tr("first_run.appearance.title"), "firstRunTitle")
        )
        page_layout.addSpacing(8)
        page_layout.addWidget(
            self._centered_label(
                tr("first_run.appearance.subtitle"),
                "firstRunSubtitle",
            )
        )
        page_layout.addSpacing(26)

        theme_title = QLabel(tr("first_run.appearance.theme"))
        theme_title.setObjectName("firstRunSection")
        page_layout.addWidget(theme_title)
        page_layout.addSpacing(8)
        self.theme_cards: dict[str, ChoiceCard] = {}
        theme_row = QHBoxLayout()
        theme_row.setSpacing(10)
        for key, caption, _hint_text in FIRST_RUN_THEME_OPTIONS:
            card = ChoiceCard(
                caption,
                "",
                checked=key == self._theme_choice,
                radio=True,
            )
            card.checkbox.toggled.connect(
                lambda checked, group="theme", choice=key: (
                    self._on_radio_toggled(group, choice, checked)
                )
            )
            self.theme_cards[key] = card
            theme_row.addWidget(card, 1)
        page_layout.addLayout(theme_row)
        page_layout.addSpacing(22)

        note = QLabel(tr("first_run.appearance.note"))
        note.setObjectName("firstRunNote")
        note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        note.setWordWrap(True)
        page_layout.addWidget(note)
        page_layout.addStretch(1)
        return page

    def _build_sources_page(
        self, sources: dict[str, Any] | None
    ) -> QWidget:
        page, page_layout = self._new_page()
        page_layout.addStretch(1)
        page_layout.addWidget(
            self._centered_label(tr("first_run.sources.title"), "firstRunTitle")
        )
        page_layout.addSpacing(8)
        page_layout.addWidget(
            self._centered_label(
                tr("first_run.subtitle"),
                "firstRunSubtitle",
            )
        )
        page_layout.addSpacing(22)

        chosen = sources if isinstance(sources, dict) else {}
        self.source_cards: dict[str, ChoiceCard] = {}
        self.source_checkboxes: dict[str, QCheckBox] = {}
        for key, caption, hint_text in FIRST_RUN_SOURCE_OPTIONS:
            card = ChoiceCard(
                caption,
                hint_text,
                checked=bool(
                    chosen.get(key, SCAN_SOURCE_DEFAULTS.get(key, True))
                ),
            )
            self.source_cards[key] = card
            self.source_checkboxes[key] = card.checkbox
            page_layout.addWidget(card)
            page_layout.addSpacing(10)

        note = QLabel(tr("first_run.note"))
        note.setObjectName("firstRunNote")
        note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        note.setWordWrap(True)
        page_layout.addSpacing(4)
        page_layout.addWidget(note)
        page_layout.addStretch(1)
        return page

    def _on_radio_toggled(
        self, group: str, key: str, checked: bool
    ) -> None:
        if not checked:
            return
        cards = self.language_cards if group == "language" else self.theme_cards
        language_changed = False
        if group == "language":
            language_changed = key != self._language
            self._language = key
        else:
            self._theme_choice = key
        for other_key, card in cards.items():
            if other_key != key and card.isChecked():
                card.setChecked(False)
        if language_changed:
            # Язык применяется сразу: приветствие и остальные шаги
            # перерисовываются на выбранном языке.
            i18n.set_language(key)
            refresh_texts()
            self._rebuild_pages()

    def _rebuild_pages(self) -> None:
        """Пересобрать страницы мастера после смены языка."""

        if hasattr(self, "source_checkboxes"):
            self._pending_sources = self.sources()
        for attr in (
            "language_page",
            "welcome_page",
            "appearance_page",
            "sources_page",
        ):
            page = getattr(self, attr, None)
            if page is not None:
                self.step_stack.removeWidget(page)
                page.deleteLater()
        self.setWindowTitle(tr("app.window_title"))
        self.back_button.setText(tr("first_run.back"))
        self.next_button.setText(tr("first_run.next"))
        self.start_button.setText(tr("first_run.start"))
        self.language_page = self._build_language_page()
        self.welcome_page = self._build_welcome_page()
        self.appearance_page = self._build_appearance_page()
        self.sources_page = self._build_sources_page(self._pending_sources)
        for page in (
            self.language_page,
            self.welcome_page,
            self.appearance_page,
            self.sources_page,
        ):
            self.step_stack.addWidget(page)
        self._go_to_step(self.current_step, animate=False)
        apply_pointing_cursors(self)

    def _go_to_step(self, index: int, *, animate: bool = True) -> None:
        index = max(0, min(FIRST_RUN_STEPS - 1, index))
        self.current_step = index
        self.step_stack.setCurrentIndex(index)
        self.step_dots.set_current(index)
        self.back_button.setVisible(index > 0)
        self.next_button.setVisible(index < FIRST_RUN_STEPS - 1)
        self.start_button.setVisible(index == FIRST_RUN_STEPS - 1)
        if animate:
            self._transition.stop()
            self._stack_opacity.setOpacity(0.35)
            self._transition.setStartValue(0.35)
            self._transition.setEndValue(1.0)
            self._transition.start()
        else:
            self._stack_opacity.setOpacity(1.0)

    def _on_back(self) -> None:
        self._go_to_step(self.current_step - 1)

    def _on_next(self) -> None:
        self._go_to_step(self.current_step + 1)

    def sources(self) -> dict[str, bool]:
        """Выбранные источники сканирования (ключи как в settings.json)."""

        return {
            key: checkbox.isChecked()
            for key, checkbox in self.source_checkboxes.items()
        }

    def language(self) -> str:
        return self._language

    def theme_choice(self) -> str:
        return self._theme_choice

    def appearance(self) -> dict[str, str]:
        return {"language": self._language, "theme": self._theme_choice}


class FieldFocusDismisser(QObject):
    """Клик мимо поля в диалоге снимает с него фокус в пользу цели."""

    def __init__(
        self,
        root: QWidget,
        field: QWidget,
        target: QWidget,
        *,
        edit: QWidget | None = None,
    ) -> None:
        super().__init__(root)
        self.root = root
        self.field = field
        self.edit = edit if edit is not None else field
        self.target = target
        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and self.root.isVisible()
            and self.edit.hasFocus()
            and (watched is self.root or self.root.isAncestorOf(watched))
            and not (
                watched is self.field
                or self.field.isAncestorOf(watched)
            )
        ):
            self.target.setFocus()
        return False


class RunningAppsDialog(CenteredDialog):
    """Модальное окно выбора приложений из запущенных процессов и окон.

    Ничего не решает: показывает список, отдаёт отмеченные записи callback
    и закрывается. Таблица — та же, что в пикере профиля и в основной
    таблице: галочки, протяжка ЛКМ, сортировка по заголовкам, ширины
    колонок перетаскиванием. Уже добавленные строки приглушены и не
    отмечаются. Список перечитывается кнопкой «Обновить список» или F5:
    новые окна появляются, не закрывая диалог. Добавлением в apps.json
    занимается контроллер.
    """

    def __init__(
        self,
        parent: QWidget | None,
        load: Callable[[], list[RunningApplication]],
        is_listed: Callable[[str, tuple[str, ...]], bool],
        on_add: Callable[[list[RunningApplication]], list[str]],
        *,
        icon_cache: AppIconCache | None = None,
        column_widths: dict[str, int] | None = None,
        on_column_widths: Callable[[dict[str, int]], None] | None = None,
        show_path: bool = True,
        show_checkboxes: bool = True,
        load_in_background: bool = False,
    ) -> None:
        super().__init__(parent)
        self.load = load
        self.is_listed = is_listed
        self.on_add = on_add
        self._load_in_background = bool(load_in_background)
        self._loading = False
        self._load_queue: queue.Queue[tuple[bool, Any]] = queue.Queue()

        self.setWindowTitle(tr("dialog.running.title"))
        self.setModal(True)
        width, height = DIALOG_SIZE_DEFAULTS[DIALOG_RUNNING_APPS]
        self.resize(width, height)
        self.setMinimumSize(560, 400)

        main = build_dialog_layout(self)

        hint = QLabel(
            tr("dialog.running.hint")
        )
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        main.addWidget(hint)
        self.info_bar = InfoBar()
        main.addWidget(self.info_bar)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(DIALOG_FOOTER_SPACING)
        self.search_field = SearchField(tr("dialog.running.search_placeholder"))
        self.search_edit = self.search_field.edit
        toolbar.addWidget(self.search_field, 1)

        self.count_label = QLabel(tr("dialog.running.count", count=0))
        self.count_label.setObjectName("profileCount")
        toolbar.addWidget(self.count_label)

        self.clear_selection_button = dialog_button(
            tr("common.clear_selection"), object_name="ghostPill"
        )
        self.clear_selection_button.setEnabled(False)
        self.clear_selection_button.clicked.connect(
            self._on_clear_selection
        )
        toolbar.addWidget(self.clear_selection_button)
        main.addLayout(toolbar)

        self.model = RunningAppsModel(self)
        self.table = RunningAppsTable(
            icon_cache=icon_cache,
            column_widths=column_widths,
            on_column_widths=on_column_widths,
            show_path=show_path,
            show_checkboxes=show_checkboxes,
        )
        self.table.setModel(self.model)
        self.table.rows_dragged.connect(self._on_rows_dragged)
        self.finished.connect(lambda _result: self.table.flush_column_widths())
        self.table_card = TableCard(self.table)
        main.addWidget(self.table_card, 1)
        self.busy_overlay = BusyOverlay(self.table.viewport())
        self.busy_overlay.setGeometry(self.table.viewport().rect())
        self.table.viewport().installEventFilter(self)
        self._load_timer = QTimer(self)
        self._load_timer.setInterval(25)
        self._load_timer.timeout.connect(self._poll_load)

        footer = build_dialog_footer(main)
        self.refresh_button = dialog_button(
            tr("common.refresh"),
            icon=icons.icon("refresh", ICON_TEXT, 16),
        )
        self.refresh_button.setIconSize(QSize(16, 16))
        self.refresh_button.clicked.connect(self._refresh_requested)
        footer.addWidget(self.refresh_button)
        self.cancel_button = dialog_button(tr("common.cancel"))
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.add_button = dialog_button(tr("common.add"), primary=True)
        self.add_button.setDefault(True)
        self.add_button.clicked.connect(self._add_selected)
        footer.addWidget(self.add_button)

        self.reload_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        self.reload_shortcut.activated.connect(self._refresh_requested)
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.search_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.search_shortcut.activated.connect(self.search_field.focus_edit)

        self.search_edit.textChanged.connect(self.model.set_filter)
        self.model.check_changed.connect(self._on_check_changed)

        set_dialog_tab_order(
            self.search_edit,
            self.clear_selection_button,
            self.table,
            self.refresh_button,
            self.cancel_button,
            self.add_button,
        )
        apply_pointing_cursors(self)
        self.initial_focus_widget = self.table
        self._field_focus_dismisser = FieldFocusDismisser(
            self,
            self.search_field,
            self.table,
            edit=self.search_edit,
        )
        if self._load_in_background:
            self.reload_async()
        else:
            self.reload()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._place_busy_overlay()
        QTimer.singleShot(0, self.table, self.table._fit_path_to_viewport)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._place_busy_overlay()

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if watched is self.table.viewport() and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            self._place_busy_overlay()
        return super().eventFilter(watched, event)

    def _place_busy_overlay(self) -> None:
        overlay = getattr(self, "busy_overlay", None)
        if overlay is not None:
            overlay.setGeometry(self.table.viewport().rect())
            if overlay.active:
                overlay.raise_()

    def _refresh_requested(self) -> None:
        if self._load_in_background:
            self.reload_async()
        else:
            self.reload()

    def _apply_running(self, running: list[RunningApplication]) -> None:
        kept = set(self.model.checked_keys())
        listed_keys = {
            running_app_key(application)
            for application in running
            if self.is_listed(application.exe, application.args)
        }
        self.model.set_items(
            running, listed_keys=listed_keys, keep_checked=kept
        )
        self.info_bar.dismiss()
        if not running:
            self.info_bar.show_message(
                tr("app.dialog.running_not_found"), "info"
            )
        self._update_count()
        if not getattr(self, "_fit_done", False):
            self._fit_done = True
            self.table.fit_columns_to_contents()
            QTimer.singleShot(
                0, self.table, self.table._fit_path_to_viewport
            )

    def reload(self) -> bool:
        """Перечитать список процессов и окон, не закрывая диалог.

        Отметки ещё запущенных записей сохраняются; записи, которые уже
        есть в списке приложений, становятся приглушёнными и снимаются.
        """

        try:
            running = self.load()
        except Exception as error:
            LOG.exception(tr("app.log.error.running_read"))
            self.info_bar.show_message(str(error), "error")
            return False
        self._apply_running(running)
        return True

    def reload_async(self) -> bool:
        """Открыть окно сразу и загрузить список в фоне под оверлеем."""

        if self._loading:
            return False
        self._loading = True
        self.refresh_button.setEnabled(False)
        self._place_busy_overlay()
        self.busy_overlay.start(tr("dialog.running.loading"))
        self.busy_overlay.raise_()

        def worker() -> None:
            try:
                self._load_queue.put((True, self.load()))
            except Exception as error:
                self._load_queue.put((False, error))

        threading.Thread(target=worker, daemon=True).start()
        self._load_timer.start()
        return True

    def _poll_load(self) -> None:
        try:
            success, payload = self._load_queue.get_nowait()
        except queue.Empty:
            return
        self._load_timer.stop()
        self._loading = False
        self.refresh_button.setEnabled(True)
        self.busy_overlay.stop()
        if success:
            self._apply_running(payload)
        else:
            LOG.error(
                "%s: %s", tr("app.log.error.running_read"), payload
            )
            self.info_bar.show_message(str(payload), "error")

    def selected_items(self) -> list[RunningApplication]:
        return list(self.model.checked_items())

    def _on_check_changed(self, *_args: Any) -> None:
        self._update_count()

    def _on_rows_dragged(
        self, item_ids: list[str], checked: bool
    ) -> None:
        self.model.set_many_checked(item_ids, checked)
        self._update_count()

    def _update_count(self, *_args: Any) -> None:
        count = len(self.model.checked_keys())
        self.count_label.setText(tr("dialog.running.count", count=count))
        self.clear_selection_button.setEnabled(count > 0)
        self.clear_selection_button.setToolTip(
            tr("common.clear_selection.tooltip", count=count)
            if count
            else tr("common.clear_selection")
        )
        self.add_button.setEnabled(count > 0)

    def _on_clear_selection(self) -> None:
        self.model.clear_checked()
        self._update_count()

    def _add_selected(self) -> None:
        chosen = list(self.model.checked_items())
        if not chosen:
            return
        if self._submit(chosen):
            self.accept()

    def _submit(self, applications: list[RunningApplication]) -> bool:
        errors = self.on_add(applications)
        if errors:
            self.info_bar.show_message("\n".join(errors), "warning")
            return False
        return True


class ReportDialog(CenteredDialog):
    """Диалог багрепорта: описание, шаги, состав отчёта и копирование."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        log_lines: Iterable[str] = (),
    ) -> None:
        super().__init__(parent)
        self._log_lines = [str(line) for line in log_lines]
        self.setWindowTitle(tr("dialog.report.title"))
        self.setModal(True)
        self.resize(640, 560)
        self.setMinimumSize(520, 440)

        main = build_dialog_layout(self)
        card, card_layout = make_dialog_card()
        main.addWidget(card)

        type_row = QHBoxLayout()
        type_row.setSpacing(8)
        type_label = QLabel(tr("dialog.report.type.label"))
        type_row.addWidget(type_label)
        self.type_combo = StyledComboBox()
        for key in ("bug", "feature", "other"):
            self.type_combo.addItem(tr(f"dialog.report.type.{key}"), key)
        type_row.addWidget(self.type_combo)
        type_row.addStretch(1)
        card_layout.addLayout(type_row)

        self.description_label = QLabel(
            tr("dialog.report.description.label")
        )
        self.description_label.setObjectName("settingsHeading")
        card_layout.addWidget(self.description_label)
        self.description_edit = QPlainTextEdit()
        self.description_edit.setObjectName("reportEdit")
        self.description_edit.setPlaceholderText(
            tr("dialog.report.description.placeholder")
        )
        self.description_edit.setMinimumHeight(90)
        self.description_edit.setMaximumHeight(130)
        self.description_edit.textChanged.connect(self._clear_error)
        card_layout.addWidget(self.description_edit)
        self.error_label = QLabel("")
        self.error_label.setObjectName("reportError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        card_layout.addWidget(self.error_label)

        self.steps_label = QLabel(tr("dialog.report.steps.label"))
        self.steps_label.setObjectName("settingsHeading")
        card_layout.addWidget(self.steps_label)
        self.steps_edit = QPlainTextEdit()
        self.steps_edit.setObjectName("reportEdit")
        self.steps_edit.setPlaceholderText(
            tr("dialog.report.steps.placeholder")
        )
        self.steps_edit.setMinimumHeight(70)
        self.steps_edit.setMaximumHeight(110)
        card_layout.addWidget(self.steps_edit)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)

        self.include_log_switch = ToggleSwitch(checked=True)
        self.include_log_switch.setAccessibleName(
            tr("dialog.report.include_log")
        )
        self.include_log_switch.toggled.connect(self._update_composition)
        card_layout.addWidget(
            make_switch_row(
                tr("dialog.report.include_log"), self.include_log_switch
            )
        )
        self.include_system_switch = ToggleSwitch(checked=True)
        self.include_system_switch.setAccessibleName(
            tr("dialog.report.include_system")
        )
        self.include_system_switch.toggled.connect(self._update_composition)
        card_layout.addWidget(
            make_switch_row(
                tr("dialog.report.include_system"),
                self.include_system_switch,
            )
        )
        self.composition_label = QLabel("")
        self.composition_label.setObjectName("settingsHint")
        self.composition_label.setWordWrap(True)
        card_layout.addWidget(self.composition_label)
        self._update_composition()

        self.info_bar = InfoBar()
        main.addWidget(self.info_bar)
        main.addStretch(1)

        footer = build_dialog_footer(main)
        self.copy_button = dialog_button(
            tr("dialog.report.copy"), primary=True
        )
        self.copy_button.setDefault(True)
        self.copy_button.clicked.connect(self._copy_report)
        footer.addWidget(self.copy_button)
        self.github_button = dialog_button(tr("dialog.report.github"))
        if BUG_REPORT_URL:
            self.github_button.clicked.connect(self._open_github_issue)
        else:
            self.github_button.setEnabled(False)
            self.github_button.setToolTip(
                tr("dialog.report.github.unavailable")
            )
        footer.addWidget(self.github_button)
        self.close_button = dialog_button(tr("common.close"))
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        set_dialog_tab_order(
            self.type_combo,
            self.description_edit,
            self.steps_edit,
            self.include_log_switch,
            self.include_system_switch,
            self.copy_button,
            self.github_button,
            self.close_button,
        )
        apply_pointing_cursors(self)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.initial_focus_widget = None
        self._description_dismisser = FieldFocusDismisser(
            self, self.description_edit, self
        )
        self._steps_dismisser = FieldFocusDismisser(
            self, self.steps_edit, self
        )
        self._on_type_changed(self.type_combo.currentIndex())
        self.description_edit.clearFocus()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self, self._clear_initial_focus)

    def _clear_initial_focus(self) -> None:
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_type_changed(self, _index: int) -> None:
        kind = self.type_combo.currentData()
        is_bug = kind == "bug"
        self.steps_label.setVisible(is_bug)
        self.steps_edit.setVisible(is_bug)
        self._clear_error()
        if is_bug:
            self.description_label.setText(
                tr("dialog.report.description.label")
            )
            self.description_edit.setPlaceholderText(
                tr("dialog.report.description.placeholder")
            )
            self.description_edit.setMinimumHeight(90)
            self.description_edit.setMaximumHeight(130)
        else:
            self.description_label.setText(
                tr("dialog.report.freeform.label")
            )
            key = (
                "dialog.report.freeform.placeholder.feature"
                if kind == "feature"
                else "dialog.report.freeform.placeholder.other"
            )
            self.description_edit.setPlaceholderText(tr(key))
            self.description_edit.setMinimumHeight(180)
            self.description_edit.setMaximumHeight(260)
            if self.steps_edit.hasFocus():
                self.setFocus(Qt.FocusReason.OtherFocusReason)

    def _log_tail(self) -> list[str]:
        return self._log_lines[-BUG_REPORT_LOG_LINES:]

    def _update_composition(self, *_args: Any) -> None:
        include_log = self.include_log_switch.isChecked()
        include_system = self.include_system_switch.isChecked()
        count = len(self._log_tail())
        if include_log and include_system:
            text = tr("dialog.report.includes_both", count=count)
        elif include_log:
            text = tr("dialog.report.includes_log", count=count)
        elif include_system:
            text = tr("dialog.report.includes_system")
        else:
            text = tr("dialog.report.includes_none")
        self.composition_label.setText(text)

    def _set_description_invalid(self, invalid: bool) -> None:
        if bool(self.description_edit.property("invalid")) == invalid:
            return
        self.description_edit.setProperty("invalid", invalid)
        style = self.description_edit.style()
        if style is not None:
            style.unpolish(self.description_edit)
            style.polish(self.description_edit)

    def _clear_error(self, *_args: Any) -> None:
        self.error_label.clear()
        self.error_label.setVisible(False)
        self._set_description_invalid(False)

    def _validate(self) -> bool:
        if self.description_edit.toPlainText().strip():
            self._clear_error()
            return True
        self.error_label.setText(
            tr("dialog.report.error.description")
            if self.type_combo.currentData() == "bug"
            else tr("dialog.report.error.message")
        )
        self.error_label.setVisible(True)
        self._set_description_invalid(True)
        self.description_edit.setFocus()
        return False

    def build_report(self) -> str:
        """Собрать текст отчёта по текущим полям и переключателям."""

        parts: list[str] = [
            tr("report.text.type", value=self.type_combo.currentText())
        ]
        description = self.description_edit.toPlainText().strip()
        if description:
            parts.append(
                tr("report.text.description", value=description)
            )
        steps = (
            self.steps_edit.toPlainText().strip()
            if self.type_combo.currentData() == "bug"
            else ""
        )
        if steps:
            parts.append(tr("report.text.steps", value=steps))
        if self.include_system_switch.isChecked():
            parts.append(
                tr(
                    "report.text.system",
                    app=(
                        tr("dialog.settings.about.heading")
                        + " · "
                        + tr(
                            "dialog.settings.about.version",
                            version=version.APP_VERSION,
                        )
                    ),
                    os=platform.platform(),
                    python=sys.version.split()[0],
                    pyside=PySide6.__version__,
                )
            )
        if self.include_log_switch.isChecked():
            tail = self._log_tail()
            if tail:
                parts.append(
                    tr(
                        "report.text.log",
                        count=len(tail),
                        value="\n".join(tail),
                    )
                )
            else:
                parts.append(tr("report.text.log_empty"))
        return "\n\n".join(parts)

    def _copy_report(self) -> None:
        if not self._validate():
            return
        report = self.build_report()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(report)
        self.info_bar.show_message(
            tr("dialog.report.copied"), "success"
        )

    def _open_github_issue(self) -> None:
        if not BUG_REPORT_URL or not self._validate():
            return
        description = self.description_edit.toPlainText().strip()
        title = description.splitlines()[0][:80]
        separator = "&" if "?" in BUG_REPORT_URL else "?"
        url = (
            BUG_REPORT_URL
            + separator
            + urlencode({"title": title, "body": self.build_report()})
        )
        QDesktopServices.openUrl(QUrl(url))


HELP_TOPICS: tuple[str, ...] = (
    "getting_started",
    "main",
    "profiles",
    "security",
    "settings",
    "hotkeys",
)


def _help_body_html(body: str) -> str:
    """Превратить простой текст темы (абзацы, заголовки, «• ») в HTML."""

    parts: list[str] = []
    for block in body.split("\n\n"):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if all(line.startswith("• ") for line in lines):
            items = "".join(
                f"<li style='margin: 2px 0;'>{html_escape(line[2:])}</li>"
                for line in lines
            )
            parts.append(
                "<ul style='margin: 4px 0 10px 18px; padding: 0;'>"
                f"{items}</ul>"
            )
            continue
        if len(lines) > 1 and len(lines[0]) <= 48:
            parts.append(
                "<h3 style='margin: 12px 0 4px 0; font-size: 11pt;'>"
                f"{html_escape(lines[0])}</h3>"
            )
            lines = lines[1:]
        text = "<br>".join(html_escape(line) for line in lines)
        parts.append(
            f"<p style='margin: 0 0 10px 0; line-height: 145%;'>{text}</p>"
        )
    return "".join(parts)


def help_html(topic: str = "hotkeys") -> str:
    """HTML-содержимое выбранной темы справки."""

    if topic == "hotkeys":
        rows = "".join(
            "<tr>"
            f'<td style="padding: 4px 16px 4px 0; color: {theme.ACCENT}; '
            'font-family: Consolas, monospace;">'
            f"{html_escape(sequence)}</td>"
            f'<td style="padding: 4px 0;">{html_escape(description)}</td>'
            "</tr>"
            for sequence, description in HOTKEY_ENTRIES
        )
        return (
            f"<h2>{html_escape(tr('dialog.help.hotkeys_heading'))}</h2>"
            f"<p>{html_escape(tr('dialog.help.hotkeys_hint'))}</p>"
            f'<table cellspacing="0" cellpadding="0" width="100%">{rows}</table>'
        )
    if topic not in HELP_TOPICS:
        topic = HELP_TOPICS[0]
    title = tr(f"dialog.help.topic.{topic}.title")
    body = tr(f"dialog.help.topic.{topic}.body")
    return (
        f"<h2 style='margin: 0 0 10px 0;'>{html_escape(title)}</h2>"
        f"{_help_body_html(body)}"
    )


def _help_blocks(body: str) -> list[tuple[str | None, list[str]]]:
    """Разбить текст справки на карточки: заголовок секции и строки."""

    blocks: list[tuple[str | None, list[str]]] = []
    for raw_block in body.split("\n\n"):
        lines = [line.strip() for line in raw_block.splitlines() if line.strip()]
        if not lines:
            continue
        heading: str | None = None
        if (
            not all(line.startswith("• ") for line in lines)
            and len(lines) > 1
            and len(lines[0]) <= 48
            and not lines[0].startswith("• ")
        ):
            heading = lines[0]
            lines = lines[1:]
        blocks.append((heading, lines))
    return blocks


def _help_card_html(lines: list[str]) -> str:
    parts: list[str] = []
    bullets: list[str] = []
    for line in lines:
        if line.startswith("• "):
            bullets.append(html_escape(line[2:]))
            continue
        if bullets:
            parts.append(_help_bullets_html(bullets))
            bullets = []
        parts.append(
            f"<p style='margin: 0 0 6px 0; line-height: 145%;'>"
            f"{html_escape(line)}</p>"
        )
    if bullets:
        parts.append(_help_bullets_html(bullets))
    return "".join(parts)


def _help_bullets_html(bullets: list[str]) -> str:
    """Список без большого отступа: маркеры на одном уровне с текстом."""

    return "".join(
        "<p style='margin: 0 0 4px 0; line-height: 145%;'>"
        f"• {item}</p>"
        for item in bullets
    )


class HelpContent(QScrollArea):
    """Содержимое справки: карточки секций (или список клавиш-капсул)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("helpBrowser")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._plain_lines: list[str] = []
        self._cards_layout: QVBoxLayout | None = None

    def toPlainText(self) -> str:
        return "\n".join(self._plain_lines)

    def _reset_body(self) -> QVBoxLayout:
        old = self.takeWidget()
        if old is not None:
            old.deleteLater()
        body = QWidget()
        body.setObjectName("helpContentBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.setWidget(body)
        self._cards_layout = layout
        return layout

    def _add_card(
        self,
        layout: QVBoxLayout,
        heading: str | None,
        html: str,
    ) -> QFrame:
        card = QFrame()
        card.setObjectName("helpCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(6)
        if heading:
            title = QLabel(heading)
            title.setObjectName("helpCardTitle")
            title.setWordWrap(True)
            title.setTextFormat(Qt.TextFormat.PlainText)
            card_layout.addWidget(title)
        body = QLabel(html)
        body.setObjectName("helpCardBody")
        body.setWordWrap(True)
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        card_layout.addWidget(body)
        layout.addWidget(card)
        return card

    def show_topic(self, topic: str) -> None:
        layout = self._reset_body()
        page_title = tr(f"dialog.help.topic.{topic}.title")
        self._plain_lines = [page_title]
        heading = QLabel(page_title)
        heading.setObjectName("helpPageTitle")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(heading)
        if topic == "hotkeys":
            card = QFrame()
            card.setObjectName("helpCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 12, 14, 12)
            card_layout.setSpacing(8)
            hint_text = tr("dialog.help.hotkeys_hint")
            hint = QLabel(hint_text)
            hint.setObjectName("helpCardBody")
            hint.setWordWrap(True)
            card_layout.addWidget(hint)
            self._plain_lines.append(hint_text)
            grid = QGridLayout()
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(6)
            grid.setColumnStretch(1, 1)
            for row, (sequence, description) in enumerate(HOTKEY_ENTRIES):
                keys = HotkeyKeys(sequence)
                desc = QLabel(description)
                desc.setObjectName("hotkeyDescription")
                desc.setWordWrap(True)
                grid.addWidget(keys, row, 0, Qt.AlignmentFlag.AlignTop)
                grid.addWidget(desc, row, 1)
                self._plain_lines.append(sequence)
                self._plain_lines.append(description)
            card_layout.addLayout(grid)
            layout.addWidget(card)
            return
        body_text = tr(f"dialog.help.topic.{topic}.body")
        for section, lines in _help_blocks(body_text):
            if section:
                self._plain_lines.append(section)
            self._plain_lines.extend(lines)
            card = self._add_card(
                layout, section, _help_card_html(lines)
            )
            card.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum
            )


class HelpDialog(CenteredDialog):
    """Окно справки: список тем слева и карточки темы справа."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("dialog.help.title"))
        self.setModal(True)
        width, height = DIALOG_SIZE_DEFAULTS[DIALOG_HELP]
        self.resize(width, height)
        self.setMinimumSize(420, 360)

        main = build_dialog_layout(self)
        body = QHBoxLayout()
        body.setSpacing(12)
        self.topics_list = QListWidget()
        self.topics_list.setObjectName("helpTopics")
        self.topics_list.setFixedWidth(200)
        self.topics_list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.topics_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        for topic in HELP_TOPICS:
            self.topics_list.addItem(
                tr(f"dialog.help.topic.{topic}.title")
            )
        body.addWidget(self.topics_list)
        self.browser = HelpContent()
        body.addWidget(self.browser, 1)
        main.addLayout(body, 1)

        self.topics_list.currentRowChanged.connect(self._show_topic)
        self.topics_list.setCurrentRow(0)

        footer = build_dialog_footer(main)
        self.close_button = dialog_button(tr("common.close"), primary=True)
        self.close_button.clicked.connect(self.accept)
        self.close_button.setDefault(True)
        footer.addWidget(self.close_button)
        set_dialog_tab_order(
            self.topics_list, self.browser, self.close_button
        )
        apply_pointing_cursors(self)
        self.initial_focus_widget = self.topics_list

    def _show_topic(self, row: int) -> None:
        if 0 <= row < len(HELP_TOPICS):
            self.browser.show_topic(HELP_TOPICS[row])


class SettingsDialog(CenteredDialog):
    """Настройки интерфейса.

    Изменения применяются сразу: диалог только сообщает о переключении,
    сохранением и видимостью журнала занимается окно.
    """

    setting_changed = Signal(str, bool)
    security_setting_changed = Signal(str, bool)
    launcher_setting_changed = Signal(str, bool)
    scan_source_changed = Signal(str, bool)
    language_changed = Signal(str)
    theme_changed = Signal(str)
    accent_changed = Signal(str)
    reset_ui_requested = Signal()
    create_shortcut_requested = Signal()

    def __init__(
        self,
        settings: dict[str, Any],
        parent: QWidget | None = None,
        *,
        security: dict[str, Any] | None = None,
        scan_sources: dict[str, Any] | None = None,
        launcher: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        self._suppress_security_toggle = False
        launcher_values = launcher or {}
        self.setWindowTitle(tr("app.settings.tooltip"))
        self.setModal(True)
        width, height = DIALOG_SIZE_DEFAULTS[DIALOG_SETTINGS]
        self.resize(width, height)
        self.setMinimumSize(460, 320)

        outer = build_dialog_layout(self, spacing=8)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("settingsTabs")
        self.tabs.setTabBar(PivotTabBar(self.tabs))
        self.tabs.tabBar().setObjectName("settingsTabBar")
        outer.addWidget(self.tabs, 1)

        def add_page(key: str, title_key: str) -> QVBoxLayout:
            scroll = QScrollArea()
            scroll.setObjectName("settingsScroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            content = QWidget()
            content.setObjectName("settingsContent")
            layout = QVBoxLayout(content)
            layout.setContentsMargins(0, 12, 8, 0)
            layout.setSpacing(12)
            scroll.setWidget(content)
            self.tabs.addTab(scroll, tr(title_key))
            self._settings_pages[key] = layout
            return layout

        self._settings_pages: dict[str, QVBoxLayout] = {}

        # ------------------------------------------------------------ Общие
        general_layout = add_page(
            "general", "dialog.settings.tab.general"
        )
        interface_card, interface_layout = make_dialog_card()
        general_layout.addWidget(interface_card)
        heading = QLabel(tr("dialog.settings.heading"))
        heading.setObjectName("settingsHeading")
        interface_layout.addWidget(heading)

        language_row = QHBoxLayout()
        language_row.setSpacing(8)
        self.language_label = QLabel(tr("dialog.settings.language"))
        language_row.addWidget(self.language_label)
        self.language_combo = StyledComboBox()
        self.language_combo.addItem(
            tr("dialog.settings.language.system"), "system"
        )
        for code, caption, _hint in FIRST_RUN_LANGUAGE_OPTIONS:
            self.language_combo.addItem(caption, code)
        current_language = settings.get("language", "system")
        current_index = self.language_combo.findData(current_language)
        if current_index >= 0:
            self.language_combo.setCurrentIndex(current_index)
        self.language_combo.currentIndexChanged.connect(
            self._on_language_combo_changed
        )
        language_row.addWidget(self.language_combo)
        language_row.addStretch(1)
        interface_layout.addLayout(language_row)
        self.language_hint = QLabel(tr("dialog.settings.language.hint"))
        self.language_hint.setObjectName("settingsHint")
        self.language_hint.setWordWrap(True)
        interface_layout.addWidget(self.language_hint)

        self.show_path_checkbox = ToggleSwitch(
            checked=bool(settings.get("show_path", True))
        )
        self.show_path_checkbox.setAccessibleName(
            tr("dialog.settings.show_path")
        )
        self.show_path_checkbox.toggled.connect(self._on_show_path_toggled)
        interface_layout.addWidget(
            make_switch_row(tr("dialog.settings.show_path"), self.show_path_checkbox)
        )

        self.show_checkboxes_checkbox = ToggleSwitch(
            checked=bool(settings.get("show_checkboxes", True))
        )
        self.show_checkboxes_checkbox.setAccessibleName(
            tr("dialog.settings.show_checkboxes")
        )
        self.show_checkboxes_checkbox.toggled.connect(
            self._on_show_checkboxes_toggled
        )
        interface_layout.addWidget(
            make_switch_row(
                tr("dialog.settings.show_checkboxes"),
                self.show_checkboxes_checkbox,
            )
        )

        hint = QLabel(
            tr("dialog.settings.hint")
        )
        hint.setObjectName("settingsHint")
        hint.setWordWrap(True)
        interface_layout.addWidget(hint)

        shortcut_card, shortcut_card_layout = make_dialog_card()
        general_layout.addWidget(shortcut_card)
        shortcut_heading = QLabel(tr("dialog.settings.shortcut.heading"))
        shortcut_heading.setObjectName("settingsHeading")
        shortcut_card_layout.addWidget(shortcut_heading)
        shortcut_hint = QLabel(tr("dialog.settings.shortcut.hint"))
        shortcut_hint.setObjectName("settingsHint")
        shortcut_hint.setWordWrap(True)
        shortcut_card_layout.addWidget(shortcut_hint)
        self.create_shortcut_button = dialog_button(
            tr("dialog.settings.shortcut.button")
        )
        self.create_shortcut_button.clicked.connect(
            self.create_shortcut_requested.emit
        )
        shortcut_card_layout.addWidget(
            self.create_shortcut_button, 0, Qt.AlignmentFlag.AlignLeft
        )
        self.shortcut_status = QLabel("")
        self.shortcut_status.setObjectName("settingsStatus")
        self.shortcut_status.setWordWrap(True)
        self.shortcut_status.setVisible(False)
        shortcut_card_layout.addWidget(self.shortcut_status)
        general_layout.addStretch(1)

        # ---------------------------------------------------- Внешний вид
        appearance_layout = add_page(
            "appearance", "dialog.settings.tab.appearance"
        )
        appearance_card, appearance_card_layout = make_dialog_card()
        appearance_layout.addWidget(appearance_card)
        appearance_heading = QLabel(
            tr("dialog.settings.appearance.heading")
        )
        appearance_heading.setObjectName("settingsHeading")
        appearance_card_layout.addWidget(appearance_heading)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        theme_label = QLabel(tr("dialog.settings.theme.label"))
        theme_row.addWidget(theme_label)
        self.theme_combo = StyledComboBox()
        for key in ("system", "dark", "light"):
            self.theme_combo.addItem(
                tr(f"dialog.settings.theme.{key}"), key
            )
        current_theme = settings.get("theme", "dark")
        theme_index = self.theme_combo.findData(current_theme)
        if theme_index >= 0:
            self.theme_combo.setCurrentIndex(theme_index)
        self.theme_combo.currentIndexChanged.connect(
            self._on_theme_combo_changed
        )
        theme_row.addWidget(self.theme_combo)
        theme_row.addStretch(1)
        appearance_card_layout.addLayout(theme_row)

        accent_row = QHBoxLayout()
        accent_row.setSpacing(8)
        accent_label = QLabel(tr("dialog.settings.accent.label"))
        accent_row.addWidget(accent_label)
        self.accent_combo = StyledComboBox()
        self.accent_combo.setIconSize(QSize(16, 16))
        current_accent = settings.get("accent", "mono")
        resolved_mode = theme.resolve_mode(current_theme)
        for key in theme.ACCENT_KEYS:
            self.accent_combo.addItem(
                self._accent_preview_icon(key, resolved_mode),
                tr(f"dialog.settings.accent.{key}"),
                key,
            )
        accent_index = self.accent_combo.findData(current_accent)
        if accent_index >= 0:
            self.accent_combo.setCurrentIndex(accent_index)
        self.accent_combo.currentIndexChanged.connect(
            self._on_accent_combo_changed
        )
        accent_row.addWidget(self.accent_combo)
        accent_row.addStretch(1)
        appearance_card_layout.addLayout(accent_row)

        appearance_hint = QLabel(tr("dialog.settings.appearance.hint"))
        appearance_hint.setObjectName("settingsHint")
        appearance_hint.setWordWrap(True)
        appearance_card_layout.addWidget(appearance_hint)
        self.reset_ui_button = dialog_button(
            tr("dialog.settings.reset_ui"),
            tooltip=tr("dialog.settings.reset_ui.tooltip"),
        )
        self.reset_ui_button.clicked.connect(self._on_reset_ui_clicked)
        appearance_layout.addWidget(
            self.reset_ui_button, 0, Qt.AlignmentFlag.AlignLeft
        )
        appearance_layout.addStretch(1)

        # ---------------------------------------------------- Сканирование
        scan_layout = add_page("scan", "dialog.settings.tab.scan")
        scan_card, scan_card_layout = make_dialog_card()
        scan_layout.addWidget(scan_card)
        scan_heading = QLabel(tr("dialog.settings.scan.heading"))
        scan_heading.setObjectName("settingsHeading")
        scan_card_layout.addWidget(scan_heading)

        chosen_sources = scan_sources if isinstance(scan_sources, dict) else {}
        self.scan_source_checkboxes: dict[str, ToggleSwitch] = {}
        for key, caption, hint_text in FIRST_RUN_SOURCE_OPTIONS:
            switch = ToggleSwitch(
                checked=bool(
                    chosen_sources.get(
                        key, SCAN_SOURCE_DEFAULTS.get(key, True)
                    )
                )
            )
            switch.setAccessibleName(caption)
            switch.toggled.connect(
                lambda checked, source_key=key: (
                    self.scan_source_changed.emit(source_key, checked)
                )
            )
            self.scan_source_checkboxes[key] = switch
            scan_card_layout.addWidget(
                make_switch_row(caption, switch, hint_text=hint_text)
            )

        scan_hint = QLabel(
            tr("dialog.settings.scan.hint")
        )
        scan_hint.setObjectName("settingsHint")
        scan_hint.setWordWrap(True)
        scan_card_layout.addWidget(scan_hint)
        scan_layout.addStretch(1)

        # ---------------------------------------------------------- Защита
        security_layout = add_page(
            "security", "dialog.settings.tab.security"
        )
        security_card, security_card_layout = make_dialog_card()
        security_layout.addWidget(security_card)
        security_heading = QLabel(tr("dialog.settings.security.heading"))
        security_heading.setObjectName("settingsHeading")
        security_card_layout.addWidget(security_heading)
        self.allow_protected_close_checkbox = ToggleSwitch(
            checked=bool((security or {}).get("allow_close_system_protected", False))
        )
        self.allow_protected_close_checkbox.setAccessibleName(
            tr("dialog.settings.allow_protected")
        )
        self.allow_protected_close_checkbox.toggled.connect(
            self._on_allow_protected_close_toggled
        )
        security_card_layout.addWidget(
            make_switch_row(
                tr("dialog.settings.allow_protected"),
                self.allow_protected_close_checkbox,
                hint_text=tr("dialog.settings.allow_protected.tooltip"),
                tooltip=tr("dialog.settings.allow_protected.tooltip"),
            )
        )
        security_layout.addStretch(1)

        # --------------------------------------------- Трей и уведомления
        tray_layout = add_page("tray", "dialog.settings.tab.tray")
        tray_card, tray_card_layout = make_dialog_card()
        tray_layout.addWidget(tray_card)
        tray_heading = QLabel(tr("dialog.settings.tray.heading"))
        tray_heading.setObjectName("settingsHeading")
        tray_card_layout.addWidget(tray_heading)
        tray_hint = QLabel(tr("dialog.settings.tray.hint"))
        tray_hint.setObjectName("settingsHint")
        tray_hint.setWordWrap(True)
        tray_card_layout.addWidget(tray_hint)
        self.close_to_tray_checkbox = ToggleSwitch(
            checked=bool(launcher_values.get("close_to_tray", False))
        )
        self.start_minimized_checkbox = ToggleSwitch(
            checked=bool(launcher_values.get("start_minimized", False))
        )
        self.autostart_checkbox = ToggleSwitch(
            checked=bool(launcher_values.get("autostart", False))
        )
        self.global_hotkey_checkbox = ToggleSwitch(
            checked=bool(launcher_values.get("global_hotkey", True))
        )
        for key, checkbox in (
            ("close_to_tray", self.close_to_tray_checkbox),
            ("start_minimized", self.start_minimized_checkbox),
            ("autostart", self.autostart_checkbox),
            ("global_hotkey", self.global_hotkey_checkbox),
        ):
            checkbox.setAccessibleName(tr(f"dialog.settings.{key}"))
            checkbox.toggled.connect(
                lambda checked, setting=key: self._on_launcher_toggled(
                    setting, checked
                )
            )
            tray_card_layout.addWidget(
                make_switch_row(
                    tr(f"dialog.settings.{key}"),
                    checkbox,
                    hint_text=tr(f"dialog.settings.{key}.hint"),
                    tooltip=tr(f"dialog.settings.{key}.hint"),
                )
            )
        tray_layout.addStretch(1)

        # ---------------------------------------------------- О программе
        about_layout = add_page("about", "dialog.settings.tab.about")
        about_card, about_card_layout = make_dialog_card()
        about_layout.addWidget(about_card)
        about_title = QLabel(tr("dialog.settings.about.heading"))
        about_title.setObjectName("dialogTitle")
        about_card_layout.addWidget(about_title)
        about_version = QLabel(
            tr(
                "dialog.settings.about.version",
                version=version.APP_VERSION,
            )
        )
        about_version.setObjectName("settingsHint")
        about_card_layout.addWidget(about_version)
        about_description = QLabel(
            tr("dialog.settings.about.description")
        )
        about_description.setObjectName("dialogBody")
        about_description.setWordWrap(True)
        about_card_layout.addWidget(about_description)
        about_stack = QLabel(tr("dialog.settings.about.stack"))
        about_stack.setObjectName("settingsHint")
        about_stack.setWordWrap(True)
        about_card_layout.addWidget(about_stack)
        about_layout.addStretch(1)

        footer = build_dialog_footer(outer)
        self.close_button = dialog_button(tr("common.close"))
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        set_dialog_tab_order(
            self.theme_combo,
            self.accent_combo,
            *self.scan_source_checkboxes.values(),
            self.language_combo,
            self.show_path_checkbox,
            self.show_checkboxes_checkbox,
            self.allow_protected_close_checkbox,
            self.close_to_tray_checkbox,
            self.start_minimized_checkbox,
            self.autostart_checkbox,
            self.global_hotkey_checkbox,
            self.create_shortcut_button,
            self.reset_ui_button,
            self.close_button,
        )
        apply_pointing_cursors(self)

    def _accent_preview_icon(self, key: str, mode: str) -> QIcon:
        accent, on_accent = theme.accent_swatch(key, mode)
        size = 16
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(accent))
        painter.drawRoundedRect(2, 2, size - 4, size - 4, 4, 4)
        painter.end()
        return QIcon(pixmap)

    def _refresh_accent_previews(self, theme_choice: str) -> None:
        resolved = theme.resolve_mode(theme_choice)
        for index in range(self.accent_combo.count()):
            key = self.accent_combo.itemData(index)
            if isinstance(key, str) and key:
                self.accent_combo.setItemIcon(
                    index, self._accent_preview_icon(key, resolved)
                )

    def _on_theme_combo_changed(self, index: int) -> None:
        choice = self.theme_combo.itemData(index)
        if isinstance(choice, str) and choice:
            self._refresh_accent_previews(choice)
            self.theme_changed.emit(choice)

    def _on_accent_combo_changed(self, index: int) -> None:
        key = self.accent_combo.itemData(index)
        if isinstance(key, str) and key:
            self.accent_changed.emit(key)

    def sync_ui_settings(self, settings: dict[str, Any]) -> None:
        """Обновить флажки после сброса оформления без сигналов."""

        if hasattr(self, "theme_combo"):
            self.theme_combo.blockSignals(True)
            try:
                current_theme = settings.get("theme", "dark")
                index = self.theme_combo.findData(current_theme)
                if index >= 0:
                    self.theme_combo.setCurrentIndex(index)
                    self._refresh_accent_previews(current_theme)
            finally:
                self.theme_combo.blockSignals(False)
        if hasattr(self, "accent_combo"):
            self.accent_combo.blockSignals(True)
            try:
                current_accent = settings.get("accent", "mono")
                index = self.accent_combo.findData(current_accent)
                if index >= 0:
                    self.accent_combo.setCurrentIndex(index)
                self._refresh_accent_previews(
                    settings.get("theme", "dark")
                )
            finally:
                self.accent_combo.blockSignals(False)
        for checkbox, key, default in (
            (self.show_path_checkbox, "show_path", True),
            (self.show_checkboxes_checkbox, "show_checkboxes", True),
        ):
            checkbox.blockSignals(True)
            try:
                checkbox.setChecked(bool(settings.get(key, default)))
            finally:
                checkbox.blockSignals(False)
        if hasattr(self, "language_combo"):
            self.language_combo.blockSignals(True)
            try:
                index = self.language_combo.findData(
                    settings.get("language", "system")
                )
                if index >= 0:
                    self.language_combo.setCurrentIndex(index)
            finally:
                self.language_combo.blockSignals(False)

    def _on_language_combo_changed(self, index: int) -> None:
        code = self.language_combo.itemData(index)
        if isinstance(code, str) and code:
            self.language_changed.emit(code)

    def set_shortcut_status(self, text: str, *, error: bool) -> None:
        """Показать результат создания ярлыка на рабочем столе."""

        self.shortcut_status.setText(text)
        self.shortcut_status.setProperty(
            "severity", "error" if error else "success"
        )
        style = self.shortcut_status.style()
        if style is not None:
            style.unpolish(self.shortcut_status)
            style.polish(self.shortcut_status)
        self.shortcut_status.setVisible(bool(text))

    def _on_reset_ui_clicked(self) -> None:
        answer = QMessageBox.question(
            self,
            tr("dialog.settings.reset_ui"),
            tr("dialog.settings.reset_ui.question"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.reset_ui_requested.emit()

    def _on_show_path_toggled(self, checked: bool) -> None:
        self.setting_changed.emit("show_path", checked)

    def _on_show_checkboxes_toggled(self, checked: bool) -> None:
        self.setting_changed.emit("show_checkboxes", checked)

    def _on_launcher_toggled(self, key: str, checked: bool) -> None:
        self.launcher_setting_changed.emit(key, checked)

    def set_launcher_switch(self, key: str, checked: bool) -> None:
        """Вернуть переключатель лаунчера без повторного сигнала."""

        checkbox = getattr(self, f"{key}_checkbox", None)
        if checkbox is None:
            return
        checkbox.blockSignals(True)
        try:
            checkbox.setChecked(checked)
        finally:
            checkbox.blockSignals(False)

    def _on_allow_protected_close_toggled(self, checked: bool) -> None:
        if self._suppress_security_toggle:
            return
        if checked:
            answer = QMessageBox.warning(
                self,
                tr("dialog.settings.security.title"),
                tr("dialog.settings.security.question"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._suppress_security_toggle = True
                try:
                    self.allow_protected_close_checkbox.setChecked(False)
                finally:
                    self._suppress_security_toggle = False
                return
        self.security_setting_changed.emit(
            "allow_close_system_protected", checked
        )


class ProfileAppsModel(QAbstractTableModel):
    """Таблица выбора приложений в редакторе профиля.

    Галочки хранятся отдельно от фильтра поиска: сужение списка не теряет
    отметки скрытых фильтром строк. Пересечение списков запуска и закрытия
    разводит диалог: при включении галочки в одной таблице вторая снимает
    её у того же приложения.
    """

    check_changed = Signal(str, bool)  # id приложения, отмечено

    def __init__(
        self,
        apps: Iterable[AppInfo],
        checked_ids: Iterable[str] = (),
        parent: QWidget | None = None,
        *,
        excluded_ids: Iterable[str] = (),
        excluded_hint: str = "",
    ) -> None:
        super().__init__(parent)
        self._all_apps = list(apps)
        valid_ids = {app.id for app in self._all_apps}
        self._excluded = {
            str(item) for item in excluded_ids if str(item) in valid_ids
        }
        self._excluded_hint = excluded_hint
        self._checked = {
            str(item)
            for item in checked_ids
            if str(item) in valid_ids and str(item) not in self._excluded
        }
        self._query = ""
        self._sort_key = PROFILE_SORT_DEFAULTS["key"]
        self._sort_descending = PROFILE_SORT_DEFAULTS["descending"]
        self._sort_stale = False
        self._apps = self._build_visible()

    @property
    def sort_key(self) -> str:
        return self._sort_key

    @property
    def sort_descending(self) -> bool:
        return self._sort_descending

    @property
    def sort_stale(self) -> bool:
        """Отметки менялись после сортировки — порядок устарел."""

        return self._sort_stale

    def _build_visible(self) -> list[AppInfo]:
        if self._query:
            apps = [
                app
                for app in self._all_apps
                if self._query
                in " ".join(
                    (app.name, app.original_name or "", app.target)
                ).casefold()
            ]
        else:
            apps = list(self._all_apps)
        return sort_apps(
            apps,
            key=self._sort_key,
            descending=self._sort_descending,
            selected_ids=self._checked,
        )

    def set_filter(self, text: str) -> None:
        query = (text or "").strip().casefold()
        if query == self._query:
            return
        self.beginResetModel()
        self._query = query
        self._apps = self._build_visible()
        self._sort_stale = False
        self.endResetModel()

    def set_sort(
        self, key: str, descending: bool, *, force: bool = False
    ) -> None:
        if key not in PROFILE_SORT_KEY_COLUMNS:
            return
        descending = bool(descending)
        if (
            not force
            and key == self._sort_key
            and descending == self._sort_descending
            and not self._sort_stale
        ):
            return
        self.beginResetModel()
        self._sort_key = key
        self._sort_descending = descending
        self._sort_stale = False
        self._apps = self._build_visible()
        self.endResetModel()

    def app_at(self, row: int) -> AppInfo | None:
        if 0 <= row < len(self._apps):
            return self._apps[row]
        return None

    def row_id(self, row: int) -> str | None:
        app = self.app_at(row)
        return None if app is None else app.id

    def is_row_excluded(self, row: int) -> bool:
        app = self.app_at(row)
        return app is not None and app.id in self._excluded

    def is_row_checked(self, row: int) -> bool:
        app = self.app_at(row)
        return app is not None and app.id in self._checked

    def is_checked(self, app_id: str) -> bool:
        return app_id in self._checked

    def is_excluded(self, app_id: str) -> bool:
        return app_id in self._excluded

    def checked_ids(self) -> tuple[str, ...]:
        return tuple(
            app.id for app in self._all_apps if app.id in self._checked
        )

    def set_checked(self, app_id: str, checked: bool) -> bool:
        if not any(app.id == app_id for app in self._all_apps):
            return False
        if app_id in self._excluded:
            return False
        if checked == (app_id in self._checked):
            return True
        if checked:
            self._checked.add(app_id)
        else:
            self._checked.discard(app_id)
        self._mark_selection_changed()
        self._emit_rows_changed()
        self.check_changed.emit(app_id, checked)
        return True

    def set_many_checked(
        self, app_ids: Iterable[str], checked: bool
    ) -> tuple[str, ...]:
        """Отметить/снять пачку строк без пересортировки и сигналов на каждую."""

        valid_ids = {app.id for app in self._all_apps}
        changed: list[str] = []
        for app_id in dict.fromkeys(str(item) for item in app_ids):
            if app_id not in valid_ids or app_id in self._excluded:
                continue
            if checked == (app_id in self._checked):
                continue
            if checked:
                self._checked.add(app_id)
            else:
                self._checked.discard(app_id)
            changed.append(app_id)
        if changed:
            self._mark_selection_changed()
            self._emit_rows_changed()
        return tuple(changed)

    def clear_checked(self) -> tuple[str, ...]:
        """Снять все отметки; вернуть id, с которых отметка снята."""

        if not self._checked:
            return ()
        removed = tuple(
            app.id for app in self._all_apps if app.id in self._checked
        )
        self._checked.clear()
        self._mark_selection_changed()
        self._emit_rows_changed()
        for app_id in removed:
            self.check_changed.emit(app_id, False)
        return removed

    def _mark_selection_changed(self) -> None:
        if self._sort_key == "check":
            self._sort_stale = True

    def _emit_rows_changed(self) -> None:
        if not self._apps:
            return
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self._apps) - 1, len(PROFILE_TABLE_HEADERS) - 1),
            [
                Qt.ItemDataRole.CheckStateRole,
                PROFILE_CHECKED_ROLE,
            ],
        )

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._apps)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(PROFILE_TABLE_HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(
            PROFILE_TABLE_HEADERS
        ):
            if section == PROFILE_TABLE_CHECK:
                if role == Qt.ItemDataRole.DisplayRole:
                    return ""
                if role == Qt.ItemDataRole.TextAlignmentRole:
                    return int(Qt.AlignmentFlag.AlignCenter)
                return None
            if role == Qt.ItemDataRole.DisplayRole:
                return PROFILE_TABLE_HEADERS[section]
        return None

    def data(
        self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._apps)):
            return None
        app = self._apps[index.row()]
        column = index.column()
        if role == PROFILE_APP_ROLE:
            return app
        if role == PROFILE_CHECKED_ROLE:
            return app.id in self._checked
        if role == PROFILE_EXCLUDED_ROLE:
            return app.id in self._excluded
        if column == PROFILE_TABLE_CHECK:
            if role == Qt.ItemDataRole.CheckStateRole:
                return (
                    Qt.CheckState.Checked
                    if app.id in self._checked
                    else Qt.CheckState.Unchecked
                )
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(Qt.AlignmentFlag.AlignCenter)
            if (
                role == Qt.ItemDataRole.ToolTipRole
                and app.id in self._excluded
            ):
                return self._excluded_hint or tr("dialog.profile.edit.picker.excluded_default")
            return None
        if column == PROFILE_TABLE_NAME:
            if role in (
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.EditRole,
            ):
                return app.name
            if role == Qt.ItemDataRole.ToolTipRole:
                if app.id in self._excluded and self._excluded_hint:
                    return self._excluded_hint
                if app.hidden:
                    return tr("dialog.profile.edit.picker.hidden_tooltip")
        elif column == PROFILE_TABLE_PATH:
            if role in (
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.EditRole,
            ):
                return app.target
            if role == Qt.ItemDataRole.ToolTipRole:
                return app.target
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid() or self.app_at(index.row()) is None:
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        app = self.app_at(index.row())
        if (
            index.column() == PROFILE_TABLE_CHECK
            and app is not None
            and not self.is_excluded(app.id)
        ):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(
        self,
        index: QModelIndex,
        value: Any,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if (
            not index.isValid()
            or index.column() != PROFILE_TABLE_CHECK
            or role != Qt.ItemDataRole.CheckStateRole
        ):
            return False
        app = self.app_at(index.row())
        if app is None:
            return False
        state = Qt.CheckState(value)
        return self.set_checked(app.id, state == Qt.CheckState.Checked)


def prewarm_visible_icons(
    view: QTableView, delegate: Any, name_column: int
) -> bool:
    """Догрузить 1–3 недостающие иконки видимых строк за тик.

    Возвращает True, если бюджет тика исчерпан и стоит продолжить
    следующим тиком. Иконки грузятся вне ``paint()``: отрисовка лишь
    читает кэш и рисует fallback, пока прогрев не дошёл до строки.
    """

    model = view.model()
    if model is None or model.rowCount() == 0 or not view.isVisible():
        return False
    top = view.rowAt(0)
    bottom = view.rowAt(view.viewport().height() - 1)
    if top < 0:
        top = 0
    if bottom < 0:
        bottom = min(model.rowCount() - 1, top + 30)
    started = time.perf_counter()
    loaded = 0
    budget_hit = False
    for row in range(max(0, top), min(model.rowCount() - 1, bottom) + 1):
        index = model.index(row, name_column)
        target = delegate.icon_target(index)
        if not target:
            continue
        if delegate.app_icons.lookup(target) is not None:
            continue
        delegate.app_icons.pixmap(target)
        loaded += 1
        rect = view.visualRect(index)
        if not rect.isEmpty():
            view.viewport().update(rect)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if (
            loaded >= ICON_PREWARM_MAX_BATCH
            or elapsed_ms >= ICON_PREWARM_BUDGET_MS
        ):
            budget_hit = True
            break
    return budget_hit and loaded > 0


class ProfileAppsDelegate(QStyledItemDelegate):
    """Отрисовка строк таблиц выбора в стиле основной таблицы."""

    def __init__(
        self,
        view: QTableView,
        *,
        item_role: int = PROFILE_APP_ROLE,
        checked_role: int = PROFILE_CHECKED_ROLE,
        excluded_role: int = PROFILE_EXCLUDED_ROLE,
        check_column: int = PROFILE_TABLE_CHECK,
        name_column: int = PROFILE_TABLE_NAME,
        column_count: int = len(PROFILE_TABLE_HEADERS),
        icon_path: Callable[[Any], str] | None = None,
        icon_cache: AppIconCache | None = None,
    ) -> None:
        super().__init__(view)
        self.view = view
        self.hover_row = -1
        self.app_icons = icon_cache or AppIconCache()
        self.item_role = item_role
        self.checked_role = checked_role
        self.excluded_role = excluded_role
        self.check_column = check_column
        self.name_column = name_column
        self.column_count = column_count
        self._icon_path = icon_path or (
            lambda item: getattr(item, "icon_path", "") or item.target
        )

    def icon_target(self, index: QModelIndex) -> str:
        item = index.data(self.item_role)
        if item is None:
            return ""
        return str(self._icon_path(item) or "")

    def set_hover(self, row: int) -> None:
        if row == self.hover_row:
            return
        old = self.hover_row
        self.hover_row = row
        for changed in {old, row}:
            self._repaint_row(changed)

    def _repaint_row(self, row: int) -> None:
        if row < 0:
            return
        rect = self._row_rect(row).intersected(self.view.viewport().rect())
        if not rect.isEmpty():
            self.view.viewport().update(rect)

    def _row_rect(self, row: int) -> QRect:
        model = self.view.model()
        if model is None or row < 0 or row >= model.rowCount():
            return QRect()
        first = self.view.visualRect(model.index(row, 0))
        last = self.view.visualRect(
            model.index(row, model.columnCount() - 1)
        )
        return first.united(last)

    def sizeHint(self, option: Any, index: QModelIndex) -> QSize:
        hint = super().sizeHint(option, index)
        width = hint.width()
        if index.column() == self.name_column:
            width += APP_ICON_SLOT + NAME_CELL_PADDING
        elif index.column() == self.check_column:
            width = max(width, CHECK_BOX_SIZE + 24)
        return QSize(width, PROFILE_TABLE_ROW_HEIGHT)

    def _paint_check_indicator(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        box = QRect(
            option.rect.left()
            + (option.rect.width() - CHECK_BOX_SIZE) // 2,
            option.rect.top()
            + (option.rect.height() - CHECK_BOX_SIZE) // 2,
            CHECK_BOX_SIZE,
            CHECK_BOX_SIZE,
        )
        paint_check_box(
            painter,
            box,
            checked=(
                index.data(Qt.ItemDataRole.CheckStateRole)
                == Qt.CheckState.Checked
            ),
            hovered=self.hover_row == index.row(),
            enabled=not bool(index.data(self.excluded_role)),
        )

    def _paint_name(
        self, painter: QPainter, option: Any, index: QModelIndex, item: Any
    ) -> None:
        text_option = QStyleOptionViewItem(option)
        icon_x = option.rect.left() + NAME_CELL_PADDING
        icon_y = (
            option.rect.top() + (option.rect.height() - APP_ICON_SIZE) // 2
        )
        target = str(self._icon_path(item) or "")
        pixmap = self.app_icons.lookup(target)
        if pixmap is None:
            self.view.schedule_icon_prewarm()
            pixmap = self.app_icons.fallback_pixmap()
        painter.drawPixmap(QPoint(icon_x, icon_y), pixmap)
        text_option.rect = option.rect.adjusted(APP_ICON_SLOT, 0, 0, 0)
        super().paint(painter, text_option, index)

    def _paint_separator(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        if (
            index.column() >= self.column_count - 1
            or index.column() == self.check_column
        ):
            return
        painter.save()
        painter.setPen(QColor(GRID_LINE))
        x = option.rect.right()
        painter.drawLine(x, option.rect.top(), x, option.rect.bottom())
        painter.restore()

    def paint(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        item = index.data(self.item_role)
        if item is None:
            super().paint(painter, option, index)
            return
        checked = bool(index.data(self.checked_role))
        excluded = bool(index.data(self.excluded_role))
        paint_option = option
        if excluded:
            paint_option = QStyleOptionViewItem(option)
            paint_option.state &= ~QStyle.StateFlag.State_Enabled
        hovered = self.hover_row == index.row()
        if checked:
            painter.fillRect(option.rect, QColor(SELECTION_BG))
        elif hovered:
            painter.fillRect(option.rect, QColor(HOVER_ROW_BG))
        first_column = (
            self.name_column
            if self.view.isColumnHidden(self.check_column)
            else self.check_column
        )
        if checked and index.column() == first_column:
            paint_selection_strip(
                painter, self.view, option, index, self.checked_role
            )

        if index.column() == self.check_column:
            self._paint_check_indicator(painter, paint_option, index)
        elif index.column() == self.name_column:
            self._paint_name(painter, paint_option, index, item)
        else:
            super().paint(painter, paint_option, index)
        self._paint_separator(painter, paint_option, index)


# Ширины колонок таблиц выбора: по умолчанию колонка шире своей самой
# длинной строки (плюс запас под отступы), а не растягивается под окно.
# Двойной клик по границе в заголовке повторяет подгонку для одной колонки.
TABLE_CELL_PADDING = 12


def fit_column_to_contents(view: QTableView, column: int) -> None:
    """Подогнать одну колонку под максимальную длину строк и заголовка."""

    header = view.horizontalHeader()
    if (
        not 0 <= column < header.count()
        or header.isSectionHidden(column)
        or header.sectionResizeMode(column) == QHeaderView.ResizeMode.Stretch
    ):
        return
    content = view.sizeHintForColumn(column)
    if content < 0:
        content = 0
    width = max(content, header.sectionSizeHint(column)) + TABLE_CELL_PADDING
    view.setColumnWidth(column, max(width, MIN_COLUMN_WIDTH))


def fit_columns_to_contents(view: QTableView) -> None:
    """Выставить ширины всех видимых колонок по их содержимому."""

    header = view.horizontalHeader()
    for column in range(header.count()):
        fit_column_to_contents(view, column)


class CheckableTable(QTableView):
    """Общая таблица выбора с галочками для пикеров и «Из запущенных».

    Клик по строке переключает галочку. Сортировка: клик по заголовку
    сортирует по колонке (первый раз — в первичном порядке), повторный
    клик меняет направление. Сброса к умолчанию нет: приложение лишь
    изначально отсортировано по названию. Если отметки менялись после
    сортировки по «Выбору», повторный клик сначала пересортировывает в
    первичном порядке. Ширины колонок адаптивны по содержимому; двойной
    клик по границе заголовка подгоняет одну колонку под максимум строк.
    Протяжка ЛКМ с автопрокруткой у края работает одинаково во всех
    таблицах выбора.
    """

    rows_dragged = Signal(list, bool)  # id строк, целевое состояние
    drag_finished = Signal()  # отпущена ЛКМ после протяжки

    object_name = "checkableTable"
    sort_column_keys: dict[int, str] = {}
    default_sort: dict[str, Any] = {"key": "name", "descending": True}
    delegate_factory: type[ProfileAppsDelegate] = ProfileAppsDelegate
    path_fills_viewport = True
    check_column_width = CHECK_COLUMN_WIDTH
    check_column = PROFILE_TABLE_CHECK
    path_column: int | None = PROFILE_TABLE_PATH

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        icon_cache: AppIconCache | None = None,
        column_widths: dict[str, int] | None = None,
        on_column_widths: Callable[[dict[str, int]], None] | None = None,
        show_path: bool = True,
        show_checkboxes: bool = True,
    ) -> None:
        super().__init__(parent)
        self._saved_column_widths = (
            dict(column_widths) if isinstance(column_widths, dict) else {}
        )
        self._on_column_widths = on_column_widths
        self._column_save_timer = QTimer(self)
        self._column_save_timer.setSingleShot(True)
        self._column_save_timer.setInterval(COLUMN_WIDTH_SAVE_DELAY_MS)
        self._column_save_timer.timeout.connect(self._save_column_widths)
        self.setObjectName(self.object_name)
        self.setMouseTracking(True)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(False)
        self.setShowGrid(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(PROFILE_TABLE_ROW_HEIGHT)
        self._drag_active = False
        self._drag_target = False
        self._drag_last_row: int | None = None
        self._drag_pos: QPoint | None = None
        self._drag_start_pos: QPoint | None = None
        self._drag_scroll_started = False
        self._drag_scroll_timer = QTimer(self)
        self._drag_scroll_timer.setInterval(DRAG_SCROLL_INTERVAL_MS)
        self._drag_scroll_timer.timeout.connect(self._auto_scroll_step)
        self._fitting_columns = False
        self._visibility_changing = False
        self._columns_user_resized = False
        self._shown_fit_done = False
        self._show_path = bool(show_path)
        self._show_checkboxes = bool(show_checkboxes)
        header = CenteredCheckHeader(Qt.Orientation.Horizontal, self)
        header.check_column = self.check_column
        self.setHorizontalHeader(header)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        # Колонка-заглушка должна ужиматься до нуля, иначе при почти
        # заполненной ширине появляется лишняя горизонтальная прокрутка.
        header.setMinimumSectionSize(0)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.sectionClicked.connect(self._on_header_clicked)
        header.sectionHandleDoubleClicked.connect(
            self._on_section_handle_double_clicked
        )
        header.sectionResized.connect(self._on_column_resized)
        header.setToolTip(SORT_HINT)
        self.app_delegate = self.delegate_factory(self)
        if icon_cache is not None:
            self.app_delegate.app_icons = icon_cache
        self.setItemDelegate(self.app_delegate)
        self._icon_prewarm_timer = QTimer(self)
        self._icon_prewarm_timer.setInterval(ICON_PREWARM_INTERVAL_MS)
        self._icon_prewarm_timer.timeout.connect(self._prewarm_icons_step)
        self.empty_label = EmptyStateLabel(self.viewport())
        self.empty_label.setObjectName("emptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.empty_label.hide()
        self._empty_text = tr("common.empty")

    def setModel(self, model: Any) -> None:
        super().setModel(model)
        if model is not None:
            model.modelReset.connect(self._on_model_reset)
        header = self.horizontalHeader()
        if header.count() > 0:
            # Последняя колонка-заглушка тянется на остаток ширины, как в
            # основной таблице; реальные колонки остаются Interactive.
            header.setSectionResizeMode(
                header.count() - 1, QHeaderView.ResizeMode.Stretch
            )
        self.set_column_visibility(
            show_path=self._show_path,
            show_checkboxes=self._show_checkboxes,
        )
        self._update_sort_indicator()
        self._update_empty()
        self.fit_columns_to_contents()

    def set_column_visibility(
        self,
        *,
        show_path: bool | None = None,
        show_checkboxes: bool | None = None,
    ) -> None:
        """Скрыть/показать «Выбор» и «Путь», не меняя индексы модели."""

        if show_path is not None:
            self._show_path = bool(show_path)
        if show_checkboxes is not None:
            self._show_checkboxes = bool(show_checkboxes)
        header = self.horizontalHeader()
        if header.count() == 0:
            return
        self._visibility_changing = True
        try:
            if 0 <= self.check_column < header.count():
                header.setSectionHidden(
                    self.check_column, not self._show_checkboxes
                )
            if self.path_column is not None and 0 <= self.path_column < header.count():
                header.setSectionHidden(
                    self.path_column, not self._show_path
                )
        finally:
            self._visibility_changing = False

    def schedule_icon_prewarm(self) -> None:
        """Запустить idle-прогрев иконок видимых строк (если окно видно)."""

        timer = getattr(self, "_icon_prewarm_timer", None)
        if timer is not None and self.isVisible() and not timer.isActive():
            timer.start()

    def _prewarm_icons_step(self) -> None:
        delegate = self.app_delegate
        name_column = getattr(delegate, "name_column", PROFILE_TABLE_NAME)
        try:
            more = prewarm_visible_icons(self, delegate, name_column)
        except Exception:
            LOG.exception(tr("app.log.error.icons_warm"))
            more = False
        if not more:
            self._icon_prewarm_timer.stop()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.schedule_icon_prewarm()

    def _on_model_reset(self) -> None:
        if self._drag_active:
            self._finish_drag()
        self._update_empty()
        self._update_sort_indicator()
        scroll = self.horizontalScrollBar().value()
        if not self._columns_user_resized:
            self.fit_columns_to_contents()
        self.horizontalScrollBar().setValue(scroll)
        self.schedule_icon_prewarm()

    def fit_columns_to_contents(self) -> None:
        """Ширины колонок: сохранённые/умолчания, иначе по содержимому."""

        header = self.horizontalHeader()
        if header.count() == 0 or self._fitting_columns:
            return
        self._fitting_columns = True
        try:
            # «Выбор» по умолчанию — единая узкая колонка под чекбокс
            # в заголовке; остальные колонки получают сохранённые ширины
            # или умолчания малых таблиц без дорогого sizeHintForColumn
            # по всем строкам (иначе открытие пикера на 500 приложениях
            # тратит ~100 мс впустую).
            self.setColumnWidth(PROFILE_TABLE_CHECK, self.check_column_width)
            widths = self._saved_column_widths
            if not widths:
                widths = {
                    key: value
                    for key, value in SMALL_COLUMN_WIDTH_DEFAULTS.items()
                }
            filler = self._filler_column()
            for column, key in self.sort_column_keys.items():
                if column == filler:
                    continue
                value = widths.get(key)
                if type(value) is int and not isinstance(value, bool):
                    self.setColumnWidth(
                        column, max(value, MIN_COLUMN_WIDTH)
                    )
                else:
                    fit_column_to_contents(self, column)
        finally:
            self._fitting_columns = False
        self._columns_user_resized = bool(self._saved_column_widths)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._fit_path_to_viewport()
        QTimer.singleShot(0, self, self._fit_path_to_viewport)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._fit_path_to_viewport()
        QTimer.singleShot(0, self, self._fit_path_to_viewport)

    def _fit_path_to_viewport(self) -> None:
        """Колонка «Путь» занимает остаток ширины, чтобы были видны все колонки."""

        if self.path_column is None or self._fitting_columns:
            return
        header = self.horizontalHeader()
        model = self.model()
        if model is None or header.count() == 0:
            return
        if header.isSectionHidden(self.path_column):
            return
        viewport_width = self.viewport().width()
        if viewport_width <= 0:
            return
        filler = self._filler_column()
        fixed = 0
        for column in range(header.count()):
            if (
                column == self.path_column
                or column == filler
                or header.isSectionHidden(column)
            ):
                continue
            fixed += self.columnWidth(column)
        available = viewport_width - fixed - 2
        current = self.columnWidth(self.path_column)
        user_sized = bool(self._saved_column_widths) or self._columns_user_resized
        if user_sized or not self.path_fills_viewport:
            # Ручные и штатные ширины уважаем, но не даём «Пути» вытолкнуть
            # колонки за пределы таблицы.
            target = current if current <= available else max(
                MIN_COLUMN_WIDTH, available
            )
        else:
            target = max(MIN_COLUMN_WIDTH, available)
        if current == target:
            return
        self._fitting_columns = True
        try:
            self.setColumnWidth(self.path_column, target)
        finally:
            self._fitting_columns = False

    def flush_column_widths(self) -> None:
        """Записать отложенные ширины колонок таблицы выбора."""

        if self._column_save_timer.isActive():
            self._column_save_timer.stop()
            self._save_column_widths()

    def _save_column_widths(self) -> None:
        callback = self._on_column_widths
        if callback is None:
            return
        widths: dict[str, int] = {}
        for column, key in self.sort_column_keys.items():
            if column == self._filler_column():
                continue
            widths[key] = max(self.columnWidth(column), MIN_COLUMN_WIDTH)
        self._saved_column_widths = dict(widths)
        callback(widths)

    def _filler_column(self) -> int | None:
        model = self.model()
        if model is None or model.columnCount() == 0:
            return None
        return model.columnCount() - 1

    def _on_column_resized(
        self, column: int, _old_size: int, _new_size: int
    ) -> None:
        if (
            self._fitting_columns
            or self._visibility_changing
            or column == self._filler_column()
        ):
            return
        if _new_size < MIN_COLUMN_WIDTH:
            self._fitting_columns = True
            try:
                self.setColumnWidth(column, MIN_COLUMN_WIDTH)
            finally:
                self._fitting_columns = False
        self._columns_user_resized = True
        if self._on_column_widths is not None and hasattr(
            self, "_column_save_timer"
        ):
            self._column_save_timer.start()

    def _on_section_handle_double_clicked(self, column: int) -> None:
        """Двойной клик по границе в заголовке — колонка по длине строк."""

        if (
            self._fitting_columns
            or self._visibility_changing
            or column == self._filler_column()
        ):
            return
        self._fitting_columns = True
        try:
            fit_column_to_contents(self, column)
        finally:
            self._fitting_columns = False
        self._columns_user_resized = True
        if self._on_column_widths is not None:
            self._column_save_timer.start()

    def _align_scrollbars_now(self) -> None:
        align_table_scrollbars(self)

    def _schedule_scrollbar_align(self) -> None:
        align_table_scrollbars(self)
        # QAbstractScrollArea пересобирает контейнеры скроллбаров уже после
        # resize/show, поэтому повторяем выравнивание на следующем тике.
        QTimer.singleShot(0, self, self._align_scrollbars_now)

    def updateGeometries(self) -> None:
        super().updateGeometries()
        self._schedule_scrollbar_align()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._schedule_scrollbar_align()
        self._place_empty_label()
        self.schedule_icon_prewarm()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._schedule_scrollbar_align()
        if not self._shown_fit_done:
            self._shown_fit_done = True
            if not self._columns_user_resized:
                self.fit_columns_to_contents()
        self.schedule_icon_prewarm()

    def _update_sort_indicator(self) -> None:
        model = self.model()
        header = self.horizontalHeader()
        if model is None or not hasattr(model, "sort_key"):
            header.setSortIndicatorShown(False)
            return
        header.setSortIndicatorShown(True)
        column = {v: k for k, v in self.sort_column_keys.items()}.get(
            model.sort_key, 1
        )
        order = (
            Qt.SortOrder.DescendingOrder
            if model.sort_descending
            else Qt.SortOrder.AscendingOrder
        )
        header.setSortIndicator(column, order)

    def _on_header_clicked(self, section: int) -> None:
        model = self.model()
        if model is None or not hasattr(model, "set_sort"):
            return
        key = self.sort_column_keys.get(section)
        if key is None:
            return
        if key != model.sort_key:
            descending = True
        elif model.sort_stale:
            descending = True
        else:
            descending = not model.sort_descending
        model.set_sort(key, descending, force=True)
        self._update_sort_indicator()

    def set_empty_text(self, text: str) -> None:
        self._empty_text = text
        self._update_empty()

    def _update_empty(self) -> None:
        model = self.model()
        empty = model is None or model.rowCount() == 0
        self.empty_label.setText(self._empty_text if empty else "")
        self.empty_label.setVisible(empty)
        self._place_empty_label()

    def _place_empty_label(self) -> None:
        self.empty_label.setGeometry(self.viewport().rect())

    @property
    def drag_active(self) -> bool:
        """Идёт ли протяжка выбора (ЛКМ зажата с нажатия на строку)."""

        return self._drag_active

    def mouseMoveEvent(self, event: Any) -> None:
        position = event.position().toPoint()
        index = self.indexAt(position)
        self.app_delegate.set_hover(index.row() if index.isValid() else -1)
        if (
            self._drag_active
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self._drag_pos = position
            if (
                not self._drag_scroll_started
                and self._drag_start_pos is not None
                and (position - self._drag_start_pos).manhattanLength()
                >= DRAG_SCROLL_START_DISTANCE
            ):
                self._drag_scroll_started = True
                self._drag_scroll_timer.start()
            row = self._row_at_y(position.y())
            if row is not None:
                self._drag_to_row(row)
        super().mouseMoveEvent(event)

    def _row_at_y(self, y: int) -> int | None:
        model = self.model()
        if model is None or model.rowCount() == 0:
            return None
        viewport = self.viewport()
        if y < 0:
            y = 0
        elif y >= viewport.height():
            y = viewport.height() - 1
        index = self.indexAt(QPoint(viewport.width() // 2, y))
        return index.row() if index.isValid() else None

    def _drag_to_row(self, row: int) -> None:
        model = self.model()
        last = self._drag_last_row
        if model is None or last is None:
            self._drag_last_row = row
            return
        if last == row:
            return
        step = 1 if row > last else -1
        pending: list[str] = []
        for number in range(last + step, row + step, step):
            if not (0 <= number < model.rowCount()):
                continue
            item_id = model.row_id(number)
            if (
                item_id is not None
                and not model.is_row_excluded(number)
                and model.is_row_checked(number) != self._drag_target
            ):
                pending.append(item_id)
        self._drag_last_row = row
        if pending:
            self.rows_dragged.emit(pending, self._drag_target)

    def _auto_scroll_amount(self, y: int) -> int:
        height = self.viewport().height()
        if y < DRAG_SCROLL_MARGIN:
            depth = (DRAG_SCROLL_MARGIN - max(y, 0)) / DRAG_SCROLL_MARGIN
            return -max(1, round(DRAG_SCROLL_MAX_STEP * depth**1.5))
        if y > height - DRAG_SCROLL_MARGIN:
            distance = max(0, height - 1 - y)
            depth = (DRAG_SCROLL_MARGIN - distance) / DRAG_SCROLL_MARGIN
            return max(1, round(DRAG_SCROLL_MAX_STEP * depth**1.5))
        return 0

    def _auto_scroll_step(self) -> None:
        if not self._drag_active or self._drag_pos is None:
            return
        y = self._drag_pos.y()
        step = self._auto_scroll_amount(y)
        if not step:
            return
        bar = self.verticalScrollBar()
        before = bar.value()
        bar.setValue(before + step)
        if bar.value() == before:
            return
        row = self._row_at_y(y)
        if row is not None:
            self._drag_to_row(row)

    def leaveEvent(self, event: Any) -> None:
        self.app_delegate.set_hover(-1)
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            index = self.indexAt(position)
            model = self.model()
            if index.isValid() and model is not None and hasattr(
                model, "row_id"
            ):
                row = index.row()
                item_id = model.row_id(row)
                if item_id is not None and not model.is_row_excluded(row):
                    self._set_current_keep_scroll(index)
                    target = not model.is_row_checked(row)
                    self._drag_active = True
                    self._drag_target = target
                    self._drag_last_row = row
                    self._drag_pos = position
                    self._drag_start_pos = position
                    self._drag_scroll_started = False
                    self.rows_dragged.emit([item_id], target)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._drag_active
        ):
            self._finish_drag()
            return
        super().mouseReleaseEvent(event)

    def _finish_drag(self) -> None:
        self._drag_active = False
        self._drag_last_row = None
        self._drag_pos = None
        self._drag_start_pos = None
        self._drag_scroll_started = False
        self._drag_scroll_timer.stop()
        self.drag_finished.emit()

    def _set_current_keep_scroll(self, index: QModelIndex) -> None:
        """Сделать строку текущей, не сдвигая прокрутку таблицы."""

        horizontal = self.horizontalScrollBar().value()
        vertical = self.verticalScrollBar().value()
        self.setCurrentIndex(index)
        if self.horizontalScrollBar().value() != horizontal:
            self.horizontalScrollBar().setValue(horizontal)
        if self.verticalScrollBar().value() != vertical:
            self.verticalScrollBar().setValue(vertical)

    def keyPressEvent(self, event: Any) -> None:
        """Space переключает галочку текущей строки (как в главной таблице)."""

        if event.key() == Qt.Key.Key_Space:
            index = self.currentIndex()
            model = self.model()
            if (
                index.isValid()
                and model is not None
                and hasattr(model, "row_id")
            ):
                row = index.row()
                item_id = model.row_id(row)
                if item_id is not None and not model.is_row_excluded(row):
                    target = not model.is_row_checked(row)
                    self.rows_dragged.emit([item_id], target)
                    event.accept()
                    return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Enter не перехватываем: пусть событие дойдёт до диалога и
            # нажмёт кнопку по умолчанию («Сохранить»/«Добавить»).
            event.ignore()
            return
        super().keyPressEvent(event)


class ProfileAppsTable(CheckableTable):
    """Таблица пикера профиля (Выбор / Приложение / Путь)."""

    object_name = "profileAppsTable"
    sort_column_keys = PROFILE_SORT_COLUMN_KEYS
    default_sort = PROFILE_SORT_DEFAULTS
    check_column = PROFILE_TABLE_CHECK
    path_column = PROFILE_TABLE_PATH


class RunningAppsModel(QAbstractTableModel):
    """Строки окна «Из запущенных и окон» с галочками и поиском.

    Ключ записи — нормализованный exe и аргументы командной строки: он
    переживает перечитывание списка. Уже добавленные строки входят в
    ``listed_keys``, показываются приглушёнными и не отмечаются.
    """

    check_changed = Signal(str, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._all_apps: list[RunningApplication] = []
        self._excluded: set[str] = set()
        self._checked: set[str] = set()
        self._excluded_hint = tr("dialog.running.excluded_hint")
        self._query = ""
        self._sort_key = RUNNING_SORT_DEFAULTS["key"]
        self._sort_descending = RUNNING_SORT_DEFAULTS["descending"]
        self._sort_stale = False
        self._apps: list[RunningApplication] = []

    @staticmethod
    def _text(value: str) -> str:
        return (value or "").casefold().replace("ё", "е")

    @staticmethod
    def key_for(application: RunningApplication) -> str:
        return running_app_key(application)

    @property
    def sort_key(self) -> str:
        return self._sort_key

    @property
    def sort_descending(self) -> bool:
        return self._sort_descending

    @property
    def sort_stale(self) -> bool:
        return self._sort_stale

    def set_items(
        self,
        applications: Iterable[RunningApplication],
        *,
        listed_keys: Iterable[str] = (),
        keep_checked: Iterable[str] = (),
    ) -> None:
        apps = list(applications)
        valid_keys = {self.key_for(app) for app in apps}
        excluded = {
            str(key) for key in listed_keys if str(key) in valid_keys
        }
        checked = {
            str(key)
            for key in keep_checked
            if str(key) in valid_keys and str(key) not in excluded
        }
        self.beginResetModel()
        self._all_apps = apps
        self._excluded = excluded
        self._checked = checked
        self._sort_stale = False
        self._apps = self._build_visible()
        self.endResetModel()

    def _build_visible(self) -> list[RunningApplication]:
        if self._query:
            apps = [
                app
                for app in self._all_apps
                if self._query
                in " ".join(
                    (
                        app.name,
                        app.app_name,
                        app.exe,
                        app.window_title,
                    )
                ).casefold()
            ]
        else:
            apps = list(self._all_apps)
        text = self._text
        reverse = not self._sort_descending
        if self._sort_key == "check":
            ordered = sorted(
                apps, key=lambda app: text(app.name), reverse=reverse
            )
            return sorted(
                ordered,
                key=lambda app: self.key_for(app) in self._checked,
                reverse=self._sort_descending,
            )
        if self._sort_key == "path":
            return sorted(
                apps,
                key=lambda app: (text(app.exe), text(app.name)),
                reverse=reverse,
            )
        if self._sort_key == "window":
            return sorted(
                apps,
                key=lambda app: (
                    text(app.window_title),
                    text(app.name),
                ),
                reverse=reverse,
            )
        return sorted(
            apps, key=lambda app: text(app.name), reverse=reverse
        )

    def set_filter(self, text: str) -> None:
        query = (text or "").strip().casefold()
        if query == self._query:
            return
        self.beginResetModel()
        self._query = query
        self._apps = self._build_visible()
        self._sort_stale = False
        self.endResetModel()

    def set_sort(
        self, key: str, descending: bool, *, force: bool = False
    ) -> None:
        if key not in RUNNING_SORT_COLUMN_KEYS.values():
            return
        descending = bool(descending)
        if (
            not force
            and key == self._sort_key
            and descending == self._sort_descending
            and not self._sort_stale
        ):
            return
        self.beginResetModel()
        self._sort_key = key
        self._sort_descending = descending
        self._sort_stale = False
        self._apps = self._build_visible()
        self.endResetModel()

    def item_at(self, row: int) -> RunningApplication | None:
        if 0 <= row < len(self._apps):
            return self._apps[row]
        return None

    def row_id(self, row: int) -> str | None:
        app = self.item_at(row)
        return None if app is None else self.key_for(app)

    def is_row_excluded(self, row: int) -> bool:
        key = self.row_id(row)
        return key is not None and key in self._excluded

    def is_row_checked(self, row: int) -> bool:
        key = self.row_id(row)
        return key is not None and key in self._checked

    def checked_keys(self) -> tuple[str, ...]:
        return tuple(
            self.key_for(app)
            for app in self._all_apps
            if self.key_for(app) in self._checked
        )

    def checked_items(self) -> tuple[RunningApplication, ...]:
        return tuple(
            app for app in self._all_apps if self.key_for(app) in self._checked
        )

    def is_checked(self, key: str) -> bool:
        return key in self._checked

    def set_checked(self, key: str, checked: bool) -> bool:
        valid_keys = {self.key_for(app) for app in self._all_apps}
        if key not in valid_keys or key in self._excluded:
            return False
        if checked == (key in self._checked):
            return True
        if checked:
            self._checked.add(key)
        else:
            self._checked.discard(key)
        self._mark_selection_changed()
        self._emit_rows_changed()
        self.check_changed.emit(key, checked)
        return True

    def set_many_checked(
        self, keys: Iterable[str], checked: bool
    ) -> tuple[str, ...]:
        valid_keys = {self.key_for(app) for app in self._all_apps}
        changed: list[str] = []
        for key in dict.fromkeys(str(item) for item in keys):
            if key not in valid_keys or key in self._excluded:
                continue
            if checked == (key in self._checked):
                continue
            if checked:
                self._checked.add(key)
            else:
                self._checked.discard(key)
            changed.append(key)
        if changed:
            self._mark_selection_changed()
            self._emit_rows_changed()
        return tuple(changed)

    def clear_checked(self) -> tuple[str, ...]:
        if not self._checked:
            return ()
        removed = self.checked_keys()
        self._checked.clear()
        self._mark_selection_changed()
        self._emit_rows_changed()
        for key in removed:
            self.check_changed.emit(key, False)
        return removed

    def _mark_selection_changed(self) -> None:
        if self._sort_key == "check":
            self._sort_stale = True

    def _emit_rows_changed(self) -> None:
        if not self._apps:
            return
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self._apps) - 1, len(RUNNING_TABLE_HEADERS) - 1),
            [
                Qt.ItemDataRole.CheckStateRole,
                RUNNING_CHECKED_ROLE,
            ],
        )

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._apps)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(RUNNING_TABLE_HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(
            RUNNING_TABLE_HEADERS
        ):
            if section == RUNNING_TABLE_CHECK:
                if role == Qt.ItemDataRole.DisplayRole:
                    return ""
                if role == Qt.ItemDataRole.TextAlignmentRole:
                    return int(Qt.AlignmentFlag.AlignCenter)
                return None
            if role == Qt.ItemDataRole.DisplayRole:
                return RUNNING_TABLE_HEADERS[section]
        return None

    def data(
        self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._apps)):
            return None
        app = self._apps[index.row()]
        key = self.key_for(app)
        column = index.column()
        if role == RUNNING_ITEM_ROLE:
            return app
        if role == RUNNING_CHECKED_ROLE:
            return key in self._checked
        if role == RUNNING_EXCLUDED_ROLE:
            return key in self._excluded
        if column == RUNNING_TABLE_CHECK:
            if role == Qt.ItemDataRole.CheckStateRole:
                return (
                    Qt.CheckState.Checked
                    if key in self._checked
                    else Qt.CheckState.Unchecked
                )
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(Qt.AlignmentFlag.AlignCenter)
            if (
                role == Qt.ItemDataRole.ToolTipRole
                and key in self._excluded
            ):
                return self._excluded_hint
            return None
        if column == RUNNING_TABLE_NAME:
            if role in (
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.EditRole,
            ):
                return app.name
            if role == Qt.ItemDataRole.ToolTipRole:
                if key in self._excluded:
                    return self._excluded_hint
                return app.exe
        elif column == RUNNING_TABLE_PATH:
            if role in (
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.EditRole,
            ):
                return app.exe
            if role == Qt.ItemDataRole.ToolTipRole:
                return app.exe
        elif column == RUNNING_TABLE_WINDOW:
            if role in (
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.EditRole,
            ):
                return app.window_title
            if role == Qt.ItemDataRole.ToolTipRole:
                return app.window_title or None
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid() or self.item_at(index.row()) is None:
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if (
            index.column() == RUNNING_TABLE_CHECK
            and not self.is_row_excluded(index.row())
        ):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(
        self,
        index: QModelIndex,
        value: Any,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if (
            not index.isValid()
            or index.column() != RUNNING_TABLE_CHECK
            or role != Qt.ItemDataRole.CheckStateRole
        ):
            return False
        key = self.row_id(index.row())
        if key is None:
            return False
        state = Qt.CheckState(value)
        return self.set_checked(key, state == Qt.CheckState.Checked)


class RunningAppsDelegate(ProfileAppsDelegate):
    """Отрисовка строк импорта запущенных приложений."""

    def __init__(self, view: QTableView) -> None:
        super().__init__(
            view,
            item_role=RUNNING_ITEM_ROLE,
            checked_role=RUNNING_CHECKED_ROLE,
            excluded_role=RUNNING_EXCLUDED_ROLE,
            check_column=RUNNING_TABLE_CHECK,
            name_column=RUNNING_TABLE_NAME,
            column_count=len(RUNNING_TABLE_HEADERS),
            icon_path=lambda app: app.exe,
        )


class RunningAppsTable(CheckableTable):
    """Таблица окна «Из запущенных и окон»."""

    object_name = "runningAppsTable"
    sort_column_keys = RUNNING_SORT_COLUMN_KEYS
    default_sort = RUNNING_SORT_DEFAULTS
    delegate_factory = RunningAppsDelegate
    check_column = RUNNING_TABLE_CHECK
    path_column = RUNNING_TABLE_PATH
    path_fills_viewport = False


class ProfileAppPickerDialog(CenteredDialog):
    """Модальный выбор приложений для правила профиля.

    Окно намеренно узкое: поиск, счётчик выбранного, кнопка «Снять выбор»,
    таблица и «Отмена/Сохранить». Приложения из противоположного списка
    показываются приглушёнными и не отмечаются, чтобы один профиль не
    содержал программу одновременно в запуске и закрытии.
    """

    def __init__(
        self,
        apps: Iterable[AppInfo],
        *,
        title: str,
        checked_ids: Iterable[str] = (),
        excluded_ids: Iterable[str] = (),
        excluded_hint: str = "",
        parent: QWidget | None = None,
        icon_cache: AppIconCache | None = None,
        column_widths: dict[str, int] | None = None,
        on_column_widths: Callable[[dict[str, int]], None] | None = None,
        show_path: bool = True,
        show_checkboxes: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        width, height = DIALOG_SIZE_DEFAULTS[DIALOG_PROFILE_PICKER]
        self.resize(width, height)
        self.setMinimumSize(600, 420)

        main = build_dialog_layout(self)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(DIALOG_FOOTER_SPACING)
        self.search_field = SearchField(tr("dialog.profile.picker.search_placeholder"))
        self.search_edit = self.search_field.edit
        toolbar.addWidget(self.search_field, 1)

        self.count_label = QLabel(tr("dialog.profile.picker.count", count=0))
        self.count_label.setObjectName("profileCount")
        toolbar.addWidget(self.count_label)

        self.clear_selection_button = dialog_button(
            tr("common.clear_selection"), object_name="ghostPill"
        )
        self.clear_selection_button.clicked.connect(
            self._on_clear_selection
        )
        toolbar.addWidget(self.clear_selection_button)
        main.addLayout(toolbar)

        self.model = ProfileAppsModel(
            apps,
            checked_ids,
            self,
            excluded_ids=excluded_ids,
            excluded_hint=excluded_hint,
        )
        self.table = ProfileAppsTable(
            icon_cache=icon_cache,
            column_widths=column_widths,
            on_column_widths=on_column_widths,
            show_path=show_path,
            show_checkboxes=show_checkboxes,
        )
        self.table.setModel(self.model)
        self.table.rows_dragged.connect(self._on_rows_dragged)
        self.finished.connect(lambda _result: self.table.flush_column_widths())
        self.table_card = TableCard(self.table)
        main.addWidget(self.table_card, 1)

        footer = build_dialog_footer(main)
        self.cancel_button = dialog_button(tr("common.cancel"))
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.save_button = dialog_button(tr("common.save"), primary=True)
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        footer.addWidget(self.save_button)

        self.search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.search_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.search_shortcut.activated.connect(self.search_field.focus_edit)
        self.search_edit.textChanged.connect(self.model.set_filter)
        self.model.check_changed.connect(self._on_check_changed)
        set_dialog_tab_order(
            self.search_edit,
            self.clear_selection_button,
            self.table,
            self.cancel_button,
            self.save_button,
        )
        apply_pointing_cursors(self)
        self.initial_focus_widget = self.table
        self._field_focus_dismisser = FieldFocusDismisser(
            self,
            self.search_field,
            self.table,
            edit=self.search_edit,
        )
        self._update_count()

    def selected_ids(self) -> list[str]:
        return list(self.model.checked_ids())

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self.table, self.table._fit_path_to_viewport)

    def _on_check_changed(self, *_args: Any) -> None:
        self._update_count()

    def _on_rows_dragged(
        self, app_ids: list[str], checked: bool
    ) -> None:
        self.model.set_many_checked(app_ids, checked)
        self._update_count()

    def _update_count(self, *_args: Any) -> None:
        count = len(self.model.checked_ids())
        self.count_label.setText(
            tr("dialog.profile.picker.count", count=count)
        )
        self.clear_selection_button.setEnabled(count > 0)
        self.clear_selection_button.setToolTip(
            tr("common.clear_selection.tooltip", count=count)
            if count
            else tr("common.clear_selection")
        )

    def _on_clear_selection(self) -> None:
        self.model.clear_checked()
        self._update_count()


class ProfileEditorDialog(CenteredDialog):
    """Компактный редактор профиля без пошагового мастера.

    Сверху — название и цвет в одной строке, ниже — две секции: что
    открыть и что закрыть (режим закрытия выбирается в выпадающем списке).
    Приложения выбираются в отдельном модальном пикере, а здесь остаётся
    список и точный предпросмотр плана. Диалог не содержит бизнес-логики:
    он собирает значения и отдаёт их callback-у окна.
    """

    SUMMARY_LIMIT = 5

    def __init__(
        self,
        apps: Iterable[AppInfo],
        *,
        profile: Profile | None = None,
        colors: Iterable[str] | None = None,
        default_color: str = "",
        on_save: Callable[
            [str | None, str, list[str], list[str], str, str],
            Profile | None,
        ]
        | None = None,
        preview: Callable[
            [list[str], list[str], str], PlanOverview | None
        ]
        | None = None,
        parent: QWidget | None = None,
        icon_cache: AppIconCache | None = None,
        dialog_sizes: dict[str, Any] | None = None,
        on_dialog_size: Callable[[str, int, int], None] | None = None,
        column_widths: dict[str, int] | None = None,
        on_column_widths: Callable[[dict[str, int]], None] | None = None,
        show_path: bool = True,
        show_checkboxes: bool = True,
    ) -> None:
        super().__init__(parent)
        self.apps = list(apps)
        self._icon_cache = icon_cache
        self._show_path = bool(show_path)
        self._show_checkboxes = bool(show_checkboxes)
        self._dialog_sizes = (
            dict(dialog_sizes) if isinstance(dialog_sizes, dict) else {}
        )
        self._on_dialog_size = on_dialog_size
        self._small_column_widths = (
            dict(column_widths) if isinstance(column_widths, dict) else {}
        )
        self._on_column_widths = on_column_widths
        self.profile_id = profile.id if profile is not None else None
        self._on_save = on_save
        self._preview = preview
        self._apps_by_id = {app.id: app for app in self.apps}

        palette = tuple(colors) if colors is not None else PROFILE_COLORS
        self.colors = palette or PROFILE_COLORS
        if profile is not None and profile.color in self.colors:
            initial_color = profile.color
        elif default_color in self.colors:
            initial_color = default_color
        else:
            initial_color = self.colors[0]
        self.selected_color = initial_color

        valid_ids = set(self._apps_by_id)
        launch_ids = [
            app_id
            for app_id in (profile.app_ids if profile is not None else ())
            if app_id in valid_ids
        ]
        launch_set = set(launch_ids)
        self.launch_ids = launch_ids
        self.close_ids = [
            app_id
            for app_id in (
                profile.close_app_ids if profile is not None else ()
            )
            if app_id in valid_ids and app_id not in launch_set
        ]
        mode = (
            profile.close_mode
            if profile is not None
            else DEFAULT_PROFILE_CLOSE_MODE
        )
        if mode not in PROFILE_CLOSE_MODES:
            mode = DEFAULT_PROFILE_CLOSE_MODE
        self.close_mode = mode

        heading = (
            tr("dialog.profile.edit.title")
            if profile is not None
            else tr("dialog.profile.edit.title_new")
        )
        self.setWindowTitle(heading)
        self.setModal(True)
        width, height = DIALOG_SIZE_DEFAULTS[DIALOG_PROFILE_EDITOR]
        self.resize(width, height)
        self.setMinimumSize(540, 400)

        main = build_dialog_layout(self, spacing=10)

        identity = QHBoxLayout()
        identity.setContentsMargins(0, 0, 0, 0)
        identity.setSpacing(10)
        self.color_button = QToolButton()
        self.color_button.setObjectName("profileColorButton")
        self.color_button.setFixedSize(30, 30)
        self.color_button.setToolTip(tr("dialog.profile.edit.color_tooltip"))
        self.color_button.setAccessibleName(tr("dialog.profile.edit.color_accessible"))
        self.color_button.clicked.connect(self._show_color_menu)
        identity.addWidget(
            self.color_button, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self.name_edit = FocusCursorLineEdit(profile.name if profile else "")
        self.name_edit.setObjectName("profileNameEdit")
        self.name_edit.setMaxLength(PROFILE_NAME_MAX_LENGTH)
        self.name_edit.setPlaceholderText(tr("dialog.profile.edit.name_placeholder"))
        self.name_edit.setAccessibleName(tr("dialog.profile.edit.name_placeholder"))
        self.name_edit.setFixedHeight(DIALOG_BUTTON_HEIGHT)
        self.name_edit.textChanged.connect(self._clear_error)
        self.name_edit.returnPressed.connect(self._on_save_clicked)
        identity.addWidget(self.name_edit, 1)
        main.addLayout(identity)

        self.error_label = QLabel("")
        self.error_label.setObjectName("profileError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        main.addWidget(self.error_label)

        launch_card, launch_layout = make_dialog_card()
        launch_card.setProperty("soft", True)
        launch_header = QHBoxLayout()
        launch_header.setSpacing(8)
        launch_title = QLabel(tr("dialog.profile.edit.launch_title"))
        launch_title.setObjectName("profileSectionTitle")
        launch_header.addWidget(
            launch_title, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.launch_count_label = QLabel("0")
        self.launch_count_label.setObjectName("profileSectionBadge")
        self.launch_count_label.setFixedHeight(22)
        self.launch_count_label.setMinimumWidth(24)
        self.launch_count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        launch_header.addWidget(
            self.launch_count_label, 0, Qt.AlignmentFlag.AlignVCenter
        )
        launch_header.addStretch(1)
        launch_layout.addLayout(launch_header)
        self.launch_pick_button = dialog_button(
            tr("dialog.profile.edit.pick_launch"), object_name="profilePickButton"
        )
        self.launch_pick_button.clicked.connect(self._open_launch_picker)
        launch_actions = QHBoxLayout()
        launch_actions.setContentsMargins(0, 0, 0, 0)
        launch_actions.addWidget(self.launch_pick_button)
        launch_actions.addStretch(1)
        launch_layout.addLayout(launch_actions)

        self.launch_list_label = QLabel("")
        self.launch_list_label.setObjectName("profileAppList")
        self.launch_list_label.setWordWrap(True)
        self.launch_list_label.setTextFormat(Qt.TextFormat.PlainText)
        self.launch_list_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        launch_layout.addWidget(self.launch_list_label)
        launch_layout.addStretch(1)

        close_card, close_layout = make_dialog_card()
        close_card.setProperty("soft", True)
        close_header = QHBoxLayout()
        close_header.setSpacing(8)
        close_title = QLabel(tr("dialog.profile.edit.close_title"))
        close_title.setObjectName("profileSectionTitle")
        close_header.addWidget(
            close_title, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.close_count_label = QLabel(tr("dialog.profile.edit.close_all_badge"))
        self.close_count_label.setObjectName("profileSectionBadge")
        self.close_count_label.setFixedHeight(22)
        self.close_count_label.setMinimumWidth(24)
        self.close_count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        close_header.addWidget(
            self.close_count_label, 0, Qt.AlignmentFlag.AlignVCenter
        )
        close_header.addStretch(1)
        close_layout.addLayout(close_header)
        self.close_pick_button = dialog_button(
            tr("dialog.profile.edit.pick_launch"), object_name="profilePickButton"
        )
        self.close_pick_button.clicked.connect(self._open_close_picker)
        close_actions = QHBoxLayout()
        close_actions.setContentsMargins(0, 0, 0, 0)
        close_actions.addWidget(self.close_pick_button)
        close_actions.addStretch(1)
        close_layout.addLayout(close_actions)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self.close_mode_combo = StyledComboBox()
        self.close_mode_combo.setObjectName("profileModeCombo")
        self.close_mode_combo.setFixedHeight(DIALOG_BUTTON_HEIGHT)
        self.close_mode_combo.setAccessibleName(tr("dialog.profile.edit.mode_accessible"))
        for value, label in PROFILE_CLOSE_MODE_LABELS:
            self.close_mode_combo.addItem(label, value)
        mode_index = self.close_mode_combo.findData(self.close_mode)
        self.close_mode_combo.setCurrentIndex(max(mode_index, 0))
        self.close_mode_combo.currentIndexChanged.connect(
            self._on_close_mode_changed
        )
        mode_row.addWidget(self.close_mode_combo)
        mode_row.addStretch(1)
        close_layout.addLayout(mode_row)

        self.close_list_title = QLabel("")
        self.close_list_title.setObjectName("profileAppHint")
        self.close_list_title.setWordWrap(True)
        self.close_list_title.setTextFormat(Qt.TextFormat.PlainText)
        close_layout.addWidget(self.close_list_title)

        self.close_list_label = QLabel("")
        self.close_list_label.setObjectName("profileAppHint")
        self.close_list_label.setWordWrap(True)
        self.close_list_label.setTextFormat(Qt.TextFormat.PlainText)
        self.close_list_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        close_layout.addWidget(self.close_list_label)
        close_layout.addStretch(1)
        sections_row = QHBoxLayout()
        sections_row.setContentsMargins(0, 0, 0, 0)
        sections_row.setSpacing(10)
        sections_row.addWidget(launch_card, 1)
        sections_row.addWidget(close_card, 1)
        main.addLayout(sections_row)

        self.preview_label = QLabel("")
        self.preview_label.setObjectName("profilePreview")
        self.preview_label.setWordWrap(True)
        self.preview_label.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_label.setContentsMargins(4, 0, 4, 0)
        self.preview_label.setVisible(False)
        main.addWidget(self.preview_label)

        footer = build_dialog_footer(main)
        self.cancel_button = dialog_button(tr("common.cancel"))
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.save_button = dialog_button(tr("common.save"), primary=True)
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._on_save_clicked)
        footer.addWidget(self.save_button)

        self._build_color_menu()
        self._select_color(initial_color)
        self._refresh_summary()
        set_dialog_tab_order(
            self.color_button,
            self.name_edit,
            self.launch_pick_button,
            self.close_mode_combo,
            self.close_pick_button,
            self.cancel_button,
            self.save_button,
        )
        apply_pointing_cursors(self)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.initial_focus_widget = self
        self._field_focus_dismisser = FieldFocusDismisser(
            self, self.name_edit, self
        )

    # ---------------------------------------------------------- цвет профиля

    def _build_color_menu(self) -> None:
        self.color_menu = style_popup_menu(QMenu(self))
        self.color_menu.setObjectName("profileColorMenu")
        action = QWidgetAction(self.color_menu)
        grid_widget = QWidget()
        grid_widget.setObjectName("profileColorGrid")
        grid = QGridLayout(grid_widget)
        grid.setContentsMargins(8, 8, 8, 8)
        grid.setSpacing(6)
        self.color_buttons: dict[str, QToolButton] = {}
        for position, color in enumerate(self.colors):
            button = QToolButton(grid_widget)
            button.setObjectName("profileColorSwatch")
            button.setCheckable(True)
            button.setToolTip(
                tr("dialog.profile.edit.color_swatch.tooltip", color=color)
            )
            button.setAccessibleName(tr("dialog.profile.edit.color_accessible"))
            button.setStyleSheet(
                f"QToolButton {{ background: {color}; border: 2px solid "
                "transparent; border-radius: 13px; padding: 0; }"
                f"QToolButton:hover {{ border-color: {theme.TEXT_MUTED}; }}"
                f"QToolButton:checked {{ border: 2px solid {theme.TEXT}; }}"
            )
            button.setFixedSize(26, 26)
            button.clicked.connect(
                lambda _checked=False, value=color: self._choose_color(value)
            )
            grid.addWidget(button, position // 5, position % 5)
            self.color_buttons[color] = button
        action.setDefaultWidget(grid_widget)
        self.color_menu.addAction(action)

    def _show_color_menu(self) -> None:
        self.color_menu.popup(
            self.color_button.mapToGlobal(
                QPoint(0, self.color_button.height() + 4)
            )
        )

    def _choose_color(self, color: str) -> None:
        self._select_color(color)
        self.color_menu.close()

    def _select_color(self, color: str) -> None:
        if color not in self.color_buttons:
            return
        self.selected_color = color
        for value, button in self.color_buttons.items():
            button.setChecked(value == color)
        self.color_button.setStyleSheet(
            f"QToolButton#profileColorButton {{ background: {color}; "
            f"border: 2px solid {theme.BORDER}; border-radius: 15px; "
            "padding: 0; }"
            f"QToolButton#profileColorButton:hover {{ border-color: "
            f"{theme.TEXT_MUTED}; }}"
            f"QToolButton#profileColorButton:pressed {{ border-color: "
            f"{theme.TEXT}; }}"
        )

    # ------------------------------------------------------- выбор приложений

    def _handle_small_column_widths(self, widths: dict[str, int]) -> None:
        self._small_column_widths = dict(widths)
        if self._on_column_widths is not None:
            self._on_column_widths(widths)

    def _open_launch_picker(self) -> None:
        excluded = (
            self.close_ids
            if self.close_mode in ("selected", "all_except")
            else []
        )
        picker = ProfileAppPickerDialog(
            self.apps,
            title=tr("dialog.profile.edit.picker.launch_title"),
            checked_ids=self.launch_ids,
            excluded_ids=excluded,
            excluded_hint=tr("dialog.profile.edit.picker.launch_excluded"),
            parent=self,
            icon_cache=self._icon_cache,
            column_widths=self._small_column_widths,
            on_column_widths=self._handle_small_column_widths,
            show_path=self._show_path,
            show_checkboxes=self._show_checkboxes,
        )
        apply_dialog_size(picker, self._dialog_sizes, DIALOG_PROFILE_PICKER)
        result = picker.exec()
        self._remember_picker_size(picker)
        if result != QDialog.DialogCode.Accepted:
            return
        self.launch_ids = picker.selected_ids()
        launch_set = set(self.launch_ids)
        self.close_ids = [
            app_id for app_id in self.close_ids if app_id not in launch_set
        ]
        self._refresh_summary()

    def _open_close_picker(self) -> None:
        if self.close_mode not in ("selected", "all_except"):
            return
        if self.close_mode == "all_except":
            title = tr("dialog.profile.edit.picker.except_title")
        else:
            title = tr("dialog.profile.edit.picker.close_title")
        picker = ProfileAppPickerDialog(
            self.apps,
            title=title,
            checked_ids=self.close_ids,
            excluded_ids=self.launch_ids,
            excluded_hint=tr("dialog.profile.edit.picker.close_excluded"),
            parent=self,
            icon_cache=self._icon_cache,
            column_widths=self._small_column_widths,
            on_column_widths=self._handle_small_column_widths,
            show_path=self._show_path,
            show_checkboxes=self._show_checkboxes,
        )
        apply_dialog_size(picker, self._dialog_sizes, DIALOG_PROFILE_PICKER)
        result = picker.exec()
        self._remember_picker_size(picker)
        if result != QDialog.DialogCode.Accepted:
            return
        self.close_ids = picker.selected_ids()
        self._refresh_summary()

    def _remember_picker_size(self, picker: QDialog) -> None:
        width, height = dialog_normal_size(picker)
        self._dialog_sizes[DIALOG_PROFILE_PICKER] = (width, height)
        if self._on_dialog_size is not None:
            self._on_dialog_size(DIALOG_PROFILE_PICKER, width, height)

    def _on_close_mode_changed(self, *_args: Any) -> None:
        mode = self.close_mode_combo.currentData()
        if mode not in PROFILE_CLOSE_MODES:
            mode = DEFAULT_PROFILE_CLOSE_MODE
        self.close_mode = mode
        if mode in ("selected", "all_except"):
            launch_set = set(self.launch_ids)
            self.close_ids = [
                app_id for app_id in self.close_ids if app_id not in launch_set
            ]
        self._refresh_summary()

    # ------------------------------------------------------------- отрисовка

    def _set_label_object(self, label: QLabel, object_name: str) -> None:
        if label.objectName() == object_name:
            return
        label.setObjectName(object_name)
        label.style().unpolish(label)
        label.style().polish(label)

    def _set_app_list(
        self, label: QLabel, names: list[str], empty_text: str
    ) -> None:
        if not names:
            label.setText(empty_text)
            label.setToolTip("")
            self._set_label_object(label, "profileAppEmpty")
            return
        shown = names[: self.SUMMARY_LIMIT]
        text = "\n".join(f"•  {name}" for name in shown)
        hidden = len(names) - len(shown)
        if hidden > 0:
            text += tr("dialog.profile.edit.more_hidden", count=hidden)
        label.setText(text)
        label.setToolTip("\n".join(names))
        self._set_label_object(label, "profileAppList")

    def _names(self, app_ids: Iterable[str]) -> list[str]:
        return [
            self._apps_by_id[app_id].name
            for app_id in app_ids
            if app_id in self._apps_by_id
        ]

    def _refresh_summary(self) -> None:
        self.launch_count_label.setText(str(len(self.launch_ids)))
        self._set_app_list(
            self.launch_list_label,
            self._names(self.launch_ids),
            tr("dialog.profile.edit.empty_list"),
        )
        mode = self.close_mode
        if mode == "none":
            self.close_count_label.setText("—")
        elif mode == "all_others":
            self.close_count_label.setText(tr("dialog.profile.edit.close_all_badge"))
        else:
            self.close_count_label.setText(str(len(self.close_ids)))
        close_list_visible = mode in ("selected", "all_except")
        self.close_pick_button.setVisible(close_list_visible)
        self.close_list_title.setVisible(close_list_visible)
        if mode == "selected":
            self.close_pick_button.setText(tr("dialog.profile.edit.pick_launch"))
            self.close_list_title.setText(tr("dialog.profile.edit.close_title_selected"))
            self._set_app_list(
                self.close_list_label,
                self._names(self.close_ids),
                tr("dialog.profile.edit.empty_list"),
            )
        elif mode == "all_except":
            self.close_pick_button.setText(tr("dialog.profile.edit.pick_exceptions"))
            self.close_list_title.setText(tr("dialog.profile.edit.close_title_except"))
            self._set_app_list(
                self.close_list_label,
                self._names(self.close_ids),
                tr("dialog.profile.edit.no_exceptions"),
            )
        elif mode == "all_others":
            self.close_list_title.setText("")
            self.close_list_label.setText(
                tr("dialog.profile.edit.all_others_hint")
            )
            self.close_list_label.setToolTip("")
            self._set_label_object(self.close_list_label, "profileAppHint")
        else:
            self.close_list_title.setText("")
            self.close_list_label.setText(
                tr("dialog.profile.edit.none_hint")
            )
            self.close_list_label.setToolTip("")
            self._set_label_object(self.close_list_label, "profileAppHint")
        self._refresh_preview()

    def _preview_names(self, names: list[str]) -> str:
        shown = names[: self.SUMMARY_LIMIT]
        text = ", ".join(shown)
        hidden = len(names) - len(shown)
        if hidden > 0:
            text += tr("dialog.profile.edit.preview.more", count=hidden)
        return text

    def _refresh_preview(self) -> None:
        """Точный план по текущим запущенным приложениям (из контроллера)."""

        if self._preview is None:
            self.preview_label.setVisible(False)
            return
        try:
            plan = self._preview(
                list(self.launch_ids), list(self.close_ids), self.close_mode
            )
        except Exception:
            LOG.exception(tr("app.log.error.preview"))
            self.preview_label.setVisible(False)
            return
        if plan is None:
            self.preview_label.setVisible(False)
            return
        open_names = [app.name for app in plan.to_launch]
        close_names = [app.name for app in plan.to_close]
        lines: list[str] = []
        tooltip_lines: list[str] = []
        if open_names:
            lines.append(
                tr(
                    "dialog.profile.edit.preview.open",
                    names=self._preview_names(open_names),
                )
            )
            tooltip_lines.append(
                tr(
                    "dialog.profile.edit.preview.open_tooltip",
                    names="\n".join(open_names),
                )
            )
        if close_names:
            lines.append(
                tr(
                    "dialog.profile.edit.preview.close",
                    names=self._preview_names(close_names),
                )
            )
            tooltip_lines.append(
                tr(
                    "dialog.profile.edit.preview.close_tooltip",
                    names="\n".join(close_names),
                )
            )
        if plan.missing:
            lines.append(
                tr(
                    "dialog.profile.edit.preview.missing",
                    names=", ".join(plan.missing),
                )
            )
        if not lines:
            lines.append(tr("dialog.profile.edit.preview.nothing"))
        self.preview_label.setText("\n".join(lines))
        self.preview_label.setToolTip("\n".join(tooltip_lines))
        self.preview_label.setVisible(True)

    # -------------------------------------------------------------- действия

    def _set_name_invalid(self, invalid: bool) -> None:
        if bool(self.name_edit.property("invalid")) == invalid:
            return
        self.name_edit.setProperty("invalid", invalid)
        style = self.name_edit.style()
        if style is not None:
            style.unpolish(self.name_edit)
            style.polish(self.name_edit)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _clear_error(self, *_args: Any) -> None:
        self.error_label.clear()
        self.error_label.setVisible(False)
        self._set_name_invalid(False)

    def _validate_name(self) -> bool:
        if self.name_edit.text().strip():
            self._clear_error()
            return True
        self._show_error(tr("dialog.profile.edit.error.name"))
        self._set_name_invalid(True)
        self.name_edit.setFocus()
        return False

    def _on_save_clicked(self) -> None:
        if not self._validate_name():
            return
        self._clear_error()
        name = self.name_edit.text().strip()
        close_mode = self.close_mode
        close_app_ids = (
            list(self.close_ids)
            if close_mode in ("selected", "all_except")
            else []
        )
        if self._on_save is not None:
            saved = self._on_save(
                self.profile_id,
                name,
                list(self.launch_ids),
                close_app_ids,
                close_mode,
                self.selected_color,
            )
            if saved is None:
                self._show_error(tr("dialog.profile.edit.error.save"))
                return
        self.accept()


class AppTableModel(QAbstractTableModel):
    """Плоская модель таблицы приложений.

    Строки хранятся списком AppInfo, галочка читается из controller и
    меняется через setData. Статус «запущено» приходит из снимка процессов
    и не является частью AppInfo.
    """

    rename_finished = Signal(str, str, str, bool)  # id, было, стало, сброс

    def __init__(
        self,
        controller: AppController,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.apps: list[AppInfo] = []
        self.running_ids: set[str] = set()
        self.busy_ids: set[str] = set()

    # ------------------------------------------------------- строки таблицы

    def app_at(self, row: int) -> AppInfo | None:
        if 0 <= row < len(self.apps):
            return self.apps[row]
        return None

    def app_row(self, app_id: str) -> int | None:
        for row, app in enumerate(self.apps):
            if app.id == app_id:
                return row
        return None

    def _replace_app(self, row: int, app: AppInfo) -> None:
        """Обновить строку оптимистично, до события контроллера."""

        if 0 <= row < len(self.apps):
            self.apps[row] = app

    def set_apps(self, apps: list[AppInfo]) -> None:
        """Заполнить плоский список приложений.

        Если набор и порядок строк не изменились (смена статусов, undo,
        массовые действия), модель не сбрасывается: обновляются только
        изменившиеся ячейки. При перестановке тех же строк используется
        ``layoutChanged`` с переносом persistent-индексов.
        """

        new_apps = list(apps)
        old_apps = self.apps
        if old_apps:
            old_ids = [app.id for app in old_apps]
            new_ids = [app.id for app in new_apps]
            if old_ids == new_ids:
                if old_apps == new_apps:
                    return
                self.apps = new_apps
                changed_rows = [
                    row
                    for row, (old, new) in enumerate(
                        zip(old_apps, new_apps)
                    )
                    if old != new
                ]
                self._emit_rows_changed(changed_rows)
                return
            if (
                len(old_ids) == len(new_ids)
                and len(set(old_ids)) == len(old_ids)
                and set(old_ids) == set(new_ids)
            ):
                self._reorder_apps(new_apps, old_ids, new_ids)
                return

        self.beginResetModel()
        self.apps = new_apps
        self.endResetModel()

    def _emit_rows_changed(self, rows: list[int]) -> None:
        if not rows:
            return
        start = previous = rows[0]
        last_column = len(HEADERS) - 1
        for row in rows[1:]:
            if row == previous + 1:
                previous = row
                continue
            self.dataChanged.emit(
                self.index(start, 0), self.index(previous, last_column)
            )
            start = previous = row
        self.dataChanged.emit(
            self.index(start, 0), self.index(previous, last_column)
        )

    def _reorder_apps(
        self, new_apps: list[AppInfo], old_ids: list[str], new_ids: list[str]
    ) -> None:
        """Переставить те же строки через ``layoutChanged`` без reset."""

        self.layoutAboutToBeChanged.emit()
        persistent = self.persistentIndexList()
        new_rows = {app_id: row for row, app_id in enumerate(new_ids)}
        self.apps = new_apps
        moved = []
        for index in persistent:
            row = index.row()
            app_id = old_ids[row] if 0 <= row < len(old_ids) else None
            new_row = new_rows.get(app_id) if app_id is not None else None
            if new_row is None:
                moved.append(index)
            else:
                moved.append(self.index(new_row, index.column()))
        self.changePersistentIndexList(persistent, moved)
        self.layoutChanged.emit()

    def refresh_check(self, app_id: str) -> None:
        """Перерисовать галочку одной строки без перезагрузки модели."""

        row = self.app_row(app_id)
        if row is None:
            return
        index = self.index(row, COLUMN_CHECK)
        self.dataChanged.emit(
            index, index, [Qt.ItemDataRole.CheckStateRole]
        )

    def refresh_checks(self, app_ids: Iterable[str]) -> None:
        """Перерисовать галочки только изменившихся строк (группами подряд)."""

        wanted = set(app_ids)
        if not wanted:
            return
        rows = [
            row
            for row, app in enumerate(self.apps)
            if app.id in wanted
        ]
        if not rows:
            return
        start = previous = rows[0]
        for row in rows[1:]:
            if row == previous + 1:
                previous = row
                continue
            self.dataChanged.emit(
                self.index(start, COLUMN_CHECK),
                self.index(previous, COLUMN_CHECK),
                [Qt.ItemDataRole.CheckStateRole],
            )
            start = previous = row
        self.dataChanged.emit(
            self.index(start, COLUMN_CHECK),
            self.index(previous, COLUMN_CHECK),
            [Qt.ItemDataRole.CheckStateRole],
        )

    def set_app_busy(self, app_id: str, busy: bool) -> None:
        """Отметить занятость одного приложения (запуск/закрытие)."""

        if busy:
            if app_id in self.busy_ids:
                return
            self.busy_ids.add(app_id)
        else:
            if app_id not in self.busy_ids:
                return
            self.busy_ids.discard(app_id)
        row = self.app_row(app_id)
        if row is None:
            return
        self.dataChanged.emit(
            self.index(row, 0),
            self.index(row, len(HEADERS) - 1),
            [BUSY_ROLE],
        )

    def set_running(self, running_ids: set[str]) -> bool:
        """Запомнить запущенные. True — набор изменился."""

        new_ids = set(running_ids)
        if new_ids == self.running_ids:
            return False
        old_ids = self.running_ids
        self.running_ids = new_ids
        if not self.apps:
            return True
        roles = [
            Qt.ItemDataRole.DisplayRole,
            Qt.ItemDataRole.ForegroundRole,
            Qt.ItemDataRole.ToolTipRole,
            RUNNING_ROLE,
        ]
        changed_rows = [
            row
            for row, app in enumerate(self.apps)
            if (app.id in old_ids) != (app.id in new_ids)
        ]
        if not changed_rows:
            return True
        start = previous = changed_rows[0]
        for row in changed_rows[1:]:
            if row == previous + 1:
                previous = row
                continue
            self.dataChanged.emit(
                self.index(start, 0),
                self.index(previous, len(HEADERS) - 1),
                roles,
            )
            start = previous = row
        self.dataChanged.emit(
            self.index(start, 0),
            self.index(previous, len(HEADERS) - 1),
            roles,
        )
        return True

    # ------------------------------------------------------------ модель

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.apps)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if (
            orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(HEADERS)
        ):
            if section == COLUMN_CHECK:
                if role == Qt.ItemDataRole.DisplayRole:
                    return ""
                if role == Qt.ItemDataRole.TextAlignmentRole:
                    return int(Qt.AlignmentFlag.AlignCenter)
                if role == Qt.ItemDataRole.ToolTipRole:
                    return HEADER_TOOLTIPS.get(section)
                return None
            if role == Qt.ItemDataRole.DisplayRole:
                return HEADERS[section]
            if role == Qt.ItemDataRole.ToolTipRole:
                return HEADER_TOOLTIPS.get(section)
        return None

    def data(
        self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self.apps)):
            return None

        app = self.apps[index.row()]
        column = index.column()

        if role == APP_ROLE:
            return app
        if role == RUNNING_ROLE:
            return app.id in self.running_ids
        if role == BUSY_ROLE:
            return bool(self.controller.busy) or app.id in self.busy_ids
        if role == SELECTED_ROLE:
            return self.controller.is_selected(app.id)
        if role == Qt.ItemDataRole.ToolTipRole:
            return CELL_TOOLTIPS.get(column)

        if column == COLUMN_CHECK:
            if role == Qt.ItemDataRole.CheckStateRole:
                return (
                    Qt.CheckState.Checked
                    if self.controller.is_selected(app.id)
                    else Qt.CheckState.Unchecked
                )
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(Qt.AlignmentFlag.AlignCenter)
            return None

        if column == COLUMN_STATUS:
            if role == Qt.ItemDataRole.DisplayRole:
                return app_status_text(app, app.id in self.running_ids)
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(Qt.AlignmentFlag.AlignCenter)
        elif column == COLUMN_NAME:
            if role in (
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.EditRole,
            ):
                return app.name
        elif column == COLUMN_PATH:
            if role == Qt.ItemDataRole.DisplayRole:
                return app.target

        if role == Qt.ItemDataRole.ForegroundRole:
            if app.id in self.running_ids:
                return QColor(RUNNING_TEXT)
            if column == COLUMN_PATH:
                return QColor(theme.TEXT_MUTED)
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        app = self.app_at(index.row())
        if app is None:
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        busy = bool(self.controller.busy) or app.id in self.busy_ids
        if index.column() == COLUMN_CHECK and not self.controller.busy:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        if index.column() == COLUMN_NAME and not busy:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(
        self,
        index: QModelIndex,
        value: Any,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if not index.isValid():
            return False
        if (
            index.column() == COLUMN_NAME
            and role == Qt.ItemDataRole.EditRole
        ):
            return self._set_name(index, value)
        if (
            index.column() != COLUMN_CHECK
            or role != Qt.ItemDataRole.CheckStateRole
        ):
            return False

        app = self.app_at(index.row())
        if app is None:
            return False
        state = Qt.CheckState(value)
        should_select = state == Qt.CheckState.Checked
        if should_select == self.controller.is_selected(app.id):
            return True
        if not self.controller.toggle(app.id):
            return False
        self.dataChanged.emit(
            index, index, [Qt.ItemDataRole.CheckStateRole]
        )
        return True

    def _set_name(self, index: QModelIndex, value: Any) -> bool:
        """Сохранить имя из встроенного редактора; пустое — сброс.

        Строка обновляется сразу, не дожидаясь события контроллера: иначе
        после Enter ячейка на мгновение показывала бы старое имя. Событие
        ``apps`` затем принесёт окончательное состояние (с учётом поиска).
        """

        app = self.app_at(index.row())
        if app is None:
            return False
        if self.controller.busy or app.id in self.busy_ids:
            return False

        title = str(value or "").strip()
        original = app.original_name or app.name
        if not title:
            if not app.custom_name:
                return True
            if not self.controller.reset_name(app.id):
                return False
            self._replace_app(
                index.row(),
                replace(app, name=original, custom_name=""),
            )
            self._emit_name_changed(index, app.original_name, original, True)
            return True

        custom = "" if title == original else title
        if custom == app.custom_name:
            return True
        if not self.controller.rename_app(app.id, title):
            return False
        self._replace_app(
            index.row(),
            replace(app, name=custom or original, custom_name=custom),
        )
        self._emit_name_changed(index, app.name, custom or original, False)
        return True

    def reset_custom_name(self, app_id: str) -> bool:
        """Сбросить пользовательское имя и сразу обновить строку модели."""

        row = self.app_row(app_id)
        if row is None:
            return False
        app = self.apps[row]
        if not app.custom_name:
            return True
        if self.controller.busy or app.id in self.busy_ids:
            return False
        if not self.controller.reset_name(app.id):
            return False
        original = app.original_name or app.name
        self._replace_app(row, replace(app, name=original, custom_name=""))
        self._emit_name_changed(
            self.index(row, COLUMN_NAME),
            app.original_name or app.name,
            original,
            True,
        )
        return True

    def _emit_name_changed(
        self,
        index: QModelIndex,
        old_name: str,
        new_name: str,
        reset: bool,
    ) -> None:
        row = index.row()
        app = self.app_at(row)
        if app is None:
            return
        self.dataChanged.emit(
            self.index(row, 0), self.index(row, len(HEADERS) - 1), []
        )
        self.rename_finished.emit(
            app.id, old_name, new_name, reset
        )


class AppItemDelegate(QStyledItemDelegate):
    """Иконки приложений, «Состояние» и кнопка меню «⋯» в строке.

    «Состояние» — активные статусы по центру ячейки; «⋯» — одна кнопка
    меню действий, приглушённая без наведения. Геометрию иконок использует
    и представление для hit-testing, поэтому она в одном месте.
    """

    def __init__(
        self,
        view: "AppTableView",
        *,
        icon_cache: AppIconCache | None = None,
    ) -> None:
        super().__init__(view)
        self.view = view
        self.hover_row = -1
        self.hover_action: str | None = None
        self.app_icons = icon_cache or AppIconCache()

    def icon_target(self, index: QModelIndex) -> str:
        app = index.data(APP_ROLE)
        if isinstance(app, AppInfo):
            return str(app.icon_path or app.target or "")
        return ""

    def set_hover(self, row: int, action_key: str | None) -> None:
        if row == self.hover_row and action_key == self.hover_action:
            return
        old = self.hover_row
        self.hover_row = row
        self.hover_action = action_key
        for changed in {old, row}:
            self._repaint_row(changed)

    def _repaint_row(self, row: int) -> None:
        if row < 0:
            return
        rect = self._row_rect(row).intersected(self.view.viewport().rect())
        if not rect.isEmpty():
            self.view.viewport().update(rect)

    def _row_rect(self, row: int) -> QRect:
        model = self.view.model()
        if model is None:
            return QRect()
        index = model.index(row, self._first_visible_column())
        cell = self.view.visualRect(index)
        if cell.isEmpty():
            return QRect()
        return QRect(
            0,
            cell.top(),
            self.view.viewport().width(),
            cell.height(),
        )

    def _first_visible_column(self) -> int:
        for column in range(len(HEADERS)):
            if not self.view.isColumnHidden(column):
                return column
        return COLUMN_NAME

    def row_actions(self, index: QModelIndex) -> list[RowAction]:
        """Иконки состояния или кнопка «•••» в ячейке названия."""

        app = index.data(APP_ROLE)
        if not isinstance(app, AppInfo):
            return []
        running = bool(index.data(RUNNING_ROLE))
        if index.column() == COLUMN_STATUS:
            return app_status_actions(app, running)
        if index.column() == COLUMN_NAME:
            return [app_more_action()]
        return []

    def more_rect(self, index: QModelIndex) -> QRect:
        """Правая область ячейки названия под кнопку «•••»."""

        cell = self.view.visualRect(index)
        if cell.isEmpty():
            return QRect()
        return QRect(
            cell.right() - MORE_BUTTON_WIDTH + 1,
            cell.top(),
            MORE_BUTTON_WIDTH,
            cell.height(),
        )

    def action_rects(
        self, index: QModelIndex
    ) -> list[tuple[RowAction, QRect]]:
        """Области нажатия иконок ячейки в координатах viewport."""

        actions = self.row_actions(index)
        if not actions:
            return []
        cell = self.view.visualRect(index)
        if cell.isEmpty():
            return []

        if index.column() == COLUMN_NAME:
            return [(actions[0], self.more_rect(index))]

        total = len(actions) * ACTION_STEP
        x = cell.center().x() - total // 2
        result: list[tuple[RowAction, QRect]] = []
        for action in actions:
            result.append((action, QRect(x, cell.top(), ACTION_STEP, cell.height())))
            x += ACTION_STEP
        return result

    def action_at(
        self, index: QModelIndex, point: Any
    ) -> RowAction | None:
        for action, rect in self.action_rects(index):
            if rect.contains(point):
                return action
        return None

    def sizeHint(self, option: Any, index: QModelIndex) -> QSize:
        """Ширина ячейки для двойного щелчка по границе заголовка.

        Обычный делегат меряет только текст, поэтому у колонок с иконками
        и галочкой «подгонка по содержимому» давала почти нулевую ширину.
        Здесь возвращается реальная ширина ряда: у статусов —
        по числу иконок, у галочки — не меньше штатной, у названия —
        с запасом под кнопку «•••».
        """

        base = super().sizeHint(option, index)
        if index.column() == COLUMN_CHECK:
            return QSize(
                max(CHECK_COLUMN_WIDTH, base.width()), base.height()
            )
        if index.column() == COLUMN_STATUS:
            count = len(self.row_actions(index))
            return QSize(icon_column_width(count), base.height())
        if index.column() == COLUMN_NAME:
            return QSize(
                base.width() + MORE_BUTTON_WIDTH + APP_ICON_SLOT,
                base.height(),
            )
        return base

    def createEditor(
        self, parent: QWidget, option: Any, index: QModelIndex
    ) -> QWidget | None:
        """Редактор имени — прямо в ячейке, без отдельного окна."""

        if index.column() == COLUMN_NAME:
            editor = QLineEdit(parent)
            editor.setObjectName(NAME_EDITOR_OBJECT)
            editor.setFrame(False)
            return editor
        return super().createEditor(parent, option, index)

    def setEditorData(self, editor: QWidget, index: QModelIndex) -> None:
        super().setEditorData(editor, index)
        if index.column() == COLUMN_NAME and isinstance(editor, QLineEdit):
            editor.selectAll()

    def updateEditorGeometry(
        self, editor: QWidget, option: Any, index: QModelIndex
    ) -> None:
        """Поле переименования начинается после иконки, а не поверх неё."""

        if index.column() == COLUMN_NAME:
            editor.setGeometry(
                option.rect.adjusted(APP_ICON_SLOT, 0, -MORE_BUTTON_WIDTH, 0)
            )
            return
        super().updateEditorGeometry(editor, option, index)

    def _paint_check_indicator(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        """Галочка строки в колонке «Выбор».

        Штатный QStyledItemDelegate прижимает индикатор влево. Рисуем
        сами, сохраняя оформление QSS и состояние.
        """

        box = QRect(
            option.rect.left()
            + (option.rect.width() - CHECK_BOX_SIZE) // 2,
            option.rect.top()
            + (option.rect.height() - CHECK_BOX_SIZE) // 2,
            CHECK_BOX_SIZE,
            CHECK_BOX_SIZE,
        )
        paint_check_box(
            painter,
            box,
            checked=(
                index.data(Qt.ItemDataRole.CheckStateRole)
                == Qt.CheckState.Checked
            ),
            hovered=self.hover_row == index.row(),
            enabled=not bool(index.data(BUSY_ROLE)),
        )

    def _paint_separator(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        """Бледная граница справа от ячейки: столбцы визуально разделены.

        Линия рисуется у каждой реальной колонки, включая последнюю видимую
        перед колонкой-заглушкой: правая граница таблицы видна и в теле, и
        в заголовке. У самой заглушки линии нет.
        """

        if index.column() >= COLUMN_FILLER or index.column() == COLUMN_CHECK:
            return
        painter.save()
        painter.setPen(QColor(GRID_LINE))
        x = option.rect.right()
        painter.drawLine(x, option.rect.top(), x, option.rect.bottom())
        painter.restore()

    def more_button_visible(self, index: QModelIndex) -> bool:
        """Показывать ли «•••»: только у строки под мышью."""

        return index.isValid() and self.hover_row == index.row()

    def _paint_more_dots(
        self, painter: QPainter, index: QModelIndex
    ) -> None:
        """Три точки в правом краю названия; только при наведении."""

        app = index.data(APP_ROLE)
        if not isinstance(app, AppInfo) or not self.more_button_visible(index):
            return
        rect = self.more_rect(index)
        if rect.isEmpty():
            return
        disabled = bool(index.data(BUSY_ROLE))
        hovered = (
            self.hover_row == index.row() and self.hover_action == "more"
        )
        selected = bool(index.data(SELECTED_ROLE))
        color = (
            ICON_DISABLED
            if disabled
            else ICON_TEXT
            if (hovered or selected)
            else ICON_MUTED
        )
        painter.save()
        painter.setClipRect(rect)
        if hovered and not disabled:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ICON_HOVER_BG))
            painter.drawRoundedRect(rect.adjusted(4, 4, -4, -4), 4, 4)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        center = rect.center()
        for offset in (-MORE_DOT_STEP, 0, MORE_DOT_STEP):
            painter.drawEllipse(
                QRect(
                    center.x() + offset - MORE_DOT_SIZE // 2,
                    center.y() - MORE_DOT_SIZE // 2,
                    MORE_DOT_SIZE,
                    MORE_DOT_SIZE,
                )
            )
        painter.restore()

    def _paint_name(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        """Иконка приложения, название с elide и «•••» справа."""

        app = index.data(APP_ROLE)
        text_option = QStyleOptionViewItem(option)
        text_option.rect = option.rect.adjusted(0, 0, -MORE_BUTTON_WIDTH, 0)
        if isinstance(app, AppInfo):
            icon_x = option.rect.left() + NAME_CELL_PADDING
            icon_y = (
                option.rect.top()
                + (option.rect.height() - APP_ICON_SIZE) // 2
            )
            target = app.icon_path or app.target
            pixmap = self.app_icons.lookup(target)
            if pixmap is None:
                self.view.schedule_icon_prewarm()
                pixmap = self.app_icons.fallback_pixmap()
            painter.drawPixmap(QPoint(icon_x, icon_y), pixmap)
            text_option.rect = option.rect.adjusted(
                APP_ICON_SLOT, 0, -MORE_BUTTON_WIDTH, 0
            )
        super().paint(painter, text_option, index)
        self._paint_more_dots(painter, index)

    def paint(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        app = index.data(APP_ROLE)
        selected = bool(index.data(SELECTED_ROLE))
        hovered = self.hover_row == index.row()

        # Подсветка — на всю строку, а не только на ячейку «Статусы»;
        # у выбранной строки слева 2 px полоса акцентом.
        if selected:
            painter.fillRect(option.rect, QColor(SELECTION_BG))
        elif hovered:
            painter.fillRect(option.rect, QColor(HOVER_ROW_BG))
        if selected:
            first_column = (
                1 if self.view.isColumnHidden(COLUMN_CHECK) else COLUMN_CHECK
            )
            if index.column() == first_column:
                paint_selection_strip(
                    painter, self.view, option, index, SELECTED_ROLE
                )

        if index.column() == COLUMN_CHECK:
            self._paint_check_indicator(painter, option, index)
            self._paint_separator(painter, option, index)
            return
        if index.column() == COLUMN_NAME:
            self._paint_name(painter, option, index)
            self._paint_separator(painter, option, index)
            return
        if index.column() != COLUMN_STATUS or not isinstance(
            app, AppInfo
        ):
            super().paint(painter, option, index)
            self._paint_separator(painter, option, index)
            return

        disabled = bool(index.data(BUSY_ROLE))
        highlighted = hovered or selected
        painter.save()
        painter.setClipRect(option.rect)
        for action, hit in self.action_rects(index):
            active_hover = hovered and self.hover_action == action.key

            enabled = action.enabled and not disabled
            color = action_icon_color(
                action,
                enabled=enabled,
                highlighted=highlighted,
                active_hover=active_hover,
            )

            painter.save()
            if active_hover and enabled:
                painter.setRenderHint(
                    QPainter.RenderHint.Antialiasing, True
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(ICON_HOVER_BG))
                painter.drawRoundedRect(hit.adjusted(-2, 3, 2, -3), 6, 6)
            painter.setRenderHint(
                QPainter.RenderHint.SmoothPixmapTransform, True
            )
            icon_size = (
                ACTION_ICON_SIZE * 1.12 if active_hover and enabled else float(ACTION_ICON_SIZE)
            )
            icon_rect = QRectF(
                hit.center().x() + 0.5 - icon_size / 2.0,
                hit.center().y() + 0.5 - icon_size / 2.0,
                icon_size,
                icon_size,
            )
            pixmap = icons.pixmap(
                action.icon, color, ACTION_ICON_SIZE + 3
            )
            painter.drawPixmap(icon_rect, pixmap, QRectF(pixmap.rect()))
            painter.restore()
        painter.restore()
        self._paint_separator(painter, option, index)

    def helpEvent(
        self,
        event: QEvent,
        view: QTableView,
        option: Any,
        index: QModelIndex,
    ) -> bool:
        if getattr(view, "_hover_blocked", False):
            return True
        if (
            event.type() == QEvent.Type.ToolTip
            and index.column() in (COLUMN_STATUS, COLUMN_NAME)
        ):
            action = self.action_at(index, event.pos())
            if action is not None:
                QToolTip.showText(event.globalPos(), action.tooltip, view)
                return True
        return super().helpEvent(event, view, option, index)


class AppTableView(QTableView):
    """Таблица с hit-testing иконок и выбором строки нажатием."""

    action_triggered = Signal(str, str)  # ключ действия, id приложения
    row_toggled = Signal(str)  # id приложения: клик по строке = галочка
    rows_dragged = Signal(list, bool)  # id приложений, целевое состояние
    drag_finished = Signal(bool)  # отпущена ЛКМ; True, если была протяжка
    rows_range_toggled = Signal(list, bool)  # Shift+клик: id, состояние
    row_menu_requested = Signal(str, QPoint, str)  # id, точка, источник
    scrolled = Signal()  # viewport прокрутился (оверлеи вернуть на место)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        icon_cache: AppIconCache | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._hover_blocked = False
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        header = CenteredCheckHeader(Qt.Orientation.Horizontal, self)
        header.check_column = COLUMN_CHECK
        self.setHorizontalHeader(header)
        self.app_delegate = AppItemDelegate(self, icon_cache=icon_cache)
        self.setItemDelegate(self.app_delegate)
        self._icon_prewarm_timer = QTimer(self)
        self._icon_prewarm_timer.setInterval(ICON_PREWARM_INTERVAL_MS)
        self._icon_prewarm_timer.timeout.connect(self._prewarm_icons_step)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        # Заглушка пустого списка или пустого результата поиска. Живёт поверх
        # viewport и не перехватывает мышь.
        self.empty_label = EmptyStateLabel(self.viewport())
        self.empty_label.setObjectName("emptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.empty_label.hide()
        # Протяжка с зажатой ЛКМ: первое нажатие задаёт целевое состояние,
        # и все пройденные строки выставляются в него же. _drag_last_row —
        # строка под курсором на прошлом движении/тике.
        self._drag_active = False
        self._drag_moved = False
        self._drag_target = False
        self._drag_last_row: int | None = None
        self._drag_pos: QPoint | None = None
        self._drag_start_pos: QPoint | None = None
        self._drag_scroll_started = False
        # Автопрокрутка у края: таймер двигает таблицу, пока ЛКМ зажата,
        # не дожидаясь следующего движения мыши.
        self._drag_scroll_timer = QTimer(self)
        self._drag_scroll_timer.setInterval(DRAG_SCROLL_INTERVAL_MS)
        self._drag_scroll_timer.timeout.connect(self._auto_scroll_step)
        # Якорь Shift+клика: id последней строки, по которой щёлкнули без
        # Shift. Храним id, а не номер: после смены фильтра/поиска строки
        # переезжают.
        self._anchor_id: str | None = None

    @property
    def drag_active(self) -> bool:
        """Идёт ли протяжка выбора (ЛКМ зажата с момента нажатия на строку)."""

        return self._drag_active

    def _index_action(
        self, position: Any
    ) -> tuple[QModelIndex, RowAction | None]:
        index = self.indexAt(position)
        if not index.isValid() or index.column() not in (
            COLUMN_STATUS,
            COLUMN_NAME,
        ):
            return index, None
        return index, self.app_delegate.action_at(index, position)

    def set_empty_text(self, text: str) -> None:
        """Показать заглушку пустого списка или скрыть её."""

        self.empty_label.setText(text)
        self.empty_label.setVisible(bool(text))
        self._place_empty_label()

    def _place_empty_label(self) -> None:
        self.empty_label.setGeometry(self.viewport().rect())

    def _align_scrollbars_now(self) -> None:
        align_table_scrollbars(self)

    def _schedule_scrollbar_align(self) -> None:
        align_table_scrollbars(self)
        QTimer.singleShot(0, self, self._align_scrollbars_now)

    def updateGeometries(self) -> None:
        super().updateGeometries()
        self._schedule_scrollbar_align()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._schedule_scrollbar_align()
        self._place_empty_label()
        self.schedule_icon_prewarm()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._schedule_scrollbar_align()
        self.schedule_icon_prewarm()

    def schedule_icon_prewarm(self) -> None:
        """Запустить idle-прогрев иконок видимых строк (если окно видно)."""

        timer = getattr(self, "_icon_prewarm_timer", None)
        if timer is not None and self.isVisible() and not timer.isActive():
            timer.start()

    def _prewarm_icons_step(self) -> None:
        try:
            more = prewarm_visible_icons(
                self, self.app_delegate, COLUMN_NAME
            )
        except Exception:
            LOG.exception(tr("app.log.error.icons_warm"))
            more = False
        if not more:
            self._icon_prewarm_timer.stop()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        # QTableView двигает дочерние виджеты viewport() вместе с содержимым:
        # полоса чипов должна остаться на месте, поэтому просим окно заново
        # разложить оверлеи сразу после прокрутки.
        self.scrolled.emit()
        self.schedule_icon_prewarm()

    def set_hover_blocked(self, blocked: bool) -> None:
        """Пока таблица закрыта оверлеем загрузки — без hover и тултипов."""

        blocked = bool(blocked)
        if blocked == self._hover_blocked:
            return
        self._hover_blocked = blocked
        if blocked:
            self.app_delegate.set_hover(-1, None)
            QToolTip.hideText()

    def update_hover_at(self, position: QPoint) -> None:
        """Подсветить строку и действие под точкой в координатах viewport."""

        if self._hover_blocked:
            self.app_delegate.set_hover(-1, None)
            return
        index, action = self._index_action(position)
        self.app_delegate.set_hover(
            index.row() if index.isValid() else -1,
            action.key if action is not None else None,
        )

    def mouseMoveEvent(self, event: Any) -> None:
        if self._hover_blocked:
            self.update_hover_at(event.position().toPoint())
            return
        position = event.position().toPoint()
        self.update_hover_at(position)
        if (
            self._drag_active
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self._drag_pos = position
            if (
                not self._drag_scroll_started
                and self._drag_start_pos is not None
                and (position - self._drag_start_pos).manhattanLength()
                >= DRAG_SCROLL_START_DISTANCE
            ):
                self._drag_scroll_started = True
                self._drag_scroll_timer.start()
            row = self._row_at_y(position.y())
            if row is not None:
                # Быстрое движение мыши Qt прореживает: события приходят не
                # на каждую строку. Поэтому обрабатываем весь путь между
                # прошлой и текущей строкой, а не только точку под курсором.
                self._drag_to_row(row)
        super().mouseMoveEvent(event)

    def _row_at_y(self, y: int) -> int | None:
        """Строка под координатой протяжки; за пределами viewport — крайняя.

        Курсор может уйти за пределы viewport (над заголовком или под ним),
        пока таблица прокручивается у края: тогда берём верхнюю/нижнюю
        видимую строку, чтобы она переключилась при появлении под курсором.
        """

        model = self.model()
        if model is None or model.rowCount() == 0:
            return None
        viewport = self.viewport()
        if y < 0:
            y = 0
        elif y >= viewport.height():
            y = viewport.height() - 1
        index = self.indexAt(QPoint(viewport.width() // 2, y))
        return index.row() if index.isValid() else None

    def _drag_to_row(self, row: int) -> None:
        """Выставить целевое состояние всем строкам от прошлой до текущей."""

        model = self.model()
        last = self._drag_last_row
        if model is None:
            return
        if last is None:
            self._drag_last_row = row
            return
        if last == row:
            return
        self._drag_moved = True
        step = 1 if row > last else -1
        pending: list[str] = []
        for number in range(last + step, row + step, step):
            index = model.index(number, 0)
            app = index.data(APP_ROLE)
            if (
                isinstance(app, AppInfo)
                and not index.data(BUSY_ROLE)
                and bool(index.data(SELECTED_ROLE)) != self._drag_target
            ):
                pending.append(app.id)
        self._drag_last_row = row
        if pending:
            self.rows_dragged.emit(pending, self._drag_target)

    def _auto_scroll_amount(self, y: int) -> int:
        """Сдвиг за тик: 0 вне полосы у края, больше — ближе к краю."""

        height = self.viewport().height()
        if y < DRAG_SCROLL_MARGIN:
            depth = (DRAG_SCROLL_MARGIN - max(y, 0)) / DRAG_SCROLL_MARGIN
            return -max(1, round(DRAG_SCROLL_MAX_STEP * depth**1.5))
        if y > height - DRAG_SCROLL_MARGIN:
            distance = max(0, height - 1 - y)
            depth = (DRAG_SCROLL_MARGIN - distance) / DRAG_SCROLL_MARGIN
            return max(1, round(DRAG_SCROLL_MAX_STEP * depth**1.5))
        return 0

    def _auto_scroll_step(self) -> None:
        """Тик автопрокрутки у края и переключение прошедших под курсором."""

        if not self._drag_active or self._drag_pos is None:
            return
        y = self._drag_pos.y()
        step = self._auto_scroll_amount(y)
        if not step:
            return
        bar = self.verticalScrollBar()
        before = bar.value()
        bar.setValue(before + step)
        if bar.value() == before:
            return
        row = self._row_at_y(y)
        if row is not None:
            self._drag_to_row(row)

    def leaveEvent(self, event: Any) -> None:
        self.app_delegate.set_hover(-1, None)
        super().leaveEvent(event)

    def _on_context_menu(self, position: QPoint) -> None:
        """ПКМ по строке: меню действий строки строит окно.

        Если строка отмечена галочкой, окно применит меню ко всем отмеченным.
        """

        index = self.indexAt(position)
        app = index.data(APP_ROLE) if index.isValid() else None
        if not isinstance(app, AppInfo) or index.data(BUSY_ROLE):
            return
        self.row_menu_requested.emit(
            app.id, self.viewport().mapToGlobal(position), "row"
        )

    def _set_current_keep_scroll(self, index: QModelIndex) -> None:
        """Сделать строку текущей, не сдвигая горизонтальную и вертикальную прокрутку."""

        horizontal = self.horizontalScrollBar().value()
        vertical = self.verticalScrollBar().value()
        self.setCurrentIndex(index)
        if self.horizontalScrollBar().value() != horizontal:
            self.horizontalScrollBar().setValue(horizontal)
        if self.verticalScrollBar().value() != vertical:
            self.verticalScrollBar().setValue(vertical)

    def _begin_row_toggle(
        self, index: QModelIndex, app: AppInfo, position: QPoint
    ) -> None:
        """Начать клик/протяжку: первая строка задаёт целевое состояние."""

        target = not bool(index.data(SELECTED_ROLE))
        # setCurrentIndex() прокручивает таблицу к строке, и место под
        # курсором «уезжает»: при протяжке это сбивает выбор. Возвращаем
        # прокрутку на место — строка и так видна, по ней только что нажали.
        self._set_current_keep_scroll(index)
        self._anchor_id = app.id
        self._drag_active = True
        self._drag_moved = False
        self._drag_target = target
        self._drag_last_row = index.row()
        self._drag_pos = position
        self._drag_start_pos = position
        self._drag_scroll_started = False
        self.row_toggled.emit(app.id)

    def _shift_range(self, index: QModelIndex, modifiers: Any) -> bool:
        """Shift+клик: выставить диапазон от якоря до текущей строки.

        Целевое состояние берётся у строки-якоря: если её только что
        отметили, диапазон тоже отмечается. Занятые приложения
        пропускаются.
        """

        if not modifiers & Qt.KeyboardModifier.ShiftModifier:
            return False
        model = self.model()
        if model is None or self._anchor_id is None:
            return False
        anchor_row = model.app_row(self._anchor_id)
        if anchor_row is None or anchor_row == index.row():
            return False
        anchor_index = model.index(anchor_row, 0)
        anchor_app = anchor_index.data(APP_ROLE)
        if not isinstance(anchor_app, AppInfo) or anchor_index.data(BUSY_ROLE):
            return False

        target = bool(anchor_index.data(SELECTED_ROLE))
        step = 1 if index.row() > anchor_row else -1
        pending: list[str] = []
        for row in range(anchor_row, index.row() + step, step):
            item = model.index(row, 0)
            app = item.data(APP_ROLE)
            if (
                isinstance(app, AppInfo)
                and not item.data(BUSY_ROLE)
                and bool(item.data(SELECTED_ROLE)) != target
            ):
                pending.append(app.id)
        if pending:
            self.rows_range_toggled.emit(pending, target)
        self._set_current_keep_scroll(index)
        return True

    def mousePressEvent(self, event: Any) -> None:
        # Пока открыт редактор имени, клик только завершает редактирование:
        # иначе он ещё и переключал бы выбор строки.
        if self.state() == QAbstractItemView.State.EditingState:
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            index, action = self._index_action(position)
            app = index.data(APP_ROLE) if index.isValid() else None
            if (
                action is not None
                and action.key == "more"
                and isinstance(app, AppInfo)
            ):
                # Кнопка «⋯» открывает меню строки и не трогает галочку.
                if index.data(BUSY_ROLE):
                    return
                self._set_current_keep_scroll(index)
                self.row_menu_requested.emit(
                    app.id,
                    self.viewport().mapToGlobal(position),
                    "more",
                )
                return
            if (
                action is not None
                and action.enabled
                and isinstance(app, AppInfo)
                and not index.data(BUSY_ROLE)
            ):
                self.action_triggered.emit(action.key, app.id)
                return
            # Клик и по строке, и по видимой галочке переключает выбор.
            # Раньше галочку обрабатывал штатный delegate, но его область
            # нажатия не совпадала с нарисованным по центру квадратом.
            if (
                index.isValid()
                and isinstance(app, AppInfo)
                and not index.data(BUSY_ROLE)
            ):
                if self._shift_range(index, event.modifiers()):
                    return
                self._begin_row_toggle(index, app, position)
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._drag_active
        ):
            self._finish_drag()
            return
        super().mouseReleaseEvent(event)

    def _finish_drag(self) -> None:
        """Завершить протяжку: остановить автопрокрутку и сообщить окну."""

        moved = self._drag_moved
        self._drag_active = False
        self._drag_moved = False
        self._drag_last_row = None
        self._drag_pos = None
        self._drag_start_pos = None
        self._drag_scroll_started = False
        self._drag_scroll_timer.stop()
        self.drag_finished.emit(moved)


class App(QMainWindow):
    """Основное окно Qt: поиск, таблица, СТАРТ и нижняя панель."""

    def __init__(
        self, controller: AppController, *, manage_system: bool = False
    ) -> None:
        super().__init__()
        self.controller = controller
        self._manage_system = manage_system
        self._quitting = False
        self.tray_icon: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._tray_open_action: QAction | None = None
        self._tray_profiles_menu: QMenu | None = None
        self._tray_hint_shown = False
        self._hotkey_filter: hotkey.GlobalHotkey | None = None
        self._hotkey_failed_logged = False
        self.visible_ids: list[str] = []
        self._details_open = False
        self._details_tab = "log"
        self._filters_open = False
        self._active_filter = "all"
        self._popup_animation: QParallelAnimationGroup | None = None
        self._popup_opacity: QGraphicsOpacityEffect | None = None
        self._popup_target = QPoint()
        self._sort = dict(SORT_DEFAULTS)
        self._saved_sort = dict(SORT_DEFAULTS)
        self._applied_sort = dict(SORT_DEFAULTS)
        self._sort_stale = False
        self._undo_stack: list[StatusSnapshot] = []
        self._redo_stack: list[StatusSnapshot] = []
        self._last_snapshot: ProcessSnapshot | None = None
        self._snapshot_app_ids: set[str] | None = None
        self._first_frame_marked = False
        cache_dir = getattr(controller, "icon_cache_dir", None)
        try:
            icon_cache_dir = (
                Path(cache_dir()) if callable(cache_dir) else None
            )
        except Exception:
            icon_cache_dir = None
        self._icon_cache = AppIconCache(cache_dir=icon_cache_dir)
        self._icon_preload_queue: list[str] = []
        self._icon_preload_index = 0
        self._icon_preload_active = False
        self._icon_preload_overlay = False
        self._icon_preload_timer = QTimer(self)
        self._icon_preload_timer.setInterval(ICON_PRELOAD_INTERVAL_MS)
        self._icon_preload_timer.timeout.connect(self._preload_icons_step)
        self._plan_fallback_icon = QIcon(
            self._icon_cache.fallback_pixmap()
        )
        self._plan_icon_cache: dict[str, QIcon] = {}
        self._plan_icon_jobs: list[tuple[Any, int, str]] = []
        self._plan_icon_index = 0
        self._plan_dirty = True
        self._applied_search_text = ""
        self._column_widths_custom = False
        self._columns_fit_pending = False
        self._fit_source_signature: tuple[str, ...] | None = None
        self._chip_counts: dict[str, int] = {}
        self._counts_signature: tuple[Any, ...] | None = None
        self._selection_summary_signature: tuple[Any, ...] | None = None
        self._clear_button_state: tuple[Any, ...] | None = None
        self._start_button_state: tuple[Any, ...] | None = None
        self._stop_button_state: tuple[Any, ...] | None = None
        self._history_buttons_state: tuple[Any, ...] | None = None
        self._summary_labels_state: tuple[Any, ...] | None = None
        self._refresh_tooltip_state: tuple[Any, ...] | None = None
        self._plan_signature: Any = None
        self._empty_text_current: str | None = None

        self.setWindowTitle(tr("app.window_title"))
        self.resize(MAIN_WINDOW_WIDTH, MAIN_WINDOW_HEIGHT)
        self.setMinimumSize(MAIN_WINDOW_MIN_WIDTH, MAIN_WINDOW_MIN_HEIGHT)

        self._build_ui()
        apply_pointing_cursors(self)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DEBOUNCE_MS)
        self._search_timer.timeout.connect(self._apply_search)
        self._counts_timer = QTimer(self)
        self._counts_timer.setSingleShot(True)
        self._counts_timer.setInterval(0)
        self._counts_timer.timeout.connect(self._update_counts)
        self._sync_profiles()
        apply_pointing_cursors(self)
        application = QApplication.instance()
        if application is not None:
            # Клик мимо поиска снимает с него фокус: обычные QLabel/QFrame
            # фокус не забирают, и поле оставалось активным.
            application.installEventFilter(self)
            try:
                application.styleHints().colorSchemeChanged.connect(
                    self._on_system_color_scheme_changed
                )
            except Exception:
                pass
        self._restore_geometry()
        self._apply_theme()
        self._apply_ui_settings()
        self._setup_launcher()
        self._prefill_from_cache()
        self._update_counts()
        self._update_summary()
        self._update_history_buttons()

        self.controller.start()
        self._set_busy(self.controller.busy)
        self._update_plan_panel()
        self._update_refresh_tooltip()

        self.event_timer = QTimer(self)
        self.event_timer.setInterval(EVENT_POLL_INTERVAL_MS)
        self.event_timer.timeout.connect(self._poll_events)
        self.event_timer.start()

        self.snapshot_timer = QTimer(self)
        self.snapshot_timer.setInterval(SNAPSHOT_ACTIVE_INTERVAL_MS)
        self.snapshot_timer.timeout.connect(self._refresh_statuses)
        self.snapshot_timer.start()

        # Возраст «Обновлено» в нижней панели и подсказке обновления;
        # снимок процессов не запрашивается.
        self.age_timer = QTimer(self)
        self.age_timer.setInterval(DETAILS_AGE_UPDATE_MS)
        self.age_timer.timeout.connect(self._update_refresh_tooltip)
        self.age_timer.start()

    # ------------------------------------------------------------ построение

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("central")
        layout = QVBoxLayout(central)
        # Таблица занимает всю ширину окна; отступы шапки — внутри строк.
        layout.setContentsMargins(0, 16, 0, 0)
        layout.setSpacing(0)

        # Верхняя строка: история, поиск по центру, обновление/добавление,
        # настройки у правого края. Все элементы одной высоты.
        top = QHBoxLayout()
        top.setContentsMargins(16, 0, 16, 0)
        top.setSpacing(10)

        self.history_back = round_icon_button(
            QIcon(),
            tr("app.top.undo"),
            size=HISTORY_BUTTON_SIZE,
            icon_size=HISTORY_ICON_SIZE,
            icon_name="arrow-left",
            icon_color=ICON_TEXT,
            disabled_color=ICON_DISABLED,
        )
        self.history_back.clicked.connect(self._on_history_back)
        self.history_forward = round_icon_button(
            QIcon(),
            tr("app.top.redo"),
            size=HISTORY_BUTTON_SIZE,
            icon_size=HISTORY_ICON_SIZE,
            icon_name="arrow-right",
            icon_color=ICON_TEXT,
            disabled_color=ICON_DISABLED,
        )
        self.history_forward.clicked.connect(self._on_history_forward)
        top.addWidget(
            IconPlaque(
                [self.history_back, self.history_forward],
                button_size=HISTORY_BUTTON_SIZE,
                icon_size=HISTORY_ICON_SIZE,
            )
        )
        top.addStretch(1)

        # Поле поиска — общая капсула SearchField: лупа слева, поле ввода,
        # своя SVG-кнопка очистки. Кнопка «+» — отдельная круглая кнопка
        # слева от капсулы.
        self.search_field = SearchField(
            tr("app.search.placeholder"),
            (
                tr("app.search.tooltip")
            ),
        )
        self.search_field.setFixedSize(SEARCH_FIELD_WIDTH, PLAQUE_HEIGHT)
        self.search_icon = self.search_field.icon_label
        self.search_edit = self.search_field.edit
        self.search_edit.textChanged.connect(self._on_search)
        self.search_edit.installEventFilter(self)
        top.addWidget(self.search_field)

        self.add_button = round_icon_button(
            QIcon(),
            tr("app.add.tooltip"),
            icon_name="plus",
            icon_color=ICON_TEXT,
            disabled_color=ICON_DISABLED,
        )
        self.add_button.setObjectName("searchAddButton")
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_menu = style_popup_menu(QMenu(self.add_button))
        self.add_manual_action = self.add_menu.addAction(tr("app.add.menu.manual"))
        self.add_manual_action.triggered.connect(self._on_add_app)
        self.add_running_action = self.add_menu.addAction(tr("app.add.menu.running"))
        self.add_running_action.triggered.connect(self._on_add_running)
        self.add_button.clicked.connect(self._on_add_menu)
        top.insertWidget(top.indexOf(self.search_field), self.add_button)
        top.addStretch(1)

        self.bug_button = HoverIconButton(
            tr("app.bug.tooltip"), hover_radius=theme.RADIUS_CONTROL
        )
        self.bug_button.setObjectName("bugButton")
        self.bug_button.set_tinted_icon(
            "bug", ICON_TEXT, 17, disabled_color=ICON_DISABLED
        )
        self.bug_button.setFixedSize(PLAQUE_HEIGHT, PLAQUE_HEIGHT)
        self.bug_button.clicked.connect(self._on_bug_report)
        top.addWidget(self.bug_button)

        self.help_button = HoverIconButton(
            tr("app.help.tooltip"), hover_radius=theme.RADIUS_CONTROL
        )
        self.help_button.setObjectName("helpButton")
        self.help_button.set_tinted_icon(
            "help", ICON_TEXT, 17, disabled_color=ICON_DISABLED
        )
        self.help_button.setFixedSize(PLAQUE_HEIGHT, PLAQUE_HEIGHT)
        self.help_button.clicked.connect(self._on_help)
        top.addWidget(self.help_button)

        self.settings_button = HoverIconButton(
            tr("app.settings.tooltip"), hover_radius=theme.RADIUS_CONTROL
        )
        self.settings_button.setObjectName("settingsButton")
        self.settings_button.set_tinted_icon(
            "settings", ICON_TEXT, 17, disabled_color=ICON_DISABLED
        )
        self.settings_button.setFixedSize(PLAQUE_HEIGHT, PLAQUE_HEIGHT)
        self.settings_button.clicked.connect(self._on_settings)
        top.addWidget(self.settings_button)

        layout.addLayout(top)

        # Вторая строка: слева «Фильтры» (раскрывает полосу чипов под
        # таблицей), справа «Выбрано: N», отдельная капсула «Снять выбор»
        # и капсула «СТАРТ / СТОП».
        second = QHBoxLayout()
        second.setContentsMargins(16, 10, 16, 10)
        second.setSpacing(8)

        self.filters_button = QPushButton(tr("app.filters.button"))
        self.filters_button.setObjectName("filtersToggle")
        self.filters_button.setIcon(icons.icon("filter", ICON_TEXT, 14))
        self.filters_button.setIconSize(QSize(14, 14))
        self.filters_button.setCheckable(True)
        self.filters_button.setChecked(True)
        self.filters_button.setFixedHeight(SECONDARY_BUTTON_HEIGHT)
        self.filters_button.setToolTip(
            tr("app.filters.tooltip.toggle")
        )
        self.filters_button.clicked.connect(self._on_filters_toggled)
        second.addWidget(
            self.filters_button, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self.profiles_plaque = QFrame()
        self.profiles_plaque.setObjectName("profilesPlaque")
        self.profiles_plaque.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self.profiles_plaque.setFixedHeight(COMMAND_PLAQUE_HEIGHT)
        self.profiles_layout = QHBoxLayout(self.profiles_plaque)
        self.profiles_layout.setContentsMargins(3, 3, 3, 3)
        self.profiles_layout.setSpacing(2)
        self.profile_buttons: dict[str, ProfileChip] = {}
        self.create_profile_button: QPushButton | None = None
        self.profile_add_button: QToolButton | None = None
        second.addWidget(self.profiles_plaque)
        second.addStretch(1)

        self.selected_caption = QLabel(tr("app.selection.caption"))
        self.selected_caption.setObjectName("countCaption")
        second.addWidget(self.selected_caption)

        self.selected_count = QLabel("0")
        self.selected_count.setObjectName("selectedCount")
        self.selected_count.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.selected_count.setMinimumWidth(18)
        second.addWidget(self.selected_count)
        second.addSpacing(2)

        self.clear_selection_button = QPushButton(tr("common.clear_selection"))
        self.clear_selection_button.setObjectName("clearSelectionButton")
        self.clear_selection_button.setFixedHeight(SECONDARY_BUTTON_HEIGHT)
        self.clear_selection_button.setToolTip(tr("common.clear_selection"))
        self.clear_selection_button.clicked.connect(
            self._on_clear_selection
        )
        second.addWidget(
            self.clear_selection_button, 0, Qt.AlignmentFlag.AlignVCenter
        )

        command = QFrame()
        command.setObjectName("commandPlaque")
        command.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        command.setFixedHeight(COMMAND_PLAQUE_HEIGHT)
        command_layout = QHBoxLayout(command)
        command_layout.setContentsMargins(3, 3, 3, 3)
        command_layout.setSpacing(2)

        self.start_button = QPushButton(tr("app.start.button"))
        self.start_button.setObjectName("primaryPill")
        self.start_button.setIcon(icons.icon("play", theme.ON_ACCENT, 14))
        self.start_button.setIconSize(QSize(14, 14))
        self.start_button.setFixedHeight(COMMAND_BUTTON_HEIGHT)
        self.start_button.clicked.connect(self._on_start)
        command_layout.addWidget(self.start_button)

        self.stop_button = QPushButton(tr("app.stop.button"))
        self.stop_button.setObjectName("ghostPill")
        self.stop_button.setIcon(
            icons.icon(
                "stop", ICON_TEXT, 14, disabled_color=ICON_DISABLED
            )
        )
        self.stop_button.setIconSize(QSize(14, 14))
        self.stop_button.setFixedHeight(COMMAND_BUTTON_HEIGHT)
        self.stop_button.setToolTip(
            tr("app.stop.tooltip.none")
        )
        self.stop_button.clicked.connect(self._on_stop)
        command_layout.addWidget(self.stop_button)

        second.addWidget(command)
        layout.addLayout(second)
        self.info_bar = InfoBar(central)
        info_row = QHBoxLayout()
        info_row.setContentsMargins(TABLE_SIDE_MARGIN, 0, TABLE_SIDE_MARGIN, 8)
        info_row.setSpacing(0)
        info_row.addWidget(self.info_bar)
        layout.addLayout(info_row)

        self.table = AppTableView(icon_cache=self._icon_cache)
        self.table.viewport().installEventFilter(self)
        # Выделение рисует delegate по состоянию контроллера: собственное
        # выделение Qt сбивалось при быстрых кликах по строкам.
        self.table.setSelectionMode(
            QTableView.SelectionMode.NoSelection
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        # По пикселям: автопрокрутка при протяжке у края должна быть плавной,
        # а не прыгать по строкам.
        self.table.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.table.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(
            MAIN_TABLE_ROW_HEIGHT
        )
        self.table.action_triggered.connect(self._on_row_action)
        self.table.row_toggled.connect(self._on_row_toggled)
        self.table.rows_dragged.connect(self._on_rows_dragged)
        self.table.drag_finished.connect(self._on_drag_finished)
        self.table.rows_range_toggled.connect(self._on_rows_range_toggled)
        self.table.row_menu_requested.connect(self._on_row_menu)

        self.model = AppTableModel(self.controller, self)
        self.table.setModel(self.model)
        self.model.dataChanged.connect(self._on_model_data_changed)
        self.model.modelReset.connect(self._on_model_reset)
        self.model.rename_finished.connect(self._on_rename_finished)

        header = self.table.horizontalHeader()
        header.setFixedHeight(TABLE_HEADER_HEIGHT)
        # Все столбцы можно перетаскивать; стартовые ширины задаются
        # настройками или значениями по умолчанию.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        # Пустая колонка-заполнитель: таблица занимает всю ширину, а ширины
        # настоящих колонок остаются такими, какими их выставил пользователь.
        header.setSectionResizeMode(
            COLUMN_FILLER, QHeaderView.ResizeMode.Stretch
        )
        header.setStretchLastSection(False)
        # Заглушка-растяжка не должна добавлять лишнюю прокрутку, когда
        # реальные колонки уже помещаются в окно.
        header.setMinimumSectionSize(0)

        self._applying_column_widths = False
        self._column_save_timer = QTimer(self)
        self._column_save_timer.setSingleShot(True)
        self._column_save_timer.setInterval(COLUMN_WIDTH_SAVE_DELAY_MS)
        self._column_save_timer.timeout.connect(self._save_column_widths)
        header.sectionResized.connect(self._on_section_resized)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.sectionClicked.connect(self._on_header_clicked)
        header.sectionHandleDoubleClicked.connect(
            self._on_header_handle_double_clicked
        )
        self._sort_save_timer = QTimer(self)
        self._sort_save_timer.setSingleShot(True)
        self._sort_save_timer.setInterval(SORT_SAVE_DELAY_MS)
        self._sort_save_timer.timeout.connect(self._save_sort)
        self._sort_apply_timer = QTimer(self)
        self._sort_apply_timer.setSingleShot(True)
        self._sort_apply_timer.setInterval(SORT_APPLY_DEBOUNCE_MS)
        self._sort_apply_timer.timeout.connect(self._apply_pending_sort)
        # Выбор, накопленный протяжкой мышью, пишется в settings.json не на
        # каждое движение, а через короткую паузу (и сразу при отпускании).
        self._selection_save_timer = QTimer(self)
        self._selection_save_timer.setSingleShot(True)
        self._selection_save_timer.setInterval(SELECTION_SAVE_DELAY_MS)
        self._selection_save_timer.timeout.connect(self._save_selection)
        self._selection_dirty = False
        self.apply_saved_column_widths()

        # Таблица занимает всю доступную высоту до постоянного нижнего
        # бара; полоса чипов и карточка «Журнал и сводка» — оверлеи внутри
        # области строк/поверх таблицы, они не сжимают её и не закрывают
        # полосы прокрутки.
        self.table_card = TableCard(self.table, central)
        table_row = QVBoxLayout()
        table_row.setContentsMargins(
            TABLE_SIDE_MARGIN, 0, TABLE_SIDE_MARGIN, 0
        )
        table_row.setSpacing(0)
        table_row.addWidget(self.table_card)
        layout.addLayout(table_row, 1)
        self.bottom_bar = self._build_bottom_bar()
        layout.addWidget(self.bottom_bar)
        self.busy_overlay = BusyOverlay(self.table.viewport())
        self.busy_overlay.setGeometry(self.table.viewport().rect())
        self.filter_host = self._build_filter_dock(self.table.viewport())
        self.popup_host = self._build_details_popup(central)
        self.table.scrolled.connect(self._layout_overlays)
        self.table.installEventFilter(self)
        self.table.viewport().installEventFilter(self)
        self.bottom_bar.installEventFilter(self)

        self.setCentralWidget(central)
        self._apply_details_state()

        self._install_shortcuts()

        self.plan_timer = QTimer(self)
        self.plan_timer.setSingleShot(True)
        self.plan_timer.setInterval(PLAN_UPDATE_DELAY_MS)
        self.plan_timer.timeout.connect(self._update_plan_panel)
        self._plan_icon_timer = QTimer(self)
        self._plan_icon_timer.setInterval(ICON_PREWARM_INTERVAL_MS)
        self._plan_icon_timer.timeout.connect(self._prewarm_plan_icons_step)

    def _build_bottom_bar(self) -> QFrame:
        """Нижняя полоса под таблицей: без фона, только кнопки и сводка."""

        bar = QFrame()
        bar.setObjectName("bottomBar")
        bar.setFrameShape(QFrame.Shape.NoFrame)
        bar.setFixedHeight(BOTTOM_BAR_HEIGHT)
        bar.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        row = QHBoxLayout(bar)
        row.setContentsMargins(
            BOTTOM_BAR_SIDE_PADDING, 0, BOTTOM_BAR_SIDE_PADDING, 0
        )
        row.setSpacing(12)

        self.refresh_button = QPushButton(tr("common.refresh"))
        self.refresh_button.setObjectName("bottomRefreshButton")
        self.refresh_button.setIcon(
            icons.icon_with_gap(
                "refresh", ICON_TEXT, 16, 5, disabled_color=ICON_DISABLED
            )
        )
        self.refresh_button.setIconSize(QSize(21, 16))
        self.refresh_button.setFixedHeight(SECONDARY_BUTTON_HEIGHT)
        self.refresh_button.clicked.connect(self._on_refresh)
        row.addWidget(self.refresh_button)

        self.summary_widget = QWidget()
        summary = QHBoxLayout(self.summary_widget)
        summary.setContentsMargins(0, 0, 0, 0)
        summary.setSpacing(10)
        self.updated_label = ElidedLabel(tr("app.bottom.updated_initial"))
        self.updated_label.setObjectName("summaryItem")
        self.found_label = QLabel(tr("app.bottom.found", count=0))
        self.found_label.setObjectName("summaryItem")
        self.running_label = QLabel(tr("app.bottom.running", count=0))
        self.running_label.setObjectName("summaryItem")
        summary.addWidget(self.updated_label, 1)
        summary.addWidget(self._summary_separator())
        summary.addWidget(self.found_label)
        summary.addWidget(self._summary_separator())
        summary.addWidget(self.running_label)
        row.addWidget(self.summary_widget)
        row.addStretch(1)

        self.details_toggle_button = QPushButton(tr("app.bottom.details"))
        self.details_toggle_button.setObjectName("panelToggle")
        self.details_toggle_button.setIconSize(QSize(12, 12))
        self.details_toggle_button.setFixedHeight(SECONDARY_BUTTON_HEIGHT)
        self.details_toggle_button.clicked.connect(
            self._on_details_toggled
        )
        row.addWidget(self.details_toggle_button)
        return bar

    def _build_filter_dock(self, parent: QWidget) -> QWidget:
        """Полоса чипов фильтров: без общего фона, чипы с тенью.

        Родитель — viewport таблицы: клики по промежуткам и пустым местам
        проходят к строкам, а полосы прокрутки таблицы не перекрываются.
        """

        host = QWidget(parent)
        host.setObjectName("overlayHost")
        # Пустые места и промежутки полосы не должны «съедать» наведение:
        # движение мыши пересчитывает строку таблицы под курсором.
        host.setMouseTracking(True)
        host_layout = QHBoxLayout(host)
        host_layout.setContentsMargins(FILTER_DOCK_PADDING_X, 0, 0, 0)
        host_layout.setSpacing(FILTER_DOCK_CLEAR_GAP)

        self.filter_clear_chip = FilterClearChip()
        self.filter_clear_chip.clicked.connect(self._on_filter_clear_clicked)
        host_layout.addWidget(
            self.filter_clear_chip, 0, Qt.AlignmentFlag.AlignVCenter
        )

        scroll = FilterChipScroll()
        scroll.setFixedHeight(FILTER_DOCK_HEIGHT)
        scroll.setMouseTracking(True)
        scroll.viewport().setMouseTracking(True)
        chips = QWidget()
        chips.setObjectName("filterChips")
        chips.setMouseTracking(True)
        chips_layout = QHBoxLayout(chips)
        chips_layout.setContentsMargins(
            FILTER_DOCK_PADDING_X,
            FILTER_DOCK_PADDING_Y,
            FILTER_DOCK_PADDING_X,
            FILTER_DOCK_PADDING_Y,
        )
        chips_layout.setSpacing(6)
        chips_layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.filter_chips: dict[str, FilterChip] = {}
        for key, caption in FILTER_DEFINITIONS:
            chip = FilterChip(caption)
            chip.setFixedHeight(FILTER_CHIP_HEIGHT)
            chip.clicked.connect(
                lambda _checked=False, chip_key=key: self._on_filter_clicked(
                    chip_key
                )
            )
            chips_layout.addWidget(chip)
            self.filter_chips[key] = chip
        scroll.set_content(chips)
        host_layout.addWidget(scroll, 1)

        self.filter_scroll = scroll
        return host

    def _build_details_popup(self, parent: QWidget) -> QWidget:
        """Pop-up «Журнал / Сводка» над нижним баром."""

        host = QWidget(parent)
        host.setObjectName("overlayHost")
        host.setFixedHeight(
            DETAILS_POPUP_HEIGHT + 2 * DETAILS_POPUP_SHADOW_PAD
        )
        host_layout = QVBoxLayout(host)
        host_layout.setContentsMargins(
            DETAILS_POPUP_SHADOW_PAD,
            DETAILS_POPUP_SHADOW_PAD,
            DETAILS_POPUP_SHADOW_PAD,
            DETAILS_POPUP_SHADOW_PAD,
        )
        host_layout.setSpacing(0)

        panel = QFrame()
        panel.setObjectName("detailsPopup")
        panel.setFixedHeight(DETAILS_POPUP_HEIGHT)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(0)

        header = QWidget()
        header.setObjectName("detailsHead")
        header.setFixedHeight(DETAILS_HEAD_HEIGHT)
        head = QHBoxLayout(header)
        head.setContentsMargins(*DETAILS_HEAD_MARGINS)
        head.setSpacing(2)

        self.log_tab_button = QPushButton(tr("app.details.tab.log"))
        self.log_tab_button.setObjectName("detailsTab")
        self.log_tab_button.setCheckable(True)
        self.log_tab_button.setAutoExclusive(True)
        self.log_tab_button.setFixedHeight(DETAILS_HEAD_HEIGHT)
        self.log_tab_button.clicked.connect(
            lambda: self._select_details_tab("log")
        )
        self.summary_tab_button = QPushButton(tr("app.details.tab.summary"))
        self.summary_tab_button.setObjectName("detailsTab")
        self.summary_tab_button.setCheckable(True)
        self.summary_tab_button.setAutoExclusive(True)
        self.summary_tab_button.setFixedHeight(DETAILS_HEAD_HEIGHT)
        self.summary_tab_button.clicked.connect(
            lambda: self._select_details_tab("summary")
        )
        head.addWidget(self.log_tab_button)
        head.addWidget(self.summary_tab_button)
        head.addStretch(1)

        self.log_clear_button = QPushButton(tr("app.details.log.clear"))
        self.log_clear_button.setObjectName("detailsClearButton")
        self.log_clear_button.setFixedHeight(26)
        self.log_clear_button.setToolTip(tr("app.details.log.clear"))
        self.log_clear_button.clicked.connect(self._clear_log)
        head.addWidget(self.log_clear_button)

        self.details_close_button = QToolButton()
        self.details_close_button.setObjectName("panelClose")
        self.details_close_button.setIcon(icons.icon("x", ICON_TEXT, 14))
        self.details_close_button.setIconSize(QSize(14, 14))
        self.details_close_button.setFixedSize(30, 30)
        self.details_close_button.setToolTip(tr("app.bottom.details.tooltip.hide"))
        self.details_close_button.clicked.connect(self._on_details_toggled)
        head.addWidget(self.details_close_button)
        panel_layout.addWidget(header)

        self._details_body = QWidget()
        self._details_body.setObjectName("detailsBody")
        body_layout = QVBoxLayout(self._details_body)
        body_layout.setContentsMargins(*DETAILS_BODY_MARGINS)
        body_layout.setSpacing(0)

        self._details_stack = QStackedWidget()
        self._details_stack.setContentsMargins(0, 0, 0, 0)
        self.summary_box = SummaryPanel(PLAN_EMPTY_SELECTION_WARNING)
        self._details_stack.addWidget(self.summary_box)

        self.log_box = QWidget()
        self.log_box.setObjectName("logPane")
        log_layout = QVBoxLayout(self.log_box)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.setSpacing(0)
        self.log_text = LogView()
        self._log_entries: list[tuple[str, str, str]] = []
        self._log_placeholder_key = "app.details.log.empty"
        self.log_text.set_placeholder(tr(self._log_placeholder_key))
        log_layout.addWidget(self.log_text)
        self._details_stack.addWidget(self.log_box)
        self._details_stack.setCurrentWidget(self.log_box)
        body_layout.addWidget(self._details_stack, 1)

        panel_layout.addWidget(self._details_body, 1)
        host_layout.addWidget(panel)
        self.details_popup = panel
        # Эффект прозрачности — на карточке без маски: сочетание
        # QGraphicsOpacityEffect и setMask на одном виджете в Qt сдвигает
        # отрисовку на поля маски (тень), и pop-up «прыгает» до перерисовки.
        self._popup_opacity = QGraphicsOpacityEffect(panel)
        self._popup_opacity.setOpacity(1.0)
        panel.setGraphicsEffect(self._popup_opacity)
        return host

    @staticmethod
    def _summary_separator() -> QFrame:
        line = QFrame()
        line.setObjectName("summarySeparator")
        line.setFixedSize(1, 14)
        return line

    def _layout_overlays(self) -> None:
        """Расположить оверлеи: карточку над строками, чипы над баром/карточкой."""

        if getattr(self, "popup_host", None) is None:
            return
        bottom_bar = getattr(self, "bottom_bar", None)
        if bottom_bar is None:
            return
        central = self.centralWidget()
        viewport = self.table.viewport()
        viewport_origin = viewport.mapTo(central, QPoint(0, 0))
        viewport_width = viewport.width()
        viewport_height = viewport.height()
        bar_top = bottom_bar.geometry().top()

        card_width = max(
            viewport_width - 2 * DETAILS_POPUP_SIDE_INSET, 240
        )
        card_bottom = min(
            viewport_origin.y() + viewport_height,
            bar_top - DETAILS_POPUP_GAP,
        )
        card_top = card_bottom - DETAILS_POPUP_HEIGHT
        card_left = viewport_origin.x() + DETAILS_POPUP_SIDE_INSET
        self._popup_target = QPoint(
            card_left - DETAILS_POPUP_SHADOW_PAD,
            card_top - DETAILS_POPUP_SHADOW_PAD,
        )
        self.popup_host.setGeometry(
            self._popup_target.x(),
            self._popup_target.y(),
            card_width + 2 * DETAILS_POPUP_SHADOW_PAD,
            DETAILS_POPUP_HEIGHT + 2 * DETAILS_POPUP_SHADOW_PAD,
        )
        self._apply_popup_mask()

        if self._details_open:
            filter_y = (
                card_top
                - viewport_origin.y()
                - FILTER_DOCK_GAP
                - FILTER_DOCK_HEIGHT
            )
        else:
            filter_y = viewport_height - FILTER_DOCK_HEIGHT
        self.filter_host.setGeometry(
            0,
            filter_y,
            max(viewport_width, 200),
            FILTER_DOCK_HEIGHT,
        )
        self.filter_host.raise_()
        self.popup_host.raise_()
        overlay = getattr(self, "busy_overlay", None)
        if overlay is not None:
            overlay.setGeometry(viewport.rect())
            if overlay.active:
                overlay.raise_()

    def _apply_popup_mask(self) -> None:
        """Оставить интерактивной только карточку, без прозрачной тени.

        Иначе поле тени вокруг pop-up перехватывает мышь у полос прокрутки
        таблицы, которые оказываются под ним.
        """

        host = getattr(self, "popup_host", None)
        if host is None:
            return
        card = host.rect().adjusted(
            DETAILS_POPUP_SHADOW_PAD,
            DETAILS_POPUP_SHADOW_PAD,
            -DETAILS_POPUP_SHADOW_PAD,
            -DETAILS_POPUP_SHADOW_PAD,
        )
        host.setMask(QRegion(card) if card.isValid() else QRegion())

    def _on_overlay_resize(self) -> None:
        """Ресайз таблицы/бара: поправить pop-up'ы (анимацию завершить)."""

        if getattr(self, "popup_host", None) is None:
            return
        if self._popup_animation is not None:
            self._stop_popup_animation()
            self.popup_host.setVisible(self._details_open)
            self.filter_host.setVisible(self._filters_open)
            self._set_popup_opacity(1.0)
        self._layout_overlays()

    def _update_snapshot_interval(self) -> None:
        timer = getattr(self, "snapshot_timer", None)
        if timer is None:
            return
        active = self.isVisible() and not self.isMinimized()
        interval = (
            SNAPSHOT_ACTIVE_INTERVAL_MS
            if active
            else SNAPSHOT_BACKGROUND_INTERVAL_MS
        )
        if timer.interval() != interval:
            timer.setInterval(interval)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._update_snapshot_interval()
        self._update_tray_open_action()
        if getattr(self, "popup_host", None) is None:
            return
        self._on_overlay_resize()
        if self._details_open and self._details_tab == "summary":
            if self._plan_dirty or self._plan_signature is None:
                self._update_plan_panel()
            else:
                self._start_plan_icons()
        else:
            self._stop_plan_icons()
        self._ensure_active_chip_visible()
        if not getattr(self, "_initial_focus_done", False) and hasattr(
            self, "table"
        ):
            # При запуске приложение не должно выглядеть так, будто
            # пользователь уже кликнул в поиск: фокус сразу на таблице.
            self._initial_focus_done = True
            self.table.setFocus(Qt.FocusReason.OtherFocusReason)

    def hideEvent(self, event: Any) -> None:
        super().hideEvent(event)
        self._update_snapshot_interval()
        self._stop_plan_icons()
        self._update_tray_open_action()

    def changeEvent(self, event: Any) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_snapshot_interval()
            self._update_tray_open_action()

    def _stop_popup_animation(self) -> None:
        animation = self._popup_animation
        if animation is not None:
            animation.stop()
            self._popup_animation = None

    def _set_popup_opacity(self, value: float) -> None:
        if self._popup_opacity is not None:
            self._popup_opacity.setOpacity(value)

    def _ensure_popup_opacity(self) -> QGraphicsOpacityEffect:
        if self._popup_opacity is None:
            panel = self.details_popup
            self._popup_opacity = QGraphicsOpacityEffect(panel)
            self._popup_opacity.setOpacity(1.0)
            panel.setGraphicsEffect(self._popup_opacity)
        return self._popup_opacity

    def _set_popup_visible(self, visible: bool) -> None:
        self._layout_overlays()
        self.popup_host.setVisible(visible)
        self._set_popup_opacity(1.0)

    def _animate_popup(self, expanded: bool) -> None:
        """Плавно показать/скрыть pop-up в финальной геометрии (только fade)."""

        self._stop_popup_animation()
        self._layout_overlays()
        self.popup_host.setVisible(True)
        self.popup_host.raise_()
        opacity = self._ensure_popup_opacity()
        opacity.setOpacity(0.0 if expanded else 1.0)

        group = QParallelAnimationGroup(self)
        fade_animation = QPropertyAnimation(opacity, b"opacity", group)
        fade_animation.setDuration(POPUP_ANIMATION_MS)
        fade_animation.setStartValue(0.0 if expanded else 1.0)
        fade_animation.setEndValue(1.0 if expanded else 0.0)
        fade_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(fade_animation)

        def finish() -> None:
            if self._popup_animation is not group:
                return
            self._popup_animation = None
            if not self._details_open:
                self.popup_host.setVisible(False)
                self._set_popup_opacity(1.0)

        group.finished.connect(finish)
        self._popup_animation = group
        group.start()

    def _apply_details_state(self, *, animate: bool = False) -> None:
        """Свёрнута — только бар; раскрыта — pop-up со сводкой/журналом."""

        expanded = self._details_open
        current = self.summary_box if self._details_tab == "summary" else self.log_box
        self._details_stack.setCurrentWidget(current)
        self.summary_tab_button.setChecked(self._details_tab == "summary")
        self.log_tab_button.setChecked(self._details_tab == "log")
        if hasattr(self, "log_clear_button"):
            self.log_clear_button.setVisible(self._details_tab == "log")
        self.details_toggle_button.setIcon(
            icons.icon(
                "chevron-down" if expanded else "chevron-up",
                ICON_TEXT,
                12,
            )
        )
        self.details_toggle_button.setToolTip(
            tr("app.bottom.details.tooltip.hide")
            if expanded
            else tr("app.bottom.details.tooltip.show")
        )
        if animate and self.isVisible():
            self._animate_popup(expanded)
        else:
            self._stop_popup_animation()
            self._set_popup_visible(expanded)
        if expanded and self._details_tab == "summary":
            if self._plan_dirty or self._plan_signature is None:
                self._update_plan_panel()
            else:
                self._start_plan_icons()
        else:
            self._stop_plan_icons()

    def _on_details_toggled(self) -> None:
        """Развернуть или свернуть pop-up «Журнал и сводка»."""

        opened = not self._details_open
        if not self.controller.set_ui_setting("details_open", opened):
            self._log(tr("app.log.error.details_state"))
            return
        self._details_open = opened
        self._apply_details_state(animate=True)

    def _select_details_tab(self, tab: str) -> None:
        if tab not in ("summary", "log"):
            return
        self._details_tab = tab
        self._apply_details_state()

    # ------------------------------------------------------------ фильтры

    def _apply_filters_state(self) -> None:
        """Показать или скрыть pop-up чипов и синхронизировать кнопку."""

        self.filter_host.setVisible(self._filters_open)
        self.filters_button.setChecked(self._filters_open)
        self.filters_button.setToolTip(
            tr("app.filters.tooltip.hide")
            if self._filters_open
            else tr("app.filters.tooltip.show")
        )
        self._layout_overlays()
        if self._filters_open:
            self._ensure_active_chip_visible()

    def _sync_filter_chips(self) -> None:
        """Обновить счётчики и активность чипов по данным контроллера."""

        running = self.model.running_ids
        counter = getattr(self.controller, "count_visible", None)
        counts_changed = False
        for key, chip in self.filter_chips.items():
            if callable(counter):
                count = counter("", key, running)
            else:
                count = len(
                    self.controller.visible_apps("", key, running)
                )
            if self._chip_counts.get(key) != count:
                self._chip_counts[key] = count
                counts_changed = True
            chip.set_count(count)
            chip.set_active(key == self._active_filter)
        if counts_changed:
            self.filter_scroll.refresh_content()

    def _sync_chip_active(self) -> None:
        for key, chip in self.filter_chips.items():
            chip.set_active(key == self._active_filter)

    def _ensure_active_chip_visible(self) -> None:
        if not self._filters_open or not self.filter_host.isVisible():
            return
        chip = self.filter_chips.get(self._active_filter)
        if chip is not None:
            self.filter_scroll.ensure_visible(chip)

    def _on_filters_toggled(self, _checked: bool = False) -> None:
        """Показать или скрыть полосу чипов и запомнить состояние."""

        opened = not self._filters_open
        if not self.controller.set_ui_setting("filters_open", opened):
            self.filters_button.setChecked(self._filters_open)
            self._log(tr("app.log.error.filters_state"))
            return
        self._filters_open = opened
        self._apply_filters_state()

    def _on_filter_clicked(self, key: str) -> None:
        """Выбрать чип фильтра и перестроить список."""

        if key not in self.filter_chips:
            return
        if key == self._active_filter:
            self._sync_chip_active()
            self._ensure_active_chip_visible()
            return
        if not self.controller.set_ui_setting("active_filter", key):
            self._sync_chip_active()
            self._log(tr("app.log.error.active_filter"))
            return
        self._active_filter = key
        self._sync_chip_active()
        self._ensure_active_chip_visible()
        self._apply_filter(sync_chips=False)

    def _on_filter_clear_clicked(self) -> None:
        """Крестик-чип: вернуть фильтр «Все» и скрыть полосу чипов."""

        previous_filter = self._active_filter
        if previous_filter != "all":
            if not self.controller.set_ui_setting("active_filter", "all"):
                self._log(tr("app.log.error.active_filter"))
                return
        if not self.controller.set_ui_setting("filters_open", False):
            if previous_filter != "all":
                self.controller.set_ui_setting("active_filter", previous_filter)
            self._log(tr("app.log.error.filters_state"))
            return
        self._active_filter = "all"
        self._filters_open = False
        self._sync_chip_active()
        self._apply_filters_state()
        if previous_filter != "all":
            self._apply_filter(sync_chips=False)

    # ------------------------------------------------------------ сортировка

    def _update_sort_indicator(self) -> None:
        """Показать стрелку сортировки в заголовке активной колонки."""

        header = self.table.horizontalHeader()
        column = SORT_KEY_COLUMNS.get(self._sort["key"], COLUMN_NAME)
        order = (
            Qt.SortOrder.DescendingOrder
            if self._sort["descending"]
            else Qt.SortOrder.AscendingOrder
        )
        header.setSortIndicator(column, order)

    def _on_header_clicked(self, section: int) -> None:
        """Клик по заголовку сортирует, повторный меняет направление."""

        key = SORT_COLUMN_KEYS.get(section)
        if key is None:
            return
        if key != self._sort["key"]:
            sort = {"key": key, "descending": True}
        elif self._sort_stale:
            sort = {"key": key, "descending": True}
        else:
            sort = {"key": key, "descending": not self._sort["descending"]}
        self._set_sort(sort, defer=True)

    def _apply_sort_only(self) -> None:
        """Пересортировать уже отфильтрованные строки без перезагрузки."""

        current = self._current_app()
        scroll = self.table.verticalScrollBar().value()
        apps = self.controller.sort_apps(
            list(self.model.apps),
            key=self._sort["key"],
            descending=self._sort["descending"],
            running_ids=self.model.running_ids,
        )
        self.visible_ids = [app.id for app in apps]
        self.model.set_apps(apps)
        self._sort_stale = False
        self._applied_sort = dict(self._sort)
        self._restore_current_and_scroll(current, scroll)
        self.table.schedule_icon_prewarm()

    def _apply_pending_sort(self) -> None:
        """Применить отложенную сортировку; вернуться к ней же — без reorder."""

        if self._sort_apply_timer.isActive():
            self._sort_apply_timer.stop()
        if self._sort == self._applied_sort and not self._sort_stale:
            return
        self._apply_sort_only()

    def _flush_pending_sort(self) -> None:
        if self._sort_apply_timer.isActive():
            self._sort_apply_timer.stop()
        if self._sort == self._applied_sort and not self._sort_stale:
            return
        self._apply_sort_only()

    def _mark_state_changed(
        self, keys: tuple[str, ...] = ("check", "status")
    ) -> None:
        """Данные сортировки изменились: порядок строк устарел."""

        if self._sort["key"] in keys:
            self._sort_stale = True

    def _set_sort(self, sort: dict[str, Any], *, defer: bool = False) -> None:
        """Сменить сортировку: стрелка сразу, reorder — по debounce или сразу."""

        self._sort = dict(sort)
        self._update_sort_indicator()
        self._sort_save_timer.start()
        if defer:
            self._sort_apply_timer.start()
            return
        self._sort_apply_timer.stop()
        self._apply_sort_only()

    def _save_sort(self) -> None:
        """Сохранить активную сортировку; при ошибке откатить индикатор."""

        self._flush_pending_sort()
        if self._sort == self._saved_sort:
            return
        sort = dict(self._sort)
        if self.controller.set_ui_setting("sort", sort):
            self._saved_sort = sort
            return
        self._sort = dict(self._saved_sort)
        self._sort_stale = False
        self._sort_apply_timer.stop()
        self._update_sort_indicator()
        self._apply_sort_only()
        self._log(tr("app.log.error.sort"))

    def _install_shortcuts(self) -> None:
        """Клавиатурные дубли быстрых действий для выделенной строки."""

        bindings: tuple[tuple[str, Callable[[], None]], ...] = (
            ("F2", self._shortcut_rename),
            ("Ctrl+L", lambda: self._toggle_selected_status("locked")),
            ("Ctrl+H", lambda: self._toggle_selected_status("hidden")),
            ("Ctrl+Shift+A", lambda: self._toggle_selected_status("run_as_admin")),
            ("Ctrl+Z", self._on_history_back),
            ("Ctrl+Y", self._on_history_forward),
            ("Return", self._on_start),
            ("Delete", self._shortcut_remove),
            ("Space", self._shortcut_toggle_selection),
            ("Ctrl+A", self._shortcut_select_all),
            ("Esc", self._shortcut_clear_selection),
        )
        self.table_shortcuts: list[QShortcut] = []
        for sequence, handler in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self.table)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(handler)
            self.table_shortcuts.append(shortcut)

        self.window_shortcuts: list[QShortcut] = []
        window_bindings: tuple[tuple[str, Callable[[], None]], ...] = (
            ("Ctrl+F", self._focus_search),
            ("F5", self._on_refresh),
            ("F1", self._on_help),
            ("Ctrl+,", self._on_settings),
        )
        for sequence, handler in window_bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(handler)
            self.window_shortcuts.append(shortcut)

    def _focus_search(self) -> None:
        """Ctrl+F: фокус в поле поиска с выделением запроса."""

        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _focus_search_field(self) -> None:
        """Клик по лупе/капсуле начинает ввод без принудительного скачка курсора."""

        self.search_edit.setFocus(Qt.FocusReason.MouseFocusReason)

    def _forward_filter_hover(self, source: QWidget, local_pos: QPoint) -> None:
        """Передать наведение из пустого места полосы чипов таблице."""

        table = getattr(self, "table", None)
        if table is None:
            return
        viewport = table.viewport()
        pos = source.mapTo(viewport, local_pos)
        if viewport.rect().contains(pos):
            table.update_hover_at(pos)
        else:
            table.app_delegate.set_hover(-1, None)

    def _set_search_focus(self, focused: bool) -> None:
        search_field = getattr(self, "search_field", None)
        if search_field is None:
            return
        search_field.setProperty("focused", focused)
        style = search_field.style()
        if style is not None:
            style.unpolish(search_field)
            style.polish(search_field)

    _FILTERED_EVENT_TYPES = frozenset(
        (
            QEvent.Type.Paint,
            QEvent.Type.Resize,
            QEvent.Type.KeyPress,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseMove,
            QEvent.Type.Enter,
            QEvent.Type.Leave,
        )
    )

    def eventFilter(self, watched: Any, event: Any) -> bool:
        """Esc в поиске, фокус по лупе, клик мимо поля и ресайз оверлеев."""

        # Фильтр стоит на QApplication и получает все события всех виджетов
        # (включая массовые Polish/StyleChange при смене темы): тип берём
        # один раз и сразу выходим для неинтересных событий.
        event_type = event.type()
        if event_type not in self._FILTERED_EVENT_TYPES:
            return super().eventFilter(watched, event)
        table = getattr(self, "table", None)
        if (
            event_type == QEvent.Type.Paint
            and table is not None
            and watched is table.viewport()
            and not getattr(self, "_first_frame_marked", True)
        ):
            self._first_frame_marked = True
            perf.mark("first_frame")
        if event_type == QEvent.Type.Resize and (
            watched is table
            or (table is not None and watched is table.viewport())
            or watched is getattr(self, "bottom_bar", None)
        ):
            self._on_overlay_resize()

        search_edit = getattr(self, "search_edit", None)
        filter_host = getattr(self, "filter_host", None)
        if (
            filter_host is not None
            and isinstance(watched, QWidget)
            and (watched is filter_host or filter_host.isAncestorOf(watched))
        ):
            if event_type == QEvent.Type.MouseMove:
                if isinstance(watched, QPushButton):
                    self.table.app_delegate.set_hover(-1, None)
                else:
                    self._forward_filter_hover(
                        watched, event.position().toPoint()
                    )
            elif event_type == QEvent.Type.Enter and isinstance(
                watched, QPushButton
            ):
                self.table.app_delegate.set_hover(-1, None)
            elif event_type == QEvent.Type.Leave:
                self.table.app_delegate.set_hover(-1, None)

        search_edit = getattr(self, "search_edit", None)
        if search_edit is not None and watched is search_edit:
            if (
                event_type == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape
            ):
                if self.search_edit.text():
                    self.search_edit.clear()
                self.table.setFocus()
                return True

        if (
            event_type == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and self.isVisible()
            and self.search_edit.hasFocus()
            and (watched is self or self.isAncestorOf(watched))
            and not (
                watched is self.search_field
                or watched is self.search_edit
                or self.search_field.isAncestorOf(watched)
            )
        ):
            # Клик по фону, заголовку, панелям или таблице: фокус уходит
            # из поиска, а таблица остаётся управляемой с клавиатуры.
            self.table.setFocus()
        return super().eventFilter(watched, event)

    def _current_app(self) -> AppInfo | None:
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        return self.model.app_at(index.row())

    def _shortcut_rename(self) -> None:
        app = self._current_app()
        if app is not None:
            self._start_rename(app)

    def _shortcut_remove(self) -> None:
        app = self._current_app()
        if app is not None:
            self._remove_app(app)

    def _shortcut_toggle_selection(self) -> None:
        app = self._current_app()
        if app is not None:
            self._on_row_toggled(app.id)

    def _shortcut_select_all(self) -> None:
        """Ctrl+A: отметить все строки активного фильтра и поиска."""

        if self.controller.busy or not self.visible_ids:
            return
        if not self.controller.select_all(list(self.visible_ids), save=False):
            self._log(tr("app.log.error.select_all"))
            return
        self._mark_selection_changed()
        self._refresh_selection_views()

    def _shortcut_clear_selection(self) -> None:
        """Esc: снять выбор со всех приложений."""

        self._on_clear_selection()

    def _toggle_selected_status(self, key: str) -> None:
        app = self._current_app()
        if app is None:
            return
        if key == "locked" and app.protected:
            self._log(
                tr("app.log.error.protected_unlock", name=app.name)
            )
            return
        self._set_app_status(app.id, key, not bool(getattr(app, key)))

    def _on_system_color_scheme_changed(self, _scheme: Any = None) -> None:
        if self.controller.ui_settings().get("theme") == "system":
            self._apply_theme()

    def _apply_theme(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        settings = self.controller.ui_settings()
        theme.apply(
            app,
            settings.get("theme", "dark"),
            settings.get("accent", "mono"),
        )
        refresh_theme()
        start_button = getattr(self, "start_button", None)
        if start_button is not None:
            start_button.setIcon(icons.icon("play", theme.ON_ACCENT, 14))
        icon_refresh = (
            (getattr(self, "history_back", None), "arrow-left", 14),
            (getattr(self, "history_forward", None), "arrow-right", 14),
            (getattr(self, "add_button", None), "plus", 16),
            (getattr(self, "bug_button", None), "bug", 17),
            (getattr(self, "help_button", None), "help", 17),
            (getattr(self, "settings_button", None), "settings", 17),
            (getattr(self, "filters_button", None), "filter", 14),
            (getattr(self, "stop_button", None), "stop", 14),
            (getattr(self, "refresh_button", None), "refresh", 16),
            (getattr(self, "details_close_button", None), "x", 14),
            (getattr(self, "create_profile_button", None), "plus", 15),
            (getattr(self, "profile_add_button", None), "plus", 15),
        )
        for button, icon_name, size in icon_refresh:
            if button is None:
                continue
            if isinstance(button, HoverIconButton):
                button.set_tinted_icon(
                    icon_name,
                    ICON_TEXT,
                    size,
                    disabled_color=ICON_DISABLED,
                )
                continue
            if button is getattr(self, "refresh_button", None):
                button.setIcon(
                    icons.icon_with_gap(
                        icon_name,
                        ICON_TEXT,
                        size,
                        5,
                        disabled_color=ICON_DISABLED,
                    )
                )
                continue
            button.setIcon(
                icons.icon(
                    icon_name,
                    ICON_TEXT,
                    size,
                    disabled_color=ICON_DISABLED,
                )
            )
        for widget in getattr(self, "findChildren", lambda *_a: [])(
            SearchField
        ):
            refresh = getattr(widget, "refresh_theme", None)
            if callable(refresh):
                refresh()
        if hasattr(self, "table"):
            self.table.viewport().update()
        for card in self.findChildren(TableCard):
            card.update()
        if hasattr(self, "log_text") and hasattr(self, "_log_entries"):
            self._render_log()
        if getattr(self, "tray_icon", None) is not None:
            self.tray_icon.setIcon(tray_icon())
            self._rebuild_tray_menu()
        self.update()

    # ------------------------------------------------------- режим лаунчера

    @property
    def starts_minimized(self) -> bool:
        """Запускать окно скрытым в трее (если трей доступен)."""

        if self.tray_icon is None:
            return False
        return bool(self._launcher_settings().get("start_minimized", False))

    def _launcher_settings(self) -> dict[str, bool]:
        values = dict(LAUNCHER_DEFAULTS)
        getter = getattr(self.controller, "launcher_settings", None)
        if callable(getter):
            try:
                raw = getter()
            except Exception:
                raw = None
            if isinstance(raw, dict):
                for key, default in LAUNCHER_DEFAULTS.items():
                    item = raw.get(key, default)
                    if type(item) is bool:
                        values[key] = item
        return values

    def _setup_launcher(self) -> None:
        self._setup_tray()
        if self._manage_system:
            desired = bool(
                self._launcher_settings().get("autostart", False)
            )
            if desired and autostart.is_startup_disabled():
                # Пользователь выключил автозагрузку в Task Manager:
                # уважаем его выбор и снимаем настройку приложения.
                self.controller.set_launcher_setting("autostart", False)
                desired = False
            if not autostart.sync_registered(desired):
                self._log(tr("app.log.error.autostart"))
        self._apply_global_hotkey()

    def _refresh_autostart_from_system(self) -> None:
        """Привести переключатель автозагрузки к состоянию Windows."""

        if not self._manage_system:
            return
        stored = bool(self._launcher_settings().get("autostart", False))
        actual = autostart.is_enabled()
        if actual != stored:
            self.controller.set_launcher_setting("autostart", actual)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self)
        tray.setToolTip(tr("app.window_title"))
        tray.setIcon(tray_icon())
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray_icon = tray
        self._rebuild_tray_menu()

    def _rebuild_tray_menu(self) -> None:
        if self.tray_icon is None:
            return
        old_menu = self._tray_menu
        menu = style_popup_menu(QMenu(self))

        open_action = QAction(icons.icon("app", ICON_TEXT, 16), "", menu)
        open_action.triggered.connect(
            lambda _checked=False: self._on_tray_open_hide()
        )
        menu.addAction(open_action)
        self._tray_open_action = open_action
        menu.addSeparator()

        profiles_menu = menu.addMenu(tr("tray.menu.profiles"))
        self._tray_profiles_menu = profiles_menu
        self._populate_tray_profiles(profiles_menu)
        menu.addSeparator()

        settings_action = QAction(
            icons.icon("settings", ICON_TEXT, 16),
            tr("tray.menu.settings"),
            menu,
        )
        settings_action.triggered.connect(
            lambda _checked=False: self._open_from_tray(self._on_settings)
        )
        menu.addAction(settings_action)
        menu.addSeparator()

        help_action = QAction(
            icons.icon("help", ICON_TEXT, 16),
            tr("tray.menu.help"),
            menu,
        )
        help_action.triggered.connect(
            lambda _checked=False: self._open_from_tray(self._on_help)
        )
        menu.addAction(help_action)

        report_action = QAction(
            icons.icon("bug", ICON_TEXT, 16),
            tr("tray.menu.report"),
            menu,
        )
        report_action.triggered.connect(
            lambda _checked=False: self._open_from_tray(self._on_bug_report)
        )
        menu.addAction(report_action)
        menu.addSeparator()

        exit_action = QAction(
            icons.icon("x", ICON_DANGER, 16),
            tr("tray.menu.exit"),
            menu,
        )
        exit_action.triggered.connect(
            lambda _checked=False: self._request_quit_from_tray()
        )
        menu.addAction(exit_action)

        self._tray_menu = menu
        self.tray_icon.setContextMenu(menu)
        self._update_tray_open_action()
        if old_menu is not None:
            old_menu.deleteLater()

    def _populate_tray_profiles(self, menu: QMenu) -> None:
        menu.clear()
        profiles = self.controller.get_profiles()
        if not profiles:
            empty = menu.addAction(tr("tray.menu.profiles_empty"))
            empty.setEnabled(False)
            return
        for position, profile in enumerate(profiles):
            color = (
                profile.color
                or PROFILE_COLORS[position % len(PROFILE_COLORS)]
            )
            action = QAction(profile_dot_icon(color), profile.name, menu)
            action.triggered.connect(
                lambda _checked=False, profile_id=profile.id: (
                    self._run_profile_from_tray(profile_id)
                )
            )
            menu.addAction(action)

    def _update_tray_open_action(self) -> None:
        action = getattr(self, "_tray_open_action", None)
        if action is None:
            return
        if self.isVisible() and not self.isMinimized():
            action.setText(tr("tray.menu.hide"))
        else:
            action.setText(tr("tray.menu.open"))

    def _on_tray_activated(self, reason: Any) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._on_tray_open_hide()

    def _on_tray_open_hide(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self._hide_to_tray()
        else:
            self._show_window()

    def _open_from_tray(self, handler: Callable[[], None]) -> None:
        self._show_window()
        handler()

    def _run_profile_from_tray(self, profile_id: str) -> None:
        self._on_run_profile(profile_id)

    def _show_window(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _hide_to_tray(self, *, show_message: bool = False) -> None:
        if self.tray_icon is None:
            return
        self._flush_pending_ui_state()
        self.hide()
        self._update_tray_open_action()
        if (
            show_message
            and not self._tray_hint_shown
            and not self._launcher_settings().get("tray_hint_shown", False)
        ):
            self._tray_hint_shown = True
            self.controller.set_launcher_setting("tray_hint_shown", True)
            self.tray_icon.showMessage(
                tr("tray.message.hidden.title"),
                tr("tray.message.hidden.body"),
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )

    def _toggle_from_hotkey(self) -> None:
        if (
            self.isVisible()
            and not self.isMinimized()
            and self.isActiveWindow()
        ):
            self._hide_to_tray()
        else:
            self._show_window()

    def _should_hide_instead_of_close(self) -> bool:
        if self._quitting or self.tray_icon is None:
            return False
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        return bool(self._launcher_settings().get("close_to_tray", False))

    def _apply_global_hotkey(self) -> bool:
        want = bool(self._launcher_settings().get("global_hotkey", True))
        if not self._manage_system or not want:
            self._unregister_hotkey()
            return True
        if self._hotkey_filter is not None and self._hotkey_filter.registered:
            return True
        application = QApplication.instance()
        if application is None:
            return False
        filter_ = hotkey.GlobalHotkey(self._toggle_from_hotkey)
        application.installNativeEventFilter(filter_)
        if filter_.register():
            self._hotkey_filter = filter_
            return True
        application.removeNativeEventFilter(filter_)
        if not self._hotkey_failed_logged:
            self._hotkey_failed_logged = True
            self._log(tr("app.log.error.global_hotkey"))
        return False

    def _unregister_hotkey(self) -> None:
        filter_ = self._hotkey_filter
        if filter_ is None:
            return
        application = QApplication.instance()
        if application is not None:
            try:
                application.removeNativeEventFilter(filter_)
            except Exception:
                pass
        filter_.unregister()
        self._hotkey_filter = None

    def _shutdown_launcher(self) -> None:
        self._unregister_hotkey()
        if self.tray_icon is not None:
            self.tray_icon.hide()

    def _request_quit_from_tray(self) -> None:
        """Отложить выход из трея, чтобы контекстное меню успело закрыться."""

        QTimer.singleShot(0, self._quit_application)

    def _quit_application(self) -> None:
        self._quitting = True
        for name in ("snapshot_timer", "event_timer", "age_timer"):
            timer = getattr(self, name, None)
            if timer is not None:
                timer.stop()
        try:
            self._shutdown_launcher()
        except Exception:
            LOG.exception(tr("app.log.error.quit"))
        try:
            self.close()
        except Exception:
            LOG.exception(tr("app.log.error.quit"))
        application = QApplication.instance()
        if application is not None:
            application.quit()

    def _on_launcher_setting_changed(
        self,
        key: str,
        value: bool,
        dialog: SettingsDialog | None = None,
    ) -> None:
        previous = bool(
            self._launcher_settings().get(
                key, LAUNCHER_DEFAULTS.get(key, False)
            )
        )
        if not self.controller.set_launcher_setting(key, value):
            self._log(tr("app.log.error.save_setting", key=key))
            if dialog is not None:
                dialog.set_launcher_switch(key, previous)
            return
        if key == "global_hotkey":
            if self._manage_system and value:
                if not self._apply_global_hotkey():
                    self.controller.set_launcher_setting(key, previous)
                    if dialog is not None:
                        dialog.set_launcher_switch(key, previous)
            else:
                self._apply_global_hotkey()
        elif key == "autostart" and self._manage_system:
            if not autostart.set_registered(value):
                self.controller.set_launcher_setting(key, previous)
                if dialog is not None:
                    dialog.set_launcher_switch(key, previous)
                self._log(tr("app.log.error.autostart"))

    # ---------------------------------------------------- события контроллера

    def _poll_events(self) -> None:
        while True:
            try:
                event = self.controller.events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(event)

    def _handle_event(self, event: ControllerEvent) -> None:
        if event.kind == "apps":
            payload = event.payload
            source = payload if isinstance(payload, list) else self.controller.apps
            signature = tuple(str(app.id) for app in source)
            source_changed = signature != self._fit_source_signature
            self._fit_source_signature = signature
            # Статусы и переименования приходят тем же набором id: порядок
            # не пересортировываем, пока пользователь не нажмёт заголовок.
            self._apply_filter(
                take_snapshot=True,
                fit_columns=source_changed,
                sort=source_changed,
            )
            self._start_icon_preload()
        elif event.kind == "result":
            self._on_result(event.payload)
        elif event.kind == "error":
            self._on_error(str(event.payload))
        elif event.kind == "log":
            self._log(str(event.payload))
        elif event.kind == "busy":
            busy = bool(event.payload)
            reason = (
                str(getattr(self.controller, "busy_reason", "") or "")
                if busy
                else ""
            )
            self._set_busy(busy, reason)
            if not busy:
                # Событие result приходит до busy=False, поэтому снимок
                # после операции делаем здесь, когда контроллер уже свободен.
                self._refresh_running()
        elif event.kind == "snapshot":
            self._on_snapshot(event.payload)
        elif event.kind == "profiles":
            self._sync_profiles()
        elif event.kind == "app_action":
            self._on_app_action(event.payload or {})

    def _on_snapshot(self, snapshot: Any) -> None:
        """Применить фоновый снимок процессов к статусам строк."""

        if not isinstance(snapshot, ProcessSnapshot):
            return
        if self.controller.busy:
            return
        started = perf.now()
        previous = self._last_snapshot
        apps = self.controller.apps
        running_ids = running_ids_for_snapshot(
            snapshot,
            apps,
            previous=previous,
            previous_running_ids=self.model.running_ids,
            previous_app_ids=self._snapshot_app_ids,
        )
        self._last_snapshot = snapshot
        self._snapshot_app_ids = {app.id for app in apps}
        perf.measure("snapshot_apply", started, detail=f"{len(apps)} apps")
        if running_ids == self.model.running_ids:
            return
        changed = self.model.set_running(running_ids)
        if not changed:
            return
        self._sync_filter_chips()
        self._update_summary()
        self._update_counts()
        self._schedule_plan_update()
        self._mark_state_changed(("status",))
        if self._active_filter == "running":
            self._apply_filter(sort=False)

    def _on_app_action(self, payload: dict[str, Any]) -> None:
        """Занятость и результат быстрого действия над одной строкой."""

        app_id = str(payload.get("app_id", ""))
        if not app_id:
            return

        busy = bool(payload.get("busy"))
        self.model.set_app_busy(app_id, busy)
        if busy:
            return

        message = str(payload.get("message") or "")
        if message:
            self._log(message)
        if payload.get("action") in ("launch", "close"):
            self._refresh_running()

    # ------------------------------------------------------------------ список

    def _find_profile(self, profile_id: str) -> Profile | None:
        return next(
            (
                item
                for item in self.controller.get_profiles()
                if item.id == profile_id
            ),
            None,
        )

    def _sync_profiles(self) -> None:
        """Перестроить капсулу профилей по списку контроллера."""

        while self.profiles_layout.count():
            item = self.profiles_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.profile_buttons = {}
        self.create_profile_button = None
        self.profile_add_button = None

        profiles = self.controller.get_profiles()
        if not profiles:
            button = QPushButton(tr("app.profiles.create"))
            button.setObjectName("profileCreateChip")
            button.setIcon(icons.icon("plus", PROFILE_ACCENT, 14))
            button.setIconSize(QSize(14, 14))
            button.setFixedHeight(PROFILE_CHIP_HEIGHT)
            button.setAccessibleName(tr("app.profiles.create"))
            button.setToolTip(tr("app.profiles.create"))
            button.clicked.connect(self._on_create_profile)
            self.profiles_layout.addWidget(button)
            self.create_profile_button = button
        else:
            for position, profile in enumerate(profiles):
                color = (
                    profile.color
                    or PROFILE_COLORS[position % len(PROFILE_COLORS)]
                )
                chip = ProfileChip(profile.name, color)
                chip.setToolTip(
                    tr("app.profiles.chip.tooltip", name=profile.name)
                )
                chip.clicked.connect(
                    lambda _checked=False, profile_id=profile.id: (
                        self._on_run_profile(profile_id)
                    )
                )
                chip.setContextMenuPolicy(
                    Qt.ContextMenuPolicy.CustomContextMenu
                )
                chip.customContextMenuRequested.connect(
                    lambda position, profile_id=profile.id, widget=chip: (
                        self._on_profile_context_menu(
                            profile_id, widget.mapToGlobal(position)
                        )
                    )
                )
                self.profiles_layout.addWidget(chip)
                self.profile_buttons[profile.id] = chip
            add_button = round_icon_button(
                icons.icon("plus", ICON_TEXT, 15), tr("app.profiles.create")
            )
            add_button.setObjectName("profileAddButton")
            add_button.setFixedSize(PROFILE_CHIP_HEIGHT, PROFILE_CHIP_HEIGHT)
            add_button.setIconSize(QSize(15, 15))
            add_button.clicked.connect(self._on_create_profile)
            self.profiles_layout.addWidget(add_button)
            self.profile_add_button = add_button
        apply_pointing_cursors(self.profiles_plaque)
        self.profiles_plaque.updateGeometry()
        if getattr(self, "tray_icon", None) is not None:
            self._rebuild_tray_menu()

    def _on_create_profile(self) -> None:
        self._open_profile_editor(None)

    def _on_edit_profile(self, profile_id: str) -> None:
        profile = self._find_profile(profile_id)
        if profile is None:
            self._log(tr("app.log.error.profile_not_found"))
            self._sync_profiles()
            return
        self._open_profile_editor(profile)

    def _on_run_profile(self, profile_id: str) -> None:
        """Клик по чипу: применить выбор профиля и запустить сценарий."""

        if self.controller.busy:
            return
        self._flush_selection_save()
        self._flush_pending_sort()
        profile = self._find_profile(profile_id)
        if profile is None:
            self._sync_profiles()
            return

        running = (
            self._last_snapshot
            if self._last_snapshot is not None
            else ProcessSnapshot()
        )
        try:
            preview = self.controller.plan_profile(profile_id, running)
        except Exception:
            LOG.exception(tr("app.log.error.preview"))
            preview = None
        if preview is not None and preview.missing:
            self._log(
                tr(
                    "app.log.error.profile_missing",
                    name=profile.name,
                    names=", ".join(preview.missing),
                )
            )

        if not self.controller.run_profile(profile_id):
            self._log(
                tr("app.log.error.profile_empty", name=profile.name)
            )
            self._schedule_plan_update()
            return

        self._set_selection_summary(
            tr("app.selection.profile", name=profile.name), None
        )
        if preview is not None:
            self._plan_signature = None
            self._plan_dirty = True
            if self._is_summary_visible():
                self._show_summary_plan(preview.to_launch, preview.to_close)

    def _open_profile_editor(self, profile: Profile | None) -> None:
        profiles = self.controller.get_profiles()
        default_color = PROFILE_COLORS[len(profiles) % len(PROFILE_COLORS)]

        def preview_profile(
            launch_ids: list[str],
            close_ids: list[str],
            close_mode: str,
        ) -> PlanOverview | None:
            running = (
                self._last_snapshot
                if self._last_snapshot is not None
                else ProcessSnapshot()
            )
            return self.controller.plan_draft_profile(
                launch_ids, close_ids, close_mode, running
            )

        settings = self.controller.ui_settings()
        dialog = ProfileEditorDialog(
            self.controller.apps,
            profile=profile,
            default_color=default_color,
            on_save=self._save_profile_from_editor,
            preview=preview_profile,
            parent=self,
            icon_cache=self._icon_cache,
            dialog_sizes=self._ui_dialog_sizes(),
            on_dialog_size=self._save_dialog_size,
            column_widths=self._small_column_widths(),
            on_column_widths=self._save_small_column_widths,
            show_path=bool(settings.get("show_path", True)),
            show_checkboxes=bool(settings.get("show_checkboxes", True)),
        )
        apply_dialog_size(
            dialog, self._ui_dialog_sizes(), DIALOG_PROFILE_EDITOR
        )
        dialog.exec()
        self._remember_dialog_size(dialog, DIALOG_PROFILE_EDITOR)

    def _save_profile_from_editor(
        self,
        profile_id: str | None,
        name: str,
        app_ids: list[str],
        close_app_ids: list[str],
        close_mode: str,
        color: str,
    ) -> Profile | None:
        profile = self.controller.save_profile(
            name,
            app_ids,
            close_mode,
            close_app_ids=close_app_ids,
            color=color,
            profile_id=profile_id,
        )
        if profile is None:
            self._log(tr("app.log.error.profile_save", name=name))
            return None
        self._sync_profiles()
        if profile.close_mode == "all_others":
            closing = tr("app.log.profile_closing_all_others")
        elif profile.close_mode == "all_except":
            closing = tr(
                "app.log.profile_closing_all_except",
                count=len(profile.close_app_ids),
            )
        elif profile.close_mode == "selected":
            closing = str(len(profile.close_app_ids))
        else:
            closing = tr("app.log.profile_closing_none")
        key = "app.log.profile_saved" if profile_id else "app.log.profile_created"
        self._log(
            tr(
                key,
                name=profile.name,
                launch=len(profile.app_ids),
                closing=closing,
            )
        )
        return profile

    def _on_profile_context_menu(
        self, profile_id: str, global_pos: QPoint
    ) -> None:
        profile = self._find_profile(profile_id)
        if profile is None:
            self._sync_profiles()
            return
        menu = self._build_profile_menu(profile)
        menu.exec(global_pos)

    def _build_profile_menu(self, profile: Profile) -> QMenu:
        menu = style_popup_menu(QMenu(self))
        self._add_menu_header(menu, profile.name)
        edit = menu.addAction(
            icons.icon("pencil", ICON_RENAME), tr("common.edit")
        )
        edit.setData("edit")
        duplicate = menu.addAction(
            icons.icon("copy", ICON_TEXT), tr("common.duplicate")
        )
        duplicate.setData("duplicate")
        menu.addSeparator()
        delete = menu.addAction(icons.icon("trash", ICON_DANGER), tr("common.delete"))
        delete.setData("delete")
        edit.triggered.connect(
            lambda _checked=False, pid=profile.id: self._on_edit_profile(pid)
        )
        duplicate.triggered.connect(
            lambda _checked=False, pid=profile.id: (
                self._on_profile_duplicate(pid)
            )
        )
        delete.triggered.connect(
            lambda _checked=False, pid=profile.id: self._on_profile_delete(pid)
        )
        return menu

    def _on_profile_duplicate(self, profile_id: str) -> Profile | None:
        profile = self.controller.duplicate_profile(profile_id)
        if profile is None:
            self._log(tr("app.log.error.profile_duplicate"))
            return None
        self._sync_profiles()
        self._log(tr("app.log.profile_duplicated", name=profile.name))
        return profile

    def _on_profile_delete(self, profile_id: str) -> bool:
        profile = self._find_profile(profile_id)
        if profile is None:
            self._sync_profiles()
            return False
        answer = QMessageBox.question(
            self,
            tr("app.dialog.profile_delete_title"),
            tr("app.dialog.profile_delete_question", name=profile.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        if not self.controller.delete_profile(profile_id):
            self._log(tr("app.log.error.profile_delete"))
            return False
        self._sync_profiles()
        self._log(tr("app.log.profile_deleted", name=profile.name))
        return True

    def _prefill_from_cache(self) -> bool:
        """Показать приложения из кэша до первого кадра (если доступно)."""

        prefill = getattr(self.controller, "prefill_from_cache", None)
        if not callable(prefill):
            return False
        try:
            loaded = bool(prefill())
        except Exception:
            LOG.exception(tr("app.log.error.prefill"))
            return False
        if loaded:
            self._fit_source_signature = tuple(
                app.id for app in self.controller.apps
            )
            self._apply_filter(fit_columns=True)
            self._start_icon_preload()
        return loaded

    def _apply_filter(
        self,
        *,
        take_snapshot: bool = False,
        sync_chips: bool = True,
        sort: bool = True,
        fit_columns: bool = False,
    ) -> None:
        """Перестроить плоский список по фильтру и поиску, обновить сводку.

        ``sort=False`` сохраняет текущий порядок строк: выбор и статусы не
        перекомпоновывают список, сортировка срабатывает только по клику
        на заголовок.
        """

        started = perf.now()
        if take_snapshot:
            self._refresh_running()
        current = self._current_app()
        scroll = self.table.verticalScrollBar().value()
        horizontal = self.table.horizontalScrollBar().value()
        query = self.search_edit.text()
        if hasattr(self, "_search_timer"):
            self._search_timer.stop()
        self._applied_search_text = query

        apps = self.controller.visible_apps(
            query,
            self._active_filter,
            self.model.running_ids,
        )
        self._fit_source_signature = tuple(
            str(app.id) for app in self.controller.apps
        )
        if sort:
            apps = self.controller.sort_apps(
                apps,
                key=self._sort["key"],
                descending=self._sort["descending"],
                running_ids=self.model.running_ids,
            )
            self._sort_stale = False
            self._applied_sort = dict(self._sort)
            timer = getattr(self, "_sort_apply_timer", None)
            if timer is not None and timer.isActive():
                timer.stop()
        else:
            order = {
                app.id: position
                for position, app in enumerate(self.model.apps)
            }
            apps = sorted(
                apps, key=lambda app: order.get(app.id, float("inf"))
            )
        previous = self.model.apps
        was_empty = not previous
        same_rows = apps == previous
        self.visible_ids = [app.id for app in apps]
        if not same_rows:
            self.model.set_apps(apps)
            self.table.schedule_icon_prewarm()
            self._restore_current_and_scroll(current, scroll, horizontal)
            if fit_columns or (
                was_empty and apps and self._columns_fit_pending
            ):
                self._columns_fit_pending = False
                self._fit_columns_if_needed()
        self._update_empty_state()
        if sync_chips:
            self._sync_filter_chips()
        self._update_counts()
        self._update_summary()
        perf.measure("filter", started, detail=f"{len(apps)} visible")

    def _restore_current_and_scroll(
        self,
        current: AppInfo | None,
        scroll: int,
        horizontal: int | None = None,
    ) -> None:
        """Вернуть текущую строку по id и позиции прокрутки после сортировки."""

        if horizontal is None:
            horizontal = self.table.horizontalScrollBar().value()
        if current is not None:
            row = self.model.app_row(current.id)
            if row is not None:
                self.table.setCurrentIndex(
                    self.model.index(row, COLUMN_NAME)
                )
            else:
                self.table.setCurrentIndex(QModelIndex())
        self.table.verticalScrollBar().setValue(scroll)
        if self.table.horizontalScrollBar().value() != horizontal:
            self.table.horizontalScrollBar().setValue(horizontal)

    def _update_empty_state(self) -> None:
        """Заглушка, когда таблица пуста, поиск или фильтр ничего не нашли."""

        if self.model.rowCount() > 0:
            if self._empty_text_current != "":
                self._empty_text_current = ""
                self.table.set_empty_text("")
            return
        query = self.search_edit.text().strip()
        if query:
            text = tr("app.empty.search_not_found", query=query)
        elif self.controller.apps:
            text = tr("app.empty.filter_empty")
        elif self.controller.busy:
            text = tr("app.empty.loading")
        else:
            text = tr("app.empty.list_empty")
        if text != self._empty_text_current:
            self._empty_text_current = text
            self.table.set_empty_text(text)

    def _sync_view_selection(self) -> None:
        """Перерисовать строки после изменения выбора.

        Выделение рисует delegate по ``SELECTED_ROLE``, поэтому достаточно
        перерисовать viewport. Собственный selection model Qt в таблице
        отключён (``NoSelection``): при быстрых кликах он сбивался и
        подсвечивал не те строки.
        """

        self.table.viewport().update()

    def _column_keys(self) -> tuple[tuple[int, str], ...]:
        return (
            (COLUMN_CHECK, "check"),
            (COLUMN_STATUS, "status"),
            (COLUMN_NAME, "name"),
            (COLUMN_PATH, "path"),
        )

    def apply_saved_column_widths(self) -> None:
        """Применить запомненные пользователем ширины или подогнать колонки."""

        settings = self.controller.ui_settings()
        widths = settings.get("column_widths")
        custom = bool(settings.get("column_widths_custom")) and isinstance(
            widths, dict
        )
        self._column_widths_custom = custom
        if custom and "check" in widths:
            self._applying_column_widths = True
            try:
                for column, key in self._column_keys():
                    value = widths.get(key, COLUMN_WIDTH_DEFAULTS[key])
                    if not isinstance(value, int) or isinstance(value, bool):
                        value = COLUMN_WIDTH_DEFAULTS[key]
                    self.table.setColumnWidth(
                        column, max(int(value), MIN_COLUMN_WIDTH)
                    )
            finally:
                self._applying_column_widths = False
            return
        # Пока пользователь не двигал границы, колонки подгоняются под самую
        # длинную строку (заголовок) каждой колонки.
        self._fit_columns_if_needed()

    def _fit_columns_if_needed(self) -> None:
        """Подогнать колонки по содержимому, если пользователь их не двигал."""

        if self._column_widths_custom:
            return
        self._applying_column_widths = True
        try:
            fit_columns_to_contents(self.table)
        finally:
            self._applying_column_widths = False

    def _on_header_handle_double_clicked(self, column: int) -> None:
        """Двойной клик по границе заголовка — колонка по самой длинной строке."""

        if self._applying_column_widths or column == COLUMN_FILLER:
            return
        self._applying_column_widths = True
        try:
            fit_column_to_contents(self.table, column)
        finally:
            self._applying_column_widths = False
        self._column_save_timer.start()

    def _on_section_resized(
        self, section: int, _old_size: int, _new_size: int
    ) -> None:
        """Запомнить ширину, которую пользователь выставил перетаскиванием."""

        if self._applying_column_widths or section == COLUMN_FILLER:
            return
        if _new_size < MIN_COLUMN_WIDTH:
            self._applying_column_widths = True
            try:
                self.table.setColumnWidth(section, MIN_COLUMN_WIDTH)
            finally:
                self._applying_column_widths = False
        self._column_save_timer.start()

    def _save_column_widths(self) -> None:
        settings = self.controller.ui_settings()
        current = settings.get("column_widths")
        custom = bool(settings.get("column_widths_custom"))
        stored = current if isinstance(current, dict) else {}
        widths: dict[str, int] = {}
        for column, key in self._column_keys():
            if self.table.isColumnHidden(column):
                value = stored.get(key, COLUMN_WIDTH_DEFAULTS[key])
            else:
                value = self.table.columnWidth(column)
            if not isinstance(value, int) or isinstance(value, bool):
                value = COLUMN_WIDTH_DEFAULTS[key]
            widths[key] = max(int(value), MIN_COLUMN_WIDTH)
        if widths == current and custom:
            return
        if not self.controller.set_ui_setting("column_widths", widths):
            self._log(tr("app.log.error.column_widths"))
            return
        self._column_widths_custom = True
        if not custom:
            self.controller.set_ui_setting("column_widths_custom", True)

    def _schedule_counts_update(self) -> None:
        """Пересчитать счётчики/кнопки один раз на серию быстрых изменений."""

        timer = getattr(self, "_counts_timer", None)
        if timer is None:
            self._update_counts()
            return
        timer.start()

    def _flush_counts_update(self) -> None:
        timer = getattr(self, "_counts_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        self._update_counts()

    def _update_counts(self) -> None:
        """Счётчик выбранных, выбранные вне фильтра и «Снять выбор»."""

        busy = self.controller.busy
        selected = self.controller.selected_count()
        inside = self.controller.selected_count(self.visible_ids)
        outside = max(selected - inside, 0)
        stop_count = self._stop_target_count()
        signature = (selected, outside, busy, stop_count)
        self._set_selection_summary(
            tr("app.selection.caption"), selected, outside=outside
        )
        self._update_start_button(busy)
        self._update_stop_button(busy)
        if signature != self._counts_signature:
            self._counts_signature = signature
            clear_state = (busy, selected)
            if clear_state != self._clear_button_state:
                self._clear_button_state = clear_state
                self.clear_selection_button.setEnabled(
                    not busy and selected > 0
                )
                self.clear_selection_button.setToolTip(
                    tr("common.clear_selection.tooltip", count=selected)
                    if selected
                    else tr("common.clear_selection")
                )
        self._schedule_plan_update()

    def _update_summary(self) -> None:
        """Сводка нижней панели: найдено, запущено и возраст обновления."""

        found_text = tr("app.bottom.found", count=self.model.rowCount())
        running_text = tr(
            "app.bottom.running", count=len(self.model.running_ids)
        )
        state = (found_text, running_text)
        if state != self._summary_labels_state:
            self._summary_labels_state = state
            if self.found_label.text() != found_text:
                self.found_label.setText(found_text)
            if self.running_label.text() != running_text:
                self.running_label.setText(running_text)
        self._update_refresh_tooltip()

    def _set_selection_summary(
        self, caption: str, count: int | None, *, outside: int = 0
    ) -> None:
        """Подпись и число выбранных; выбранные вне фильтра — в скобках.

        Во время операции числа нет, как и раньше.
        """

        state = (caption, count, outside)
        if state == self._selection_summary_signature:
            return
        self._selection_summary_signature = state
        caption_text = caption
        if count is None:
            text = ""
            tooltip = ""
        elif outside > 0:
            text = tr(
                "app.selection.outside", count=count, outside=outside
            )
            tooltip = tr(
                "app.selection.outside_tooltip",
                count=count,
                outside=outside,
            )
        else:
            text = str(count)
            tooltip = tr("app.selection.count_tooltip", count=count)
        if self.selected_caption.text() != caption_text:
            self.selected_caption.setText(caption_text)
        if self.selected_count.text() != text:
            self.selected_count.setText(text)
        if self.selected_count.toolTip() != tooltip:
            self.selected_count.setToolTip(tooltip)
        self.selected_count.setVisible(count is not None)

    # ------------------------------------------------------------ живой план

    def _is_summary_visible(self) -> bool:
        """Открыта ли вкладка «Сводка» в видимом pop-up."""

        host = getattr(self, "popup_host", None)
        return (
            self._details_open
            and self._details_tab == "summary"
            and host is not None
            and host.isVisible()
        )

    def _schedule_plan_update(self) -> None:
        """Пересчитать план после серии кликов, но не чаще раза в ~275 мс.

        При скрытой сводке только помечаем план устаревшим: ``plan_preview``,
        элементы и иконки не строятся, пока вкладку не откроют.
        """

        timer = getattr(self, "plan_timer", None)
        if timer is None or self.controller.busy:
            return
        if not self._is_summary_visible():
            self._plan_dirty = True
            if timer.isActive():
                timer.stop()
            return
        timer.start()

    def _update_plan_panel(self) -> None:
        """Показать сводку СТАРТ/СТОП; при busy состояние заморожено."""

        if self.controller.busy:
            return
        if not self._is_summary_visible():
            self._plan_dirty = True
            self._stop_plan_icons()
            return
        running = (
            self._last_snapshot
            if self._last_snapshot is not None
            else ProcessSnapshot()
        )
        try:
            preview = self.controller.plan_preview(running)
        except Exception:
            LOG.exception(tr("app.log.error.live_plan"))
            return
        if preview is None:
            return

        empty_selection = preview.start.empty_selection
        open_apps = [] if empty_selection else preview.start.to_launch
        close_apps = [] if empty_selection else preview.stop.to_close
        security_enabled = bool(
            self.controller.security_settings().get(
                "allow_close_system_protected", False
            )
        )
        signature = (
            empty_selection,
            security_enabled,
            tuple((app.id, app.name) for app in open_apps),
            tuple((app.id, app.name) for app in close_apps),
        )
        if signature == self._plan_signature:
            self._plan_dirty = False
            self._start_plan_icons()
            return
        self._plan_dirty = False
        self._plan_signature = signature
        self._show_summary_plan(
            open_apps, close_apps, empty_selection=empty_selection
        )

    def _plan_icon_for(self, target: str) -> QIcon:
        """Горячий путь иконки сводки: LRU или fallback, без обращения к диску."""

        key = (target or "").strip()
        if key:
            cached = self._plan_icon_cache.get(key)
            if cached is not None:
                return cached
            pixmap = self._icon_cache.lookup(key)
            if pixmap is not None:
                if len(self._plan_icon_cache) >= 1024:
                    self._plan_icon_cache.clear()
                icon = QIcon(pixmap)
                self._plan_icon_cache[key] = icon
                return icon
        return self._plan_fallback_icon

    def _show_summary_plan(
        self,
        open_apps: Iterable[AppInfo],
        close_apps: Iterable[AppInfo],
        *,
        empty_selection: bool = False,
    ) -> None:
        """Нарисовать план в «Сводке» (живой выбор или сценарий профиля)."""

        open_list = [] if empty_selection else list(open_apps)
        close_list = [] if empty_selection else list(close_apps)

        def entries(apps: list[AppInfo]) -> list[tuple[str, str]]:
            return [
                (app.name, (app.icon_path or app.target).strip())
                for app in apps
            ]

        security_enabled = bool(
            self.controller.security_settings().get(
                "allow_close_system_protected", False
            )
        )
        self.summary_box.set_notice(
            SECURITY_SUMMARY_NOTICE if security_enabled else ""
        )
        open_entries = entries(open_list)
        close_entries = entries(close_list)
        self.summary_box.set_plan(
            open_entries,
            close_entries,
            empty_selection=empty_selection,
            icon_for=self._plan_icon_for,
        )
        jobs: list[tuple[Any, int, str]] = []
        if not empty_selection:
            for column, items in (
                (self.summary_box.open_column, open_entries),
                (self.summary_box.close_column, close_entries),
            ):
                for row, (_name, target) in enumerate(items):
                    jobs.append((column, row, target))
        self._plan_icon_jobs = jobs
        self._plan_icon_index = 0
        if self._is_summary_visible():
            self._start_plan_icons()
        else:
            self._stop_plan_icons()

    def _start_plan_icons(self) -> None:
        timer = getattr(self, "_plan_icon_timer", None)
        if timer is None or not self._is_summary_visible():
            return
        if self._plan_icon_index >= len(self._plan_icon_jobs):
            return
        if not timer.isActive():
            timer.start()

    def _stop_plan_icons(self) -> None:
        timer = getattr(self, "_plan_icon_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()

    def _prewarm_plan_icons_step(self) -> None:
        """Догрузить 1–3 иконки строк сводки за тик, не блокируя кадр."""

        if not self._is_summary_visible():
            self._stop_plan_icons()
            return
        started = time.perf_counter()
        loaded = 0
        jobs = self._plan_icon_jobs
        while self._plan_icon_index < len(jobs):
            column, row, target = jobs[self._plan_icon_index]
            self._plan_icon_index += 1
            if column.target_at(row) != target:
                continue
            pixmap = self._icon_cache.lookup(target)
            if pixmap is None:
                pixmap = self._icon_cache.pixmap(target)
                loaded += 1
            column.set_item_icon(row, QIcon(pixmap))
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if (
                loaded >= ICON_PREWARM_MAX_BATCH
                or elapsed_ms >= ICON_PREWARM_BUDGET_MS
            ):
                break
        if self._plan_icon_index >= len(jobs):
            self._stop_plan_icons()

    # ------------------------------------------------- кнопки СТАРТ и СТОП

    def _update_start_button(self, busy: bool | None = None) -> None:
        """СТАРТ активен только при отмеченных приложениях."""

        if busy is None:
            busy = self.controller.busy
        count = self.controller.selected_count()
        state = (busy, count)
        if state == self._start_button_state:
            return
        self._start_button_state = state
        self.start_button.setEnabled(not busy and count > 0)
        if not count:
            self.start_button.setToolTip(
                tr("app.start.tooltip.none")
            )
            return
        self.start_button.setToolTip(
            trn("app.start.tooltip", count)
        )

    def _stop_target_count(self) -> int:
        selected = self.controller.selected_ids
        running = self.model.running_ids
        if not selected or not running:
            return 0
        candidates = running.intersection(selected)
        if not candidates:
            return 0
        return sum(
            1
            for app in self.controller.apps
            if app.id in candidates and not app.is_protected
        )

    def _stop_targets(self) -> list[AppInfo]:
        """Выбранные запущенные незащищённые приложения: цели СТОП."""

        selected = set(self.controller.selected_ids)
        running = self.model.running_ids
        return [
            app
            for app in self.controller.apps
            if app.id in selected
            and app.id in running
            and not app.is_protected
        ]

    def _update_stop_button(self, busy: bool | None = None) -> None:
        """СТОП активен только при выбранных запущенных незащищённых."""

        if busy is None:
            busy = self.controller.busy
        count = self._stop_target_count()
        state = (busy, count)
        if state == self._stop_button_state:
            return
        self._stop_button_state = state
        self.stop_button.setEnabled(not busy and count > 0)
        if not count:
            self.stop_button.setToolTip(
                tr("app.stop.tooltip.none")
            )
            return
        self.stop_button.setToolTip(
            trn("app.stop.tooltip", count)
        )

    # ------------------------------------------------- массовые действия

    def _on_mass_action(self, key: str, app_ids: list[str]) -> None:
        """Пункт ПКМ-меню для нескольких отмеченных приложений."""

        if self.controller.busy:
            return
        ids = set(app_ids)
        apps = [app for app in self.controller.apps if app.id in ids]
        if not apps:
            return

        if key == "launch":
            self._on_start()
            return
        if key == "close":
            self._on_stop()
            return
        if key == "clear_selection":
            if not self.controller.clear_all(app_ids, save=False):
                self._log(tr("app.log.error.clear_selection"))
                return
            self._mark_selection_changed()
            self._refresh_selection_views(app_ids)
            return

        targets = apps
        if key == "locked":
            # Системная защита не снимается; пользовательский замок
            # снимается массово, как и ставится.
            targets = [app for app in apps if not app.protected]
        if not targets:
            self._log(tr("app.log.error.system_protected"))
            return

        # «Все уже включено» — выключаем; иначе включаем всем: частичное
        # состояние добирается до полного, а не сбрасывается.
        value = status_aggregate(apps, key) != "all"
        snapshot = self.controller.set_apps_status(
            [app.id for app in targets], key, value
        )
        if snapshot is None:
            self._log(tr("app.log.error.status_mass"))
            return
        if not snapshot.changed:
            self._log(tr("app.log.statuses_no_change"))
            return

        label = next(
            (
                item[2] if value else item[1]
                for item in MASS_STATUS_ACTIONS
                if item[0] == key
            ),
            key,
        )
        count = len(snapshot.app_ids)
        self._log(
            trn("app.mass.log", count, label=label)
        )
        self._push_history(snapshot)
        self._mark_state_changed(("status",))
        self._apply_filter(sort=False)

    def _on_clear_selection(self) -> None:
        """«Снять выбор» и Esc: убрать все галочки."""

        if self.controller.busy:
            return
        ids = sorted(self.controller.selected_ids)
        if not ids:
            return
        if not self.controller.clear_all(ids, save=False):
            self._log(tr("app.log.error.clear_selection"))
            return
        self._mark_selection_changed()
        self._refresh_selection_views(ids)

    def _push_history(self, snapshot: StatusSnapshot) -> None:
        """Запомнить изменение для кнопок «Назад»/«Вперёд»."""

        if not snapshot.changed:
            return
        self._undo_stack.append(snapshot)
        del self._undo_stack[:-HISTORY_LIMIT]
        self._redo_stack.clear()
        self._update_history_buttons()

    def _update_history_buttons(self) -> None:
        busy = self.controller.busy
        state = (busy, bool(self._undo_stack), bool(self._redo_stack))
        if state == self._history_buttons_state:
            return
        self._history_buttons_state = state
        self.history_back.setEnabled(not busy and bool(self._undo_stack))
        self.history_forward.setEnabled(
            not busy and bool(self._redo_stack)
        )

    def _on_history_back(self) -> None:
        """Откатить последнее изменение статусов и галочек."""

        if self.controller.busy or not self._undo_stack:
            return
        snapshot = self._undo_stack.pop()
        current = self.controller.restore_apps_state(snapshot)
        if current is None:
            self._log(tr("app.log.error.undo"))
        else:
            self._redo_stack.append(current)
            self._log(tr("app.log.undo_done"))
        self._update_history_buttons()
        self._mark_state_changed()
        self._apply_filter(sort=False)

    def _on_history_forward(self) -> None:
        """Повторить откатанное изменение."""

        if self.controller.busy or not self._redo_stack:
            return
        snapshot = self._redo_stack.pop()
        current = self.controller.restore_apps_state(snapshot)
        if current is None:
            self._log(tr("app.log.error.redo"))
        else:
            self._undo_stack.append(current)
            self._log(tr("app.log.redo_done"))
        self._update_history_buttons()
        self._mark_state_changed()
        self._apply_filter(sort=False)

    def _update_refresh_tooltip(self) -> None:
        """Возраст списка — в сводке нижней панели и подсказке обновления."""

        moment = getattr(self.controller, "last_refresh_at", None)
        age = refresh_age_value(moment)
        tooltip = refresh_tooltip(moment)
        state = (age, tooltip)
        if state == self._refresh_tooltip_state:
            return
        self._refresh_tooltip_state = state
        updated_text = tr("app.bottom.updated", age=age)
        if self.updated_label.text() != updated_text:
            self.updated_label.setText(updated_text)
        if self.updated_label.toolTip() != tooltip:
            self.updated_label.setToolTip(tooltip)
        button_tooltip = tr(
            "app.bottom.refresh.tooltip",
            age=age,
            updated_at=tooltip,
        )
        if self.refresh_button.toolTip() != button_tooltip:
            self.refresh_button.setToolTip(button_tooltip)

    def _invalidate_rows(self, rows: Iterable[int]) -> None:
        """Перерисовать только прямоугольники указанных строк."""

        viewport = self.table.viewport()
        count = self.model.rowCount()
        ordered = sorted({row for row in rows if 0 <= row < count})
        if not ordered:
            return
        ranges: list[tuple[int, int]] = []
        start = previous = ordered[0]
        for row in ordered[1:]:
            if row == previous + 1:
                previous = row
                continue
            ranges.append((start, previous))
            start = previous = row
        ranges.append((start, previous))
        width = viewport.width()
        view_rect = viewport.rect()
        for start, end in ranges:
            top = self.table.rowViewportPosition(start)
            bottom = self.table.rowViewportPosition(end) + self.table.rowHeight(end)
            rect = QRect(0, top, width, bottom - top).intersected(view_rect)
            if not rect.isEmpty():
                viewport.update(rect)

    def _on_model_data_changed(
        self, top: object = None, bottom: object = None, roles: object = None
    ) -> None:
        role_list = list(roles) if roles else []
        if role_list and Qt.ItemDataRole.CheckStateRole not in role_list:
            return
        if (
            top is not None
            and bottom is not None
            and hasattr(top, "row")
            and hasattr(bottom, "row")
        ):
            # Соседние строки тоже перерисовываем: у полосы выделения
            # меняются скруглённые концы на границе группы.
            count = self.model.rowCount()
            start = max(0, top.row() - 1)
            end = min(count - 1, bottom.row() + 1)
            self._invalidate_rows(range(start, end + 1))
        self._mark_state_changed(("check",))
        if not self.table.drag_active:
            self._schedule_counts_update()

    def _on_model_reset(self) -> None:
        self.table.app_delegate.set_hover(-1, None)

    def _on_search(self, text: str) -> None:
        # Счётчики чипов от строки поиска не зависят; фильтруем после
        # короткой паузы, чтобы не перестраивать таблицу на каждую букву.
        if text == self._applied_search_text:
            if self._search_timer.isActive():
                self._search_timer.stop()
            return
        self._search_timer.start()

    def _apply_search(self) -> None:
        if self.search_edit.text() == self._applied_search_text:
            return
        self._apply_filter(sync_chips=False)

    def _flush_search(self) -> None:
        if self._search_timer.isActive():
            self._search_timer.stop()
        if self.search_edit.text() != self._applied_search_text:
            self._apply_filter(sync_chips=False)

    # ------------------------------------------------------- выбор строки

    def _on_row_toggled(self, app_id: str) -> None:
        """Клик по строке: переключить выбор без перезагрузки списка."""

        if self.controller.busy:
            return
        if not self.controller.toggle(app_id, save=False):
            self._log(tr("app.log.error.toggle_choice"))
            return
        self._mark_selection_changed()
        self._refresh_selection_views([app_id])

    def _mark_selection_changed(self) -> None:
        """Запомнить выбор в памяти и отложить запись settings.json."""

        self._selection_dirty = True
        self._selection_save_timer.start()

    def _flush_selection_save(self) -> None:
        if self._selection_save_timer.isActive():
            self._selection_save_timer.stop()
        self._save_selection()

    def _refresh_selection_views(
        self, app_ids: Iterable[str] | None = None
    ) -> None:
        """Перерисовать галочки изменившихся строк после смены выбора.

        Строки не пересортировываются: сортировка по «Выбору» применится
        при следующем клике по заголовку (сначала в первичном порядке).
        Счётчики коалесцируются на следующий тик.
        """

        ids = list(app_ids) if app_ids is not None else self.visible_ids
        self._mark_state_changed(("check",))
        self.model.refresh_checks(ids)
        if not self.table.drag_active:
            self._schedule_counts_update()

    def _on_rows_dragged(self, app_ids: list[str], target: bool) -> None:
        """Протяжка: выставить одинаковое состояние пачке строк за раз."""

        if self.controller.busy or not app_ids:
            return
        if target:
            changed = self.controller.select_all(app_ids, save=False)
        else:
            changed = self.controller.clear_all(app_ids, save=False)
        if not changed:
            return
        self._mark_selection_changed()
        self._refresh_selection_views(app_ids)

    def _on_drag_finished(self, moved: bool) -> None:
        """Отпустили ЛКМ: протяжка сохраняется сразу, клик — по debounce."""

        if moved:
            self._flush_selection_save()
            self._flush_counts_update()
        else:
            self._schedule_counts_update()

    def _save_selection(self) -> None:
        """Записать накопленный выбор одним сохранением."""

        if not self._selection_dirty:
            return
        self._selection_dirty = False
        schedule = getattr(self.controller, "schedule_settings_save", None)
        if callable(schedule):
            saved = schedule()
        else:
            saved = self.controller.save_settings()
        if not saved:
            self._log(tr("app.log.error.selection_save"))

    def _on_rows_range_toggled(self, app_ids: list[str], target: bool) -> None:
        """Shift+клик: выставить одинаковое состояние диапазону строк."""

        if self.controller.busy or not app_ids:
            return
        if target:
            changed = self.controller.select_all(app_ids, save=False)
        else:
            changed = self.controller.clear_all(app_ids, save=False)
        if not changed:
            self._log(tr("app.log.error.select_all"))
            return
        self._mark_selection_changed()
        self._refresh_selection_views(app_ids)

    def _set_app_status(self, app_id: str, key: str, value: bool) -> None:
        snapshot = self.controller.set_apps_status([app_id], key, value)
        if snapshot is None:
            self._log(tr("app.log.error.app_status"))
            return
        self._push_history(snapshot)
        self._mark_state_changed(("status",))
        self._apply_filter(sort=False)

    def _reset_app_name(self, app: AppInfo) -> None:
        """Сбросить пользовательское имя из зеркального действия меню."""

        if self.controller.busy or app.id in self.model.busy_ids:
            return
        if not app.custom_name:
            return
        if not self.model.reset_custom_name(app.id):
            self._log(
                tr("app.log.error.reset_name", name=app.name)
            )

    def _start_rename(self, app: AppInfo) -> None:
        """Начать переименование прямо в ячейке «Приложение».

        Enter или уход из ячейки сохраняют введённое; пустое поле вернёт
        исходное название. Отдельного окна больше нет.
        """

        if self.controller.busy or app.id in self.model.busy_ids:
            return
        row = self.model.app_row(app.id)
        if row is None:
            return
        index = self.model.index(row, COLUMN_NAME)
        self.table.setCurrentIndex(index)
        self.table.scrollTo(index)
        self.table.edit(index)

    def _on_rename_finished(
        self, _app_id: str, old_name: str, new_name: str, reset: bool
    ) -> None:
        if reset:
            self._log(tr("app.log.name_reset", name=new_name))
        else:
            self._log(
                tr("app.log.renamed", old=old_name, new=new_name)
            )

    # ------------------------------------------------- быстрые действия

    def _row_menu(self, app: AppInfo) -> QMenu:
        """Меню «•••»: действия только этой строки."""

        return self._build_menu([app])

    def _menu_targets(self, app: AppInfo, source: str) -> list[AppInfo]:
        """К кому применить ПКМ-меню: к строке или ко всем отмеченным.

        «•••» всегда работает с одной строкой. ПКМ по отмеченной строке
        работает со всеми отмеченными: это прежнее массовое действие,
        только без кнопок в шапке.
        """

        if source != "row":
            return [app]
        selected = set(self.controller.selected_ids)
        if app.id not in selected:
            return [app]
        targets = [item for item in self.controller.apps if item.id in selected]
        return targets or [app]

    def _add_menu_header(self, menu: QMenu, text: str) -> QWidgetAction:
        """Подпись-заголовок меню без линии-разделителя сверху."""

        label = QLabel(text, menu)
        label.setObjectName("menuHeader")
        label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        header = QWidgetAction(menu)
        header.setDefaultWidget(label)
        header.setEnabled(False)
        menu.addAction(header)
        menu.addSeparator()
        return header

    def _build_menu(self, targets: list[AppInfo]) -> QMenu:
        """Собрать меню: заголовок с адресатом и действия."""

        menu = style_popup_menu(QMenu(self.table))
        single = len(targets) == 1
        if single:
            app = targets[0]
            header = app.name
            actions = app_row_actions(app, app.id in self.model.running_ids)
        else:
            header = tr(
                "app.menu.selected_header", count=len(targets)
            )
            actions = mass_row_actions(targets, self.model.running_ids)
        self._add_menu_header(menu, header)

        app_ids = [app.id for app in targets]
        added = 0
        previous_group: str | None = None
        for action in actions:
            group = _menu_action_group(action.key)
            if previous_group is not None and group != previous_group:
                menu.addSeparator()
            color = action.color or (
                ICON_DANGER if action.destructive else ICON_TEXT
            )
            entry = menu.addAction(
                icons.icon(action.icon, color),
                action.label or action.tooltip,
            )
            entry.setData(action.key)
            entry.setEnabled(action.enabled)

            def trigger(
                _checked: bool = False,
                key: str = action.key,
                ids: list[str] = app_ids,
                one: bool = single,
            ) -> None:
                if one:
                    self._on_row_action(key, ids[0])
                else:
                    self._on_mass_action(key, ids)

            entry.triggered.connect(trigger)
            added += 1
            previous_group = group
        return menu

    def _on_row_menu(
        self, app_id: str, global_pos: QPoint, source: str = "row"
    ) -> None:
        app = next(
            (item for item in self.model.apps if item.id == app_id), None
        )
        if (
            app is None
            or self.controller.busy
            or app.id in self.model.busy_ids
        ):
            return
        menu = self._build_menu(self._menu_targets(app, source))
        try:
            menu.exec(global_pos)
        finally:
            menu.deleteLater()

    def _on_row_action(self, action: str, app_id: str) -> None:
        app = next(
            (item for item in self.model.apps if item.id == app_id), None
        )
        if app is None or self.controller.busy:
            return

        if action == "favorite":
            self._set_app_status(app.id, "favorite", not app.favorite)
        elif action == "hidden":
            self._set_app_status(app.id, "hidden", not app.hidden)
        elif action == "locked":
            if app.protected:
                self._log(
                    tr("app.log.error.protected_unlock", name=app.name)
                )
                return
            self._set_app_status(app.id, "locked", not app.locked)
        elif action == "run_as_admin":
            self._set_app_status(
                app.id, "run_as_admin", not app.run_as_admin
            )
        elif action == "launch":
            self._launch_app(app)
        elif action == "close":
            self._close_app(app)
        elif action == "rename":
            if app.custom_name:
                self._reset_app_name(app)
            else:
                self._start_rename(app)
        elif action == "remove":
            self._remove_app(app)
        elif action == "open_location":
            self._open_location(app)

    def _open_location(self, app: AppInfo) -> None:
        """Открыть папку с exe приложения в проводнике."""

        target = Path(app.target)
        folder = target.parent
        if not folder.is_dir():
            self._log(
                tr(
                    "app.log.error.location_missing",
                    name=app.name,
                    folder=str(folder),
                )
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._log(tr("app.log.error.location_open", name=app.name))

    def _launch_app(self, app: AppInfo) -> None:
        if not self.controller.launch_one(app.id):
            self._log(tr("app.log.error.launch_running", name=app.name))

    def _close_app(self, app: AppInfo) -> None:
        if app.is_protected:
            self._log(tr("app.log.error.close_protected", name=app.name))
            return
        if not self.controller.close_one(app.id):
            self._log(tr("app.log.error.close_running", name=app.name))

    def _remove_app(self, app: AppInfo) -> None:
        if self.controller.busy:
            return
        if app.source != "manual" or app.is_protected:
            return

        answer = QMessageBox.question(
            self,
            tr("app.dialog.remove_title"),
            tr("app.dialog.remove_question", name=app.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not self.controller.remove_manual_app(app.id):
            self._log(tr("app.log.error.remove_failed", name=app.name))

    # --------------------------------------------------------------- действия

    def _on_add_menu(self) -> None:
        """Открыть меню добавления без штатного шеврона у кнопки."""

        if self.controller.busy:
            return
        self.add_menu.popup(
            self.add_button.mapToGlobal(
                QPoint(0, self.add_button.height())
            )
        )

    def _on_add_app(self) -> None:
        if self.controller.busy:
            return

        target, _selected_filter = QFileDialog.getOpenFileName(
            self,
            tr("app.add.tooltip"),
            "",
            tr("app.dialog.add_file_filter"),
        )
        if not target:
            return

        existing = self.controller.find_by_target(target)
        if existing is not None:
            self._show_info(
                tr("app.dialog.add_exists", name=existing.name), "info"
            )
            return

        title = display_name(target)
        try:
            self.controller.add_manual_app(title, target)
        except ManualAppError as error:
            self._show_info(str(error), "error")
            return

        self._log(tr("app.dialog.added", name=title))

    def _on_add_running(self) -> None:
        if self.controller.busy:
            return

        def add(applications: list[RunningApplication]) -> list[str]:
            added, errors = self.controller.add_running_apps(applications)
            if added:
                self._log(
                    tr("app.dialog.running_added", names=", ".join(added))
                )
            return errors

        settings = self.controller.ui_settings()
        dialog = RunningAppsDialog(
            self,
            self.controller.running_applications,
            self.controller.is_listed,
            add,
            icon_cache=self._icon_cache,
            column_widths=self._small_column_widths(),
            on_column_widths=self._save_small_column_widths,
            show_path=bool(settings.get("show_path", True)),
            show_checkboxes=bool(settings.get("show_checkboxes", True)),
            load_in_background=True,
        )
        apply_dialog_size(
            dialog, self._ui_dialog_sizes(), DIALOG_RUNNING_APPS
        )
        dialog.exec()
        self._remember_dialog_size(dialog, DIALOG_RUNNING_APPS)

    def _on_refresh(self) -> None:
        if self.controller.load_apps(force=True):
            self.refresh_button.setToolTip(tr("app.bottom.refresh.tooltip_busy"))

    def _on_start(self) -> None:
        if self.controller.busy:
            return
        self._flush_selection_save()
        self._flush_pending_sort()
        if not self.controller.apps:
            self._show_info(tr("app.dialog.start_empty"), "info")
            return

        if not self.controller.selected_ids:
            self._show_info(
                tr("app.dialog.start_nothing_selected"), "info"
            )
            return

        if self.controller.run():
            self._set_selection_summary(tr("app.selection.starting"), None)

    def _on_stop(self) -> None:
        """СТОП: закрыть только выбранные запущенные приложения."""

        if self.controller.busy:
            return
        self._flush_selection_save()
        self._flush_pending_sort()
        if not self._stop_targets():
            return
        if self.controller.stop():
            self._set_selection_summary(tr("app.selection.closing"), None)

    def _on_result(self, result: OperationResult) -> None:
        if result.launched:
            self._log(
                tr("app.result.launched", names=", ".join(result.launched))
            )
        if result.graceful_closed:
            self._log(
                tr("app.result.closed", names=", ".join(result.graceful_closed))
            )
        if result.forced_closed:
            self._log(
                tr(
                    "app.result.forced_closed",
                    names=", ".join(result.forced_closed),
                )
            )
        if result.awaiting_user:
            self._log(
                tr(
                    "app.result.awaiting",
                    names=", ".join(result.awaiting_user),
                )
            )
        if result.skipped:
            key = (
                "app.result.not_started"
                if result.close_only
                else "app.result.already_running"
            )
            self._log(tr(key, names=", ".join(result.skipped)))
        if result.protected_skipped:
            self._log(
                tr(
                    "app.result.protected_skipped",
                    names=", ".join(result.protected_skipped),
                )
            )
        for note in result.notes:
            self._log(note)
        if result.errors:
            for error in result.errors:
                self._log(tr("common.error_prefix", message=error))
            self._show_info("\n".join(result.errors), "error")
        if result.awaiting_user:
            self._show_info(
                tr(
                    "app.result.awaiting_text",
                    names="\n".join(result.awaiting_user),
                ),
                "warning",
            )
        if not any(
            (
                result.launched,
                result.graceful_closed,
                result.forced_closed,
                result.awaiting_user,
                result.skipped,
                result.protected_skipped,
                result.notes,
                result.errors,
            )
        ):
            self._log(tr("app.result.no_changes"))

        self._apply_filter(take_snapshot=True)

    def _show_info(
        self,
        message: str,
        severity: str = "info",
        timeout_ms: int | None = None,
    ) -> None:
        """Показать неблокирующее уведомление над таблицей."""

        self.info_bar.show_message(message, severity, timeout_ms)

    def _on_error(self, message: str) -> None:
        self._set_selection_summary(tr("common.error"), None)
        self._log(tr("common.error_prefix", message=message))
        self._show_info(message, "error")

    # -------------------------------------------------------------- настройки

    def _on_help(self) -> None:
        dialog = HelpDialog(self)
        apply_dialog_size(dialog, self._ui_dialog_sizes(), DIALOG_HELP)
        dialog.exec()
        self._remember_dialog_size(dialog, DIALOG_HELP)

    def _on_bug_report(self) -> None:
        lines = [
            f"[{timestamp}] {message}"
            for timestamp, message, _level in getattr(
                self, "_log_entries", []
            )
        ]
        dialog = ReportDialog(self, log_lines=lines)
        dialog.exec()

    def _on_settings(self) -> None:
        self._refresh_autostart_from_system()
        dialog = SettingsDialog(
            self.controller.ui_settings(),
            self,
            security=self.controller.security_settings(),
            scan_sources=self._scan_sources(),
            launcher=self._launcher_settings(),
        )
        dialog.setting_changed.connect(self._on_setting_changed)
        dialog.security_setting_changed.connect(
            self._on_security_setting_changed
        )
        dialog.launcher_setting_changed.connect(
            lambda key, value, d=dialog: self._on_launcher_setting_changed(
                key, value, d
            )
        )
        dialog.scan_source_changed.connect(
            lambda key, value, d=dialog: self._on_scan_source_changed(
                key, value, d
            )
        )
        dialog.language_changed.connect(self._on_language_changed)
        dialog.theme_changed.connect(self._on_theme_changed)
        dialog.accent_changed.connect(self._on_accent_changed)
        dialog.reset_ui_requested.connect(
            lambda: self._on_reset_ui_settings(dialog)
        )
        dialog.create_shortcut_requested.connect(
            lambda d=dialog: self._on_create_shortcut(d)
        )
        apply_dialog_size(
            dialog, self._ui_dialog_sizes(), DIALOG_SETTINGS
        )
        dialog.exec()
        self._remember_dialog_size(dialog, DIALOG_SETTINGS)

    def _ui_dialog_sizes(self) -> dict[str, Any]:
        sizes = self.controller.ui_settings().get("dialog_sizes")
        return dict(sizes) if isinstance(sizes, dict) else {}

    def _save_dialog_size(self, key: str, width: int, height: int) -> None:
        current = self._ui_dialog_sizes()
        sizes = dict(current)
        sizes[key] = (
            min(max(int(width), MIN_DIALOG_SIDE), MAX_DIALOG_SIDE),
            min(max(int(height), MIN_DIALOG_SIDE), MAX_DIALOG_SIDE),
        )
        if sizes == current:
            return
        if not self.controller.set_ui_setting("dialog_sizes", sizes):
            self._log(tr("app.log.error.dialog_size"))

    def _small_column_widths(self) -> dict[str, int]:
        widths = self.controller.ui_settings().get("small_column_widths")
        return dict(widths) if isinstance(widths, dict) else {}

    def _save_small_column_widths(self, widths: dict[str, int]) -> None:
        if not self.controller.set_ui_setting("small_column_widths", widths):
            self._log(tr("app.log.error.small_columns"))

    def _remember_dialog_size(self, dialog: QDialog, key: str) -> None:
        width, height = dialog_normal_size(dialog)
        self._save_dialog_size(key, width, height)

    def _on_create_shortcut(self, dialog: SettingsDialog) -> None:
        """Создать ярлык на рабочем столе и показать результат в диалоге."""

        try:
            path = shortcut.create_desktop_shortcut()
        except shortcut.ShortcutError as error:
            self._log(tr("app.log.error.shortcut", error=str(error)))
            dialog.set_shortcut_status(
                tr("dialog.settings.shortcut.error", error=str(error)),
                error=True,
            )
            return
        self._log(tr("app.log.shortcut_created", path=str(path)))
        dialog.set_shortcut_status(
            tr("dialog.settings.shortcut.done", path=str(path)),
            error=False,
        )

    def _on_reset_ui_settings(self, dialog: SettingsDialog) -> None:
        """Сбросить оформление к умолчаниям."""

        if not self.controller.reset_ui_settings():
            self._log(tr("app.log.error.reset_ui"))
            return
        settings = self.controller.ui_settings()
        self._apply_theme()
        self._apply_ui_settings()
        self.apply_saved_column_widths()
        self.resize(MAIN_WINDOW_WIDTH, MAIN_WINDOW_HEIGHT)
        dialog.sync_ui_settings(settings)
        width, height = DIALOG_SIZE_DEFAULTS[DIALOG_SETTINGS]
        dialog.resize(width, height)
        self._log(tr("app.log.ui_reset"))

    def _on_security_setting_changed(self, key: str, value: bool) -> None:
        if not self.controller.set_security_setting(key, value):
            self._log(tr("app.log.error.save_security", key=key))
            return
        self._plan_signature = None
        self._schedule_plan_update()

    def _on_setting_changed(self, key: str, value: bool) -> None:
        if not self.controller.set_ui_setting(key, value):
            self._log(tr("app.log.error.save_setting", key=key))
            return
        self._apply_ui_settings()

    def _scan_sources(self) -> dict[str, bool]:
        getter = getattr(self.controller, "scan_sources", None)
        if callable(getter):
            return dict(getter())
        return dict(SCAN_SOURCE_DEFAULTS)

    def _on_language_changed(self, code: str) -> None:
        if not self.controller.set_ui_setting("language", code):
            self._log(tr("app.log.error.save_language"))
            return
        self._log(tr("app.log.language_saved"))

    def _on_theme_changed(self, choice: str) -> None:
        if not self.controller.set_theme(choice):
            self._log(tr("app.log.error.save_theme"))
            return
        self._apply_theme()

    def _on_accent_changed(self, accent: str) -> None:
        if not self.controller.set_accent(accent):
            self._log(tr("app.log.error.save_setting", key="accent"))
            return
        self._apply_theme()

    def _on_scan_source_changed(
        self,
        key: str,
        value: bool,
        parent: QWidget | None = None,
    ) -> None:
        setter = getattr(self.controller, "set_scan_sources", None)
        if not callable(setter):
            return
        sources = self._scan_sources()
        sources[key] = value
        if not setter(sources):
            self._log(tr("app.log.error.save_scan_sources"))

    def _apply_ui_settings(self) -> None:
        """Применить настройки интерфейса к уже построенному окну."""

        settings = self.controller.ui_settings()

        self._details_open = bool(settings.get("details_open", False))
        self._apply_details_state()

        self._filters_open = bool(settings.get("filters_open", False))
        self._apply_filters_state()
        active = settings.get("active_filter", "all")
        self._active_filter = (
            active if active in self.filter_chips else "all"
        )
        self._sync_filter_chips()
        self._ensure_active_chip_visible()

        raw_sort = settings.get("sort")
        sort = dict(SORT_DEFAULTS)
        if isinstance(raw_sort, dict):
            sort_key = raw_sort.get("key")
            if isinstance(sort_key, str) and sort_key in SORT_KEY_COLUMNS:
                sort["key"] = sort_key
            descending = raw_sort.get("descending")
            if type(descending) is bool:
                sort["descending"] = descending
        self._saved_sort = dict(sort)
        if (
            not self._sort_save_timer.isActive()
            and not self._sort_apply_timer.isActive()
        ):
            self._sort = sort
            if self.model.rowCount() == 0:
                self._applied_sort = dict(sort)
        self._update_sort_indicator()

        show_path = bool(settings.get("show_path", True))
        self.table.setColumnHidden(COLUMN_PATH, not show_path)
        self.table.setColumnHidden(
            COLUMN_CHECK,
            not bool(settings.get("show_checkboxes", True)),
        )
        self._column_widths_custom = bool(
            settings.get("column_widths_custom", True)
        )
        if self.model.rowCount() > 0:
            self._columns_fit_pending = False
            self._fit_columns_if_needed()
        elif not self._column_widths_custom:
            self._columns_fit_pending = True
        # Заголовки названы и видны всегда: по ним же двойной щелчок
        # подгоняет ширину колонки под содержимое.
        self.table.horizontalHeader().setVisible(True)

    # ------------------------------------------------------------- оформление

    def _refresh_running(self) -> None:
        """Запросить снимок процессов в фоне, не блокируя интерфейс."""

        if self.controller.busy or not self.controller.apps:
            return
        self.controller.request_snapshot()

    def _refresh_statuses(self) -> None:
        self._refresh_running()

    def _set_busy(self, busy: bool, reason: str | None = None) -> None:
        for button in (self.refresh_button, self.add_button):
            button.setEnabled(not busy)
        self.clear_selection_button.setEnabled(
            not busy and bool(self.controller.selected_ids)
        )
        self._update_start_button(busy)
        self._update_stop_button(busy)
        self._update_history_buttons()
        if not busy and not self._icon_preload_active:
            self._icon_preload_overlay = False
        self._update_busy_overlay(reason if busy else None)
        if not busy:
            self._schedule_plan_update()

    # ------------------------------------------------- предзагрузка иконок

    def _update_busy_overlay(self, reason: str | None = None) -> None:
        overlay = getattr(self, "busy_overlay", None)
        if overlay is None:
            return
        busy = bool(getattr(self.controller, "busy", False))
        hides = bool(getattr(self.controller, "busy_hides_rows", False))
        if busy and hides:
            message = reason or str(
                getattr(self.controller, "busy_reason", "") or ""
            )
            if self._icon_preload_active and self._icon_preload_overlay:
                message = self._icon_preload_message()
            overlay.start(message)
            self.table.set_hover_blocked(True)
            self._icon_preload_overlay = True
            return
        if self._icon_preload_active and self._icon_preload_overlay:
            overlay.start(self._icon_preload_message())
            self.table.set_hover_blocked(True)
            return
        self.table.set_hover_blocked(False)
        overlay.stop()

    def _icon_preload_message(self) -> str:
        done = min(self._icon_preload_index, len(self._icon_preload_queue))
        total = len(self._icon_preload_queue)
        if total:
            return tr("app.busy.icons", done=done, total=total)
        return tr("app.busy.icons.none")

    def _start_icon_preload(self) -> None:
        """Поставить в очередь все недостающие иконки списка."""

        overlay = getattr(self, "busy_overlay", None)
        busy = bool(getattr(self.controller, "busy", False))
        hides = bool(getattr(self.controller, "busy_hides_rows", False))
        show_overlay = busy and hides
        targets: list[str] = []
        seen: set[str] = set()
        for app in getattr(self.controller, "apps", []) or []:
            target = getattr(app, "icon_path", "") or app.target
            if not target or target in seen:
                continue
            seen.add(target)
            if self._icon_cache.lookup(target) is None:
                targets.append(target)
        self._icon_preload_timer.stop()
        self._icon_preload_queue = targets
        self._icon_preload_index = 0
        self._icon_preload_overlay = show_overlay
        if not targets:
            self._icon_preload_active = False
            if overlay is not None and not (busy and hides):
                self._update_busy_overlay()
            return
        self._icon_preload_active = True
        self._update_busy_overlay()
        self._icon_preload_timer.start()

    def _preload_icons_step(self) -> None:
        total = len(self._icon_preload_queue)
        if self._icon_preload_index >= total:
            self._finish_icon_preload()
            return
        started = time.perf_counter()
        changed = False
        while self._icon_preload_index < total:
            target = self._icon_preload_queue[self._icon_preload_index]
            self._icon_preload_index += 1
            self._icon_cache.pixmap(target)
            changed = True
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if elapsed_ms >= ICON_PRELOAD_BUDGET_MS:
                break
        if changed and not self._icon_preload_overlay:
            self.table.viewport().update()
        if self._icon_preload_index >= total:
            self._finish_icon_preload()
        elif self._icon_preload_overlay:
            self._update_busy_overlay()

    def _finish_icon_preload(self) -> None:
        self._icon_preload_timer.stop()
        self._icon_preload_active = False
        overlay = getattr(self, "busy_overlay", None)
        if overlay is not None:
            self._update_busy_overlay()
        self._icon_preload_overlay = False
        self.table.viewport().update()

    @staticmethod
    def _log_level(message: str) -> str:
        lowered = message.casefold()
        if any(
            token in lowered
            for token in (
                "ошибка",
                "не удалось",
                "error",
                "failed",
                "не найден",
                "нельзя",
                "защищ",
                "protected",
            )
        ):
            return "error"
        if any(
            token in lowered
            for token in ("ожидает", "awaiting", "предупрежд", "warning")
        ):
            return "warning"
        if any(
            token in lowered
            for token in (
                "запущен",
                "launched",
                "закрыт",
                "closed",
                "сохранён",
                "сохранен",
                "saved",
                "создан",
                "created",
                "добавлен",
                "added",
                "переименован",
                "renamed",
                "сброшен",
                "reset",
            )
        ):
            return "success"
        return "info"

    def _log_color(self, level: str) -> str:
        if level == "error":
            return theme.DANGER
        if level == "warning":
            return theme.WARNING
        if level == "success":
            return theme.SUCCESS
        return theme.TEXT

    def _render_log(self) -> None:
        self.log_text.set_entries(
            self._log_entries, placeholder=tr(self._log_placeholder_key)
        )

    def _clear_log(self) -> None:
        self._log_entries.clear()
        self._log_placeholder_key = "app.details.log.cleared"
        self.log_text.clear_entries(tr(self._log_placeholder_key))

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        level = self._log_level(message)
        self._log_entries.append((timestamp, message, level))
        self._log_placeholder_key = "app.details.log.empty"
        if len(self._log_entries) > 2000:
            self._log_entries = self._log_entries[-2000:]
            self._render_log()
        else:
            self.log_text.append_entry(timestamp, message, level)
        LOG.info(message)

    def _restore_geometry(self) -> None:
        """Вернуть размер и позицию окна из settings.json."""

        settings = self.controller.ui_settings()
        geometry = settings.get("geometry")
        if isinstance(geometry, str) and geometry:
            self.restoreGeometry(
                QByteArray.fromBase64(geometry.encode("ascii"))
            )

    def _save_geometry(self) -> None:
        """Запомнить геометрию окна."""

        geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        if not self.controller.set_ui_setting("geometry", geometry):
            LOG.warning(tr("app.log.error.geometry"))

    def _flush_pending_ui_state(self) -> None:
        if self._column_save_timer.isActive():
            self._column_save_timer.stop()
            self._save_column_widths()
        if self._selection_save_timer.isActive():
            self._selection_save_timer.stop()
            self._save_selection()
        if self._plan_icon_timer.isActive():
            self._plan_icon_timer.stop()
        if self._sort_save_timer.isActive():
            self._sort_save_timer.stop()
            self._save_sort()
        elif self._sort_apply_timer.isActive():
            self._flush_pending_sort()
        self._save_geometry()
        flush = getattr(self.controller, "flush_settings", None)
        if callable(flush):
            flush()
        else:
            self.controller.save_settings()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._should_hide_instead_of_close():
            event.ignore()
            self._hide_to_tray(show_message=True)
            return
        self._quitting = True
        self._shutdown_launcher()
        application = QApplication.instance()
        if application is not None:
            application.removeEventFilter(self)
        self._flush_pending_ui_state()
        super().closeEvent(event)


def refresh_theme() -> None:
    """Пересчитать цветовые константы модуля после смены темы/акцента."""

    global ICON_TEXT, ICON_MUTED, ICON_DISABLED, ICON_FAVORITE
    global ICON_HIDDEN, ICON_LOCK, ICON_ADMIN, ICON_RUNNING
    global RUNNING_TEXT, ICON_DANGER, ICON_RENAME, ICON_HOVER_BG
    global SELECTION_BG, HOVER_ROW_BG, GRID_LINE
    global PROFILE_ACCENT, PROFILE_ERROR
    global MASS_STATUS_ACTIONS, FIRST_RUN_FEATURE_OPTIONS

    ICON_TEXT = theme.ICON_TEXT
    ICON_MUTED = theme.ICON_MUTED
    ICON_DISABLED = theme.ICON_DISABLED
    ICON_FAVORITE = theme.ICON_FAVORITE
    ICON_HIDDEN = theme.ICON_HIDDEN
    ICON_LOCK = theme.ICON_LOCK
    ICON_ADMIN = theme.ICON_ADMIN
    ICON_RUNNING = theme.ICON_RUNNING
    RUNNING_TEXT = theme.RUNNING_TEXT
    ICON_DANGER = theme.ICON_DANGER
    ICON_RENAME = theme.ICON_RENAME
    ICON_HOVER_BG = theme.ICON_HOVER_BG
    SELECTION_BG = theme.SELECTION_BG
    HOVER_ROW_BG = theme.HOVER_ROW_BG
    GRID_LINE = theme.GRID_LINE
    PROFILE_ACCENT = theme.PROFILE_ACCENT
    PROFILE_ERROR = theme.PROFILE_ERROR
    MASS_STATUS_ACTIONS = (
        (
            "favorite",
            tr("app.action.favorite.add"),
            tr("app.status.favorite.remove"),
            "star",
            ICON_FAVORITE,
        ),
        (
            "hidden",
            tr("app.action.hidden.hide"),
            tr("app.action.hidden.show"),
            "eye-off",
            ICON_HIDDEN,
        ),
        (
            "locked",
            tr("app.action.lock.lock"),
            tr("app.action.lock.unlock"),
            "lock",
            ICON_LOCK,
        ),
        (
            "run_as_admin",
            tr("app.action.admin.enable_tooltip"),
            tr("app.action.admin.disable"),
            "shield",
            ICON_ADMIN,
        ),
    )
    FIRST_RUN_FEATURE_OPTIONS = (
        (
            "checkbox-checked",
            theme.ACCENT,
            tr("first_run.welcome.feature1.title"),
            tr("first_run.welcome.point1"),
        ),
        (
            "play",
            theme.ICON_RUNNING,
            tr("first_run.welcome.feature2.title"),
            tr("first_run.welcome.point2"),
        ),
        (
            "stop",
            theme.ICON_DANGER,
            tr("first_run.welcome.feature3.title"),
            tr("first_run.welcome.point3"),
        ),
        (
            "settings",
            theme.ACCENT,
            tr("first_run.welcome.feature4.title"),
            tr("first_run.welcome.point4"),
        ),
    )


def refresh_texts() -> None:
    """Пересчитать строковые константы модуля после смены языка."""

    refresh_theme()
    global HEADERS, CELL_TOOLTIPS, SORT_HINT, HEADER_TOOLTIPS
    global MASS_STATUS_ACTIONS, PLAN_EMPTY_SELECTION_WARNING
    global SECURITY_SUMMARY_NOTICE, FILTER_DEFINITIONS
    global PROFILE_TABLE_HEADERS, PROFILE_CLOSE_MODE_LABELS
    global RUNNING_TABLE_HEADERS, HOTKEY_ENTRIES
    global FIRST_RUN_FEATURE_OPTIONS, FIRST_RUN_SOURCE_OPTIONS
    global FIRST_RUN_LANGUAGE_OPTIONS, FIRST_RUN_THEME_OPTIONS

    HEADERS = (
        tr("common.table.header.check"),
        tr("app.table.header.status"),
        tr("common.table.header.name"),
        tr("common.table.header.path"),
        "",
    )
    CELL_TOOLTIPS = {
        COLUMN_STATUS: tr("app.table.cell.status.tooltip"),
        COLUMN_NAME: tr("app.table.cell.name.tooltip"),
        COLUMN_PATH: tr("app.table.cell.path.tooltip"),
    }
    SORT_HINT = tr("common.sort_hint")
    HEADER_TOOLTIPS = {
        COLUMN_CHECK: tr("app.table.header.check.tooltip"),
        COLUMN_STATUS: tr("app.table.header.status.tooltip"),
        COLUMN_NAME: tr("app.table.header.name.tooltip"),
        COLUMN_PATH: tr("app.table.header.path.tooltip"),
    }
    MASS_STATUS_ACTIONS = (
        (
            "favorite",
            tr("app.action.favorite.add"),
            tr("app.status.favorite.remove"),
            "star",
            ICON_FAVORITE,
        ),
        (
            "hidden",
            tr("app.action.hidden.hide"),
            tr("app.action.hidden.show"),
            "eye-off",
            ICON_HIDDEN,
        ),
        (
            "locked",
            tr("app.action.lock.lock"),
            tr("app.action.lock.unlock"),
            "lock",
            ICON_LOCK,
        ),
        (
            "run_as_admin",
            tr("app.action.admin.enable_tooltip"),
            tr("app.action.admin.disable"),
            "shield",
            ICON_ADMIN,
        ),
    )
    PLAN_EMPTY_SELECTION_WARNING = tr("summary.empty_selection")
    SECURITY_SUMMARY_NOTICE = tr("summary.security_notice")
    FILTER_DEFINITIONS = (
        ("all", tr("app.filters.chip.all")),
        ("running", tr("app.filters.chip.running")),
        ("favorite", tr("app.filters.chip.favorite")),
        ("system", tr("app.filters.chip.system")),
        ("protected", tr("app.filters.chip.protected")),
        ("admin", tr("app.filters.chip.admin")),
        ("hidden", tr("app.filters.chip.hidden")),
    )
    PROFILE_TABLE_HEADERS = (
        tr("common.table.header.check"),
        tr("common.table.header.name"),
        tr("common.table.header.path"),
        "",
    )
    PROFILE_CLOSE_MODE_LABELS = (
        ("all_others", tr("dialog.profile.edit.mode.all_others")),
        ("selected", tr("dialog.profile.edit.mode.selected")),
        ("all_except", tr("dialog.profile.edit.mode.all_except")),
        ("none", tr("dialog.profile.edit.mode.none")),
    )
    RUNNING_TABLE_HEADERS = (
        tr("common.table.header.check"),
        tr("common.table.header.name"),
        tr("common.table.header.path"),
        tr("common.table.header.window"),
        "",
    )
    HOTKEY_ENTRIES = (
        ("Ctrl+Z", tr("hotkeys.undo")),
        ("Ctrl+Y", tr("hotkeys.redo")),
        ("Ctrl+F", tr("hotkeys.search")),
        ("Esc", tr("hotkeys.escape")),
        ("F2", tr("hotkeys.rename")),
        ("Enter", tr("hotkeys.start")),
        ("F5", tr("hotkeys.refresh")),
        ("Space", tr("hotkeys.toggle")),
        ("Ctrl+A", tr("hotkeys.select_all")),
        ("F1", tr("hotkeys.help")),
        ("Ctrl+,", tr("hotkeys.settings")),
        ("Ctrl+Alt+Space", tr("hotkeys.global_toggle")),
        ("Ctrl+L", tr("hotkeys.locked")),
        ("Ctrl+H", tr("hotkeys.hidden")),
        ("Ctrl+Shift+A", tr("hotkeys.admin")),
        ("Delete", tr("hotkeys.remove")),
    )
    FIRST_RUN_FEATURE_OPTIONS = (
        (
            "checkbox-checked",
            theme.ACCENT,
            tr("first_run.welcome.feature1.title"),
            tr("first_run.welcome.point1"),
        ),
        (
            "play",
            theme.ICON_RUNNING,
            tr("first_run.welcome.feature2.title"),
            tr("first_run.welcome.point2"),
        ),
        (
            "stop",
            theme.ICON_DANGER,
            tr("first_run.welcome.feature3.title"),
            tr("first_run.welcome.point3"),
        ),
        (
            "settings",
            theme.ACCENT,
            tr("first_run.welcome.feature4.title"),
            tr("first_run.welcome.point4"),
        ),
    )
    FIRST_RUN_SOURCE_OPTIONS = (
        (
            "shortcuts",
            tr("first_run.source.shortcuts"),
            tr("first_run.source.shortcuts.hint"),
        ),
        (
            "registry",
            tr("first_run.source.registry"),
            tr("first_run.source.registry.hint"),
        ),
        (
            "uwp",
            tr("first_run.source.uwp"),
            tr("first_run.source.uwp.hint"),
        ),
        (
            "portable",
            tr("first_run.source.portable"),
            tr("first_run.source.portable.hint"),
        ),
    )
    FIRST_RUN_LANGUAGE_OPTIONS = (
        ("ru", tr("first_run.language.ru"), tr("first_run.language.ru.hint")),
        ("en", tr("first_run.language.en"), tr("first_run.language.en.hint")),
        ("zh", tr("first_run.language.zh"), tr("first_run.language.zh.hint")),
    )
    FIRST_RUN_THEME_OPTIONS = (
        ("dark", tr("first_run.theme.dark"), tr("first_run.theme.dark.hint")),
        (
            "light",
            tr("first_run.theme.light"),
            tr("first_run.theme.light.hint"),
        ),
    )


def install_exception_hook() -> None:
    """Показать необработанную ошибку и записать её в app.log."""

    def hook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: object,
    ) -> None:
        LOG.exception(
            tr("app.log.error.unhandled"), exc_info=(exc_type, exc_value, exc_tb)
        )
        QMessageBox.critical(None, tr("common.error"), f"{exc_type.__name__}: {exc_value}")

    sys.excepthook = hook
