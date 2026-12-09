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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QHeaderView,
    QLineEdit,
)

from app_control import (  # noqa: E402
    AppInfo,
    OperationResult,
    ProcessSnapshot,
    RunningApplication,
)
from controller import AppController, ManualAppError  # noqa: E402
from gui_qt import (  # noqa: E402
    COLUMN_CHECK,
    COLUMN_NAME,
    COLUMN_PATH,
    COLUMN_STATUS,
    App,
    AppTableModel,
    RunningAppsDialog,
    SettingsDialog,
    app_status_text,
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
            "column_widths": {
                "status": widths.get("status", 110),
                "name": widths.get("name", 320),
                "path": widths.get("path", 300),
            },
        }

    def set_ui_setting(self, key: str, value: Any) -> bool:
        if key in ("show_log", "show_path"):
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


APPS = [
    AppInfo(id="one", name="Блокнот", target=r"C:\Windows\notepad.exe"),
    AppInfo(
        id="two",
        name="Chrome",
        target=r"C:\Program Files\Chrome\chrome.exe",
        protected=True,
    ),
]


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

    def test_table_has_context_menu_policy(self) -> None:
        self.assertEqual(
            self.window.table.contextMenuPolicy(),
            Qt.ContextMenuPolicy.CustomContextMenu,
        )

    def test_context_menu_actions_change_statuses(self) -> None:
        menu = self.window._context_menu(APPS[0])
        actions = {
            action.text(): action
            for action in menu.actions()
            if not action.isSeparator()
        }

        self.assertIn("Отметить", actions)
        self.assertIn("В избранное", actions)
        self.assertIn("Скрыть", actions)
        self.assertIn("Заблокировать", actions)
        self.assertIn("Запускать от администратора", actions)
        self.assertIn("Переименовать…", actions)
        self.assertIn("Сбросить название", actions)
        self.assertFalse(actions["Сбросить название"].isEnabled())

        actions["В избранное"].trigger()
        actions["Скрыть"].trigger()
        actions["Заблокировать"].trigger()
        actions["Запускать от администратора"].trigger()

        self.assertEqual(
            self.controller.status_changes,
            [
                ("one", "favorite", True),
                ("one", "hidden", True),
                ("one", "locked", True),
                ("one", "run_as_admin", True),
            ],
        )

    def test_context_menu_marks_active_statuses(self) -> None:
        app = AppInfo(
            id="active",
            name="App",
            target=r"C:\Tools\app.exe",
            favorite=True,
            hidden=True,
            locked=True,
            run_as_admin=True,
        )

        menu = self.window._context_menu(app)
        actions = {
            action.text(): action
            for action in menu.actions()
            if not action.isSeparator()
        }

        self.assertIn("Убрать из избранного", actions)
        self.assertIn("Показать", actions)
        self.assertIn("Разблокировать", actions)
        self.assertTrue(actions["Разблокировать"].isEnabled())
        self.assertTrue(
            actions["Запускать от администратора"].isChecked()
        )

    def test_protected_app_shows_disabled_unlock(self) -> None:
        app = AppInfo(
            id="system",
            name="Системный",
            target=r"C:\Windows\System32\cmd.exe",
            system=True,
            protected=True,
        )

        menu = self.window._context_menu(app)
        lock = next(
            action
            for action in menu.actions()
            if action.text() == "Разблокировать"
        )

        self.assertFalse(lock.isEnabled())
        self.assertEqual(lock.toolTip(), "Эту защиту снять нельзя")

    def test_system32_app_without_protection_can_be_locked(self) -> None:
        app = AppInfo(
            id="notepad",
            name="Блокнот",
            target=r"C:\Windows\System32\notepad.exe",
            system=True,
        )

        menu = self.window._context_menu(app)
        lock = next(
            action
            for action in menu.actions()
            if action.text() == "Заблокировать"
        )

        self.assertTrue(lock.isEnabled())
        lock.trigger()

        self.assertEqual(
            self.controller.status_changes,
            [("notepad", "locked", True)],
        )

    def test_context_menu_rename_goes_through_controller(self) -> None:
        with patch(
            "gui_qt.QInputDialog.getText",
            return_value=("Новое имя", True),
        ):
            self.window._rename_app(APPS[0])

        self.assertEqual(
            self.controller.renames, [("one", "Новое имя")]
        )

    def test_context_menu_rename_cancel_does_nothing(self) -> None:
        with patch(
            "gui_qt.QInputDialog.getText",
            return_value=("", False),
        ):
            self.window._rename_app(APPS[0])

        self.assertEqual(self.controller.renames, [])

    def test_context_menu_reset_name_goes_through_controller(self) -> None:
        self.window._reset_app_name("one")

        self.assertEqual(self.controller.reset_names, ["one"])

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

    def test_saved_column_widths_are_applied(self) -> None:
        self.controller.settings["ui"] = {
            "show_path": True,
            "column_widths": {"status": 150, "name": 260, "path": 420},
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)

        header = window.table.horizontalHeader()
        self.assertEqual(window.table.columnWidth(COLUMN_STATUS), 150)
        self.assertEqual(window.table.columnWidth(COLUMN_NAME), 260)
        self.assertTrue(header.stretchLastSection())
        self.assertEqual(
            header.sectionResizeMode(COLUMN_PATH),
            QHeaderView.ResizeMode.Interactive,
        )
        self.assertFalse(window.table.isColumnHidden(COLUMN_PATH))

    def test_last_visible_column_fills_table_width(self) -> None:
        self.window.show()
        self.application.processEvents()
        header = self.window.table.horizontalHeader()
        viewport = self.window.table.viewport()

        self.assertTrue(header.stretchLastSection())
        self.assertEqual(header.length(), viewport.width())

        self.window._on_setting_changed("show_path", True)
        self.application.processEvents()

        self.assertEqual(header.length(), viewport.width())

    def test_column_resize_is_saved(self) -> None:
        self.window.table.setColumnWidth(COLUMN_STATUS, 160)
        # «Приложение» — последняя видимая колонка и растягивается окном,
        # поэтому её ширина не сохраняется.
        self.window.table.setColumnWidth(COLUMN_NAME, 280)
        self.window._column_save_timer.stop()
        self.window._save_column_widths()

        widths = self.controller.ui_settings()["column_widths"]
        self.assertEqual(widths["status"], 160)
        self.assertEqual(widths["name"], 320)
        self.assertEqual(widths["path"], 300)

    def test_hidden_path_width_is_not_lost_on_status_resize(self) -> None:
        self.controller.settings["ui"] = {
            "show_path": True,
            "column_widths": {"status": 110, "name": 320, "path": 380},
        }
        window = App(self.controller)  # type: ignore[arg-type]
        self.addCleanup(window.deleteLater)

        window._on_setting_changed("show_path", False)
        window.table.setColumnWidth(COLUMN_STATUS, 140)
        window._column_save_timer.stop()
        window._save_column_widths()

        widths = self.controller.ui_settings()["column_widths"]
        self.assertEqual(widths["status"], 140)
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
