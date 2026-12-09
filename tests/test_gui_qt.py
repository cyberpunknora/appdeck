from __future__ import annotations

import os
import queue
import sys
import tempfile
import unittest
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
    QHeaderView,
    QLineEdit,
    QMessageBox,
)

from app_control import (  # noqa: E402
    AppInfo,
    OperationResult,
    ProcessSnapshot,
    RunningApplication,
)
from controller import AppController, ControllerEvent, ManualAppError  # noqa: E402
from gui_qt import (  # noqa: E402
    ACTION_ICON_SIZE,
    ACTION_SPACING,
    APP_ROLE,
    BUSY_ROLE,
    COLUMN_ACTIONS,
    COLUMN_CHECK,
    COLUMN_NAME,
    COLUMN_PATH,
    COLUMN_STATUS,
    RUNNING_ROLE,
    SELECTED_ROLE,
    ICON_DISABLED,
    ICON_FAVORITE,
    ICON_TEXT,
    App,
    AppTableModel,
    AppTableView,
    RunningAppsDialog,
    SettingsDialog,
    action_icon_color,
    app_row_actions,
    app_status_actions,
    app_status_text,
    icon_column_width,
    refresh_age_text,
    refresh_tooltip,
)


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
        self.renames: list[tuple[str, str]] = []
        self.reset_names: list[str] = []
        self.launched: list[str] = []
        self.closed: list[str] = []
        self.removed: list[str] = []
        self.actions_busy: set[str] = set()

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

    def run(self) -> bool:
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
            "show_path": ui.get("show_path", False),
            "show_checkboxes": ui.get("show_checkboxes", True),
            "column_widths": {
                "status": widths.get("status", 148),
                "name": widths.get("name", 320),
                "path": widths.get("path", 300),
            },
        }

    def set_ui_setting(self, key: str, value: Any) -> bool:
        if key in ("show_log", "show_path", "show_checkboxes"):
            if not isinstance(value, bool):
                return False
        elif key == "column_widths":
            if not isinstance(value, dict):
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

    def test_filter_fills_model_and_search_narrows_it(self) -> None:
        self.window._apply_filter()

        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(self.window.visible_ids, ["one", "two"])

        self.window.search_edit.setText("блок")
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertEqual(self.window.model.data(self.window.model.index(0, 2)), "Блокнот")

        self.window.search_edit.clear()
        self.assertEqual(self.window.model.rowCount(), 2)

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

        index = self.window.model.index(0, COLUMN_CHECK)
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

            index = window.model.index(0, COLUMN_CHECK)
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

    def test_table_has_no_custom_context_menu(self) -> None:
        self.assertEqual(
            self.window.table.contextMenuPolicy(),
            Qt.ContextMenuPolicy.DefaultContextMenu,
        )
        self.assertFalse(hasattr(self.window, "_context_menu"))

    def test_row_actions_change_statuses(self) -> None:
        self.window._apply_filter()
        self.window._on_row_action("favorite", "one")
        self.window._on_row_action("hidden", "one")
        self.window._on_row_action("locked", "one")
        self.window._on_row_action("run_as_admin", "one")

        self.assertEqual(
            self.controller.status_changes,
            [
                ("one", "favorite", True),
                ("one", "hidden", True),
                ("one", "locked", True),
                ("one", "run_as_admin", True),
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

    def test_rename_goes_through_controller(self) -> None:
        with patch(
            "gui_qt.QInputDialog.getText",
            return_value=("Новое имя", True),
        ):
            self.window._rename_app(APPS[0])

        self.assertEqual(
            self.controller.renames, [("one", "Новое имя")]
        )

    def test_rename_cancel_does_nothing(self) -> None:
        with patch(
            "gui_qt.QInputDialog.getText",
            return_value=("", False),
        ):
            self.window._rename_app(APPS[0])

        self.assertEqual(self.controller.renames, [])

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

    def test_refresh_button_is_icon_only_with_30s_label_timer(self) -> None:
        self.assertEqual(self.window.refresh_button.text(), "")
        self.assertFalse(self.window.refresh_button.icon().isNull())
        self.assertEqual(self.window.refresh_label.text(), "ещё не обновлялось")
        self.assertEqual(self.window.refresh_timer.interval(), 30_000)

    def test_refresh_label_uses_controller_timestamp(self) -> None:
        self.controller.last_refresh_at = datetime.now(timezone.utc)
        self.window._update_refresh_label()

        self.assertEqual(
            self.window.refresh_label.text(), "обновлено только что"
        )
        self.assertIn("Обновлено:", self.window.refresh_label.toolTip())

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

    def test_saved_column_widths_are_applied(self) -> None:
        self.controller.settings["ui"] = {
            "show_path": True,
            "column_widths": {"status": 150, "name": 260, "path": 420},
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)

        header = window.table.horizontalHeader()
        self.assertEqual(
            header.sectionResizeMode(COLUMN_STATUS),
            QHeaderView.ResizeMode.Fixed,
        )
        self.assertEqual(
            header.sectionResizeMode(COLUMN_ACTIONS),
            QHeaderView.ResizeMode.Fixed,
        )
        self.assertEqual(
            header.sectionResizeMode(COLUMN_NAME),
            QHeaderView.ResizeMode.Interactive,
        )
        self.assertEqual(
            header.sectionResizeMode(COLUMN_PATH),
            QHeaderView.ResizeMode.Interactive,
        )
        self.assertFalse(header.stretchLastSection())
        self.assertFalse(window.table.isColumnHidden(COLUMN_PATH))
        self.assertEqual(window.table.columnWidth(COLUMN_PATH), 420)

    def test_columns_fill_table_width(self) -> None:
        self.window.show()
        self.application.processEvents()
        header = self.window.table.horizontalHeader()
        viewport = self.window.table.viewport()

        self.assertEqual(header.length(), viewport.width())

        self.window._on_setting_changed("show_path", True)
        self.application.processEvents()

        self.assertEqual(header.length(), viewport.width())

    def test_icon_columns_have_no_headers(self) -> None:
        model = self.window.model

        self.assertEqual(model.headerData(COLUMN_CHECK, Qt.Orientation.Horizontal), "")
        self.assertEqual(model.headerData(COLUMN_STATUS, Qt.Orientation.Horizontal), "")
        self.assertEqual(model.headerData(COLUMN_ACTIONS, Qt.Orientation.Horizontal), "")
        self.assertEqual(
            model.headerData(COLUMN_NAME, Qt.Orientation.Horizontal),
            "Приложение",
        )
        self.assertEqual(
            model.headerData(COLUMN_PATH, Qt.Orientation.Horizontal), "Путь"
        )

    def test_name_path_boundary_moves_room_between_columns(self) -> None:
        self.window._on_setting_changed("show_path", True)
        self.window.show()
        self.application.processEvents()
        table = self.window.table
        name = table.columnWidth(COLUMN_NAME)
        path = table.columnWidth(COLUMN_PATH)
        total = name + path

        self.window._on_section_resized(
            COLUMN_NAME, name, name - 40
        )

        self.assertEqual(table.columnWidth(COLUMN_NAME), name - 40)
        self.assertEqual(table.columnWidth(COLUMN_PATH), path + 40)
        self.assertEqual(
            table.columnWidth(COLUMN_NAME) + table.columnWidth(COLUMN_PATH),
            total,
        )

        self.window._on_section_resized(
            COLUMN_PATH, path + 40, path + 40 - 30
        )

        self.assertEqual(table.columnWidth(COLUMN_NAME), name - 10)
        self.assertEqual(table.columnWidth(COLUMN_PATH), path + 10)

    def test_column_resize_is_saved(self) -> None:
        self.window._on_setting_changed("show_path", True)
        self.window.table.setColumnWidth(COLUMN_PATH, 340)
        self.window._column_save_timer.stop()
        self.window._save_column_widths()

        widths = self.controller.ui_settings()["column_widths"]
        self.assertEqual(widths["path"], 340)
        self.assertEqual(widths["status"], 148)

    def test_hidden_path_width_is_kept(self) -> None:
        self.controller.settings["ui"] = {
            "show_path": True,
            "column_widths": {"status": 110, "name": 320, "path": 380},
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)

        window._on_setting_changed("show_path", False)
        window._column_save_timer.stop()
        window._save_column_widths()

        widths = self.controller.ui_settings()["column_widths"]
        self.assertEqual(widths["status"], 110)
        self.assertEqual(widths["name"], 320)
        self.assertEqual(widths["path"], 380)

    def test_path_column_has_full_target_and_tooltip(self) -> None:
        model = self.window.model
        model.set_apps(APPS)
        index = model.index(0, COLUMN_PATH)

        self.assertEqual(model.data(index), APPS[0].target)
        self.assertEqual(
            model.data(index, Qt.ItemDataRole.ToolTipRole), APPS[0].target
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

    def test_launch_and_close_are_mutually_exclusive(self) -> None:
        stopped = [item.key for item in app_row_actions(APPS[0], False)]
        running = [item.key for item in app_row_actions(APPS[0], True)]
        running_statuses = [
            item.key for item in app_status_actions(APPS[0], True)
        ]

        self.assertIn("launch", stopped)
        self.assertNotIn("launch", running)
        self.assertIn("close", running_statuses)

    def test_protected_app_has_no_lock_or_stop(self) -> None:
        actions = {item.key: item for item in app_row_actions(APPS[1], True)}
        statuses = {item.key: item for item in app_status_actions(APPS[1], True)}

        self.assertTrue(APPS[1].is_protected)
        self.assertNotIn("locked", actions)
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

    def _index(self, column: int, row: int = 0):
        return self.window.model.index(row, column)

    def _rect_in(self, column: int, key: str, row: int = 0):
        for action, rect in self.window.table.app_delegate.action_rects(
            self._index(column, row)
        ):
            if action.key == key:
                return rect
        raise AssertionError(f"нет действия {key} в колонке {column}")

    def _action_rect(self, key: str, row: int = 0):
        for column in (COLUMN_ACTIONS, COLUMN_STATUS):
            try:
                return self._rect_in(column, key, row)
            except AssertionError:
                continue
        raise AssertionError(f"нет действия {key}")

    def _click(self, key: str, row: int = 0) -> None:
        QTest.mouseClick(
            self.window.table.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            self._action_rect(key, row).center(),
        )
        self.application.processEvents()

    def test_icon_rects_fit_their_columns(self) -> None:
        delegate = self.window.table.app_delegate
        status_rects = delegate.action_rects(self._index(COLUMN_STATUS))
        action_rects = delegate.action_rects(self._index(COLUMN_ACTIONS))
        status_cell = self.window.table.visualRect(
            self._index(COLUMN_STATUS)
        )
        actions_cell = self.window.table.visualRect(
            self._index(COLUMN_ACTIONS)
        )

        self.assertEqual(status_rects, [])
        self.assertEqual(len(action_rects), 7)
        self.assertLessEqual(action_rects[-1][1].right(), actions_cell.right())
        self.assertEqual(
            self.window.table.columnWidth(COLUMN_STATUS),
            status_cell.width(),
        )

    def test_hit_testing_finds_icon_and_gap(self) -> None:
        delegate = self.window.table.app_delegate
        index = self._index(COLUMN_ACTIONS)
        favorite = self._rect_in(COLUMN_ACTIONS, "favorite")

        self.assertEqual(
            delegate.action_at(index, favorite.center()).key, "favorite"
        )
        last = delegate.action_rects(index)[-1][1]
        self.assertIsNone(
            delegate.action_at(index, last.center() + QPoint(30, 0))
        )

    def test_click_on_star_toggles_favorite(self) -> None:
        self._click("favorite")

        self.assertEqual(self.controller.status_changes, [("one", "favorite", True)])

    def test_click_on_eye_toggles_hidden(self) -> None:
        self._click("hidden")

        self.assertEqual(self.controller.status_changes, [("one", "hidden", True)])

    def test_click_on_lock_toggles_locked(self) -> None:
        self._click("locked")

        self.assertEqual(self.controller.status_changes, [("one", "locked", True)])

    def test_click_on_shield_toggles_admin(self) -> None:
        self._click("run_as_admin")

        self.assertEqual(
            self.controller.status_changes, [("one", "run_as_admin", True)]
        )

    def test_click_on_play_launches_in_background(self) -> None:
        self._click("launch")

        self.assertEqual(self.controller.launched, ["one"])

    def test_click_on_stop_closes_in_background(self) -> None:
        self.window.model.set_running({"one"})
        self.application.processEvents()

        self._click("close")

        self.assertEqual(self.controller.closed, ["one"])

    def test_click_on_stop_does_nothing_for_protected_app(self) -> None:
        self.window.model.set_running({"two"})
        self.application.processEvents()

        self._click("close", row=1)

        self.assertEqual(self.controller.closed, [])

    def test_click_on_active_status_removes_it(self) -> None:
        favorite_app = AppInfo(
            id="starred",
            name="Starred",
            target=r"C:\starred.exe",
            favorite=True,
        )
        self._open([favorite_app])

        self._click("favorite")

        self.assertEqual(
            self.controller.status_changes, [("starred", "favorite", False)]
        )

    def test_active_status_leaves_action_row(self) -> None:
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
                self._index(COLUMN_STATUS)
            )
        ]
        action_keys = [
            action.key
            for action, _rect in delegate.action_rects(
                self._index(COLUMN_ACTIONS)
            )
        ]

        self.assertEqual(status_keys, ["favorite"])
        self.assertNotIn("favorite", action_keys)
        self.assertEqual(
            action_keys,
            [
                "launch",
                "hidden",
                "locked",
                "run_as_admin",
                "open_location",
                "rename",
            ],
        )

    def test_busy_row_blocks_actions(self) -> None:
        self.window.model.set_app_busy("one", True)
        self.application.processEvents()

        self._click("favorite")

        self.assertEqual(self.controller.status_changes, [])

    def test_global_busy_blocks_actions(self) -> None:
        self.controller.busy = True

        self._click("favorite")

        self.assertEqual(self.controller.status_changes, [])

    def test_hover_tracks_row_and_action(self) -> None:
        point = self._action_rect("favorite").center()
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(point),
            QPointF(self.window.table.viewport().mapToGlobal(point)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.window.table.mouseMoveEvent(event)

        self.assertEqual(self.window.table.app_delegate.hover_row, 0)
        self.assertEqual(
            self.window.table.app_delegate.hover_action, "favorite"
        )

        self.window.table.leaveEvent(QEvent(QEvent.Type.Leave))

        self.assertEqual(self.window.table.app_delegate.hover_row, -1)

    def test_actions_column_tooltip(self) -> None:
        delegate = self.window.table.app_delegate
        index = self._index(COLUMN_ACTIONS)
        action = delegate.action_at(
            index, self._rect_in(COLUMN_ACTIONS, "launch").center()
        )

        self.assertEqual(action.tooltip, "Запустить приложение")

    def test_paint_with_hover_does_not_fail(self) -> None:
        self.window.table.app_delegate.set_hover(0, "favorite")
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
            self._click("remove")

        self.assertEqual(question.call_count, 1)
        self.assertIn("apps.json", question.call_args.args[2])
        self.assertEqual(self.controller.removed, ["manual"])

    def test_manual_trash_can_be_cancelled(self) -> None:
        self._open([MANUAL_APP])
        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            self._click("remove")

        self.assertEqual(self.controller.removed, [])

    def test_f2_shortcut_starts_rename(self) -> None:
        self.window.table.setCurrentIndex(self._index(COLUMN_STATUS))
        self.window.table.setFocus()

        with patch(
            "gui_qt.QInputDialog.getText", return_value=("Новое имя", True)
        ) as dialog:
            QTest.keyClick(self.window.table, Qt.Key.Key_F2)
            self.application.processEvents()

        self.assertEqual(dialog.call_count, 1)
        self.assertEqual(self.controller.renames, [("one", "Новое имя")])

    def test_escape_from_rename_keeps_name(self) -> None:
        self.window.table.setCurrentIndex(self._index(COLUMN_STATUS))

        with patch("gui_qt.QInputDialog.getText", return_value=("", False)):
            QTest.keyClick(self.window.table, Qt.Key.Key_F2)
            self.application.processEvents()

        self.assertEqual(self.controller.renames, [])

    def test_delete_shortcut_removes_manual_app(self) -> None:
        self._open([MANUAL_APP])
        self.window.table.setCurrentIndex(self._index(COLUMN_STATUS))
        self.window.table.setFocus()

        with patch(
            "gui_qt.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            QTest.keyClick(self.window.table, Qt.Key.Key_Delete)
            self.application.processEvents()

        self.assertEqual(self.controller.removed, ["manual"])

    def _click_cell(self, row: int, column: int) -> None:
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
        self._click_cell(0, COLUMN_NAME)

        self.assertIn("one", self.controller.selected_ids)
        self.assertTrue(
            bool(
                self.window.model.data(
                    self.window.model.index(0, COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

        self._click_cell(0, COLUMN_NAME)

        self.assertNotIn("one", self.controller.selected_ids)
        self.assertFalse(
            bool(
                self.window.model.data(
                    self.window.model.index(0, COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

    def test_row_click_works_with_hidden_checkbox_column(self) -> None:
        self.window._on_setting_changed("show_checkboxes", False)
        self.assertTrue(self.window.table.isColumnHidden(COLUMN_CHECK))

        self._click_cell(0, COLUMN_NAME)

        self.assertIn("one", self.controller.selected_ids)
        self.assertTrue(
            bool(
                self.window.model.data(
                    self.window.model.index(0, COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

    def test_checkbox_click_selects_whole_row(self) -> None:
        self._click_cell(0, COLUMN_CHECK)

        self.assertIn("one", self.controller.selected_ids)
        self.assertTrue(
            bool(
                self.window.model.data(
                    self.window.model.index(0, COLUMN_NAME), SELECTED_ROLE
                )
            )
        )

    def test_action_click_does_not_toggle_selection(self) -> None:
        self._click("favorite")

        self.assertEqual(self.controller.selected_ids, set())
        self.assertEqual(
            self.controller.status_changes, [("one", "favorite", True)]
        )

    def test_selected_row_is_painted_across_columns(self) -> None:
        self._click_cell(0, COLUMN_NAME)
        self.window.table.app_delegate.set_hover(-1, None)
        self.application.processEvents()

        image = self.window.table.viewport().grab().toImage()
        cell = self.window.table.visualRect(
            self.window.model.index(0, COLUMN_NAME)
        )
        color = image.pixelColor(cell.right() - 4, cell.center().y())

        self.assertEqual(color.name(), "#eaf4ff")

    def test_hover_is_painted_across_columns(self) -> None:
        self.window.table.app_delegate.set_hover(0, None)
        self.application.processEvents()

        image = self.window.table.viewport().grab().toImage()
        cell = self.window.table.visualRect(
            self.window.model.index(0, COLUMN_NAME)
        )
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
        index = self.window.model.index(0, COLUMN_STATUS)
        rects = self.window.table.app_delegate.action_rects(index)

        self.assertEqual(
            [action.key for action, _rect in rects],
            ["favorite", "locked", "run_as_admin"],
        )
        cell = self.window.table.visualRect(index)
        middle = (rects[0][1].left() + rects[-1][1].right()) / 2
        self.assertLessEqual(abs(middle - cell.center().x()), 2)

    def test_actions_are_left_aligned_and_always_visible(self) -> None:
        self.window.table.app_delegate.set_hover(-1, None)
        self.application.processEvents()
        index = self.window.model.index(0, COLUMN_ACTIONS)

        rects = self.window.table.app_delegate.action_rects(index)
        cell = self.window.table.visualRect(index)

        self.assertEqual(
            [action.key for action, _rect in rects],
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
        self.assertLessEqual(abs(rects[0][1].left() - cell.left()), 6)

    def test_icon_columns_fit_longest_cell(self) -> None:
        app = AppInfo(
            id="active",
            name="Active",
            target=EXISTING_TARGET,
            favorite=True,
            locked=True,
            run_as_admin=True,
            source="manual",
        )
        self._open([app])
        self.application.processEvents()

        status_width = self.window.table.columnWidth(COLUMN_STATUS)
        actions_width = self.window.table.columnWidth(COLUMN_ACTIONS)
        expected_status = len(app_status_actions(app, False))
        expected_actions = len(app_row_actions(app, False))

        self.assertEqual(
            status_width, icon_column_width(expected_status)
        )
        self.assertEqual(
            actions_width, icon_column_width(expected_actions)
        )
        self.assertEqual(expected_status, 3)
        self.assertEqual(expected_actions, 4)
        header = self.window.table.horizontalHeader()
        self.assertEqual(
            header.sectionResizeMode(COLUMN_STATUS),
            QHeaderView.ResizeMode.Fixed,
        )
        self.assertEqual(
            header.sectionResizeMode(COLUMN_ACTIONS),
            QHeaderView.ResizeMode.Fixed,
        )

    def _selected_rows(self) -> set[int]:
        model = self.window.model
        return {
            row
            for row in range(model.rowCount())
            if bool(model.data(model.index(row, COLUMN_NAME), SELECTED_ROLE))
        }

    def test_multiselect_highlight_matches_selection(self) -> None:
        self._click_cell(0, COLUMN_NAME)
        self._click_cell(1, COLUMN_NAME)

        self.assertEqual(self.controller.selected_ids, {"one", "two"})
        self.assertEqual(self._selected_rows(), {0, 1})

        self._click_cell(0, COLUMN_NAME)

        self.assertEqual(self.controller.selected_ids, {"two"})
        self.assertEqual(self._selected_rows(), {1})

    def test_selection_survives_many_quick_clicks(self) -> None:
        apps = [
            AppInfo(id=f"a{n}", name=f"App {n}", target=rf"C:\a{n}.exe")
            for n in range(12)
        ]
        self._open(apps)

        for row in range(8):
            self._click_cell(row, COLUMN_NAME)
        self.assertEqual(self._selected_rows(), set(range(8)))

        for row in (1, 3, 5):
            self._click_cell(row, COLUMN_NAME)
        self.assertEqual(self._selected_rows(), {0, 2, 4, 6, 7})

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
        self._click_cell(0, COLUMN_NAME)
        self._click_cell(1, COLUMN_NAME)

        self.window._set_app_status("one", "run_as_admin", True)

        self.assertEqual(self.controller.selected_ids, {"one", "two"})
        self.assertEqual(self._selected_rows(), {0, 1})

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
