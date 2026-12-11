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

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeySequence, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QFrame,
    QHeaderView,
    QLineEdit,
    QMessageBox,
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
    ManualAppError,
    StatusSnapshot,
)
from gui_qt import (  # noqa: E402
    ACTION_ICON_SIZE,
    ACTION_SPACING,
    ALL_GROUP_KEY,
    APP_ROLE,
    BUSY_ROLE,
    CHECK_BOX_LEFT,
    CHECK_BOX_SIZE,
    COLUMN_CHECK,
    COLUMN_NAME,
    COLUMN_PATH,
    COLUMN_STATUS,
    COMMAND_PLAQUE_HEIGHT,
    GRID_LINE,
    HEADERS,
    MORE_BUTTON_WIDTH,
    RUNNING_ROLE,
    SELECTED_ROLE,
    ICON_DISABLED,
    ICON_FAVORITE,
    ICON_TEXT,
    App,
    AppTableModel,
    AppTableView,
    HISTORY_LIMIT,
    RunningAppsDialog,
    SettingsDialog,
    action_icon_color,
    app_row_actions,
    app_status_actions,
    app_status_text,
    icon_column_width,
    mass_row_actions,
    plan_preview_html,
    refresh_age_text,
    refresh_tooltip,
    status_aggregate,
)
from ui.widgets import PLAQUE_HEIGHT, ROUND_BUTTON_SIZE  # noqa: E402


class FakeController:
    """Минимальный контроллер для offscreen-проверок представления."""

    def __init__(self, apps: list[AppInfo]) -> None:
        self.apps = apps
        self.selected_ids: set[str] = set()
        self.busy = False
        self.events: queue.Queue[Any] = queue.Queue()
        self.settings: dict[str, Any] = {"warning_shown": True}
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

    def start(self) -> bool:
        return False

    def visible_apps(self, query: str = "") -> list[AppInfo]:
        normalized = (query or "").strip().casefold()
        if not normalized:
            return list(self.apps)
        return [
            app
            for app in self.apps
            if normalized in app.name.casefold()
            or normalized in (app.original_name or "").casefold()
        ]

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
            if app.id in ids and not (key == "locked" and app.protected)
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

    def toggle(self, app_id: str) -> bool:
        if self.busy:
            return False
        if app_id in self.selected_ids:
            self.selected_ids.remove(app_id)
        else:
            self.selected_ids.add(app_id)
        return True

    def selected_count(self, app_ids: Iterable[str] | None = None) -> int:
        if app_ids is None:
            return len(self.selected_ids)
        return sum(1 for app_id in app_ids if app_id in self.selected_ids)

    def select_all(self, app_ids: Iterable[str]) -> bool:
        self.selected_ids.update(app_ids)
        return True

    def clear_all(self, app_ids: Iterable[str]) -> bool:
        self.selected_ids.difference_update(app_ids)
        return True

    def load_apps(self, force: bool = False) -> bool:
        return False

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

    def plan_preview(self, _running: object = None) -> PlanPreview | None:
        if self.busy:
            return None
        return self.plan

    def run(self) -> bool:
        self.runs += 1
        return False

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
            "show_log": ui.get("show_log", True),
            "show_plan": ui.get("show_plan", True),
            "show_path": ui.get("show_path", False),
            "show_checkboxes": ui.get("show_checkboxes", True),
            "column_widths": {
                "check": widths.get("check", 44),
                "status": widths.get("status", 148),
                "name": widths.get("name", 320),
                "path": widths.get("path", 300),
            },
            "collapsed_groups": {
                key: bool(
                    (ui.get("collapsed_groups") or {}).get(
                        key, key == "hidden"
                    )
                )
                for key in (
                    "all",
                    "running",
                    "favorite",
                    "other",
                    "system",
                    "hidden",
                )
            },
            "geometry": ui.get("geometry", ""),
            "body_splitter_sizes": list(
                ui.get("body_splitter_sizes") or []
            ),
            "side_splitter_sizes": list(
                ui.get("side_splitter_sizes") or []
            ),
        }

    def set_ui_setting(self, key: str, value: Any) -> bool:
        if key in (
            "show_log",
            "show_plan",
            "show_path",
            "show_checkboxes",
        ):
            if not isinstance(value, bool):
                return False
        elif key in ("column_widths", "collapsed_groups"):
            if not isinstance(value, dict):
                return False
        elif key == "geometry":
            if not isinstance(value, str):
                return False
        elif key in ("body_splitter_sizes", "side_splitter_sizes"):
            if not isinstance(value, list):
                return False
        else:
            return False
        ui = self.settings.setdefault("ui", {})
        ui[key] = value
        self.saved += 1
        return True

    def save_settings(self) -> bool:
        self.saved += 1
        return True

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


class GuiQtTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.controller = FakeController(APPS)
        self.window = App(self.controller)  # type: ignore[arg-type]

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def test_window_builds_with_hidden_path_column(self) -> None:
        self.assertEqual(self.window.windowTitle(), "App Opener")
        self.assertTrue(self.window.table.isColumnHidden(COLUMN_PATH))
        self.assertEqual(self.window.model.rowCount(), 0)

    def test_close_only_result_logs_not_running(self) -> None:
        self.window._on_result(
            OperationResult(skipped=["Блокнот"], close_only=True)
        )

        self.assertIn(
            "Не запущено: Блокнот", self.window.log_text.toPlainText()
        )

    def test_filter_fills_model_and_search_narrows_it(self) -> None:
        self.window._apply_filter()

        # «Все» и «Пользовательские»: по заголовку и строке.
        self.assertEqual(self.window.model.rowCount(), 4)
        self.assertEqual(self.window.visible_ids, ["one", "two"])
        self.assertEqual(self.window.model.group_at(0).key, "all")
        self.assertEqual(self.window.model.group_at(1).key, "other")

        self.window.search_edit.setText("блок")
        self.assertEqual(self.window.model.rowCount(), 3)
        row = self.window.model.app_row("one")
        assert row is not None
        self.assertEqual(
            self.window.model.data(self.window.model.index(row, COLUMN_NAME)),
            "Блокнот",
        )
        self.assertEqual(self.window.model.group_at(1).key, "other")

        self.window.search_edit.clear()
        self.assertEqual(self.window.model.rowCount(), 4)
        self.assertTrue(self.window.table.empty_label.isHidden())

    def test_empty_search_shows_hint(self) -> None:
        self.window._apply_filter()
        self.assertTrue(self.window.table.empty_label.isHidden())

        self.window.search_edit.setText("нет такого приложения")
        self.assertEqual(self.window.model.rowCount(), 0)
        self.assertFalse(self.window.table.empty_label.isHidden())
        self.assertIn(
            "Ничего не найдено",
            self.window.table.empty_label.text(),
        )

        self.window.search_edit.clear()
        self.assertEqual(self.window.model.rowCount(), 4)
        self.assertTrue(self.window.table.empty_label.isHidden())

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

        with patch.object(QMessageBox, "information") as info:
            self.window._on_start()

        info.assert_called_once()
        self.assertEqual(self.controller.runs, 0)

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
            app_status_text(app, True), "запущено ★ скрыто 🔒 админ"
        )
        self.assertEqual(
            app_status_text(app, False), "★ скрыто 🔒 админ"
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
            statuses["locked"].tooltip, "Защищено: снять нельзя"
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
        ), patch("gui_qt.QMessageBox.information") as information:
            self.window._on_add_app()

        self.assertEqual(self.controller.manual_adds, [])
        information.assert_called_once()
        self.assertIn("уже есть", information.call_args.args[2])

    def test_manual_add_shows_controller_error(self) -> None:
        target = r"C:\Tools\Broken.exe"
        with patch(
            "gui_qt.QFileDialog.getOpenFileName", return_value=(target, "")
        ), patch.object(
            self.controller,
            "add_manual_app",
            side_effect=ManualAppError("Файл не найден"),
        ), patch("gui_qt.QMessageBox.critical") as critical:
            self.window._on_add_app()

        critical.assert_called_once()
        self.assertIn("Файл не найден", critical.call_args.args[2])

    def test_add_running_with_empty_list_shows_info(self) -> None:
        with patch("gui_qt.QMessageBox.information") as information:
            self.window._on_add_running()
        information.assert_called_once()
        self.assertIn("не найдено", information.call_args.args[2])

    def test_refresh_button_is_round_icon_only(self) -> None:
        button = self.window.refresh_button

        self.assertEqual(button.text(), "")
        self.assertEqual(button.objectName(), "roundIconButton")
        self.assertFalse(button.icon().isNull())
        self.assertIn("Обновить список", button.toolTip())
        self.assertFalse(hasattr(self.window, "refresh_label"))
        self.assertFalse(hasattr(self.window, "refresh_timer"))

    def test_refresh_tooltip_uses_controller_timestamp(self) -> None:
        self.controller.last_refresh_at = datetime.now(timezone.utc)
        self.window._update_refresh_tooltip()

        tip = self.window.refresh_button.toolTip()
        self.assertIn("Обновлено только что", tip)
        self.assertIn("Обновлено:", tip)

    def test_selected_count_is_a_badge(self) -> None:
        self.window._apply_filter()
        self.controller.selected_ids.add("one")
        self.window._update_counts()

        self.assertEqual(self.window.selected_caption.text(), "Выбрано")
        self.assertEqual(self.window.selected_count.text(), "1")
        self.assertFalse(self.window.selected_count.isHidden())

    def test_command_bar_controls_share_one_height(self) -> None:
        self.assertEqual(self.window.search_edit.height(), PLAQUE_HEIGHT)
        self.assertEqual(self.window.settings_button.height(), PLAQUE_HEIGHT)
        self.assertEqual(self.window.history_back.height(), ROUND_BUTTON_SIZE)
        plaque = self.window.findChild(QFrame, "iconPlaque")
        self.assertIsNotNone(plaque)
        self.assertEqual(plaque.height(), PLAQUE_HEIGHT)

    def test_command_pills_live_in_one_plaque(self) -> None:
        plaque = self.window.findChild(QFrame, "commandPlaque")

        self.assertIsNotNone(plaque)
        self.assertEqual(plaque.height(), COMMAND_PLAQUE_HEIGHT)
        self.assertEqual(self.window.start_button.objectName(), "primaryPill")
        self.assertEqual(self.window.stop_button.objectName(), "ghostPill")
        for button in (
            self.window.start_button,
            self.window.stop_button,
            self.window.clear_selection_button,
        ):
            self.assertIs(button.parent(), plaque)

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

    def test_click_on_plan_clears_search_focus(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.window.search_edit.setFocus()
        self.application.processEvents()
        self.assertTrue(self.window.search_edit.hasFocus())

        QTest.mouseClick(
            self.window.plan_view.viewport(),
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

    def test_log_is_visible_by_default(self) -> None:
        self.assertFalse(self.window.log_box.isHidden())

    def test_log_is_hidden_when_setting_disabled(self) -> None:
        self.controller.settings["ui"] = {"show_log": False}
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)

        self.assertTrue(window.log_box.isHidden())

    def test_setting_change_hides_and_shows_log(self) -> None:
        self.window.show()
        self.application.processEvents()

        self.window._on_setting_changed("show_log", False)

        self.assertTrue(self.window.log_box.isHidden())
        self.assertFalse(self.controller.ui_settings()["show_log"])
        self.assertEqual(self.controller.saved, 1)

        self.window._on_setting_changed("show_log", True)

        self.assertFalse(self.window.log_box.isHidden())
        self.assertTrue(self.controller.ui_settings()["show_log"])

    def test_show_plan_setting_hides_panel_and_log_fills(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.application.processEvents()

        self.window._on_setting_changed("show_plan", False)
        self.application.processEvents()

        self.assertTrue(self.window.plan_box.isHidden())
        self.assertFalse(self.window.log_box.isHidden())
        self.assertFalse(self.window.side_splitter.isHidden())
        self.assertEqual(self.window.side_splitter.sizes()[0], 0)

        self.window._on_setting_changed("show_plan", True)
        self.application.processEvents()

        self.assertFalse(self.window.plan_box.isHidden())
        self.assertFalse(self.window.log_box.isHidden())
        self.assertGreater(self.window.side_splitter.sizes()[0], 0)

    def test_show_log_false_makes_plan_fill(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.application.processEvents()

        self.window._on_setting_changed("show_log", False)
        self.application.processEvents()

        self.assertFalse(self.window.plan_box.isHidden())
        self.assertTrue(self.window.log_box.isHidden())
        self.assertFalse(self.window.side_splitter.isHidden())
        self.assertEqual(self.window.side_splitter.sizes()[1], 0)

    def test_both_panels_hidden_collapses_side_column(self) -> None:
        self.window.show()
        self.window._apply_filter()
        self.application.processEvents()

        self.window._on_setting_changed("show_plan", False)
        self.window._on_setting_changed("show_log", False)
        self.application.processEvents()

        self.assertTrue(self.window.side_splitter.isHidden())
        table_width = self.window.table.width()

        self.window._on_setting_changed("show_plan", True)
        self.application.processEvents()

        self.assertFalse(self.window.side_splitter.isHidden())
        self.assertGreater(self.window.side_splitter.width(), 0)
        self.assertLess(self.window.table.width(), table_width)

    def test_failed_setting_change_is_logged(self) -> None:
        with patch.object(
            self.controller, "set_ui_setting", return_value=False
        ):
            self.window._on_setting_changed("show_log", False)

        self.assertFalse(self.window.log_box.isHidden())
        self.assertIn("Не удалось сохранить", self.window.log_text.toPlainText())

    def test_settings_dialog_shows_state_and_emits_changes(self) -> None:
        dialog = SettingsDialog({"show_log": False}, self.window)
        self.addCleanup(dialog.deleteLater)

        self.assertFalse(dialog.show_log_checkbox.isChecked())

        emitted: list[tuple[str, bool]] = []
        dialog.setting_changed.connect(
            lambda key, value: emitted.append((key, value))
        )
        dialog.show_log_checkbox.setChecked(True)

        self.assertEqual(emitted, [("show_log", True)])

    def test_settings_dialog_closes_without_extra_save(self) -> None:
        dialog = SettingsDialog({"show_log": True}, self.window)
        self.addCleanup(dialog.deleteLater)

        dialog.show_log_checkbox.setChecked(False)
        dialog.close_button.click()

        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.controller.saved, 0)

    def test_show_path_setting_reveals_column(self) -> None:
        self.assertTrue(self.window.table.isColumnHidden(COLUMN_PATH))

        self.window._on_setting_changed("show_path", True)

        self.assertFalse(self.window.table.isColumnHidden(COLUMN_PATH))
        self.assertTrue(self.controller.ui_settings()["show_path"])

        self.window._on_setting_changed("show_path", False)

        self.assertTrue(self.window.table.isColumnHidden(COLUMN_PATH))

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

    def test_settings_dialog_emits_plan_toggle(self) -> None:
        dialog = SettingsDialog({"show_plan": True}, self.window)
        self.addCleanup(dialog.deleteLater)

        emitted: list[tuple[str, bool]] = []
        dialog.setting_changed.connect(
            lambda key, value: emitted.append((key, value))
        )
        dialog.show_plan_checkbox.setChecked(False)

        self.assertEqual(emitted, [("show_plan", False)])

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
        body = self.window.body_splitter
        # Таблица занимает всю ширину окна за вычетом правой колонки.
        self.assertEqual(table.width(), body.sizes()[0])
        self.assertGreater(self.window.side_splitter.width(), 0)
        width = table.width()

        self.window.resize(1200, 500)
        self.application.processEvents()

        self.assertGreater(table.width(), width)
        self.assertEqual(table.width(), body.sizes()[0])

    def test_columns_have_starting_widths(self) -> None:
        self.window._on_setting_changed("show_path", True)
        table = self.window.table

        self.assertEqual(table.columnWidth(COLUMN_CHECK), 44)
        self.assertEqual(table.columnWidth(COLUMN_STATUS), 148)
        self.assertEqual(table.columnWidth(COLUMN_NAME), 320)
        self.assertEqual(table.columnWidth(COLUMN_PATH), 300)

    def test_saved_column_widths_are_applied_and_saved(self) -> None:
        self.controller.settings["ui"] = {
            "show_path": True,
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

    def test_old_action_widths_are_dropped(self) -> None:
        self.controller.settings["ui"] = {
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
            COLUMN_CHECK: "Выбор",
            COLUMN_STATUS: "Состояние",
            COLUMN_NAME: "Приложение",
            COLUMN_PATH: "Путь",
        }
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
            "Расположение файла",
        )

    def test_cell_tooltips_are_short_column_hints(self) -> None:
        model = self.window.model
        model.set_apps(APPS)

        expected = {
            COLUMN_STATUS: "Активные статусы; клик по иконке меняет состояние",
            COLUMN_NAME: "Название приложения (F2 — переименовать; «•••» справа — действия)",
            COLUMN_PATH: "Расположение файла",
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

    def test_row_menu_matches_more_column_actions(self) -> None:
        self.window._apply_filter()
        menu = self.window._row_menu(APPS[0])
        self.addCleanup(menu.deleteLater)

        keys = [
            action.data()
            for action in menu.actions()
            if not action.isSeparator()
        ]
        self.assertEqual(
            keys, [item.key for item in app_row_actions(APPS[0], False)]
        )


class SelectionAndHistoryTest(unittest.TestCase):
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
        self.assertTrue(header.isSeparator())
        self.assertEqual(header.text(), "Выделенные приложения: 2")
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
        self.assertEqual(menu.actions()[0].text(), "Альфа")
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
            self._point("a"),
        )
        self.assertEqual(self.controller.selected_ids, {"a"})

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
            self._point("p"),
        )
        self.application.processEvents()

        self.assertEqual(
            self.controller.selected_ids, {"a", "b", "p"}
        )

    def test_geometry_and_splitter_sizes_are_saved_on_close(self) -> None:
        self.window.resize(912, 640)
        self.window.body_splitter.setSizes([520, 340])
        self.window.side_splitter.setSizes([250, 250])
        self.application.processEvents()
        expected_body = self.window.body_splitter.sizes()
        expected_side = self.window.side_splitter.sizes()

        self.window.close()

        ui = self.controller.settings["ui"]
        self.assertTrue(ui["geometry"])
        self.assertEqual(ui["body_splitter_sizes"], expected_body)
        self.assertEqual(ui["side_splitter_sizes"], expected_side)

    def test_saved_geometry_is_restored(self) -> None:
        # Offscreen-экран 800×600: окно шире него Qt подрежет при восстановлении.
        self.window.resize(760, 560)
        self.window.body_splitter.setSizes([480, 260])
        self.window.side_splitter.setSizes([180, 180])
        self.application.processEvents()
        expected_body = self.window.body_splitter.sizes()
        expected_side = self.window.side_splitter.sizes()
        self.window.close()
        saved = dict(self.controller.settings["ui"])

        second_controller = FakeController(list(self.apps))
        second_controller.settings["ui"] = dict(saved)
        second = App(second_controller)  # type: ignore[arg-type]
        self.application.processEvents()

        self.assertEqual(second.size().width(), 760)
        # Ширина правой колонки сохраняется точно, таблица забирает
        # остальное место. Пропорция «проверка / журнал» сохраняется,
        # а не пиксели: сплиттер пересчитывает её под высоту окна.
        self.assertEqual(second.body_splitter.sizes()[1], expected_body[1])
        plan_height, log_height = second.side_splitter.sizes()
        self.assertEqual(plan_height, log_height)
        self.assertEqual(saved["body_splitter_sizes"], expected_body)
        self.assertEqual(saved["side_splitter_sizes"], expected_side)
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


class PlanPanelTest(unittest.TestCase):
    """Правая панель «При следующем ПУСКЕ»."""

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
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 620)
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _preview(self, *, empty: bool = False) -> PlanPreview:
        alpha = self.controller.apps[0]
        return PlanPreview(
            start=PlanOverview(
                to_launch=[alpha],
                rows=[
                    PlannedAction(alpha.id, alpha.name, "launch"),
                ],
                empty_selection=empty,
            ),
            stop=StopOverview(to_close=[alpha]),
        )

    def _text(self) -> str:
        return self.window.plan_view.toPlainText()

    def test_panel_has_title_and_empty_selection_warning(self) -> None:
        self.controller.plan = PlanPreview(
            start=PlanOverview(empty_selection=True),
            stop=StopOverview(),
        )
        self.window._update_plan_panel()

        self.assertEqual(self.window.plan_box.title(), "Проверка")
        text = self._text()
        self.assertIn("Ничего не выбрано", text)
        self.assertIn("Откроется", text)
        self.assertIn("Закроется", text)
        self.assertEqual(text.count("ничего"), 2)

    def test_both_scenarios_are_rendered(self) -> None:
        self.controller.plan = self._preview()
        self.window._update_plan_panel()

        text = self._text()
        self.assertIn("При нажатии на ПУСК", text)
        self.assertIn("При нажатии на СТОП", text)
        self.assertIn("Откроется: 1", text)
        self.assertEqual(text.count("Закроется: 1"), 1)
        self.assertEqual(text.count("Альфа"), 2)
        self.assertNotIn("Ничего не выбрано", text)

    def test_stop_section_uses_stop_plan(self) -> None:
        self.controller.plan = self._preview()
        self.window._update_plan_panel()

        stop_block = self._text().split("При нажатии на СТОП", 1)[1]
        self.assertIn("Альфа", stop_block)
        self.assertNotIn("Бета", stop_block)

    def test_names_are_html_escaped(self) -> None:
        dangerous = AppInfo(
            id="bad",
            name="<b>Опасное</b>",
            target=EXISTING_TARGET,
        )
        preview = PlanPreview(
            start=PlanOverview(to_launch=[dangerous]),
            stop=StopOverview(to_close=[dangerous]),
        )

        markup = plan_preview_html(preview)

        self.assertIn("&lt;b&gt;Опасное&lt;/b&gt;", markup)
        self.assertNotIn("<b>Опасное</b>", markup)

    def test_busy_freezes_panel_contents(self) -> None:
        self.controller.plan = self._preview()
        self.window._update_plan_panel()
        frozen = self._text()

        self.controller.plan = PlanPreview(
            start=PlanOverview(
                to_launch=[
                    AppInfo(id="x", name="Гамма", target=EXISTING_TARGET)
                ]
            )
        )
        self.controller.busy = True
        self.window._update_plan_panel()

        self.assertEqual(self._text(), frozen)

    def test_selection_change_schedules_debounced_update(self) -> None:
        self.window.plan_timer.stop()
        self.window._update_counts()

        self.assertTrue(self.window.plan_timer.isActive())
        self.assertTrue(self.window.plan_timer.isSingleShot())
        self.assertEqual(self.window.plan_timer.interval(), 275)

    def test_right_column_has_equal_panels_aligned_with_table(self) -> None:
        self.window.show()
        self.application.processEvents()

        side = self.window.side_splitter
        self.assertIs(side.widget(0), self.window.plan_box)
        self.assertIs(side.widget(1), self.window.log_box)
        plan_height, log_height = side.sizes()
        self.assertLessEqual(abs(plan_height - log_height), 2)
        # Верх панели проверки совпадает с верхом таблицы.
        self.assertEqual(
            self.window.plan_box.mapTo(self.window, QPoint(0, 0)).y(),
            self.window.table.mapTo(self.window, QPoint(0, 0)).y(),
        )

    def test_splitter_sizes_are_saved_and_restored(self) -> None:
        self.window.body_splitter.setSizes([700, 240])
        self.window.side_splitter.setSizes([200, 300])
        self.application.processEvents()
        expected_body = self.window.body_splitter.sizes()
        expected_side = self.window.side_splitter.sizes()

        self.window.close()

        ui = self.controller.settings["ui"]
        self.assertEqual(ui["body_splitter_sizes"], expected_body)
        self.assertEqual(ui["side_splitter_sizes"], expected_side)
        saved = dict(ui)

        second_controller = FakeController(list(self.controller.apps))
        second_controller.settings["ui"] = dict(saved)
        second = App(second_controller)  # type: ignore[arg-type]
        self.application.processEvents()

        self.assertEqual(second.body_splitter.sizes()[1], expected_body[1])
        expected_ratio = expected_side[0] / sum(expected_side)
        actual_ratio = second.side_splitter.sizes()[0] / sum(
            second.side_splitter.sizes()
        )
        self.assertAlmostEqual(actual_ratio, expected_ratio, delta=0.02)
        second.close()
        second.deleteLater()


class GroupingTest(unittest.TestCase):
    """Группы: порядок, счётчики, сворачивание и выбор видимых."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.apps = [
            AppInfo(
                id="fav",
                name="Избранное",
                target=r"C:\fav.exe",
                favorite=True,
            ),
            AppInfo(id="run", name="Запущенное", target=r"C:\run.exe"),
            AppInfo(
                id="prot",
                name="Защищённое",
                target=r"C:\prot.exe",
                protected=True,
            ),
            AppInfo(
                id="sys",
                name="Системное",
                target=r"C:\sys.exe",
                system=True,
            ),
            AppInfo(id="plain", name="Пользовательское", target=r"C:\plain.exe"),
            AppInfo(
                id="hid",
                name="Скрытое",
                target=r"C:\hid.exe",
                hidden=True,
            ),
        ]
        self.controller = FakeController(self.apps)
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1000, 500)
        self.window.model.set_running({"run"})
        self.window._apply_filter()
        self.window.show()
        self.application.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.window.deleteLater()

    def _headers(self):
        model = self.window.model
        return [
            header
            for row in range(model.rowCount())
            if (header := model.group_at(row)) is not None
        ]

    def _group_of(self, app_id: str) -> str | None:
        model = self.window.model
        row = model.app_row(app_id)
        if row is None:
            return None
        for number in range(row, -1, -1):
            header = model.group_at(number)
            if header is not None:
                return header.key
        return None

    def test_groups_are_ordered_with_counters(self) -> None:
        headers = self._headers()

        self.assertEqual(
            [header.key for header in headers],
            ["all", "running", "favorite", "other", "system", "hidden"],
        )
        self.assertEqual(
            [header.text for header in headers],
            [
                "Все (6)",
                "Запущенные (1)",
                "Избранное (1)",
                "Пользовательские (2)",
                "Системные (1)",
                "Скрытые (1)",
            ],
        )
        self.assertEqual(self._group_of("fav"), "favorite")
        self.assertEqual(self._group_of("run"), "running")
        # Отдельной группы защищённых больше нет.
        self.assertEqual(self._group_of("prot"), "other")
        self.assertEqual(self._group_of("sys"), "system")
        self.assertEqual(self._group_of("plain"), "other")

    def test_hidden_group_is_collapsed_by_default(self) -> None:
        headers = {header.key: header for header in self._headers()}

        self.assertFalse(headers["other"].collapsed)
        self.assertTrue(headers["hidden"].collapsed)
        self.assertIsNone(self.window.model.app_row("hid"))
        self.assertNotIn("hid", [app.id for app in self.window.model.apps])

    def test_group_click_toggles_and_saves(self) -> None:
        model = self.window.model
        row = next(
            number
            for number in range(model.rowCount())
            if (header := model.group_at(number)) is not None
            and header.key == "other"
        )
        rect = self.window.table.visualRect(model.index(row, 0))
        self.assertFalse(rect.isEmpty())

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        self.application.processEvents()

        self.assertIn("other", self.window.collapsed_groups)
        self.assertIsNone(model.app_row("plain"))
        saved = self.controller.ui_settings()["collapsed_groups"]
        self.assertTrue(saved["other"])
        self.assertTrue(saved["hidden"])
        self.assertFalse(saved["favorite"])

        self.window._on_group_toggled("hidden")

        self.assertNotIn("hidden", self.window.collapsed_groups)
        self.assertIsNotNone(model.app_row("hid"))

    def test_empty_groups_are_not_shown(self) -> None:
        controller = FakeController([APPS[0]])
        window = App(controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)
        window._apply_filter()

        headers = [
            header
            for row in range(window.model.rowCount())
            if (header := window.model.group_at(row)) is not None
        ]
        self.assertEqual([header.key for header in headers], ["all", "other"])
        self.assertEqual(headers[0].text, "Все (1)")
        self.assertEqual(headers[1].text, "Пользовательские (1)")

    def test_group_header_is_not_selectable(self) -> None:
        model = self.window.model
        header_row = next(
            number
            for number in range(model.rowCount())
            if model.group_at(number) is not None
        )
        index = model.index(header_row, COLUMN_NAME)

        self.assertFalse(
            bool(model.flags(index) & Qt.ItemFlag.ItemIsSelectable)
        )
        self.assertIsNone(model.data(index, SELECTED_ROLE))
        self.assertIsNone(model.data(index, APP_ROLE))

    def test_all_checkbox_selects_every_visible_app(self) -> None:
        self.window._on_group_check_toggled(ALL_GROUP_KEY)

        self.assertEqual(
            self.controller.selected_ids,
            {"fav", "run", "prot", "sys", "plain", "hid"},
        )
        headers = {header.key: header for header in self._headers()}
        self.assertTrue(headers["all"].selected)

        self.window._on_group_check_toggled(ALL_GROUP_KEY)
        self.assertEqual(self.controller.selected_ids, set())

    def test_group_checkbox_selects_only_its_group(self) -> None:
        self.window._on_group_check_toggled("other")

        self.assertEqual(self.controller.selected_ids, {"prot", "plain"})
        headers = {header.key: header for header in self._headers()}
        self.assertTrue(headers["other"].selected)
        self.assertFalse(headers["system"].selected)
        # «Все» объединяет остальные группы, поэтому в нём тоже есть выбор.
        self.assertTrue(headers["all"].selected)

        # Повторное нажатие на включённую галочку снимает выбор группы.
        self.window._on_group_check_toggled("other")
        self.assertEqual(self.controller.selected_ids, set())

    def test_group_checkbox_has_three_states(self) -> None:
        headers = {header.key: header for header in self._headers()}
        self.assertEqual(
            headers["other"].check_state, Qt.CheckState.Unchecked
        )

        self.window._on_row_toggled("plain")
        headers = {header.key: header for header in self._headers()}
        self.assertEqual(
            headers["other"].check_state, Qt.CheckState.PartiallyChecked
        )
        self.assertTrue(headers["other"].partial)
        self.assertEqual(
            headers["all"].check_state, Qt.CheckState.PartiallyChecked
        )

        self.window._on_row_toggled("prot")
        headers = {header.key: header for header in self._headers()}
        self.assertEqual(
            headers["other"].check_state, Qt.CheckState.Checked
        )
        self.assertFalse(headers["other"].partial)

    def test_partial_group_checkbox_click_clears_group(self) -> None:
        self.window._on_row_toggled("plain")
        headers = {header.key: header for header in self._headers()}
        self.assertEqual(
            headers["other"].check_state, Qt.CheckState.PartiallyChecked
        )

        self.window._on_group_check_toggled("other")

        self.assertEqual(self.controller.selected_ids, set())

    def test_row_and_group_checkboxes_share_column(self) -> None:
        model = self.window.model
        group_row = next(
            number
            for number in range(model.rowCount())
            if model.group_at(number) is not None
        )
        group_box = self.window.table.app_delegate.group_check_rect(
            self.window.table.visualRect(model.index(group_row, 0))
        )
        app_row = model.app_row("plain")
        assert app_row is not None
        cell = self.window.table.visualRect(
            model.index(app_row, COLUMN_CHECK)
        )

        self.assertEqual(
            group_box.left(), cell.left() + CHECK_BOX_LEFT
        )
        self.assertEqual(group_box.width(), CHECK_BOX_SIZE)
        self.assertEqual(group_box.height(), CHECK_BOX_SIZE)

    def test_group_checkbox_checked_when_any_app_selected(self) -> None:
        self.window._on_row_toggled("plain")

        headers = {header.key: header for header in self._headers()}
        self.assertTrue(headers["other"].selected)

        self.window._on_row_toggled("plain")
        headers = {header.key: header for header in self._headers()}
        self.assertFalse(headers["other"].selected)

    def test_group_checkbox_click_is_hit_by_checkbox_square(self) -> None:
        model = self.window.model
        row = next(
            number
            for number in range(model.rowCount())
            if (header := model.group_at(number)) is not None
            and header.key == "other"
        )
        index = model.index(row, 0)
        rect = self.window.table.visualRect(index)
        box = self.window.table.app_delegate.group_check_rect(rect)

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            box.center(),
        )
        self.application.processEvents()

        self.assertEqual(self.controller.selected_ids, {"prot", "plain"})
        # Клик по галочке не сворачивает группу.
        self.assertNotIn("other", self.window.collapsed_groups)
        self.assertIsNotNone(model.app_row("plain"))
        self.assertIsNotNone(model.app_row("prot"))

    def test_group_row_click_outside_checkbox_collapses(self) -> None:
        model = self.window.model
        row = next(
            number
            for number in range(model.rowCount())
            if (header := model.group_at(number)) is not None
            and header.key == "other"
        )
        rect = self.window.table.visualRect(model.index(row, 0))

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(rect.right() - 10, rect.center().y()),
        )
        self.application.processEvents()

        self.assertIn("other", self.window.collapsed_groups)
        self.assertEqual(self.controller.selected_ids, set())

    def test_status_change_regroups_on_running_snapshot(self) -> None:
        self.window.model.set_running({"plain"})
        self.window._apply_filter()

        self.assertEqual(self._group_of("plain"), "running")
        self.assertEqual(self._group_of("run"), "other")

    def test_search_expands_groups_without_losing_collapse_state(self) -> None:
        self.window.search_edit.setText("скрыт")

        self.assertIsNotNone(self.window.model.app_row("hid"))
        self.assertIn("hidden", self.window.collapsed_groups)

        self.window.search_edit.clear()

        self.assertIsNone(self.window.model.app_row("hid"))
        self.assertIn("hidden", self.window.collapsed_groups)

    def test_checkbox_survives_move_between_groups(self) -> None:
        self.window._on_row_toggled("plain")
        self.assertIn("plain", self.controller.selected_ids)

        self.window.model.set_running({"plain"})
        self.window._apply_filter()

        row = self.window.model.app_row("plain")
        assert row is not None
        self.assertEqual(self._group_of("plain"), "running")
        self.assertEqual(
            self.window.model.data(
                self.window.model.index(row, COLUMN_CHECK),
                Qt.ItemDataRole.CheckStateRole,
            ),
            Qt.CheckState.Checked,
        )

    def test_checkbox_column_click_toggles_selection(self) -> None:
        """Клик по самому квадрату галочки переключает выбор (баг шага 14)."""

        model = self.window.model
        row = model.app_row("plain")
        assert row is not None
        rect = self.window.table.visualRect(model.index(row, COLUMN_CHECK))

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        self.application.processEvents()
        self.assertIn("plain", self.controller.selected_ids)

        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        self.application.processEvents()
        self.assertNotIn("plain", self.controller.selected_ids)

    def test_drag_over_rows_applies_first_state(self) -> None:
        model = self.window.model
        first = model.app_row("plain")
        second = model.app_row("prot")
        assert first is not None and second is not None

        self._drag(first, second)
        self.assertEqual(self.controller.selected_ids, {"prot", "plain"})

        self._drag(first, second)
        self.assertEqual(self.controller.selected_ids, set())

    def test_drag_covers_rows_skipped_by_fast_mouse(self) -> None:
        """Одно событие движения через несколько строк выбирает весь путь."""

        model = self.window.model
        first = model.app_row("prot")
        last = model.app_row("sys")
        assert first is not None and last is not None
        start = self.window.table.visualRect(
            model.index(first, COLUMN_NAME)
        ).center()
        end = self.window.table.visualRect(
            model.index(last, COLUMN_NAME)
        ).center()

        self.window.table.mousePressEvent(
            self._mouse(
                QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton
            )
        )
        self.window.table.mouseMoveEvent(
            self._mouse(QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton)
        )
        self.application.processEvents()

        self.assertEqual(self.controller.selected_ids, {"prot", "plain", "sys"})

    @staticmethod
    def _mouse(
        kind: QEvent.Type, point: QPoint, button: Qt.MouseButton
    ) -> QMouseEvent:
        buttons = (
            Qt.MouseButton.LeftButton
            if kind != QEvent.Type.MouseButtonRelease
            else Qt.MouseButton.NoButton
        )
        return QMouseEvent(
            kind,
            QPointF(point),
            QPointF(point),
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )

    def _drag(self, first_row: int, second_row: int) -> None:
        table = self.window.table
        model = self.window.model
        start = table.visualRect(model.index(first_row, COLUMN_NAME)).center()
        end = table.visualRect(model.index(second_row, COLUMN_NAME)).center()

        QTest.mousePress(
            table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            start,
        )
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(end),
            QPointF(table.viewport().mapToGlobal(end)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(table.viewport(), move)
        QTest.mouseRelease(
            table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            end,
        )
        self.application.processEvents()


class RowActionsTest(unittest.TestCase):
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
        self.assertEqual(statuses[0].icon, "stop")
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
        self.assertEqual(statuses[0].icon, "eye-off")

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
                "open_location",
                "rename",
            ],
        )
        self.assertEqual(actions[0].icon, "play")
        self.assertEqual(actions[5].icon, "folder")
        for action in actions:
            self.assertIsNone(action.color, action.key)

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

    def test_active_status_leaves_actions(self) -> None:
        app = AppInfo(
            id="x",
            name="X",
            target=r"C:\x.exe",
            favorite=True,
            run_as_admin=True,
        )
        keys = [item.key for item in app_row_actions(app, False)]

        self.assertNotIn("favorite", keys)
        self.assertNotIn("run_as_admin", keys)
        self.assertIn("hidden", keys)

    def test_custom_name_moves_pencil_to_statuses(self) -> None:
        app = AppInfo(
            id="renamed",
            name="Своё имя",
            target=EXISTING_TARGET,
            custom_name="Своё имя",
            original_name="Исходное",
        )

        statuses = app_status_actions(app, False)
        actions = [item.key for item in app_row_actions(app, False)]

        self.assertEqual(statuses[-1].key, "rename")
        self.assertEqual(statuses[-1].icon, "pencil")
        self.assertIsNotNone(statuses[-1].color)
        self.assertNotIn("rename", actions)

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
        self.assertIn("нельзя", statuses["close"].tooltip)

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
        self.assertEqual(actions["launch"].tooltip, "Запустить приложение")
        self.assertEqual(actions["favorite"].tooltip, "Добавить в избранное")
        self.assertEqual(actions["hidden"].tooltip, "Скрыть приложение")
        self.assertEqual(actions["locked"].tooltip, "Защитить от закрытия")
        self.assertEqual(
            actions["run_as_admin"].tooltip,
            "Запускать от имени администратора",
        )
        self.assertEqual(
            actions["open_location"].tooltip, "Открыть расположение файла"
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
            "Снять защиту от закрытия: переключить",
        )

        admin = AppInfo(
            id="a",
            name="A",
            target=r"C:\a.exe",
            run_as_admin=True,
        )
        self.assertEqual(
            app_status_actions(admin, False)[0].tooltip,
            "Запускается от имени администратора: переключить",
        )

        protected = {
            item.key: item for item in app_status_actions(APPS[1], True)
        }
        self.assertEqual(
            protected["close"].tooltip, "Закрыть нельзя: защищено"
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


class RowActionInteractionTest(unittest.TestCase):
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

    def test_active_status_leaves_menu_actions(self) -> None:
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
        self.assertNotIn("favorite", menu_keys)
        self.assertEqual(
            menu_keys,
            [
                "launch",
                "hidden",
                "locked",
                "run_as_admin",
                "open_location",
                "rename",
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
        self.assertIn("apps.json", question.call_args.args[2])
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

        self.assertEqual(color.name(), "#eaf4ff")

    def test_hover_is_painted_across_columns(self) -> None:
        self.window.table.app_delegate.set_hover(
            self._index(COLUMN_STATUS).row(), None
        )
        self.application.processEvents()

        image = self.window.table.viewport().grab().toImage()
        cell = self.window.table.visualRect(self._index(COLUMN_NAME))
        color = image.pixelColor(cell.right() - 4, cell.center().y())

        self.assertEqual(color.name(), "#f4f7f9")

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

    def test_active_pencil_reopens_editor_and_resets_when_empty(self) -> None:
        app = AppInfo(
            id="custom",
            name="Своё",
            target=EXISTING_TARGET,
            custom_name="Своё",
            original_name="Исходное",
        )
        self._open([app])

        self._click("rename", "custom")

        editor = self.window.table.viewport().findChild(QLineEdit)
        self.assertIsNotNone(editor)
        assert editor is not None
        self.assertTrue(editor.isVisible())
        self.assertEqual(self.controller.renames, [])
        self.assertEqual(self.controller.reset_names, [])

        editor.clear()
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.application.processEvents()

        self.assertEqual(self.controller.reset_names, ["custom"])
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
            delegate.sizeHint(option, self._index(COLUMN_CHECK)).width(),
            44,
        )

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

    def test_last_visible_column_has_no_body_separator(self) -> None:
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
                self.assertNotEqual(color.name(), GRID_LINE)

    def test_checkbox_shares_group_column(self) -> None:
        """Галочка строки стоит на вертикали галочек категорий."""

        self.window.table.app_delegate.set_hover(-1, None)
        self.application.processEvents()

        cell = self.window.table.visualRect(self._index(COLUMN_CHECK))
        image = self.window.table.viewport().grab().toImage()
        background = {"#ffffff", "#f4f7f9", GRID_LINE}
        xs: list[int] = []
        ys: list[int] = []
        for y in range(cell.top(), cell.bottom() + 1):
            for x in range(cell.left(), cell.right() + 1):
                if image.pixelColor(x, y).name() not in background:
                    xs.append(x)
                    ys.append(y)

        self.assertTrue(xs)
        self.assertLessEqual(
            abs(min(xs) - (cell.left() + CHECK_BOX_LEFT)), 1.5
        )
        self.assertLessEqual(abs((max(xs) - min(xs) + 1) - CHECK_BOX_SIZE), 2)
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


class RefreshAgeTextTest(unittest.TestCase):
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
        self.assertIn("Обновлено:", tooltip)
        self.assertRegex(tooltip, r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}")
        self.assertEqual(
            refresh_tooltip(None), "Точное время обновления неизвестно."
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


class RunningAppsDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def make_dialog(
        self,
        listed: set[str] | None = None,
        added: list[RunningApplication] | None = None,
        running: list[RunningApplication] | None = None,
    ) -> RunningAppsDialog:
        items = RUNNING if running is None else running
        listed_paths = {
            os.path.normcase(os.path.normpath(path))
            for path in (listed or set())
        }
        added_items = added if added is not None else []

        return RunningAppsDialog(
            None,
            lambda: list(items),
            lambda path, _args: os.path.normcase(os.path.normpath(path))
            in listed_paths,
            lambda applications: added_items.extend(applications),
        )

    def test_reload_marks_listed_rows_and_counts(self) -> None:
        dialog = self.make_dialog(listed={RUNNING[0].exe})
        try:
            self.assertEqual(dialog.table.rowCount(), 2)
            self.assertEqual(dialog.listed_rows, {0})
            self.assertIn("Уже в списке: 1", dialog.count_label.text())
            self.assertEqual(
                dialog.table.item(0, 3).text(), "уже в списке"
            )
        finally:
            dialog.deleteLater()

    def test_reload_picks_up_new_applications(self) -> None:
        running = [RUNNING[0]]
        dialog = self.make_dialog(running=running)
        try:
            self.assertEqual(dialog.table.rowCount(), 1)
            running.append(RUNNING[1])
            self.assertTrue(dialog.reload())
            self.assertEqual(dialog.table.rowCount(), 2)
        finally:
            dialog.deleteLater()

    def test_add_selected_accepts_dialog(self) -> None:
        added: list[RunningApplication] = []
        dialog = self.make_dialog(added=added)
        try:
            dialog.table.selectRow(1)
            dialog._add_selected()
            self.assertEqual([app.name for app in added], ["Chrome"])
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_add_without_selection_shows_info(self) -> None:
        added: list[RunningApplication] = []
        dialog = self.make_dialog(added=added)
        try:
            with patch("gui_qt.QMessageBox.information") as information:
                dialog._add_selected()
            information.assert_called_once()
            self.assertEqual(added, [])
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_add_only_listed_applications_shows_info(self) -> None:
        added: list[RunningApplication] = []
        dialog = self.make_dialog(
            listed={RUNNING[0].exe}, added=added
        )
        try:
            dialog.table.selectRow(0)
            with patch("gui_qt.QMessageBox.information") as information:
                dialog._add_selected()
            information.assert_called_once()
            self.assertIn("уже есть", information.call_args.args[2])
            self.assertEqual(added, [])
        finally:
            dialog.deleteLater()

    def test_double_click_listed_app_shows_info(self) -> None:
        added: list[RunningApplication] = []
        dialog = self.make_dialog(
            listed={RUNNING[0].exe}, added=added
        )
        try:
            with patch("gui_qt.QMessageBox.information") as information:
                dialog._on_double_click(0, 0)
            information.assert_called_once()
            self.assertEqual(added, [])

            dialog._on_double_click(1, 0)
            self.assertEqual([app.name for app in added], ["Chrome"])
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_submit_keeps_dialog_open_on_errors(self) -> None:
        dialog = RunningAppsDialog(
            None,
            lambda: list(RUNNING),
            lambda _path, _args: False,
            lambda _applications: ["Chrome: уже есть в списке."],
        )
        try:
            dialog.table.selectRow(1)
            with patch("gui_qt.QMessageBox.warning") as warning:
                dialog._add_selected()
            warning.assert_called_once()
            self.assertIn("Chrome", warning.call_args.args[2])
            self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def test_f5_shortcut_reloads(self) -> None:
        dialog = self.make_dialog()
        try:
            self.assertEqual(dialog.reload_shortcut.key(), QKeySequence("F5"))
            self.assertTrue(dialog.reload_shortcut.isEnabled())
        finally:
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
