"""Qt-представление App Opener.

Здесь только виджеты, модель таблицы и реакция на события контроллера.
Бизнес-логика (что запускать и что закрывать) живёт в controller.py.
Фоновые операции контроллера приходят через queue.Queue, а QTimer
опрашивает её из главного потока: виджеты никогда не трогаются из
фонового потока.
"""

from __future__ import annotations

import logging
import queue
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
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
    QKeySequence,
    QPainter,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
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
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from app_control import (
    AppInfo,
    OperationResult,
    RunningApplication,
    display_name,
)
from controller import AppController, ControllerEvent, ManualAppError
from ui import icons

LOG = logging.getLogger(__name__)

COLUMN_CHECK = 0
COLUMN_STATUS = 1
COLUMN_NAME = 2
COLUMN_PATH = 3
COLUMN_ACTIONS = 4

HEADERS = ("", "", "Приложение", "Путь", "")
ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "icons"
REFRESH_STATUS_INTERVAL_MS = 30_000
CHECK_COLUMN_WIDTH = 44
DEFAULT_NAME_WIDTH = 320
DEFAULT_PATH_WIDTH = 300
MIN_NAME_WIDTH = 120
MIN_COLUMN_WIDTH = 60
COLUMN_WIDTH_SAVE_DELAY_MS = 500

# Две колонки-ряда иконок. «Статусы» — только активные статусы по центру,
# «Действия» — доступные действия слева. Оба ряда видны всегда, ширина
# каждой колонки подстраивается под самую длинную ячейку. Заголовки у этих
# колонок пустые: смысл иконок понятен из tooltip.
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

ICON_TEXT = "#57606a"
ICON_PRIMARY = "#24292f"
ICON_MUTED = "#8c959f"
ICON_DISABLED = "#c8d0d8"
ICON_FAVORITE = "#9a6700"
ICON_HIDDEN = "#8250df"
ICON_LOCK = "#8a5a00"
ICON_ADMIN = "#0969da"
ICON_RUNNING = "#1a7f37"
ICON_DANGER = "#cf222e"
ICON_HOVER_BG = "#e8edf2"
SELECTION_BG = "#eaf4ff"
HOVER_ROW_BG = "#f4f7f9"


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
class RowAction:
    """Иконка в колонках-рядах «Статусы» и «Действия».

    ``color`` — цвет активного статуса; None — обычное действие, рисуется
    серым. ``enabled`` — можно ли нажать.
    """

    key: str
    icon: str
    tooltip: str
    color: str | None = None
    enabled: bool = True
    destructive: bool = False


def app_status_actions(app: AppInfo, is_running: bool) -> list[RowAction]:
    """Активные статусы строки — то, что показывается в колонке «Статусы».

    Порядок: стоп, избранное/скрытое, защита, админ. Избранное и скрытие
    взаимоисключающие, поэтому одновременно в ряду не встречаются.
    """

    statuses: list[RowAction] = []

    if is_running:
        statuses.append(
            RowAction(
                "close",
                "stop",
                (
                    "Защищено: закрыть нельзя"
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
                "Показать в списке",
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
                "Не запускать от администратора",
                color=ICON_ADMIN,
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
    """Доступные действия строки для колонки «Действия».

    Порядок: старт, избранное, скрытие, защита, админ, расположение файла,
    переименование, удаление. Активированный статус из ряда исчезает и
    появляется в колонке «Статусы»; нажатие там возвращает его обратно.
    Корзина есть только у ручных незащищённых записей.
    """

    actions: list[RowAction] = []
    if not is_running:
        actions.append(RowAction("launch", "play", "Запустить приложение"))
    if not app.favorite:
        actions.append(RowAction("favorite", "star", "В избранное"))
    if not app.hidden:
        actions.append(RowAction("hidden", "eye-off", "Скрыть из списка"))
    if not app.is_protected:
        actions.append(RowAction("locked", "lock", _lock_tooltip(app)))
    if not app.run_as_admin:
        actions.append(
            RowAction("run_as_admin", "shield", "Запускать от администратора")
        )
    if location_available(app):
        actions.append(
            RowAction("open_location", "folder", "Открыть расположение файла")
        )
    actions.append(RowAction("rename", "pencil", "Переименовать…"))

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
    return "Разблокировать" if app.locked else "Заблокировать (не закрывать)"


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
        self.resize(460, 240)

        main = QVBoxLayout(self)
        main.setContentsMargins(16, 16, 16, 12)
        main.setSpacing(8)

        heading = QLabel("Интерфейс")
        heading.setObjectName("settingsHeading")
        main.addWidget(heading)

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
            "видны события текущего сеанса. Строку можно выбирать нажатием; "
            "колонка галочек только дублирует выбор. Ширины колонок "
            "сохраняются сами."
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

    def set_apps(self, apps: list[AppInfo]) -> None:
        self.beginResetModel()
        self.apps = list(apps)
        self.endResetModel()

    def update_apps(self, apps: list[AppInfo]) -> None:
        """Обновить данные без сброса модели, если порядок строк тот же.

        Сброс модели очищает выделение и сбрасывает прокрутку — при смене
        статуса или галочки это недопустимо. Если состав или порядок
        изменились (поиск, загрузка списка), вызывается обычный reset.
        """

        if [app.id for app in apps] != [app.id for app in self.apps]:
            self.set_apps(apps)
            return
        self.apps = list(apps)
        if self.apps:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self.apps) - 1, len(HEADERS) - 1),
            )

    def refresh_check(self, app_id: str) -> None:
        """Перерисовать галочку одной строки без перезагрузки модели."""

        row = next(
            (
                number
                for number, app in enumerate(self.apps)
                if app.id == app_id
            ),
            -1,
        )
        if row < 0:
            return
        index = self.index(row, COLUMN_CHECK)
        self.dataChanged.emit(
            index, index, [Qt.ItemDataRole.CheckStateRole]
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
        row = next(
            (
                number
                for number, app in enumerate(self.apps)
                if app.id == app_id
            ),
            -1,
        )
        if row < 0:
            return
        self.dataChanged.emit(
            self.index(row, 0),
            self.index(row, len(HEADERS) - 1),
            [BUSY_ROLE],
        )

    def set_running(self, running_ids: set[str]) -> None:
        if running_ids == self.running_ids:
            return
        self.running_ids = set(running_ids)
        if not self.apps:
            return
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self.apps) - 1, len(HEADERS) - 1),
            [
                Qt.ItemDataRole.DisplayRole,
                Qt.ItemDataRole.ForegroundRole,
                Qt.ItemDataRole.ToolTipRole,
                RUNNING_ROLE,
            ],
        )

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
            and role == Qt.ItemDataRole.DisplayRole
            and 0 <= section < len(HEADERS)
        ):
            return HEADERS[section]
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
            if role == Qt.ItemDataRole.ToolTipRole:
                return app_status_text(app, app.id in self.running_ids)
        elif column == COLUMN_ACTIONS:
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        elif column == COLUMN_NAME:
            if role == Qt.ItemDataRole.DisplayRole:
                return app.name
        elif column == COLUMN_PATH:
            if role == Qt.ItemDataRole.DisplayRole:
                return app.target
            if role == Qt.ItemDataRole.ToolTipRole:
                return app.target

        if role == Qt.ItemDataRole.ForegroundRole:
            if app.protected:
                return QColor("#8a5a00")
            if app.id in self.running_ids:
                return QColor("#1a7f37")
        if role == Qt.ItemDataRole.ToolTipRole and column == COLUMN_NAME:
            source = f"Источник: {app.source}"
            return f"{app.target}\n{source}"
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == COLUMN_CHECK and not self.controller.busy:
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
            or index.column() != COLUMN_CHECK
            or role != Qt.ItemDataRole.CheckStateRole
        ):
            return False

        app = self.apps[index.row()]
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


class AppItemDelegate(QStyledItemDelegate):
    """Ряды иконок в колонках «Статусы» и «Действия».

    «Статусы» — активные статусы по центру ячейки, «Действия» — доступные
    действия по левому краю. Геометрию иконок использует и представление
    для hit-testing, поэтому она в одном месте.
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
        """Иконки конкретной колонки-ряда: статусы или действия."""

        app = index.data(APP_ROLE)
        if not isinstance(app, AppInfo):
            return []
        running = bool(index.data(RUNNING_ROLE))
        if index.column() == COLUMN_STATUS:
            return app_status_actions(app, running)
        if index.column() == COLUMN_ACTIONS:
            return app_row_actions(app, running)
        return []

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

        total = len(actions) * ACTION_STEP
        if index.column() == COLUMN_STATUS:
            x = cell.center().x() - total // 2
        else:
            x = cell.left() + ACTION_CELL_PADDING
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

    def paint(
        self, painter: QPainter, option: Any, index: QModelIndex
    ) -> None:
        app = index.data(APP_ROLE)
        selected = bool(index.data(SELECTED_ROLE))
        hovered = self.hover_row == index.row()

        # Подсветка — на всю строку, а не только на ячейку «Статусы».
        if selected:
            painter.fillRect(option.rect, QColor(SELECTION_BG))
        elif hovered:
            painter.fillRect(option.rect, QColor(HOVER_ROW_BG))

        if index.column() not in (COLUMN_STATUS, COLUMN_ACTIONS) or not isinstance(
            app, AppInfo
        ):
            super().paint(painter, option, index)
            return

        disabled = bool(index.data(BUSY_ROLE))
        highlighted = hovered or selected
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

    def helpEvent(
        self,
        event: QEvent,
        view: QTableView,
        option: Any,
        index: QModelIndex,
    ) -> bool:
        if (
            event.type() == QEvent.Type.ToolTip
            and index.column() in (COLUMN_STATUS, COLUMN_ACTIONS)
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
    resized = Signal()  # изменился размер таблицы

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.app_delegate = AppItemDelegate(self)
        self.setItemDelegate(self.app_delegate)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self.resized.emit()

    def _index_action(
        self, position: Any
    ) -> tuple[QModelIndex, RowAction | None]:
        index = self.indexAt(position)
        if not index.isValid() or index.column() not in (
            COLUMN_STATUS,
            COLUMN_ACTIONS,
        ):
            return index, None
        return index, self.app_delegate.action_at(index, position)

    def mouseMoveEvent(self, event: Any) -> None:
        index, action = self._index_action(event.position().toPoint())
        self.app_delegate.set_hover(
            index.row() if index.isValid() else -1,
            action.key if action is not None else None,
        )
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self.app_delegate.set_hover(-1, None)
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            index, action = self._index_action(event.position().toPoint())
            app = index.data(APP_ROLE) if index.isValid() else None
            if (
                action is not None
                and action.enabled
                and isinstance(app, AppInfo)
                and not index.data(BUSY_ROLE)
            ):
                self.action_triggered.emit(action.key, app.id)
                return
            # Клик по строке (кроме чекбокса и иконок) переключает выбор.
            # Чекбокс обрабатывает сама модель, чтобы не было двойного
            # переключения.
            if (
                index.isValid()
                and index.column() != COLUMN_CHECK
                and isinstance(app, AppInfo)
                and not index.data(BUSY_ROLE)
            ):
                self.setCurrentIndex(index)
                self.row_toggled.emit(app.id)
                return
        super().mousePressEvent(event)


class App(QMainWindow):
    """Основное окно Qt: поиск, таблица, ПУСК и журнал."""

    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.controller = controller
        self.visible_ids: list[str] = []

        self.setWindowTitle("App Opener")
        self.resize(880, 700)
        self.setMinimumSize(680, 520)

        self._build_ui()
        self._apply_theme()
        self._apply_ui_settings()

        if self.controller.start():
            self.status_label.setText("Загрузка списка приложений...")
        self._set_busy(self.controller.busy)

        self.event_timer = QTimer(self)
        self.event_timer.setInterval(100)
        self.event_timer.timeout.connect(self._poll_events)
        self.event_timer.start()

        self.snapshot_timer = QTimer(self)
        self.snapshot_timer.setInterval(3000)
        self.snapshot_timer.timeout.connect(self._refresh_statuses)
        self.snapshot_timer.start()

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(REFRESH_STATUS_INTERVAL_MS)
        self.refresh_timer.timeout.connect(self._update_refresh_label)
        self.refresh_timer.start()
        self._update_refresh_label()

    # ------------------------------------------------------------ построение

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("central")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(12, 12, 12, 8)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск по названию")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search)
        top.addWidget(self.search_edit, 1)

        self.refresh_button = QToolButton()
        self.refresh_button.setObjectName("iconButton")
        self.refresh_button.setIcon(icons.icon("refresh", ICON_PRIMARY))
        self.refresh_button.setIconSize(QSize(16, 16))
        self.refresh_button.setFixedSize(30, 30)
        self.refresh_button.setToolTip("Обновить список")
        self.refresh_button.clicked.connect(self._on_refresh)
        top.addWidget(self.refresh_button)

        self.refresh_label = QLabel()
        self.refresh_label.setObjectName("refreshStatus")
        top.addWidget(self.refresh_label)

        self.add_button = QToolButton()
        self.add_button.setText("Добавить приложение")
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_menu = QMenu(self.add_button)
        self.add_manual_action = self.add_menu.addAction("Вручную…")
        self.add_manual_action.triggered.connect(self._on_add_app)
        self.add_running_action = self.add_menu.addAction("Из запущенных…")
        self.add_running_action.triggered.connect(self._on_add_running)
        self.add_button.setMenu(self.add_menu)
        top.addWidget(self.add_button)

        self.settings_button = QToolButton()
        self.settings_button.setObjectName("iconButton")
        self.settings_button.setIcon(icons.icon("settings", ICON_PRIMARY))
        self.settings_button.setIconSize(QSize(16, 16))
        self.settings_button.setFixedSize(30, 30)
        self.settings_button.setToolTip("Настройки")
        self.settings_button.clicked.connect(self._on_settings)
        top.addWidget(self.settings_button)

        layout.addLayout(top)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        self.start_button = QPushButton("ПУСК")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self._on_start)
        actions.addWidget(self.start_button)

        self.select_all_button = QPushButton("Выбрать все")
        self.select_all_button.clicked.connect(self._select_all_visible)
        actions.addWidget(self.select_all_button)

        self.clear_all_button = QPushButton("Снять все")
        self.clear_all_button.clicked.connect(self._clear_all_visible)
        actions.addWidget(self.clear_all_button)

        actions.addStretch(1)
        layout.addLayout(actions)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)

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
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.action_triggered.connect(self._on_row_action)
        self.table.row_toggled.connect(self._on_row_toggled)

        self.model = AppTableModel(self.controller, self)
        self.table.setModel(self.model)
        self.model.dataChanged.connect(self._on_model_data_changed)
        self.model.modelReset.connect(self._on_model_reset)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COLUMN_CHECK, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(
            COLUMN_STATUS, QHeaderView.ResizeMode.Fixed
        )
        header.setSectionResizeMode(
            COLUMN_NAME, QHeaderView.ResizeMode.Interactive
        )
        header.setSectionResizeMode(COLUMN_PATH, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(
            COLUMN_ACTIONS, QHeaderView.ResizeMode.Fixed
        )
        # Свободное место забирает «Приложение»: границы «Приложение/Путь»
        # и «Путь/Действия» перетаскиваются, ширина рядов иконок вычисляется.
        header.setStretchLastSection(False)
        self.table.setColumnWidth(COLUMN_CHECK, CHECK_COLUMN_WIDTH)
        self.table.setColumnWidth(COLUMN_STATUS, icon_column_width(1))
        self.table.setColumnWidth(COLUMN_ACTIONS, icon_column_width(1))
        header.sectionResized.connect(self._on_section_resized)
        self.table.resized.connect(self._fill_name_column)

        self._applying_column_widths = False
        self._column_save_timer = QTimer(self)
        self._column_save_timer.setSingleShot(True)
        self._column_save_timer.setInterval(COLUMN_WIDTH_SAVE_DELAY_MS)
        self._column_save_timer.timeout.connect(self._save_column_widths)
        self.splitter.addWidget(self.table)

        log_box = QGroupBox("Журнал")
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(8, 8, 8, 8)
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumBlockCount(2000)
        log_layout.addWidget(self.log_text)
        self.log_box = log_box
        self._log_sizes: list[int] | None = None
        self.splitter.addWidget(log_box)

        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([420, 160])
        layout.addWidget(self.splitter, 1)

        self.setCentralWidget(central)

        self.status_label = QLabel("Загрузка списка приложений...")
        self.statusBar().addWidget(self.status_label, 1)

        self._install_shortcuts()

    def _install_shortcuts(self) -> None:
        """Клавиатурные дубли быстрых действий для выделенной строки."""

        bindings: tuple[tuple[str, Callable[[], None]], ...] = (
            ("F2", self._shortcut_rename),
            ("Ctrl+L", lambda: self._toggle_selected_status("locked")),
            ("Ctrl+H", lambda: self._toggle_selected_status("hidden")),
            ("Ctrl+Shift+A", lambda: self._toggle_selected_status("run_as_admin")),
            ("Ctrl+Return", self._shortcut_launch),
            ("Delete", self._shortcut_remove),
            ("Space", self._shortcut_toggle_selection),
        )
        self.table_shortcuts: list[QShortcut] = []
        for sequence, handler in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self.table)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(handler)
            self.table_shortcuts.append(shortcut)

    def _current_app(self) -> AppInfo | None:
        index = self.table.currentIndex()
        if not index.isValid() or not (0 <= index.row() < len(self.model.apps)):
            return None
        return self.model.apps[index.row()]

    def _shortcut_rename(self) -> None:
        app = self._current_app()
        if app is not None:
            self._rename_app(app)

    def _shortcut_launch(self) -> None:
        app = self._current_app()
        if app is None:
            return
        if app.id in self.model.running_ids:
            self._close_app(app)
        else:
            self._launch_app(app)

    def _shortcut_remove(self) -> None:
        app = self._current_app()
        if app is not None:
            self._remove_app(app)

    def _shortcut_toggle_selection(self) -> None:
        app = self._current_app()
        if app is not None:
            self._on_row_toggled(app.id)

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
            QToolButton#iconButton {
                padding: 0;
            }
            QLabel#refreshStatus {
                color: #57606a;
            }
            QLabel#settingsHeading {
                font-weight: 600;
            }
            QLabel#settingsHint {
                color: #57606a;
            }
            QPushButton:disabled, QToolButton:disabled {
                color: #8c959f;
                background: #f6f8fa;
                border-color: #e1e4e8;
            }
            QPushButton#primary {
                background: #1f883d;
                border-color: #1a7f37;
                color: #ffffff;
                padding: 4px 20px;
                font-weight: 600;
            }
            QPushButton#primary:hover {
                background: #1a7f37;
            }
            QPushButton#primary:disabled {
                background: #94d3a2;
                border-color: #94d3a2;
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
            self._update_refresh_label()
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
        current = self._current_app()
        apps = self.controller.visible_apps(self.search_edit.text())
        self.visible_ids = [app.id for app in apps]
        same_rows = [app.id for app in apps] == [
            app.id for app in self.model.apps
        ]
        self.model.update_apps(apps)
        if not same_rows and current is not None:
            row = next(
                (number for number, app in enumerate(apps) if app.id == current.id),
                None,
            )
            if row is not None:
                self.table.setCurrentIndex(
                    self.model.index(row, COLUMN_NAME)
                )
        if take_snapshot:
            self._refresh_running()
        self._sync_view_selection()
        self._update_icon_columns()
        self._update_counts()

    def _sync_view_selection(self) -> None:
        """Перерисовать строки после изменения выбора.

        Выделение рисует delegate по ``SELECTED_ROLE``, поэтому достаточно
        перерисовать viewport. Собственный selection model Qt в таблице
        отключён (``NoSelection``): при быстрых кликах он сбивался и
        подсвечивал не те строки.
        """

        self.table.viewport().update()

    def _update_icon_columns(self) -> None:
        """Подогнать ширину колонок «Статусы» и «Действия» под их ряды.

        Ширина считается по самой длинной ячейке: столько иконок, сколько
        реально может понадобиться в текущем списке.
        """

        max_statuses = 0
        max_actions = 0
        for row, app in enumerate(self.model.apps):
            index = self.model.index(row, COLUMN_STATUS)
            running = bool(index.data(RUNNING_ROLE))
            max_statuses = max(
                max_statuses, len(app_status_actions(app, running))
            )
            max_actions = max(max_actions, len(app_row_actions(app, running)))

        status_width = icon_column_width(max_statuses)
        actions_width = icon_column_width(max_actions)
        self._applying_column_widths = True
        try:
            if self.table.columnWidth(COLUMN_STATUS) != status_width:
                self.table.setColumnWidth(COLUMN_STATUS, status_width)
            if self.table.columnWidth(COLUMN_ACTIONS) != actions_width:
                self.table.setColumnWidth(COLUMN_ACTIONS, actions_width)
        finally:
            self._applying_column_widths = False
        self._fill_name_column()

    def _fill_name_column(self) -> None:
        """Отдать «Приложению» всё место, не занятое остальными колонками."""

        if self._applying_column_widths:
            return
        viewport = self.table.viewport().width()
        if viewport <= 0:
            return
        taken = 0
        if not self.table.isColumnHidden(COLUMN_CHECK):
            taken += self.table.columnWidth(COLUMN_CHECK)
        taken += self.table.columnWidth(COLUMN_STATUS)
        taken += self.table.columnWidth(COLUMN_ACTIONS)
        if not self.table.isColumnHidden(COLUMN_PATH):
            taken += self.table.columnWidth(COLUMN_PATH)
        width = max(viewport - taken, MIN_NAME_WIDTH)
        if self.table.columnWidth(COLUMN_NAME) == width:
            return
        self._applying_column_widths = True
        try:
            self.table.setColumnWidth(COLUMN_NAME, width)
        finally:
            self._applying_column_widths = False

    def _update_counts(self) -> None:
        self.status_label.setText(
            f"Найдено: {len(self.controller.apps)} | "
            f"Показано: {len(self.visible_ids)} | "
            f"Выбрано: {self.controller.selected_count(self.visible_ids)}"
        )

    def _on_model_data_changed(
        self, _top: object = None, _bottom: object = None, roles: object = None
    ) -> None:
        self._update_counts()
        if not roles or Qt.ItemDataRole.CheckStateRole in roles:
            self._sync_view_selection()
        if not roles or RUNNING_ROLE in roles or BUSY_ROLE in roles:
            self._update_icon_columns()

    def _on_model_reset(self) -> None:
        self.table.app_delegate.set_hover(-1, None)
        self._sync_view_selection()
        self._update_icon_columns()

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
        self.model.refresh_check(app_id)
        self._sync_view_selection()
        self._update_counts()

    def _set_app_status(self, app_id: str, key: str, value: bool) -> None:
        if not self.controller.set_app_status(app_id, key, value):
            self._log("Не удалось изменить статус приложения.")
            return
        self._apply_filter()

    def _rename_app(self, app: AppInfo) -> None:
        title, accepted = QInputDialog.getText(
            self, "Переименовать", "Название:", text=app.name
        )
        if not accepted:
            return
        title = title.strip()
        if not title:
            QMessageBox.information(
                self, "Переименовать", "Название не может быть пустым."
            )
            return
        if not self.controller.rename_app(app.id, title):
            QMessageBox.warning(
                self, "Переименовать", "Не удалось сохранить название."
            )
            return
        self._log(f"Переименовано: {app.original_name} → {title}")
        self._apply_filter()

    # ------------------------------------------------- быстрые действия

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
            self._rename_app(app)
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

    def _select_all_visible(self) -> None:
        if self.controller.select_all(self.visible_ids):
            self._apply_filter()

    def _clear_all_visible(self) -> None:
        if self.controller.clear_all(self.visible_ids):
            self._apply_filter()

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
            self.status_label.setText("Обновление списка приложений...")

    def _update_refresh_label(self) -> None:
        moment = getattr(self.controller, "last_refresh_at", None)
        self.refresh_label.setText(refresh_age_text(moment))
        self.refresh_label.setToolTip(refresh_tooltip(moment))

    def _on_start(self) -> None:
        if self.controller.busy:
            return
        if not self.controller.apps:
            QMessageBox.information(
                self, "ПУСК", "Список приложений пока пуст."
            )
            return

        if not self.controller.selected_ids:
            answer = QMessageBox.question(
                self,
                "Ничего не выбрано",
                "Закрыть все приложения из списка?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        if self.controller.needs_warning():
            QMessageBox.warning(
                self,
                "Внимание",
                "ПУСК закрывает невыбранные приложения из списка без "
                "дополнительного подтверждения.\n\n"
                "Несохранённые данные могут быть потеряны.",
            )
            self.controller.acknowledge_warning()

        if self.controller.run():
            self.status_label.setText("Выполняется...")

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
        self.status_label.setText("Ошибка")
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

        show_log = bool(settings.get("show_log", True))
        if show_log:
            if self.log_box.isHidden():
                self.log_box.setVisible(True)
                if self._log_sizes:
                    self.splitter.setSizes(self._log_sizes)
        elif not self.log_box.isHidden():
            self._log_sizes = self.splitter.sizes()
            self.log_box.setVisible(False)

        self.table.setColumnHidden(
            COLUMN_PATH, not bool(settings.get("show_path", False))
        )
        self.table.setColumnHidden(
            COLUMN_CHECK,
            not bool(settings.get("show_checkboxes", True)),
        )

        widths = settings.get("column_widths")
        if not isinstance(widths, dict):
            widths = {}
        self._applying_column_widths = True
        try:
            self.table.setColumnWidth(
                COLUMN_NAME, int(widths.get("name", DEFAULT_NAME_WIDTH))
            )
            self.table.setColumnWidth(
                COLUMN_PATH, int(widths.get("path", DEFAULT_PATH_WIDTH))
            )
        finally:
            self._applying_column_widths = False
        self._update_icon_columns()

    def _on_section_resized(
        self, section: int, old_size: int, new_size: int
    ) -> None:
        """Перетаскивание границы меняет ширину соседней колонки.

        «Приложение» и «Путь» делят свободное место: сдвиг границы в одну
        сторону на столько же меняет соседнюю колонку, поэтому таблица не
        оставляет пустого места и не вылезает за край.
        """

        if self._applying_column_widths:
            return
        if section == COLUMN_NAME:
            if self.table.isColumnHidden(COLUMN_PATH):
                # Без пути «Приложение» просто занимает всё место.
                self._fill_name_column()
                return
            self._resize_neighbor(COLUMN_NAME, COLUMN_PATH, old_size, new_size)
        elif section == COLUMN_PATH:
            if self.table.isColumnHidden(COLUMN_PATH):
                return
            self._resize_neighbor(COLUMN_PATH, COLUMN_NAME, old_size, new_size)
        else:
            return  # «Статусы», «Действия» и галочка вычисляются сами
        self._column_save_timer.start()

    def _resize_neighbor(
        self, section: int, other: int, old_size: int, new_size: int
    ) -> None:
        """Отдать соседней колонке разницу ширин при перетаскивании."""

        neighbor = self.table.columnWidth(other) - (new_size - old_size)
        self._applying_column_widths = True
        try:
            if neighbor < MIN_COLUMN_WIDTH:
                self.table.setColumnWidth(section, old_size)
            else:
                self.table.setColumnWidth(section, new_size)
                self.table.setColumnWidth(other, neighbor)
        finally:
            self._applying_column_widths = False

    def _stretched_column(self) -> int:
        """Колонка, занимающая остаток ширины — название приложения."""

        return COLUMN_NAME

    def _save_column_widths(self) -> None:
        current = self.controller.ui_settings().get("column_widths")
        stored = current if isinstance(current, dict) else {}
        widths = {
            # Ширина «Статусов» вычисляется по содержимому, поэтому
            # сохранённое значение не обновляем.
            "status": int(stored.get("status", 148)),
            "name": self._saved_column_width(
                COLUMN_NAME, "name", stored, DEFAULT_NAME_WIDTH
            ),
            "path": self._saved_column_width(
                COLUMN_PATH, "path", stored, DEFAULT_PATH_WIDTH
            ),
        }
        if widths == current:
            return
        if not self.controller.set_ui_setting("column_widths", widths):
            self._log("Не удалось сохранить ширины колонок")

    def _saved_column_width(
        self,
        column: int,
        key: str,
        stored: dict,
        default: int,
    ) -> int:
        """Ширина для settings.json: у растянутой колонки — прежняя."""

        fallback = int(stored.get(key, default))
        if column == self._stretched_column():
            return fallback
        return self._column_width(column, fallback)

    def _column_width(self, column: int, fallback: int) -> int:
        """Ширина видимой колонки; у скрытой Qt хранит 0 — берём сохранённую."""

        if self.table.isColumnHidden(column):
            return fallback
        return self.table.columnWidth(column) or fallback

    # ------------------------------------------------------------- оформление

    def _refresh_running(self) -> None:
        if self.controller.busy or not self.controller.apps:
            return
        try:
            snapshot = self.controller.refresh_snapshot()
        except Exception:
            LOG.exception("Ошибка снимка процессов")
            return
        self.model.set_running(
            {
                app.id
                for app in self.controller.apps
                if snapshot.matches(app)
            }
        )

    def _refresh_statuses(self) -> None:
        self._refresh_running()

    def _set_busy(self, busy: bool) -> None:
        for button in (
            self.start_button,
            self.refresh_button,
            self.select_all_button,
            self.clear_all_button,
            self.add_button,
        ):
            button.setEnabled(not busy)

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.appendPlainText(f"[{timestamp}] {message}")
        LOG.info(message)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._column_save_timer.isActive():
            self._column_save_timer.stop()
            self._save_column_widths()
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
