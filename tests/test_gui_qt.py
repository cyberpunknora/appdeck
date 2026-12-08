from __future__ import annotations

import os
import queue
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from app_control import AppInfo, OperationResult, ProcessSnapshot  # noqa: E402
from controller import AppController  # noqa: E402
from gui_qt import (  # noqa: E402
    COLUMN_CHECK,
    COLUMN_PATH,
    COLUMN_STATUS,
    App,
    AppTableModel,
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

    def start(self) -> bool:
        return False

    def visible_apps(self, query: str = "") -> list[AppInfo]:
        normalized = (query or "").strip().casefold()
        if not normalized:
            return list(self.apps)
        return [app for app in self.apps if normalized in app.name.casefold()]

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

    def refresh_snapshot(self) -> ProcessSnapshot:
        return ProcessSnapshot()

    def run(self) -> bool:
        return False

    def needs_warning(self) -> bool:
        return False

    def acknowledge_warning(self) -> None:
        self.settings["warning_shown"] = True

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


if __name__ == "__main__":
    unittest.main()
