from __future__ import annotations

import os
import queue
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import i18n  # noqa: E402
import shortcut  # noqa: E402

i18n.set_language("ru")

from PySide6.QtCore import (  # noqa: E402
    QEvent,
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
)
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QIcon,
    QKeySequence,
    QMouseEvent,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyleOptionViewItem,
)

from app_control import (  # noqa: E402
    AppInfo,
    OperationResult,
    PlanOverview,
    PlanPreview,
    PlannedAction,
    ProcessSnapshot,
    RunningApplication,
    StopOverview,
)
from controller import (  # noqa: E402
    AppController,
    ControllerEvent,
    DEFAULT_PROFILE_CLOSE_MODE,
    ManualAppError,
    PROFILE_CLOSE_MODES,
    PROFILE_COLORS,
    Profile,
    StatusSnapshot,
    app_matches_search,
    matches_filter,
    parse_search_query,
    sort_apps,
)
from gui_qt import (  # noqa: E402
    ACTION_ICON_SIZE,
    ACTION_SPACING,
    APP_ICON_SIZE,
    APP_ICON_SLOT,
    APP_ROLE,
    ASSETS_DIR,
    BOTTOM_BAR_HEIGHT,
    BUSY_ROLE,
    CHECK_BOX_SIZE,
    CHECK_COLUMN_WIDTH,
    COLUMN_CHECK,
    COLUMN_NAME,
    COLUMN_PATH,
    COLUMN_STATUS,
    COMMAND_BUTTON_HEIGHT,
    COMMAND_PLAQUE_HEIGHT,
    DIALOG_BUTTON_HEIGHT,
    DETAILS_HEAD_HEIGHT,
    DETAILS_POPUP_GAP,
    DETAILS_POPUP_HEIGHT,
    DETAILS_POPUP_SHADOW_PAD,
    DETAILS_POPUP_SIDE_INSET,
    FILTER_CHIP_HEIGHT,
    FILTER_DOCK_GAP,
    FILTER_DOCK_HEIGHT,
    FILTER_DOCK_PADDING_X,
    GRID_LINE,
    HEADERS,
    MORE_BUTTON_WIDTH,
    NAME_CELL_PADDING,
    POPUP_ANIMATION_MS,
    PROFILE_TABLE_CHECK,
    PROFILE_TABLE_FILLER,
    PROFILE_TABLE_HEADERS,
    PROFILE_TABLE_NAME,
    PROFILE_TABLE_PATH,
    RUNNING_ROLE,
    RUNNING_TABLE_CHECK,
    RUNNING_TABLE_FILLER,
    RUNNING_TABLE_HEADERS,
    RUNNING_TABLE_NAME,
    RUNNING_TABLE_PATH,
    RUNNING_TABLE_WINDOW,
    SECONDARY_BUTTON_HEIGHT,
    SELECTED_ROLE,
    SMALL_COLUMN_WIDTH_DEFAULTS,
    ICON_ADMIN,
    ICON_DISABLED,
    ICON_FAVORITE,
    ICON_HIDDEN,
    ICON_LOCK,
    ICON_MUTED,
    ICON_RENAME,
    ICON_TEXT,
    DIALOG_SETTINGS,
    FirstRunWindow,
    App,
    AppTableModel,
    AppTableView,
    CenteredCheckHeader,
    HISTORY_LIMIT,
    HOTKEY_ENTRIES,
    HelpDialog,
    ProfileAppPickerDialog,
    ProfileEditorDialog,
    ReportDialog,
    RunningAppsDelegate,
    RunningAppsDialog,
    RunningAppsModel,
    RunningAppsTable,
    SettingsDialog,
    action_icon_color,
    app_row_actions,
    app_status_actions,
    app_status_text,
    apply_dialog_size,
    icon_column_width,
    mass_row_actions,
    refresh_age_text,
    refresh_tooltip,
    status_aggregate,
    style_popup_menu,
)
from ui import theme  # noqa: E402
from ui.widgets import PROFILE_CHIP_HEIGHT, ProfileChip as ProfileChipWidget  # noqa: E402
from ui.app_icons import AppIconCache  # noqa: E402
from ui.widgets import (  # noqa: E402
    HISTORY_BUTTON_SIZE,
    PLAQUE_HEIGHT,
    PLAQUE_PADDING,
    ROUND_BUTTON_SIZE,
    InfoBar,
    SearchField,
    StyledComboBox,
    ToggleSwitch,
)


class FakeController:
    """Минимальный контроллер для offscreen-проверок представления."""

    def __init__(self, apps: list[AppInfo]) -> None:
        self.apps = apps
        self.selected_ids: set[str] = set()
        self.busy = False
        self.events: queue.Queue[Any] = queue.Queue()
        self.settings: dict[str, Any] = {"warning_shown": True}
        self.security: dict[str, Any] = {
            "allow_close_system_protected": False
        }
        self.saved = 0
        self.manual_adds: list[tuple[str, str]] = []
        self.running: list[RunningApplication] = []
        self.last_refresh_at: datetime | None = None
        self.status_changes: list[tuple[str, str, bool]] = []
        self.status_batches: list[tuple[tuple[str, ...], str, bool]] = []
        self.restored: list[StatusSnapshot] = []
        self.renames: list[tuple[str, str]] = []
        self.reset_names: list[str] = []
        self.launched: list[str] = []
        self.closed: list[str] = []
        self.removed: list[str] = []
        self.actions_busy: set[str] = set()
        self.runs = 0
        self.stops = 0
        self.plan = PlanPreview()
        self.profiles: list[Profile] = []
        self.profile_runs: list[str] = []
        self.profile_plan: PlanOverview | None = None
        self._profile_counter = 0
        self.launcher: dict[str, bool] = {
            "close_to_tray": False,
            "start_minimized": False,
            "autostart": False,
            "global_hotkey": True,
            "tray_hint_shown": False,
        }
        self.prefill_result = False
        self.load_calls: list[bool] = []
        self.busy_reason = ""
        self.busy_hides_rows = False
        self.scan: dict[str, bool] = {
            "shortcuts": True,
            "registry": True,
            "uwp": True,
            "portable": True,
        }

    def start(self) -> bool:
        return False

    def prefill_from_cache(self) -> bool:
        return self.prefill_result

    def visible_apps(
        self,
        query: str = "",
        filter_key: str | None = None,
        running_ids: Iterable[str] = (),
    ) -> list[AppInfo]:
        apps = list(self.apps)
        running = frozenset(running_ids)
        operators, text = parse_search_query(query)
        if filter_key is not None:
            apps = [
                app
                for app in apps
                if matches_filter(
                    app,
                    filter_key,
                    running,
                    allow_hidden="hidden" in operators,
                )
            ]
        if not operators and not text:
            return apps
        return [
            app
            for app in apps
            if app_matches_search(app, text, operators, running)
        ]

    def count_visible(
        self,
        query: str = "",
        filter_key: str | None = None,
        running_ids: Iterable[str] = (),
    ) -> int:
        return len(self.visible_apps(query, filter_key, running_ids))

    def set_app_status(self, app_id: str, key: str, value: bool) -> bool:
        self.status_changes.append((app_id, key, value))
        return True

    def set_apps_status(
        self, app_ids: Iterable[str], key: str, value: bool
    ) -> StatusSnapshot | None:
        if (
            self.busy
            or key not in ("favorite", "hidden", "locked", "run_as_admin")
            or type(value) is not bool
        ):
            return None
        ids = tuple(dict.fromkeys(app_ids))
        targets = [
            app
            for app in self.apps
            if app.id in ids and not (key == "locked" and app.system_protected)
        ]
        if not targets:
            return None
        fields = ("favorite", "hidden", "locked", "run_as_admin")
        states = {
            app.id: {field: bool(getattr(app, field)) for field in fields}
            for app in targets
        }
        snapshot = StatusSnapshot(
            tuple(app.id for app in targets),
            states,
            frozenset(self.selected_ids),
        )
        changed = False
        for app in targets:
            self.status_changes.append((app.id, key, value))
            updates: dict[str, bool] = {}
            if value and key == "favorite" and app.hidden:
                updates["hidden"] = False
            if value and key == "hidden" and app.favorite:
                updates["favorite"] = False
            if bool(getattr(app, key)) != value:
                updates[key] = value
            if key == "hidden" and value and app.id in self.selected_ids:
                self.selected_ids.discard(app.id)
                changed = True
            if updates:
                changed = True
                self._replace_app(app.id, **updates)
        self.status_batches.append(
            (tuple(app.id for app in targets), key, value)
        )
        return replace(snapshot, changed=changed)

    def restore_apps_state(
        self, snapshot: StatusSnapshot
    ) -> StatusSnapshot | None:
        fields = ("favorite", "hidden", "locked", "run_as_admin")
        app_ids = tuple(
            app.id for app in self.apps if app.id in snapshot.app_ids
        )
        current = StatusSnapshot(
            app_ids,
            {
                app.id: {field: bool(getattr(app, field)) for field in fields}
                for app in self.apps
                if app.id in snapshot.app_ids
            },
            frozenset(self.selected_ids),
            changed=True,
        )
        self.restored.append(snapshot)
        self.selected_ids = set(snapshot.selected_ids)
        for app_id, state in snapshot.states.items():
            self._replace_app(
                app_id,
                **{
                    field: bool(state.get(field, False))
                    for field in fields
                },
            )
        return current

    def _replace_app(self, app_id: str, **changes: Any) -> None:
        self.apps = [
            replace(app, **changes) if app.id == app_id else app
            for app in self.apps
        ]

    def rename_app(self, app_id: str, name: str) -> bool:
        self.renames.append((app_id, name))
        return True

    def reset_name(self, app_id: str) -> bool:
        self.reset_names.append(app_id)
        return True

    def is_selected(self, app_id: str) -> bool:
        return app_id in self.selected_ids

    def toggle(self, app_id: str, *, save: bool = True) -> bool:
        if self.busy:
            return False
        if app_id in self.selected_ids:
            self.selected_ids.remove(app_id)
        else:
            self.selected_ids.add(app_id)
        if save:
            self.saved += 1
        return True

    def selected_count(self, app_ids: Iterable[str] | None = None) -> int:
        if app_ids is None:
            return len(self.selected_ids)
        return sum(1 for app_id in app_ids if app_id in self.selected_ids)

    def select_all(
        self, app_ids: Iterable[str], *, save: bool = True
    ) -> bool:
        if self.busy:
            return False
        self.selected_ids.update(app_ids)
        if save:
            self.saved += 1
        return True

    def clear_all(
        self, app_ids: Iterable[str], *, save: bool = True
    ) -> bool:
        if self.busy:
            return False
        self.selected_ids.difference_update(app_ids)
        if save:
            self.saved += 1
        return True

    def load_apps(self, force: bool = False) -> bool:
        self.load_calls.append(force)
        return False

    def scan_sources(self) -> dict[str, bool]:
        return dict(self.scan)

    def set_scan_sources(self, sources: Any) -> bool:
        if not isinstance(sources, dict):
            return False
        for key, value in self.scan.items():
            chosen = sources.get(key, value)
            if type(chosen) is not bool:
                return False
            self.scan[key] = chosen
        self.saved += 1
        return True

    def find_by_target(self, target: str) -> AppInfo | None:
        normalized = os.path.normcase(os.path.normpath(target))
        return next(
            (
                app
                for app in self.apps
                if os.path.normcase(os.path.normpath(app.target)) == normalized
            ),
            None,
        )

    def add_manual_app(self, name: str, target: str) -> bool:
        if self.busy:
            raise ManualAppError("Дождитесь завершения текущей операции.")
        self.manual_adds.append((name, target))
        return True

    def running_applications(self) -> list[RunningApplication]:
        return list(self.running)

    def is_listed(self, target: str, args: Iterable[str] = ()) -> bool:
        normalized = os.path.normcase(os.path.normpath(target))
        return any(
            os.path.normcase(os.path.normpath(app.target)) == normalized
            for app in self.apps
        )

    def add_running_apps(
        self, applications: Iterable[RunningApplication]
    ) -> tuple[list[str], list[str]]:
        added = []
        for application in applications:
            self.manual_adds.append((application.name, application.exe))
            added.append(application.name)
        return added, []

    def refresh_snapshot(self) -> ProcessSnapshot:
        return ProcessSnapshot()

    def request_snapshot(self) -> bool:
        if self.busy:
            return False
        snapshot = self.refresh_snapshot()
        self.events.put(ControllerEvent("snapshot", snapshot))
        return True

    def plan_preview(self, _running: object = None) -> PlanPreview | None:
        if self.busy:
            return None
        return self.plan

    def run(self) -> bool:
        self.runs += 1
        return False

    def plan_profile(
        self, _profile_id: str, _running: object = None
    ) -> PlanOverview | None:
        if self.busy:
            return None
        return self.profile_plan if self.profile_plan is not None else PlanOverview()

    def plan_draft_profile(
        self,
        _app_ids: Iterable[str],
        _close_ids: Iterable[str],
        _close_mode: str,
        _running: object = None,
    ) -> PlanOverview:
        if self.profile_plan is not None:
            return self.profile_plan
        return PlanOverview()

    def run_profile(self, profile_id: str) -> bool:
        if self.busy:
            return False
        profile = next(
            (item for item in self.profiles if item.id == profile_id), None
        )
        if profile is None:
            return False
        known = {app.id for app in self.apps}
        launch_ids = [item for item in profile.app_ids if item in known]
        close_ids = [item for item in profile.close_app_ids if item in known]
        actionable = bool(launch_ids)
        if not actionable and profile.close_mode in ("all_others", "all_except"):
            actionable = True
        if not actionable and profile.close_mode == "selected":
            actionable = bool(close_ids)
        if not actionable:
            return False
        self.profile_runs.append(profile_id)
        return True

    def stop(self) -> bool:
        self.stops += 1
        return False

    def needs_warning(self) -> bool:
        return False

    def acknowledge_warning(self) -> None:
        self.settings["warning_shown"] = True

    def ui_settings(self) -> dict[str, Any]:
        ui = self.settings.get("ui")
        ui = dict(ui) if isinstance(ui, dict) else {}
        widths = ui.get("column_widths")
        widths = dict(widths) if isinstance(widths, dict) else {}
        return {
            "show_path": ui.get("show_path", True),
            "show_checkboxes": ui.get("show_checkboxes", True),
            "column_widths": {
                "check": widths.get("check", 50),
                "status": widths.get("status", 120),
                "name": widths.get("name", 320),
                "path": widths.get("path", 600),
            },
            "details_open": ui.get("details_open", False),
            "filters_open": ui.get("filters_open", False),
            "active_filter": ui.get("active_filter", "all"),
            "sort": {
                "key": (
                    ui.get("sort", {}).get("key", "name")
                    if isinstance(ui.get("sort"), dict)
                    else "name"
                ),
                "descending": (
                    bool(ui.get("sort", {}).get("descending", True))
                    if isinstance(ui.get("sort"), dict)
                    else True
                ),
            },
            "geometry": ui.get("geometry", ""),
            "column_widths_custom": bool(
                ui.get("column_widths_custom", True)
            ),
            "dialog_sizes": dict(
                ui.get("dialog_sizes")
                if isinstance(ui.get("dialog_sizes"), dict)
                else {
                    "settings": (940, 480),
                    "profile_editor": (700, 400),
                    "profile_picker": (780, 440),
                    "running_apps": (840, 480),
                }
            ),
            "small_column_widths": dict(
                ui.get("small_column_widths")
                if isinstance(ui.get("small_column_widths"), dict)
                else {}
            ),
            "language": ui.get("language", "system"),
            "theme": ui.get("theme", "dark"),
        }

    def sort_apps(
        self,
        apps: Iterable[AppInfo],
        *,
        key: str = "name",
        descending: bool = False,
        running_ids: Iterable[str] = (),
        selected_ids: Iterable[str] | None = None,
    ) -> list[AppInfo]:
        return sort_apps(
            apps,
            key=key,
            descending=descending,
            running_ids=running_ids,
            selected_ids=(
                self.selected_ids
                if selected_ids is None
                else selected_ids
            ),
        )

    def security_settings(self) -> dict[str, Any]:
        return dict(self.security)

    def set_security_setting(self, key: str, value: Any) -> bool:
        if key not in self.security or type(value) is not bool:
            return False
        self.security[key] = value
        self.saved += 1
        return True

    def launcher_settings(self) -> dict[str, bool]:
        return dict(self.launcher)

    def set_launcher_setting(self, key: str, value: Any) -> bool:
        if key not in self.launcher or type(value) is not bool:
            return False
        self.launcher[key] = value
        self.saved += 1
        return True

    def set_ui_setting(self, key: str, value: Any) -> bool:
        if key in (
            "show_path",
            "show_checkboxes",
            "details_open",
            "filters_open",
        ):
            if not isinstance(value, bool):
                return False
        elif key == "language":
            if value not in ("system", "ru", "en", "zh"):
                return False
        elif key == "theme":
            if value not in ("dark", "light"):
                return False
        elif key == "active_filter":
            if value not in (
                "all",
                "running",
                "favorite",
                "system",
                "protected",
                "admin",
                "hidden",
            ):
                return False
        elif key == "sort":
            if (
                not isinstance(value, dict)
                or value.get("key")
                not in ("name", "status", "check", "path")
                or type(value.get("descending")) is not bool
            ):
                return False
            value = {
                "key": value["key"],
                "descending": value["descending"],
            }
        elif key == "column_widths":
            if not isinstance(value, dict):
                return False
        elif key == "small_column_widths":
            if not isinstance(value, dict):
                return False
        elif key == "geometry":
            if not isinstance(value, str):
                return False
        elif key == "column_widths_custom":
            if not isinstance(value, bool):
                return False
        elif key == "dialog_sizes":
            if not isinstance(value, dict):
                return False
            normalized: dict[str, tuple[int, int]] = {}
            for name, size in value.items():
                if not isinstance(size, (list, tuple)) or len(size) != 2:
                    return False
                width, height = size
                if type(width) is not int or type(height) is not int:
                    return False
                normalized[name] = (
                    min(max(width, 200), 4000),
                    min(max(height, 200), 4000),
                )
            value = normalized
        else:
            return False
        ui = self.settings.setdefault("ui", {})
        ui[key] = value
        self.saved += 1
        return True

    def reset_ui_settings(self) -> bool:
        self.settings["ui"] = {}
        self.saved += 1
        return True

    def save_settings(self) -> bool:
        self.saved += 1
        return True

    def get_profiles(self) -> list[Profile]:
        return list(self.profiles)

    def _new_profile_id(self) -> str:
        self._profile_counter += 1
        return f"profile-test-{self._profile_counter}"

    def save_profile(
        self,
        name: str,
        app_ids: Iterable[str],
        close_mode: str = DEFAULT_PROFILE_CLOSE_MODE,
        *,
        close_app_ids: Iterable[str] = (),
        color: str = "",
        profile_id: str | None = None,
    ) -> Profile | None:
        clean = name.strip()
        if not clean:
            return None
        if close_mode not in PROFILE_CLOSE_MODES:
            return None
        if color and color not in PROFILE_COLORS:
            return None
        ids = tuple(dict.fromkeys(str(item) for item in app_ids))
        close_ids = tuple(
            item
            for item in dict.fromkeys(str(item) for item in close_app_ids)
            if item not in ids
        )
        if close_mode in ("none", "all_others"):
            close_ids = ()
        if profile_id is not None:
            for index, item in enumerate(self.profiles):
                if item.id == profile_id:
                    updated = replace(
                        item,
                        name=clean,
                        app_ids=ids,
                        close_app_ids=close_ids,
                        close_mode=close_mode,
                        color=color or item.color,
                    )
                    self.profiles[index] = updated
                    return updated
            return None
        order = len(self.profiles)
        created = Profile(
            id=self._new_profile_id(),
            name=clean,
            app_ids=ids,
            close_mode=close_mode,
            order=order,
            close_app_ids=close_ids,
            color=color or PROFILE_COLORS[order % len(PROFILE_COLORS)],
        )
        self.profiles.append(created)
        return created

    def delete_profile(self, profile_id: str) -> bool:
        if not any(item.id == profile_id for item in self.profiles):
            return False
        self.profiles = [
            replace(item, order=position)
            for position, item in enumerate(
                item for item in self.profiles if item.id != profile_id
            )
        ]
        return True

    def duplicate_profile(self, profile_id: str) -> Profile | None:
        source = next(
            (item for item in self.profiles if item.id == profile_id), None
        )
        if source is None:
            return None
        copy = Profile(
            id=self._new_profile_id(),
            name=f"{source.name} (копия)",
            app_ids=source.app_ids,
            close_mode=source.close_mode,
            order=len(self.profiles),
            close_app_ids=source.close_app_ids,
            color=source.color,
        )
        self.profiles.append(copy)
        return copy

    def launch_one(self, app_id: str) -> bool:
        if self.busy or app_id in self.actions_busy:
            return False
        self.actions_busy.add(app_id)
        self.launched.append(app_id)
        return True

    def close_one(self, app_id: str) -> bool:
        app = next((item for item in self.apps if item.id == app_id), None)
        if app is None or app.is_protected or self.busy:
            return False
        if app_id in self.actions_busy:
            return False
        self.actions_busy.add(app_id)
        self.closed.append(app_id)
        return True

    def app_busy(self, app_id: str) -> bool:
        return app_id in self.actions_busy

    def remove_manual_app(self, app_id: str) -> bool:
        app = next((item for item in self.apps if item.id == app_id), None)
        if (
            app is None
            or app.source != "manual"
            or app.is_protected
            or self.busy
        ):
            return False
        self.removed.append(app_id)
        return True


EXISTING_DIR = Path(__file__).resolve().parent
EXISTING_TARGET = str(EXISTING_DIR / "demo.exe")
MISSING_TARGET = r"C:\no-such-folder\demo.exe"

APPS = [
    AppInfo(id="one", name="Блокнот", target=EXISTING_TARGET),
    AppInfo(
        id="two",
        name="Chrome",
        target=MISSING_TARGET,
        protected=True,
    ),
]

MANUAL_APP = AppInfo(
    id="manual",
    name="Мой инструмент",
    target=EXISTING_TARGET,
    source="manual",
)


class QtTestCase(unittest.TestCase):
    """Гарантированно удаляет виджеты после каждого теста без event loop."""

    def run(self, result=None):
        try:
            return super().run(result)
        finally:
            application = QApplication.instance()
            if application is not None:
                application.sendPostedEvents(
                    None, QEvent.Type.DeferredDelete
                )
                application.processEvents()


class GuiQtTest(QtTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(APPS)
        self.window = App(self.controller)  # type: ignore[arg-type]

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def test_window_builds_with_visible_path_column(self) -> None:
        self.assertEqual(self.window.windowTitle(), "AppDeck")
        self.assertFalse(self.window.table.isColumnHidden(COLUMN_PATH))
        self.assertEqual(self.window.model.rowCount(), 0)

    def test_close_only_result_logs_not_running(self) -> None:
        self.window._on_result(
            OperationResult(skipped=["Блокнот"], close_only=True)
        )

        self.assertIn(
            "Не запущено: Блокнот", self.window.log_text.toPlainText()
        )

    def test_filter_fills_flat_model_and_search_narrows_it(self) -> None:
        self.window._apply_filter()

        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(self.window.visible_ids, ["two", "one"])
        self.assertFalse(hasattr(self.window.model, "group_at"))

        self.window.search_edit.setText("блок")
        self.assertTrue(self.window._search_timer.isActive())
        self.assertEqual(self.window.model.rowCount(), 2)
        self.window._flush_search()
        self.assertEqual(self.window.model.rowCount(), 1)
        row = self.window.model.app_row("one")
        assert row is not None
        self.assertEqual(
            self.window.model.data(self.window.model.index(row, COLUMN_NAME)),
            "Блокнот",
        )

        self.window.search_edit.clear()
        self.window._flush_search()
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertTrue(self.window.table.empty_label.isHidden())

    def test_running_text_is_green_and_protected_has_no_special_color(self) -> None:
        model = self.window.model
        model.set_apps(APPS)
        model.set_running({"one"})

        running_color = model.data(
            model.index(0, COLUMN_NAME), Qt.ItemDataRole.ForegroundRole
        )
        protected_color = model.data(
            model.index(1, COLUMN_NAME), Qt.ItemDataRole.ForegroundRole
        )

        self.assertIsNotNone(running_color)
        self.assertEqual(running_color.name(), theme.RUNNING_TEXT)
        self.assertIsNone(protected_color)

    def test_status_refresh_only_requests_background_snapshot(self) -> None:
        self.window._apply_filter()
        with patch.object(
            self.controller, "request_snapshot", return_value=True
        ) as request, patch.object(
            self.controller, "refresh_snapshot"
        ) as synchronous:
            self.window._refresh_statuses()

        request.assert_called_once_with()
        synchronous.assert_not_called()

    def test_snapshot_event_updates_running_rows(self) -> None:
        self.window._apply_filter()
        self.window._handle_event(
            ControllerEvent(
                "snapshot", ProcessSnapshot(names={"demo.exe"})
            )
        )

        self.assertEqual(
            self.window.model.running_ids, {"one", "two"}
        )
        self.assertEqual(self.window.running_label.text(), "Запущено: 2")

        self.controller.busy = True
        self.window._handle_event(
            ControllerEvent("snapshot", ProcessSnapshot())
        )
        self.assertEqual(
            self.window.model.running_ids, {"one", "two"}
        )

    def test_window_prefills_from_cache_before_events(self) -> None:
        self.controller.prefill_result = True
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        try:
            self.assertEqual(window.model.rowCount(), 2)
            self.assertEqual(window.visible_ids, ["two", "one"])
            self.assertTrue(window.table.empty_label.isHidden())
        finally:
            window.close()

    def test_unchanged_snapshot_skips_extra_updates(self) -> None:
        self.window._apply_filter()
        snapshot = ProcessSnapshot(names={"demo.exe"})
        self.window._on_snapshot(snapshot)
        self.assertEqual(self.window.model.running_ids, {"one", "two"})
        with (
            patch.object(self.window, "_sync_filter_chips") as chips,
            patch.object(self.window, "_update_summary") as summary,
            patch.object(self.window, "_schedule_plan_update") as plan,
        ):
            self.window._on_snapshot(ProcessSnapshot(names={"demo.exe"}))
        chips.assert_not_called()
        summary.assert_not_called()
        plan.assert_not_called()
        self.assertEqual(self.window.model.running_ids, {"one", "two"})

    def test_model_set_running_emits_only_changed_rows(self) -> None:
        model = self.window.model
        model.set_apps(APPS)
        calls: list[tuple[int, int]] = []
        model.dataChanged.connect(
            lambda top, bottom, _roles: calls.append(
                (top.row(), bottom.row())
            )
        )

        model.set_running({"one"})
        self.assertEqual(calls, [(0, 0)])

        calls.clear()
        model.set_running({"one"})
        self.assertEqual(calls, [])

    def test_status_update_does_not_reset_model(self) -> None:
        model = self.window.model
        model.set_apps(APPS)
        resets: list[int] = []
        changes: list[tuple[int, int]] = []
        model.modelAboutToBeReset.connect(lambda: resets.append(1))
        model.dataChanged.connect(
            lambda top, bottom, *_args: changes.append(
                (top.row(), bottom.row())
            )
        )
        updated = [replace(APPS[0], favorite=True), APPS[1]]

        model.set_apps(updated)

        self.assertEqual(resets, [])
        self.assertTrue(changes)
        self.assertTrue(
            model.data(model.index(0, COLUMN_NAME), APP_ROLE).favorite
        )

    def test_reorder_uses_layout_changed_without_reset(self) -> None:
        model = self.window.model
        model.set_apps(APPS)
        resets: list[int] = []
        layouts: list[int] = []
        model.modelAboutToBeReset.connect(lambda: resets.append(1))
        model.layoutChanged.connect(lambda: layouts.append(1))

        model.set_apps([APPS[1], APPS[0]])

        self.assertEqual(resets, [])
        self.assertEqual(layouts, [1])
        self.assertEqual([app.id for app in model.apps], ["two", "one"])

    def test_snapshot_timer_slows_when_window_hidden(self) -> None:
        self.window.show()
        self.application.processEvents()
        self.assertEqual(
            self.window.snapshot_timer.interval(), 3000
        )

        self.window.hide()
        self.application.processEvents()
        self.assertEqual(
            self.window.snapshot_timer.interval(), 12000
        )

        self.window.show()
        self.application.processEvents()
        self.assertEqual(
            self.window.snapshot_timer.interval(), 3000
        )

    def test_empty_search_shows_hint(self) -> None:
        self.window._apply_filter()
        self.assertTrue(self.window.table.empty_label.isHidden())

        self.window.search_edit.setText("нет такого приложения")
        self.window._flush_search()
        self.assertEqual(self.window.model.rowCount(), 0)
        self.assertFalse(self.window.table.empty_label.isHidden())
        self.assertIn(
            "Ничего не найдено",
            self.window.table.empty_label.text(),
        )

        self.window.search_edit.clear()
        self.window._flush_search()
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertTrue(self.window.table.empty_label.isHidden())

    def test_search_by_path_and_process_name_in_qt(self) -> None:
        self.window._apply_filter()

        self.window.search_edit.setText("no-such-folder")
        self.window._flush_search()
        self.assertEqual(self.window.visible_ids, ["two"])
        self.assertEqual(self.window.found_label.text(), "Найдено: 1")

        self.window.search_edit.setText("DEMO.EXE")
        self.window._flush_search()
        self.assertEqual(self.window.visible_ids, ["two", "one"])
        self.assertEqual(self.window.found_label.text(), "Найдено: 2")

    def test_search_tooltip_lists_operators(self) -> None:
        tip = self.window.search_edit.toolTip()
        for operator in ("is:running", "is:favorite", "is:hidden", "is:system"):
            self.assertIn(operator, tip)
        self.assertIn("Ctrl+F", tip)
        self.assertIn("Esc", tip)

    def test_ctrl_f_focuses_search(self) -> None:
        self.window.show()
        self.window.activateWindow()
        self.window.table.setFocus()
        self.application.processEvents()

        QTest.keyClick(
            self.window,
            Qt.Key.Key_F,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.application.processEvents()

        self.assertTrue(self.window.search_edit.hasFocus())

    def test_checkbox_goes_through_controller(self) -> None:
        model: AppTableModel = self.window.model
        model.set_apps(APPS)
        index = model.index(0, COLUMN_CHECK)

        self.assertEqual(
            model.data(index, Qt.ItemDataRole.CheckStateRole),
            Qt.CheckState.Unchecked,
        )
        self.assertTrue(
            model.setData(
                index,
                Qt.CheckState.Checked,
                Qt.ItemDataRole.CheckStateRole,
            )
        )
        self.assertIn("one", self.controller.selected_ids)
        self.assertEqual(
            model.data(index, Qt.ItemDataRole.CheckStateRole),
            Qt.CheckState.Checked,
        )
        self.assertEqual(self.controller.selected_count(), 1)

    def test_mouse_click_on_checkbox_toggles_without_editor(self) -> None:
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

        row = self.window.model.app_row("one")
        assert row is not None
        index = self.window.model.index(row, COLUMN_CHECK)
        rect = self.window.table.visualRect(index)
        self.assertFalse(rect.isEmpty())
        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        self.application.processEvents()
        self.assertIn("one", self.controller.selected_ids)

        editors = [
            widget
            for widget in self.window.table.viewport().findChildren(QLineEdit)
            if widget.isVisible()
        ]
        self.assertEqual(editors, [])

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        self.application.processEvents()
        self.assertNotIn("one", self.controller.selected_ids)

    def test_check_column_is_not_editable(self) -> None:
        self.window.model.set_apps(APPS)
        index = self.window.model.index(0, COLUMN_CHECK)
        flags = self.window.model.flags(index)

        self.assertTrue(bool(flags & Qt.ItemFlag.ItemIsUserCheckable))
        self.assertFalse(bool(flags & Qt.ItemFlag.ItemIsEditable))
        self.assertEqual(
            self.window.table.editTriggers(),
            self.window.table.EditTrigger.NoEditTriggers,
        )

    def test_start_without_selection_shows_info_and_does_nothing(self) -> None:
        self.controller.apps = list(APPS)
        self.controller.selected_ids.clear()

        self.window._on_start()

        self.assertFalse(self.window.info_bar.isHidden())
        self.assertIn("Отметьте", self.window.info_bar.label.text())
        self.assertEqual(self.controller.runs, 0)

    def test_start_button_enabled_only_with_selection(self) -> None:
        self.controller.selected_ids.clear()
        self.window._update_counts()
        self.assertFalse(self.window.start_button.isEnabled())
        self.assertIn("Отметьте", self.window.start_button.toolTip())

        self.controller.selected_ids.add("one")
        self.window._update_counts()
        self.assertTrue(self.window.start_button.isEnabled())
        self.assertIn("1 приложение", self.window.start_button.toolTip())

        self.window._set_busy(True)
        self.assertFalse(self.window.start_button.isEnabled())
        self.window._set_busy(False)
        self.assertTrue(self.window.start_button.isEnabled())

        self.controller.selected_ids.clear()
        self.window._update_counts()
        self.assertFalse(self.window.start_button.isEnabled())

    def test_start_receives_clicked_selection(self) -> None:
        calls: list[tuple[set[str], set[str]]] = []

        def apply(
            selected: set[str],
            apps: list[AppInfo],
            **_options: Any,
        ) -> OperationResult:
            calls.append((set(selected), {app.id for app in apps}))
            return OperationResult()

        with tempfile.TemporaryDirectory() as directory:
            controller = AppController(
                settings_path=Path(directory) / "settings.json",
                apps_path=Path(directory) / "apps.json",
                discover=lambda _force: list(APPS),
                apply=apply,
                snapshot=lambda: ProcessSnapshot(),
                spawn=lambda worker: worker(),
            )
            controller.settings["warning_shown"] = True

            window = App(controller)
            window.show()
            window._poll_events()
            self.application.processEvents()

            row = window.model.app_row("one")
            assert row is not None
            index = window.model.index(row, COLUMN_CHECK)
            rect = window.table.visualRect(index)
            QTest.mouseClick(
                window.table.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                rect.center(),
            )
            self.application.processEvents()

            QTest.mouseClick(
                window.start_button,
                Qt.MouseButton.LeftButton,
            )
            window._poll_events()
            self.application.processEvents()
            window.close()

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], {"one"})
        self.assertEqual(calls[0][1], {"one", "two"})

    def test_running_and_protected_status_text(self) -> None:
        model: AppTableModel = self.window.model
        model.set_apps(APPS)
        model.set_running({"one", "two"})

        self.assertEqual(
            model.data(model.index(0, COLUMN_STATUS)), "запущено"
        )
        self.assertEqual(
            model.data(model.index(1, COLUMN_STATUS)), "запущено 🔒"
        )

    def test_status_text_shows_all_user_statuses(self) -> None:
        app = AppInfo(
            id="statuses",
            name="App",
            target=r"C:\Tools\app.exe",
            favorite=True,
            hidden=True,
            locked=True,
            run_as_admin=True,
        )

        self.assertEqual(
            app_status_text(app, True), "запущено ★ скрыто 🔒 от администратора"
        )
        self.assertEqual(
            app_status_text(app, False), "★ скрыто 🔒 от администратора"
        )
        self.assertEqual(
            app_status_text(APPS[0], False), "—"
        )

    def test_table_uses_custom_context_menu(self) -> None:
        self.assertEqual(
            self.window.table.contextMenuPolicy(),
            Qt.ContextMenuPolicy.CustomContextMenu,
        )

    def test_right_click_emits_row_menu_request(self) -> None:
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()
        captured: list[tuple[str, QPoint]] = []
        self.window.table.row_menu_requested.disconnect(
            self.window._on_row_menu
        )
        self.window.table.row_menu_requested.connect(
            lambda app_id, position, _source: captured.append(
                (app_id, position)
            )
        )

        row = self.window.model.app_row("one")
        assert row is not None
        index = self.window.model.index(row, COLUMN_NAME)
        point = self.window.table.visualRect(index).center()
        self.window.table._on_context_menu(point)

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][0], "one")
        self.assertIsInstance(captured[0][1], QPoint)

    def test_busy_row_does_not_open_context_menu(self) -> None:
        self.window._apply_filter()
        self.window.model.set_app_busy("one", True)
        captured: list[str] = []
        self.window.table.row_menu_requested.connect(
            lambda app_id, _position, _source: captured.append(app_id)
        )

        row = self.window.model.app_row("one")
        assert row is not None
        index = self.window.model.index(row, COLUMN_NAME)
        self.window.table._on_context_menu(
            self.window.table.visualRect(index).center()
        )

        self.assertEqual(captured, [])

    def test_row_actions_change_statuses(self) -> None:
        self.window._apply_filter()
        self.window._on_row_action("favorite", "one")
        self.window._on_row_action("locked", "one")
        self.window._on_row_action("run_as_admin", "one")
        # Скрытие последним: строка уезжает в свёрнутую группу «Скрытые».
        self.window._on_row_action("hidden", "one")

        self.assertEqual(
            self.controller.status_changes,
            [
                ("one", "favorite", True),
                ("one", "locked", True),
                ("one", "run_as_admin", True),
                ("one", "hidden", True),
            ],
        )

    def test_row_actions_ignore_busy_controller(self) -> None:
        self.controller.busy = True

        self.window._on_row_action("favorite", "one")

        self.assertEqual(self.controller.status_changes, [])

    def test_protected_app_lock_click_is_disabled(self) -> None:
        app = AppInfo(
            id="system",
            name="Системный",
            target=r"C:\Windows\System32\cmd.exe",
            system=True,
            protected=True,
        )

        actions = {item.key: item for item in app_row_actions(app, False)}
        statuses = {
            item.key: item for item in app_status_actions(app, False)
        }

        self.assertNotIn("locked", actions)
        self.assertFalse(statuses["locked"].enabled)
        self.assertEqual(
            statuses["locked"].tooltip, "Защищено системой: снять нельзя"
        )

    def test_system32_app_without_protection_can_be_locked(self) -> None:
        app = AppInfo(
            id="notepad",
            name="Блокнот",
            target=r"C:\Windows\System32\notepad.exe",
            system=True,
        )

        actions = {item.key: item for item in app_row_actions(app, False)}

        self.assertIn("locked", actions)
        self.assertTrue(actions["locked"].enabled)

    def _start_inline_rename(self) -> QLineEdit:
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()
        self.window._start_rename(APPS[0])
        self.application.processEvents()
        editor = self.window.table.viewport().findChild(QLineEdit)
        self.assertIsNotNone(editor)
        assert editor is not None
        return editor

    def test_inline_rename_saves_on_enter(self) -> None:
        editor = self._start_inline_rename()
        self.assertTrue(editor.isVisible())

        editor.setText("Новое имя")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.application.processEvents()

        self.assertEqual(self.controller.renames, [("one", "Новое имя")])
        row = self.window.model.app_row("one")
        assert row is not None
        self.assertEqual(
            self.window.model.data(
                self.window.model.index(row, COLUMN_NAME)
            ),
            "Новое имя",
        )

    def test_inline_rename_saves_on_focus_lost(self) -> None:
        editor = self._start_inline_rename()
        editor.setText("Другое имя")

        self.window.search_edit.setFocus()
        self.application.processEvents()

        self.assertEqual(self.controller.renames, [("one", "Другое имя")])

    def test_inline_rename_escape_keeps_name(self) -> None:
        editor = self._start_inline_rename()
        editor.setText("Не сохранять")

        QTest.keyClick(editor, Qt.Key.Key_Escape)
        self.application.processEvents()

        self.assertEqual(self.controller.renames, [])

    def test_empty_inline_rename_resets_custom_name(self) -> None:
        app = AppInfo(
            id="custom",
            name="Своё имя",
            target=EXISTING_TARGET,
            custom_name="Своё имя",
            original_name="Исходное",
        )
        self.controller = FakeController([app])
        self.window.close()
        self.window.deleteLater()
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

        self.window._start_rename(app)
        self.application.processEvents()
        editor = self.window.table.viewport().findChild(QLineEdit)
        self.assertIsNotNone(editor)
        assert editor is not None
        editor.clear()
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.application.processEvents()

        self.assertEqual(self.controller.renames, [])
        self.assertEqual(self.controller.reset_names, ["custom"])
        row = self.window.model.app_row("custom")
        assert row is not None
        self.assertEqual(
            self.window.model.data(
                self.window.model.index(row, COLUMN_NAME)
            ),
            "Исходное",
        )

    def test_empty_inline_rename_without_custom_name_is_noop(self) -> None:
        editor = self._start_inline_rename()
        editor.clear()

        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.application.processEvents()

        self.assertEqual(self.controller.renames, [])
        self.assertEqual(self.controller.reset_names, [])

    def test_busy_disables_checkboxes(self) -> None:
        model: AppTableModel = self.window.model
        model.set_apps(APPS)
        self.controller.busy = True

        flags = model.flags(model.index(0, COLUMN_CHECK))
        self.assertFalse(bool(flags & Qt.ItemFlag.ItemIsUserCheckable))
        self.assertFalse(
            model.setData(
                model.index(0, COLUMN_CHECK),
                Qt.CheckState.Checked,
                Qt.ItemDataRole.CheckStateRole,
            )
        )

    def test_add_menu_actions_are_wired(self) -> None:
        self.assertTrue(self.window.add_button.isEnabled())
        self.assertTrue(self.window.add_manual_action.isEnabled())
        self.assertTrue(self.window.add_running_action.isEnabled())
        self.assertIsNone(self.window.add_button.menu())

    def test_click_on_magnifier_focuses_search(self) -> None:
        self.window.show()
        self.window.table.setFocus()
        self.application.processEvents()
        self.assertFalse(self.window.search_edit.hasFocus())

        QTest.mouseClick(
            self.window.search_edit,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(8, self.window.search_edit.height() // 2),
        )
        self.application.processEvents()

        self.assertTrue(self.window.search_edit.hasFocus())
        self.assertTrue(self.window.search_field.property("focused"))

    def test_search_capsule_click_on_padding_focuses_input(self) -> None:
        self.window.show()
        self.window.table.setFocus()
        self.application.processEvents()

        QTest.mouseClick(
            self.window.search_field,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(2, self.window.search_field.height() // 2),
        )
        self.application.processEvents()

        self.assertTrue(self.window.search_edit.hasFocus())
        self.assertTrue(self.window.search_field.property("focused"))
        self.assertIn("QFrame#searchField:hover", theme.stylesheet())

    def test_initial_focus_is_on_table_not_search(self) -> None:
        self.window.show()
        self.application.processEvents()

        self.assertTrue(self.window.table.hasFocus())
        self.assertFalse(self.window.search_edit.hasFocus())
        self.assertFalse(self.window.search_field.property("focused"))

    def test_manual_add_cancel_does_nothing(self) -> None:
        with patch(
            "gui_qt.QFileDialog.getOpenFileName", return_value=("", "")
        ):
            self.window._on_add_app()
        self.assertEqual(self.controller.manual_adds, [])

    def test_manual_add_sends_file_to_controller(self) -> None:
        target = r"C:\Tools\New.exe"
        with patch(
            "gui_qt.QFileDialog.getOpenFileName", return_value=(target, "")
        ):
            self.window._on_add_app()
        self.assertEqual(self.controller.manual_adds, [("New", target)])

    def test_manual_add_reports_existing_app(self) -> None:
        target = APPS[0].target
        with patch(
            "gui_qt.QFileDialog.getOpenFileName", return_value=(target, "")
        ):
            self.window._on_add_app()

        self.assertEqual(self.controller.manual_adds, [])
        self.assertFalse(self.window.info_bar.isHidden())
        self.assertIn("уже есть", self.window.info_bar.label.text())

    def test_manual_add_shows_controller_error(self) -> None:
        target = r"C:\Tools\Broken.exe"
        with patch(
            "gui_qt.QFileDialog.getOpenFileName", return_value=(target, "")
        ), patch.object(
            self.controller,
            "add_manual_app",
            side_effect=ManualAppError("Файл не найден"),
        ):
            self.window._on_add_app()

        self.assertEqual(self.window.info_bar.severity, "error")
        self.assertIn("Файл не найден", self.window.info_bar.label.text())

    def test_add_running_opens_dialog_without_blocking(self) -> None:
        with patch(
            "gui_qt.RunningAppsDialog.exec", return_value=0
        ) as execute:
            self.window._on_add_running()
        execute.assert_called_once()

    def test_refresh_button_has_icon_and_text(self) -> None:
        button = self.window.refresh_button

        self.assertEqual(button.text(), "Обновить список")
        self.assertEqual(button.objectName(), "bottomRefreshButton")
        self.assertFalse(button.icon().isNull())
        self.assertEqual(button.iconSize(), QSize(21, 16))
        self.assertEqual(button.height(), SECONDARY_BUTTON_HEIGHT)
        self.assertIn("Обновить список", button.toolTip())
        self.assertIs(button.parent(), self.window.bottom_bar)
        self.assertFalse(hasattr(self.window, "refresh_label"))
        self.assertFalse(hasattr(self.window, "refresh_timer"))

    def test_refresh_tooltip_uses_controller_timestamp(self) -> None:
        self.controller.last_refresh_at = datetime.now(timezone.utc)
        self.window._update_refresh_tooltip()

        tip = self.window.refresh_button.toolTip()
        self.assertIn("Обновлено: только что", tip)
        self.assertIn("Точное время:", tip)

    def test_selected_count_is_plain_text_in_second_row(self) -> None:
        self.window._apply_filter()
        self.controller.selected_ids.add("one")
        self.window._update_counts()

        self.assertEqual(self.window.selected_caption.text(), "Выбрано:")
        self.assertEqual(self.window.selected_count.text(), "1")
        self.assertFalse(self.window.selected_count.isHidden())

        self.controller.selected_ids.clear()
        self.window._update_counts()
        self.assertEqual(self.window.selected_count.text(), "0")

        self.window._set_selection_summary("Запуск…", None)
        self.assertEqual(self.window.selected_caption.text(), "Запуск…")
        self.assertTrue(self.window.selected_count.isHidden())

    def test_command_bar_controls_share_one_height(self) -> None:
        self.assertEqual(self.window.search_field.height(), PLAQUE_HEIGHT)
        self.assertEqual(self.window.settings_button.height(), PLAQUE_HEIGHT)
        self.assertEqual(
            self.window.history_back.height(), HISTORY_BUTTON_SIZE
        )
        self.assertEqual(
            self.window.history_forward.height(), HISTORY_BUTTON_SIZE
        )
        plaque = self.window.findChild(QFrame, "iconPlaque")
        self.assertIsNotNone(plaque)
        self.assertEqual(
            plaque.height(), HISTORY_BUTTON_SIZE + PLAQUE_PADDING * 2
        )
        self.assertEqual(
            self.window.filters_button.height(), SECONDARY_BUTTON_HEIGHT
        )

    def test_search_field_contains_magnifier_and_add_button(self) -> None:
        field = self.window.search_field
        layout = field.layout()
        top = self.window.centralWidget().layout().itemAt(0).layout()
        self.assertIsNot(self.window.add_button.parent(), field)
        self.assertIs(self.window.refresh_button.parent(), self.window.bottom_bar)
        self.assertIsInstance(self.window.search_field, SearchField)
        self.assertEqual(self.window.search_icon.objectName(), "searchIcon")
        self.assertFalse(self.window.search_icon.pixmap().isNull())
        self.assertEqual(self.window.search_edit.objectName(), "searchInput")
        self.assertFalse(self.window.search_edit.isClearButtonEnabled())
        self.assertEqual(
            self.window.search_field.clear_button.objectName(),
            "searchClearButton",
        )
        self.assertLess(
            layout.indexOf(self.window.search_icon),
            layout.indexOf(self.window.search_edit),
        )
        self.assertGreater(
            layout.indexOf(self.window.search_edit),
            -1,
        )
        self.assertGreater(
            layout.indexOf(self.window.search_field.clear_button),
            layout.indexOf(self.window.search_edit),
        )
        self.assertLess(
            top.indexOf(self.window.add_button),
            top.indexOf(self.window.search_field),
        )
        self.assertEqual(layout.count(), 3)
        self.assertNotIn(self.window.add_button, [
            layout.itemAt(i).widget() for i in range(layout.count())
        ])
        self.assertNotIn(self.window.refresh_button, [
            layout.itemAt(i).widget() for i in range(layout.count())
        ])

    def test_search_field_border_follows_focus(self) -> None:
        self.window.show()
        self.window.search_edit.setFocus()
        self.application.processEvents()
        self.assertTrue(self.window.search_field.property("focused"))

        self.window.table.setFocus()
        self.application.processEvents()
        self.assertFalse(self.window.search_field.property("focused"))

    def test_command_pills_live_in_one_plaque(self) -> None:
        plaque = self.window.findChild(QFrame, "commandPlaque")

        self.assertIsNotNone(plaque)
        self.assertEqual(plaque.height(), COMMAND_PLAQUE_HEIGHT)
        self.assertEqual(self.window.start_button.text(), "СТАРТ")
        self.assertEqual(self.window.start_button.objectName(), "primaryPill")
        self.assertEqual(self.window.stop_button.objectName(), "ghostPill")
        for button in (
            self.window.start_button,
            self.window.stop_button,
        ):
            self.assertIs(button.parent(), plaque)
        self.assertIsNot(
            self.window.clear_selection_button.parent(), plaque
        )
        self.assertEqual(
            self.window.clear_selection_button.objectName(),
            "clearSelectionButton",
        )

    def test_second_row_has_filters_and_selection_group(self) -> None:
        self.assertFalse(self.window.filters_button.isChecked())
        self.assertEqual(self.window.filters_button.text(), "Фильтры")
        self.assertFalse(self.window.filters_button.icon().isNull())
        self.assertEqual(
            self.window.filters_button.height(), SECONDARY_BUTTON_HEIGHT
        )
        self.assertEqual(
            self.window.clear_selection_button.height(),
            SECONDARY_BUTTON_HEIGHT,
        )
        self.assertFalse(hasattr(self.window, "body_splitter"))
        self.assertFalse(hasattr(self.window, "side_splitter"))

    def test_bottom_bar_is_transparent_strip_under_full_width_table(self) -> None:
        self.window.show()
        self.application.processEvents()
        central = self.window.centralWidget()
        card = self.window.table_card
        margin = 12
        self.assertEqual(card.width(), central.width() - margin * 2)
        self.assertEqual(card.geometry().left(), margin)
        self.assertEqual(
            card.geometry().right(), central.width() - margin - 1
        )
        self.assertEqual(self.window.bottom_bar.width(), central.width())
        self.assertEqual(self.window.bottom_bar.geometry().left(), 0)
        self.assertEqual(
            card.geometry().bottom() + 1,
            self.window.bottom_bar.geometry().top(),
        )
        self.assertEqual(self.window.bottom_bar.height(), BOTTOM_BAR_HEIGHT)
        qss = self.application.styleSheet()
        block = qss.split("QFrame#bottomBar {", 1)[1].split("}", 1)[0]
        self.assertIn("background: transparent", block)
        self.assertIn("border: none", block)
        card_block = qss.split("QFrame#tableCard {", 1)[1].split("}", 1)[0]
        self.assertIn("border-radius: 12px", card_block)

    def test_second_row_controls_follow_size_hierarchy(self) -> None:
        self.window.show()
        self.application.processEvents()
        for button in (
            self.window.filters_button,
            self.window.clear_selection_button,
            self.window.refresh_button,
            self.window.details_toggle_button,
        ):
            self.assertEqual(button.height(), SECONDARY_BUTTON_HEIGHT)
        for button in (
            self.window.start_button,
            self.window.stop_button,
            self.window.create_profile_button,
        ):
            self.assertEqual(button.height(), COMMAND_BUTTON_HEIGHT)
        plaques = (
            self.window.profiles_plaque,
            self.window.start_button.parentWidget(),
        )
        for plaque in plaques:
            self.assertEqual(plaque.height(), COMMAND_PLAQUE_HEIGHT)
        self.assertEqual(
            len({plaque.geometry().top() for plaque in plaques}), 1
        )
        self.assertEqual(
            self.window.filters_button.parentWidget(),
            self.window.centralWidget(),
        )
        self.assertEqual(
            self.window.clear_selection_button.parentWidget(),
            self.window.centralWidget(),
        )
        qss = self.application.styleSheet()
        filters_block = qss.split(
            "QPushButton#filtersToggle, QPushButton#clearSelectionButton,",
            1,
        )[1].split("}", 1)[0]
        self.assertIn("background: transparent", filters_block)
        self.assertIn("border: none", filters_block)

    def test_history_buttons_are_icon_only(self) -> None:
        self.assertEqual(self.window.history_back.text(), "")
        self.assertEqual(self.window.history_forward.text(), "")
        self.assertFalse(self.window.history_back.icon().isNull())
        self.assertFalse(self.window.history_forward.icon().isNull())
        self.assertIn("Ctrl+Z", self.window.history_back.toolTip())
        self.assertIn("Ctrl+Y", self.window.history_forward.toolTip())

    def test_escape_in_search_clears_it_and_returns_focus(self) -> None:
        self.window.show()
        self.window.search_edit.setText("поиск")
        self.window.search_edit.setFocus()
        self.application.processEvents()

        QTest.keyClick(self.window.search_edit, Qt.Key.Key_Escape)
        self.application.processEvents()

        self.assertEqual(self.window.search_edit.text(), "")
        self.assertTrue(self.window.table.hasFocus())

    def test_click_outside_search_clears_its_focus(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.window.search_edit.setFocus()
        self.application.processEvents()
        self.assertTrue(self.window.search_edit.hasFocus())

        QTest.mouseClick(
            self.window.centralWidget(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(4, 4),
        )
        self.application.processEvents()

        self.assertFalse(self.window.search_edit.hasFocus())
        self.assertTrue(self.window.table.hasFocus())

    def test_click_on_popup_clears_search_focus(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.window._details_open = True
        self.window._apply_details_state()
        self.application.processEvents()
        self.window.search_edit.setFocus()
        self.application.processEvents()
        self.assertTrue(self.window.search_edit.hasFocus())

        QTest.mouseClick(
            self.window.log_box,
            Qt.MouseButton.LeftButton,
            pos=QPoint(10, 10),
        )
        self.application.processEvents()

        self.assertFalse(self.window.search_edit.hasFocus())

    def test_status_row_is_gone(self) -> None:
        self.assertFalse(hasattr(self.window, "status_label"))
        self.assertFalse(hasattr(self.window, "select_all_button"))
        self.assertFalse(hasattr(self.window, "clear_all_button"))

    def test_settings_button_is_icon_only_and_enabled(self) -> None:
        self.assertTrue(self.window.settings_button.isEnabled())
        self.assertEqual(self.window.settings_button.text(), "")
        self.assertFalse(self.window.settings_button.icon().isNull())
        self.assertEqual(self.window.settings_button.toolTip(), "Настройки")

    def test_bottom_bar_has_toggle_refresh_and_summary(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.application.processEvents()

        bar = self.window.bottom_bar
        self.assertEqual(bar.height(), BOTTOM_BAR_HEIGHT)
        self.assertTrue(bar.isVisible())
        self.assertTrue(self.window.table.isVisible())
        self.assertFalse(self.window._details_open)
        self.assertFalse(self.window.popup_host.isVisible())
        self.assertTrue(self.window.summary_widget.isVisible())
        self.assertFalse(self.window.summary_box.isVisible())
        self.assertFalse(self.window.log_box.isVisible())
        self.assertEqual(self.window.found_label.text(), "Найдено: 2")
        self.assertEqual(self.window.running_label.text(), "Запущено: 0")
        self.assertIn("Обновлено:", self.window.updated_label.text())

        toggle = self.window.details_toggle_button
        self.assertEqual(toggle.text(), "Журнал и сводка")
        self.assertFalse(toggle.icon().isNull())
        self.assertEqual(toggle.toolTip(), "Показать журнал и сводку")
        refresh_x = self.window.refresh_button.mapTo(bar, QPoint(0, 0)).x()
        updated_x = self.window.updated_label.mapTo(bar, QPoint(0, 0)).x()
        found_x = self.window.found_label.mapTo(bar, QPoint(0, 0)).x()
        running_x = self.window.running_label.mapTo(bar, QPoint(0, 0)).x()
        self.assertLess(refresh_x, updated_x)
        self.assertLess(updated_x, found_x)
        self.assertLess(found_x, running_x)
        self.assertLess(running_x, toggle.x())

    def test_details_toggle_opens_overlay_without_shrinking_table(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.application.processEvents()
        table_rect = self.window.table.geometry()
        bar_top = self.window.bottom_bar.geometry().top()

        self.window.details_toggle_button.click()
        self.assertTrue(self.window._details_open)
        self.assertTrue(self.controller.ui_settings()["details_open"])
        self.assertTrue(self.window.popup_host.isVisible())
        QTest.qWait(POPUP_ANIMATION_MS + 40)
        self.application.processEvents()

        self.assertTrue(self.window.summary_widget.isVisible())
        self.assertTrue(self.window.bottom_bar.isVisible())
        self.assertEqual(self.window.table.geometry(), table_rect)
        self.assertEqual(self.window._details_tab, "log")
        self.assertFalse(self.window.summary_box.isVisible())
        self.assertTrue(self.window.log_box.isVisible())
        self.assertEqual(
            self.window.details_toggle_button.text(), "Журнал и сводка"
        )
        self.assertEqual(
            self.window.details_toggle_button.toolTip(),
            "Скрыть журнал и сводку",
        )
        self.assertIsNotNone(self.window._popup_opacity)
        self.assertAlmostEqual(self.window._popup_opacity.opacity(), 1.0)
        self.assertIsNone(self.window._popup_animation)

        viewport = self.window.table.viewport()
        view_origin = viewport.mapTo(
            self.window.centralWidget(), QPoint(0, 0)
        )
        host = self.window.popup_host.geometry()
        self.assertEqual(
            host.height(),
            DETAILS_POPUP_HEIGHT + 2 * DETAILS_POPUP_SHADOW_PAD,
        )
        card_top = host.top() + DETAILS_POPUP_SHADOW_PAD
        card_bottom = card_top + DETAILS_POPUP_HEIGHT
        self.assertEqual(
            card_bottom,
            min(
                view_origin.y() + viewport.height(),
                bar_top - DETAILS_POPUP_GAP,
            ),
        )
        self.assertEqual(
            host.left() + DETAILS_POPUP_SHADOW_PAD,
            view_origin.x() + DETAILS_POPUP_SIDE_INSET,
        )
        self.assertEqual(
            host.width() - 2 * DETAILS_POPUP_SHADOW_PAD,
            viewport.width() - 2 * DETAILS_POPUP_SIDE_INSET,
        )
        self.assertEqual(
            self.window.details_popup.height(), DETAILS_POPUP_HEIGHT
        )
        self.assertGreater(card_top, table_rect.top())
        self.assertLess(card_top, table_rect.bottom())

        self.window.details_toggle_button.click()
        self.assertFalse(self.window._details_open)
        QTest.qWait(POPUP_ANIMATION_MS + 40)
        self.application.processEvents()
        self.assertFalse(self.window.popup_host.isVisible())
        self.assertEqual(self.window.table.geometry(), table_rect)
        self.assertTrue(self.window.bottom_bar.isVisible())
        self.assertTrue(self.window.summary_widget.isVisible())
        self.assertEqual(
            self.window.details_toggle_button.toolTip(),
            "Показать журнал и сводку",
        )

    def test_details_popup_close_button_hides_it(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.window._details_open = True
        self.window._apply_details_state()
        self.application.processEvents()
        self.assertTrue(self.window.popup_host.isVisible())

        self.window.details_close_button.click()
        QTest.qWait(POPUP_ANIMATION_MS + 40)
        self.application.processEvents()

        self.assertFalse(self.window._details_open)
        self.assertFalse(self.window.popup_host.isVisible())
        self.assertFalse(self.controller.ui_settings()["details_open"])

    def test_details_open_restored_from_settings(self) -> None:
        self.controller.settings["ui"] = {"details_open": True}
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window.show()
        self.application.processEvents()

        self.assertTrue(window._details_open)
        self.assertTrue(window.popup_host.isVisible())
        self.assertTrue(window.log_box.isVisible())
        self.assertFalse(window.summary_box.isVisible())
        self.assertEqual(
            window.popup_host.height(),
            DETAILS_POPUP_HEIGHT + 2 * DETAILS_POPUP_SHADOW_PAD,
        )
        window.close()

    def test_details_tabs_switch_summary_and_log(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.window._details_open = True
        self.window._apply_details_state()
        self.application.processEvents()

        self.assertEqual(self.window.log_tab_button.text(), "Журнал")
        self.assertEqual(self.window.summary_tab_button.text(), "Сводка")
        self.assertLess(
            self.window.log_tab_button.x(),
            self.window.summary_tab_button.x(),
        )
        self.assertEqual(
            self.window.log_tab_button.height(), DETAILS_HEAD_HEIGHT
        )
        self.assertEqual(
            self.window.summary_tab_button.height(), DETAILS_HEAD_HEIGHT
        )
        self.assertEqual(self.window._details_tab, "log")
        self.assertTrue(self.window.log_box.isVisible())
        self.assertFalse(self.window.summary_box.isVisible())
        self.assertTrue(self.window.log_tab_button.isChecked())
        self.assertFalse(self.window.summary_tab_button.isChecked())
        self.assertEqual(self.window.log_text.objectName(), "logView")

        self.window.summary_tab_button.click()
        self.application.processEvents()
        self.assertEqual(self.window._details_tab, "summary")
        self.assertTrue(self.window.summary_box.isVisible())
        self.assertFalse(self.window.log_box.isVisible())
        self.assertTrue(self.window.summary_tab_button.isChecked())
        self.assertFalse(self.window.log_tab_button.isChecked())

        self.window.log_tab_button.click()
        self.application.processEvents()
        self.assertEqual(self.window._details_tab, "log")
        self.assertFalse(self.window.summary_box.isVisible())
        self.assertTrue(self.window.log_box.isVisible())

        self.window._select_details_tab("bogus")
        self.assertEqual(self.window._details_tab, "log")

    def test_failed_details_toggle_is_logged_and_stays_collapsed(self) -> None:
        with patch.object(
            self.controller, "set_ui_setting", return_value=False
        ):
            self.window._on_details_toggled()

        self.assertFalse(self.window._details_open)
        self.assertIn(
            "Не удалось сохранить", self.window.log_text.toPlainText()
        )

    def test_failed_setting_change_is_logged(self) -> None:
        with patch.object(
            self.controller, "set_ui_setting", return_value=False
        ):
            self.window._on_setting_changed("show_path", False)

        self.assertFalse(self.window.table.isColumnHidden(COLUMN_PATH))
        self.assertIn("Не удалось сохранить", self.window.log_text.toPlainText())

    def test_show_path_setting_reveals_and_hides_column(self) -> None:
        self.assertFalse(self.window.table.isColumnHidden(COLUMN_PATH))

        self.window._on_setting_changed("show_path", False)

        self.assertTrue(self.window.table.isColumnHidden(COLUMN_PATH))
        self.assertFalse(self.controller.ui_settings()["show_path"])

        self.window._on_setting_changed("show_path", True)

        self.assertFalse(self.window.table.isColumnHidden(COLUMN_PATH))
        self.assertTrue(self.controller.ui_settings()["show_path"])

    def test_show_checkboxes_setting_hides_column(self) -> None:
        self.assertFalse(self.window.table.isColumnHidden(COLUMN_CHECK))

        self.window._on_setting_changed("show_checkboxes", False)

        self.assertTrue(self.window.table.isColumnHidden(COLUMN_CHECK))
        self.assertFalse(self.controller.ui_settings()["show_checkboxes"])

        self.window._on_setting_changed("show_checkboxes", True)

        self.assertFalse(self.window.table.isColumnHidden(COLUMN_CHECK))

    def test_settings_dialog_emits_checkbox_toggle(self) -> None:
        dialog = SettingsDialog({"show_checkboxes": True}, self.window)
        self.addCleanup(dialog.deleteLater)

        emitted: list[tuple[str, bool]] = []
        dialog.setting_changed.connect(
            lambda key, value: emitted.append((key, value))
        )
        dialog.show_checkboxes_checkbox.setChecked(False)

        self.assertEqual(emitted, [("show_checkboxes", False)])

    def test_settings_dialog_closes_without_extra_save(self) -> None:
        dialog = SettingsDialog({"show_path": False}, self.window)
        self.addCleanup(dialog.deleteLater)

        dialog.show_path_checkbox.setChecked(True)
        dialog.close_button.click()

        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.controller.saved, 0)

    def test_table_fills_window_and_all_columns_are_resizable(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.application.processEvents()

        header = self.window.table.horizontalHeader()
        for column in range(len(HEADERS) - 1):
            self.assertEqual(
                header.sectionResizeMode(column),
                QHeaderView.ResizeMode.Interactive,
                column,
            )
        self.assertEqual(
            header.sectionResizeMode(len(HEADERS) - 1),
            QHeaderView.ResizeMode.Stretch,
        )
        self.assertFalse(header.stretchLastSection())
        self.assertEqual(
            header.length(), self.window.table.viewport().width()
        )

        table = self.window.table
        # Таблица занимает карточку за вычетом 1 px рамки с каждой стороны.
        expected_width = self.window.table_card.contentsRect().width() - 2
        self.assertEqual(table.width(), expected_width)
        width = table.width()

        self.window.resize(1800, 950)
        self.application.processEvents()

        self.assertGreaterEqual(table.width(), width)
        self.assertGreater(table.width(), 800)

    def test_columns_have_starting_widths(self) -> None:
        self.controller.settings["ui"] = {"column_widths_custom": False}
        self.window.apply_saved_column_widths()
        self.window._on_setting_changed("show_path", True)
        self.window._apply_filter()
        table = self.window.table
        header = table.horizontalHeader()

        for column in (
            COLUMN_CHECK,
            COLUMN_STATUS,
            COLUMN_NAME,
            COLUMN_PATH,
        ):
            with self.subTest(column=column):
                self.assertGreaterEqual(
                    table.columnWidth(column),
                    max(
                        table.sizeHintForColumn(column),
                        header.sectionSizeHint(column),
                    ),
                )

    def test_saved_column_widths_are_applied_and_saved(self) -> None:
        self.controller.settings["ui"] = {
            "show_path": True,
            "column_widths_custom": True,
            "column_widths": {
                "check": 60,
                "status": 200,
                "name": 400,
                "path": 350,
            },
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)

        for column, expected in (
            (COLUMN_CHECK, 60),
            (COLUMN_STATUS, 200),
            (COLUMN_NAME, 400),
            (COLUMN_PATH, 350),
        ):
            self.assertEqual(window.table.columnWidth(column), expected)

        window.table.setColumnWidth(COLUMN_NAME, 444)
        window._column_save_timer.stop()
        window._save_column_widths()

        saved = self.controller.ui_settings()["column_widths"]
        self.assertEqual(saved["check"], 60)
        self.assertEqual(saved["status"], 200)
        self.assertEqual(saved["name"], 444)
        self.assertEqual(saved["path"], 350)
        self.assertTrue(
            self.controller.ui_settings()["column_widths_custom"]
        )

    def test_fresh_window_uses_calibrated_defaults(self) -> None:
        window = self.window
        self.assertEqual((window.width(), window.height()), (1280, 720))
        self.assertEqual(window.minimumSize(), QSize(760, 560))
        self.assertFalse(window._filters_open)
        self.assertTrue(window.filter_host.isHidden())
        self.assertFalse(window.filters_button.isChecked())
        for column, expected in (
            (COLUMN_CHECK, 50),
            (COLUMN_STATUS, 120),
            (COLUMN_NAME, 320),
        ):
            with self.subTest(column=column):
                self.assertEqual(window.table.columnWidth(column), expected)
        self.assertFalse(window.table.isColumnHidden(COLUMN_PATH))
        self.assertEqual(
            self.controller.ui_settings()["column_widths"]["path"], 600
        )

    def test_reset_ui_settings_restores_defaults_after_confirmation(self) -> None:
        window = self.window
        window._on_setting_changed("show_path", False)
        window._on_setting_changed("show_checkboxes", False)
        window.filters_button.click()
        window.resize(900, 600)
        dialog = SettingsDialog(self.controller.ui_settings(), window)
        self.addCleanup(dialog.deleteLater)
        dialog.layout().activate()
        self.assertFalse(dialog.reset_ui_button.isHidden())
        self.assertTrue(
            dialog.rect().contains(dialog.reset_ui_button.geometry())
        )
        self.assertGreaterEqual(
            dialog.reset_ui_button.width(),
            dialog.reset_ui_button.sizeHint().width(),
        )
        dialog.reset_ui_requested.connect(
            lambda: window._on_reset_ui_settings(dialog)
        )

        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Cancel,
        ) as ask:
            dialog.reset_ui_button.click()
        ask.assert_called_once()
        self.assertFalse(dialog.show_path_checkbox.isChecked())
        self.assertFalse(dialog.show_checkboxes_checkbox.isChecked())
        self.assertFalse(self.controller.ui_settings()["show_path"])

        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            dialog.reset_ui_button.click()

        settings = self.controller.ui_settings()
        self.assertTrue(settings["show_path"])
        self.assertTrue(settings["show_checkboxes"])
        self.assertTrue(settings["column_widths_custom"])
        self.assertEqual(
            settings["column_widths"],
            {"check": 50, "status": 120, "name": 320, "path": 600},
        )
        self.assertFalse(settings["filters_open"])
        self.assertEqual(
            settings["dialog_sizes"]["settings"], (940, 480)
        )
        self.assertEqual(
            settings["dialog_sizes"]["running_apps"], (840, 480)
        )
        self.assertFalse(window._filters_open)
        self.assertTrue(window.filter_host.isHidden())
        self.assertFalse(window.table.isColumnHidden(COLUMN_PATH))
        self.assertFalse(window.table.isColumnHidden(COLUMN_CHECK))
        self.assertEqual((window.width(), window.height()), (1280, 720))
        self.assertTrue(dialog.show_path_checkbox.isChecked())
        self.assertTrue(dialog.show_checkboxes_checkbox.isChecked())
        self.assertEqual((dialog.width(), dialog.height()), (940, 480))
        self.assertIn("Оформление сброшено", window.log_text.toPlainText())

    def test_dialog_size_is_remembered_and_applied(self) -> None:
        dialog = SettingsDialog({}, self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.resize(700, 500)
        saved_before = self.controller.saved

        self.window._remember_dialog_size(dialog, DIALOG_SETTINGS)

        self.assertEqual(self.controller.saved, saved_before + 1)
        self.assertEqual(
            self.controller.ui_settings()["dialog_sizes"]["settings"],
            (700, 500),
        )
        second = SettingsDialog(self.controller.ui_settings(), self.window)
        self.addCleanup(second.deleteLater)
        apply_dialog_size(
            second, self.window._ui_dialog_sizes(), DIALOG_SETTINGS
        )
        self.assertEqual((second.width(), second.height()), (700, 500))

    def test_old_action_widths_are_dropped(self) -> None:
        self.controller.settings["ui"] = {
            "column_widths_custom": True,
            "column_widths": {
                "check": 60,
                "status": 200,
                "more": 40,
                "name": 400,
                "path": 350,
            },
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)

        self.assertEqual(window.table.columnWidth(COLUMN_STATUS), 200)
        self.assertEqual(window.table.columnWidth(COLUMN_NAME), 400)

    def test_all_columns_have_headers(self) -> None:
        model = self.window.model

        expected = {
            COLUMN_STATUS: "Состояние",
            COLUMN_NAME: "Приложение",
            COLUMN_PATH: "Путь",
        }
        self.assertEqual(
            model.headerData(COLUMN_CHECK, Qt.Orientation.Horizontal), ""
        )
        self.assertIsInstance(
            self.window.table.horizontalHeader(), CenteredCheckHeader
        )
        self.assertIn(
            "Сортировать",
            model.headerData(
                COLUMN_CHECK,
                Qt.Orientation.Horizontal,
                Qt.ItemDataRole.ToolTipRole,
            ),
        )
        for column, title in expected.items():
            with self.subTest(column=column):
                self.assertEqual(
                    model.headerData(column, Qt.Orientation.Horizontal),
                    title,
                )

    def test_header_row_is_always_visible(self) -> None:
        header = self.window.table.horizontalHeader()

        self.assertFalse(header.isHidden())
        self.window._on_setting_changed("show_path", True)
        self.assertFalse(header.isHidden())
        self.window._on_setting_changed("show_path", False)
        self.assertFalse(header.isHidden())

    def test_more_button_has_no_separate_column(self) -> None:
        self.assertNotIn(
            "more", self.controller.ui_settings()["column_widths"]
        )
        self.assertEqual(
            self.window.table.horizontalHeader().count(), 5
        )

    def test_path_column_has_full_target_and_fixed_tooltip(self) -> None:
        model = self.window.model
        model.set_apps(APPS)
        index = model.index(0, COLUMN_PATH)

        self.assertEqual(model.data(index), APPS[0].target)
        self.assertEqual(
            model.data(index, Qt.ItemDataRole.ToolTipRole),
            "Путь к файлу",
        )

    def test_cell_tooltips_are_short_column_hints(self) -> None:
        model = self.window.model
        model.set_apps(APPS)

        expected = {
            COLUMN_STATUS: "Переключить статус",
            COLUMN_NAME: "Переименовать (F2)",
            COLUMN_PATH: "Путь к файлу",
        }
        for column, tooltip in expected.items():
            with self.subTest(column=column):
                self.assertEqual(
                    model.data(
                        model.index(0, column),
                        Qt.ItemDataRole.ToolTipRole,
                    ),
                    tooltip,
                )

    def test_table_elides_long_cells(self) -> None:
        self.assertEqual(
            self.window.table.textElideMode(), Qt.TextElideMode.ElideRight
        )

    def test_settings_dialog_emits_path_toggle(self) -> None:
        dialog = SettingsDialog({"show_path": True}, self.window)
        self.addCleanup(dialog.deleteLater)

        self.assertTrue(dialog.show_path_checkbox.isChecked())

        emitted: list[tuple[str, bool]] = []
        dialog.setting_changed.connect(
            lambda key, value: emitted.append((key, value))
        )
        dialog.show_path_checkbox.setChecked(False)

        self.assertEqual(emitted, [("show_path", False)])

    def test_settings_dialog_has_no_actions_column_toggle(self) -> None:
        dialog = SettingsDialog({}, self.window)
        self.addCleanup(dialog.deleteLater)

        self.assertFalse(hasattr(dialog, "context_actions_checkbox"))

    def test_security_toggle_requires_confirmation(self) -> None:
        dialog = SettingsDialog(
            {},
            self.window,
            security={"allow_close_system_protected": False},
        )
        self.addCleanup(dialog.deleteLater)
        emitted: list[tuple[str, bool]] = []
        dialog.security_setting_changed.connect(
            lambda key, value: emitted.append((key, value))
        )

        with patch(
            "gui_qt.QMessageBox.warning",
            return_value=QMessageBox.StandardButton.Cancel,
        ) as ask:
            dialog.allow_protected_close_checkbox.setChecked(True)
        ask.assert_called_once()
        self.assertFalse(dialog.allow_protected_close_checkbox.isChecked())
        self.assertEqual(emitted, [])

        with patch(
            "gui_qt.QMessageBox.warning",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            dialog.allow_protected_close_checkbox.setChecked(True)
        self.assertTrue(dialog.allow_protected_close_checkbox.isChecked())
        self.assertEqual(
            emitted, [("allow_close_system_protected", True)]
        )

        dialog.allow_protected_close_checkbox.setChecked(False)
        self.assertEqual(
            emitted,
            [
                ("allow_close_system_protected", True),
                ("allow_close_system_protected", False),
            ],
        )

    def test_security_setting_handler_updates_summary_notice(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.window._details_open = True
        self.window._select_details_tab("summary")
        self.window._apply_details_state()
        self.application.processEvents()
        self.window._plan_signature = None
        self.window._update_plan_panel()
        self.application.processEvents()
        self.assertFalse(
            self.window.summary_box._notice_label.isVisible()
        )

        self.window._on_security_setting_changed(
            "allow_close_system_protected", True
        )
        self.assertTrue(
            self.controller.security_settings()["allow_close_system_protected"]
        )
        self.window._update_plan_panel()
        self.application.processEvents()
        self.assertTrue(
            self.window.summary_box._notice_label.isVisible()
        )
        self.assertIn(
            "защита",
            self.window.summary_box._notice_label.text().casefold(),
        )

    def test_row_menu_matches_more_column_actions(self) -> None:
        self.window._apply_filter()
        menu = self.window._row_menu(APPS[0])
        self.addCleanup(menu.deleteLater)

        keys = [
            action.data()
            for action in menu.actions()
            if not action.isSeparator() and action.data() is not None
        ]
        self.assertEqual(
            keys, [item.key for item in app_row_actions(APPS[0], False)]
        )

    def test_row_menu_groups_are_separated(self) -> None:
        self.window._apply_filter()
        menu = self.window._row_menu(APPS[0])
        self.addCleanup(menu.deleteLater)

        layout = [
            "separator"
            if action.isSeparator()
            else "header"
            if action.data() is None
            else str(action.data())
            for action in menu.actions()
        ]

        self.assertEqual(
            layout,
            [
                "header",
                "separator",
                "launch",
                "separator",
                "favorite",
                "hidden",
                "locked",
                "run_as_admin",
                "rename",
                "separator",
                "open_location",
            ],
        )

    def test_row_menu_has_no_top_separator_line(self) -> None:
        self.window._apply_filter()
        menu = self.window._row_menu(APPS[0])
        self.addCleanup(menu.deleteLater)

        first = menu.actions()[0]
        self.assertFalse(first.isSeparator())
        label = first.defaultWidget()
        self.assertEqual(label.objectName(), "menuHeader")
        self.assertEqual(label.text(), "Блокнот")


    def test_first_run_window_has_centered_sources_and_start_button(self) -> None:
        window = FirstRunWindow()
        self.addCleanup(window.deleteLater)

        self.assertEqual(window.windowTitle(), "AppDeck")
        self.assertEqual(window.objectName(), "firstRunWindow")
        self.assertEqual(
            list(window.source_checkboxes),
            ["shortcuts", "registry", "uwp", "portable"],
        )
        self.assertTrue(
            all(box.isChecked() for box in window.source_checkboxes.values())
        )
        self.assertEqual(
            window.sources(),
            {"shortcuts": True, "registry": True, "uwp": True, "portable": True},
        )
        self.assertEqual(window.start_button.text(), "Начать")
        self.assertEqual(window.start_button.objectName(), "firstRunStart")
        self.assertTrue(window.start_button.isDefault())
        self.assertEqual(QApplication.instance().styleSheet().count("firstRunTitle"), 1)

        window.source_checkboxes["portable"].setChecked(False)
        self.assertFalse(window.sources()["portable"])

    def test_first_run_only_checked_language_card_is_highlighted(self) -> None:
        window = FirstRunWindow()
        self.addCleanup(window.deleteLater)
        window.show()
        self.application.processEvents()
        selected = [
            key
            for key, card in window.language_cards.items()
            if card.property("selected")
        ]
        self.assertEqual(selected, [window.language()])
        checked = [
            key
            for key, card in window.language_cards.items()
            if card.isChecked()
        ]
        self.assertEqual(checked, [window.language()])
        self.assertNotIn(
            "QFrame#choiceCard:focus",
            QApplication.instance().styleSheet(),
        )

    def test_first_run_window_accepts_and_restores_saved_sources(self) -> None:
        window = FirstRunWindow(
            {"shortcuts": True, "registry": False, "uwp": True, "portable": False}
        )
        self.addCleanup(window.deleteLater)
        self.assertTrue(window.source_checkboxes["shortcuts"].isChecked())
        self.assertFalse(window.source_checkboxes["registry"].isChecked())
        self.assertFalse(window.source_checkboxes["portable"].isChecked())

        window.start_button.click()
        self.assertEqual(window.result(), QDialog.DialogCode.Accepted)

    def test_settings_dialog_shows_scan_sources_and_emits_changes(self) -> None:
        dialog = SettingsDialog(
            {},
            self.window,
            scan_sources={
                "shortcuts": True,
                "registry": False,
                "uwp": True,
                "portable": True,
            },
        )
        self.addCleanup(dialog.deleteLater)
        emitted: list[tuple[str, bool]] = []
        dialog.scan_source_changed.connect(
            lambda key, value: emitted.append((key, value))
        )

        self.assertFalse(dialog.scan_source_checkboxes["registry"].isChecked())
        dialog.scan_source_checkboxes["registry"].setChecked(True)
        dialog.scan_source_checkboxes["uwp"].setChecked(False)

        self.assertEqual(
            emitted, [("registry", True), ("uwp", False)]
        )

    def test_scan_source_change_saves_without_dialog_or_rescan(self) -> None:
        with patch("gui_qt.QMessageBox.question") as ask:
            self.window._on_scan_source_changed("uwp", False, self.window)

        ask.assert_not_called()
        self.assertFalse(self.controller.scan["uwp"])
        self.assertEqual(self.controller.load_calls, [])

        self.window._on_scan_source_changed("uwp", True, self.window)
        self.assertTrue(self.controller.scan["uwp"])
        self.assertEqual(self.controller.load_calls, [])

    def test_busy_overlay_covers_rows_during_scan_only(self) -> None:
        self.assertFalse(self.window.busy_overlay.active)
        self.assertTrue(self.window.busy_overlay.isHidden())

        self.controller.busy = True
        self.controller.busy_hides_rows = True
        self.controller.busy_reason = "Обновление списка…"
        self.window._handle_event(ControllerEvent("busy", True))
        self.assertTrue(self.window.busy_overlay.active)
        self.assertFalse(self.window.busy_overlay.isHidden())
        self.assertEqual(
            self.window.busy_overlay.message(), "Обновление списка…"
        )
        self.assertEqual(
            self.window.busy_overlay.geometry(),
            self.window.table.viewport().rect(),
        )

        self.controller.busy = False
        self.controller.busy_hides_rows = False
        self.controller.busy_reason = ""
        self.window._handle_event(ControllerEvent("busy", False))
        self.assertFalse(self.window.busy_overlay.active)

    def test_busy_run_does_not_hide_rows(self) -> None:
        self.controller.busy = True
        self.controller.busy_hides_rows = False
        self.controller.busy_reason = "Запуск выбранных приложений…"
        self.window._handle_event(ControllerEvent("busy", True))
        self.assertFalse(self.window.busy_overlay.active)
        self.assertFalse(self.window.start_button.isEnabled())
        self.controller.busy = False
        self.controller.busy_reason = ""
        self.window._handle_event(ControllerEvent("busy", False))

    def test_first_run_window_is_clickable_multistep_wizard(self) -> None:
        import gui_qt

        window = FirstRunWindow(ui={"language": "en", "theme": "light"})
        self.addCleanup(window.deleteLater)
        window.show()
        self.application.processEvents()

        self.assertEqual(window.current_step, 0)
        self.assertFalse(window.back_button.isVisible())
        self.assertFalse(window.start_button.isVisible())
        self.assertTrue(window.next_button.isVisible())
        self.assertTrue(window.language_cards["en"].isChecked())
        self.assertEqual(window.next_button.text(), "Далее")

        self.addCleanup(
            lambda: (
                i18n.set_language("ru"),
                gui_qt.refresh_texts(),
            )
        )
        card = window.language_cards["zh"]
        QTest.mouseClick(
            card, Qt.MouseButton.LeftButton, pos=card.rect().center()
        )
        self.application.processEvents()
        self.assertEqual(window.language(), "zh")
        self.assertTrue(window.language_cards["zh"].isChecked())
        self.assertFalse(window.language_cards["en"].isChecked())
        self.assertEqual(window.next_button.text(), "下一步")
        self.assertEqual(i18n.active_language(), "zh")
        titles = [
            label.text()
            for label in window.welcome_page.findChildren(QLabel)
            if label.objectName() == "featureTitle"
        ]
        self.assertIn("选择应用程序", titles)

        card = window.language_cards["ru"]
        QTest.mouseClick(
            card, Qt.MouseButton.LeftButton, pos=card.rect().center()
        )
        self.application.processEvents()
        self.assertTrue(window.language_cards["ru"].isChecked())
        self.assertFalse(window.language_cards["zh"].isChecked())
        self.assertEqual(window.language(), "ru")
        self.assertEqual(window.next_button.text(), "Далее")

        window.next_button.click()
        self.assertEqual(window.current_step, 1)
        self.assertEqual(
            window.step_stack.currentWidget(), window.welcome_page
        )
        window.next_button.click()
        self.assertEqual(window.current_step, 2)
        self.assertTrue(window.theme_cards["light"].isChecked())
        theme_card = window.theme_cards["dark"]
        QTest.mouseClick(
            theme_card, Qt.MouseButton.LeftButton, pos=theme_card.rect().center()
        )
        self.assertEqual(window.theme_choice(), "dark")
        self.assertEqual(window.appearance(), {"language": "ru", "theme": "dark"})

        window.next_button.click()
        self.assertEqual(window.current_step, 3)
        self.assertTrue(window.start_button.isVisible())
        self.assertFalse(window.next_button.isVisible())
        self.assertTrue(window.back_button.isVisible())

        source_card = window.source_cards["portable"]
        self.assertTrue(window.source_checkboxes["portable"].isChecked())
        QTest.mouseClick(
            source_card,
            Qt.MouseButton.LeftButton,
            pos=source_card.rect().center(),
        )
        self.assertFalse(window.source_checkboxes["portable"].isChecked())

        window.back_button.click()
        self.assertEqual(window.current_step, 2)
        window.next_button.click()
        self.assertEqual(window.current_step, 3)
        window.start_button.click()
        self.assertEqual(window.result(), QDialog.DialogCode.Accepted)

    def test_icon_preload_loads_all_and_keeps_overlay_until_done(self) -> None:
        self.controller.apps = list(APPS)
        self.controller.busy = True
        self.controller.busy_hides_rows = True
        self.window._start_icon_preload()
        self.assertTrue(self.window._icon_preload_active)
        self.assertTrue(self.window.busy_overlay.active)
        self.assertEqual(
            len(self.window._icon_preload_queue),
            len({app.icon_path or app.target for app in APPS}),
        )
        self.window._preload_icons_step()
        self.assertFalse(self.window._icon_preload_active)
        for app in APPS:
            target = app.icon_path or app.target
            self.assertIsNotNone(self.window._icon_cache.lookup(target))

    def test_first_run_sources_returns_none_on_cancel(self) -> None:
        import main as main_module

        class RejectedWindow:
            def __init__(self, _sources: Any, **_options: Any) -> None:
                pass

            def exec(self) -> int:
                return int(QDialog.DialogCode.Rejected)

            def sources(self) -> dict[str, bool]:
                return {"shortcuts": True}

            def appearance(self) -> dict[str, str]:
                return {"language": "ru", "theme": "dark"}

        with patch("gui_qt.FirstRunWindow", RejectedWindow):
            result = main_module.first_run_sources(self.controller)  # type: ignore[arg-type]
        self.assertIsNone(result)

        accepted = {
            "shortcuts": True,
            "registry": False,
            "uwp": True,
            "portable": True,
        }

        class AcceptedWindow:
            def __init__(self, _sources: Any, **_options: Any) -> None:
                pass

            def exec(self) -> int:
                return int(QDialog.DialogCode.Accepted)

            def sources(self) -> dict[str, bool]:
                return dict(accepted)

            def appearance(self) -> dict[str, str]:
                return {"language": "en", "theme": "light"}

        with patch("gui_qt.FirstRunWindow", AcceptedWindow):
            result = main_module.first_run_sources(self.controller)  # type: ignore[arg-type]
        self.assertEqual(
            result,
            {
                "scan_sources": accepted,
                "language": "en",
                "theme": "light",
            },
        )


class FilterChipsTest(QtTestCase):
    """Полоса чипов: фильтрация, счётчики, скрытые и выбор вне фильтра."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.apps = [
            AppInfo(id="plain", name="Блокнот", target=EXISTING_TARGET),
            AppInfo(id="fav", name="Chrome", target=MISSING_TARGET, favorite=True),
            AppInfo(
                id="sys",
                name="Системная утилита",
                target=r"C:\Windows\System32\cmd.exe",
                system=True,
            ),
            AppInfo(id="hid", name="Скрытая", target=EXISTING_TARGET, hidden=True),
            AppInfo(
                id="prot",
                name="Защищённая",
                target=EXISTING_TARGET,
                protected=True,
            ),
            AppInfo(
                id="adm",
                name="Админ",
                target=EXISTING_TARGET,
                run_as_admin=True,
            ),
        ]
        self.controller = FakeController(self.apps)
        self.controller.settings["ui"] = {"filters_open": True}
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window._apply_filter()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _visible_ids(self) -> list[str]:
        return list(self.window.visible_ids)

    def test_filter_dock_has_seven_chips_with_counts(self) -> None:
        self.window.show()
        self.application.processEvents()

        self.assertEqual(
            self.window.filter_host.height(), FILTER_DOCK_HEIGHT
        )
        self.assertEqual(
            self.window.filter_scroll.height(), FILTER_DOCK_HEIGHT
        )
        self.assertEqual(
            [chip.caption for chip in self.window.filter_chips.values()],
            [
                "Все",
                "Запущенные",
                "Избранное",
                "Системные",
                "Защищённые",
                "От администратора",
                "Скрытые",
            ],
        )
        counts = {
            key: chip.count_label.text()
            for key, chip in self.window.filter_chips.items()
        }
        self.assertEqual(
            counts,
            {
                "all": "5",
                "running": "0",
                "favorite": "1",
                "system": "1",
                "protected": "1",
                "admin": "1",
                "hidden": "1",
            },
        )
        for chip in self.window.filter_chips.values():
            self.assertEqual(chip.height(), FILTER_CHIP_HEIGHT)
            self.assertEqual(chip.width(), chip.sizeHint().width())
            self.assertIsInstance(
                chip.graphicsEffect(), QGraphicsDropShadowEffect
            )
        self.assertTrue(self.window.filter_chips["all"].isChecked())
        self.assertFalse(self.window.filter_chips["hidden"].isChecked())
        clear = self.window.filter_clear_chip
        self.assertEqual(clear.objectName(), "filterClearChip")
        self.assertEqual(
            clear.size(), QSize(ROUND_BUTTON_SIZE, ROUND_BUTTON_SIZE)
        )
        self.assertIsInstance(clear.graphicsEffect(), QGraphicsDropShadowEffect)
        self.assertTrue(clear.toolTip())

    def test_clear_chip_is_first_left_of_scrollable_chips(self) -> None:
        self.window.resize(680, 560)
        self.window.show()
        self.application.processEvents()

        host = self.window.filter_host
        clear = self.window.filter_clear_chip
        scroll = self.window.filter_scroll
        layout = host.layout()
        self.assertLess(layout.indexOf(clear), layout.indexOf(scroll))
        clear_pos = clear.mapTo(host, QPoint(0, 0))
        scroll_pos = scroll.mapTo(host, QPoint(0, 0))
        self.assertEqual(clear_pos.x(), FILTER_DOCK_PADDING_X)
        self.assertLess(clear_pos.x() + clear.width(), scroll_pos.x())
        first_chip = self.window.filter_chips["all"]
        self.assertGreaterEqual(
            first_chip.mapTo(scroll, QPoint(0, 0)).x(), 0
        )

        bar = scroll.horizontalScrollBar()
        bar.setValue(bar.maximum())
        self.application.processEvents()
        self.assertEqual(clear.mapTo(host, QPoint(0, 0)), clear_pos)

    def test_clear_chip_resets_filter_and_hides_dock(self) -> None:
        self.window.show()
        self.application.processEvents()
        self.window._on_filter_clicked("hidden")
        self.assertEqual(self.window._active_filter, "hidden")
        self.assertTrue(self.window.filter_chips["hidden"].isChecked())

        self.window.filter_clear_chip.click()
        self.application.processEvents()

        self.assertEqual(self.window._active_filter, "all")
        self.assertFalse(self.window._filters_open)
        self.assertFalse(self.window.filter_host.isVisible())
        self.assertFalse(self.window.filters_button.isChecked())
        self.assertTrue(self.window.filter_chips["all"].isChecked())
        self.assertEqual(self.controller.ui_settings()["active_filter"], "all")
        self.assertFalse(self.controller.ui_settings()["filters_open"])
        self.assertEqual(
            self._visible_ids(), ["fav", "adm", "plain", "prot", "sys"]
        )

    def test_clear_chip_keeps_all_filter_if_already_selected(self) -> None:
        self.window.show()
        self.application.processEvents()
        self.assertEqual(self.window._active_filter, "all")

        self.window.filter_clear_chip.click()
        self.application.processEvents()

        self.assertEqual(self.window._active_filter, "all")
        self.assertFalse(self.window._filters_open)
        self.assertFalse(self.window.filter_host.isVisible())
        self.assertFalse(self.controller.ui_settings()["filters_open"])

    def test_failed_clear_chip_save_keeps_state(self) -> None:
        self.window.show()
        self.application.processEvents()
        self.window._on_filter_clicked("hidden")
        self.assertEqual(self.window._active_filter, "hidden")

        with patch.object(
            self.controller, "set_ui_setting", return_value=False
        ):
            self.window.filter_clear_chip.click()
        self.application.processEvents()

        self.assertEqual(self.window._active_filter, "hidden")
        self.assertTrue(self.window._filters_open)
        self.assertTrue(self.window.filter_host.isVisible())
        self.assertTrue(self.window.filter_chips["hidden"].isChecked())
        self.assertEqual(self._visible_ids(), ["hid"])
        self.assertIn(
            "Не удалось сохранить", self.window.log_text.toPlainText()
        )

    def test_all_excludes_hidden_and_hidden_chip_shows_only_hidden(self) -> None:
        self.assertEqual(
            self._visible_ids(), ["fav", "adm", "plain", "prot", "sys"]
        )

        self.window._on_filter_clicked("hidden")

        self.assertEqual(self._visible_ids(), ["hid"])
        self.assertEqual(self.window._active_filter, "hidden")
        self.assertEqual(
            self.controller.ui_settings()["active_filter"], "hidden"
        )
        self.assertTrue(self.window.filter_chips["hidden"].isChecked())
        self.assertFalse(self.window.filter_chips["all"].isChecked())
        self.assertEqual(self.window.found_label.text(), "Найдено: 1")

        self.window._on_filter_clicked("all")

        self.assertEqual(
            self._visible_ids(), ["fav", "adm", "plain", "prot", "sys"]
        )
        self.assertEqual(self.window.found_label.text(), "Найдено: 5")

    def test_protected_and_admin_chips_filter(self) -> None:
        self.window._on_filter_clicked("protected")
        self.assertEqual(self._visible_ids(), ["prot"])

        self.window._on_filter_clicked("admin")
        self.assertEqual(self._visible_ids(), ["adm"])

    def test_found_label_follows_filter_and_search(self) -> None:
        self.window.search_edit.setText("Chrome")
        self.window._flush_search()
        self.assertEqual(self._visible_ids(), ["fav"])
        self.assertEqual(self.window.found_label.text(), "Найдено: 1")

        self.window._on_filter_clicked("hidden")
        self.assertEqual(self._visible_ids(), [])
        self.assertEqual(self.window.found_label.text(), "Найдено: 0")

        self.window._on_filter_clicked("favorite")
        self.assertEqual(self._visible_ids(), ["fav"])
        self.assertEqual(self.window.found_label.text(), "Найдено: 1")

        self.window.search_edit.setText("нет такого")
        self.window._flush_search()
        self.assertEqual(self._visible_ids(), [])
        self.assertEqual(self.window.found_label.text(), "Найдено: 0")
        self.assertIn(
            "Ничего не найдено",
            self.window.table.empty_label.text(),
        )

        self.window.search_edit.clear()
        self.window._flush_search()
        self.assertEqual(self.window.found_label.text(), "Найдено: 1")

    def test_search_operators_in_qt(self) -> None:
        self.window.search_edit.setText("is:hidden")
        self.window._flush_search()
        self.assertEqual(self._visible_ids(), ["hid"])

        self.window.search_edit.setText("IS:FAVORITE ch")
        self.window._flush_search()
        self.assertEqual(self._visible_ids(), ["fav"])

        self.window._on_filter_clicked("hidden")
        self.window.search_edit.setText("is:favorite")
        self.window._flush_search()
        self.assertEqual(self._visible_ids(), [])
        self.assertIn(
            "Ничего не найдено",
            self.window.table.empty_label.text(),
        )

        self.window.search_edit.setText("is:hidden")
        self.window._flush_search()
        self.assertEqual(self._visible_ids(), ["hid"])

        self.window._on_filter_clicked("all")
        self.window.search_edit.clear()
        self.window._flush_search()
        self.assertNotIn("hid", self._visible_ids())

    def test_counts_recalculate_after_status_change(self) -> None:
        self.window._on_row_action("hidden", "plain")

        self.assertEqual(self.window.filter_chips["all"].count_label.text(), "4")
        self.assertEqual(
            self.window.filter_chips["hidden"].count_label.text(), "2"
        )
        self.assertNotIn("plain", self._visible_ids())
        self.assertEqual(self.window.found_label.text(), "Найдено: 4")

        self.window._on_filter_clicked("hidden")

        self.assertEqual(self._visible_ids(), ["plain", "hid"])

    def test_filters_toggle_hides_dock_and_persists(self) -> None:
        self.window.show()
        self.application.processEvents()
        self.assertTrue(self.window.filter_host.isVisible())
        self.assertTrue(self.window.filters_button.isChecked())
        table_geometry = self.window.table.geometry()

        self.window.filters_button.click()
        self.application.processEvents()

        self.assertFalse(self.window._filters_open)
        self.assertFalse(self.window.filter_host.isVisible())
        self.assertFalse(self.window.filters_button.isChecked())
        self.assertFalse(self.controller.ui_settings()["filters_open"])
        self.assertEqual(self.window.table.geometry(), table_geometry)

        self.window.filters_button.click()
        self.application.processEvents()

        self.assertTrue(self.window._filters_open)
        self.assertTrue(self.window.filter_host.isVisible())
        self.assertTrue(self.window.filters_button.isChecked())
        self.assertTrue(self.controller.ui_settings()["filters_open"])
        self.assertEqual(self.window.table.geometry(), table_geometry)

    def test_failed_filters_toggle_reverts_and_logs(self) -> None:
        with patch.object(
            self.controller, "set_ui_setting", return_value=False
        ):
            self.window.filters_button.click()

        self.assertTrue(self.window._filters_open)
        self.assertTrue(self.window.filters_button.isChecked())
        self.assertIn(
            "Не удалось сохранить", self.window.log_text.toPlainText()
        )

    def test_failed_filter_click_keeps_previous_filter(self) -> None:
        with patch.object(
            self.controller, "set_ui_setting", return_value=False
        ):
            self.window._on_filter_clicked("hidden")

        self.assertEqual(self.window._active_filter, "all")
        self.assertEqual(
            self._visible_ids(), ["fav", "adm", "plain", "prot", "sys"]
        )
        self.assertTrue(self.window.filter_chips["all"].isChecked())
        self.assertFalse(self.window.filter_chips["hidden"].isChecked())
        self.assertIn(
            "Не удалось сохранить", self.window.log_text.toPlainText()
        )

    def test_filter_state_restored_from_settings(self) -> None:
        self.controller.settings["ui"] = {
            "active_filter": "hidden",
            "filters_open": False,
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window.show()
        self.application.processEvents()
        window._apply_filter()

        self.assertEqual(window._active_filter, "hidden")
        self.assertFalse(window._filters_open)
        self.assertFalse(window.filter_host.isVisible())
        self.assertFalse(window.filters_button.isChecked())
        self.assertTrue(window.filter_chips["hidden"].isChecked())
        self.assertEqual(window.visible_ids, ["hid"])

    def test_selected_outside_filter_shown_in_counter(self) -> None:
        self.controller.selected_ids.update({"hid", "plain"})
        self.window._update_counts()

        self.assertEqual(
            self.window.selected_count.text(), "2 (1 вне фильтра)"
        )
        self.assertIn("вне фильтра или поиска", self.window.selected_count.toolTip())

        self.window._on_filter_clicked("hidden")

        self.assertEqual(
            self.window.selected_count.text(), "2 (1 вне фильтра)"
        )

        self.controller.selected_ids.clear()
        self.controller.selected_ids.add("hid")
        self.window._update_counts()

        self.assertEqual(self.window.selected_count.text(), "1")
        self.assertEqual(
            self.window.selected_count.toolTip(), "Выбрано: 1"
        )

    def test_ctrl_a_selects_only_filtered_rows(self) -> None:
        self.window._shortcut_select_all()

        self.assertEqual(
            self.controller.selected_ids,
            {"plain", "fav", "sys", "prot", "adm"},
        )
        self.assertNotIn("hid", self.controller.selected_ids)

        self.window._on_clear_selection()
        self.window._on_filter_clicked("hidden")
        self.window._shortcut_select_all()

        self.assertEqual(self.controller.selected_ids, {"hid"})

    def test_running_chip_uses_snapshot_running_ids(self) -> None:
        self.window.model.set_running({"fav"})
        self.window._apply_filter()

        self.assertEqual(
            self.window.filter_chips["running"].count_label.text(), "1"
        )

        self.window._on_filter_clicked("running")

        self.assertEqual(self._visible_ids(), ["fav"])
        self.assertEqual(self.window.found_label.text(), "Найдено: 1")

    def test_empty_filter_shows_filter_hint_not_empty_list(self) -> None:
        self.window._on_filter_clicked("running")

        self.assertEqual(self._visible_ids(), [])
        self.assertFalse(self.window.table.empty_label.isHidden())
        self.assertIn(
            "В этом фильтре нет приложений",
            self.window.table.empty_label.text(),
        )

    def _wheel(self, delta_y: int) -> None:
        viewport = self.window.filter_scroll.viewport()
        event = QWheelEvent(
            QPointF(20, 20),
            QPointF(20, 20),
            QPoint(0, 0),
            QPoint(0, delta_y),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(viewport, event)
        self.application.processEvents()

    def test_chips_keep_width_and_scroll_with_wheel_in_narrow_window(self) -> None:
        self.window.resize(680, 560)
        self.window.show()
        self.application.processEvents()
        bar = self.window.filter_scroll.horizontalScrollBar()
        viewport_width = self.window.filter_scroll.viewport().width()
        content_width = self.window.filter_scroll.widget().width()
        self.assertGreater(content_width, viewport_width)
        self.assertEqual(bar.maximum(), content_width - viewport_width)
        for chip in self.window.filter_chips.values():
            self.assertEqual(chip.width(), chip.sizeHint().width())
            self.assertGreaterEqual(chip.width(), chip.minimumSizeHint().width())
            self.assertEqual(
                chip.sizePolicy().horizontalPolicy(),
                chip.sizePolicy().Policy.Fixed,
            )

        bar.setValue(0)
        self._wheel(-120)
        self.assertEqual(bar.value(), 96)
        self._wheel(-120)
        self.assertEqual(bar.value(), 192)
        self._wheel(120)
        self.assertEqual(bar.value(), 96)

    def test_active_chip_is_scrolled_into_view(self) -> None:
        self.window.resize(680, 560)
        self.window.show()
        self.application.processEvents()
        bar = self.window.filter_scroll.horizontalScrollBar()
        bar.setValue(0)
        self.application.processEvents()

        self.window._on_filter_clicked("hidden")
        self.application.processEvents()

        chip = self.window.filter_chips["hidden"]
        viewport = self.window.filter_scroll.viewport()
        left = chip.mapTo(viewport, QPoint(0, 0)).x()
        self.assertGreater(bar.value(), 0)
        self.assertGreaterEqual(left, 0)
        self.assertLessEqual(left + chip.width(), viewport.width())
        self.assertTrue(chip.isChecked())


class SortTest(QtTestCase):
    """Сортировка по заголовкам, индикатор, память и приоритет."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.apps = [
            AppInfo(
                id="b",
                name="Блокнот",
                target=r"C:\Apps\b.exe",
            ),
            AppInfo(
                id="a",
                name="Chrome",
                target=r"C:\Apps\a.exe",
            ),
            AppInfo(
                id="c",
                name="калькулятор",
                target=r"D:\Apps\c.exe",
                favorite=True,
            ),
        ]
        self.controller = FakeController(self.apps)
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window._apply_filter()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _flush_sort(self) -> None:
        if self.window._sort_apply_timer.isActive():
            self.window._sort_apply_timer.stop()
        self.window._flush_pending_sort()
        if self.window._sort_save_timer.isActive():
            self.window._sort_save_timer.stop()
        self.window._save_sort()

    def test_default_sort_by_name_with_down_indicator(self) -> None:
        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        self.assertEqual(
            self.window._sort, {"key": "name", "descending": True}
        )
        header = self.window.table.horizontalHeader()
        self.assertTrue(header.isSortIndicatorShown())
        self.assertEqual(header.sortIndicatorSection(), COLUMN_NAME)
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder
        )

    def test_click_header_toggles_direction_and_saves(self) -> None:
        self.window._on_header_clicked(COLUMN_NAME)
        self.assertTrue(self.window._sort_apply_timer.isActive())
        header = self.window.table.horizontalHeader()
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.AscendingOrder
        )
        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        self._flush_sort()

        self.assertEqual(self.window.visible_ids, ["c", "b", "a"])
        self.assertEqual(
            self.window._sort, {"key": "name", "descending": False}
        )
        self.assertEqual(
            self.controller.ui_settings()["sort"],
            {"key": "name", "descending": False},
        )

        self.window._on_header_clicked(COLUMN_NAME)
        self._flush_sort()

        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        self.assertEqual(
            self.window._sort, {"key": "name", "descending": True}
        )
        self.assertEqual(
            self.controller.ui_settings()["sort"],
            {"key": "name", "descending": True},
        )

    def test_click_status_and_path_headers_sorts(self) -> None:
        self.window._on_header_clicked(COLUMN_PATH)
        self._flush_sort()
        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        self.assertEqual(self.window._sort["key"], "path")
        header = self.window.table.horizontalHeader()
        self.assertEqual(header.sortIndicatorSection(), COLUMN_PATH)
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder
        )

        self.window._on_header_clicked(COLUMN_STATUS)
        self._flush_sort()
        self.assertEqual(
            self.window._sort, {"key": "status", "descending": True}
        )
        self.assertEqual(self.window.visible_ids, ["c", "a", "b"])
        self.assertEqual(header.sortIndicatorSection(), COLUMN_STATUS)

        self.window._on_header_clicked(COLUMN_STATUS)
        self._flush_sort()
        self.assertEqual(self.window.visible_ids, ["b", "a", "c"])
        self.assertEqual(
            self.controller.ui_settings()["sort"],
            {"key": "status", "descending": False},
        )

    def test_check_header_sorts_selected_first_and_toggles_direction(self) -> None:
        self.controller.selected_ids.add("b")
        self.window._on_header_clicked(COLUMN_CHECK)
        self._flush_sort()

        self.assertEqual(
            self.window._sort, {"key": "check", "descending": True}
        )
        self.assertEqual(self.window.visible_ids, ["b", "a", "c"])
        header = self.window.table.horizontalHeader()
        self.assertEqual(header.sortIndicatorSection(), COLUMN_CHECK)
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder
        )

        self.window._on_header_clicked(COLUMN_CHECK)
        self._flush_sort()
        self.assertEqual(self.window.visible_ids, ["c", "a", "b"])

        self.window._on_header_clicked(COLUMN_CHECK)
        self._flush_sort()
        self.assertEqual(
            self.window._sort, {"key": "check", "descending": True}
        )
        self.assertEqual(self.window.visible_ids, ["b", "a", "c"])
        self.assertEqual(header.sortIndicatorSection(), COLUMN_CHECK)
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder
        )
        self.assertEqual(
            self.controller.ui_settings()["sort"],
            {"key": "check", "descending": True},
        )

    def test_check_sort_does_not_reorder_live_and_refreshes_on_click(self) -> None:
        self.controller.selected_ids.add("b")
        self.window._on_header_clicked(COLUMN_CHECK)
        self._flush_sort()
        self.assertEqual(self.window.visible_ids, ["b", "a", "c"])

        self.window._on_row_toggled("a")

        self.assertEqual(self.window.visible_ids, ["b", "a", "c"])
        self.assertEqual(self.window._sort["key"], "check")
        self.assertTrue(self.window._sort_stale)

        self.window._on_header_clicked(COLUMN_CHECK)
        self._flush_sort()

        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        self.assertEqual(
            self.window._sort, {"key": "check", "descending": True}
        )
        self.assertFalse(self.window._sort_stale)

        self.window._on_header_clicked(COLUMN_CHECK)
        self._flush_sort()

        self.assertEqual(
            self.window._sort, {"key": "check", "descending": False}
        )

    def test_third_click_only_toggles_direction(self) -> None:
        self.window._on_header_clicked(COLUMN_PATH)
        self.assertEqual(self.window._sort["key"], "path")

        self.window._on_header_clicked(COLUMN_PATH)
        self.window._on_header_clicked(COLUMN_PATH)

        self.assertEqual(
            self.window._sort, {"key": "path", "descending": True}
        )

    def test_right_click_header_does_not_reset_sort(self) -> None:
        self.window._on_header_clicked(COLUMN_PATH)
        expected = dict(self.window._sort)

        self.window.table.horizontalHeader().customContextMenuRequested.emit(
            QPoint(5, 5)
        )

        self.assertEqual(self.window._sort, expected)

    def test_double_click_header_fits_column_to_contents(self) -> None:
        table = self.window.table
        header = table.horizontalHeader()
        self.window._on_setting_changed("show_path", True)
        table.setColumnWidth(COLUMN_NAME, 50)

        header.sectionHandleDoubleClicked.emit(COLUMN_NAME)

        self.assertGreaterEqual(
            table.columnWidth(COLUMN_NAME), table.sizeHintForColumn(COLUMN_NAME)
        )

    def test_failed_sort_save_reverts_and_logs(self) -> None:
        with patch.object(
            self.controller, "set_ui_setting", return_value=False
        ):
            self.window._on_header_clicked(COLUMN_PATH)
            self._flush_sort()

        self.assertEqual(
            self.window._sort, {"key": "name", "descending": True}
        )
        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        header = self.window.table.horizontalHeader()
        self.assertEqual(header.sortIndicatorSection(), COLUMN_NAME)
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder
        )
        self.assertIn(
            "Не удалось сохранить сортировку",
            self.window.log_text.toPlainText(),
        )

    def test_sort_restored_from_settings(self) -> None:
        self.controller.settings["ui"] = {
            "sort": {"key": "path", "descending": True}
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window._apply_filter()

        self.assertEqual(window.visible_ids, ["a", "b", "c"])
        header = window.table.horizontalHeader()
        self.assertEqual(header.sortIndicatorSection(), COLUMN_PATH)
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder
        )

    def test_sort_pinned_setting_is_removed(self) -> None:
        self.assertFalse(hasattr(self.window, "_sort_pinned"))
        self.assertNotIn(
            "sort_pinned", self.controller.ui_settings()
        )
        dialog = SettingsDialog({}, self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(hasattr(dialog, "sort_pinned_checkbox"))

    def test_status_sort_does_not_reorder_live_and_refreshes_on_click(self) -> None:
        self.window._on_header_clicked(COLUMN_STATUS)
        self._flush_sort()
        self.assertEqual(self.window.visible_ids, ["c", "a", "b"])

        with patch.object(
            self.controller,
            "refresh_snapshot",
            return_value=ProcessSnapshot(names={"a.exe"}),
        ):
            self.window._refresh_running()
            self.window._poll_events()

        self.assertEqual(self.window.visible_ids, ["c", "a", "b"])
        self.assertTrue(self.window._sort_stale)

        self.window._on_header_clicked(COLUMN_STATUS)
        self._flush_sort()
        self.assertEqual(self.window.visible_ids, ["a", "c", "b"])
        self.assertEqual(
            self.window._sort, {"key": "status", "descending": True}
        )

    def test_apps_event_does_not_resort_active_column(self) -> None:
        sort_keys = (
            COLUMN_CHECK,
            COLUMN_STATUS,
            COLUMN_NAME,
            COLUMN_PATH,
        )
        for column in sort_keys:
            with self.subTest(column=column):
                self.window._on_header_clicked(column)
                self._flush_sort()
                before = list(self.window.visible_ids)
                self.controller._replace_app("b", favorite=True)
                self.window._mark_state_changed(("status",))
                with patch.object(
                    self.controller,
                    "sort_apps",
                    wraps=self.controller.sort_apps,
                ) as sort_mock:
                    self.window._handle_event(
                        ControllerEvent("apps", self.controller.apps)
                    )
                    self.application.processEvents()
                    sort_mock.assert_not_called()
                self.assertEqual(self.window.visible_ids, before)
                if column == COLUMN_STATUS:
                    self.assertTrue(self.window._sort_stale)

    def test_empty_list_keeps_sort_setting(self) -> None:
        self.controller.apps = []
        self.window._apply_filter()
        self.window._on_header_clicked(COLUMN_PATH)
        self._flush_sort()

        self.assertEqual(self.window.visible_ids, [])
        self.assertEqual(
            self.controller.ui_settings()["sort"],
            {"key": "path", "descending": True},
        )

    def test_header_click_debounces_reorder_but_updates_arrow(self) -> None:
        self.window._on_header_clicked(COLUMN_NAME)

        self.assertTrue(self.window._sort_apply_timer.isActive())
        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        self.assertEqual(
            self.window._sort, {"key": "name", "descending": False}
        )
        header = self.window.table.horizontalHeader()
        self.assertEqual(
            header.sortIndicatorOrder(), Qt.SortOrder.AscendingOrder
        )

        self._flush_sort()
        self.assertFalse(self.window._sort_apply_timer.isActive())
        self.assertEqual(self.window.visible_ids, ["c", "b", "a"])

    def test_return_to_applied_sort_skips_reorder(self) -> None:
        calls: list[int] = []
        original = self.window.model.set_apps

        def counting(apps):
            calls.append(len(apps))
            return original(apps)

        with patch.object(self.window.model, "set_apps", side_effect=counting):
            self.window._on_header_clicked(COLUMN_NAME)
            self.assertTrue(self.window._sort_apply_timer.isActive())
            self.window._on_header_clicked(COLUMN_NAME)
            self.window._flush_pending_sort()

        self.assertEqual(calls, [])
        self.assertEqual(self.window.visible_ids, ["a", "b", "c"])
        self.assertEqual(
            self.window._sort, {"key": "name", "descending": True}
        )


class SelectionAndHistoryTest(QtTestCase):
    """ПКМ по отмеченным строкам, отмена и клавиатурный выбор."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.apps = [
            AppInfo(id="a", name="Альфа", target=EXISTING_TARGET),
            AppInfo(id="b", name="Бета", target=EXISTING_TARGET),
            AppInfo(
                id="p",
                name="Защищённое",
                target=EXISTING_TARGET,
                protected=True,
            ),
        ]
        self.controller = FakeController(self.apps)
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 520)
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _point(self, app_id: str) -> QPoint:
        row = self.window.model.app_row(app_id)
        assert row is not None
        return self.window.table.visualRect(
            self.window.model.index(row, COLUMN_NAME)
        ).center()

    def _select(self, *ids: str) -> None:
        self.controller.selected_ids.update(ids)
        self.window._update_counts()
        self.application.processEvents()

    def _menu(self, app_id: str, source: str = "row"):
        app = next(
            item for item in self.controller.apps if item.id == app_id
        )
        menu = self.window._build_menu(
            self.window._menu_targets(app, source)
        )
        self.addCleanup(menu.deleteLater)
        return menu

    @staticmethod
    def _action(menu, key: str):
        return next(
            action for action in menu.actions() if action.data() == key
        )

    def test_batch_buttons_are_gone_from_toolbar(self) -> None:
        self.assertFalse(hasattr(self.window, "status_panel"))
        self.assertFalse(hasattr(self.window, "status_buttons"))
        self.assertFalse(self.window.clear_selection_button.isEnabled())

        self._select("a")

        self.assertTrue(self.window.clear_selection_button.isEnabled())

    def test_stop_button_needs_selected_running_app(self) -> None:
        self.assertFalse(self.window.stop_button.isEnabled())
        self.assertIn("Отметьте", self.window.stop_button.toolTip())

        self._select("a")
        self.window.model.set_running({"a"})
        self.window._update_counts()

        self.assertTrue(self.window.stop_button.isEnabled())
        self.assertIn("1 приложение", self.window.stop_button.toolTip())

    def test_stop_button_ignores_stopped_and_protected_apps(self) -> None:
        self._select("a", "b", "p")
        self.window.model.set_running({"p"})
        self.window._update_counts()
        self.assertFalse(self.window.stop_button.isEnabled())

        self.window.model.set_running({"a", "b", "p"})
        self.window._update_counts()
        self.assertTrue(self.window.stop_button.isEnabled())
        self.assertIn("2 приложения", self.window.stop_button.toolTip())

    def test_stop_click_calls_controller_stop(self) -> None:
        self._select("a")
        self.window.model.set_running({"a"})
        self.window._update_counts()

        QTest.mouseClick(
            self.window.stop_button, Qt.MouseButton.LeftButton
        )

        self.assertEqual(self.controller.stops, 1)
        self.assertEqual(self.controller.runs, 0)

    def test_busy_disables_stop_button(self) -> None:
        self._select("a")
        self.window.model.set_running({"a"})
        self.window._update_counts()

        self.window._set_busy(True)

        self.assertFalse(self.window.stop_button.isEnabled())

    def test_mass_menu_header_and_status_labels(self) -> None:
        self._select("a", "b")
        menu = self._menu("a")
        header = menu.actions()[0]
        self.assertFalse(header.isSeparator())
        label = header.defaultWidget()
        self.assertEqual(label.objectName(), "menuHeader")
        self.assertEqual(label.text(), "Выбранные приложения: 2")
        self.assertEqual(
            self._action(menu, "favorite").text(),
            "Добавить в избранное",
        )

        self.controller._replace_app("a", favorite=True)
        self.controller._replace_app("b", favorite=True)
        menu = self._menu("a")
        self.assertEqual(
            self._action(menu, "favorite").text(),
            "Убрать из избранного",
        )

    def test_single_menu_header_is_app_name(self) -> None:
        self._select("a", "b")
        menu = self._menu("a", "more")
        header = menu.actions()[0]
        self.assertFalse(header.isSeparator())
        self.assertEqual(header.defaultWidget().text(), "Альфа")
        self.assertEqual(
            self._action(menu, "favorite").text(),
            "Добавить в избранное",
        )

    def test_menu_targets_follow_checkboxes_and_source(self) -> None:
        self._select("a", "b")
        app_a = next(item for item in self.controller.apps if item.id == "a")
        app_p = next(item for item in self.controller.apps if item.id == "p")

        self.assertEqual(
            sorted(
                item.id
                for item in self.window._menu_targets(app_a, "row")
            ),
            ["a", "b"],
        )
        self.assertEqual(
            [item.id for item in self.window._menu_targets(app_a, "more")],
            ["a"],
        )
        self.assertEqual(
            [item.id for item in self.window._menu_targets(app_p, "row")],
            ["p"],
        )

    def test_mass_menu_launch_and_close_counts(self) -> None:
        self._select("a", "b")
        self.window.model.set_running({"a"})
        menu = self._menu("a")
        self.assertEqual(
            self._action(menu, "launch").text(),
            "Запустить выбранные (1)",
        )
        self.assertEqual(
            self._action(menu, "close").text(),
            "Закрыть выбранные (1)",
        )

    def test_mass_menu_changes_all_and_history_undoes_and_redoes(
        self,
    ) -> None:
        self._select("a", "b")
        menu = self._menu("a")
        self._action(menu, "favorite").trigger()
        self.application.processEvents()

        self.assertEqual(
            self.controller.status_batches,
            [(("a", "b"), "favorite", True)],
        )
        self.assertTrue(
            all(
                app.favorite
                for app in self.controller.apps
                if app.id in {"a", "b"}
            )
        )
        self.assertTrue(self.window.history_back.isEnabled())
        self.assertFalse(self.window.history_forward.isEnabled())

        QTest.mouseClick(
            self.window.history_back, Qt.MouseButton.LeftButton
        )
        self.application.processEvents()

        self.assertEqual(len(self.controller.restored), 1)
        self.assertFalse(
            any(
                app.favorite
                for app in self.controller.apps
                if app.id in {"a", "b"}
            )
        )
        self.assertFalse(self.window.history_back.isEnabled())
        self.assertTrue(self.window.history_forward.isEnabled())

        QTest.mouseClick(
            self.window.history_forward, Qt.MouseButton.LeftButton
        )
        self.application.processEvents()

        self.assertTrue(
            all(
                app.favorite
                for app in self.controller.apps
                if app.id in {"a", "b"}
            )
        )
        self.assertTrue(self.window.history_back.isEnabled())
        self.assertFalse(self.window.history_forward.isEnabled())

    def test_new_change_clears_forward_history(self) -> None:
        self._select("a")
        self.window._on_mass_action("favorite", ["a"])
        self.window._on_history_back()
        self.assertTrue(self.window.history_forward.isEnabled())

        self.window._on_mass_action("hidden", ["a"])

        self.assertFalse(self.window.history_forward.isEnabled())
        self.assertTrue(self.window.history_back.isEnabled())

    def test_single_status_change_is_undoable(self) -> None:
        self.window._apply_filter()
        self.window._on_row_action("favorite", "a")
        self.assertTrue(
            next(
                app for app in self.controller.apps if app.id == "a"
            ).favorite
        )

        self.window._on_history_back()

        self.assertFalse(
            next(
                app for app in self.controller.apps if app.id == "a"
            ).favorite
        )

    def test_history_buttons_are_disabled_initially(self) -> None:
        self.assertFalse(self.window.history_back.isEnabled())
        self.assertFalse(self.window.history_forward.isEnabled())
        self.assertEqual(HISTORY_LIMIT, 50)

    def test_mass_menu_adds_favorite_to_everyone_on_partial(self) -> None:
        self.controller._replace_app("a", favorite=True)
        self._select("a", "b")

        menu = self._menu("a")
        self._action(menu, "favorite").trigger()

        self.assertEqual(
            self.controller.status_batches,
            [(("a", "b"), "favorite", True)],
        )

    def test_mass_menu_lock_skips_protected(self) -> None:
        self._select("a", "p")

        menu = self._menu("a")
        self._action(menu, "locked").trigger()

        self.assertEqual(
            self.controller.status_batches, [(("a",), "locked", True)]
        )

        self.controller.selected_ids.clear()
        self._select("p")
        menu = self._menu("p")
        self.assertIsNone(
            next(
                (
                    action
                    for action in menu.actions()
                    if action.data() == "locked"
                ),
                None,
            )
        )

    def test_mass_menu_unlocks_user_locked_apps(self) -> None:
        self.controller._replace_app("a", locked=True)
        self.controller._replace_app("b", locked=True)
        self._select("a", "b")
        menu = self._menu("a")

        locked = self._action(menu, "locked")
        self.assertEqual(locked.text(), "Снять защиту от закрытия")
        locked.trigger()

        self.assertEqual(
            self.controller.status_batches,
            [(("a", "b"), "locked", False)],
        )

    def test_single_row_click_defers_settings_save(self) -> None:
        saved_before = self.controller.saved
        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self._point("a"),
        )
        self.application.processEvents()

        self.assertEqual(self.controller.selected_ids, {"a"})
        self.assertEqual(self.controller.saved, saved_before)
        self.assertTrue(self.window._selection_save_timer.isActive())
        self.window._flush_selection_save()
        self.assertFalse(self.window._selection_save_timer.isActive())
        self.assertEqual(self.controller.saved, saved_before + 1)

    def test_mass_clear_selection_defers_save(self) -> None:
        self._select("a", "b")
        saved_before = self.controller.saved
        self.window._on_mass_action("clear_selection", ["a", "b"])

        self.assertEqual(self.controller.selected_ids, set())
        self.assertEqual(self.controller.saved, saved_before)
        self.assertTrue(self.window._selection_save_timer.isActive())
        self.window._flush_selection_save()
        self.assertEqual(self.controller.saved, saved_before + 1)

    def test_start_flushes_pending_selection_save(self) -> None:
        self.window._on_row_toggled("a")
        saved_before = self.controller.saved
        self.assertTrue(self.window._selection_save_timer.isActive())

        self.window._on_start()

        self.assertFalse(self.window._selection_save_timer.isActive())
        self.assertEqual(self.controller.saved, saved_before + 1)

    def test_close_flushes_pending_selection_save(self) -> None:
        self.window._on_row_toggled("a")
        saved_before = self.controller.saved
        self.assertTrue(self.window._selection_save_timer.isActive())

        self.window.close()

        self.assertFalse(self.window._selection_save_timer.isActive())
        self.assertGreater(self.controller.saved, saved_before)

    def test_clear_selection_button_and_escape(self) -> None:
        self._select("a", "b")

        QTest.mouseClick(
            self.window.clear_selection_button, Qt.MouseButton.LeftButton
        )
        self.assertEqual(self.controller.selected_ids, set())

        self._select("a")
        self.window.table.setFocus()
        QTest.keyClick(self.window.table, Qt.Key.Key_Escape)
        self.application.processEvents()

        self.assertEqual(self.controller.selected_ids, set())

    def test_ctrl_a_selects_visible_rows(self) -> None:
        self.window.table.setFocus()
        QTest.keyClick(
            self.window.table,
            Qt.Key.Key_A,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.application.processEvents()

        self.assertEqual(
            self.controller.selected_ids, {"a", "b", "p"}
        )

    def test_shift_click_selects_range_from_anchor(self) -> None:
        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self._point("p"),
        )
        self.assertEqual(self.controller.selected_ids, {"p"})

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
            self._point("a"),
        )
        self.application.processEvents()

        self.assertEqual(
            self.controller.selected_ids, {"a", "b", "p"}
        )

    def test_geometry_is_saved_on_close(self) -> None:
        self.window.resize(912, 640)
        self.application.processEvents()

        self.window.close()

        ui = self.controller.settings["ui"]
        self.assertTrue(ui["geometry"])
        self.assertFalse(hasattr(self.window, "body_splitter"))
        self.assertFalse(hasattr(self.window, "side_splitter"))

    def test_saved_geometry_is_restored(self) -> None:
        # Offscreen-экран 800×600: окно шире него Qt подрежет при восстановлении.
        self.window.resize(760, 560)
        self.application.processEvents()
        self.window.close()
        saved = dict(self.controller.settings["ui"])

        second_controller = FakeController(list(self.apps))
        second_controller.settings["ui"] = dict(saved)
        second = App(second_controller)  # type: ignore[arg-type]
        self.application.processEvents()

        self.assertEqual(second.size().width(), 760)
        second.close()
        second.deleteLater()

    def test_aggregate_helper_ignores_protected_for_lock(self) -> None:
        protected = AppInfo(
            id="prot", name="P", target=EXISTING_TARGET, protected=True
        )
        self.assertEqual(status_aggregate([protected], "locked"), "none")
        self.assertEqual(status_aggregate([APPS[0]], "favorite"), "none")
        self.assertEqual(
            status_aggregate([APPS[0], APPS[1]], "favorite"), "none"
        )


class PlanPanelTest(QtTestCase):
    """Pop-up «Сводка / Журнал»: вкладка «Сводка» с двумя колонками."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(
            [
                AppInfo(id="a", name="Альфа", target=EXISTING_TARGET),
                AppInfo(id="b", name="Бета", target=EXISTING_TARGET),
                AppInfo(id="c", name="Гамма", target=EXISTING_TARGET),
            ]
        )
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 620)
        self.window._apply_filter()
        self.window.show()
        self.window._details_open = True
        self.window._select_details_tab("summary")
        self.window._apply_details_state()
        self.application.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _preview(
        self,
        *,
        open_items: list[AppInfo] | None = None,
        close_items: list[AppInfo] | None = None,
        empty: bool = False,
    ) -> PlanPreview:
        apps = self.controller.apps
        if open_items is None:
            open_items = [apps[0]]
        if close_items is None:
            close_items = [apps[1]]
        return PlanPreview(
            start=PlanOverview(
                to_launch=list(open_items),
                rows=[
                    PlannedAction(app.id, app.name, "launch")
                    for app in open_items
                ],
                empty_selection=empty,
            ),
            stop=StopOverview(to_close=list(close_items)),
        )

    def _summary(self):
        return self.window.summary_box

    def test_empty_selection_shows_only_warning_without_columns(self) -> None:
        self.controller.plan = PlanPreview(
            start=PlanOverview(empty_selection=True),
            stop=StopOverview(),
        )
        self.window._update_plan_panel()
        self.application.processEvents()

        summary = self._summary()
        self.assertTrue(summary.empty_label.isVisible())
        self.assertIn("Ничего не выбрано", summary.empty_label.text())
        self.assertFalse(summary.columns.isVisible())
        self.assertFalse(summary.open_column.isVisible())
        self.assertFalse(summary.close_column.isVisible())
        self.assertFalse(summary.open_column.title_label.isVisible())
        self.assertFalse(summary.close_column.title_label.isVisible())
        self.assertEqual(summary.open_column.count_label.text(), "0")
        self.assertEqual(summary.close_column.count_label.text(), "0")

    def test_two_columns_show_open_and_close_lists_side_by_side(self) -> None:
        alpha, beta, gamma = self.controller.apps
        self.controller.plan = self._preview(
            open_items=[alpha, beta, gamma],
            close_items=[alpha],
        )
        self.window._update_plan_panel()
        self.application.processEvents()

        summary = self._summary()
        self.assertFalse(summary.empty_label.isVisible())
        self.assertTrue(summary.columns.isVisible())
        open_col = summary.open_column
        close_col = summary.close_column
        self.assertEqual(open_col.title_label.text(), "Откроется")
        self.assertEqual(close_col.title_label.text(), "Закроется")
        self.assertEqual(open_col.subtitle_label.text(), "По кнопке СТАРТ")
        self.assertEqual(close_col.subtitle_label.text(), "По кнопке СТОП")
        self.assertEqual(open_col.count_label.text(), "3")
        self.assertEqual(close_col.count_label.text(), "1")

        self.assertTrue(open_col.list.isVisible())
        self.assertFalse(open_col.empty_label.isVisible())
        self.assertTrue(close_col.list.isVisible())
        self.assertEqual(
            [open_col.list.item(i).text() for i in range(open_col.list.count())],
            ["Альфа", "Бета", "Гамма"],
        )
        self.assertEqual(close_col.list.item(0).text(), "Альфа")
        for column in (open_col, close_col):
            self.assertEqual(
                column.list.iconSize(), QSize(16, 16)
            )
            self.assertEqual(
                column.list.verticalScrollMode(),
                column.list.ScrollMode.ScrollPerPixel,
            )
            self.assertFalse(column.list.item(0).icon().isNull())
            self.assertEqual(column.list.item(0).toolTip(), "Альфа")

        open_geom = open_col.geometry()
        close_geom = close_col.geometry()
        self.assertLess(open_geom.left(), close_geom.left())
        self.assertEqual(open_geom.top(), close_geom.top())
        self.assertLess(open_geom.right(), close_geom.left())
        self.assertGreater(open_geom.width(), 0)
        self.assertEqual(open_geom.width(), close_geom.width())
        self.assertEqual(open_col.objectName(), "summaryColumn")
        self.assertEqual(open_col.title_label.objectName(), "summaryColumnTitle")
        self.assertEqual(open_col.list.objectName(), "summaryList")
        self.assertEqual(open_col.width(), 260)
        self.assertEqual(close_col.width(), 260)
        self.assertLess(close_geom.right(), summary.columns.width())

        first = open_col.list.visualItemRect(open_col.list.item(0))
        second = open_col.list.visualItemRect(open_col.list.item(1))
        third = open_col.list.visualItemRect(open_col.list.item(2))
        self.assertLess(first.top(), second.top())
        self.assertLess(second.top(), third.top())

    def test_close_column_has_own_empty_state_with_selection(self) -> None:
        alpha = self.controller.apps[0]
        self.controller.plan = self._preview(
            open_items=[alpha], close_items=[]
        )
        self.window._update_plan_panel()
        self.application.processEvents()

        summary = self._summary()
        self.assertTrue(summary.columns.isVisible())
        self.assertFalse(summary.empty_label.isVisible())
        self.assertTrue(summary.open_column.list.isVisible())
        self.assertFalse(summary.close_column.list.isVisible())
        self.assertTrue(summary.close_column.empty_label.isVisible())
        self.assertIn(
            "нет запущенных", summary.close_column.empty_label.text()
        )
        self.assertEqual(summary.close_column.count_label.text(), "0")

    def test_stop_column_uses_stop_plan(self) -> None:
        alpha, beta = self.controller.apps[0], self.controller.apps[1]
        self.controller.plan = self._preview(
            open_items=[alpha], close_items=[beta]
        )
        self.window._update_plan_panel()

        summary = self._summary()
        self.assertEqual(summary.open_column.list.item(0).text(), "Альфа")
        self.assertEqual(summary.close_column.list.item(0).text(), "Бета")

    def test_names_are_plain_text_not_html(self) -> None:
        dangerous = AppInfo(
            id="bad",
            name="<b>Опасное</b>",
            target=EXISTING_TARGET,
        )
        self.controller.plan = self._preview(
            open_items=[dangerous], close_items=[dangerous]
        )
        self.window._update_plan_panel()

        summary = self._summary()
        self.assertEqual(
            summary.open_column.list.item(0).text(), "<b>Опасное</b>"
        )
        self.assertEqual(
            summary.close_column.list.item(0).text(), "<b>Опасное</b>"
        )

    def test_busy_freezes_panel_contents(self) -> None:
        self.controller.plan = self._preview()
        self.window._update_plan_panel()
        summary = self._summary()
        frozen = (
            summary.open_column.list.item(0).text(),
            summary.close_column.list.item(0).text(),
            summary.open_column.count_label.text(),
        )

        self.controller.plan = PlanPreview(
            start=PlanOverview(
                to_launch=[
                    AppInfo(id="x", name="Гамма", target=EXISTING_TARGET)
                ]
            )
        )
        self.controller.busy = True
        self.window._update_plan_panel()

        self.assertEqual(
            (
                summary.open_column.list.item(0).text(),
                summary.close_column.list.item(0).text(),
                summary.open_column.count_label.text(),
            ),
            frozen,
        )

    def test_selection_change_schedules_debounced_update(self) -> None:
        self.window.plan_timer.stop()
        self.window._update_counts()

        self.assertTrue(self.window.plan_timer.isActive())
        self.assertTrue(self.window.plan_timer.isSingleShot())
        self.assertEqual(self.window.plan_timer.interval(), 275)

    def test_summary_reuses_items_when_plan_unchanged(self) -> None:
        alpha = self.controller.apps[0]
        self.controller.plan = self._preview(
            open_items=[alpha], close_items=[]
        )
        self.window._update_plan_panel()
        column = self.window.summary_box.open_column
        first_item = column.list.item(0)
        self.assertIsNotNone(first_item)

        self.window._update_plan_panel()

        self.assertIs(column.list.item(0), first_item)
        self.assertEqual(column.list.count(), 1)

    def test_hidden_summary_does_not_build_plan_or_load_icons(self) -> None:
        self.window._select_details_tab("log")
        self.window._apply_details_state()
        self.window._plan_dirty = False
        self.window.plan_timer.stop()
        alpha = self.controller.apps[0]
        self.controller.plan = self._preview(
            open_items=[alpha], close_items=[]
        )
        with patch.object(
            self.controller, "plan_preview", side_effect=AssertionError
        ), patch.object(
            self.window._icon_cache, "pixmap", side_effect=AssertionError
        ):
            self.window._update_counts()

        self.assertTrue(self.window._plan_dirty)
        self.assertFalse(self.window.plan_timer.isActive())
        self.assertFalse(self.window.summary_box.open_column.list.count())

    def test_opening_summary_builds_plan_once_and_defers_icons(self) -> None:
        self.window._select_details_tab("log")
        self.window._apply_details_state()
        self.window._plan_dirty = False
        alpha, beta = self.controller.apps[0], self.controller.apps[1]
        self.controller.plan = self._preview(
            open_items=[alpha, beta], close_items=[]
        )
        self.window._update_counts()
        self.assertTrue(self.window._plan_dirty)

        calls: list[object] = []
        original_preview = self.controller.plan_preview

        def preview(running):
            calls.append(running)
            return original_preview(running)

        with patch.object(
            self.controller, "plan_preview", side_effect=preview
        ), patch.object(
            self.window._icon_cache,
            "pixmap",
            side_effect=AssertionError,
        ):
            self.window._select_details_tab("summary")

        self.assertEqual(len(calls), 1)
        self.assertFalse(self.window._plan_dirty)
        column = self.window.summary_box.open_column
        self.assertEqual(column.list.count(), 2)
        self.assertEqual(column.list.item(0).text(), "Альфа")
        self.assertTrue(self.window._plan_icon_timer.isActive())
        self.assertIsNotNone(column.list.item(0).icon())
        self.assertFalse(column.list.item(0).icon().isNull())



class BottomOverlayTest(QtTestCase):
    """Плавающие элементы над таблицей: чипы и pop-up не сжимают таблицу."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(
            [
                AppInfo(id="a", name="Альфа", target=EXISTING_TARGET),
                AppInfo(id="b", name="Бета", target=EXISTING_TARGET),
            ]
        )
        self.controller.settings["ui"] = {"filters_open": True}
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(760, 560)
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _card_rect(self) -> QRect:
        host = self.window.popup_host.geometry()
        return QRect(
            host.left() + DETAILS_POPUP_SHADOW_PAD,
            host.top() + DETAILS_POPUP_SHADOW_PAD,
            host.width() - 2 * DETAILS_POPUP_SHADOW_PAD,
            host.height() - 2 * DETAILS_POPUP_SHADOW_PAD,
        )

    def _viewport_origin(self) -> QPoint:
        return self.window.table.viewport().mapTo(
            self.window.centralWidget(), QPoint(0, 0)
        )

    def test_overlays_are_not_in_layout(self) -> None:
        layout = self.window.centralWidget().layout()
        self.assertEqual(layout.indexOf(self.window.filter_host), -1)
        self.assertEqual(layout.indexOf(self.window.popup_host), -1)
        self.assertEqual(layout.indexOf(self.window.table), -1)
        info_row = layout.itemAt(2).layout()
        self.assertIsNotNone(info_row)
        self.assertIs(info_row.itemAt(0).widget(), self.window.info_bar)
        table_row = layout.itemAt(3).layout()
        self.assertIsNotNone(table_row)
        self.assertIs(table_row.itemAt(0).widget(), self.window.table_card)
        self.assertEqual(layout.indexOf(self.window.bottom_bar), 4)
        self.assertIs(
            self.window.table.parentWidget(), self.window.table_card
        )
        self.assertFalse(self.window.table.mask().isEmpty())
        self.assertIn("QFrame#tableCard", self.application.styleSheet())
        self.assertIs(
            self.window.filter_host.parentWidget(), self.window.table.viewport()
        )
        self.assertIs(
            self.window.popup_host.parentWidget(), self.window.centralWidget()
        )

    def test_filter_dock_floats_above_table_and_bar(self) -> None:
        table = self.window.table.geometry()
        viewport = self.window.table.viewport()
        dock = self.window.filter_host.geometry()
        self.assertTrue(self.window.filter_host.isVisible())
        self.assertEqual(dock.height(), FILTER_DOCK_HEIGHT)
        self.assertEqual(dock.left(), 0)
        self.assertEqual(dock.width(), viewport.width())
        self.assertEqual(dock.top(), viewport.height() - FILTER_DOCK_HEIGHT)
        self.assertLessEqual(dock.top(), viewport.height())
        self.assertLess(dock.top(), table.height())
        self.assertEqual(
            self.window.table.horizontalScrollMode().name,
            "ScrollPerPixel",
        )
        self.assertEqual(self.window.filter_scroll.width() > 0, True)
        self.assertIsNot(
            self.window.filter_host.parentWidget(),
            self.window.table.horizontalScrollBar(),
        )
        self.window.filters_button.click()
        self.application.processEvents()
        self.assertFalse(self.window.filter_host.isVisible())

        self.window.filters_button.click()
        self.application.processEvents()
        self.assertTrue(self.window.filter_host.isVisible())
        self.assertEqual(self.window.table.geometry(), table)

    def test_filter_dock_does_not_cover_horizontal_scrollbar(self) -> None:
        table = self.window.table
        table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOn
        )
        self.window.show()
        self.application.processEvents()

        viewport = table.viewport()
        bar = table.horizontalScrollBar()
        dock = self.window.filter_host
        self.assertTrue(bar.isVisible())
        viewport_bottom = viewport.mapTo(
            table, QPoint(0, viewport.height())
        ).y()
        bar_top = bar.mapTo(table, QPoint(0, 0)).y()
        dock_bottom = dock.mapTo(table, QPoint(0, dock.height())).y()
        self.assertLessEqual(dock_bottom, viewport_bottom)
        self.assertLessEqual(viewport_bottom, bar_top)
        self.assertLessEqual(dock.geometry().bottom(), viewport.height() - 1)

    def test_empty_filter_area_click_reaches_table_rows(self) -> None:
        apps = [
            AppInfo(
                id=f"app{index}",
                name=f"Приложение {index}",
                target=EXISTING_TARGET,
            )
            for index in range(40)
        ]
        controller = FakeController(apps)
        window = App(controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window.resize(760, 420)
        window._apply_filter()
        window.show()
        self.application.processEvents()

        viewport = window.table.viewport()
        dock = window.filter_host.geometry()
        click = QPoint(4, dock.top() + 8)
        index = window.table.indexAt(click)
        self.assertTrue(index.isValid())
        app = window.model.app_at(index.row())
        self.assertIsNotNone(app)
        controller.selected_ids.clear()

        QTest.mouseClick(
            window.filter_host,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(4, 8),
        )
        self.application.processEvents()

        self.assertIn(app.id, controller.selected_ids)
        self.assertGreaterEqual(dock.top() + dock.height(), 0)
        self.assertLessEqual(dock.bottom(), viewport.height())

    def test_hover_under_empty_filter_area_highlights_table_row(self) -> None:
        self.window.close()
        self.application.processEvents()
        apps = [
            AppInfo(
                id=f"app{index}",
                name=f"Приложение {index}",
                target=EXISTING_TARGET,
            )
            for index in range(40)
        ]
        window = App(FakeController(apps))  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window.resize(760, 420)
        window._apply_filter()
        window.show()
        self.application.processEvents()

        dock = window.filter_host
        point = QPoint(4, 8)
        target = QPoint(point.x(), dock.geometry().top() + point.y())
        index = window.table.indexAt(target)
        self.assertTrue(index.isValid())

        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(point),
            QPointF(dock.mapToGlobal(point)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(dock, move)
        self.application.processEvents()
        self.assertEqual(
            window.table.app_delegate.hover_row, index.row()
        )

        move_away = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(400, 4),
            QPointF(window.table.viewport().mapToGlobal(QPoint(400, 4))),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.table.mouseMoveEvent(move_away)
        self.application.processEvents()
        self.assertNotEqual(
            window.table.app_delegate.hover_row, index.row()
        )

    def test_filter_dock_stays_put_when_table_scrolls(self) -> None:
        apps = [
            AppInfo(
                id=f"app{index}",
                name=f"Приложение {index}",
                target=EXISTING_TARGET,
            )
            for index in range(40)
        ]
        window = App(FakeController(apps))  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window.resize(760, 420)
        window._apply_filter()
        window.show()
        self.application.processEvents()

        dock = window.filter_host
        before = dock.geometry()
        window.table.verticalScrollBar().setValue(120)
        self.application.processEvents()
        self.assertEqual(dock.geometry(), before)

        window.table.verticalScrollBar().setValue(0)
        self.application.processEvents()
        self.assertEqual(dock.geometry(), before)

    def test_popup_shadow_padding_does_not_block_scrollbars(self) -> None:
        apps = [
            AppInfo(
                id=f"app{index}",
                name=f"Приложение {index}",
                target=EXISTING_TARGET,
            )
            for index in range(40)
        ]
        window = App(FakeController(apps))  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window.resize(760, 420)
        window._apply_filter()
        window.show()
        self.application.processEvents()

        table = window.table
        table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOn
        )
        table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOn
        )
        table.setColumnWidth(COLUMN_NAME, 1400)
        window._details_open = True
        window._apply_details_state()
        self.application.processEvents()

        host = window.popup_host
        mask = host.mask().boundingRect()
        self.assertEqual(
            mask,
            QRect(
                DETAILS_POPUP_SHADOW_PAD,
                DETAILS_POPUP_SHADOW_PAD,
                host.width() - 2 * DETAILS_POPUP_SHADOW_PAD,
                host.height() - 2 * DETAILS_POPUP_SHADOW_PAD,
            ),
        )
        host_geometry = host.geometry()
        central = window.centralWidget()
        self.assertFalse(
            host.mask().contains(
                QPoint(host.width() - 1, host.height() // 2)
            )
        )
        self.assertFalse(
            host.mask().contains(
                QPoint(host.width() // 2, host.height() - 1)
            )
        )
        vbar = table.verticalScrollBar()
        hbar = table.horizontalScrollBar()
        vbar_origin = vbar.mapTo(central, QPoint(0, 0))
        vbar_global = central.mapToGlobal(
            QPoint(
                vbar_origin.x() + vbar.width() // 2,
                host_geometry.top() + host_geometry.height() // 2,
            )
        )
        hbar_origin = hbar.mapTo(central, QPoint(0, 0))
        hbar_global = central.mapToGlobal(
            QPoint(
                host_geometry.left() + host_geometry.width() // 2,
                hbar_origin.y() + hbar.height() // 2,
            )
        )
        self.assertIs(QApplication.widgetAt(vbar_global), vbar)
        self.assertIs(QApplication.widgetAt(hbar_global), hbar)

    def test_details_popup_sits_above_bar_and_filter_dock_moves_up(self) -> None:
        table = self.window.table.geometry()
        viewport = self.window.table.viewport()
        view_origin = self._viewport_origin()
        bar_top = self.window.bottom_bar.geometry().top()
        self.window._details_open = True
        self.window._apply_details_state()
        self.application.processEvents()

        card = self._card_rect()
        self.assertEqual(card.height(), DETAILS_POPUP_HEIGHT)
        expected_card_bottom = min(
            view_origin.y() + viewport.height(),
            bar_top - DETAILS_POPUP_GAP,
        )
        self.assertEqual(card.top() + card.height(), expected_card_bottom)
        dock = self.window.filter_host.geometry()
        self.assertEqual(
            dock.top(),
            card.top()
            - view_origin.y()
            - FILTER_DOCK_GAP
            - FILTER_DOCK_HEIGHT,
        )
        dock_origin = self.window.filter_host.mapTo(
            self.window.centralWidget(), QPoint(0, 0)
        )
        self.assertEqual(
            dock_origin.y() + dock.height() + FILTER_DOCK_GAP, card.top()
        )
        self.assertLess(dock.top(), table.height())
        self.assertEqual(self.window.table.geometry(), table)

        self.window._details_open = False
        self.window._apply_details_state()
        self.application.processEvents()
        dock = self.window.filter_host.geometry()
        self.assertEqual(
            dock.top(), viewport.height() - FILTER_DOCK_HEIGHT
        )
        self.assertFalse(self.window.popup_host.isVisible())

    def test_resize_keeps_overlays_aligned_with_table(self) -> None:
        self.window.resize(720, 540)
        self.window._details_open = True
        self.window._apply_details_state()
        self.application.processEvents()

        table = self.window.table.geometry()
        viewport = self.window.table.viewport()
        view_origin = self._viewport_origin()
        card = self._card_rect()
        self.assertEqual(
            card.left(), view_origin.x() + DETAILS_POPUP_SIDE_INSET
        )
        self.assertEqual(
            card.width(), viewport.width() - 2 * DETAILS_POPUP_SIDE_INSET
        )
        dock = self.window.filter_host.geometry()
        self.assertEqual(dock.left(), 0)
        self.assertEqual(dock.width(), viewport.width())
        central = self.window.centralWidget()
        self.assertEqual(self.window.bottom_bar.geometry().left(), 0)
        self.assertEqual(
            self.window.bottom_bar.geometry().width(), central.width()
        )
        self.assertEqual(self.window.table_card.geometry().left(), 12)
        self.assertEqual(
            self.window.table_card.width(), central.width() - 24
        )

    def _popup_card_geometry(self) -> tuple[int, int, int, int]:
        host = self.window.popup_host.geometry()
        return (
            host.left() + DETAILS_POPUP_SHADOW_PAD,
            host.top() + DETAILS_POPUP_SHADOW_PAD,
            host.width() - 2 * DETAILS_POPUP_SHADOW_PAD,
            DETAILS_POPUP_HEIGHT,
        )

    def test_popup_fade_effect_is_not_on_masked_host(self) -> None:
        # QGraphicsOpacityEffect на замаскированном host сдвигает отрисовку
        # на поля тени; эффект должен быть на карточке без маски.
        self.window._details_open = True
        self.window._apply_details_state()
        self.application.processEvents()

        self.assertFalse(self.window.popup_host.mask().isEmpty())
        self.assertIsNone(self.window.popup_host.graphicsEffect())
        self.assertIs(
            self.window.details_popup.graphicsEffect(),
            self.window._popup_opacity,
        )

    def test_popup_animation_fades_in_place(self) -> None:
        self.window._details_open = False
        self.window._apply_details_state()
        self.application.processEvents()
        self.assertIsNotNone(self.window._popup_opacity)

        self.window.details_toggle_button.click()
        self.application.processEvents()
        animation = self.window._popup_animation
        self.assertIsNotNone(animation)
        self.assertTrue(self.window.popup_host.isVisible())
        opened = self._popup_card_geometry()
        self.assertLessEqual(self.window._popup_opacity.opacity(), 1.0)
        QTest.qWait(POPUP_ANIMATION_MS + 40)
        self.application.processEvents()
        self.assertIsNone(self.window._popup_animation)
        self.assertAlmostEqual(self.window._popup_opacity.opacity(), 1.0)
        self.assertEqual(self._popup_card_geometry(), opened)

        self.window.details_toggle_button.click()
        self.assertIsNotNone(self.window._popup_animation)
        self.assertTrue(self.window.popup_host.isVisible())
        QTest.qWait(POPUP_ANIMATION_MS + 40)
        self.application.processEvents()
        self.assertIsNone(self.window._popup_animation)
        self.assertFalse(self.window.popup_host.isVisible())


class RowActionsTest(QtTestCase):
    """Чистая сборка рядов иконок без виджетов."""

    def test_statuses_have_fixed_order_and_colors(self) -> None:
        app = AppInfo(
            id="x",
            name="X",
            target=r"C:\x.exe",
            favorite=True,
            locked=True,
            run_as_admin=True,
        )
        statuses = app_status_actions(app, True)

        self.assertEqual(
            [item.key for item in statuses],
            ["close", "favorite", "locked", "run_as_admin"],
        )
        self.assertEqual(
            [item.icon for item in statuses],
            ["stop", "star-filled", "lock-filled", "shield-filled"],
        )
        for status in statuses:
            self.assertIsNotNone(status.color, status.key)

    def test_hidden_replaces_favorite_in_statuses(self) -> None:
        app = AppInfo(
            id="x",
            name="X",
            target=r"C:\x.exe",
            hidden=True,
        )
        statuses = app_status_actions(app, False)

        self.assertEqual([item.key for item in statuses], ["hidden"])
        self.assertEqual(statuses[0].icon, "eye-off-filled")

    def test_actions_have_fixed_order(self) -> None:
        actions = app_row_actions(APPS[0], False)

        self.assertEqual(
            [item.key for item in actions],
            [
                "launch",
                "favorite",
                "hidden",
                "locked",
                "run_as_admin",
                "rename",
                "open_location",
            ],
        )
        self.assertEqual(actions[0].icon, "play")
        self.assertEqual(actions[-1].icon, "folder")
        self.assertEqual(
            [item.icon for item in actions[1:6]],
            ["star", "eye-off", "lock", "shield", "pencil"],
        )
        for action in actions:
            if action.key in (
                "favorite",
                "hidden",
                "locked",
                "run_as_admin",
                "rename",
            ):
                self.assertEqual(action.color, ICON_MUTED, action.key)
            else:
                self.assertIsNone(action.color, action.key)

    def test_active_statuses_stay_as_mirror_actions(self) -> None:
        app = AppInfo(
            id="x",
            name="X",
            target=r"C:\x.exe",
            favorite=True,
            locked=True,
            run_as_admin=True,
        )
        actions = {item.key: item for item in app_row_actions(app, False)}

        favorite = actions["favorite"]
        self.assertEqual(favorite.icon, "star-filled")
        self.assertEqual(favorite.color, ICON_FAVORITE)
        self.assertEqual(favorite.label, "Убрать из избранного")
        admin = actions["run_as_admin"]
        self.assertEqual(admin.icon, "shield-filled")
        self.assertEqual(admin.color, ICON_ADMIN)
        self.assertEqual(admin.label, "Не запускать от администратора")
        locked = actions["locked"]
        self.assertEqual(locked.icon, "lock-filled")
        self.assertEqual(locked.color, ICON_LOCK)
        self.assertEqual(locked.label, "Снять защиту от закрытия")
        hidden = actions["hidden"]
        self.assertEqual(hidden.icon, "eye-off")
        self.assertEqual(hidden.color, ICON_MUTED)
        self.assertEqual(hidden.label, "Скрыть")

    def test_mass_actions_are_mirrored_aggregates(self) -> None:
        favorite = AppInfo(
            id="f",
            name="F",
            target=EXISTING_TARGET,
            favorite=True,
            hidden=True,
        )
        favorite_two = AppInfo(
            id="f2",
            name="F2",
            target=EXISTING_TARGET,
            favorite=True,
            hidden=True,
        )
        actions = {
            item.key: item
            for item in mass_row_actions([favorite, favorite_two], set())
        }

        on = actions["favorite"]
        self.assertEqual(on.label, "Убрать из избранного")
        self.assertEqual(on.icon, "star-filled")
        self.assertEqual(on.color, ICON_FAVORITE)
        hidden = actions["hidden"]
        self.assertEqual(hidden.label, "Показать")
        self.assertEqual(hidden.icon, "eye-off-filled")
        self.assertEqual(hidden.color, ICON_HIDDEN)

        partial = {
            item.key: item
            for item in mass_row_actions([favorite, APPS[0]], set())
        }
        self.assertEqual(partial["favorite"].label, "Добавить в избранное")
        self.assertEqual(partial["favorite"].icon, "star")
        self.assertEqual(partial["favorite"].color, ICON_MUTED)
        self.assertEqual(partial["hidden"].label, "Скрыть")
        self.assertEqual(partial["hidden"].icon, "eye-off")
        self.assertEqual(partial["hidden"].color, ICON_MUTED)

        admin_a = AppInfo(
            id="adm1",
            name="A1",
            target=EXISTING_TARGET,
            run_as_admin=True,
            locked=True,
        )
        admin_b = AppInfo(
            id="adm2",
            name="A2",
            target=EXISTING_TARGET,
            run_as_admin=True,
            locked=True,
        )
        active = {
            item.key: item for item in mass_row_actions([admin_a, admin_b], set())
        }
        self.assertEqual(
            active["run_as_admin"].label,
            "Не запускать от администратора",
        )
        self.assertEqual(active["run_as_admin"].icon, "shield-filled")
        self.assertEqual(active["run_as_admin"].color, ICON_ADMIN)
        self.assertEqual(active["locked"].label, "Снять защиту от закрытия")
        self.assertEqual(active["locked"].icon, "lock-filled")
        self.assertEqual(active["locked"].color, ICON_LOCK)

        protected = AppInfo(
            id="prot",
            name="P",
            target=EXISTING_TARGET,
            protected=True,
        )
        mixed = mass_row_actions([protected, MANUAL_APP], set())
        locked = next(item for item in mixed if item.key == "locked")
        self.assertEqual(locked.label, "Защитить от закрытия")
        self.assertEqual(locked.icon, "lock")
        self.assertEqual(locked.color, ICON_MUTED)

    def test_mass_actions_have_fixed_order(self) -> None:
        actions = mass_row_actions([APPS[0], MANUAL_APP], {"one"})

        self.assertEqual(
            [item.key for item in actions],
            [
                "launch",
                "close",
                "favorite",
                "hidden",
                "locked",
                "run_as_admin",
                "clear_selection",
            ],
        )

    def test_mass_actions_need_at_least_two_apps(self) -> None:
        self.assertEqual(mass_row_actions([APPS[0]], set()), [])

    def test_mass_actions_skip_launch_for_running_group(self) -> None:
        actions = mass_row_actions([APPS[0], MANUAL_APP], {"one", "manual"})
        keys = [item.key for item in actions]

        self.assertNotIn("launch", keys)
        self.assertIn("close", keys)

    def test_mass_actions_skip_close_for_protected_apps(self) -> None:
        actions = mass_row_actions([APPS[0], APPS[1]], {"one", "two"})
        close = next(item for item in actions if item.key == "close")

        self.assertEqual(close.tooltip, "Закрыть выбранные (1)")
        self.assertNotIn("launch", [item.key for item in actions])

    def test_folder_action_hidden_for_unavailable_paths(self) -> None:
        missing = app_row_actions(APPS[1], False)
        shell_target = AppInfo(
            id="uwp",
            name="UWP",
            target=r"shell:AppsFolder\Microsoft.WindowsCalculator_8wekyb3d8bbwe",
        )

        self.assertNotIn("open_location", [item.key for item in missing])
        self.assertNotIn(
            "open_location", [item.key for item in app_row_actions(shell_target, False)]
        )
        self.assertIn(
            "open_location", [item.key for item in app_row_actions(APPS[0], False)]
        )

    def test_custom_name_mirrors_rename_as_reset(self) -> None:
        app = AppInfo(
            id="renamed",
            name="Своё имя",
            target=EXISTING_TARGET,
            custom_name="Своё имя",
            original_name="Исходное",
        )

        statuses = app_status_actions(app, False)
        actions = {item.key: item for item in app_row_actions(app, False)}

        self.assertEqual(statuses[-1].key, "rename")
        self.assertEqual(statuses[-1].icon, "pencil-filled")
        self.assertIsNotNone(statuses[-1].color)
        rename = actions["rename"]
        self.assertEqual(rename.icon, "pencil-filled")
        self.assertEqual(rename.color, ICON_RENAME)
        self.assertEqual(rename.label, "Сбросить название")

    def test_launch_and_close_are_mutually_exclusive(self) -> None:
        stopped = [item.key for item in app_row_actions(APPS[0], False)]
        running = [item.key for item in app_row_actions(APPS[0], True)]
        running_statuses = [
            item.key for item in app_status_actions(APPS[0], True)
        ]

        self.assertIn("launch", stopped)
        self.assertNotIn("launch", running)
        self.assertIn("close", running)
        self.assertIn("close", running_statuses)

    def test_protected_app_has_disabled_close(self) -> None:
        actions = {item.key: item for item in app_row_actions(APPS[1], True)}
        statuses = {item.key: item for item in app_status_actions(APPS[1], True)}

        self.assertTrue(APPS[1].is_protected)
        self.assertNotIn("locked", actions)
        self.assertFalse(actions["close"].enabled)
        self.assertFalse(statuses["close"].enabled)
        self.assertEqual(statuses["close"].tooltip, "Защищено от закрытия")

    def test_trash_only_for_unprotected_manual_apps(self) -> None:
        manual_keys = [item.key for item in app_row_actions(MANUAL_APP, False)]
        self.assertIn("remove", manual_keys)

        manual_protected = AppInfo(
            id="p",
            name="P",
            target=r"C:\p.exe",
            source="manual",
            protected=True,
        )
        self.assertNotIn(
            "remove", [item.key for item in app_row_actions(manual_protected, False)]
        )
        self.assertNotIn(
            "remove", [item.key for item in app_row_actions(APPS[0], False)]
        )

    def test_trash_is_destructive(self) -> None:
        action = next(
            item
            for item in app_row_actions(MANUAL_APP, False)
            if item.key == "remove"
        )

        self.assertEqual(action.icon, "trash")
        self.assertTrue(action.destructive)

    def test_icon_column_width_counts_icons(self) -> None:
        step = ACTION_ICON_SIZE + ACTION_SPACING

        self.assertEqual(icon_column_width(0), 0)
        self.assertEqual(icon_column_width(1), step + 8)
        self.assertEqual(icon_column_width(7), 7 * step + 8)

    def test_icon_tooltips_use_exact_wording(self) -> None:
        actions = {item.key: item for item in app_row_actions(APPS[0], False)}
        self.assertEqual(actions["launch"].tooltip, "Запустить")
        self.assertEqual(actions["favorite"].tooltip, "Добавить в избранное")
        self.assertEqual(actions["hidden"].tooltip, "Скрыть приложение")
        self.assertEqual(actions["locked"].tooltip, "Защитить от закрытия")
        self.assertEqual(
            actions["run_as_admin"].tooltip,
            "Запускать от администратора",
        )
        self.assertEqual(
            actions["open_location"].tooltip, "Открыть папку"
        )
        self.assertEqual(actions["rename"].tooltip, "Переименовать")

        running = {
            item.key: item for item in app_status_actions(APPS[0], True)
        }
        self.assertEqual(running["close"].tooltip, "Закрыть приложение")

        favorite = AppInfo(
            id="f", name="F", target=r"C:\f.exe", favorite=True
        )
        self.assertEqual(
            app_status_actions(favorite, False)[0].tooltip,
            "Убрать из избранного",
        )

        hidden = AppInfo(id="h", name="H", target=r"C:\h.exe", hidden=True)
        self.assertEqual(
            app_status_actions(hidden, False)[0].tooltip,
            "Показать приложение",
        )

        locked = AppInfo(id="l", name="L", target=r"C:\l.exe", locked=True)
        self.assertEqual(
            app_status_actions(locked, False)[0].tooltip,
            "Снять защиту от закрытия",
        )

        admin = AppInfo(
            id="a",
            name="A",
            target=r"C:\a.exe",
            run_as_admin=True,
        )
        self.assertEqual(
            app_status_actions(admin, False)[0].tooltip,
            "Запуск от администратора: переключить",
        )

        protected = {
            item.key: item for item in app_status_actions(APPS[1], True)
        }
        self.assertEqual(
            protected["close"].tooltip, "Защищено от закрытия"
        )

    def test_action_icons_are_pale_without_attention(self) -> None:
        launch = next(
            item for item in app_row_actions(APPS[0], False) if item.key == "launch"
        )

        self.assertEqual(
            action_icon_color(
                launch, enabled=True, highlighted=False, active_hover=False
            ),
            ICON_DISABLED,
        )
        self.assertEqual(
            action_icon_color(
                launch, enabled=True, highlighted=True, active_hover=False
            ),
            ICON_TEXT,
        )
        self.assertEqual(
            action_icon_color(
                launch, enabled=False, highlighted=True, active_hover=False
            ),
            ICON_DISABLED,
        )

    def test_status_icons_keep_their_color(self) -> None:
        star = next(
            item
            for item in app_status_actions(
                AppInfo(
                    id="x",
                    name="X",
                    target=EXISTING_TARGET,
                    favorite=True,
                ),
                False,
            )
            if item.key == "favorite"
        )

        self.assertEqual(
            action_icon_color(
                star, enabled=True, highlighted=False, active_hover=False
            ),
            ICON_FAVORITE,
        )


class RowActionInteractionTest(QtTestCase):
    """Нажатия по иконкам, наведение, горячие клавиши и события."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(APPS)
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 400)
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _open(self, apps: list[AppInfo]) -> None:
        self.window.close()
        self.window.deleteLater()
        self.controller = FakeController(apps)
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 400)
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

    def _index(self, column: int, app_id: str = "one"):
        row = self.window.model.app_row(app_id)
        self.assertIsNotNone(row)
        return self.window.model.index(row, column)

    def _rect_in(self, column: int, key: str, app_id: str = "one"):
        for action, rect in self.window.table.app_delegate.action_rects(
            self._index(column, app_id)
        ):
            if action.key == key:
                return rect
        raise AssertionError(f"нет действия {key} в колонке {column}")

    def _action_rect(self, key: str, app_id: str = "one"):
        for column in (COLUMN_NAME, COLUMN_STATUS):
            try:
                return self._rect_in(column, key, app_id)
            except AssertionError:
                continue
        raise AssertionError(f"нет действия {key}")

    def _more_rect(self, app_id: str = "one"):
        return self.window.table.app_delegate.more_rect(
            self._index(COLUMN_NAME, app_id)
        )

    def _click_more(self, app_id: str = "one") -> None:
        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self._more_rect(app_id).center(),
        )
        self.application.processEvents()

    def _menu_action(self, key: str, app_id: str = "one") -> None:
        app = next(
            item for item in self.window.model.apps if item.id == app_id
        )
        menu = self.window._row_menu(app)
        self.addCleanup(menu.deleteLater)
        entry = next(
            action
            for action in menu.actions()
            if not action.isSeparator() and action.data() == key
        )
        entry.trigger()
        self.application.processEvents()

    def _click(self, key: str, app_id: str = "one") -> None:
        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self._action_rect(key, app_id).center(),
        )
        self.application.processEvents()

    def test_icon_rects_fit_their_columns(self) -> None:
        delegate = self.window.table.app_delegate
        status_rects = delegate.action_rects(self._index(COLUMN_STATUS))
        name_index = self._index(COLUMN_NAME)
        more_rects = delegate.action_rects(name_index)
        name_cell = self.window.table.visualRect(name_index)
        status_cell = self.window.table.visualRect(
            self._index(COLUMN_STATUS)
        )

        self.assertEqual(status_rects, [])
        self.assertEqual(len(more_rects), 1)
        self.assertEqual(more_rects[0][0].key, "more")
        self.assertEqual(more_rects[0][1], delegate.more_rect(name_index))
        self.assertLessEqual(more_rects[0][1].right(), name_cell.right())
        self.assertEqual(
            self.window.table.columnWidth(COLUMN_STATUS),
            status_cell.width(),
        )

    def test_hit_testing_finds_more_and_outside(self) -> None:
        delegate = self.window.table.app_delegate
        index = self._index(COLUMN_NAME)
        more = delegate.more_rect(index)
        title_point = QPoint(more.left() - 40, more.center().y())

        self.assertEqual(
            delegate.action_at(index, more.center()).key, "more"
        )
        self.assertIsNone(delegate.action_at(index, title_point))
        self.assertIsNone(
            delegate.action_at(index, more.bottomRight() + QPoint(1, 1))
        )

    def _spy_menu_request(self) -> list[str]:
        """Отключить реальное меню и записать запросы из представления."""

        captured: list[str] = []
        self.window.table.row_menu_requested.disconnect(
            self.window._on_row_menu
        )
        self.window.table.row_menu_requested.connect(
            lambda app_id, _position, _source: captured.append(app_id)
        )
        return captured

    def test_more_click_opens_menu_without_selecting_row(self) -> None:
        captured = self._spy_menu_request()
        self._click_more()

        self.assertEqual(captured, ["one"])
        self.assertEqual(self.controller.selected_ids, set())

    def test_click_on_star_toggles_favorite(self) -> None:
        self._menu_action("favorite")

        self.assertEqual(self.controller.status_changes, [("one", "favorite", True)])

    def test_click_on_eye_toggles_hidden(self) -> None:
        self._menu_action("hidden")

        self.assertEqual(self.controller.status_changes, [("one", "hidden", True)])

    def test_click_on_lock_toggles_locked(self) -> None:
        self._menu_action("locked")

        self.assertEqual(self.controller.status_changes, [("one", "locked", True)])

    def test_click_on_shield_toggles_admin(self) -> None:
        self._menu_action("run_as_admin")

        self.assertEqual(
            self.controller.status_changes, [("one", "run_as_admin", True)]
        )

    def test_click_on_play_launches_in_background(self) -> None:
        self._menu_action("launch")

        self.assertEqual(self.controller.launched, ["one"])

    def test_click_on_stop_closes_in_background(self) -> None:
        self.window.model.set_running({"one"})
        self.application.processEvents()

        self._click("close")

        self.assertEqual(self.controller.closed, ["one"])

    def test_click_on_stop_does_nothing_for_protected_app(self) -> None:
        self.window.model.set_running({"two"})
        self.application.processEvents()

        self._click("close", "two")

        self.assertEqual(self.controller.closed, [])

    def test_click_on_active_status_removes_it(self) -> None:
        favorite_app = AppInfo(
            id="starred",
            name="Starred",
            target=r"C:\starred.exe",
            favorite=True,
        )
        self._open([favorite_app])

        self._click("favorite", "starred")

        self.assertEqual(
            self.controller.status_changes, [("starred", "favorite", False)]
        )

    def test_active_status_stays_as_mirror_menu_action(self) -> None:
        favorite_app = AppInfo(
            id="starred",
            name="Starred",
            target=EXISTING_TARGET,
            favorite=True,
        )
        self._open([favorite_app])
        delegate = self.window.table.app_delegate

        status_keys = [
            action.key
            for action, _rect in delegate.action_rects(
                self._index(COLUMN_STATUS, "starred")
            )
        ]
        menu_keys = [
            item.key for item in app_row_actions(favorite_app, False)
        ]

        self.assertEqual(status_keys, ["favorite"])
        self.assertIn("favorite", menu_keys)
        favorite = next(
            item
            for item in app_row_actions(favorite_app, False)
            if item.key == "favorite"
        )
        self.assertEqual(favorite.icon, "star-filled")
        self.assertEqual(favorite.label, "Убрать из избранного")
        self.assertEqual(
            menu_keys,
            [
                "launch",
                "favorite",
                "hidden",
                "locked",
                "run_as_admin",
                "rename",
                "open_location",
            ],
        )

    def test_busy_row_does_not_open_more_menu(self) -> None:
        self.window.model.set_app_busy("one", True)
        self.application.processEvents()
        captured = self._spy_menu_request()

        self._click_more()

        self.assertEqual(captured, [])

    def test_global_busy_does_not_open_more_menu(self) -> None:
        self.controller.busy = True
        captured = self._spy_menu_request()

        self._click_more()

        self.assertEqual(captured, [])

    def test_more_dots_show_only_on_hover(self) -> None:
        table = self.window.table
        delegate = table.app_delegate
        index = self._index(COLUMN_NAME)
        row = index.row()
        other = self._index(COLUMN_NAME, "two")

        delegate.set_hover(-1, None)
        table.setCurrentIndex(index)
        table.setFocus()
        self.application.processEvents()
        self.assertTrue(table.hasFocus())
        self.assertFalse(delegate.more_button_visible(index))
        self.assertFalse(delegate.more_button_visible(other))

        delegate.set_hover(row, None)
        self.assertTrue(delegate.more_button_visible(index))
        self.assertFalse(delegate.more_button_visible(other))

        delegate.set_hover(-1, None)
        self.assertFalse(delegate.more_button_visible(index))

        self.window.search_edit.setFocus()
        self.application.processEvents()
        self.assertFalse(table.hasFocus())
        self.assertFalse(delegate.more_button_visible(index))

    def test_more_dots_are_not_painted_without_hover(self) -> None:
        table = self.window.table
        delegate = table.app_delegate
        index = self._index(COLUMN_NAME, "two")
        table.setCurrentIndex(index)
        table.setFocus()
        self.window.search_edit.setFocus()
        self.application.processEvents()
        delegate.set_hover(-1, None)
        self.application.processEvents()
        rect = delegate.more_rect(index)
        image = table.viewport().grab().toImage()
        before = {
            image.pixelColor(x, y).name()
            for y in range(rect.top(), rect.bottom() + 1)
            for x in range(rect.left(), rect.right() + 1)
        }

        delegate.set_hover(index.row(), "more")
        self.application.processEvents()
        table.viewport().grab()
        image = table.viewport().grab().toImage()
        after = {
            image.pixelColor(x, y).name()
            for y in range(rect.top(), rect.bottom() + 1)
            for x in range(rect.left(), rect.right() + 1)
        }
        self.assertNotEqual(before, after)

    def test_hover_tracks_row_and_action(self) -> None:
        point = self._more_rect().center()
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(point),
            QPointF(self.window.table.viewport().mapToGlobal(point)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.window.table.mouseMoveEvent(event)

        self.assertEqual(
            self.window.table.app_delegate.hover_row,
            self._index(COLUMN_STATUS).row(),
        )
        self.assertEqual(
            self.window.table.app_delegate.hover_action, "more"
        )

        self.window.table.leaveEvent(QEvent(QEvent.Type.Leave))

        self.assertEqual(self.window.table.app_delegate.hover_row, -1)

    def test_more_column_tooltip(self) -> None:
        delegate = self.window.table.app_delegate
        index = self._index(COLUMN_NAME)
        action = delegate.action_at(
            index, self._rect_in(COLUMN_NAME, "more").center()
        )

        self.assertEqual(action.tooltip, "Действия приложения")

    def test_paint_with_hover_does_not_fail(self) -> None:
        self.window.table.app_delegate.set_hover(
            self._index(COLUMN_STATUS).row(), "favorite"
        )
        self.application.processEvents()

        pixmap = self.window.table.viewport().grab()

        self.assertFalse(pixmap.isNull())

    def test_status_roles_expose_app_and_state(self) -> None:
        model = self.window.model
        index = self._index(COLUMN_STATUS)

        self.assertIs(model.data(index, APP_ROLE), APPS[0])
        self.assertFalse(bool(model.data(index, RUNNING_ROLE)))
        self.assertFalse(bool(model.data(index, BUSY_ROLE)))

        model.set_running({"one"})
        model.set_app_busy("one", True)

        self.assertTrue(bool(model.data(index, RUNNING_ROLE)))
        self.assertTrue(bool(model.data(index, BUSY_ROLE)))

    def test_manual_trash_asks_and_removes(self) -> None:
        self._open([MANUAL_APP])
        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ) as question:
            self._menu_action("remove", "manual")

        self.assertEqual(question.call_count, 1)
        self.assertIn("вручную", question.call_args.args[2])
        self.assertEqual(self.controller.removed, ["manual"])

    def test_manual_trash_can_be_cancelled(self) -> None:
        self._open([MANUAL_APP])
        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            self._menu_action("remove", "manual")

        self.assertEqual(self.controller.removed, [])

    def test_f2_shortcut_starts_inline_rename(self) -> None:
        self.window.table.setCurrentIndex(self._index(COLUMN_STATUS))
        self.window.table.setFocus()

        QTest.keyClick(self.window.table, Qt.Key.Key_F2)
        self.application.processEvents()

        editor = self.window.table.viewport().findChild(QLineEdit)
        self.assertIsNotNone(editor)
        assert editor is not None
        self.assertTrue(editor.isVisible())

        editor.setText("Новое имя")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.application.processEvents()

        self.assertEqual(self.controller.renames, [("one", "Новое имя")])

    def test_enter_runs_start_scenario(self) -> None:
        self.controller.selected_ids.add("one")
        self.window.table.setFocus()

        QTest.keyClick(self.window.table, Qt.Key.Key_Return)
        self.application.processEvents()

        self.assertEqual(self.controller.runs, 1)

    def test_escape_from_inline_rename_keeps_name(self) -> None:
        self.window.table.setCurrentIndex(self._index(COLUMN_STATUS))
        self.window.table.setFocus()

        QTest.keyClick(self.window.table, Qt.Key.Key_F2)
        self.application.processEvents()
        editor = self.window.table.viewport().findChild(QLineEdit)
        self.assertIsNotNone(editor)
        assert editor is not None
        editor.setText("Не сохранять")
        QTest.keyClick(editor, Qt.Key.Key_Escape)
        self.application.processEvents()

        self.assertEqual(self.controller.renames, [])

    def test_delete_shortcut_removes_manual_app(self) -> None:
        self._open([MANUAL_APP])
        self.window.table.setCurrentIndex(
            self._index(COLUMN_STATUS, "manual")
        )
        self.window.table.setFocus()

        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            QTest.keyClick(self.window.table, Qt.Key.Key_Delete)
            self.application.processEvents()

        self.assertEqual(self.controller.removed, ["manual"])

    def _click_cell(self, column: int, app_id: str = "one") -> None:
        row = self.window.model.app_row(app_id)
        self.assertIsNotNone(row)
        rect = self.window.table.visualRect(
            self.window.model.index(row, column)
        )
        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        self.application.processEvents()

    def test_row_click_toggles_selection(self) -> None:
        self._click_cell(COLUMN_NAME)

        self.assertIn("one", self.controller.selected_ids)
        self.assertTrue(
            bool(
                self.window.model.data(
                    self._index(COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

        self._click_cell(COLUMN_NAME)

        self.assertNotIn("one", self.controller.selected_ids)
        self.assertFalse(
            bool(
                self.window.model.data(
                    self._index(COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

    def test_row_click_works_with_hidden_checkbox_column(self) -> None:
        self.window._on_setting_changed("show_checkboxes", False)
        self.assertTrue(self.window.table.isColumnHidden(COLUMN_CHECK))

        self._click_cell(COLUMN_NAME)

        self.assertIn("one", self.controller.selected_ids)
        self.assertTrue(
            bool(
                self.window.model.data(
                    self._index(COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

    def test_checkbox_click_selects_whole_row(self) -> None:
        self._click_cell(COLUMN_CHECK)

        self.assertIn("one", self.controller.selected_ids)
        self.assertTrue(
            bool(
                self.window.model.data(
                    self._index(COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

    def test_status_click_does_not_toggle_selection(self) -> None:
        favorite_app = AppInfo(
            id="starred",
            name="Starred",
            target=EXISTING_TARGET,
            favorite=True,
        )
        self._open([favorite_app])
        self._click("favorite", "starred")

        self.assertEqual(self.controller.selected_ids, set())
        self.assertEqual(
            self.controller.status_changes,
            [("starred", "favorite", False)],
        )

    def test_selected_row_is_painted_across_columns(self) -> None:
        self._click_cell(COLUMN_NAME)
        self.window.table.app_delegate.set_hover(-1, None)
        self.application.processEvents()

        image = self.window.table.viewport().grab().toImage()
        cell = self.window.table.visualRect(self._index(COLUMN_NAME))
        color = image.pixelColor(cell.right() - 4, cell.center().y())

        self.assertEqual(color.name(), theme.SELECTION_BG)

    def test_hover_is_painted_across_columns(self) -> None:
        self.window.table.app_delegate.set_hover(
            self._index(COLUMN_STATUS).row(), None
        )
        self.application.processEvents()

        image = self.window.table.viewport().grab().toImage()
        cell = self.window.table.visualRect(self._index(COLUMN_NAME))
        color = image.pixelColor(cell.right() - 4, cell.center().y())

        self.assertEqual(color.name(), theme.HOVER_ROW_BG)

    def test_status_icon_hover_tile_appears_when_action_changes_in_row(
        self,
    ) -> None:
        app = AppInfo(
            id="active",
            name="Active",
            target=EXISTING_TARGET,
            favorite=True,
        )
        self._open([app])
        self.application.processEvents()
        delegate = self.window.table.app_delegate
        index = self._index(COLUMN_STATUS, "active")
        hit = self._rect_in(COLUMN_STATUS, "favorite", "active")
        point = QPoint(hit.left(), hit.center().y())

        delegate.set_hover(index.row(), None)
        self.application.processEvents()
        before = (
            self.window.table.viewport()
            .grab()
            .toImage()
            .pixelColor(point)
            .name()
        )
        self.assertEqual(before, theme.HOVER_ROW_BG)

        delegate.set_hover(index.row(), "favorite")
        self.application.processEvents()
        after = (
            self.window.table.viewport()
            .grab()
            .toImage()
            .pixelColor(point)
            .name()
        )
        self.assertEqual(after, theme.ICON_HOVER_BG)

    def test_statuses_are_centered(self) -> None:
        app = AppInfo(
            id="active",
            name="Active",
            target=r"C:\Tools\active.exe",
            favorite=True,
            locked=True,
            run_as_admin=True,
        )
        self._open([app])
        self.application.processEvents()
        index = self._index(COLUMN_STATUS, "active")
        rects = self.window.table.app_delegate.action_rects(index)

        self.assertEqual(
            [action.key for action, _rect in rects],
            ["favorite", "locked", "run_as_admin"],
        )
        cell = self.window.table.visualRect(index)
        middle = (rects[0][1].left() + rects[-1][1].right()) / 2
        self.assertLessEqual(abs(middle - cell.center().x()), 2)

    def test_more_button_sits_at_name_right_edge(self) -> None:
        self.window.table.app_delegate.set_hover(-1, None)
        self.application.processEvents()
        index = self._index(COLUMN_NAME)

        rects = self.window.table.app_delegate.action_rects(index)
        cell = self.window.table.visualRect(index)
        more = rects[0][1]

        self.assertEqual(
            [action.key for action, _rect in rects], ["more"]
        )
        self.assertEqual(more.width(), MORE_BUTTON_WIDTH)
        self.assertEqual(more.right(), cell.right())
        self.assertGreater(more.left(), cell.center().x())

    def test_default_icon_columns_fit_their_icons(self) -> None:
        status_app = AppInfo(
            id="active",
            name="Active",
            target=EXISTING_TARGET,
            favorite=True,
            locked=True,
            run_as_admin=True,
        )
        self._open([status_app])
        self.application.processEvents()

        status_width = self.window.table.columnWidth(COLUMN_STATUS)
        expected_status = len(app_status_actions(status_app, False))

        self.assertGreaterEqual(
            status_width, icon_column_width(expected_status)
        )
        self.assertEqual(expected_status, 3)

        index = self._index(COLUMN_NAME, "active")
        more = self.window.table.app_delegate.more_rect(index)
        cell = self.window.table.visualRect(index)
        self.assertEqual(more.right(), cell.right())
        self.assertGreaterEqual(more.width(), MORE_BUTTON_WIDTH)

    def test_menu_rename_opens_inline_editor(self) -> None:
        self._menu_action("rename")

        editor = self.window.table.viewport().findChild(QLineEdit)
        self.assertIsNotNone(editor)
        assert editor is not None
        self.assertTrue(editor.isVisible())

        editor.setText("Из меню")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.application.processEvents()

        self.assertEqual(
            self.controller.renames, [("one", "Из меню")]
        )

    def test_active_pencil_resets_name_directly(self) -> None:
        app = AppInfo(
            id="custom",
            name="Своё",
            target=EXISTING_TARGET,
            custom_name="Своё",
            original_name="Исходное",
        )
        self._open([app])

        self._click("rename", "custom")

        self.assertEqual(self.controller.renames, [])
        self.assertEqual(self.controller.reset_names, ["custom"])
        editor = self.window.table.viewport().findChild(QLineEdit)
        self.assertTrue(editor is None or not editor.isVisible())
        delegate = self.window.table.app_delegate
        status_keys = [
            action.key
            for action, _rect in delegate.action_rects(
                self._index(COLUMN_STATUS, "custom")
            )
        ]
        current = next(
            item for item in self.window.model.apps if item.id == "custom"
        )
        menu_keys = [
            item.key for item in app_row_actions(current, False)
        ]
        self.assertNotIn("rename", status_keys)
        self.assertIn("rename", menu_keys)
        self.assertFalse(current.custom_name)
        self.assertEqual(current.name, "Исходное")

    def test_menu_reset_name_action_resets_custom_name(self) -> None:
        app = AppInfo(
            id="custom",
            name="Своё",
            target=EXISTING_TARGET,
            custom_name="Своё",
            original_name="Исходное",
        )
        self._open([app])

        self._menu_action("rename", "custom")

        self.assertEqual(self.controller.renames, [])
        self.assertEqual(self.controller.reset_names, ["custom"])
        current = next(
            item for item in self.window.model.apps if item.id == "custom"
        )
        self.assertEqual(current.name, "Исходное")
        self.assertFalse(current.custom_name)

    def test_size_hint_matches_icon_rows(self) -> None:
        option = QStyleOptionViewItem()
        delegate = self.window.table.app_delegate

        status_hint = delegate.sizeHint(
            option, self._index(COLUMN_STATUS)
        )
        name_hint = delegate.sizeHint(option, self._index(COLUMN_NAME))

        self.assertEqual(
            status_hint.width(), icon_column_width(0)
        )
        self.assertGreaterEqual(name_hint.width(), MORE_BUTTON_WIDTH)
        self.assertGreaterEqual(
            name_hint.width(),
            MORE_BUTTON_WIDTH + APP_ICON_SLOT,
        )
        self.assertGreaterEqual(
            delegate.sizeHint(option, self._index(COLUMN_CHECK)).width(),
            44,
        )

    def test_name_cell_draws_app_icon_from_cache(self) -> None:
        class SolidIconProvider:
            def icon(self, _info: object) -> QIcon:
                pixmap = QPixmap(32, 32)
                pixmap.fill(QColor("#0969da"))
                return QIcon(pixmap)

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "tool.exe"
            target.write_bytes(b"")
            app = AppInfo(id="icon-app", name="Icon App", target=str(target))
            self._open([app])
            delegate = self.window.table.app_delegate
            delegate.app_icons = AppIconCache(provider=SolidIconProvider())
            self.window.table.schedule_icon_prewarm()
            self.application.processEvents()
            self.window.table.viewport().update()
            self.application.processEvents()

            image = self.window.table.viewport().grab().toImage()
            cell = self.window.table.visualRect(
                self._index(COLUMN_NAME, "icon-app")
            )
            point = QPoint(
                cell.left() + NAME_CELL_PADDING + APP_ICON_SIZE // 2,
                cell.center().y(),
            )

            self.assertEqual(image.pixelColor(point).name(), "#0969da")
            self.assertEqual(len(delegate.app_icons), 1)
            self.assertIs(
                delegate.app_icons.pixmap(str(target)),
                delegate.app_icons.pixmap(str(target)),
            )

    def test_icon_prewarm_loads_visible_rows_in_small_portions(self) -> None:
        class CountingProvider:
            def __init__(self) -> None:
                self.calls = 0

            def icon(self, _info: object) -> QIcon:
                self.calls += 1
                pixmap = QPixmap(32, 32)
                pixmap.fill(QColor("#0969da"))
                return QIcon(pixmap)

        with tempfile.TemporaryDirectory() as folder:
            apps = []
            for index in range(5):
                target = Path(folder) / f"tool{index}.exe"
                target.write_bytes(b"")
                apps.append(
                    AppInfo(
                        id=f"prewarm-{index}",
                        name=f"Prewarm {index}",
                        target=str(target),
                    )
                )
            self._open(apps)
            table = self.window.table
            provider = CountingProvider()
            delegate = table.app_delegate
            delegate.app_icons = AppIconCache(provider=provider)
            table._icon_prewarm_timer.stop()

            table._prewarm_icons_step()
            self.assertGreaterEqual(provider.calls, 1)
            self.assertLessEqual(provider.calls, 3)
            self.assertLess(len(delegate.app_icons), 5)

            for _ in range(10):
                if len(delegate.app_icons) >= 5:
                    break
                table._prewarm_icons_step()
            self.assertEqual(len(delegate.app_icons), 5)
            self.assertEqual(provider.calls, 5)

    def test_uwp_target_draws_fallback_icon(self) -> None:
        app = AppInfo(
            id="uwp-app",
            name="Store App",
            target=r"shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            source="uwp",
        )
        self._open([app])
        delegate = self.window.table.app_delegate
        delegate.app_icons.clear()
        self.window.table.viewport().update()
        self.application.processEvents()

        self.window.table.viewport().grab()
        pixmap = delegate.app_icons.pixmap(app.target)

        self.assertFalse(pixmap.isNull())
        self.assertAlmostEqual(
            pixmap.width() / pixmap.devicePixelRatio(), APP_ICON_SIZE
        )
        self.assertEqual(len(delegate.app_icons), 1)

    def test_double_click_header_fits_status_icons(self) -> None:
        app = AppInfo(
            id="active",
            name="Active",
            target=EXISTING_TARGET,
            favorite=True,
            locked=True,
            run_as_admin=True,
        )
        self._open([app])
        table = self.window.table
        header = table.horizontalHeader()
        table.setColumnWidth(COLUMN_STATUS, 50)

        x = (
            header.sectionViewportPosition(COLUMN_STATUS)
            + header.sectionSize(COLUMN_STATUS)
            - 1
        )
        QTest.mouseDClick(
            header.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(x, header.height() // 2),
        )
        self.application.processEvents()

        self.assertGreaterEqual(
            table.columnWidth(COLUMN_STATUS),
            icon_column_width(len(app_status_actions(app, False))),
        )

    def test_columns_have_faint_separators(self) -> None:
        self.window.table.app_delegate.set_hover(-1, None)
        self.application.processEvents()

        image = self.window.table.viewport().grab().toImage()
        cell = self.window.table.visualRect(self._index(COLUMN_STATUS))
        color = image.pixelColor(cell.right(), cell.center().y())

        self.assertEqual(color.name(), GRID_LINE)

    def test_last_visible_column_has_body_separator_before_filler(self) -> None:
        self.window.resize(1400, 560)
        self.window.table.app_delegate.set_hover(-1, None)
        self.application.processEvents()

        for column in (COLUMN_NAME, COLUMN_PATH):
            if column == COLUMN_PATH:
                self.window._on_setting_changed("show_path", True)
                self.application.processEvents()
            with self.subTest(column=column):
                image = self.window.table.viewport().grab().toImage()
                cell = self.window.table.visualRect(self._index(column))
                color = image.pixelColor(
                    cell.right(), cell.center().y()
                )
                self.assertEqual(color.name(), GRID_LINE)

    def test_checkbox_is_centered_in_its_column(self) -> None:
        """Галочка строки стоит ровно по центру ячейки любой ширины."""

        self.window.table.app_delegate.set_hover(-1, None)
        for width in (60, 100, 140):
            with self.subTest(width=width):
                self.window.table.setColumnWidth(COLUMN_CHECK, width)
                self.application.processEvents()
                cell = self.window.table.visualRect(
                    self._index(COLUMN_CHECK)
                )
                image = self.window.table.viewport().grab().toImage()
                background = {theme.SURFACE, theme.HOVER_ROW_BG, GRID_LINE}
                xs: list[int] = []
                ys: list[int] = []
                for y in range(cell.top(), cell.bottom() + 1):
                    for x in range(cell.left(), cell.right() + 1):
                        if image.pixelColor(x, y).name() not in background:
                            xs.append(x)
                            ys.append(y)

                self.assertTrue(xs)
                self.assertLessEqual(
                    abs((min(xs) + max(xs)) / 2 - cell.center().x()), 1.5
                )
                self.assertLessEqual(
                    abs((max(xs) - min(xs) + 1) - CHECK_BOX_SIZE), 2
                )
                self.assertLessEqual(
                    abs((min(ys) + max(ys)) / 2 - cell.center().y()), 1.5
                )

    def _selected_rows(self) -> set[str]:
        model = self.window.model
        selected: set[str] = set()
        for row in range(model.rowCount()):
            app = model.app_at(row)
            if app is None:
                continue
            if bool(
                model.data(
                    model.index(row, COLUMN_NAME), SELECTED_ROLE
                )
            ):
                selected.add(app.id)
        return selected

    def test_multiselect_highlight_matches_selection(self) -> None:
        self._click_cell(COLUMN_NAME, "one")
        self._click_cell(COLUMN_NAME, "two")

        self.assertEqual(self.controller.selected_ids, {"one", "two"})
        self.assertEqual(self._selected_rows(), {"one", "two"})

        self._click_cell(COLUMN_NAME, "one")

        self.assertEqual(self.controller.selected_ids, {"two"})
        self.assertEqual(self._selected_rows(), {"two"})

    def test_selection_survives_many_quick_clicks(self) -> None:
        apps = [
            AppInfo(id=f"a{n}", name=f"App {n}", target=rf"C:\a{n}.exe")
            for n in range(12)
        ]
        self._open(apps)

        for n in range(8):
            self._click_cell(COLUMN_NAME, f"a{n}")
        self.assertEqual(
            self._selected_rows(), {f"a{n}" for n in range(8)}
        )

        for n in (1, 3, 5):
            self._click_cell(COLUMN_NAME, f"a{n}")
        self.assertEqual(
            self._selected_rows(), {"a0", "a2", "a4", "a6", "a7"}
        )

    def test_status_change_keeps_scroll_position(self) -> None:
        apps = [
            AppInfo(id=f"a{n}", name=f"App {n}", target=rf"C:\a{n}.exe")
            for n in range(80)
        ]
        self._open(apps)
        scroll = self.window.table.verticalScrollBar()
        self.window.table.scrollToBottom()
        self.application.processEvents()
        before = scroll.value()
        self.assertGreater(before, 0)

        self.window._set_app_status("a0", "favorite", True)
        self.application.processEvents()

        self.assertEqual(scroll.value(), before)

    def test_status_change_does_not_reset_selection(self) -> None:
        self._click_cell(COLUMN_NAME, "one")
        self._click_cell(COLUMN_NAME, "two")

        self.window._set_app_status("one", "run_as_admin", True)

        self.assertEqual(self.controller.selected_ids, {"one", "two"})
        self.assertEqual(self._selected_rows(), {"one", "two"})

    def test_app_action_event_updates_busy_and_log(self) -> None:
        self.controller.events.put(
            ControllerEvent(
                "app_action",
                {
                    "app_id": "one",
                    "action": "launch",
                    "busy": True,
                    "message": "",
                },
            )
        )
        self.window._poll_events()

        self.assertTrue(bool(self.window.model.data(self._index(COLUMN_STATUS), BUSY_ROLE)))

        self.controller.events.put(
            ControllerEvent(
                "app_action",
                {
                    "app_id": "one",
                    "action": "launch",
                    "busy": False,
                    "ok": True,
                    "message": "Запущено: Блокнот",
                },
            )
        )
        self.window._poll_events()

        self.assertFalse(bool(self.window.model.data(self._index(COLUMN_STATUS), BUSY_ROLE)))
        self.assertIn("Запущено: Блокнот", self.window.log_text.toPlainText())


class DragSelectionTest(QtTestCase):
    """Протяжка с зажатой ЛКМ: одно целевое состояние и автопрокрутка."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        apps = [
            AppInfo(
                id=f"app-{number}",
                name=f"Приложение {number:02d}",
                target=str(EXISTING_DIR / f"demo-{number}.exe"),
            )
            for number in range(40)
        ]
        self.controller = FakeController(apps)
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 640)
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()
        self.table = self.window.table
        self.model = self.window.model

    def tearDown(self) -> None:
        self.table._drag_scroll_timer.stop()
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def _point(self, row: int) -> QPoint:
        return self.table.visualRect(
            self.model.index(row, COLUMN_NAME)
        ).center()

    def _event(
        self,
        kind: QEvent.Type,
        point: QPoint,
        button: Qt.MouseButton,
        buttons: Qt.MouseButton,
    ) -> QMouseEvent:
        return QMouseEvent(
            kind,
            QPointF(point),
            QPointF(self.table.viewport().mapToGlobal(point)),
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )

    def _press(self, row: int = 0) -> None:
        self._press_at(self._point(row))

    def _press_at(self, point: QPoint) -> None:
        self.table.mousePressEvent(
            self._event(
                QEvent.Type.MouseButtonPress,
                point,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
            )
        )

    def _move(self, point: QPoint) -> None:
        self.table.mouseMoveEvent(
            self._event(
                QEvent.Type.MouseMove,
                point,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
            )
        )

    def _release(self) -> None:
        self.table.mouseReleaseEvent(
            self._event(
                QEvent.Type.MouseButtonRelease,
                self._point(0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
            )
        )

    def _ids(self, *rows: int) -> set[str]:
        return {self.model.apps[row].id for row in rows}

    def test_drag_only_selects_passed_rows_and_keeps_them(self) -> None:
        self.controller.select_all(self._ids(1, 2))
        self._press(0)
        self.assertEqual(
            self.controller.selected_ids, self._ids(0, 1, 2)
        )

        self._move(self._point(2))
        self.assertEqual(
            self.controller.selected_ids, self._ids(0, 1, 2)
        )
        self.assertTrue(self.table.drag_active)

    def test_drag_does_not_unselect_existing_when_started_unchecked(self) -> None:
        self.controller.select_all(self._ids(0, 1, 2))

        self._press(4)
        self._move(self._point(6))

        self.assertEqual(
            self.controller.selected_ids, self._ids(0, 1, 2, 4, 5, 6)
        )

        self._move(self._point(0))

        self.assertEqual(
            self.controller.selected_ids, self._ids(0, 1, 2, 3, 4, 5, 6)
        )

    def test_drag_started_on_checked_only_unchecks(self) -> None:
        self.controller.select_all(self._ids(0, 1, 2, 3))
        self.controller.select_all(self._ids(10))

        self._press(2)
        self.assertEqual(
            self.controller.selected_ids, self._ids(0, 1, 3, 10)
        )

        self._move(self._point(3))
        self.assertEqual(self.controller.selected_ids, self._ids(0, 1, 10))

        self._move(self._point(0))
        self.assertEqual(self.controller.selected_ids, self._ids(10))

    def test_fast_jump_selects_intermediate_rows(self) -> None:
        self._press(0)
        self._move(self._point(4))

        self.assertEqual(
            self.controller.selected_ids, self._ids(0, 1, 2, 3, 4)
        )

    def test_drag_skips_busy_rows(self) -> None:
        self.model.set_app_busy(self.model.apps[2].id, True)

        self._press(0)
        self._move(self._point(3))

        self.assertEqual(self.controller.selected_ids, self._ids(0, 1, 3))

    def test_drag_saves_once_on_release(self) -> None:
        self._press(0)
        saved_after_press = self.controller.saved
        self._move(self._point(1))
        self._move(self._point(2))
        self._move(self._point(3))

        self.assertEqual(self.controller.saved, saved_after_press)

        self._release()

        self.assertEqual(self.controller.saved, saved_after_press + 1)
        self.assertFalse(self.table.drag_active)

    def test_drag_keeps_order_and_marks_check_sort_stale(self) -> None:
        self.window._set_sort({"key": "check", "descending": False})
        before = [app.id for app in self.model.apps]

        self._press(2)
        self._move(self._point(3))

        self.assertEqual([app.id for app in self.model.apps], before)

        self._release()

        self.assertEqual([app.id for app in self.model.apps], before)
        self.assertEqual(len(self.controller.selected_ids), 2)
        self.assertTrue(self.window._sort_stale)

        self.window._on_header_clicked(COLUMN_CHECK)
        self.window._flush_pending_sort()
        after = [app.id for app in self.model.apps]
        self.assertEqual(set(after[:2]), self.controller.selected_ids)
        self.assertEqual(
            self.window._sort, {"key": "check", "descending": True}
        )

    def test_pixel_scroll_mode(self) -> None:
        self.assertEqual(
            self.table.verticalScrollMode().name, "ScrollPerPixel"
        )

    def test_auto_scroll_amount_depends_on_edge_distance(self) -> None:
        height = self.table.viewport().height()
        self.assertEqual(self.table._auto_scroll_amount(height // 2), 0)
        self.assertLess(self.table._auto_scroll_amount(1), 0)
        bottom = height - 2
        self.assertGreater(self.table._auto_scroll_amount(bottom), 0)
        self.assertGreaterEqual(
            self.table._auto_scroll_amount(height + 20),
            self.table._auto_scroll_amount(bottom),
        )

    def test_click_in_edge_area_does_not_scroll(self) -> None:
        bar = self.table.verticalScrollBar()
        bar.setValue(0)
        viewport = self.table.viewport()
        edge = QPoint(self._point(0).x(), viewport.height() - 6)

        self._press_at(edge)
        self.assertFalse(self.table._drag_scroll_timer.isActive())

        QTest.qWait(80)

        self.assertEqual(bar.value(), 0)

        self._release()

        self.assertEqual(bar.value(), 0)
        self.assertFalse(self.table._drag_scroll_timer.isActive())

    def test_auto_scroll_starts_after_movement_threshold(self) -> None:
        bar = self.table.verticalScrollBar()
        bar.setValue(0)
        viewport = self.table.viewport()
        edge = QPoint(self._point(0).x(), viewport.height() - 6)

        self._press_at(edge)
        self._move(edge + QPoint(0, 2))
        self.assertFalse(self.table._drag_scroll_timer.isActive())
        self._move(edge + QPoint(0, 8))
        self.assertTrue(self.table._drag_scroll_timer.isActive())
        self._release()
        self.assertFalse(self.table._drag_scroll_timer.isActive())

    def test_auto_scroll_moves_table_and_selects_rows(self) -> None:
        bar = self.table.verticalScrollBar()
        bar.setValue(0)
        self._press(0)
        viewport = self.table.viewport()
        bottom = QPoint(viewport.width() // 2, viewport.height() - 2)

        self._move(bottom)
        last_row = self.table._drag_last_row
        self.assertTrue(self.table._drag_scroll_timer.isActive())

        for _ in range(5):
            self.table._auto_scroll_step()

        self.assertGreater(bar.value(), 0)
        self.assertGreater(self.table._drag_last_row, last_row)
        row = self.table._row_at_y(bottom.y())
        self.assertIsNotNone(row)
        self.assertIn(
            self.model.apps[row].id, self.controller.selected_ids
        )

        self._release()

        self.assertFalse(self.table._drag_scroll_timer.isActive())
        self.assertFalse(self.table.drag_active)


class RefreshAgeTextTest(QtTestCase):
    NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)

    def test_unknown_time(self) -> None:
        self.assertEqual(refresh_age_text(None, self.NOW), "ещё не обновлялось")

    def test_just_now(self) -> None:
        for seconds in (0, 59):
            with self.subTest(seconds=seconds):
                self.assertEqual(
                    refresh_age_text(
                        self.NOW - timedelta(seconds=seconds), self.NOW
                    ),
                    "обновлено только что",
                )

    def test_minutes_use_russian_plural(self) -> None:
        cases = {
            1: "обновлено 1 минуту назад",
            2: "обновлено 2 минуты назад",
            5: "обновлено 5 минут назад",
            11: "обновлено 11 минут назад",
            21: "обновлено 21 минуту назад",
        }
        for minutes, expected in cases.items():
            with self.subTest(minutes=minutes):
                self.assertEqual(
                    refresh_age_text(
                        self.NOW - timedelta(minutes=minutes), self.NOW
                    ),
                    expected,
                )

    def test_hours_and_days(self) -> None:
        self.assertEqual(
            refresh_age_text(self.NOW - timedelta(hours=2), self.NOW),
            "обновлено 2 часа назад",
        )
        self.assertEqual(
            refresh_age_text(self.NOW - timedelta(hours=5), self.NOW),
            "обновлено 5 часов назад",
        )
        self.assertEqual(
            refresh_age_text(self.NOW - timedelta(days=3), self.NOW),
            "обновлено 3 дня назад",
        )

    def test_tooltip_shows_exact_time(self) -> None:
        moment = datetime(2026, 12, 9, 9, 5, 7, tzinfo=timezone.utc)
        tooltip = refresh_tooltip(moment)
        self.assertIn("Точное время:", tooltip)
        self.assertRegex(tooltip, r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}")
        self.assertEqual(
            refresh_tooltip(None), "Время обновления неизвестно"
        )


RUNNING = [
    RunningApplication(
        name="Блокнот",
        exe=r"C:\Windows\notepad.exe",
        pid=101,
        app_name="notepad.exe",
    ),
    RunningApplication(
        name="Chrome",
        exe=r"C:\Program Files\Chrome\chrome.exe",
        pid=202,
        app_name="chrome.exe",
        window_title="Новая вкладка",
    ),
]


class RunningAppsDialogTest(QtTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def make_dialog(
        self,
        listed: set[str] | None = None,
        added: list[RunningApplication] | None = None,
        running: list[RunningApplication] | None = None,
        on_add: Any = None,
    ) -> RunningAppsDialog:
        items = RUNNING if running is None else running
        listed_state = {
            os.path.normcase(os.path.normpath(path))
            for path in (listed or set())
        }
        added_items = added if added is not None else []
        fail = {"value": False}

        def load() -> list[RunningApplication]:
            if fail["value"]:
                raise RuntimeError("boom")
            return list(items)

        def add(applications: list[RunningApplication]) -> list[str]:
            if on_add is not None:
                return on_add(applications)
            added_items.extend(applications)
            return []

        dialog = RunningAppsDialog(
            None,
            load,
            lambda path, _args: os.path.normcase(os.path.normpath(path))
            in listed_state,
            add,
        )
        dialog.listed_state = listed_state  # type: ignore[attr-defined]
        dialog.added_items = added_items  # type: ignore[attr-defined]
        dialog.fail_load = fail  # type: ignore[attr-defined]
        return dialog

    def show_dialog(self, dialog: RunningAppsDialog) -> None:
        dialog.resize(900, 520)
        dialog.show()
        self.application.processEvents()

    def row_of(self, dialog: RunningAppsDialog, name: str) -> int:
        for row in range(dialog.model.rowCount()):
            app = dialog.model.item_at(row)
            if app is not None and app.name == name:
                return row
        self.fail(f"Нет строки {name!r}")

    def click_row(
        self,
        dialog: RunningAppsDialog,
        name: str,
        column: int = RUNNING_TABLE_NAME,
    ) -> None:
        row = self.row_of(dialog, name)
        rect = dialog.table.visualRect(dialog.model.index(row, column))
        QTest.mouseClick(
            dialog.table.viewport(),
            Qt.MouseButton.LeftButton,
            pos=rect.center(),
        )
        self.application.processEvents()

    def test_table_is_standardized_model_view(self) -> None:
        dialog = self.make_dialog()
        try:
            self.assertIsInstance(dialog.model, RunningAppsModel)
            self.assertIsInstance(dialog.table, RunningAppsTable)
            self.assertIsInstance(
                dialog.table.app_delegate, RunningAppsDelegate
            )
            self.assertEqual(dialog.table.objectName(), "runningAppsTable")
            self.assertEqual(
                [
                    dialog.model.headerData(
                        column, Qt.Orientation.Horizontal
                    )
                    for column in range(dialog.model.columnCount())
                ],
                [""] + list(RUNNING_TABLE_HEADERS[1:]),
            )
            self.assertIsInstance(
                dialog.table.horizontalHeader(), CenteredCheckHeader
            )
            self.assertEqual(
                dialog.table.columnWidth(RUNNING_TABLE_CHECK),
                CHECK_COLUMN_WIDTH,
            )
            self.assertEqual(
                dialog.table.verticalScrollMode().name, "ScrollPerPixel"
            )
            self.assertEqual(
                dialog.table.horizontalScrollMode().name, "ScrollPerPixel"
            )
            self.assertEqual(
                dialog.table.verticalHeader().defaultSectionSize(), 28
            )
            header = dialog.table.horizontalHeader()
            for column in range(RUNNING_TABLE_FILLER):
                self.assertEqual(
                    header.sectionResizeMode(column),
                    QHeaderView.ResizeMode.Interactive,
                    column,
                )
            self.assertEqual(
                header.sectionResizeMode(RUNNING_TABLE_FILLER),
                QHeaderView.ResizeMode.Stretch,
            )
            self.assertEqual(
                dialog.model.headerData(
                    RUNNING_TABLE_FILLER, Qt.Orientation.Horizontal
                ),
                "",
            )
            self.assertIsNone(
                dialog.model.data(dialog.model.index(0, RUNNING_TABLE_FILLER))
            )
            self.assertFalse(dialog.add_button.isEnabled())
            self.assertFalse(dialog.clear_selection_button.isEnabled())
            self.assertEqual(dialog.count_label.text(), "Выбрано: 0")
            self.assertFalse(hasattr(dialog, "_on_double_click"))
        finally:
            dialog.deleteLater()

    def test_last_real_column_has_body_separator_before_filler(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            scrollbar = dialog.table.horizontalScrollBar()
            scrollbar.setValue(scrollbar.maximum())
            self.application.processEvents()
            row = self.row_of(dialog, "Chrome")
            cell = dialog.table.visualRect(
                dialog.model.index(row, RUNNING_TABLE_WINDOW)
            )
            self.assertFalse(cell.isEmpty())
            self.assertLessEqual(
                cell.right(), dialog.table.viewport().width()
            )
            image = dialog.table.viewport().grab().toImage()
            color = image.pixelColor(cell.right(), cell.center().y())
            self.assertEqual(color.name(), GRID_LINE)
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_reload_marks_listed_rows_and_counts(self) -> None:
        dialog = self.make_dialog(listed={RUNNING[0].exe})
        try:
            self.assertEqual(dialog.model.rowCount(), 2)
            listed_row = self.row_of(dialog, "Блокнот")
            chrome_row = self.row_of(dialog, "Chrome")
            self.assertTrue(dialog.model.is_row_excluded(listed_row))
            self.assertFalse(dialog.model.is_row_excluded(chrome_row))
            self.assertFalse(
                bool(
                    dialog.model.flags(
                        dialog.model.index(listed_row, RUNNING_TABLE_CHECK)
                    )
                    & Qt.ItemFlag.ItemIsUserCheckable
                )
            )
            self.assertFalse(hasattr(dialog, "listed_label"))
            self.assertEqual(
                dialog.model.data(
                    dialog.model.index(listed_row, RUNNING_TABLE_CHECK),
                    Qt.ItemDataRole.ToolTipRole,
                ),
                "Уже в списке",
            )
            self.assertEqual(
                dialog.model.data(
                    dialog.model.index(chrome_row, RUNNING_TABLE_WINDOW)
                ),
                "Новая вкладка",
            )
            self.assertEqual(
                dialog.model.data(
                    dialog.model.index(chrome_row, RUNNING_TABLE_PATH)
                ),
                RUNNING[1].exe,
            )
        finally:
            dialog.deleteLater()

    def test_click_row_toggles_check_and_buttons(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            self.click_row(dialog, "Chrome")
            self.assertEqual(
                [app.name for app in dialog.selected_items()], ["Chrome"]
            )
            self.assertEqual(dialog.count_label.text(), "Выбрано: 1")
            self.assertTrue(dialog.add_button.isEnabled())
            self.assertTrue(dialog.clear_selection_button.isEnabled())

            self.click_row(dialog, "Chrome", RUNNING_TABLE_CHECK)
            self.assertEqual(dialog.selected_items(), [])
            self.assertEqual(dialog.count_label.text(), "Выбрано: 0")
            self.assertFalse(dialog.add_button.isEnabled())
            self.assertFalse(dialog.clear_selection_button.isEnabled())
        finally:
            dialog.deleteLater()

    def test_excluded_row_cannot_be_checked(self) -> None:
        dialog = self.make_dialog(listed={RUNNING[0].exe})
        try:
            self.show_dialog(dialog)
            self.click_row(dialog, "Блокнот")
            self.click_row(dialog, "Блокнот", RUNNING_TABLE_CHECK)
            self.assertEqual(dialog.selected_items(), [])
            self.assertFalse(dialog.add_button.isEnabled())
            self.assertEqual(dialog.count_label.text(), "Выбрано: 0")
        finally:
            dialog.deleteLater()

    def test_drag_selects_range_and_scroll_modes(self) -> None:
        running = [
            RunningApplication(
                name=f"Приложение {number:02d}",
                exe=rf"C:\Fake\app-{number:02d}.exe",
                pid=1000 + number,
                app_name=f"app-{number:02d}.exe",
            )
            for number in range(30)
        ]
        dialog = self.make_dialog(running=running)
        try:
            self.show_dialog(dialog)
            table = dialog.table
            model = dialog.model
            self.assertEqual(
                table.horizontalScrollMode().name, "ScrollPerPixel"
            )
            self.assertEqual(
                table.verticalScrollMode().name, "ScrollPerPixel"
            )
            height = table.viewport().height()
            self.assertLess(table._auto_scroll_amount(1), 0)
            self.assertGreater(table._auto_scroll_amount(height - 2), 0)

            def point(row: int) -> QPoint:
                return table.visualRect(
                    model.index(row, RUNNING_TABLE_NAME)
                ).center()

            def event(
                kind: QEvent.Type,
                pos: QPoint,
                button: Qt.MouseButton,
                buttons: Qt.MouseButton,
            ) -> QMouseEvent:
                return QMouseEvent(
                    kind,
                    QPointF(pos),
                    QPointF(table.viewport().mapToGlobal(pos)),
                    button,
                    buttons,
                    Qt.KeyboardModifier.NoModifier,
                )

            table.mousePressEvent(
                event(
                    QEvent.Type.MouseButtonPress,
                    point(0),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.assertTrue(table.drag_active)
            table.mouseMoveEvent(
                event(
                    QEvent.Type.MouseMove,
                    point(3),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.application.processEvents()
            self.assertEqual(len(dialog.selected_items()), 4)
            self.assertEqual(dialog.count_label.text(), "Выбрано: 4")
            table.mouseReleaseEvent(
                event(
                    QEvent.Type.MouseButtonRelease,
                    point(3),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.application.processEvents()
            self.assertFalse(table.drag_active)
        finally:
            dialog.deleteLater()

    def test_default_name_sort_and_header_click_toggles(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            model = dialog.model
            header = dialog.table.horizontalHeader()
            self.assertEqual(model.sort_key, "name")
            self.assertTrue(model.sort_descending)
            self.assertEqual(
                [model.item_at(row).name for row in range(2)],
                ["Chrome", "Блокнот"],
            )
            self.assertEqual(
                header.sortIndicatorSection(), RUNNING_TABLE_NAME
            )

            dialog.table._on_header_clicked(RUNNING_TABLE_PATH)
            self.assertEqual(model.sort_key, "path")
            self.assertTrue(model.sort_descending)
            self.assertEqual(
                header.sortIndicatorSection(), RUNNING_TABLE_PATH
            )
            dialog.table._on_header_clicked(RUNNING_TABLE_PATH)
            self.assertFalse(model.sort_descending)
            # Направление меняется, а не сбрасывается к «Приложению».
            self.assertEqual(model.sort_key, "path")
            dialog.table._on_header_clicked(RUNNING_TABLE_NAME)
            self.assertEqual(model.sort_key, "name")
            self.assertTrue(model.sort_descending)
            self.assertEqual(
                header.sortIndicatorSection(), RUNNING_TABLE_NAME
            )
            self.assertEqual(model.item_at(0).name, "Chrome")
        finally:
            dialog.deleteLater()

    def test_search_filters_rows_and_empty_text(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            dialog.search_edit.setText("chrome")
            self.application.processEvents()
            self.assertEqual(dialog.model.rowCount(), 1)
            self.assertEqual(dialog.model.item_at(0).name, "Chrome")

            dialog.search_edit.setText("новая вкладка")
            self.application.processEvents()
            self.assertEqual(dialog.model.rowCount(), 1)

            dialog.search_edit.setText("нет такого")
            self.application.processEvents()
            self.assertEqual(dialog.model.rowCount(), 0)
            self.assertFalse(dialog.table.empty_label.isHidden())
            self.assertIn(
                "Ничего не найдено", dialog.table.empty_label.text()
            )

            dialog.search_edit.clear()
            self.application.processEvents()
            self.assertEqual(dialog.model.rowCount(), 2)
            self.assertTrue(dialog.table.empty_label.isHidden())
        finally:
            dialog.deleteLater()

    def test_reload_picks_up_new_apps_and_preserves_checks(self) -> None:
        running = [RUNNING[1]]
        dialog = self.make_dialog(running=running)
        try:
            self.show_dialog(dialog)
            self.assertEqual(dialog.model.rowCount(), 1)
            self.click_row(dialog, "Chrome")
            running.append(RUNNING[0])
            self.assertTrue(dialog.reload())
            self.application.processEvents()
            self.assertEqual(dialog.model.rowCount(), 2)
            self.assertEqual(
                [app.name for app in dialog.selected_items()], ["Chrome"]
            )
            self.assertEqual(dialog.count_label.text(), "Выбрано: 1")

            dialog.listed_state.add(  # type: ignore[attr-defined]
                os.path.normcase(os.path.normpath(RUNNING[1].exe))
            )
            self.assertTrue(dialog.reload())
            self.application.processEvents()
            chrome_row = self.row_of(dialog, "Chrome")
            self.assertTrue(dialog.model.is_row_excluded(chrome_row))
            self.assertEqual(dialog.selected_items(), [])
            self.assertFalse(dialog.add_button.isEnabled())
            self.assertEqual(dialog.count_label.text(), "Выбрано: 0")
        finally:
            dialog.deleteLater()

    def test_reload_failure_keeps_rows_and_warns(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            dialog.fail_load["value"] = True  # type: ignore[attr-defined]
            self.assertFalse(dialog.reload())
            self.assertFalse(dialog.info_bar.isHidden())
            self.assertEqual(dialog.info_bar.severity, "error")
            self.assertIn("boom", dialog.info_bar.label.text())
            self.assertEqual(dialog.model.rowCount(), 2)
        finally:
            dialog.deleteLater()

    def test_add_selected_accepts_dialog(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            self.click_row(dialog, "Chrome")
            dialog._add_selected()
            self.assertEqual(
                [app.name for app in dialog.added_items], ["Chrome"]
            )
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_add_button_disabled_without_selection(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            self.assertFalse(dialog.add_button.isEnabled())
            dialog._add_selected()
            self.assertTrue(dialog.info_bar.isHidden())
            self.assertEqual(dialog.added_items, [])
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_all_listed_cannot_be_selected(self) -> None:
        dialog = self.make_dialog(
            listed={RUNNING[0].exe, RUNNING[1].exe}
        )
        try:
            self.show_dialog(dialog)
            for row in range(dialog.model.rowCount()):
                self.assertTrue(dialog.model.is_row_excluded(row))
            self.click_row(dialog, "Chrome")
            self.assertEqual(dialog.selected_items(), [])
            self.assertFalse(dialog.add_button.isEnabled())
            self.assertEqual(dialog.count_label.text(), "Выбрано: 0")
            self.assertFalse(hasattr(dialog, "listed_label"))
        finally:
            dialog.deleteLater()

    def test_double_click_does_not_add(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            row = self.row_of(dialog, "Chrome")
            pos = dialog.table.visualRect(
                dialog.model.index(row, RUNNING_TABLE_NAME)
            ).center()
            QTest.mouseDClick(
                dialog.table.viewport(),
                Qt.MouseButton.LeftButton,
                pos=pos,
            )
            self.application.processEvents()
            self.assertEqual(dialog.added_items, [])
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_submit_keeps_dialog_open_on_errors(self) -> None:
        dialog = self.make_dialog(
            on_add=lambda _apps: ["Chrome: уже есть в списке."]
        )
        try:
            self.show_dialog(dialog)
            self.click_row(dialog, "Chrome")
            dialog._add_selected()
            self.assertFalse(dialog.info_bar.isHidden())
            self.assertEqual(dialog.info_bar.severity, "warning")
            self.assertIn("Chrome", dialog.info_bar.label.text())
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_clear_selection_button(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            self.click_row(dialog, "Chrome")
            self.assertTrue(dialog.clear_selection_button.isEnabled())
            dialog.clear_selection_button.click()
            self.application.processEvents()
            self.assertEqual(dialog.selected_items(), [])
            self.assertEqual(dialog.count_label.text(), "Выбрано: 0")
            self.assertFalse(dialog.add_button.isEnabled())
            self.assertFalse(dialog.clear_selection_button.isEnabled())
        finally:
            dialog.deleteLater()

    def test_f5_shortcut_reloads(self) -> None:
        dialog = self.make_dialog()
        try:
            self.assertEqual(dialog.reload_shortcut.key(), QKeySequence("F5"))
            self.assertTrue(dialog.reload_shortcut.isEnabled())
        finally:
            dialog.deleteLater()

    def test_escape_clears_search_before_closing(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            dialog.search_edit.setText("Chrome")
            QTest.keyClick(dialog.search_edit, Qt.Key.Key_Escape)
            self.application.processEvents()
            self.assertEqual(dialog.search_edit.text(), "")
            self.assertTrue(dialog.isVisible())

            QTest.keyClick(dialog.search_edit, Qt.Key.Key_Escape)
            self.application.processEvents()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
            self.assertFalse(dialog.isVisible())
        finally:
            dialog.deleteLater()

    def test_enter_in_table_adds_via_default_button(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            self.click_row(dialog, "Chrome")
            dialog.table.setFocus()
            QTest.keyClick(dialog.table, Qt.Key.Key_Return)
            self.application.processEvents()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(
                [app.name for app in dialog.added_items], ["Chrome"]
            )
        finally:
            dialog.deleteLater()

    def test_refresh_button_has_icon_on_left(self) -> None:
        dialog = self.make_dialog()
        try:
            self.show_dialog(dialog)
            button = dialog.refresh_button
            self.assertEqual(button.text(), "Обновить список")
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.iconSize(), QSize(16, 16))
            self.assertIs(button.parent(), dialog)
            self.assertLess(
                button.mapTo(dialog, QPoint(0, 0)).x(),
                dialog.add_button.mapTo(dialog, QPoint(0, 0)).x(),
            )
        finally:
            dialog.deleteLater()


class ProfileCapsuleTest(QtTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(APPS)
        self.window = App(self.controller)  # type: ignore[arg-type]

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def test_empty_state_shows_create_button(self) -> None:
        button = self.window.create_profile_button
        self.assertIsNotNone(button)
        assert button is not None
        self.assertEqual(button.text(), "Создать профиль")
        self.assertEqual(button.objectName(), "profileCreateChip")
        self.assertEqual(button.height(), PROFILE_CHIP_HEIGHT)
        self.assertEqual(PROFILE_CHIP_HEIGHT, COMMAND_BUTTON_HEIGHT)
        self.assertEqual(self.window.profile_buttons, {})
        self.assertIsNone(self.window.profile_add_button)
        self.assertEqual(
            self.window.profiles_plaque.height(), COMMAND_PLAQUE_HEIGHT
        )

    def test_filled_state_shows_profile_chips_and_add_button(self) -> None:
        self.controller.profiles = [
            Profile(
                "p1", "Работа", ("one",), "all_others", 0, color="#c42b1c"
            ),
            Profile(
                "p2", "Учёба", ("two",), "selected", 1, color="#0f7b0f"
            ),
        ]

        self.window._sync_profiles()

        self.assertIsNone(self.window.create_profile_button)
        self.assertEqual(
            list(self.window.profile_buttons), ["p1", "p2"]
        )
        chip = self.window.profile_buttons["p1"]
        self.assertIsInstance(chip, ProfileChipWidget)
        self.assertEqual(chip.caption_label.text(), "Работа")
        self.assertEqual(chip.height(), PROFILE_CHIP_HEIGHT)
        self.assertEqual(
            chip.contextMenuPolicy(),
            Qt.ContextMenuPolicy.CustomContextMenu,
        )
        self.assertIn("c42b1c", chip.dot.styleSheet())
        self.assertIn(
            "0f7b0f",
            self.window.profile_buttons["p2"].dot.styleSheet(),
        )
        add_button = self.window.profile_add_button
        self.assertIsNotNone(add_button)
        assert add_button is not None
        self.assertEqual(add_button.toolTip(), "Создать профиль")
        self.assertEqual(add_button.objectName(), "profileAddButton")
        self.assertEqual(add_button.width(), PROFILE_CHIP_HEIGHT)
        self.assertEqual(add_button.height(), PROFILE_CHIP_HEIGHT)
        chips = self.window.profiles_plaque.findChildren(ProfileChipWidget)
        self.assertEqual(len(chips), 2)

    def test_profiles_event_rebuilds_capsule(self) -> None:
        self.controller.profiles = [Profile("p1", "Работа", ("one",))]
        self.window._handle_event(ControllerEvent("profiles", None))
        self.assertEqual(list(self.window.profile_buttons), ["p1"])

        self.controller.profiles = []
        self.window._handle_event(ControllerEvent("profiles", None))
        self.assertIsNotNone(self.window.create_profile_button)
        self.assertEqual(self.window.profile_buttons, {})

    def test_clicking_profile_chip_runs_profile(self) -> None:
        self.controller.profiles = [Profile("p1", "Работа", ("one",))]
        self.window._sync_profiles()

        with patch.object(self.window, "_open_profile_editor") as opener:
            self.window.profile_buttons["p1"].click()
        opener.assert_not_called()
        self.assertEqual(self.controller.profile_runs, ["p1"])
        self.assertEqual(self.controller.selected_ids, set())

    def test_clicking_profile_chip_while_busy_does_nothing(self) -> None:
        self.controller.profiles = [Profile("p1", "Работа", ("one",))]
        self.window._sync_profiles()
        self.controller.busy = True

        self.window.profile_buttons["p1"].click()

        self.assertEqual(self.controller.profile_runs, [])

    def test_clicking_empty_none_profile_logs_and_does_not_run(self) -> None:
        self.controller.profiles = [Profile("p1", "Пустой", (), "none")]
        self.window._sync_profiles()

        with patch.object(self.window, "_log") as log:
            self.window.profile_buttons["p1"].click()

        self.assertEqual(self.controller.profile_runs, [])
        self.assertTrue(
            any("нечего запускать" in str(call.args[0]) for call in log.call_args_list)
        )

    def test_clicking_empty_all_others_profile_runs(self) -> None:
        self.controller.profiles = [Profile("p1", "Пустой", (), "all_others")]
        self.window._sync_profiles()

        self.window.profile_buttons["p1"].click()

        self.assertEqual(self.controller.profile_runs, ["p1"])

    def test_profile_missing_apps_logged_before_run(self) -> None:
        self.controller.profiles = [Profile("p1", "Работа", ("one",))]
        self.controller.profile_plan = PlanOverview(missing=["gone"])
        self.window._sync_profiles()

        with patch.object(self.window, "_log") as log:
            self.window.profile_buttons["p1"].click()

        self.assertEqual(self.controller.profile_runs, ["p1"])
        self.assertTrue(
            any("нет в списке" in str(call.args[0]) for call in log.call_args_list)
        )

    def test_create_button_opens_empty_editor(self) -> None:
        with patch.object(self.window, "_open_profile_editor") as opener:
            assert self.window.create_profile_button is not None
            self.window.create_profile_button.click()
        opener.assert_called_once_with(None)

    def test_editor_callbacks_update_capsule(self) -> None:
        created = self.window._save_profile_from_editor(
            None,
            "Работа",
            ["one"],
            ["two"],
            "selected",
            "#8a5cf6",
        )
        assert created is not None
        self.assertEqual(list(self.window.profile_buttons), [created.id])
        self.assertEqual(created.app_ids, ("one",))
        self.assertEqual(created.close_app_ids, ("two",))
        self.assertEqual(created.close_mode, "selected")
        self.assertEqual(created.color, "#8a5cf6")
        self.assertIn(
            "8a5cf6",
            self.window.profile_buttons[created.id].dot.styleSheet(),
        )

        updated = self.window._save_profile_from_editor(
            created.id,
            "Дела",
            ["two"],
            ["one"],
            "all_except",
            "#0f7b8a",
        )
        assert updated is not None
        self.assertEqual(list(self.window.profile_buttons), [created.id])
        self.assertEqual(updated.app_ids, ("two",))
        self.assertEqual(updated.close_mode, "all_except")
        self.assertEqual(updated.close_app_ids, ("one",))
        self.assertEqual(updated.color, "#0f7b8a")
        self.assertEqual(
            self.window.profile_buttons[updated.id].caption_label.text(),
            "Дела",
        )

    def test_profile_editor_receives_live_preview_callback(self) -> None:
        captured: list[dict[str, Any]] = []

        class Editor:
            def __init__(self, apps: Any, **kwargs: Any) -> None:
                captured.append({"apps": apps, **kwargs})

            def resize(self, width: int, height: int) -> None:
                pass

            def normalGeometry(self) -> QRect:
                return QRect(0, 0, 620, 480)

            def width(self) -> int:
                return 620

            def height(self) -> int:
                return 480

            def exec(self) -> int:
                return 0

        with patch("gui_qt.ProfileEditorDialog", Editor):
            self.window._open_profile_editor(None)

        self.assertEqual(len(captured), 1)
        preview = captured[0]["preview"]
        self.controller.profile_plan = PlanOverview(
            to_launch=[APPS[0]], to_close=[APPS[1]], missing=["gone"]
        )
        plan = preview(["one"], ["two"], "all_except")
        self.assertIs(plan, self.controller.profile_plan)

    def test_context_menu_has_rename_duplicate_delete(self) -> None:
        profile = Profile("p1", "Работа", ("one",))
        menu = self.window._build_profile_menu(profile)
        try:
            actions = {
                action.data(): action
                for action in menu.actions()
                if action.data() is not None
            }
            self.assertEqual(
                set(actions), {"edit", "duplicate", "delete"}
            )
            self.assertEqual(actions["edit"].text(), "Редактировать")
            self.assertEqual(actions["duplicate"].text(), "Дублировать")
            self.assertEqual(actions["delete"].text(), "Удалить")

            order = [
                "separator"
                if action.isSeparator()
                else "header"
                if action.data() is None
                else str(action.data())
                for action in menu.actions()
            ]
            self.assertEqual(
                order,
                [
                    "header",
                    "separator",
                    "edit",
                    "duplicate",
                    "separator",
                    "delete",
                ],
            )
            header = menu.actions()[0]
            self.assertFalse(header.isSeparator())
            label = header.defaultWidget()
            self.assertEqual(label.objectName(), "menuHeader")
            self.assertEqual(label.text(), "Работа")
        finally:
            menu.deleteLater()

    def test_right_click_on_chip_requests_profile_menu(self) -> None:
        self.controller.profiles = [Profile("p1", "Работа", ("one",))]
        self.window._sync_profiles()
        chip = self.window.profile_buttons["p1"]
        with patch.object(
            self.window, "_on_profile_context_menu"
        ) as handler:
            chip.customContextMenuRequested.emit(QPoint(4, 4))
        handler.assert_called_once()
        self.assertEqual(handler.call_args.args[0], "p1")
        self.assertIsInstance(handler.call_args.args[1], QPoint)

    def test_profile_duplicate_and_delete(self) -> None:
        self.controller.profiles = [
            Profile(
                "p1",
                "Работа",
                ("one",),
                "selected",
                0,
                close_app_ids=("two",),
                color="#c19c00",
            )
        ]
        self.window._sync_profiles()

        copy = self.window._on_profile_duplicate("p1")
        assert copy is not None
        self.assertEqual(copy.name, "Работа (копия)")
        self.assertEqual(copy.app_ids, ("one",))
        self.assertEqual(copy.close_app_ids, ("two",))
        self.assertEqual(copy.color, "#c19c00")
        self.assertEqual(
            list(self.window.profile_buttons), ["p1", copy.id]
        )

        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            self.assertFalse(self.window._on_profile_delete(copy.id))
        self.assertEqual(
            list(self.window.profile_buttons), ["p1", copy.id]
        )

        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ) as question:
            self.assertTrue(self.window._on_profile_delete(copy.id))
        question.assert_called_once()
        self.assertEqual(list(self.window.profile_buttons), ["p1"])


class ProfileAppPickerDialogTest(QtTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def make_picker(
        self,
        apps: list[AppInfo] | None = None,
        *,
        checked_ids: Iterable[str] = (),
        excluded_ids: Iterable[str] = (),
        excluded_hint: str = "",
        title: str = "Приложения для запуска",
        show_path: bool = False,
        show_checkboxes: bool = True,
    ) -> ProfileAppPickerDialog:
        return ProfileAppPickerDialog(
            apps if apps is not None else APPS,
            title=title,
            checked_ids=checked_ids,
            excluded_ids=excluded_ids,
            excluded_hint=excluded_hint,
            show_path=show_path,
            show_checkboxes=show_checkboxes,
        )

    def test_defaults_search_and_clear(self) -> None:
        picker = self.make_picker(checked_ids=("one",))
        try:
            self.assertEqual(
                picker.windowTitle(), "Приложения для запуска"
            )
            self.assertEqual(picker.count_label.text(), "Выбрано: 1")
            self.assertTrue(picker.clear_selection_button.isEnabled())
            self.assertEqual(picker.model.rowCount(), 2)

            picker.search_edit.setText("chrome")
            self.assertEqual(picker.model.rowCount(), 1)
            self.assertEqual(picker.model.app_at(0).id, "two")
            self.assertTrue(picker.model.is_checked("one"))

            picker.search_edit.setText("")
            self.assertEqual(picker.model.rowCount(), 2)
            picker.clear_selection_button.click()
            self.assertEqual(picker.selected_ids(), [])
            self.assertEqual(picker.count_label.text(), "Выбрано: 0")
            self.assertFalse(picker.clear_selection_button.isEnabled())
        finally:
            picker.deleteLater()

    def test_save_and_cancel_buttons(self) -> None:
        picker = self.make_picker(checked_ids=("two",))
        try:
            picker.model.set_checked("one", True)
            picker.save_button.click()
            self.assertEqual(
                picker.result(), QDialog.DialogCode.Accepted
            )
            self.assertEqual(picker.selected_ids(), ["one", "two"])
        finally:
            picker.deleteLater()

        picker = self.make_picker(checked_ids=("one",))
        try:
            picker.model.set_checked("two", True)
            picker.cancel_button.click()
            self.assertEqual(
                picker.result(), QDialog.DialogCode.Rejected
            )
        finally:
            picker.deleteLater()

    def test_excluded_apps_are_disabled_and_kept_out(self) -> None:
        picker = self.make_picker(
            checked_ids=("one",),
            excluded_ids=("one",),
            excluded_hint="Уже в списке закрытия",
        )
        try:
            self.assertTrue(picker.model.is_excluded("one"))
            self.assertFalse(picker.model.is_checked("one"))
            self.assertEqual(picker.selected_ids(), [])
            self.assertEqual(picker.count_label.text(), "Выбрано: 0")
            row = next(
                index
                for index in range(picker.model.rowCount())
                if picker.model.app_at(index).id == "one"
            )
            flags = picker.model.flags(
                picker.model.index(row, PROFILE_TABLE_CHECK)
            )
            self.assertFalse(
                flags & Qt.ItemFlag.ItemIsUserCheckable
            )
            self.assertFalse(picker.model.set_checked("one", True))
            self.assertEqual(picker.model.checked_ids(), ())
            self.assertEqual(
                picker.model.data(
                    picker.model.index(row, PROFILE_TABLE_NAME),
                    Qt.ItemDataRole.ToolTipRole,
                ),
                "Уже в списке закрытия",
            )
            self.assertEqual(
                picker.model.data(
                    picker.model.index(row, PROFILE_TABLE_CHECK),
                    Qt.ItemDataRole.ToolTipRole,
                ),
                "Уже в списке закрытия",
            )
            self.assertTrue(picker.model.set_checked("two", True))
            self.assertEqual(picker.selected_ids(), ["two"])
        finally:
            picker.deleteLater()

    def test_excluded_row_click_does_not_toggle(self) -> None:
        picker = self.make_picker(excluded_ids=("one",))
        try:
            picker.show()
            self.application.processEvents()
            table = picker.table
            model = picker.model
            for row in range(model.rowCount()):
                app = model.app_at(row)
                if app is not None and app.id == "one":
                    point = table.visualRect(
                        model.index(row, PROFILE_TABLE_NAME)
                    ).center()
                    break
            else:
                self.fail("one not found")
            QTest.mouseClick(
                table.viewport(),
                Qt.MouseButton.LeftButton,
                pos=point,
            )
            self.application.processEvents()
            self.assertFalse(model.is_checked("one"))
            self.assertEqual(picker.count_label.text(), "Выбрано: 0")
        finally:
            picker.close()
            picker.deleteLater()

    def test_hidden_app_is_listed_for_explicit_selection(self) -> None:
        apps = [
            *APPS,
            AppInfo(
                id="secret",
                name="Скрытая",
                target=MISSING_TARGET,
                hidden=True,
            ),
        ]
        picker = self.make_picker(apps)
        try:
            model = picker.model
            self.assertEqual(model.rowCount(), 3)
            row = next(
                index
                for index in range(model.rowCount())
                if model.app_at(index).id == "secret"
            )
            self.assertIn(
                "Скрыт",
                model.data(
                    model.index(row, PROFILE_TABLE_NAME),
                    Qt.ItemDataRole.ToolTipRole,
                )
                or "",
            )
            model.setData(
                model.index(row, PROFILE_TABLE_CHECK),
                Qt.CheckState.Checked,
                Qt.ItemDataRole.CheckStateRole,
            )
            self.assertEqual(picker.selected_ids(), ["secret"])
            self.assertEqual(picker.count_label.text(), "Выбрано: 1")
        finally:
            picker.deleteLater()

    def test_default_name_sort_and_check_refresh_on_click(self) -> None:
        picker = self.make_picker()
        try:
            model = picker.model
            table = picker.table
            self.assertEqual(model.sort_key, "name")
            self.assertTrue(model.sort_descending)
            self.assertEqual(model.app_at(0).id, "two")
            self.assertEqual(model.app_at(1).id, "one")

            model.set_checked("one", True)
            self.assertEqual(model.app_at(1).id, "one")
            table._on_header_clicked(PROFILE_TABLE_CHECK)
            self.assertEqual(model.sort_key, "check")
            self.assertTrue(model.sort_descending)
            self.assertEqual(model.app_at(0).id, "one")

            model.set_checked("two", True)
            model.set_checked("one", False)
            self.assertEqual(model.app_at(0).id, "one")
            self.assertEqual(model.app_at(1).id, "two")
            self.assertTrue(model.sort_stale)

            table._on_header_clicked(PROFILE_TABLE_CHECK)
            self.assertEqual(model.sort_key, "check")
            self.assertTrue(model.sort_descending)
            self.assertFalse(model.sort_stale)
            self.assertEqual(model.app_at(0).id, "two")
            self.assertEqual(model.app_at(1).id, "one")

            table._on_header_clicked(PROFILE_TABLE_CHECK)
            self.assertFalse(model.sort_descending)
        finally:
            picker.deleteLater()

    def test_sort_headers(self) -> None:
        picker = self.make_picker()
        try:
            table = picker.table
            model = picker.model
            header = table.horizontalHeader()
            self.assertEqual(model.sort_key, "name")
            self.assertTrue(model.sort_descending)
            self.assertEqual(
                header.sortIndicatorSection(), PROFILE_TABLE_NAME
            )
            self.assertEqual(
                header.sortIndicatorOrder(),
                Qt.SortOrder.DescendingOrder,
            )
            table._on_header_clicked(PROFILE_TABLE_NAME)
            self.assertFalse(model.sort_descending)
            self.assertEqual(model.app_at(0).id, "one")
            table._on_header_clicked(PROFILE_TABLE_NAME)
            self.assertTrue(model.sort_descending)
            self.assertEqual(model.app_at(0).id, "two")
            table._on_header_clicked(PROFILE_TABLE_PATH)
            self.assertEqual(model.sort_key, "path")
            self.assertTrue(model.sort_descending)
            self.assertEqual(
                header.sortIndicatorSection(), PROFILE_TABLE_PATH
            )
            table._on_header_clicked(PROFILE_TABLE_CHECK)
            self.assertEqual(model.sort_key, "check")
            self.assertTrue(model.sort_descending)
            self.assertEqual(
                header.sortIndicatorSection(), PROFILE_TABLE_CHECK
            )
        finally:
            picker.deleteLater()

    def test_columns_use_standard_defaults_and_remain_adjustable(self) -> None:
        long_name = "Очень длинное название приложения"
        long_target = (
            r"C:\Program Files\Very Long Folder\application-name.exe"
        )
        apps = [
            AppInfo(id="a", name=long_name, target=long_target),
            AppInfo(
                id="b",
                name="Калькулятор",
                target=r"C:\Windows\System32\calc.exe",
            ),
        ]
        picker = self.make_picker(apps, show_path=True)
        try:
            picker.resize(760, 520)
            picker.show()
            self.application.processEvents()
            table = picker.table
            header = table.horizontalHeader()
            for column in (
                PROFILE_TABLE_CHECK,
                PROFILE_TABLE_NAME,
                PROFILE_TABLE_PATH,
            ):
                self.assertEqual(
                    header.sectionResizeMode(column),
                    QHeaderView.ResizeMode.Interactive,
                )
            self.assertEqual(
                header.sectionResizeMode(PROFILE_TABLE_FILLER),
                QHeaderView.ResizeMode.Stretch,
            )
            self.assertEqual(
                picker.model.headerData(
                    PROFILE_TABLE_FILLER, Qt.Orientation.Horizontal
                ),
                "",
            )
            self.assertIsNone(
                picker.model.data(
                    picker.model.index(0, PROFILE_TABLE_FILLER)
                )
            )
            self.assertEqual(
                table.columnWidth(PROFILE_TABLE_CHECK),
                SMALL_COLUMN_WIDTH_DEFAULTS["check"],
            )
            self.assertEqual(
                table.columnWidth(PROFILE_TABLE_NAME),
                SMALL_COLUMN_WIDTH_DEFAULTS["name"],
            )
            expected_path = max(
                40,
                table.viewport().width()
                - SMALL_COLUMN_WIDTH_DEFAULTS["check"]
                - SMALL_COLUMN_WIDTH_DEFAULTS["name"]
                - 2,
            )
            self.assertEqual(
                table.columnWidth(PROFILE_TABLE_PATH), expected_path
            )
            self.assertEqual(table.horizontalScrollBar().maximum(), 0)
            table.setColumnWidth(PROFILE_TABLE_NAME, 120)
            self.assertEqual(table.columnWidth(PROFILE_TABLE_NAME), 120)
        finally:
            picker.close()
            picker.deleteLater()

    def test_last_real_column_has_body_separator_before_filler(self) -> None:
        picker = self.make_picker(show_path=True)
        try:
            picker.resize(760, 520)
            picker.show()
            self.application.processEvents()
            table = picker.table
            # Суженные колонки гарантируют, что граница последней реальной
            # колонки видна в viewport независимо от темы/шрифта процесса.
            table.setColumnWidth(PROFILE_TABLE_NAME, 140)
            table.setColumnWidth(PROFILE_TABLE_PATH, 180)
            self.application.processEvents()
            cell = table.visualRect(
                picker.model.index(0, PROFILE_TABLE_PATH)
            )
            image = table.viewport().grab().toImage()
            color = image.pixelColor(cell.right(), cell.center().y())
            self.assertEqual(color.name(), GRID_LINE)
        finally:
            picker.close()
            picker.deleteLater()

    def test_table_click_toggles_checkbox(self) -> None:
        picker = self.make_picker()
        try:
            picker.show()
            self.application.processEvents()
            table = picker.table
            model = picker.model

            def center_for(app_id: str) -> QPoint:
                for row in range(model.rowCount()):
                    app = model.app_at(row)
                    if app is not None and app.id == app_id:
                        return table.visualRect(
                            model.index(row, PROFILE_TABLE_NAME)
                        ).center()
                raise AssertionError(app_id)

            QTest.mouseClick(
                table.viewport(),
                Qt.MouseButton.LeftButton,
                pos=center_for("one"),
            )
            self.application.processEvents()
            self.assertTrue(model.is_checked("one"))
            self.assertEqual(picker.count_label.text(), "Выбрано: 1")
            QTest.mouseClick(
                table.viewport(),
                Qt.MouseButton.LeftButton,
                pos=center_for("one"),
            )
            self.application.processEvents()
            self.assertFalse(model.is_checked("one"))
            self.assertEqual(picker.count_label.text(), "Выбрано: 0")
        finally:
            picker.close()
            picker.deleteLater()

    def test_drag_multi_select_and_scroll_mode(self) -> None:
        apps = [
            AppInfo(
                id=f"app-{number:02d}",
                name=f"Приложение {number:02d}",
                target=str(EXISTING_DIR / f"demo-{number}.exe"),
            )
            for number in range(30)
        ]
        picker = self.make_picker(apps)
        try:
            picker.resize(760, 520)
            picker.show()
            self.application.processEvents()
            table = picker.table
            model = picker.model
            self.assertEqual(
                table.verticalScrollMode().name, "ScrollPerPixel"
            )
            height = table.viewport().height()
            self.assertLess(table._auto_scroll_amount(1), 0)
            self.assertGreater(
                table._auto_scroll_amount(height - 2), 0
            )

            def point(row: int) -> QPoint:
                return table.visualRect(
                    model.index(row, PROFILE_TABLE_NAME)
                ).center()

            def event(
                kind: QEvent.Type,
                pos: QPoint,
                button: Qt.MouseButton,
                buttons: Qt.MouseButton,
            ) -> QMouseEvent:
                return QMouseEvent(
                    kind,
                    QPointF(pos),
                    QPointF(table.viewport().mapToGlobal(pos)),
                    button,
                    buttons,
                    Qt.KeyboardModifier.NoModifier,
                )

            table.mousePressEvent(
                event(
                    QEvent.Type.MouseButtonPress,
                    point(0),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.assertTrue(table.drag_active)
            table.mouseMoveEvent(
                event(
                    QEvent.Type.MouseMove,
                    point(3),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.application.processEvents()
            self.assertTrue(
                all(model.is_checked(f"app-{n:02d}") for n in range(4))
            )
            self.assertFalse(model.is_checked("app-04"))
            self.assertEqual(picker.count_label.text(), "Выбрано: 4")
            table.mouseReleaseEvent(
                event(
                    QEvent.Type.MouseButtonRelease,
                    point(3),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertFalse(table.drag_active)

            table.mousePressEvent(
                event(
                    QEvent.Type.MouseButtonPress,
                    point(1),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            table.mouseMoveEvent(
                event(
                    QEvent.Type.MouseMove,
                    point(3),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.application.processEvents()
            table.mouseReleaseEvent(
                event(
                    QEvent.Type.MouseButtonRelease,
                    point(3),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertTrue(model.is_checked("app-00"))
            self.assertFalse(model.is_checked("app-01"))
            self.assertFalse(model.is_checked("app-02"))
            self.assertFalse(model.is_checked("app-03"))
            self.assertEqual(picker.count_label.text(), "Выбрано: 1")

            viewport = table.viewport()
            edge = QPoint(point(0).x(), viewport.height() - 6)
            table.mousePressEvent(
                event(
                    QEvent.Type.MouseButtonPress,
                    edge,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.assertFalse(table._drag_scroll_timer.isActive())
            table.mouseReleaseEvent(
                event(
                    QEvent.Type.MouseButtonRelease,
                    edge,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
        finally:
            picker.table._drag_scroll_timer.stop()
            picker.close()
            picker.deleteLater()


class FakeProfilePicker:
    instances: list[FakeProfilePicker] = []

    def __init__(
        self,
        apps: Iterable[AppInfo],
        *,
        title: str,
        checked_ids: Iterable[str] = (),
        excluded_ids: Iterable[str] = (),
        excluded_hint: str = "",
        parent: Any = None,
        icon_cache: Any = None,
        column_widths: dict[str, int] | None = None,
        on_column_widths: Any = None,
        show_path: bool = False,
        show_checkboxes: bool = True,
    ) -> None:
        self.apps = list(apps)
        self.icon_cache = icon_cache
        self.column_widths = dict(column_widths or {})
        self.on_column_widths = on_column_widths
        self.show_path = show_path
        self.show_checkboxes = show_checkboxes
        self.title = title
        self.checked_ids = list(checked_ids)
        self.excluded_ids = list(excluded_ids)
        self.excluded_hint = excluded_hint
        self.parent = parent
        self.result = QDialog.DialogCode.Accepted
        self.picked: list[str] = []
        self._size = (760, 560)
        FakeProfilePicker.instances.append(self)

    def resize(self, width: int, height: int) -> None:
        self._size = (width, height)

    def width(self) -> int:
        return self._size[0]

    def height(self) -> int:
        return self._size[1]

    def normalGeometry(self) -> QRect:
        return QRect(0, 0, self._size[0], self._size[1])

    def exec(self) -> int:
        return self.result

    def selected_ids(self) -> list[str]:
        return list(self.picked)


class ProfileEditorDialogTest(QtTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def make_dialog(
        self,
        profile: Profile | None = None,
        apps: list[AppInfo] | None = None,
        on_save: Any = None,
        default_color: str = "",
        preview: Any = None,
    ) -> ProfileEditorDialog:
        return ProfileEditorDialog(
            apps if apps is not None else APPS,
            profile=profile,
            default_color=default_color,
            on_save=on_save,
            preview=preview,
        )

    def test_size_stays_fixed_when_close_mode_changes(self) -> None:
        dialog = self.make_dialog()
        try:
            dialog.resize(760, 500)
            dialog.show()
            self.application.processEvents()
            for mode in ("selected", "all_except", "none", "all_others"):
                dialog.close_mode_combo.setCurrentIndex(
                    dialog.close_mode_combo.findData(mode)
                )
                self.application.processEvents()
                self.assertEqual((dialog.width(), dialog.height()), (760, 500))
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_new_profile_dialog_defaults(self) -> None:
        dialog = self.make_dialog()
        try:
            self.assertEqual(dialog.windowTitle(), "Новый профиль")
            for removed in (
                "title_label",
                "stack",
                "next_button",
                "back_button",
                "launch_model",
                "close_model",
                "launch_table",
                "close_table",
                "close_all_button",
                "close_selected_button",
            ):
                self.assertFalse(hasattr(dialog, removed), removed)
            self.assertEqual(dialog.launch_ids, [])
            self.assertEqual(dialog.close_ids, [])
            self.assertEqual(dialog.close_mode, "all_others")
            self.assertEqual(
                [
                    dialog.close_mode_combo.itemData(index)
                    for index in range(dialog.close_mode_combo.count())
                ],
                ["all_others", "selected", "all_except", "none"],
            )
            self.assertEqual(
                dialog.close_mode_combo.currentData(), "all_others"
            )
            self.assertEqual(
                dialog.close_mode_combo.accessibleName(),
                "Режим закрытия при запуске профиля",
            )
            self.assertEqual(len(dialog.color_buttons), 10)
            self.assertEqual(dialog.selected_color, PROFILE_COLORS[0])
            self.assertTrue(
                dialog.color_buttons[PROFILE_COLORS[0]].isChecked()
            )
            self.assertEqual(
                dialog.color_button.objectName(), "profileColorButton"
            )
            self.assertEqual(dialog.color_button.minimumWidth(), 30)
            self.assertEqual(dialog.color_button.maximumWidth(), 30)
            self.assertEqual(dialog.color_button.minimumHeight(), 30)
            self.assertEqual(dialog.color_button.maximumHeight(), 30)
            self.assertEqual(
                dialog.color_menu.objectName(), "profileColorMenu"
            )
            self.assertIsNone(dialog.profile_id)
            self.assertTrue(dialog.close_pick_button.isHidden())
            self.assertTrue(dialog.close_list_title.isHidden())
            self.assertTrue(dialog.preview_label.isHidden())
            self.assertEqual(
                dialog.preview_label.objectName(), "profilePreview"
            )
            self.assertFalse(dialog.cancel_button.isHidden())
            self.assertFalse(dialog.save_button.isHidden())
            self.assertTrue(dialog.error_label.isHidden())
            self.assertEqual(dialog.launch_count_label.text(), "0")
            self.assertEqual(
                dialog.launch_list_label.text(), "Ничего не выбрано"
            )
            self.assertEqual(
                dialog.launch_list_label.objectName(), "profileAppEmpty"
            )
            self.assertEqual(dialog.close_count_label.text(), "все")
            self.assertIn(
                "Закроются все запущенные", dialog.close_list_label.text()
            )
            self.assertEqual(
                dialog.close_list_label.objectName(), "profileAppHint"
            )
            self.assertFalse(hasattr(dialog, "delete_button"))
            self.assertFalse(hasattr(dialog, "duplicate_button"))
        finally:
            dialog.deleteLater()

    def test_existing_profile_is_prefilled(self) -> None:
        profile = Profile(
            "p1",
            "Работа",
            ("two",),
            "selected",
            0,
            close_app_ids=("one",),
            color="#c19c00",
        )
        dialog = self.make_dialog(profile)
        try:
            self.assertEqual(
                dialog.windowTitle(), "Редактирование профиля"
            )
            self.assertEqual(dialog.name_edit.text(), "Работа")
            self.assertEqual(dialog.selected_color, "#c19c00")
            self.assertTrue(dialog.color_buttons["#c19c00"].isChecked())
            self.assertEqual(dialog.launch_ids, ["two"])
            self.assertEqual(dialog.close_ids, ["one"])
            self.assertEqual(dialog.close_mode, "selected")
            self.assertEqual(
                dialog.close_mode_combo.currentData(), "selected"
            )
            self.assertFalse(dialog.close_pick_button.isHidden())
            self.assertEqual(
                dialog.close_pick_button.text(), "Выбрать приложения"
            )
            self.assertFalse(dialog.close_list_title.isHidden())
            self.assertEqual(
                dialog.close_list_title.text(), "Закрыть эти приложения:"
            )
            self.assertEqual(dialog.launch_count_label.text(), "1")
            self.assertIn("Chrome", dialog.launch_list_label.text())
            self.assertEqual(dialog.close_count_label.text(), "1")
            self.assertIn("Блокнот", dialog.close_list_label.text())

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("all_others")
            )
            self.assertEqual(dialog.close_mode, "all_others")
            self.assertTrue(dialog.close_pick_button.isHidden())
            self.assertTrue(dialog.close_list_title.isHidden())
            self.assertEqual(dialog.close_count_label.text(), "все")
            self.assertIn(
                "Закроются все запущенные", dialog.close_list_label.text()
            )

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("all_except")
            )
            self.assertEqual(dialog.close_mode, "all_except")
            self.assertFalse(dialog.close_pick_button.isHidden())
            self.assertEqual(
                dialog.close_pick_button.text(), "Выбрать исключения"
            )
            self.assertEqual(
                dialog.close_list_title.text(),
                "Не закрывать эти приложения:",
            )
            self.assertEqual(dialog.close_ids, ["one"])
            self.assertEqual(dialog.close_count_label.text(), "1")
            self.assertIn("Блокнот", dialog.close_list_label.text())

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("none")
            )
            self.assertEqual(dialog.close_mode, "none")
            self.assertTrue(dialog.close_pick_button.isHidden())
            self.assertTrue(dialog.close_list_title.isHidden())
            self.assertEqual(dialog.close_count_label.text(), "—")
            self.assertIn(
                "Ничего не закроется", dialog.close_list_label.text()
            )

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("selected")
            )
            self.assertEqual(dialog.close_mode, "selected")
            self.assertEqual(dialog.close_ids, ["one"])
            self.assertIn("Блокнот", dialog.close_list_label.text())
        finally:
            dialog.deleteLater()

    def test_identity_row_is_compact_and_has_no_inner_heading(self) -> None:
        dialog = self.make_dialog()
        try:
            dialog.show()
            self.application.processEvents()
            self.assertEqual(
                dialog.findChildren(QLabel, "settingsHeading"), []
            )
            color_rect = dialog.color_button.geometry()
            name_rect = dialog.name_edit.geometry()
            self.assertLessEqual(
                abs(color_rect.center().y() - name_rect.center().y()), 1
            )
            self.assertLess(color_rect.right(), name_rect.left())
            self.assertGreater(name_rect.width(), 300)
            self.assertLess(dialog.height(), 600)
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_color_palette_selection_is_exclusive(self) -> None:
        dialog = self.make_dialog()
        try:
            self.assertEqual(len(PROFILE_COLORS), 10)
            self.assertEqual(len(dialog.color_buttons), 10)
            chosen = PROFILE_COLORS[2]
            dialog.color_buttons[chosen].click()
            self.assertEqual(dialog.selected_color, chosen)
            checked = [
                color
                for color, button in dialog.color_buttons.items()
                if button.isChecked()
            ]
            self.assertEqual(checked, [chosen])
            self.assertIn(chosen, dialog.color_button.styleSheet())
            self.assertEqual(
                dialog.color_button.toolTip(),
                "Выбрать цвет профиля",
            )
        finally:
            dialog.deleteLater()

    def test_validation_and_save_pass_all_values(self) -> None:
        calls: list[Any] = []
        chosen = "#0f7b8a"

        def on_save(
            profile_id,
            name,
            app_ids,
            close_app_ids,
            close_mode,
            color,
        ):
            calls.append(
                (
                    profile_id,
                    name,
                    app_ids,
                    close_app_ids,
                    close_mode,
                    color,
                )
            )
            return Profile(
                "p1",
                name,
                tuple(app_ids),
                close_mode,
                0,
                tuple(close_app_ids),
                color,
            )

        dialog = self.make_dialog(on_save=on_save)
        try:
            dialog._on_save_clicked()
            self.assertFalse(dialog.error_label.isHidden())
            self.assertIn(
                "название", dialog.error_label.text().lower()
            )
            self.assertEqual(calls, [])
            self.assertNotEqual(
                dialog.result(), QDialog.DialogCode.Accepted
            )

            dialog.name_edit.setText("  Работа  ")
            dialog.launch_ids = ["one"]
            dialog.close_ids = ["two"]
            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("all_except")
            )
            dialog._refresh_summary()
            dialog.color_buttons[chosen].click()
            dialog._on_save_clicked()
            self.assertEqual(
                calls,
                [
                    (
                        None,
                        "Работа",
                        ["one"],
                        ["two"],
                        "all_except",
                        chosen,
                    )
                ],
            )
            self.assertEqual(
                dialog.result(), QDialog.DialogCode.Accepted
            )
        finally:
            dialog.deleteLater()

    def test_save_when_closing_all_others_sends_empty_close_list(
        self,
    ) -> None:
        calls: list[Any] = []

        def on_save(
            profile_id,
            name,
            app_ids,
            close_app_ids,
            close_mode,
            color,
        ):
            calls.append(
                (
                    profile_id,
                    name,
                    app_ids,
                    close_app_ids,
                    close_mode,
                    color,
                )
            )
            return Profile(
                "p1",
                name,
                tuple(app_ids),
                close_mode,
                0,
                tuple(close_app_ids),
                color,
            )

        dialog = self.make_dialog(on_save=on_save)
        try:
            dialog.name_edit.setText("Работа")
            dialog.launch_ids = ["one"]
            dialog.close_ids = ["two"]
            dialog._refresh_summary()
            self.assertEqual(dialog.close_mode, "all_others")
            dialog._on_save_clicked()
            self.assertEqual(
                calls,
                [
                    (
                        None,
                        "Работа",
                        ["one"],
                        [],
                        "all_others",
                        PROFILE_COLORS[0],
                    )
                ],
            )
        finally:
            dialog.deleteLater()

    def test_save_failure_keeps_dialog_open(self) -> None:
        dialog = self.make_dialog(on_save=lambda *_args: None)
        try:
            dialog.name_edit.setText("Работа")
            dialog._on_save_clicked()
            self.assertFalse(dialog.error_label.isHidden())
            self.assertIn("Не удалось", dialog.error_label.text())
            self.assertNotEqual(
                dialog.result(), QDialog.DialogCode.Accepted
            )
        finally:
            dialog.deleteLater()

    def test_long_summary_is_truncated_to_limit(self) -> None:
        apps = [
            AppInfo(
                id=f"app-{number}",
                name=f"Приложение {number}",
                target=EXISTING_TARGET,
            )
            for number in range(8)
        ]
        dialog = self.make_dialog(apps=apps)
        try:
            dialog.launch_ids = [app.id for app in apps]
            dialog._refresh_summary()
            self.assertEqual(dialog.launch_count_label.text(), "8")
            text = dialog.launch_list_label.text()
            self.assertEqual(text.count("•"), 5)
            self.assertIn("Приложение 0", text)
            self.assertNotIn("Приложение 5", text)
            self.assertIn("и ещё 3", text)
            self.assertIn("Приложение 7", dialog.launch_list_label.toolTip())
        finally:
            dialog.deleteLater()

    def test_close_mode_switch_cleans_overlap_and_keeps_choice(
        self,
    ) -> None:
        dialog = self.make_dialog()
        try:
            dialog.launch_ids = ["one"]
            dialog.close_ids = ["one", "two"]
            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("selected")
            )
            self.assertEqual(dialog.close_mode, "selected")
            self.assertEqual(dialog.close_ids, ["two"])
            self.assertEqual(dialog.close_count_label.text(), "1")
            self.assertIn("Chrome", dialog.close_list_label.text())
            self.assertNotIn("Блокнот", dialog.close_list_label.text())
            self.assertEqual(
                dialog.close_list_title.text(), "Закрыть эти приложения:"
            )

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("all_others")
            )
            self.assertEqual(dialog.close_mode, "all_others")
            self.assertEqual(dialog.close_ids, ["two"])
            self.assertEqual(dialog.close_count_label.text(), "все")

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("all_except")
            )
            self.assertEqual(dialog.close_mode, "all_except")
            self.assertEqual(dialog.close_ids, ["two"])
            self.assertEqual(
                dialog.close_list_title.text(),
                "Не закрывать эти приложения:",
            )
            self.assertIn("Chrome", dialog.close_list_label.text())

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("none")
            )
            self.assertEqual(dialog.close_mode, "none")
            self.assertEqual(dialog.close_ids, ["two"])
            self.assertEqual(dialog.close_count_label.text(), "—")
            self.assertTrue(dialog.close_pick_button.isHidden())

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("selected")
            )
            self.assertEqual(dialog.close_mode, "selected")
            self.assertEqual(dialog.close_ids, ["two"])
            self.assertIn("Chrome", dialog.close_list_label.text())
        finally:
            dialog.deleteLater()

    def test_preview_shows_exact_plan_and_updates_with_mode(self) -> None:
        calls: list[tuple[list[str], list[str], str]] = []
        plan_box: dict[str, PlanOverview | None] = {
            "plan": PlanOverview(
                to_launch=[APPS[0]],
                to_close=[APPS[1]],
                missing=["gone"],
            )
        }

        def preview(
            launch_ids: list[str],
            close_ids: list[str],
            close_mode: str,
        ) -> PlanOverview | None:
            calls.append((list(launch_ids), list(close_ids), close_mode))
            return plan_box["plan"]

        profile = Profile(
            "p1", "Работа", ("one",), "selected", 0, close_app_ids=("two",)
        )
        dialog = self.make_dialog(profile, preview=preview)
        try:
            self.assertEqual(calls[-1], (["one"], ["two"], "selected"))
            self.assertFalse(dialog.preview_label.isHidden())
            text = dialog.preview_label.text()
            self.assertIn("Откроется: Блокнот", text)
            self.assertIn("Закроется: Chrome", text)
            self.assertIn("Нет в списке: gone", text)
            tooltip = dialog.preview_label.toolTip()
            self.assertIn("Откроется:\nБлокнот", tooltip)
            self.assertIn("Закроется:\nChrome", tooltip)

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("all_except")
            )
            self.assertEqual(calls[-1], (["one"], ["two"], "all_except"))

            plan_box["plan"] = None
            dialog._refresh_summary()
            self.assertTrue(dialog.preview_label.isHidden())

            plan_box["plan"] = PlanOverview()
            dialog._refresh_summary()
            self.assertFalse(dialog.preview_label.isHidden())
            self.assertEqual(
                dialog.preview_label.text(),
                "Нечего запускать или закрывать",
            )

            plan_box["plan"] = PlanOverview(to_close=[APPS[1]])
            dialog.launch_ids = []
            dialog.close_ids = []
            dialog._refresh_summary()
            self.assertEqual(calls[-1], ([], [], "all_except"))
            self.assertEqual(
                dialog.preview_label.text(), "Закроется: Chrome"
            )
        finally:
            dialog.deleteLater()

    def test_preview_truncates_long_lists(self) -> None:
        apps = [
            AppInfo(
                id=f"app-{number}",
                name=f"Приложение {number}",
                target=EXISTING_TARGET,
            )
            for number in range(8)
        ]
        dialog = self.make_dialog(
            apps=apps,
            preview=lambda *_args: PlanOverview(
                to_launch=apps, to_close=list(reversed(apps))
            ),
        )
        try:
            text = dialog.preview_label.text()
            launch_line, close_line = text.splitlines()
            self.assertEqual(launch_line.count(","), 4)
            self.assertIn("Приложение 0", launch_line)
            self.assertIn("и ещё 3", launch_line)
            self.assertIn("Приложение 7", close_line)
            tooltip = dialog.preview_label.toolTip()
            self.assertIn("Приложение 7", tooltip)
            self.assertIn("Приложение 0", tooltip)
        finally:
            dialog.deleteLater()

    def make_fake_picker(self, picked, result=QDialog.DialogCode.Accepted):
        created = []

        class Picker(FakeProfilePicker):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.picked = list(picked)
                self.result = result
                created.append(self)

        return Picker, created

    def test_picker_integration_updates_lists_and_summary(self) -> None:
        dialog = self.make_dialog()
        try:
            Picker, created = self.make_fake_picker(["one"])
            with patch("gui_qt.ProfileAppPickerDialog", Picker):
                dialog._open_launch_picker()
            self.assertEqual(len(created), 1)
            self.assertEqual(created[0].title, "Приложения для запуска")
            self.assertEqual(created[0].excluded_ids, [])
            self.assertEqual(created[0].checked_ids, [])
            self.assertEqual(dialog.launch_ids, ["one"])
            self.assertEqual(dialog.launch_count_label.text(), "1")
            self.assertIn("Блокнот", dialog.launch_list_label.text())

            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("selected")
            )
            Picker, created = self.make_fake_picker(["two"])
            with patch("gui_qt.ProfileAppPickerDialog", Picker):
                dialog._open_close_picker()
            self.assertEqual(len(created), 1)
            self.assertEqual(created[0].title, "Приложения для закрытия")
            self.assertEqual(created[0].checked_ids, [])
            self.assertEqual(created[0].excluded_ids, ["one"])
            self.assertEqual(
                created[0].excluded_hint, "Уже в списке запуска"
            )
            self.assertEqual(dialog.close_ids, ["two"])
            self.assertIn("Chrome", dialog.close_list_label.text())

            Picker, created = self.make_fake_picker(["two"])
            with patch("gui_qt.ProfileAppPickerDialog", Picker):
                dialog._open_launch_picker()
            self.assertEqual(created[0].checked_ids, ["one"])
            self.assertEqual(created[0].excluded_ids, ["two"])
            self.assertEqual(
                created[0].excluded_hint, "Уже в списке закрытия"
            )
            self.assertEqual(dialog.launch_ids, ["two"])
            self.assertEqual(dialog.close_ids, [])
            self.assertIn(
                "Ничего не выбрано", dialog.close_list_label.text()
            )

            Picker, created = self.make_fake_picker(["one"])
            dialog.close_mode_combo.setCurrentIndex(
                dialog.close_mode_combo.findData("all_except")
            )
            with patch("gui_qt.ProfileAppPickerDialog", Picker):
                dialog._open_close_picker()
            self.assertEqual(
                created[0].title, "Исключения (не закрывать)"
            )
            self.assertEqual(created[0].excluded_ids, ["two"])
            self.assertEqual(dialog.close_ids, ["one"])
            self.assertEqual(
                dialog.close_list_title.text(),
                "Не закрывать эти приложения:",
            )
            self.assertIn("Блокнот", dialog.close_list_label.text())

            Picker, created = self.make_fake_picker(
                ["one"], QDialog.DialogCode.Rejected
            )
            with patch("gui_qt.ProfileAppPickerDialog", Picker):
                dialog._open_launch_picker()
            self.assertEqual(dialog.launch_ids, ["two"])
        finally:
            dialog.deleteLater()

class S4aComponentsTest(QtTestCase):
    def test_profile_editor_name_field_focus_and_cursor(self) -> None:
        dialog = ProfileEditorDialog(APPS)
        try:
            dialog.show()
            self.application.processEvents()
            self.assertFalse(dialog.name_edit.hasFocus())
            ibeam = Qt.CursorShape.IBeamCursor
            self.assertEqual(dialog.name_edit.cursor().shape(), ibeam)
            dialog.name_edit.setFocus()
            self.application.processEvents()
            self.assertTrue(dialog.name_edit.hasFocus())
            self.assertEqual(dialog.name_edit.cursor().shape(), ibeam)
            QTest.mouseClick(
                dialog,
                Qt.MouseButton.LeftButton,
                pos=QPoint(4, 4),
            )
            self.application.processEvents()
            self.assertFalse(dialog.name_edit.hasFocus())
            self.assertEqual(dialog.name_edit.cursor().shape(), ibeam)
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_initial_focus_on_table_in_selection_dialogs(self) -> None:
        for make in (self.make_picker, self.make_running):
            dialog = make()
            try:
                with self.subTest(dialog=type(dialog).__name__):
                    dialog.show()
                    self.application.processEvents()
                    self.assertTrue(dialog.table.hasFocus())
                    self.assertFalse(dialog.search_edit.hasFocus())
                    self.assertFalse(
                        dialog.search_field.property("focused")
                    )
            finally:
                dialog.close()
                dialog.deleteLater()

    def test_click_outside_search_dismisses_focus_in_selection_dialogs(
        self,
    ) -> None:
        for make in (self.make_picker, self.make_running):
            dialog = make()
            try:
                with self.subTest(dialog=type(dialog).__name__):
                    dialog.show()
                    self.application.processEvents()
                    dialog.search_edit.setFocus()
                    self.application.processEvents()
                    self.assertTrue(dialog.search_edit.hasFocus())
                    QTest.mouseClick(
                        dialog,
                        Qt.MouseButton.LeftButton,
                        pos=QPoint(4, 4),
                    )
                    self.application.processEvents()
                    self.assertFalse(dialog.search_edit.hasFocus())
                    self.assertTrue(dialog.table.hasFocus())
                    self.assertFalse(
                        dialog.search_field.property("focused")
                    )
            finally:
                dialog.close()
                dialog.deleteLater()

    def test_check_header_has_no_icon(self) -> None:
        window = self.make_window()
        picker = self.make_picker()
        running = self.make_running()
        window.show()
        picker.show()
        running.show()
        self.application.processEvents()
        target = QColor(theme.ICON_MUTED)
        try:
            for owner, check_column in (
                (window, COLUMN_CHECK),
                (picker, PROFILE_TABLE_CHECK),
                (running, RUNNING_TABLE_CHECK),
            ):
                with self.subTest(owner=type(owner).__name__):
                    table = owner.table
                    header = table.horizontalHeader()
                    width = table.columnWidth(check_column)
                    image = header.grab().toImage()
                    icon_pixels = 0
                    for y in range(2, header.height() - 2):
                        for x in range(2, width - 2):
                            color = image.pixelColor(x, y)
                            if (
                                abs(color.red() - target.red()) < 25
                                and abs(color.green() - target.green()) < 25
                                and abs(color.blue() - target.blue()) < 25
                            ):
                                icon_pixels += 1
                    self.assertEqual(icon_pixels, 0)
        finally:
            for owner in (window, picker, running):
                owner.close()
                owner.deleteLater()

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def make_window(self, ui: dict[str, Any] | None = None) -> App:
        controller = FakeController(APPS)
        if ui:
            controller.settings["ui"] = dict(ui)
        window = App(controller)  # type: ignore[arg-type]
        window._apply_filter()
        return window

    def make_picker(self, **kwargs: Any) -> ProfileAppPickerDialog:
        return ProfileAppPickerDialog(
            APPS, title="Приложения для запуска", **kwargs
        )

    def make_running(self, **kwargs: Any) -> RunningAppsDialog:
        return RunningAppsDialog(
            None,
            lambda: list(RUNNING),
            lambda _path, _args: False,
            lambda _apps: [],
            **kwargs,
        )

    def test_shared_search_field_and_svg_clear_button(self) -> None:
        window = self.make_window()
        picker = self.make_picker()
        running = self.make_running()
        try:
            for owner in (window, picker, running):
                with self.subTest(owner=type(owner).__name__):
                    field = owner.search_field
                    self.assertIsInstance(field, SearchField)
                    self.assertEqual(field.objectName(), "searchField")
                    self.assertIs(owner.search_edit, field.edit)
                    self.assertEqual(field.edit.objectName(), "searchInput")
                    self.assertFalse(field.edit.isClearButtonEnabled())
                    self.assertEqual(
                        field.clear_button.objectName(),
                        "searchClearButton",
                    )
                    self.assertFalse(field.clear_button.icon().isNull())
                    self.assertTrue(field.clear_button.isHidden())
                    field.edit.setText("query")
                    self.application.processEvents()
                    self.assertFalse(field.clear_button.isHidden())
                    field.clear_button.click()
                    self.assertEqual(field.edit.text(), "")
                    self.assertTrue(field.clear_button.isHidden())
            self.assertTrue((ASSETS_DIR / "checkbox.svg").is_file())
        finally:
            window.close()
            window.deleteLater()
            for dialog in (picker, running):
                dialog.close()
                dialog.deleteLater()

    def test_pointing_cursor_in_tables_and_ibeam_in_fields(self) -> None:
        window = self.make_window()
        picker = self.make_picker()
        editor = ProfileEditorDialog(APPS)
        running = self.make_running()
        def move_over(table: Any, position: QPoint) -> None:
            event = QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(position),
                QPointF(position),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            table.mouseMoveEvent(event)

        try:
            window.show()
            self.application.processEvents()
            pointer = Qt.CursorShape.PointingHandCursor
            ibeam = Qt.CursorShape.IBeamCursor

            def check_table_cursor(table: Any, column: int) -> None:
                self.assertEqual(
                    table.viewport().cursor().shape(), pointer
                )
                rect = table.visualRect(table.model().index(0, column))
                move_over(table, rect.center())
                self.assertEqual(
                    table.viewport().cursor().shape(), pointer
                )
                empty = QPoint(
                    table.viewport().width() // 2,
                    table.viewport().height() - 4,
                )
                move_over(table, empty)
                self.assertEqual(
                    table.viewport().cursor().shape(), pointer
                )

            check_table_cursor(window.table, COLUMN_NAME)
            self.assertEqual(window.search_field.cursor().shape(), ibeam)
            self.assertEqual(window.search_edit.cursor().shape(), ibeam)
            window.search_edit.setFocus()
            self.application.processEvents()
            self.assertEqual(window.search_edit.cursor().shape(), ibeam)
            window.table.setFocus()
            self.application.processEvents()
            self.assertEqual(window.search_edit.cursor().shape(), ibeam)
            for button in (
                window.start_button,
                window.stop_button,
                window.filters_button,
                window.clear_selection_button,
                window.settings_button,
                window.filter_clear_chip,
            ):
                self.assertEqual(button.cursor().shape(), pointer)
            self.assertEqual(picker.cancel_button.cursor().shape(), pointer)
            self.assertEqual(picker.search_edit.cursor().shape(), ibeam)
            self.assertEqual(picker.search_field.cursor().shape(), ibeam)
            self.assertEqual(editor.name_edit.cursor().shape(), ibeam)
            editor.show()
            self.application.processEvents()
            self.assertEqual(editor.name_edit.cursor().shape(), ibeam)
            editor.name_edit.setFocus()
            self.application.processEvents()
            self.assertEqual(editor.name_edit.cursor().shape(), ibeam)
            self.assertEqual(
                editor.save_button.cursor().shape(), pointer
            )
            picker.show()
            running.show()
            self.application.processEvents()
            check_table_cursor(picker.table, PROFILE_TABLE_NAME)
            check_table_cursor(running.table, RUNNING_TABLE_NAME)
        finally:
            for owner in (window, picker, editor, running):
                owner.close()
                owner.deleteLater()

    def test_check_header_uses_neutral_icon_in_all_tables(self) -> None:
        window = self.make_window()
        picker = self.make_picker()
        running = self.make_running()
        try:
            for owner, model, check_column in (
                (window, window.model, COLUMN_CHECK),
                (picker, picker.model, PROFILE_TABLE_CHECK),
                (running, running.model, RUNNING_TABLE_CHECK),
            ):
                with self.subTest(model=type(model).__name__):
                    self.assertEqual(
                        model.headerData(
                            check_column, Qt.Orientation.Horizontal
                        ),
                        "",
                    )
                    self.assertIsInstance(
                        owner.table.horizontalHeader(),
                        CenteredCheckHeader,
                    )
            picker.table._on_header_clicked(PROFILE_TABLE_CHECK)
            self.assertEqual(picker.model.sort_key, "check")
            picker.table._on_header_clicked(PROFILE_TABLE_CHECK)
            self.assertFalse(picker.model.sort_descending)
        finally:
            for owner in (window, picker, running):
                owner.close()
                owner.deleteLater()

    def test_selection_tables_hide_path_and_checkboxes_by_view(self) -> None:
        picker = self.make_picker()
        running = self.make_running()
        try:
            for dialog, columns in (
                (picker, len(PROFILE_TABLE_HEADERS)),
                (running, len(RUNNING_TABLE_HEADERS)),
            ):
                with self.subTest(dialog=type(dialog).__name__):
                    self.assertEqual(dialog.model.columnCount(), columns)
                    self.assertEqual(
                        dialog.table.horizontalHeader().count(), columns
                    )
                    self.assertFalse(
                        dialog.table.isColumnHidden(
                            dialog.table.path_column
                        )
                    )
                    self.assertFalse(
                        dialog.table.isColumnHidden(
                            dialog.table.check_column
                        )
                    )
                    dialog.table.set_column_visibility(
                        show_path=False, show_checkboxes=False
                    )
                    self.assertTrue(
                        dialog.table.isColumnHidden(
                            dialog.table.path_column
                        )
                    )
                    self.assertTrue(
                        dialog.table.isColumnHidden(
                            dialog.table.check_column
                        )
                    )
                    dialog.table.set_column_visibility(
                        show_path=True, show_checkboxes=True
                    )
                    self.assertFalse(
                        dialog.table.isColumnHidden(
                            dialog.table.path_column
                        )
                    )
                    self.assertFalse(
                        dialog.table.isColumnHidden(
                            dialog.table.check_column
                        )
                    )
                    self.assertEqual(dialog.model.columnCount(), columns)
        finally:
            for dialog in (picker, running):
                dialog.close()
                dialog.deleteLater()

    def test_row_click_still_toggles_with_hidden_checkbox(self) -> None:
        picker = self.make_picker(show_checkboxes=False)
        running = self.make_running(show_checkboxes=False)
        try:
            picker.show()
            running.show()
            self.application.processEvents()
            for dialog, expected_name in (
                (picker, "Chrome"),
                (running, "Chrome"),
            ):
                model = dialog.model
                item_at = getattr(model, "item_at", None) or model.app_at
                row = next(
                    index
                    for index in range(model.rowCount())
                    if item_at(index).name == expected_name
                )
                table = dialog.table
                rect = table.visualRect(model.index(row, 1))
                self.assertFalse(rect.isEmpty())
                QTest.mouseClick(
                    table.viewport(),
                    Qt.MouseButton.LeftButton,
                    pos=rect.center(),
                )
                self.application.processEvents()
                self.assertTrue(model.is_row_checked(row))
        finally:
            for dialog in (picker, running):
                dialog.close()
                dialog.deleteLater()

    def test_profile_editor_forwards_visibility_to_picker(self) -> None:
        dialog = ProfileEditorDialog(
            APPS, show_path=True, show_checkboxes=False
        )
        created: list[Any] = []

        class Picker(FakeProfilePicker):
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **kwargs)
                self.picked = []
                created.append(self)

        try:
            with patch("gui_qt.ProfileAppPickerDialog", Picker):
                dialog._open_launch_picker()
            self.assertEqual(len(created), 1)
            self.assertTrue(created[0].show_path)
            self.assertFalse(created[0].show_checkboxes)
        finally:
            dialog.deleteLater()

    def test_main_horizontal_scroll_stable_on_click_and_update(self) -> None:
        window = self.make_window({"show_path": True})
        window.resize(760, 560)
        window.show()
        self.application.processEvents()
        table = window.table
        table.setColumnWidth(COLUMN_CHECK, 50)
        table.setColumnWidth(COLUMN_STATUS, 200)
        table.setColumnWidth(COLUMN_NAME, 300)
        table.setColumnWidth(COLUMN_PATH, 300)
        self.application.processEvents()
        bar = table.horizontalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(min(120, bar.maximum()))
        self.application.processEvents()
        expected = bar.value()
        self.assertGreater(expected, 0)
        try:
            row = window.model.app_row("two")
            assert row is not None
            cell = table.visualRect(
                window.model.index(row, COLUMN_NAME)
            )
            self.assertFalse(cell.isEmpty())
            QTest.mouseClick(
                table.viewport(),
                Qt.MouseButton.LeftButton,
                pos=cell.center(),
            )
            self.application.processEvents()
            self.assertEqual(bar.value(), expected)
            window._update_counts()
            window.model.refresh_checks(["two"])
            self.application.processEvents()
            self.assertEqual(bar.value(), expected)
            window._apply_filter(sort=False)
            self.application.processEvents()
            self.assertEqual(bar.value(), expected)
        finally:
            window.close()
            window.deleteLater()

    def test_selection_tables_horizontal_scroll_stable_on_click(self) -> None:
        picker = self.make_picker(show_path=True)
        running = self.make_running(show_path=True)
        try:
            picker.resize(620, 420)
            running.resize(620, 420)
            picker.show()
            running.show()
            self.application.processEvents()
            for dialog, path_column in (
                (picker, PROFILE_TABLE_PATH),
                (running, RUNNING_TABLE_PATH),
            ):
                with self.subTest(dialog=type(dialog).__name__):
                    table = dialog.table
                    model = dialog.model
                    table.setColumnWidth(0, 50)
                    table.setColumnWidth(1, 300)
                    table.setColumnWidth(path_column, 420)
                    self.application.processEvents()
                    bar = table.horizontalScrollBar()
                    self.assertGreater(bar.maximum(), 0)
                    bar.setValue(min(40, bar.maximum()))
                    self.application.processEvents()
                    expected = bar.value()
                    row = 0
                    cell = table.visualRect(model.index(row, 1))
                    self.assertFalse(cell.isEmpty())
                    QTest.mouseClick(
                        table.viewport(),
                        Qt.MouseButton.LeftButton,
                        pos=cell.center(),
                    )
                    self.application.processEvents()
                    self.assertEqual(bar.value(), expected)
        finally:
            for dialog in (picker, running):
                dialog.close()
                dialog.deleteLater()

    def test_vertical_scrollbar_reaches_table_top_in_all_tables(self) -> None:
        apps = [
            AppInfo(
                id=f"scroll-{index}",
                name=f"Приложение {index}",
                target=f"C:/Tools/App{index}.exe",
            )
            for index in range(40)
        ]
        running_apps = [
            RunningApplication(
                name=f"Процесс {index}",
                exe=f"C:/Tools/Proc{index}.exe",
                pid=1000 + index,
                app_name=f"proc{index}.exe",
            )
            for index in range(40)
        ]
        window = App(FakeController(apps))  # type: ignore[arg-type]
        window._apply_filter()
        picker = ProfileAppPickerDialog(apps, title="Приложения для запуска")
        running = RunningAppsDialog(
            None,
            lambda: list(running_apps),
            lambda _path, _args: False,
            lambda _apps: [],
        )
        try:
            window.resize(900, 520)
            picker.resize(620, 420)
            running.resize(620, 420)
            for dialog in (window, picker, running):
                dialog.show()
            self.application.processEvents()
            for name, table in (
                ("main", window.table),
                ("picker", picker.table),
                ("running", running.table),
            ):
                with self.subTest(table=name):
                    vbar = table.verticalScrollBar()
                    self.assertTrue(vbar.isVisible())
                    self.assertGreater(vbar.maximum(), 0)
                    self.assertEqual(vbar.mapTo(table, QPoint(0, 0)).y(), 0)
                    self.assertEqual(vbar.height(), table.height())
                    vbar.setValue(vbar.maximum())
                    self.application.processEvents()
                    vbar.setValue(0)
                    self.application.processEvents()
                    self.assertEqual(vbar.value(), 0)
        finally:
            for dialog in (window, picker, running):
                dialog.close()
                dialog.deleteLater()

    def test_dialog_footer_buttons_share_height(self) -> None:
        picker = self.make_picker()
        editor = ProfileEditorDialog(APPS)
        running = self.make_running()
        settings = SettingsDialog({})
        try:
            for dialog in (picker, editor, running, settings):
                for button in dialog.findChildren(QPushButton):
                    if button.objectName() in (
                        "primary",
                        "",
                    ) and button.text() in (
                        "Отмена",
                        "Сохранить",
                        "Добавить",
                        "Закрыть",
                        "Обновить список",
                        "Сбросить оформление",
                    ):
                        self.assertEqual(
                            button.height(),
                            DIALOG_BUTTON_HEIGHT,
                            button.text(),
                        )
        finally:
            for dialog in (picker, editor, running, settings):
                dialog.close()
                dialog.deleteLater()


class HotkeysTest(QtTestCase):
    """S8: фиксированный набор горячих клавиш, справка и настройки."""

    REQUIRED = (
        "Ctrl+Z",
        "Ctrl+Y",
        "Ctrl+F",
        "Esc",
        "F2",
        "Enter",
        "F5",
        "Space",
        "Ctrl+A",
        "F1",
        "Ctrl+,",
    )

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(APPS)
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 560)
        self.window._apply_filter()
        self.window.show()
        self.window.activateWindow()
        self.window.table.setFocus()
        self.application.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _key(self, widget: Any, key: Qt.Key, modifier: Any = None) -> None:
        if modifier is None:
            modifier = Qt.KeyboardModifier.NoModifier
        QTest.keyClick(widget, key, modifier)
        self.application.processEvents()

    def test_full_list_contains_required_shortcuts(self) -> None:
        keys = [sequence for sequence, _description in HOTKEY_ENTRIES]
        for sequence in self.REQUIRED:
            self.assertIn(sequence, keys)
        for sequence, description in HOTKEY_ENTRIES:
            self.assertTrue(description.strip(), sequence)
            self.assertFalse(description.startswith("hotkeys."), sequence)

    def test_shortcuts_are_scoped_to_window_or_table(self) -> None:
        window_keys = {
            shortcut.key(): shortcut
            for shortcut in self.window.window_shortcuts
        }
        for sequence in ("Ctrl+F", "F5", "F1", "Ctrl+,"):
            key = QKeySequence(sequence)
            self.assertIn(key, window_keys, sequence)
            shortcut = window_keys[key]
            self.assertEqual(
                shortcut.context(), Qt.ShortcutContext.WindowShortcut
            )
            self.assertIs(shortcut.parent(), self.window)

        table_keys = {
            shortcut.key(): shortcut
            for shortcut in self.window.table_shortcuts
        }
        for sequence in ("F2", "Return", "Space", "Ctrl+A", "Esc", "Ctrl+Z", "Ctrl+Y"):
            key = QKeySequence(sequence)
            self.assertIn(key, table_keys, sequence)
            shortcut = table_keys[key]
            self.assertEqual(
                shortcut.context(), Qt.ShortcutContext.WidgetShortcut
            )
            self.assertIs(shortcut.parent(), self.window.table)

    def test_f5_refreshes_application_list(self) -> None:
        self.controller.load_calls.clear()

        self._key(self.window, Qt.Key.Key_F5)

        self.assertIn(True, self.controller.load_calls)

    def test_f1_opens_help_and_ctrl_comma_opens_settings(self) -> None:
        with (
            patch("gui_qt.HelpDialog.exec", return_value=0) as help_exec,
            patch("gui_qt.SettingsDialog.exec", return_value=0) as settings_exec,
        ):
            self._key(self.window, Qt.Key.Key_F1)
            help_exec.assert_called_once_with()
            settings_exec.assert_not_called()

            self._key(
                self.window,
                Qt.Key.Key_Comma,
                Qt.KeyboardModifier.ControlModifier,
            )
            settings_exec.assert_called_once_with()
            help_exec.assert_called_once_with()

    def test_help_button_sits_left_of_settings(self) -> None:
        button = self.window.help_button
        self.assertEqual(button.objectName(), "helpButton")
        self.assertIn("F1", button.toolTip())
        self.assertFalse(button.icon().isNull())
        self.assertLess(
            button.mapTo(self.window, QPoint(0, 0)).x(),
            self.window.settings_button.mapTo(self.window, QPoint(0, 0)).x(),
        )
        with patch("gui_qt.HelpDialog.exec", return_value=0) as help_exec:
            button.click()
            self.application.processEvents()
        help_exec.assert_called_once_with()

    def test_help_dialog_shows_full_hotkey_list(self) -> None:
        dialog = HelpDialog()
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.windowTitle(), "Справка")
        self.assertEqual(dialog.browser.objectName(), "helpBrowser")
        self.assertEqual(dialog.topics_list.count(), 6)
        self.assertIn(
            "Начало работы", dialog.browser.toPlainText()
        )
        dialog.topics_list.setCurrentRow(dialog.topics_list.count() - 1)
        self.application.processEvents()
        text = dialog.browser.toPlainText()
        self.assertIn("Горячие клавиши", text)
        for sequence, description in HOTKEY_ENTRIES:
            self.assertIn(sequence, text)
            self.assertIn(description, text)
        self.assertEqual(dialog.close_button.text(), "Закрыть")

    def test_hotkeys_are_in_help_with_keycaps(self) -> None:
        dialog = HelpDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.topics_list.setCurrentRow(dialog.topics_list.count() - 1)
        self.application.processEvents()
        key_caps = dialog.browser.findChildren(QLabel, "hotkeyKey")
        self.assertTrue(key_caps)
        descriptions = [
            label.text()
            for label in dialog.browser.findChildren(
                QLabel, "hotkeyDescription"
            )
        ]
        self.assertEqual(
            descriptions, [description for _seq, description in HOTKEY_ENTRIES]
        )
        self.assertNotIn("hotkeys", dialog._settings_pages if hasattr(dialog, "_settings_pages") else {})

    def test_help_and_settings_follow_language_switch(self) -> None:
        import gui_qt
        import i18n

        i18n.set_language("en")
        gui_qt.refresh_texts()
        try:
            self.assertIn("Keyboard shortcuts", gui_qt.help_html())
            self.assertIn(
                "Launch checked applications (START)",
                gui_qt.help_html(),
            )
            dialog = HelpDialog()
            try:
                self.assertEqual(dialog.windowTitle(), "Help")
                self.assertIn(
                    "Getting started", dialog.browser.toPlainText()
                )
                dialog.topics_list.setCurrentRow(
                    dialog.topics_list.count() - 1
                )
                self.application.processEvents()
                self.assertIn(
                    "Open settings", dialog.browser.toPlainText()
                )
            finally:
                dialog.deleteLater()
        finally:
            i18n.set_language("ru")
            gui_qt.refresh_texts()

    def test_picker_escape_clears_search_then_closes(self) -> None:
        picker = ProfileAppPickerDialog(APPS, title="Приложения")
        self.addCleanup(picker.deleteLater)
        picker.show()
        self.application.processEvents()

        picker.search_edit.setText("one")
        self._key(picker.search_edit, Qt.Key.Key_Escape)
        self.assertEqual(picker.search_edit.text(), "")
        self.assertTrue(picker.isVisible())

        self._key(picker.search_edit, Qt.Key.Key_Escape)
        self.assertEqual(picker.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(picker.isVisible())

    def test_picker_space_toggles_current_row_and_ctrl_f_focuses_search(
        self,
    ) -> None:
        picker = ProfileAppPickerDialog(APPS, title="Приложения")
        self.addCleanup(picker.deleteLater)
        picker.resize(780, 440)
        picker.show()
        picker.activateWindow()
        self.application.processEvents()

        model = picker.model
        row = next(
            index
            for index in range(model.rowCount())
            if model.app_at(index).id == "one"
        )
        point = picker.table.visualRect(
            model.index(row, PROFILE_TABLE_NAME)
        ).center()
        QTest.mouseClick(
            picker.table.viewport(), Qt.MouseButton.LeftButton, pos=point
        )
        self.application.processEvents()
        self.assertTrue(model.is_checked("one"))
        self.assertEqual(picker.count_label.text(), "Выбрано: 1")

        picker.table.setFocus()
        self._key(picker.table, Qt.Key.Key_Space)
        self.assertFalse(model.is_checked("one"))
        self.assertEqual(picker.count_label.text(), "Выбрано: 0")
        self._key(picker.table, Qt.Key.Key_Space)
        self.assertTrue(model.is_checked("one"))

        picker.table.setFocus()
        self._key(
            picker,
            Qt.Key.Key_F,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.assertTrue(picker.search_edit.hasFocus())

    def test_picker_enter_confirms_via_default_button(self) -> None:
        picker = ProfileAppPickerDialog(APPS, title="Приложения")
        self.addCleanup(picker.deleteLater)
        picker.show()
        picker.activateWindow()
        self.application.processEvents()
        picker.model.set_checked("one", True)
        picker.table.setFocus()
        self._key(picker.table, Qt.Key.Key_Return)
        self.assertEqual(picker.result(), QDialog.DialogCode.Accepted)

    def test_profile_name_edit_ctrl_z_does_not_touch_main_history(
        self,
    ) -> None:
        snapshot = StatusSnapshot(
            ("one",),
            {
                "one": {
                    "favorite": True,
                    "hidden": False,
                    "locked": False,
                    "run_as_admin": False,
                }
            },
            frozenset({"one"}),
            changed=True,
        )
        self.window._push_history(snapshot)
        self.assertTrue(self.window.history_back.isEnabled())

        dialog = ProfileEditorDialog(APPS, parent=self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        dialog.activateWindow()
        dialog.name_edit.setFocus()
        self.application.processEvents()
        QTest.keyClicks(dialog.name_edit, "abc")
        self.assertEqual(dialog.name_edit.text(), "abc")

        self._key(
            dialog.name_edit,
            Qt.Key.Key_Z,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.assertEqual(dialog.name_edit.text(), "")
        self.assertEqual(self.controller.restored, [])
        self.assertTrue(self.window.history_back.isEnabled())

    def test_window_shortcuts_do_not_fire_in_active_dialog(self) -> None:
        dialog = SettingsDialog(self.controller.ui_settings(), self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        dialog.activateWindow()
        self.application.processEvents()
        with (
            patch("gui_qt.HelpDialog.exec", return_value=0) as help_exec,
            patch("gui_qt.SettingsDialog.exec", return_value=0) as settings_exec,
        ):
            self._key(dialog, Qt.Key.Key_F1)
            self._key(
                dialog,
                Qt.Key.Key_Comma,
                Qt.KeyboardModifier.ControlModifier,
            )
        help_exec.assert_not_called()
        settings_exec.assert_not_called()


class LauncherTrayTest(QtTestCase):
    """18.5a: трей, его меню, закрытие в трей и настройки лаунчера."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(APPS)
        self.window: App | None = None

    def tearDown(self) -> None:
        if self.window is not None:
            self.window._quitting = True
            self.window.close()
            self.window.deleteLater()
        self.application.processEvents()

    def _create_window(
        self, *, tray: bool = True, manage_system: bool = False
    ) -> App:
        with patch(
            "gui_qt.QSystemTrayIcon.isSystemTrayAvailable",
            return_value=tray,
        ):
            window = App(self.controller, manage_system=manage_system)
        self.window = window
        return window

    def test_tray_menu_matches_requested_layout_and_runs_profile(self) -> None:
        profile = self.controller.save_profile("Игры", ["one"])
        assert profile is not None
        window = self._create_window()
        self.assertIsNotNone(window.tray_icon)
        assert window.tray_icon is not None
        self.assertFalse(window.tray_icon.icon().isNull())
        self.assertIn(QSize(16, 16), window.tray_icon.icon().availableSizes())
        self.assertIn(QSize(32, 32), window.tray_icon.icon().availableSizes())

        menu = window._tray_menu
        assert menu is not None
        texts = [
            action.text()
            for action in menu.actions()
            if not action.isSeparator()
        ]
        self.assertEqual(
            texts,
            [
                "Открыть",
                "Профили",
                "Настройки",
                "Справка",
                "Сообщить об ошибке",
                "Выход",
            ],
        )
        separators = [
            index
            for index, action in enumerate(menu.actions())
            if action.isSeparator()
        ]
        self.assertEqual(separators, [1, 3, 5, 8])

        profiles_menu = window._tray_profiles_menu
        assert profiles_menu is not None
        profile_actions = [
            action
            for action in profiles_menu.actions()
            if not action.isSeparator()
        ]
        self.assertEqual([action.text() for action in profile_actions], ["Игры"])
        self.assertFalse(profile_actions[0].icon().isNull())
        profile_actions[0].trigger()
        self.application.processEvents()
        self.assertEqual(self.controller.profile_runs, [profile.id])

        self.controller.profiles = []
        window._populate_tray_profiles(profiles_menu)
        empty = profiles_menu.actions()[0]
        self.assertEqual(empty.text(), "Нет профилей")
        self.assertFalse(empty.isEnabled())

    def test_tray_exit_is_deferred_until_menu_closes(self) -> None:
        window = self._create_window()
        menu = window._tray_menu
        assert menu is not None
        exit_action = [
            action for action in menu.actions() if not action.isSeparator()
        ][-1]
        self.assertEqual(exit_action.text(), "Выход")
        with patch("gui_qt.QTimer.singleShot") as single_shot:
            exit_action.trigger()
        self.assertFalse(window._quitting)
        single_shot.assert_called_once()
        delay, callback = single_shot.call_args[0]
        self.assertEqual(delay, 0)
        self.assertEqual(callback, window._quit_application)

    def test_quit_survives_shutdown_error(self) -> None:
        window = self._create_window()
        with (
            patch.object(
                window, "_shutdown_launcher", side_effect=RuntimeError("boom")
            ),
            patch.object(window, "close") as close,
            patch("gui_qt.QApplication.quit") as quit_app,
            patch("gui_qt.LOG.exception") as log_exception,
        ):
            window._quit_application()
        self.assertTrue(window._quitting)
        close.assert_called_once()
        quit_app.assert_called_once()
        log_exception.assert_called_once()

    def test_settings_create_shortcut_button_reports_result(self) -> None:
        window = self._create_window()
        dialog = SettingsDialog(
            window.controller.ui_settings(),
            window,
            launcher=window.controller.launcher_settings(),
        )
        try:
            emitted: list[bool] = []
            dialog.create_shortcut_requested.connect(
                lambda: emitted.append(True)
            )
            dialog.create_shortcut_button.click()
            self.assertEqual(emitted, [True])
            self.assertTrue(dialog.shortcut_status.isHidden())

            target = Path(tempfile.gettempdir()) / "AppDeck.lnk"
            with patch(
                "gui_qt.shortcut.create_desktop_shortcut",
                return_value=target,
            ) as create:
                window._on_create_shortcut(dialog)
            create.assert_called_once()
            self.assertIn(str(target), dialog.shortcut_status.text())
            self.assertEqual(
                dialog.shortcut_status.property("severity"), "success"
            )
            self.assertFalse(dialog.shortcut_status.isHidden())
            messages = [
                message for _time, message, _level in window._log_entries
            ]
            self.assertTrue(any(str(target) in message for message in messages))

            with patch(
                "gui_qt.shortcut.create_desktop_shortcut",
                side_effect=shortcut.ShortcutError("denied"),
            ):
                window._on_create_shortcut(dialog)
            self.assertIn("denied", dialog.shortcut_status.text())
            self.assertEqual(
                dialog.shortcut_status.property("severity"), "error"
            )
            messages = [
                message for _time, message, _level in window._log_entries
            ]
            self.assertTrue(any("denied" in message for message in messages))
        finally:
            dialog.deleteLater()

    def test_open_hide_action_toggles_window(self) -> None:
        window = self._create_window()
        window.show()
        self.application.processEvents()
        action = window._tray_open_action
        assert action is not None
        self.assertEqual(action.text(), "Свернуть")

        action.trigger()
        self.application.processEvents()
        self.assertFalse(window.isVisible())
        self.assertEqual(action.text(), "Открыть")

        action.trigger()
        self.application.processEvents()
        self.assertTrue(window.isVisible())
        self.assertEqual(action.text(), "Свернуть")

    def test_close_to_tray_hides_window_and_shows_hint_once(self) -> None:
        self.controller.launcher["close_to_tray"] = True
        with patch(
            "gui_qt.QSystemTrayIcon.isSystemTrayAvailable",
            return_value=True,
        ):
            window = self._create_window()
            window.show()
            self.application.processEvents()
            assert window.tray_icon is not None
            with patch.object(window.tray_icon, "showMessage") as message:
                window.close()
                self.application.processEvents()
                self.assertFalse(window.isVisible())
                self.assertTrue(window._tray_hint_shown)
                self.assertTrue(self.controller.launcher["tray_hint_shown"])
                message.assert_called_once()
                window._show_window()
                self.application.processEvents()
                self.assertTrue(window.isVisible())
                self.assertFalse(window.isMinimized())
                window.close()
                self.application.processEvents()
                self.assertFalse(window.isVisible())
                message.assert_called_once()

    def test_tray_hint_is_not_shown_in_next_session(self) -> None:
        self.controller.launcher["close_to_tray"] = True
        self.controller.launcher["tray_hint_shown"] = True
        with patch(
            "gui_qt.QSystemTrayIcon.isSystemTrayAvailable",
            return_value=True,
        ):
            window = self._create_window()
            window.show()
            self.application.processEvents()
            assert window.tray_icon is not None
            with patch.object(window.tray_icon, "showMessage") as message:
                window.close()
                self.application.processEvents()
                self.assertFalse(window.isVisible())
                message.assert_not_called()

    def test_without_tray_close_works_and_start_minimized_is_off(self) -> None:
        self.controller.launcher["close_to_tray"] = True
        self.controller.launcher["start_minimized"] = True
        window = self._create_window(tray=False)
        self.assertIsNone(window.tray_icon)
        self.assertFalse(window.starts_minimized)
        window.show()
        self.application.processEvents()
        window.close()
        self.application.processEvents()
        self.assertTrue(window._quitting)
        self.assertFalse(window.isVisible())

    def test_start_minimized_requires_tray(self) -> None:
        self.controller.launcher["start_minimized"] = True
        window = self._create_window()
        self.assertTrue(window.starts_minimized)

    def test_settings_launcher_switches_emit_and_revert_on_failure(self) -> None:
        self.controller.launcher["close_to_tray"] = True
        self.controller.launcher["global_hotkey"] = False
        with patch(
            "gui_qt.autostart.sync_registered", return_value=True
        ):
            window = self._create_window(tray=False, manage_system=True)
        dialog = SettingsDialog(
            self.controller.ui_settings(),
            window,
            launcher=self.controller.launcher_settings(),
        )
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.close_to_tray_checkbox.isChecked())
        self.assertFalse(dialog.global_hotkey_checkbox.isChecked())

        events: list[tuple[str, bool]] = []
        dialog.launcher_setting_changed.connect(
            lambda key, value: events.append((key, value))
        )
        dialog.close_to_tray_checkbox.setChecked(False)
        self.assertEqual(events, [("close_to_tray", False)])

        window._on_launcher_setting_changed(
            "start_minimized", True, dialog
        )
        self.assertTrue(self.controller.launcher["start_minimized"])
        self.assertEqual(self.controller.saved, 1)

        with patch(
            "gui_qt.autostart.set_registered", return_value=False
        ) as setter:
            window._on_launcher_setting_changed("autostart", True, dialog)
        setter.assert_called_once_with(True)
        self.assertFalse(self.controller.launcher["autostart"])
        with patch(
            "gui_qt.autostart.set_registered", return_value=True
        ) as setter:
            dialog.autostart_checkbox.setChecked(True)
            window._on_launcher_setting_changed(
                "autostart", True, dialog
            )
        setter.assert_called_once_with(True)
        self.assertTrue(self.controller.launcher["autostart"])

        with (
            patch(
                "hotkey.register_global_hotkey", return_value=False
            ),
            patch("hotkey.unregister_global_hotkey", return_value=True),
        ):
            window._on_launcher_setting_changed(
                "global_hotkey", True, dialog
            )
        self.assertFalse(self.controller.launcher["global_hotkey"])
        self.assertFalse(dialog.global_hotkey_checkbox.isChecked())

        with (
            patch("hotkey.register_global_hotkey", return_value=True),
            patch("hotkey.unregister_global_hotkey", return_value=True),
        ):
            window._on_launcher_setting_changed(
                "global_hotkey", True, dialog
            )
            self.assertTrue(self.controller.launcher["global_hotkey"])
            self.assertIsNotNone(window._hotkey_filter)
            window._on_launcher_setting_changed(
                "global_hotkey", False, dialog
            )
        self.assertFalse(self.controller.launcher["global_hotkey"])
        self.assertIsNone(window._hotkey_filter)

    def test_startup_respects_task_manager_disabled_autostart(self) -> None:
        self.controller.launcher["autostart"] = True
        self.controller.launcher["global_hotkey"] = False
        with (
            patch("gui_qt.autostart.is_startup_disabled", return_value=True),
            patch(
                "gui_qt.autostart.sync_registered", return_value=True
            ) as sync,
        ):
            self._create_window(tray=False, manage_system=True)
        self.assertFalse(self.controller.launcher["autostart"])
        sync.assert_called_once_with(False)

    def test_opening_settings_syncs_autostart_with_task_manager(self) -> None:
        self.controller.launcher["global_hotkey"] = False
        with patch(
            "gui_qt.autostart.sync_registered", return_value=True
        ):
            window = self._create_window(tray=False, manage_system=True)
        with (
            patch("gui_qt.autostart.is_enabled", return_value=True),
            patch("gui_qt.SettingsDialog") as dialog_class,
        ):
            dialog_class.return_value.exec.return_value = 0
            window._on_settings()
        self.assertTrue(self.controller.launcher["autostart"])

        with patch("gui_qt.autostart.is_enabled", return_value=False):
            window._refresh_autostart_from_system()
        self.assertFalse(self.controller.launcher["autostart"])


class LocalizationTest(QtTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def tearDown(self) -> None:
        import i18n
        import gui_qt

        i18n.set_language("ru")
        gui_qt.refresh_texts()

    def test_settings_language_combo_emits_and_shows_hint(self) -> None:
        dialog = SettingsDialog({"language": "ru"})
        self.addCleanup(dialog.deleteLater)
        emitted: list[str] = []
        dialog.language_changed.connect(emitted.append)
        self.assertEqual(dialog.language_combo.currentData(), "ru")
        self.assertIn("перезапуска", dialog.language_hint.text())
        index = dialog.language_combo.findData("en")
        dialog.language_combo.setCurrentIndex(index)
        zh_index = dialog.language_combo.findData("zh")
        self.assertGreaterEqual(zh_index, 0)
        dialog.language_combo.setCurrentIndex(zh_index)
        self.assertEqual(emitted, ["en", "zh"])

    def test_language_setting_saves_and_logs_restart_hint(self) -> None:
        import gui_qt

        class FakeController:
            def __init__(self) -> None:
                self.saved: list[tuple[str, str]] = []

            def set_ui_setting(self, key: str, value: str) -> bool:
                self.saved.append((key, value))
                return True

        class FakeApp:
            def __init__(self) -> None:
                self.controller = FakeController()
                self.logs: list[str] = []

            def _log(self, message: str) -> None:
                self.logs.append(message)

        app = FakeApp()
        gui_qt.App._on_language_changed(app, "en")
        self.assertEqual(app.controller.saved, [("language", "en")])
        self.assertTrue(any("перезапуска" in line for line in app.logs))

    def test_refresh_texts_switches_headers_and_back(self) -> None:
        import i18n
        import gui_qt

        i18n.set_language("en")
        gui_qt.refresh_texts()
        self.assertEqual(gui_qt.HEADERS[0], "Select")
        self.assertEqual(gui_qt.FILTER_DEFINITIONS[0][1], "All")
        sample = [AppInfo(id="a", name="A", target="C:/A.exe"), AppInfo(id="b", name="B", target="C:/B.exe")]
        self.assertIn("Launch selected", gui_qt.mass_row_actions(sample, set())[0].tooltip)
        i18n.set_language("ru")
        gui_qt.refresh_texts()
        self.assertEqual(gui_qt.HEADERS[0], "Выбор")


class DialogSkeletonTest(QtTestCase):
    """18d-A: ToggleSwitch, inline-валидация, Tab-порядок и Esc/Enter."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_toggle_switch_toggles_by_click_and_space(self) -> None:
        switch = ToggleSwitch(checked=False)
        self.assertEqual(switch.size().width(), 36)
        self.assertEqual(switch.size().height(), 19)
        self.assertTrue(switch.isCheckable())
        events: list[bool] = []
        switch.toggled.connect(events.append)
        QTest.mouseClick(switch, Qt.MouseButton.LeftButton)
        self.assertTrue(switch.isChecked())
        switch.setFocus()
        QTest.keyClick(switch, Qt.Key.Key_Space)
        self.assertFalse(switch.isChecked())
        self.assertEqual(events, [True, False])
        self.assertFalse(switch.grab().toImage().isNull())

    def test_settings_use_toggle_switches(self) -> None:
        dialog = SettingsDialog(
            {"show_path": True, "show_checkboxes": False},
            security={"allow_close_system_protected": True},
            scan_sources={"registry": False},
        )
        try:
            self.assertIsInstance(dialog.show_path_checkbox, ToggleSwitch)
            self.assertIsInstance(dialog.show_checkboxes_checkbox, ToggleSwitch)
            self.assertIsInstance(
                dialog.allow_protected_close_checkbox, ToggleSwitch
            )
            self.assertIsInstance(
                dialog.scan_source_checkboxes["shortcuts"], ToggleSwitch
            )
            self.assertTrue(dialog.show_path_checkbox.isChecked())
            self.assertFalse(dialog.show_checkboxes_checkbox.isChecked())
            self.assertTrue(dialog.allow_protected_close_checkbox.isChecked())
            self.assertFalse(dialog.scan_source_checkboxes["registry"].isChecked())
        finally:
            dialog.deleteLater()

    def test_popups_use_b2_style(self) -> None:
        dialog = SettingsDialog({"theme": "dark"})
        try:
            self.assertIsInstance(dialog.theme_combo, StyledComboBox)
            self.assertIsInstance(dialog.language_combo, StyledComboBox)
            self.assertIsNotNone(dialog.theme_combo.itemDelegate())
        finally:
            dialog.deleteLater()
        menu = style_popup_menu(QMenu())
        self.assertTrue(
            menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        )
        menu.deleteLater()
        dialog = SettingsDialog({"theme": "dark"})
        dialog.theme_combo.showPopup()
        try:
            container = dialog.theme_combo.view().window()
            self.assertTrue(
                container.testAttribute(
                    Qt.WidgetAttribute.WA_TranslucentBackground
                )
            )
            self.assertFalse(container.mask().isEmpty())
        finally:
            dialog.theme_combo.hidePopup()
            dialog.deleteLater()

    def test_combo_popup_opens_below_field_aligned_by_left_edge(self) -> None:
        dialog = SettingsDialog({"theme": "dark"})
        try:
            dialog.show()
            self.application.processEvents()
            combo = dialog.theme_combo
            combo.showPopup()
            self.application.processEvents()
            container = combo.view().window()
            combo_top_left = combo.mapToGlobal(QPoint(0, 0))
            container_top_left = container.mapToGlobal(QPoint(0, 0))
            self.assertEqual(container_top_left.x(), combo_top_left.x())
            self.assertGreaterEqual(
                container_top_left.y(),
                combo_top_left.y() + combo.height(),
            )
            self.assertEqual(container.width(), combo.width())
            self.assertFalse(container.mask().isEmpty())
            combo.hidePopup()
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_info_bar_shows_and_dismisses(self) -> None:
        bar = InfoBar()
        try:
            bar.show_message("Готово", "success", timeout_ms=0)
            self.assertFalse(bar.isHidden())
            self.assertEqual(bar.severity, "success")
            self.assertEqual(bar.label.text(), "Готово")
            bar.close_button.click()
            self.assertTrue(bar.isHidden())
        finally:
            bar.deleteLater()

    def test_main_table_hides_horizontal_scrollbar_when_columns_fit(self) -> None:
        controller = FakeController(
            [
                AppInfo(id=f"a{i}", name=f"App {i}", target="C:/A.exe")
                for i in range(40)
            ]
        )
        controller.settings["ui"] = {
            "theme": "dark",
            "accent": "mono",
            "show_checkboxes": True,
            "show_path": True,
            "column_widths_custom": True,
        }
        window = App(controller)
        try:
            window.resize(1280, 720)
            window._apply_filter()
            window.show()
            self.application.processEvents()
            table = window.table
            self.assertTrue(table.verticalScrollBar().isVisible())
            table.setColumnWidth(COLUMN_CHECK, 50)
            table.setColumnWidth(COLUMN_STATUS, 120)
            table.setColumnWidth(COLUMN_NAME, 320)
            remaining = table.viewport().width() - (50 + 120 + 320) - 10
            table.setColumnWidth(COLUMN_PATH, remaining)
            self.application.processEvents()
            self.assertEqual(
                table.horizontalHeader().length(),
                table.viewport().width(),
            )
            self.assertFalse(table.horizontalScrollBar().isVisible())
            self.assertTrue(table.verticalScrollBar().isVisible())
        finally:
            window.close()
            window.deleteLater()

    def test_accent_is_dropdown_and_emits(self) -> None:
        dialog = SettingsDialog({"theme": "dark", "accent": "mono"})
        try:
            self.assertIsInstance(dialog.accent_combo, StyledComboBox)
            self.assertEqual(dialog.accent_combo.count(), 5)
            self.assertEqual(dialog.accent_combo.currentData(), "mono")
            events: list[str] = []
            dialog.accent_changed.connect(events.append)
            index = dialog.accent_combo.findData("copper")
            dialog.accent_combo.setCurrentIndex(index)
            self.assertEqual(events, ["copper"])
            dialog.sync_ui_settings({"theme": "dark", "accent": "sage"})
            self.assertEqual(dialog.accent_combo.currentData(), "sage")
            self.assertEqual(events, ["copper"])
        finally:
            dialog.deleteLater()

    def test_settings_have_b2_tabs(self) -> None:
        dialog = SettingsDialog({"theme": "dark"})
        try:
            tabs = dialog.tabs
            titles = [tabs.tabText(i) for i in range(tabs.count())]
            self.assertEqual(
                titles,
                [
                    "Общие",
                    "Внешний вид",
                    "Поиск приложений",
                    "Защита",
                    "Трей и уведомления",
                    "О программе",
                ],
            )
            self.assertEqual(
                list(dialog._settings_pages),
                [
                    "general",
                    "appearance",
                    "scan",
                    "security",
                    "tray",
                    "about",
                ],
            )
            for index in range(tabs.count()):
                tabs.setCurrentIndex(index)
                self.application.processEvents()
                self.assertIsNotNone(tabs.currentWidget())
            self.assertTrue(
                dialog._settings_pages["general"].parentWidget().isAncestorOf(
                    dialog.show_path_checkbox
                )
            )
            self.assertTrue(
                dialog._settings_pages["appearance"].parentWidget().isAncestorOf(
                    dialog.theme_combo
                )
            )
        finally:
            dialog.deleteLater()

    def test_report_dialog_builds_and_copies_report(self) -> None:
        import gui_qt

        dialog = ReportDialog(log_lines=["[10:00:00] Ошибка: тест"])
        try:
            self.assertIsInstance(dialog.type_combo, StyledComboBox)
            self.assertTrue(dialog.github_button.isEnabled())
            self.assertIn("github.com", gui_qt.BUG_REPORT_URL)
            self.assertIn(
                "журнала", dialog.composition_label.text()
            )
            dialog._copy_report()
            self.assertFalse(dialog.error_label.isHidden())
            self.assertTrue(
                bool(dialog.description_edit.property("invalid"))
            )
            dialog.description_edit.setPlainText("Не запускается")
            dialog.steps_edit.setPlainText("1. Отметить\n2. СТАРТ")
            self.assertTrue(dialog.error_label.isHidden())
            dialog.include_system_switch.setChecked(True)
            dialog.include_log_switch.setChecked(True)
            report = dialog.build_report()
            self.assertIn("Ошибка", report)
            self.assertIn("Не запускается", report)
            self.assertIn("Python:", report)
            self.assertIn("PySide6:", report)
            self.assertIn("[10:00:00] Ошибка: тест", report)
            dialog._copy_report()
            self.assertEqual(
                QApplication.clipboard().text(), report
            )
            self.assertFalse(dialog.info_bar.isHidden())
            self.assertEqual(dialog.info_bar.severity, "success")
            dialog.include_system_switch.setChecked(False)
            dialog.include_log_switch.setChecked(False)
            self.assertIn(
                "только тип", dialog.composition_label.text()
            )
        finally:
            dialog.deleteLater()

    def test_bug_button_opens_report_dialog(self) -> None:
        controller = FakeController(
            [AppInfo(id="a0", name="A", target="C:/A.exe")]
        )
        window = App(controller)
        try:
            window._log("Ошибка: пример")
            with patch(
                "gui_qt.ReportDialog"
            ) as report_cls:
                instance = report_cls.return_value
                window._on_bug_report()
            report_cls.assert_called_once()
            self.assertIn(
                "[", report_cls.call_args.kwargs["log_lines"][0]
            )
            self.assertIn(
                "Ошибка: пример",
                report_cls.call_args.kwargs["log_lines"][0],
            )
            instance.exec.assert_called_once_with()
            self.assertEqual(window.bug_button.objectName(), "bugButton")
            self.assertFalse(window.bug_button.icon().isNull())
        finally:
            window.close()
            window.deleteLater()

    def test_log_levels_and_clear(self) -> None:
        controller = FakeController(
            [AppInfo(id="a0", name="A", target="C:/A.exe")]
        )
        window = App(controller)
        try:
            window._log("Запущено: Блокнот")
            window._log("Ошибка: тест")
            self.assertEqual(
                [entry[2] for entry in window._log_entries],
                ["success", "error"],
            )
            self.assertFalse(window.log_clear_button.isHidden())
            window.log_clear_button.click()
            self.assertTrue(window._log_entries == [])
            self.assertEqual(window.log_text.toPlainText(), "")
        finally:
            window.close()
            window.deleteLater()

    def test_profile_name_error_is_inline_and_clears(self) -> None:
        dialog = ProfileEditorDialog(
            [AppInfo(id="a", name="A", target="C:/A.exe")]
        )
        try:
            dialog._on_save_clicked()
            self.assertFalse(dialog.error_label.isHidden())
            self.assertTrue(bool(dialog.name_edit.property("invalid")))
            dialog.name_edit.setText("Новый")
            self.assertTrue(dialog.error_label.isHidden())
            self.assertFalse(bool(dialog.name_edit.property("invalid")))
        finally:
            dialog.deleteLater()

    def test_profile_editor_escape_and_enter(self) -> None:
        saved: list[str] = []

        def on_save(
            profile_id: str | None,
            name: str,
            launch: list[str],
            close: list[str],
            mode: str,
            color: str,
        ) -> object:
            saved.append(name)
            return object()

        dialog = ProfileEditorDialog(
            [AppInfo(id="a", name="A", target="C:/A.exe")],
            on_save=on_save,
        )
        dialog.show()
        try:
            self.application.processEvents()
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
            self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        finally:
            dialog.close()
            dialog.deleteLater()

        dialog = ProfileEditorDialog(
            [AppInfo(id="a", name="A", target="C:/A.exe")],
            on_save=on_save,
        )
        dialog.name_edit.setText("Игра")
        dialog.show()
        try:
            self.application.processEvents()
            QTest.keyClick(dialog, Qt.Key.Key_Return)
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(saved, ["Игра"])
        finally:
            dialog.close()
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
