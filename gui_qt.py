"""Qt-представление App Opener.

Здесь только виджеты, модель таблицы и реакция на события контроллера.
Бизнес-логика (что запускать и что закрывать) живёт в controller.py.
Фоновые операции контроллера приходят через queue.Queue, а QTimer
опрашивает её из главного потока: виджеты никогда не трогаются из
фонового потока.
"""

from __future__ import annotations

import html
import logging
import queue
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from PySide6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QEvent,
    QModelIndex,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QShortcut,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QSizePolicy,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from app_control import (
    AppInfo,
    OperationResult,
    PlanPreview,
    ProcessSnapshot,
    RunningApplication,
    display_name,
)
from controller import (
    ALL_GROUP_KEY,
    APP_GROUP_ORDER,
    AppController,
    AppGroup,
    ControllerEvent,
    ManualAppError,
    StatusSnapshot,
    group_apps,
)
from ui import icons
from ui.widgets import IconPlaque, PLAQUE_HEIGHT, round_icon_button

LOG = logging.getLogger(__name__)

COLUMN_CHECK = 0
COLUMN_STATUS = 1
COLUMN_NAME = 2
COLUMN_PATH = 3
COLUMN_FILLER = 4

HEADERS = ("Выбор", "Состояние", "Приложение", "Путь", "")
ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "icons"
SEARCH_FIELD_WIDTH = 380
COMMAND_BUTTON_HEIGHT = 34
COMMAND_PLAQUE_HEIGHT = COMMAND_BUTTON_HEIGHT + 6
CHECK_COLUMN_WIDTH = 56
COLUMN_WIDTH_DEFAULTS = {
    "check": CHECK_COLUMN_WIDTH,
    "status": 148,
    "name": 320,
    "path": 300,
}
MIN_COLUMN_WIDTH = 40
COLUMN_WIDTH_SAVE_DELAY_MS = 500
# Кнопка «•••» живёт в правой части ячейки названия.
MORE_BUTTON_WIDTH = 30
MORE_DOT_SIZE = 3
MORE_DOT_STEP = 5

CELL_TOOLTIPS = {
    COLUMN_STATUS: "Активные статусы; клик по иконке меняет состояние",
    COLUMN_NAME: "Название приложения (F2 — переименовать; «•••» справа — действия)",
    COLUMN_PATH: "Расположение файла",
}

HEADER_TOOLTIPS = {
    COLUMN_STATUS: "Состояние: запуск, избранное, скрытие, защита, админ",
    COLUMN_NAME: "Название приложения: Enter — ПУСК, F2 — переименование",
}

# «Состояние» — активные статусы по центру ячейки, «•••» — кнопка меню
# действий в правом краю ячейки названия. Отдельной колонки действий нет.
ACTION_ICON_SIZE = 18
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
GROUP_ROLE = APP_ROLE + 4

GROUP_LABELS = {
    ALL_GROUP_KEY: "Все",
    "running": "Запущенные",
    "favorite": "Избранное",
    "other": "Пользовательские",
    "system": "Системные",
    "hidden": "Скрытые",
}

ICON_TEXT = "#57606a"
ICON_MUTED = "#8c959f"
ICON_DISABLED = "#c8d0d8"
ICON_FAVORITE = "#9a6700"
ICON_HIDDEN = "#8250df"
ICON_LOCK = "#8a5a00"
ICON_ADMIN = "#0969da"
ICON_RUNNING = "#1a7f37"
ICON_DANGER = "#cf222e"
ICON_RENAME = "#0969da"
ICON_HOVER_BG = "#e8edf2"
SELECTION_BG = "#eaf4ff"
HOVER_ROW_BG = "#f4f7f9"
GRID_LINE = "#e6eaef"
GROUP_BG = "#eef1f4"
GROUP_TEXT = "#1f2328"
GROUP_MUTED = "#57606a"
GROUP_ROW_HEIGHT = 28
# Галочки строк и категорий одного размера и на одной вертикали.
CHECK_BOX_SIZE = 15
CHECK_BOX_LEFT = 20
GROUP_CHEVRON_LEFT = 2
GROUP_CHEVRON_SIZE = 14
GROUP_BADGE_GAP = 6
GROUP_BADGE_PADDING = 6
GROUP_BADGE_HEIGHT = 18
GROUP_BADGE_BG = "#dfe3e8"
GROUP_BADGE_TEXT = "#57606a"
GROUP_PARTIAL_LINE = "#57606a"
NAME_EDITOR_OBJECT = "inlineRenameEditor"

# Массовые статусы в ПКМ-меню по отмеченным строкам. Ключ, подпись когда
# статус включён не у всех, подпись когда включён у всех, иконка и цвет.
# Порядок фиксирован: избранное, скрытие, защита, админ-запуск.
MASS_STATUS_ACTIONS = (
    (
        "favorite",
        "Добавить в избранное",
        "Убрать из избранного",
        "star",
        ICON_FAVORITE,
    ),
    ("hidden", "Скрыть", "Показать", "eye-off", ICON_HIDDEN),
    ("locked", "Защитить от закрытия", "Снять защиту", "lock", ICON_LOCK),
    (
        "run_as_admin",
        "Запускать от администратора",
        "Запускать без прав администратора",
        "shield",
        ICON_ADMIN,
    ),
)
# Сколько шагов истории статусов хранится для кнопок «Назад»/«Вперёд».
HISTORY_LIMIT = 50

# Живой план справа от таблицы. Правая колонка — два равных окна:
# «Проверка» сверху и «Журнал» снизу. Пересчёт после выбора/статуса —
# с задержкой, чтобы серия кликов не запускала несколько расчётов;
# запущенность берётся из общего снимка процессов раз в 3 секунды.
PLAN_UPDATE_DELAY_MS = 275
PLAN_PANEL_TITLE = "Проверка"
PLAN_EMPTY_SELECTION_WARNING = (
    "Ничего не выбрано: запускать нечего."
)
BODY_DEFAULT_SIZES = (600, 260)
SIDE_DEFAULT_SIZES = (220, 220)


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


def _plan_names(names: Iterable[str]) -> str:
    """Список названий для панели проверки; пусто — тихое «ничего»."""

    items = [name for name in names]
    if not items:
        return (
            '<p style="color:#8c959f;font-size:9pt;'
            'margin:0 0 4px 16px;">ничего</p>'
        )
    rows = "".join(
        f'<li style="margin:1px 0;">{html.escape(name)}</li>'
        for name in items
    )
    return f'<ul style="margin:0 0 4px 0;">{rows}</ul>'


def plan_preview_html(preview: PlanPreview) -> str:
    """HTML панели «Проверка»: сценарии ПУСК и СТОП с названиями."""

    start = preview.start
    stop = preview.stop
    warning = (
        '<p style="color:#9a6700;font-size:9pt;margin:2px 0 6px 0;">'
        f"{html.escape(PLAN_EMPTY_SELECTION_WARNING)}</p>"
        if start.empty_selection
        else ""
    )
    section = (
        '<p style="font-size:9pt;font-weight:600;color:#57606a;'
        'margin:8px 0 2px 0;">'
    )
    action = (
        '<p style="font-size:10.5pt;font-weight:700;color:#1f2328;'
        'margin:2px 0 6px 0;">'
    )
    count = '<span style="color:#0969da;font-weight:600;">'

    return "".join(
        (
            action,
            "При нажатии на ПУСК</p>",
            warning,
            section,
            "Откроется: ",
            count,
            str(len(start.to_launch)),
            "</span></p>",
            _plan_names(app.name for app in start.to_launch),
            '<hr style="color:#e1e4e8;">',
            action,
            "При нажатии на СТОП</p>",
            section,
            "Закроется: ",
            count,
            str(len(stop.to_close)),
            "</span></p>",
            _plan_names(app.name for app in stop.to_close),
        )
    )


def refresh_age_text(
    moment: datetime | None, now: datetime | None = None
) -> str:
    """Подпись у кнопки обновления: «обновлено только что / N минут назад»."""

    if moment is None:
        return "ещё не обновлялось"
    if now is None:
        now = datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=now.tzinfo or timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=moment.tzinfo)

    seconds = max(0, int((now - moment).total_seconds()))
    if seconds < 60:
        return "обновлено только что"

    minutes = seconds // 60
    if minutes < 60:
        return (
            f"обновлено {minutes} "
            f"{_plural(minutes, 'минуту', 'минуты', 'минут')} назад"
        )

    hours = seconds // 3600
    if hours < 24:
        return (
            f"обновлено {hours} "
            f"{_plural(hours, 'час', 'часа', 'часов')} назад"
        )

    days = seconds // 86400
    return (
        f"обновлено {days} "
        f"{_plural(days, 'день', 'дня', 'дней')} назад"
    )


def refresh_age_value(
    moment: datetime | None, now: datetime | None = None
) -> str:
    """Возраст кэша без слова «обновлено»: для подсказки обновления."""

    text = refresh_age_text(moment, now)
    if text == "обновлено только что":
        return "только что"
    if text.startswith("обновлено "):
        return text[len("обновлено ") :]
    return text


def refresh_tooltip(moment: datetime | None) -> str:
    """Точное локальное время обновления для tooltip."""

    if moment is None:
        return "Точное время обновления неизвестно."
    local = moment.astimezone() if moment.tzinfo else moment
    return f"Обновлено: {local:%d.%m.%Y %H:%M:%S}"


def app_status_text(app: AppInfo, is_running: bool) -> str:
    """Текст колонки «Статусы» для tooltip и доступности."""

    parts: list[str] = []
    if is_running:
        parts.append("запущено")
    if app.favorite:
        parts.append("★")
    if app.hidden:
        parts.append("скрыто")
    if app.is_protected:
        parts.append("🔒")
    if app.run_as_admin:
        parts.append("админ")
    return " ".join(parts) or "—"


@dataclass(frozen=True)
class GroupHeader:
    """Строка-заголовок группы в таблице.

    Хранится в модели наравне с AppInfo; delegate рисует её на всю ширину
    таблицы (span), а клик сворачивает или разворачивает группу.
    """

    key: str
    label: str
    count: int
    collapsed: bool
    selected_count: int = 0

    @property
    def text(self) -> str:
        return f"{self.label} ({self.count})"

    @property
    def selected(self) -> bool:
        """Выбран хотя бы один элемент категории."""

        return self.selected_count > 0

    @property
    def partial(self) -> bool:
        """Выбрана только часть категории."""

        return 0 < self.selected_count < self.count

    @property
    def check_state(self) -> Qt.CheckState:
        if self.selected_count == 0 or self.count == 0:
            return Qt.CheckState.Unchecked
        if self.selected_count >= self.count:
            return Qt.CheckState.Checked
        return Qt.CheckState.PartiallyChecked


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


def app_more_action() -> RowAction:
    """Единственная кнопка колонки «⋯»: открыть меню действий строки."""

    return RowAction("more", "more", "Действия приложения")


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
                    "Закрыть нельзя: защищено"
                    if app.is_protected
                    else "Закрыть приложение"
                ),
                color=ICON_RUNNING,
                enabled=not app.is_protected,
            )
        )
    if app.favorite:
        statuses.append(
            RowAction(
                "favorite",
                "star",
                "Убрать из избранного",
                color=ICON_FAVORITE,
            )
        )
    if app.hidden:
        statuses.append(
            RowAction(
                "hidden",
                "eye-off",
                "Показать приложение",
                color=ICON_HIDDEN,
            )
        )
    if app.is_protected:
        statuses.append(
            RowAction(
                "locked",
                "lock",
                _lock_tooltip(app),
                color=ICON_LOCK,
                enabled=not app.protected,
            )
        )
    if app.run_as_admin:
        statuses.append(
            RowAction(
                "run_as_admin",
                "shield",
                "Запускается от имени администратора: переключить",
                color=ICON_ADMIN,
            )
        )
    if app.custom_name:
        statuses.append(
            RowAction(
                "rename",
                "pencil",
                f"Изменить название: «{app.name}»",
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
    """Доступные действия строки для меню «⋯» и по правому клику.

    Порядок: запуск или закрытие, избранное, скрытие, защита, админ,
    расположение файла, переименование, удаление. Активированный статус
    из меню исчезает: снять его можно повторным нажатием в колонке
    «Состояние». Карандаш есть только у приложения без пользовательского
    имени: после переименования он переезжает в «Состояние». Корзина есть
    только у ручных незащищённых записей.
    """

    actions: list[RowAction] = []
    if is_running:
        actions.append(
            RowAction(
                "close",
                "stop",
                (
                    "Закрыть нельзя: защищено"
                    if app.is_protected
                    else "Закрыть приложение"
                ),
                enabled=not app.is_protected,
            )
        )
    else:
        actions.append(RowAction("launch", "play", "Запустить приложение"))
    if not app.favorite:
        actions.append(RowAction("favorite", "star", "Добавить в избранное"))
    if not app.hidden:
        actions.append(RowAction("hidden", "eye-off", "Скрыть приложение"))
    if not app.is_protected:
        actions.append(RowAction("locked", "lock", _lock_tooltip(app)))
    if not app.run_as_admin:
        actions.append(
            RowAction(
                "run_as_admin", "shield", "Запускать от имени администратора"
            )
        )
    if location_available(app):
        actions.append(
            RowAction("open_location", "folder", "Открыть расположение файла")
        )
    if not app.custom_name:
        actions.append(RowAction("rename", "pencil", "Переименовать"))

    if app.source == "manual" and not app.is_protected:
        actions.append(
            RowAction(
                "remove",
                "trash",
                "Удалить из списка…",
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
                f"Запустить выбранные ({len(launchable)})",
            )
        )
    if stoppable:
        actions.append(
            RowAction(
                "close",
                "stop",
                f"Закрыть выбранные ({len(stoppable)})",
            )
        )

    for key, off_label, on_label, icon, color in MASS_STATUS_ACTIONS:
        targets = items
        if key == "locked":
            targets = [app for app in items if not app.is_protected]
            if not targets:
                continue
        label = (
            on_label
            if status_aggregate(targets, key) == "all"
            else off_label
        )
        actions.append(RowAction(key, icon, label, color=color))

    actions.append(
        RowAction(
            "clear_selection",
            "x",
            f"Снять выбор ({len(items)})",
            destructive=False,
        )
    )
    return actions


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
        return "Защищено: снять нельзя"
    if app.locked:
        return "Снять защиту от закрытия: переключить"
    return "Защитить от закрытия"


class RunningAppsDialog(QDialog):
    """Модальное окно выбора приложений из запущенных процессов и окон.

    Ничего не решает: показывает список, отдаёт выбранные записи callback
    и закрывается. Список перечитывается кнопкой «Обновить список» или F5:
    новые окна появляются, не закрывая диалог. Добавлением в apps.json
    занимается контроллер.
    """

    def __init__(
        self,
        parent: QWidget | None,
        load: Callable[[], list[RunningApplication]],
        is_listed: Callable[[str, tuple[str, ...]], bool],
        on_add: Callable[[list[RunningApplication]], list[str]],
    ) -> None:
        super().__init__(parent)
        self.load = load
        self.is_listed = is_listed
        self.on_add = on_add
        self.items: dict[int, RunningApplication] = {}
        self.listed_rows: set[int] = set()

        self.setWindowTitle("Добавить из запущенных и окон")
        self.resize(1000, 520)
        self.setMinimumSize(760, 380)

        main = QVBoxLayout(self)
        main.setContentsMargins(12, 12, 12, 12)
        main.setSpacing(8)

        hint = QLabel(
            "Процессы и приложения с открытыми окнами. "
            "Выберите одно или несколько (Ctrl или Shift). "
            "Записи, которые уже есть в списке, отмечены."
        )
        hint.setWordWrap(True)
        main.addWidget(hint)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(("Имя", "Путь", "Окно", "Статус"))
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 220)
        self.table.setColumnWidth(2, 240)
        self.table.setColumnWidth(3, 130)

        self.table.cellDoubleClicked.connect(self._on_double_click)
        main.addWidget(self.table, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.count_label = QLabel()
        footer.addWidget(self.count_label, 1)

        self.refresh_button = QPushButton("Обновить список")
        self.refresh_button.clicked.connect(self.reload)
        footer.addWidget(self.refresh_button)

        self.add_button = QPushButton("Добавить")
        self.add_button.setObjectName("primary")
        self.add_button.clicked.connect(self._add_selected)
        footer.addWidget(self.add_button)

        self.cancel_button = QPushButton("Отмена")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)

        main.addLayout(footer)

        self.reload_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        self.reload_shortcut.activated.connect(self.reload)

        self.reload()

    def reload(self) -> bool:
        """Перечитать список процессов и окон, не закрывая диалог."""

        try:
            running = self.load()
        except Exception as error:
            LOG.exception("Ошибка чтения запущенных приложений и окон")
            QMessageBox.critical(self, "Из запущенных и окон", str(error))
            return False

        self.table.setRowCount(0)
        self.items.clear()
        self.listed_rows.clear()
        self.table.setRowCount(len(running))

        for row, application in enumerate(running):
            self.items[row] = application
            listed = self.is_listed(application.exe, application.args)
            if listed:
                self.listed_rows.add(row)
            values = (
                application.name,
                application.exe,
                application.window_title,
                "уже в списке" if listed else "",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if listed:
                    item.setForeground(QColor("#6c757d"))
                self.table.setItem(row, column, item)

        self.count_label.setText(
            f"Запущено и открыто: {len(running)} | "
            f"Уже в списке: {len(self.listed_rows)}"
        )
        return True

    def _selected_rows(self) -> list[int]:
        selection = self.table.selectionModel()
        if selection is None:
            return []
        return sorted(
            {index.row() for index in selection.selectedRows()}
        )

    def _add_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(
                self, "Из запущенных и окон", "Выберите приложение."
            )
            return

        chosen = [
            self.items[row] for row in rows if row not in self.listed_rows
        ]
        if not chosen:
            QMessageBox.information(
                self,
                "Из запущенных и окон",
                "Все выбранные приложения уже есть в списке.",
            )
            return

        if self._submit(chosen):
            self.accept()

    def _on_double_click(self, row: int, _column: int) -> None:
        application = self.items.get(row)
        if application is None:
            return
        if row in self.listed_rows:
            QMessageBox.information(
                self,
                "Из запущенных и окон",
                "Это приложение уже есть в списке.",
            )
            return
        if self._submit([application]):
            self.accept()

    def _submit(self, applications: list[RunningApplication]) -> bool:
        errors = self.on_add(applications)
        if errors:
            QMessageBox.warning(
                self, "Из запущенных и окон", "\n".join(errors)
            )
            return False
        return True


class SettingsDialog(QDialog):
    """Настройки интерфейса.

    Изменения применяются сразу: диалог только сообщает о переключении,
    сохранением и видимостью журнала занимается окно.
    """

    setting_changed = Signal(str, bool)

    def __init__(
        self, settings: dict[str, Any], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.setModal(True)
        self.resize(480, 320)

        main = QVBoxLayout(self)
        main.setContentsMargins(16, 16, 16, 12)
        main.setSpacing(8)

        heading = QLabel("Интерфейс")
        heading.setObjectName("settingsHeading")
        main.addWidget(heading)

        self.show_plan_checkbox = QCheckBox("Показывать панель проверки")
        self.show_plan_checkbox.setChecked(
            bool(settings.get("show_plan", True))
        )
        self.show_plan_checkbox.toggled.connect(self._on_show_plan_toggled)
        main.addWidget(self.show_plan_checkbox)

        self.show_log_checkbox = QCheckBox("Показывать журнал событий")
        self.show_log_checkbox.setChecked(bool(settings.get("show_log", True)))
        self.show_log_checkbox.toggled.connect(self._on_show_log_toggled)
        main.addWidget(self.show_log_checkbox)

        self.show_path_checkbox = QCheckBox("Показывать колонку «Путь»")
        self.show_path_checkbox.setChecked(
            bool(settings.get("show_path", False))
        )
        self.show_path_checkbox.toggled.connect(self._on_show_path_toggled)
        main.addWidget(self.show_path_checkbox)

        self.show_checkboxes_checkbox = QCheckBox(
            "Показывать колонку с галочками"
        )
        self.show_checkboxes_checkbox.setChecked(
            bool(settings.get("show_checkboxes", True))
        )
        self.show_checkboxes_checkbox.toggled.connect(
            self._on_show_checkboxes_toggled
        )
        main.addWidget(self.show_checkboxes_checkbox)

        hint = QLabel(
            "Журнал остаётся в памяти и не теряется: после включения "
            "видны события текущего сеанса. Если одна из правых панелей "
            "выключена, вторая занимает всю высоту колонки. Строку можно "
            "выбирать нажатием; колонка галочек только дублирует выбор. "
            "Действия приложения открываются кнопкой «⋯» в строке и по "
            "правому клику. Ширины колонок сохраняются сами."
        )
        hint.setObjectName("settingsHint")
        hint.setWordWrap(True)
        main.addWidget(hint)

        main.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_button = QPushButton("Закрыть")
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        main.addLayout(footer)

    def _on_show_plan_toggled(self, checked: bool) -> None:
        self.setting_changed.emit("show_plan", checked)

    def _on_show_log_toggled(self, checked: bool) -> None:
        self.setting_changed.emit("show_log", checked)

    def _on_show_path_toggled(self, checked: bool) -> None:
        self.setting_changed.emit("show_path", checked)

    def _on_show_checkboxes_toggled(self, checked: bool) -> None:
        self.setting_changed.emit("show_checkboxes", checked)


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
        self.groups: list[AppGroup] = []
        self.selected_ids: set[str] = set()
        self._rows: list[AppInfo | GroupHeader] = []

    # ------------------------------------------------------- строки таблицы

    def app_at(self, row: int) -> AppInfo | None:
        if 0 <= row < len(self._rows):
            item = self._rows[row]
            if isinstance(item, AppInfo):
                return item
        return None

    def group_at(self, row: int) -> GroupHeader | None:
        if 0 <= row < len(self._rows):
            item = self._rows[row]
            if isinstance(item, GroupHeader):
                return item
        return None

    def app_row(self, app_id: str) -> int | None:
        for row, item in enumerate(self._rows):
            if isinstance(item, AppInfo) and item.id == app_id:
                return row
        return None

    def _replace_app(self, row: int, app: AppInfo) -> None:
        """Обновить строку оптимистично, до события контроллера."""

        if 0 <= row < len(self._rows) and isinstance(self._rows[row], AppInfo):
            self._rows[row] = app
            self.apps = [
                item for item in self._rows if isinstance(item, AppInfo)
            ]

    @staticmethod
    def _signature(
        rows: list[AppInfo | GroupHeader],
    ) -> tuple[tuple[Any, ...], ...]:
        return tuple(
            ("g", row.key, row.collapsed)
            if isinstance(row, GroupHeader)
            else ("a", row.id)
            for row in rows
        )

    def _assign_rows(self, rows: list[AppInfo | GroupHeader]) -> None:
        self._rows = list(rows)
        self.apps = [item for item in rows if isinstance(item, AppInfo)]

    def _emit_all_changed(self) -> None:
        if not self._rows:
            return
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self._rows) - 1, len(HEADERS) - 1),
        )

    def set_apps(self, apps: list[AppInfo]) -> None:
        """Плоский список без групповых заголовков (тесты, отладка)."""

        self.beginResetModel()
        self.groups = []
        self._assign_rows(list(apps))
        self.endResetModel()

    def set_groups(
        self,
        groups: list[AppGroup],
        collapsed: set[str],
        selected_ids: set[str] | None = None,
    ) -> None:
        """Разложить приложения по группам с учётом свёрнутости.

        Первой строкой идёт общий заголовок «Все»: он не хранит собственных
        приложений, а объединяет остальные группы. Сброс модели очищает
        выделение и прокрутку, поэтому при неизменном составе строк
        обновляются данные на месте, без reset.
        """

        collapsed_set = set(collapsed)
        selected = set(selected_ids or ())
        self.selected_ids = selected
        rows: list[AppInfo | GroupHeader] = []
        if groups:
            all_apps = [app for group in groups for app in group.apps]
            all_header = GroupHeader(
                key=ALL_GROUP_KEY,
                label=GROUP_LABELS[ALL_GROUP_KEY],
                count=len(all_apps),
                collapsed=ALL_GROUP_KEY in collapsed_set,
                selected_count=sum(
                    1 for app in all_apps if app.id in selected
                ),
            )
            rows.append(all_header)
            if not all_header.collapsed:
                for group in groups:
                    header = GroupHeader(
                        key=group.key,
                        label=GROUP_LABELS.get(group.key, group.key),
                        count=len(group.apps),
                        collapsed=group.key in collapsed_set,
                        selected_count=sum(
                            1
                            for app in group.apps
                            if app.id in selected
                        ),
                    )
                    rows.append(header)
                    if not header.collapsed:
                        rows.extend(group.apps)

        self.groups = list(groups)
        if self._signature(rows) == self._signature(self._rows):
            self._assign_rows(rows)
            self._emit_all_changed()
            return
        self.beginResetModel()
        self._assign_rows(rows)
        self.endResetModel()

    def refresh_group_selection(self, selected_ids: set[str]) -> None:
        """Пересчитать галочки заголовков после изменения выбора."""

        self.selected_ids = set(selected_ids)
        for row, item in enumerate(self._rows):
            if not isinstance(item, GroupHeader):
                continue
            if item.key == ALL_GROUP_KEY:
                apps = [
                    app
                    for group in self.groups
                    for app in group.apps
                ]
            else:
                apps = next(
                    (
                        list(group.apps)
                        for group in self.groups
                        if group.key == item.key
                    ),
                    [],
                )
            updated = replace(
                item,
                selected_count=sum(
                    1 for app in apps if app.id in self.selected_ids
                ),
            )
            if updated == item:
                continue
            self._rows[row] = updated
            index = self.index(row, 0)
            self.dataChanged.emit(
                index,
                self.index(row, len(HEADERS) - 1),
                [],
            )

    def update_apps(self, apps: list[AppInfo]) -> None:
        """Обновить данные без сброса модели, если порядок строк тот же.

        Для сгруппированного списка порядок зависит от статусов и поиска,
        поэтому там всегда используется ``set_groups``.
        """

        if self.groups or [app.id for app in apps] != [
            app.id for app in self.apps
        ]:
            self.set_apps(apps)
            return
        self._assign_rows(list(apps))
        self._emit_all_changed()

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
        """Перерисовать галочки пачки строк одним сигналом (протяжка)."""

        rows = [
            row for app_id in app_ids if (row := self.app_row(app_id)) is not None
        ]
        if not rows:
            return
        self.dataChanged.emit(
            self.index(min(rows), COLUMN_CHECK),
            self.index(max(rows), COLUMN_CHECK),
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
        """Запомнить запущенные. True — набор изменился.

        Перекладывать строки по группам должна вызывающая сторона: модель
        не знает, когда снимок процессов готов.
        """

        if running_ids == self.running_ids:
            return False
        self.running_ids = set(running_ids)
        if not self._rows:
            return True
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self._rows) - 1, len(HEADERS) - 1),
            [
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.ForegroundRole,
                Qt.ItemDataRole.ToolTipRole,
                RUNNING_ROLE,
            ],
        )
        return True

    # ------------------------------------------------------------ модель

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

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
            if role == Qt.ItemDataRole.DisplayRole:
                return HEADERS[section]
            if role == Qt.ItemDataRole.ToolTipRole:
                return HEADER_TOOLTIPS.get(section)
        return None

    def data(
        self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None

        item = self._rows[index.row()]
        column = index.column()

        if isinstance(item, GroupHeader):
            if role == GROUP_ROLE:
                return item
            if role == Qt.ItemDataRole.DisplayRole:
                return item.text if column == 0 else None
            if role == Qt.ItemDataRole.CheckStateRole:
                return item.check_state
            if role == Qt.ItemDataRole.ToolTipRole:
                action = "развернуть" if item.collapsed else "свернуть"
                return (
                    f"{item.label}: {item.count}. Чекбокс — выбрать все "
                    f"приложения; щелчок по строке — {action}."
                )
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(
                    Qt.AlignmentFlag.AlignLeft
                    | Qt.AlignmentFlag.AlignVCenter
                )
            return None

        app = item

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
            if app.protected:
                return QColor("#8a5a00")
            if app.id in self.running_ids:
                return QColor("#1a7f37")
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        app = self.app_at(index.row())
        if app is None:
            # Строка-заголовок группы: клик обрабатывает представление.
            return Qt.ItemFlag.ItemIsEnabled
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
    """Иконки «Состояние» и кнопка меню «⋯» в ячейках строки.

    «Состояние» — активные статусы по центру ячейки; «⋯» — одна кнопка
    меню действий, приглушённая без наведения. Геометрию иконок использует
    и представление для hit-testing, поэтому она в одном месте.
    """

    def __init__(self, view: "AppTableView") -> None:
        super().__init__(view)
        self.view = view
        self.hover_row = -1
        self.hover_action: str | None = None

    def set_hover(self, row: int, action_key: str | None) -> None:
        if row == self.hover_row and action_key == self.hover_action:
            return
        old = self.hover_row
        self.hover_row = row
        self.hover_action = action_key
        for changed in {old, row}:
            if changed < 0:
                continue
            self.view.viewport().update(self._row_rect(changed))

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
        if isinstance(index.data(GROUP_ROLE), GroupHeader):
            return QSize(0, GROUP_ROW_HEIGHT)
        if index.column() == COLUMN_CHECK:
            return QSize(
                max(CHECK_COLUMN_WIDTH, base.width()), base.height()
            )
        if index.column() == COLUMN_STATUS:
            count = len(self.row_actions(index))
            return QSize(icon_column_width(count), base.height())
        if index.column() == COLUMN_NAME:
            return QSize(
                base.width() + MORE_BUTTON_WIDTH, base.height()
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

    def _paint_check_indicator(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        """Галочка строки на одной вертикали с галочкой категории.

        Штатный QStyledItemDelegate прижимает индикатор влево и не знает
        о групповых галочках. Рисуем сами, сохраняя оформление QSS и
        состояние.
        """

        box = QRect(
            option.rect.left() + CHECK_BOX_LEFT,
            option.rect.top()
            + (option.rect.height() - CHECK_BOX_SIZE) // 2,
            CHECK_BOX_SIZE,
            CHECK_BOX_SIZE,
        )

        opt = QStyleOptionViewItem(option)
        opt.rect = box
        opt.state |= QStyle.StateFlag.State_Enabled
        checked = (
            index.data(Qt.ItemDataRole.CheckStateRole)
            == Qt.CheckState.Checked
        )
        opt.state |= (
            QStyle.StateFlag.State_On
            if checked
            else QStyle.StateFlag.State_Off
        )
        self.view.style().drawPrimitive(
            QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck,
            opt,
            painter,
            self.view,
        )

    def _last_visible_column(self) -> int:
        """Последняя видимая реальная колонка перед заполнителем."""

        for column in range(COLUMN_FILLER - 1, -1, -1):
            if not self.view.isColumnHidden(column):
                return column
        return COLUMN_FILLER

    def _paint_separator(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        """Бледная граница справа от ячейки: столбцы визуально разделены.

        У последней видимой колонки линии в строках нет: дальше идёт
        колонка-заполнитель, и граница выглядела бы обрывом таблицы. В
        заголовке она остаётся, чтобы ширину всё ещё можно было тянуть.
        """

        if index.column() >= COLUMN_FILLER:
            return
        if index.column() == self._last_visible_column():
            return
        painter.save()
        painter.setPen(QColor(GRID_LINE))
        x = option.rect.right()
        painter.drawLine(x, option.rect.top(), x, option.rect.bottom())
        painter.restore()

    def group_check_rect(self, rect: QRect) -> QRect:
        """Квадрат галочки категории — на вертикали галочек строк."""

        return QRect(
            rect.left() + CHECK_BOX_LEFT,
            rect.top() + (rect.height() - CHECK_BOX_SIZE) // 2,
            CHECK_BOX_SIZE,
            CHECK_BOX_SIZE,
        )

    def group_check_at(self, index: QModelIndex, point: Any) -> bool:
        header = index.data(GROUP_ROLE)
        if not isinstance(header, GroupHeader):
            return False
        rect = self.view.visualRect(
            self.view.model().index(index.row(), 0)
        )
        return self.group_check_rect(rect).contains(point)

    def _paint_group_header(
        self, painter: QPainter, option: Any, header: GroupHeader
    ) -> None:
        """Строка-заголовок: фон, шеврон, галочка, название и счётчик."""

        rect = option.rect
        painter.save()
        painter.fillRect(rect, QColor(GROUP_BG))
        painter.setPen(QColor(GRID_LINE))
        painter.drawLine(
            rect.left(), rect.bottom(), rect.right(), rect.bottom()
        )

        # Шеврон сразу слева от галочки: сама галочка стоит на вертикали
        # галочек строк, поэтому у заголовка она ближе к левому краю.
        icon_rect = QRect(
            rect.left() + GROUP_CHEVRON_LEFT,
            rect.top() + (rect.height() - GROUP_CHEVRON_SIZE) // 2,
            GROUP_CHEVRON_SIZE,
            GROUP_CHEVRON_SIZE,
        )
        painter.save()
        painter.translate(icon_rect.center())
        if header.collapsed:
            painter.rotate(-90)
        painter.drawPixmap(
            QRect(
                -GROUP_CHEVRON_SIZE // 2,
                -GROUP_CHEVRON_SIZE // 2,
                GROUP_CHEVRON_SIZE,
                GROUP_CHEVRON_SIZE,
            ),
            icons.pixmap("chevron", GROUP_MUTED, GROUP_CHEVRON_SIZE),
        )
        painter.restore()

        box = self.group_check_rect(rect)
        check_option = QStyleOptionViewItem(option)
        check_option.rect = box
        check_option.state |= QStyle.StateFlag.State_Enabled
        state = header.check_state
        if state == Qt.CheckState.Checked:
            check_option.state |= QStyle.StateFlag.State_On
        elif state == Qt.CheckState.Unchecked:
            check_option.state |= QStyle.StateFlag.State_Off
        else:
            check_option.state |= QStyle.StateFlag.State_NoChange
        self.view.style().drawPrimitive(
            QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck,
            check_option,
            painter,
            self.view,
        )
        if state == Qt.CheckState.PartiallyChecked:
            # Частичный выбор не должен выглядеть как полный: своя,
            # приглушённая черта вместо зелёной галочки.
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(GROUP_PARTIAL_LINE))
            dash = QRect(
                box.left() + 4,
                box.center().y() - 1,
                box.width() - 8,
                3,
            )
            painter.drawRoundedRect(dash, 1, 1)
            painter.restore()

        font = option.font
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(
            QColor(GROUP_MUTED if header.collapsed else GROUP_TEXT)
        )
        text_left = box.right() + 8
        text_rect = rect.adjusted(text_left - rect.left(), 0, -8, 0)
        badge_text = str(header.count)
        badge_font = QFont(option.font)
        badge_font.setBold(False)
        badge_font.setPointSizeF(max(7.5, badge_font.pointSizeF() - 1.5))
        badge_metrics = QFontMetrics(badge_font)
        badge_width = (
            badge_metrics.horizontalAdvance(badge_text)
            + GROUP_BADGE_PADDING * 2
        )
        available = text_rect.width() - badge_width - GROUP_BADGE_GAP
        label = painter.fontMetrics().elidedText(
            header.label, Qt.TextElideMode.ElideRight, max(available, 0)
        )
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            label,
        )

        label_width = painter.fontMetrics().horizontalAdvance(label)
        badge = QRect(
            text_rect.left() + label_width + GROUP_BADGE_GAP,
            rect.center().y() - GROUP_BADGE_HEIGHT // 2,
            badge_width,
            GROUP_BADGE_HEIGHT,
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(GROUP_BADGE_BG))
        painter.drawRoundedRect(badge, GROUP_BADGE_HEIGHT // 2, GROUP_BADGE_HEIGHT // 2)
        painter.setFont(badge_font)
        painter.setPen(QColor(GROUP_BADGE_TEXT))
        painter.drawText(
            badge,
            int(Qt.AlignmentFlag.AlignCenter),
            badge_text,
        )
        painter.restore()
        painter.restore()

    def _paint_more_dots(
        self, painter: QPainter, index: QModelIndex
    ) -> None:
        """Три точки в правом краю названия; ярче у выбранной/наведённой строки."""

        app = index.data(APP_ROLE)
        if not isinstance(app, AppInfo):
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
        """Название с запасом справа под кнопку «•••»."""

        text_option = QStyleOptionViewItem(option)
        text_option.rect = option.rect.adjusted(0, 0, -MORE_BUTTON_WIDTH, 0)
        super().paint(painter, text_option, index)
        self._paint_more_dots(painter, index)

    def paint(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        header = index.data(GROUP_ROLE)
        if isinstance(header, GroupHeader):
            self._paint_group_header(painter, option, header)
            return

        app = index.data(APP_ROLE)
        selected = bool(index.data(SELECTED_ROLE))
        hovered = self.hover_row == index.row()

        # Подсветка — на всю строку, а не только на ячейку «Статусы».
        if selected:
            painter.fillRect(option.rect, QColor(SELECTION_BG))
        elif hovered:
            painter.fillRect(option.rect, QColor(HOVER_ROW_BG))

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
                painter.drawRoundedRect(hit.adjusted(0, 4, 0, -4), 4, 4)
            icon_rect = QRect(
                hit.center().x() - ACTION_ICON_SIZE // 2,
                hit.center().y() - ACTION_ICON_SIZE // 2,
                ACTION_ICON_SIZE,
                ACTION_ICON_SIZE,
            )
            painter.drawPixmap(
                icon_rect.topLeft(),
                icons.pixmap(action.icon, color, ACTION_ICON_SIZE),
            )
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
    rows_range_toggled = Signal(list, bool)  # Shift+клик: id, состояние
    row_menu_requested = Signal(str, QPoint, str)  # id, точка, источник
    group_toggled = Signal(str)  # ключ группы: свернуть/развернуть
    group_check_toggled = Signal(str)  # ключ группы: галочка категории

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.app_delegate = AppItemDelegate(self)
        self.setItemDelegate(self.app_delegate)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        # Заглушка пустого списка или пустого результата поиска. Живёт поверх
        # viewport и не перехватывает мышь.
        self.empty_label = QLabel(self.viewport())
        self.empty_label.setObjectName("emptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.empty_label.hide()
        # Протяжка с зажатой ЛКМ: запоминаем целевое состояние первого
        # нажатия и дальше не переключаем, а выставляем его же.
        self._drag_active = False
        self._drag_target = False
        self._drag_last_row: int | None = None
        # Якорь Shift+клика: id последней строки, по которой щёлкнули без
        # Shift. Храним id, а не номер: после перестройки групп строки
        # переезжают.
        self._anchor_id: str | None = None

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

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._place_empty_label()

    def mouseMoveEvent(self, event: Any) -> None:
        position = event.position().toPoint()
        index, action = self._index_action(position)
        if isinstance(
            index.data(GROUP_ROLE) if index.isValid() else None, GroupHeader
        ):
            self.app_delegate.set_hover(-1, None)
        else:
            self.app_delegate.set_hover(
                index.row() if index.isValid() else -1,
                action.key if action is not None else None,
            )
        if (
            self._drag_active
            and event.buttons() & Qt.MouseButton.LeftButton
            and index.isValid()
        ):
            # Быстрое движение мыши Qt может проредить: события приходят
            # не на каждую строку. Поэтому обрабатываем весь путь между
            # прошлой и текущей строкой, а не только точку под курсором.
            self._drag_to_row(index.row())
        super().mouseMoveEvent(event)

    def _drag_to_row(self, row: int) -> None:
        model = self.model()
        last = self._drag_last_row
        if last is None or last == row or model is None:
            self._drag_last_row = row
            return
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

    def _begin_row_toggle(
        self, index: QModelIndex, app: AppInfo
    ) -> None:
        """Начать клик/протяжку: первая строка задаёт целевое состояние."""

        target = not bool(index.data(SELECTED_ROLE))
        # setCurrentIndex() прокручивает таблицу к строке, и место под
        # курсором «уезжает»: при протяжке это сбивает выбор. Возвращаем
        # прокрутку на место — строка и так видна, по ней только что нажали.
        scroll = self.verticalScrollBar().value()
        self.setCurrentIndex(index)
        if self.verticalScrollBar().value() != scroll:
            self.verticalScrollBar().setValue(scroll)
        self._anchor_id = app.id
        self._drag_active = True
        self._drag_target = target
        self._drag_last_row = index.row()
        self.row_toggled.emit(app.id)

    def _shift_range(self, index: QModelIndex, modifiers: Any) -> bool:
        """Shift+клик: выставить диапазон от якоря до текущей строки.

        Целевое состояние берётся у строки-якоря: если её только что
        отметили, диапазон тоже отмечается. Строки-заголовки и занятые
        приложения пропускаются.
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
        self.setCurrentIndex(index)
        return True

    def mousePressEvent(self, event: Any) -> None:
        # Пока открыт редактор имени, клик только завершает редактирование:
        # иначе он ещё и переключал бы выбор строки.
        if self.state() == QAbstractItemView.State.EditingState:
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            index = self.indexAt(position)
            header = index.data(GROUP_ROLE) if index.isValid() else None
            if isinstance(header, GroupHeader):
                # Галочка категории — только по своему квадрату; остальная
                # строка по-прежнему сворачивает и разворачивает группу.
                if self.app_delegate.group_check_at(index, position):
                    self.group_check_toggled.emit(header.key)
                else:
                    self.group_toggled.emit(header.key)
                return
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
                self.setCurrentIndex(index)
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
                self._begin_row_toggle(index, app)
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._drag_active
        ):
            self._drag_active = False
            self._drag_last_row = None
            return
        super().mouseReleaseEvent(event)


class App(QMainWindow):
    """Основное окно Qt: поиск, таблица, ПУСК и журнал."""

    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.controller = controller
        self.visible_ids: list[str] = []
        self.collapsed_groups: set[str] = set()
        self._undo_stack: list[StatusSnapshot] = []
        self._redo_stack: list[StatusSnapshot] = []
        self._last_snapshot: ProcessSnapshot | None = None

        self.setWindowTitle("App Opener")
        self.resize(880, 700)
        self.setMinimumSize(680, 520)

        self._build_ui()
        application = QApplication.instance()
        if application is not None:
            # Клик мимо поиска снимает с него фокус: обычные QLabel/QFrame
            # фокус не забирают, и поле оставалось активным.
            application.installEventFilter(self)
        self._restore_geometry()
        self._apply_theme()
        self._apply_ui_settings()
        self._update_counts()
        self._update_history_buttons()

        self.controller.start()
        self._set_busy(self.controller.busy)
        self._update_plan_panel()
        self._update_refresh_tooltip()

        self.event_timer = QTimer(self)
        self.event_timer.setInterval(100)
        self.event_timer.timeout.connect(self._poll_events)
        self.event_timer.start()

        self.snapshot_timer = QTimer(self)
        self.snapshot_timer.setInterval(3000)
        self.snapshot_timer.timeout.connect(self._refresh_statuses)
        self.snapshot_timer.start()

    # ------------------------------------------------------------ построение

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("central")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        # Верхняя строка: история, поиск по центру, обновление/добавление,
        # настройки у правого края. Все элементы одной высоты.
        top = QHBoxLayout()
        top.setSpacing(10)

        self.history_back = round_icon_button(
            icons.icon(
                "undo", ICON_TEXT, disabled_color=ICON_DISABLED
            ),
            "Отменить последнее изменение статусов (Ctrl+Z)",
        )
        self.history_back.clicked.connect(self._on_history_back)
        self.history_forward = round_icon_button(
            icons.icon(
                "redo", ICON_TEXT, disabled_color=ICON_DISABLED
            ),
            "Повторить отменённое изменение (Ctrl+Y)",
        )
        self.history_forward.clicked.connect(self._on_history_forward)
        top.addWidget(IconPlaque([self.history_back, self.history_forward]))
        top.addStretch(1)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("searchField")
        self.search_edit.setPlaceholderText("Поиск по названию")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFixedWidth(SEARCH_FIELD_WIDTH)
        self.search_edit.setFixedHeight(PLAQUE_HEIGHT)
        self.search_edit.textChanged.connect(self._on_search)
        self.search_edit.installEventFilter(self)
        top.addWidget(self.search_edit)

        self.refresh_button = round_icon_button(
            icons.icon(
                "refresh", ICON_TEXT, disabled_color=ICON_DISABLED
            ),
            "Обновить список",
        )
        self.refresh_button.clicked.connect(self._on_refresh)

        self.add_button = round_icon_button(
            icons.icon(
                "plus", ICON_TEXT, disabled_color=ICON_DISABLED
            ),
            "Добавить приложение",
        )
        self.add_button.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup
        )
        self.add_menu = QMenu(self.add_button)
        self.add_manual_action = self.add_menu.addAction("Вручную…")
        self.add_manual_action.triggered.connect(self._on_add_app)
        self.add_running_action = self.add_menu.addAction("Из запущенных…")
        self.add_running_action.triggered.connect(self._on_add_running)
        self.add_button.setMenu(self.add_menu)
        top.addWidget(IconPlaque([self.refresh_button, self.add_button]))
        top.addStretch(1)

        self.settings_button = QToolButton()
        self.settings_button.setObjectName("settingsButton")
        self.settings_button.setIcon(icons.icon("settings", ICON_TEXT))
        self.settings_button.setIconSize(QSize(17, 17))
        self.settings_button.setFixedSize(PLAQUE_HEIGHT, PLAQUE_HEIGHT)
        self.settings_button.setToolTip("Настройки")
        self.settings_button.clicked.connect(self._on_settings)
        top.addWidget(self.settings_button)

        layout.addLayout(top)

        # Вторая строка: ПУСК / СТОП / «Снять выбор» и число отмеченных
        # в одной капсуле. Счётчик — не кнопка, а подпись с плашкой числа.
        command = QFrame()
        command.setObjectName("commandPlaque")
        command.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        command.setFixedHeight(COMMAND_PLAQUE_HEIGHT)
        command_layout = QHBoxLayout(command)
        command_layout.setContentsMargins(3, 3, 3, 3)
        command_layout.setSpacing(2)

        self.start_button = QPushButton("ПУСК")
        self.start_button.setObjectName("primaryPill")
        self.start_button.setIcon(icons.icon("play", "#ffffff", 14))
        self.start_button.setIconSize(QSize(14, 14))
        self.start_button.setFixedHeight(COMMAND_BUTTON_HEIGHT)
        self.start_button.clicked.connect(self._on_start)
        command_layout.addWidget(self.start_button)

        self.stop_button = QPushButton("СТОП")
        self.stop_button.setObjectName("ghostPill")
        self.stop_button.setIcon(
            icons.icon(
                "stop", ICON_TEXT, 14, disabled_color=ICON_DISABLED
            )
        )
        self.stop_button.setIconSize(QSize(14, 14))
        self.stop_button.setFixedHeight(COMMAND_BUTTON_HEIGHT)
        self.stop_button.setToolTip(
            "Отметьте запущенные приложения для закрытия"
        )
        self.stop_button.clicked.connect(self._on_stop)
        command_layout.addWidget(self.stop_button)

        self.clear_selection_button = QPushButton("Снять выбор")
        self.clear_selection_button.setObjectName("ghostPill")
        self.clear_selection_button.setFixedHeight(COMMAND_BUTTON_HEIGHT)
        self.clear_selection_button.setToolTip("Снять выбор")
        self.clear_selection_button.clicked.connect(
            self._on_clear_selection
        )
        command_layout.addWidget(self.clear_selection_button)

        divider = QFrame()
        divider.setObjectName("commandDivider")
        divider.setFixedSize(1, 20)
        command_layout.addSpacing(6)
        command_layout.addWidget(divider)
        command_layout.addSpacing(6)

        self.selected_caption = QLabel("Выбрано")
        self.selected_caption.setObjectName("countCaption")
        command_layout.addWidget(self.selected_caption)

        self.selected_count = QLabel("0")
        self.selected_count.setObjectName("countBadge")
        self.selected_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.selected_count.setFixedHeight(22)
        self.selected_count.setMinimumWidth(28)
        command_layout.addWidget(self.selected_count)

        actions = QHBoxLayout()
        actions.setSpacing(0)
        actions.addWidget(command)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.body_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.body_splitter.setChildrenCollapsible(False)

        self.table = AppTableView()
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
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.action_triggered.connect(self._on_row_action)
        self.table.row_toggled.connect(self._on_row_toggled)
        self.table.rows_dragged.connect(self._on_rows_dragged)
        self.table.rows_range_toggled.connect(self._on_rows_range_toggled)
        self.table.row_menu_requested.connect(self._on_row_menu)
        self.table.group_toggled.connect(self._on_group_toggled)
        self.table.group_check_toggled.connect(
            self._on_group_check_toggled
        )

        self.model = AppTableModel(self.controller, self)
        self.table.setModel(self.model)
        self.model.dataChanged.connect(self._on_model_data_changed)
        self.model.modelReset.connect(self._on_model_reset)
        self.model.rename_finished.connect(self._on_rename_finished)

        header = self.table.horizontalHeader()
        # Все столбцы можно перетаскивать; стартовые ширины задаются
        # настройками или значениями по умолчанию.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        # Пустая колонка-заполнитель: таблица занимает всю ширину, а ширины
        # настоящих колонок остаются такими, какими их выставил пользователь.
        header.setSectionResizeMode(
            COLUMN_FILLER, QHeaderView.ResizeMode.Stretch
        )
        header.setStretchLastSection(False)

        self._applying_column_widths = False
        self._column_save_timer = QTimer(self)
        self._column_save_timer.setSingleShot(True)
        self._column_save_timer.setInterval(COLUMN_WIDTH_SAVE_DELAY_MS)
        self._column_save_timer.timeout.connect(self._save_column_widths)
        header.sectionResized.connect(self._on_section_resized)
        self.apply_saved_column_widths()

        # Правая колонка: сверху «Проверка», снизу «Журнал», равные по
        # высоте. Обе границы (таблица / колонка и проверка / журнал)
        # перетаскиваются; соотношения запоминаются в settings.json.
        self.side_splitter = QSplitter(Qt.Orientation.Vertical)
        self.side_splitter.setChildrenCollapsible(False)
        self.side_splitter.addWidget(self._build_plan_panel())

        log_box = QGroupBox("Журнал")
        log_box.setObjectName("logBox")
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(8, 8, 8, 8)
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumBlockCount(2000)
        log_layout.addWidget(self.log_text)
        self.log_box = log_box
        self._side_sizes: list[int] | None = None
        self._side_width: int | None = None
        self.side_splitter.addWidget(log_box)
        self.side_splitter.setStretchFactor(0, 1)
        self.side_splitter.setStretchFactor(1, 1)
        self.side_splitter.setSizes(list(SIDE_DEFAULT_SIZES))

        self.body_splitter.addWidget(self.table)
        self.body_splitter.addWidget(self.side_splitter)
        self.body_splitter.setStretchFactor(0, 1)
        self.body_splitter.setStretchFactor(1, 0)
        self.body_splitter.setSizes(list(BODY_DEFAULT_SIZES))
        layout.addWidget(self.body_splitter, 1)

        self.setCentralWidget(central)

        self._install_shortcuts()

        self.plan_timer = QTimer(self)
        self.plan_timer.setSingleShot(True)
        self.plan_timer.setInterval(PLAN_UPDATE_DELAY_MS)
        self.plan_timer.timeout.connect(self._update_plan_panel)

    def _build_plan_panel(self) -> QGroupBox:
        """Панель «Проверка»: сценарии ПУСК и СТОП одним прокручиваемым текстом."""

        box = QGroupBox(PLAN_PANEL_TITLE)
        box.setObjectName("planBox")
        box.setToolTip(
            "Что произойдёт при ПУСКЕ и СТОПЕ: защищённые приложения "
            "не закрываются"
        )
        layout = QVBoxLayout(box)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(0)

        self.plan_view = QTextBrowser()
        self.plan_view.setObjectName("planView")
        self.plan_view.setFrameShape(QFrame.Shape.NoFrame)
        self.plan_view.setOpenExternalLinks(False)
        self.plan_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plan_view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.plan_view.setWordWrapMode(
            QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere
        )
        layout.addWidget(self.plan_view)

        box.setMinimumWidth(180)
        self.plan_box = box
        return box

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

        search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        search_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        search_shortcut.activated.connect(self._focus_search)
        self.window_shortcuts = [search_shortcut]

    def _focus_search(self) -> None:
        """Ctrl+F: фокус в поле поиска с выделением запроса."""

        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def eventFilter(self, watched: Any, event: Any) -> bool:
        """Esc в поиске и снятие фокуса кликом мимо поля."""

        if (
            watched is self.search_edit
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
        ):
            if self.search_edit.text():
                self.search_edit.clear()
            self.table.setFocus()
            return True

        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and self.isVisible()
            and self.search_edit.hasFocus()
            and (watched is self or self.isAncestorOf(watched))
            and watched is not self.search_edit
            and not self.search_edit.isAncestorOf(watched)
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
        """Ctrl+A: отметить все строки, прошедшие поиск."""

        if self.controller.busy or not self.visible_ids:
            return
        if not self.controller.select_all(list(self.visible_ids)):
            self._log("Не удалось изменить выбор приложений.")
            return
        self._refresh_selection_views()

    def _shortcut_clear_selection(self) -> None:
        """Esc: снять выбор со всех приложений."""

        self._on_clear_selection()

    def _toggle_selected_status(self, key: str) -> None:
        app = self._current_app()
        if app is None:
            return
        if key == "locked" and app.protected:
            self._log(f"{app.name}: защиту снять нельзя")
            return
        self._set_app_status(app.id, key, not bool(getattr(app, key)))

    def _apply_theme(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        app.setStyle("Fusion")
        check_icon = (ASSETS_DIR / "check.svg").as_posix()
        stylesheet = """
            QWidget {
                font-family: "Segoe UI";
                font-size: 10pt;
                color: #24292f;
            }
            QMainWindow, QWidget#central, QStatusBar {
                background: #f6f8fa;
            }
            QLineEdit {
                background: #ffffff;
                border: 1px solid #d8dee4;
                border-radius: 5px;
                padding: 4px 8px;
                min-height: 20px;
            }
            QLineEdit:focus {
                border-color: #0969da;
            }
            QLineEdit#searchField {
                border-radius: 18px;
                padding: 0 14px;
                min-height: 34px;
            }
            QLineEdit#inlineRenameEditor {
                border: 1px solid #0969da;
                border-radius: 2px;
                padding: 0 4px;
                min-height: 0;
            }
            QPushButton, QToolButton {
                background: #ffffff;
                border: 1px solid #d0d7de;
                border-radius: 5px;
                padding: 4px 12px;
                min-height: 20px;
            }
            QPushButton:hover, QToolButton:hover {
                background: #f3f4f6;
                border-color: #afb8c1;
            }
            QPushButton:pressed, QToolButton:pressed {
                background: #ebecf0;
            }
            QFrame#iconPlaque {
                background: #eceff3;
                border: none;
                border-radius: 18px;
            }
            QToolButton#roundIconButton {
                background: transparent;
                border: none;
                border-radius: 15px;
                padding: 0;
            }
            QToolButton#roundIconButton:hover {
                background: #e1e6ec;
            }
            QToolButton#roundIconButton:pressed {
                background: #d6dde5;
            }
            QToolButton#roundIconButton:disabled {
                background: transparent;
            }
            QToolButton#settingsButton {
                background: transparent;
                border: none;
                border-radius: 18px;
                padding: 0;
            }
            QToolButton#settingsButton:hover {
                background: #e1e6ec;
            }
            QToolButton#settingsButton:pressed {
                background: #d6dde5;
            }
            QLabel#settingsHeading {
                font-weight: 600;
            }
            QLabel#settingsHint {
                color: #57606a;
            }
            QLabel#emptyState {
                color: #8c959f;
                font-size: 11pt;
            }
            QPushButton:disabled, QToolButton:disabled {
                color: #8c959f;
                background: #f6f8fa;
                border-color: #e1e4e8;
            }
            QFrame#commandPlaque {
                background: #eceff3;
                border: none;
                border-radius: 20px;
            }
            QFrame#commandDivider {
                background: #d6dde5;
                border: none;
            }
            QPushButton#primaryPill {
                background: #1f883d;
                border: none;
                border-radius: 16px;
                color: #ffffff;
                padding: 0 16px;
                font-weight: 600;
            }
            QPushButton#primaryPill:hover {
                background: #1a7f37;
            }
            QPushButton#primaryPill:pressed {
                background: #166a2f;
            }
            QPushButton#primaryPill:disabled {
                background: #a7d8b2;
                color: #ffffff;
            }
            QPushButton#ghostPill {
                background: transparent;
                border: none;
                border-radius: 16px;
                color: #24292f;
                padding: 0 12px;
            }
            QPushButton#ghostPill:hover {
                background: #e1e6ec;
            }
            QPushButton#ghostPill:pressed {
                background: #d6dde5;
            }
            QPushButton#ghostPill:disabled {
                background: transparent;
                color: #9aa4ae;
            }
            QLabel#countCaption {
                color: #57606a;
            }
            QLabel#countBadge {
                background: #e7f0fb;
                color: #0969da;
                border-radius: 11px;
                font-weight: 600;
                padding: 0 8px;
            }
            QTableView {
                background: #ffffff;
                border: 1px solid #d8dee4;
                border-radius: 4px;
                selection-background-color: #eaf4ff;
                selection-color: #24292f;
                outline: none;
            }
            QTableView::item {
                border: none;
                padding: 0 6px;
            }
            QTableView::item:selected {
                background: #eaf4ff;
                color: #24292f;
            }
            QTableView::indicator, QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border: 1px solid #8c959f;
                border-radius: 3px;
                background: #ffffff;
            }
            QTableView::indicator:hover, QCheckBox::indicator:hover {
                border-color: #0969da;
            }
            QTableView::indicator:checked, QCheckBox::indicator:checked {
                background: #1f883d;
                border-color: #1a7f37;
                image: url("__CHECK_ICON__");
            }
            QHeaderView::section {
                background: #f6f8fa;
                border: none;
                border-right: 1px solid #e6eaef;
                border-bottom: 1px solid #d8dee4;
                padding: 4px 6px;
                color: #57606a;
                font-weight: 600;
            }
            QGroupBox {
                border: none;
                margin-top: 2px;
                padding-top: 2px;
                color: #57606a;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 2px;
                padding: 0 2px;
            }
            QGroupBox#planBox, QGroupBox#logBox {
                background: #ffffff;
                border: 1px solid #d8dee4;
                border-radius: 6px;
            }
            QTextBrowser#planView {
                background: transparent;
                border: none;
                selection-background-color: #ddf4ff;
            }
            QPlainTextEdit {
                background: #ffffff;
                border: 1px solid #e1e4e8;
                border-radius: 4px;
                font-family: "Cascadia Mono", "Consolas", monospace;
                font-size: 9pt;
                selection-background-color: #ddf4ff;
            }
            QStatusBar {
                color: #57606a;
            }
            QStatusBar::item {
                border: none;
            }
        """
        app.setStyleSheet(stylesheet.replace("__CHECK_ICON__", check_icon))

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
            self._apply_filter(take_snapshot=True)
        elif event.kind == "result":
            self._on_result(event.payload)
        elif event.kind == "error":
            self._on_error(str(event.payload))
        elif event.kind == "log":
            self._log(str(event.payload))
        elif event.kind == "busy":
            busy = bool(event.payload)
            self._set_busy(busy)
            if not busy:
                # Событие result приходит до busy=False, поэтому снимок
                # после операции делаем здесь, когда контроллер уже свободен.
                self._refresh_running()
        elif event.kind == "app_action":
            self._on_app_action(event.payload or {})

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

    def _apply_filter(self, *, take_snapshot: bool = False) -> None:
        """Перестроить группы по поиску, запущенным и свёрнутости."""

        if take_snapshot:
            # Свежий снимок до раскладки: группы зависят от запущенных.
            self._refresh_running(regroup=False)
        current = self._current_app()
        scroll = self.table.verticalScrollBar().value()

        apps = self.controller.visible_apps(self.search_edit.text())
        groups = group_apps(apps, self.model.running_ids)
        self.visible_ids = [app.id for app in apps]
        # При поиске временно раскрываем группы, иначе найденное в свёрнутой
        # «Скрытые» выглядело бы пропавшим. Сохранённое состояние не меняем.
        effective_collapsed = set(self.collapsed_groups)
        if self.search_edit.text().strip():
            effective_collapsed.clear()
        self.model.set_groups(
            groups, effective_collapsed, set(self.controller.selected_ids)
        )
        self._apply_group_spans()
        self._update_empty_state()

        if current is not None:
            row = self.model.app_row(current.id)
            if row is not None:
                self.table.setCurrentIndex(
                    self.model.index(row, COLUMN_NAME)
                )
            else:
                self.table.setCurrentIndex(QModelIndex())
        self.table.verticalScrollBar().setValue(scroll)
        self._sync_view_selection()
        self._update_counts()
        self._update_refresh_tooltip()

    def _apply_group_spans(self) -> None:
        """Заголовок группы занимает всю ширину таблицы."""

        self.table.clearSpans()
        for row in range(self.model.rowCount()):
            if self.model.group_at(row) is not None:
                self.table.setSpan(row, 0, 1, self.model.columnCount())
                self.table.setRowHeight(row, GROUP_ROW_HEIGHT)

    def _update_empty_state(self) -> None:
        """Заглушка, когда таблица пуста или поиск ничего не нашёл."""

        if self.model.rowCount() > 0:
            self.table.set_empty_text("")
            return
        query = self.search_edit.text().strip()
        if query:
            text = f"Ничего не найдено по запросу «{query}»."
        elif self.controller.busy:
            text = "Обновление списка приложений…"
        else:
            text = "Список приложений пуст.\nНажмите «Обновить список»."
        self.table.set_empty_text(text)

    def _on_group_toggled(self, key: str) -> None:
        """Клик по заголовку группы: свернуть или развернуть."""

        if key not in GROUP_LABELS:
            return
        scroll = self.table.verticalScrollBar().value()
        if key in self.collapsed_groups:
            self.collapsed_groups.discard(key)
        else:
            self.collapsed_groups.add(key)
        self._save_collapsed_groups()
        self._apply_filter()
        self.table.verticalScrollBar().setValue(scroll)

    def _on_group_check_toggled(self, key: str) -> None:
        """Галочка категории: выбрать всё или снять выбранное."""

        if self.controller.busy:
            return
        if key == ALL_GROUP_KEY:
            apps = [app for group in self.model.groups for app in group.apps]
        else:
            apps = next(
                (
                    list(group.apps)
                    for group in self.model.groups
                    if group.key == key
                ),
                [],
            )
        app_ids = [app.id for app in apps]
        if not app_ids:
            return

        # Частичный выбор считается включённой галочкой: нажатие на неё
        # снимает всё выбранное в категории, а не добирает остальное.
        if any(self.controller.is_selected(app_id) for app_id in app_ids):
            changed = self.controller.clear_all(app_ids)
        else:
            changed = self.controller.select_all(app_ids)
        if not changed:
            self._log("Не удалось изменить выбор приложений категории.")
            return
        self._refresh_selection_views()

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
        """Применить сохранённые ширины или стартовые значения."""

        widths = self.controller.ui_settings().get("column_widths")
        if not isinstance(widths, dict):
            widths = {}
        # Старые настройки знали только status/name/path. После перехода на
        # ручные ширины всех колонок начинаем с умолчаний, а не с прежних
        # значений, рассчитанных автоматикой. Ширины удалённых колонок
        # (`actions`, `more`) просто не используются.
        if "check" not in widths:
            widths = {}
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

    def _on_section_resized(
        self, _section: int, _old_size: int, _new_size: int
    ) -> None:
        """Запомнить ширину, которую пользователь выставил перетаскиванием."""

        if self._applying_column_widths:
            return
        self._column_save_timer.start()

    def _save_column_widths(self) -> None:
        current = self.controller.ui_settings().get("column_widths")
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
        if widths == current:
            return
        if not self.controller.set_ui_setting("column_widths", widths):
            self._log("Не удалось сохранить ширины колонок")

    def _save_collapsed_groups(self) -> None:
        """Запомнить свёрнутость групп в settings.json."""

        value = {
            key: key in self.collapsed_groups
            for key in (ALL_GROUP_KEY, *APP_GROUP_ORDER)
        }
        if not self.controller.set_ui_setting("collapsed_groups", value):
            self._log("Не удалось сохранить состояние групп")

    def _update_counts(self) -> None:
        """Счётчик выбранных и доступность «Снять выбор»."""

        selected = self.controller.selected_count()
        self._set_selection_summary("Выбрано", selected)
        self.clear_selection_button.setEnabled(
            not self.controller.busy and selected > 0
        )
        self.clear_selection_button.setToolTip(
            f"Снять выбор с {selected}" if selected else "Снять выбор"
        )
        self._update_stop_button()
        self._schedule_plan_update()

    def _set_selection_summary(
        self, caption: str, count: int | None
    ) -> None:
        """Подпись и число в плашке; во время операции вместо числа «…»."""

        self.selected_caption.setText(caption)
        self.selected_count.setText("…" if count is None else str(count))

    # ------------------------------------------------------------ живой план

    def _schedule_plan_update(self) -> None:
        """Пересчитать план после серии кликов, но не чаще раза в ~275 мс."""

        timer = getattr(self, "plan_timer", None)
        if timer is None or self.controller.busy:
            return
        timer.start()

    def _update_plan_panel(self) -> None:
        """Показать сценарии ПУСК/СТОП; при busy состояние заморожено."""

        if self.controller.busy:
            return
        try:
            preview = self.controller.plan_preview(self._last_snapshot)
        except Exception:
            LOG.exception("Ошибка живого плана")
            return
        if preview is None:
            return

        scrollbar = self.plan_view.verticalScrollBar()
        scroll = scrollbar.value()
        self.plan_view.setHtml(plan_preview_html(preview))
        scrollbar.setValue(scroll)

    # --------------------------------------------------------- кнопка СТОП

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
        targets = self._stop_targets()
        self.stop_button.setEnabled(not busy and bool(targets))
        if not targets:
            self.stop_button.setToolTip(
                "Отметьте запущенные приложения для закрытия"
            )
            return
        count = len(targets)
        self.stop_button.setToolTip(
            "Закрыть выбранные запущенные: "
            f"{count} {_plural(count, 'приложение', 'приложения', 'приложений')}"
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
            if not self.controller.clear_all(app_ids):
                self._log("Не удалось снять выбор приложений.")
                return
            self._refresh_selection_views()
            return

        targets = apps
        if key == "locked":
            targets = [app for app in apps if not app.is_protected]
        if not targets:
            self._log("Выбранные приложения защищены системой.")
            return

        # «Все уже включено» — выключаем; иначе включаем всем: частичное
        # состояние добирается до полного, а не сбрасывается.
        value = status_aggregate(apps, key) != "all"
        snapshot = self.controller.set_apps_status(
            [app.id for app in targets], key, value
        )
        if snapshot is None:
            self._log("Не удалось изменить статусы приложений.")
            return
        if not snapshot.changed:
            self._log("Статусы уже в нужном состоянии.")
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
            f"{label}: {count} "
            f"{_plural(count, 'приложение', 'приложения', 'приложений')}"
        )
        self._push_history(snapshot)
        self._apply_filter()

    def _on_clear_selection(self) -> None:
        """«Снять выбор» и Esc: убрать все галочки."""

        if self.controller.busy:
            return
        ids = sorted(self.controller.selected_ids)
        if not ids:
            return
        if not self.controller.clear_all(ids):
            self._log("Не удалось снять выбор приложений.")
            return
        self._refresh_selection_views()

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
            self._log("Не удалось отменить изменение.")
        else:
            self._redo_stack.append(current)
            self._log("Изменение отменено.")
        self._update_history_buttons()
        self._apply_filter()

    def _on_history_forward(self) -> None:
        """Повторить откатанное изменение."""

        if self.controller.busy or not self._redo_stack:
            return
        snapshot = self._redo_stack.pop()
        current = self.controller.restore_apps_state(snapshot)
        if current is None:
            self._log("Не удалось повторить изменение.")
        else:
            self._undo_stack.append(current)
            self._log("Изменение повторено.")
        self._update_history_buttons()
        self._apply_filter()

    def _update_refresh_tooltip(self) -> None:
        """Возраст списка не занимает место — он в подсказке обновления."""

        moment = getattr(self.controller, "last_refresh_at", None)
        age = refresh_age_value(moment)
        self.refresh_button.setToolTip(
            f"Обновить список\nОбновлено {age}\n{refresh_tooltip(moment)}"
        )

    def _on_model_data_changed(
        self, _top: object = None, _bottom: object = None, roles: object = None
    ) -> None:
        self._update_counts()
        if not roles or Qt.ItemDataRole.CheckStateRole in roles:
            self._sync_view_selection()

    def _on_model_reset(self) -> None:
        self.table.app_delegate.set_hover(-1, None)
        self._sync_view_selection()

    def _on_search(self, _text: str) -> None:
        self._apply_filter()

    # ------------------------------------------------------- выбор строки

    def _on_row_toggled(self, app_id: str) -> None:
        """Клик по строке: переключить выбор без перезагрузки списка."""

        if self.controller.busy:
            return
        if not self.controller.toggle(app_id):
            self._log("Не удалось изменить выбор приложения.")
            return
        self._refresh_selection_views()

    def _refresh_selection_views(self) -> None:
        """Перерисовать галочки строк и категорий после смены выбора."""

        self.model.refresh_checks(self.visible_ids)
        self.model.refresh_group_selection(
            set(self.controller.selected_ids)
        )
        self._sync_view_selection()
        self._update_counts()

    def _on_rows_dragged(self, app_ids: list[str], target: bool) -> None:
        """Протяжка: выставить одинаковое состояние пачке строк за раз."""

        if self.controller.busy or not app_ids:
            return
        if target:
            changed = self.controller.select_all(app_ids)
        else:
            changed = self.controller.clear_all(app_ids)
        if not changed:
            self._log("Не удалось изменить выбор приложений.")
            return
        self._refresh_selection_views()

    def _on_rows_range_toggled(self, app_ids: list[str], target: bool) -> None:
        """Shift+клик: выставить одинаковое состояние диапазону строк."""

        if self.controller.busy or not app_ids:
            return
        if target:
            changed = self.controller.select_all(app_ids)
        else:
            changed = self.controller.clear_all(app_ids)
        if not changed:
            self._log("Не удалось изменить выбор приложений.")
            return
        self._refresh_selection_views()

    def _set_app_status(self, app_id: str, key: str, value: bool) -> None:
        snapshot = self.controller.set_apps_status([app_id], key, value)
        if snapshot is None:
            self._log("Не удалось изменить статус приложения.")
            return
        self._push_history(snapshot)
        self._apply_filter()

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
            self._log(f"Название сброшено: {new_name}")
        else:
            self._log(f"Переименовано: {old_name} → {new_name}")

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

    def _build_menu(self, targets: list[AppInfo]) -> QMenu:
        """Собрать меню: заголовок с адресатом и действия."""

        menu = QMenu(self.table)
        single = len(targets) == 1
        if single:
            app = targets[0]
            header = app.name
            actions = app_row_actions(app, app.id in self.model.running_ids)
        else:
            header = f"Выделенные приложения: {len(targets)}"
            actions = mass_row_actions(targets, self.model.running_ids)
        menu.addSection(header)

        app_ids = [app.id for app in targets]
        added = 0
        for action in actions:
            if added and (
                action.destructive
                or action.key in ("favorite", "clear_selection")
            ):
                menu.addSeparator()
            color = action.color or (
                ICON_DANGER if action.destructive else ICON_TEXT
            )
            entry = menu.addAction(
                icons.icon(action.icon, color), action.tooltip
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
                self._log(f"{app.name}: защиту снять нельзя")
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
            self._log(f"{app.name}: папка не найдена — {folder}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._log(f"{app.name}: не удалось открыть папку")

    def _launch_app(self, app: AppInfo) -> None:
        if not self.controller.launch_one(app.id):
            self._log(f"{app.name}: запуск уже выполняется")

    def _close_app(self, app: AppInfo) -> None:
        if app.is_protected:
            self._log(f"{app.name}: приложение защищено от закрытия")
            return
        if not self.controller.close_one(app.id):
            self._log(f"{app.name}: закрытие уже выполняется")

    def _remove_app(self, app: AppInfo) -> None:
        if self.controller.busy:
            return
        if app.source != "manual" or app.is_protected:
            return

        answer = QMessageBox.question(
            self,
            "Удалить из списка",
            f"Удалить «{app.name}» из списка?\n\n"
            "Запись будет удалена из apps.json, запущенное приложение — "
            "закрыто. Автопоиск её не восстановит: вернуть можно только "
            "ручным добавлением.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not self.controller.remove_manual_app(app.id):
            self._log(f"Не удалось удалить: {app.name}")

    # --------------------------------------------------------------- действия

    def _on_add_app(self) -> None:
        if self.controller.busy:
            return

        target, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Добавить приложение",
            "",
            "Программы (*.exe)",
        )
        if not target:
            return

        existing = self.controller.find_by_target(target)
        if existing is not None:
            QMessageBox.information(
                self,
                "Добавить приложение",
                f"«{existing.name}» уже есть в списке.",
            )
            return

        title = display_name(target)
        try:
            self.controller.add_manual_app(title, target)
        except ManualAppError as error:
            QMessageBox.critical(self, "Добавить приложение", str(error))
            return

        self._log("Добавлено: " + title)

    def _on_add_running(self) -> None:
        if self.controller.busy:
            return

        try:
            running = self.controller.running_applications()
        except Exception as error:
            LOG.exception("Ошибка чтения запущенных приложений и окон")
            QMessageBox.critical(self, "Из запущенных и окон", str(error))
            return

        if not running:
            QMessageBox.information(
                self,
                "Из запущенных и окон",
                "Подходящих запущенных приложений и окон не найдено.",
            )
            return

        def add(applications: list[RunningApplication]) -> list[str]:
            added, errors = self.controller.add_running_apps(applications)
            if added:
                self._log(
                    "Добавлено из запущенных и окон: " + ", ".join(added)
                )
            return errors

        dialog = RunningAppsDialog(
            self,
            self.controller.running_applications,
            self.controller.is_listed,
            add,
        )
        dialog.exec()

    def _on_refresh(self) -> None:
        if self.controller.load_apps(force=True):
            self.refresh_button.setToolTip("Обновление списка…")

    def _on_start(self) -> None:
        if self.controller.busy:
            return
        if not self.controller.apps:
            QMessageBox.information(
                self, "ПУСК", "Список приложений пока пуст."
            )
            return

        if not self.controller.selected_ids:
            QMessageBox.information(
                self,
                "ПУСК",
                "Ничего не выбрано. Отметьте приложения для запуска.",
            )
            return

        if self.controller.run():
            self._set_selection_summary("Запуск…", None)

    def _on_stop(self) -> None:
        """СТОП: закрыть только выбранные запущенные приложения."""

        if self.controller.busy:
            return
        if not self._stop_targets():
            return
        if self.controller.stop():
            self._set_selection_summary("Закрытие…", None)

    def _on_result(self, result: OperationResult) -> None:
        if result.launched:
            self._log("Запущено: " + ", ".join(result.launched))
        if result.graceful_closed:
            self._log("Закрыто: " + ", ".join(result.graceful_closed))
        if result.forced_closed:
            self._log("Закрыто принудительно: " + ", ".join(result.forced_closed))
        if result.awaiting_user:
            self._log("Ожидает подтверждения: " + ", ".join(result.awaiting_user))
        if result.skipped:
            if result.close_only:
                self._log("Не запущено: " + ", ".join(result.skipped))
            else:
                self._log("Уже запущено: " + ", ".join(result.skipped))
        if result.protected_skipped:
            self._log(
                "Защищено, не закрываем: " + ", ".join(result.protected_skipped)
            )
        for note in result.notes:
            self._log(note)
        if result.errors:
            for error in result.errors:
                self._log("Ошибка: " + error)
            QMessageBox.warning(self, "Ошибки", "\n".join(result.errors))
        if result.awaiting_user:
            QMessageBox.warning(
                self,
                "Ожидают подтверждения",
                "Эти приложения не закрыты: они показывают диалог сохранения "
                "или закрытие приложений в трее отключено в настройках "
                "(close_tray_apps).\n\n" + "\n".join(result.awaiting_user),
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
            self._log("Изменений нет.")

        self._apply_filter(take_snapshot=True)

    def _on_error(self, message: str) -> None:
        self._set_selection_summary("Ошибка", None)
        self._log("Ошибка: " + message)
        QMessageBox.critical(self, "Ошибка", message)

    # -------------------------------------------------------------- настройки

    def _on_settings(self) -> None:
        dialog = SettingsDialog(self.controller.ui_settings(), self)
        dialog.setting_changed.connect(self._on_setting_changed)
        dialog.exec()

    def _on_setting_changed(self, key: str, value: bool) -> None:
        if not self.controller.set_ui_setting(key, value):
            self._log(f"Не удалось сохранить настройку «{key}»")
            return
        self._apply_ui_settings()

    def _apply_ui_settings(self) -> None:
        """Применить настройки интерфейса к уже построенному окну."""

        settings = self.controller.ui_settings()

        raw_groups = settings.get("collapsed_groups")
        if isinstance(raw_groups, dict):
            self.collapsed_groups = {
                key
                for key in (ALL_GROUP_KEY, *APP_GROUP_ORDER)
                if raw_groups.get(key) is True
            }
        else:
            # Первый запуск: свёрнуты только «Скрытые».
            self.collapsed_groups = {"hidden"}

        show_plan = bool(settings.get("show_plan", True))
        show_log = bool(settings.get("show_log", True))
        self._apply_panel_visibility(show_plan, show_log)

        show_path = bool(settings.get("show_path", False))
        self.table.setColumnHidden(COLUMN_PATH, not show_path)
        self.table.setColumnHidden(
            COLUMN_CHECK,
            not bool(settings.get("show_checkboxes", True)),
        )
        # Заголовки названы и видны всегда: по ним же двойной щелчок
        # подгоняет ширину колонки под содержимое.
        self.table.horizontalHeader().setVisible(True)

    def _apply_panel_visibility(self, show_plan: bool, show_log: bool) -> None:
        """Показать правые панели; оставшаяся занимает всю колонку.

        Пропорции «проверка / журнал» запоминаются, пока видны обе панели.
        Если скрыть одну, вторая растягивается на всю высоту. Если скрыть
        обе, исчезает вся правая колонка и таблица занимает ширину окна.
        """

        both_visible = (
            not self.plan_box.isHidden() and not self.log_box.isHidden()
        )
        side_was_hidden = self.side_splitter.isHidden()
        if not side_was_hidden:
            body_sizes = self.body_splitter.sizes()
            if len(body_sizes) == 2 and body_sizes[1] > 0:
                self._side_width = body_sizes[1]
            if both_visible:
                sizes = self.side_splitter.sizes()
                if len(sizes) == 2 and all(size > 0 for size in sizes):
                    self._side_sizes = sizes

        self.plan_box.setVisible(show_plan)
        self.log_box.setVisible(show_log)
        right_visible = show_plan or show_log
        self.side_splitter.setVisible(right_visible)
        if not right_visible:
            return

        if side_was_hidden:
            self._restore_side_width()
        if show_plan and show_log:
            if self._side_sizes:
                self.side_splitter.setSizes(self._side_sizes)
            else:
                half = max(self.side_splitter.height() // 2, 1)
                self.side_splitter.setSizes([half, half])

    def _restore_side_width(self) -> None:
        """Вернуть правой колонке прежнюю ширину после скрытия обеих панелей."""

        total = sum(self.body_splitter.sizes())
        if total <= 0:
            total = max(self.body_splitter.width(), 1)
        width = self._side_width or BODY_DEFAULT_SIZES[1]
        width = min(width, max(total - 160, 1))
        self.body_splitter.setSizes([max(total - width, 1), width])

    # ------------------------------------------------------------- оформление

    def _refresh_running(self, *, regroup: bool = True) -> None:
        if self.controller.busy or not self.controller.apps:
            return
        try:
            snapshot = self.controller.refresh_snapshot()
        except Exception:
            LOG.exception("Ошибка снимка процессов")
            return
        self._last_snapshot = snapshot
        changed = self.model.set_running(
            {
                app.id
                for app in self.controller.apps
                if snapshot.matches(app)
            }
        )
        if changed and regroup:
            # Запущенность входит в правило групп: строка могла переехать
            # из «Пользовательских» в «Запущенные» и обратно.
            self._apply_filter()
        self._schedule_plan_update()

    def _refresh_statuses(self) -> None:
        self._refresh_running()

    def _set_busy(self, busy: bool) -> None:
        for button in (
            self.start_button,
            self.stop_button,
            self.refresh_button,
            self.add_button,
        ):
            button.setEnabled(not busy)
        self.clear_selection_button.setEnabled(
            not busy and bool(self.controller.selected_ids)
        )
        self._update_stop_button(busy)
        self._update_history_buttons()
        if not busy:
            self._schedule_plan_update()

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.appendPlainText(f"[{timestamp}] {message}")
        LOG.info(message)

    def _restore_geometry(self) -> None:
        """Вернуть размер окна и пропорции таблицы, проверки и журнала."""

        settings = self.controller.ui_settings()
        geometry = settings.get("geometry")
        if isinstance(geometry, str) and geometry:
            self.restoreGeometry(
                QByteArray.fromBase64(geometry.encode("ascii"))
            )

        body_sizes = settings.get("body_splitter_sizes")
        if (
            isinstance(body_sizes, list)
            and len(body_sizes) == 2
            and all(
                isinstance(size, int) and not isinstance(size, bool)
                for size in body_sizes
            )
        ):
            self.body_splitter.setSizes([int(size) for size in body_sizes])

        side_sizes = settings.get("side_splitter_sizes")
        if (
            isinstance(side_sizes, list)
            and len(side_sizes) == 2
            and all(
                isinstance(size, int) and not isinstance(size, bool)
                for size in side_sizes
            )
        ):
            self.side_splitter.setSizes([int(size) for size in side_sizes])

    def _save_geometry(self) -> None:
        """Запомнить геометрию окна и пропорции обоих сплиттеров."""

        geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        if not self.controller.set_ui_setting("geometry", geometry):
            LOG.warning("Не удалось сохранить геометрию окна")

        body_sizes = self.body_splitter.sizes()
        if self.side_splitter.isHidden():
            # Правая колонка скрыта целиком: сохраняем её прежнюю ширину,
            # чтобы после включения панели она вернулась.
            total = sum(body_sizes) or (
                BODY_DEFAULT_SIZES[0] + BODY_DEFAULT_SIZES[1]
            )
            width = self._side_width or BODY_DEFAULT_SIZES[1]
            body_sizes = [max(total - width, 1), width]
        if not self.controller.set_ui_setting(
            "body_splitter_sizes", [int(size) for size in body_sizes[:2]]
        ):
            LOG.warning("Не удалось сохранить ширину правой колонки")

        # Если одна из панелей скрыта, текущие размеры содержат ноль:
        # сохраняем последние пропорции обеих видимых панелей.
        if (
            self.plan_box.isHidden()
            or self.log_box.isHidden()
            or self.side_splitter.isHidden()
        ):
            side_sizes = list(self._side_sizes or SIDE_DEFAULT_SIZES)
        else:
            side_sizes = self.side_splitter.sizes()
        if not self.controller.set_ui_setting(
            "side_splitter_sizes", [int(size) for size in side_sizes[:2]]
        ):
            LOG.warning("Не удалось сохранить пропорции проверки и журнала")

    def closeEvent(self, event: QCloseEvent) -> None:
        application = QApplication.instance()
        if application is not None:
            application.removeEventFilter(self)
        if self._column_save_timer.isActive():
            self._column_save_timer.stop()
            self._save_column_widths()
        self._save_geometry()
        self.controller.save_settings()
        super().closeEvent(event)


def install_exception_hook() -> None:
    """Показать необработанную ошибку и записать её в app.log."""

    def hook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: object,
    ) -> None:
        LOG.exception(
            "Необработанная ошибка", exc_info=(exc_type, exc_value, exc_tb)
        )
        QMessageBox.critical(None, "Ошибка", f"{exc_type.__name__}: {exc_value}")

    sys.excepthook = hook
