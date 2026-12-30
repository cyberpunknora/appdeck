"""Бюджеты быстродействия (шаг 16.5b) на 500 приложениях, offscreen."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app_control import AppInfo, ProcessSnapshot  # noqa: E402
from controller import AppController  # noqa: E402
from gui_qt import App, ProfileAppPickerDialog  # noqa: E402

REPORT = os.environ.get("APP_OPENER_PERF_REPORT") == "1"


def _apps(count: int = 500) -> list[AppInfo]:
    return [
        AppInfo(
            id=f"perf-{index:03d}",
            name=f"Приложение {index:03d}",
            target=rf"C:\Tools\Perf{index:03d}\perf{index:03d}.exe",
            favorite=index % 7 == 0,
            hidden=index % 97 == 0,
            locked=index % 13 == 0,
        )
        for index in range(count)
    ]


class PerformanceBudgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        apps = _apps()
        self.controller = AppController(
            settings_path=folder / "settings.json",
            apps_path=folder / "apps.json",
            discover=lambda _force: list(apps),
            snapshot=lambda: ProcessSnapshot(names={"perf000.exe"}),
            spawn=lambda worker: worker(),
            deferred_saves=True,
        )
        self.window = App(self.controller)  # type: ignore[arg-type]
        self.window.resize(1120, 760)
        self.window.show()
        self.window._poll_events()
        self.application.processEvents()

        def cleanup() -> None:
            self.window.close()
            self.controller.flush_settings()
            self.controller.stop_settings_writer()
            self.window.deleteLater()
            self.application.processEvents()

        self.addCleanup(cleanup)

    def _report(self, name: str, value_ms: float) -> None:
        if REPORT:
            print(f"{name}: {value_ms:.2f} ms")

    def _measure(self, action) -> tuple[float, float]:
        timings: list[float] = []
        for _ in range(20):
            started = time.perf_counter()
            action()
            timings.append((time.perf_counter() - started) * 1000.0)
        average = sum(timings) / len(timings)
        return average, max(timings)

    def test_search_sort_and_filter_budgets(self) -> None:
        controller = self.controller
        window = self.window
        running = window.model.running_ids

        started = time.perf_counter()
        visible = controller.visible_apps("приложение 2", "all", running)
        first_search = (time.perf_counter() - started) * 1000.0
        self.assertTrue(visible)

        search_avg, search_max = self._measure(
            lambda: controller.visible_apps("прил", "all", running)
        )
        sort_avg, sort_max = self._measure(
            lambda: controller.sort_apps(
                visible,
                key="name",
                descending=True,
                running_ids=running,
            )
        )

        def switch_filter() -> None:
            window._active_filter = (
                "favorite"
                if window._active_filter == "all"
                else "all"
            )
            window._apply_filter(sync_chips=False, sort=False)

        filter_avg, filter_max = self._measure(switch_filter)

        for name, value in (
            ("first_search", first_search),
            ("search_avg", search_avg),
            ("search_max", search_max),
            ("sort_avg", sort_avg),
            ("sort_max", sort_max),
            ("filter_avg", filter_avg),
            ("filter_max", filter_max),
        ):
            self._report(name, value)

        self.assertLess(first_search, 100.0)
        self.assertLess(search_avg, 25.0)
        self.assertLess(search_max, 50.0)
        self.assertLess(sort_avg, 25.0)
        self.assertLess(sort_max, 50.0)
        self.assertLess(filter_avg, 20.0)
        self.assertLess(filter_max, 30.0)

    def test_clicks_and_snapshot_budgets(self) -> None:
        window = self.window
        controller = self.controller
        controller.clear_all(list(controller.selected_ids))
        window._active_filter = "all"
        window._apply_filter(sync_chips=False, sort=False)
        ids = list(window.visible_ids[:20])
        self.assertEqual(len(ids), 20)

        # Каждый клик отмечает следующую строку.
        timings: list[float] = []
        for app_id in ids:
            started = time.perf_counter()
            window._on_row_toggled(app_id)
            timings.append((time.perf_counter() - started) * 1000.0)
        click_avg = sum(timings) / len(timings)
        click_max = max(timings)

        started = time.perf_counter()
        window._on_snapshot(
            ProcessSnapshot(names={"perf000.exe", "perf001.exe"})
        )
        window._on_snapshot(ProcessSnapshot(names={"perf000.exe"}))
        snapshot_ms = (time.perf_counter() - started) * 1000.0

        for name, value in (
            ("click_avg", click_avg),
            ("click_max", click_max),
            ("snapshot_apply", snapshot_ms),
        ):
            self._report(name, value)

        self.assertLess(click_avg, 10.0)
        self.assertLess(click_max, 30.0)
        self.assertLess(snapshot_ms, 80.0)

    def test_fast_sort_and_hidden_summary_budgets(self) -> None:
        window = self.window
        controller = self.controller
        window._details_open = False
        window._apply_details_state()
        controller.select_all(list(controller.selected_ids) or [
            app.id for app in controller.apps[:400]
        ])
        window._plan_dirty = False

        def update_hidden_summary() -> None:
            window._update_counts()

        summary_avg, summary_max = self._measure(update_hidden_summary)
        self.assertTrue(window._plan_dirty)

        def click_headers() -> None:
            window._on_header_clicked(0)

        click_avg, click_max = self._measure(click_headers)
        window._sort_apply_timer.stop()
        window._sort_save_timer.stop()
        window._flush_pending_sort()

        for name, value in (
            ("hidden_summary_avg", summary_avg),
            ("hidden_summary_max", summary_max),
            ("header_click_avg", click_avg),
            ("header_click_max", click_max),
        ):
            self._report(name, value)

        self.assertLess(summary_avg, 10.0)
        self.assertLess(summary_max, 30.0)
        self.assertLess(click_avg, 5.0)
        self.assertLess(click_max, 25.0)

    def test_heavy_snapshot_and_history_budgets(self) -> None:
        """Шаг 20: смена 150 запущенных и undo/redo массового статуса."""

        window = self.window
        controller = self.controller
        window._icon_preload_timer.stop()
        window._icon_preload_active = False
        window.event_timer.stop()
        window.snapshot_timer.stop()
        window.age_timer.stop()
        first = {f"perf{index:03d}.exe" for index in range(150)}
        second = {f"perf{index:03d}.exe" for index in range(100, 250)}
        window._on_snapshot(ProcessSnapshot(names=first))
        timings: list[float] = []
        for index in range(10):
            names = first if index % 2 == 0 else second
            started = time.perf_counter()
            window._on_snapshot(ProcessSnapshot(names=names))
            timings.append((time.perf_counter() - started) * 1000.0)
        snapshot_avg = sum(timings) / len(timings)
        snapshot_max = max(timings)
        window._on_snapshot(ProcessSnapshot(names=set()))

        window._active_filter = "all"
        window._apply_filter(sync_chips=False, sort=False)
        ids = [app.id for app in controller.apps[:100]]
        started = time.perf_counter()
        snapshot = controller.set_apps_status(ids, "favorite", True)
        mass_ms = (time.perf_counter() - started) * 1000.0
        self.assertIsNotNone(snapshot)
        window._push_history(snapshot)
        started = time.perf_counter()
        window._on_history_back()
        undo_ms = (time.perf_counter() - started) * 1000.0
        started = time.perf_counter()
        window._on_history_forward()
        redo_ms = (time.perf_counter() - started) * 1000.0

        picker = ProfileAppPickerDialog(
            list(controller.apps),
            title="Выбор",
            checked_ids=ids[:5],
            parent=window,
            icon_cache=window._icon_cache,
        )
        started = time.perf_counter()
        picker.show()
        self.application.processEvents()
        picker_open_ms = (time.perf_counter() - started) * 1000.0
        picker.close()
        picker.deleteLater()
        self.application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.application.processEvents()

        for name, value in (
            ("heavy_snapshot_avg", snapshot_avg),
            ("heavy_snapshot_max", snapshot_max),
            ("mass_status_100", mass_ms),
            ("undo_100", undo_ms),
            ("redo_100", redo_ms),
            ("picker_open", picker_open_ms),
        ):
            self._report(name, value)

        self.assertLess(snapshot_avg, 8.0)
        self.assertLess(snapshot_max, 30.0)
        self.assertLess(mass_ms, 40.0)
        self.assertLess(undo_ms, 30.0)
        self.assertLess(redo_ms, 30.0)
        self.assertLess(picker_open_ms, 100.0)


class StartupBudgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_first_frame_budget_with_500_apps(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            folder_path = Path(folder)
            apps = _apps()
            controller = AppController(
                settings_path=folder_path / "settings.json",
                apps_path=folder_path / "apps.json",
                discover=lambda _force: list(apps),
                snapshot=lambda: ProcessSnapshot(names=set()),
                spawn=lambda worker: worker(),
                deferred_saves=True,
            )
            started = time.perf_counter()
            window = App(controller)  # type: ignore[arg-type]
            window.resize(1280, 720)
            window.show()
            self.application.processEvents()
            # Список приходит событием из фоновой загрузки: без кэша
            # (discover подменён) дожидаемся его детерминированно, а не
            # надеемся на один тик processEvents.
            deadline = time.perf_counter() + 2.0
            while (
                window.model.rowCount() == 0
                and time.perf_counter() < deadline
            ):
                window._poll_events()
                self.application.processEvents()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            try:
                self.assertTrue(window._first_frame_marked)
                self.assertGreater(window.model.rowCount(), 0)
                self.assertLess(elapsed_ms, 500.0)
                if REPORT:
                    print(f"startup_first_frame: {elapsed_ms:.2f} ms")
            finally:
                window.close()
                controller.flush_settings()
                controller.stop_settings_writer()
                window.deleteLater()
                self.application.processEvents()


if __name__ == "__main__":
    unittest.main()
