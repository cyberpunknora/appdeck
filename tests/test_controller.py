from __future__ import annotations

import json
import queue
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import controller as controller_module
from app_control import AppInfo, OperationResult, ProcessSnapshot, apply_actions
from controller import AppController, ControllerEvent
from storage import load_settings, save_settings

NOTEPAD = AppInfo(
    id="notepad",
    name="Блокнот",
    target=r"C:\Windows\System32\notepad.exe",
    processes=("notepad.exe",),
)
CALC = AppInfo(
    id="calc",
    name="Калькулятор",
    target=r"C:\Windows\System32\calc.exe",
    processes=("CalculatorApp.exe",),
)
NOTEPAD_RUNNING = ProcessSnapshot(names={"notepad.exe"})


def run_inline(worker) -> None:
    """Выполнить фоновую работу сразу: тесты без потоков и ожиданий."""

    worker()


def drain(controller: AppController) -> list[ControllerEvent]:
    events: list[ControllerEvent] = []
    while True:
        try:
            events.append(controller.events.get_nowait())
        except queue.Empty:
            break
    return events


class ControllerTestBase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings_path = Path(temp.name) / "settings.json"

    def make_controller(
        self,
        apps: list[AppInfo] | None = None,
        *,
        discover=None,
        apply=None,
        snapshot=None,
        spawn=run_inline,
    ) -> AppController:
        found = list(apps or [])

        def default_discover(_force: bool) -> list[AppInfo]:
            return found

        return AppController(
            settings_path=self.settings_path,
            discover=discover or default_discover,
            apply=apply or apply_actions,
            snapshot=snapshot or (lambda: ProcessSnapshot()),
            spawn=spawn,
        )


class LoadAppsTest(ControllerTestBase):
    def test_start_loads_apps_and_reports_busy_transitions(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])

        self.assertTrue(controller.start())

        events = drain(controller)
        self.assertEqual(
            [event.kind for event in events],
            ["busy", "log", "apps", "busy"],
        )
        self.assertTrue(events[0].payload)
        self.assertFalse(events[-1].payload)
        self.assertEqual(events[2].payload, [NOTEPAD, CALC])
        self.assertFalse(controller.busy)

    def test_force_flag_is_passed_to_discovery(self) -> None:
        calls: list[bool] = []

        def discover(force: bool) -> list[AppInfo]:
            calls.append(force)
            return []

        controller = self.make_controller(discover=discover)
        controller.load_apps(force=True)

        self.assertEqual(calls, [True])

    def test_selection_survives_restart(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        controller.toggle(NOTEPAD.id)

        restored = self.make_controller([NOTEPAD, CALC])
        self.assertEqual(restored.selected_ids, {NOTEPAD.id})

    def test_selection_is_pruned_to_existing_apps(self) -> None:
        save_settings(
            self.settings_path,
            {"selected_ids": [NOTEPAD.id, "gone"]},
        )
        controller = self.make_controller([NOTEPAD])

        controller.start()

        self.assertEqual(controller.selected_ids, {NOTEPAD.id})
        self.assertEqual(load_settings(self.settings_path)["selected_ids"], [NOTEPAD.id])

    def test_discovery_error_becomes_event(self) -> None:
        def discover(_force: bool) -> list[AppInfo]:
            raise RuntimeError("нет доступа к меню Пуск")

        controller = self.make_controller(discover=discover)

        with self.assertLogs("controller", level="ERROR"):
            self.assertTrue(controller.start())

        events = drain(controller)
        self.assertIn("error", [event.kind for event in events])
        error = next(event for event in events if event.kind == "error")
        self.assertEqual(error.payload, "нет доступа к меню Пуск")
        self.assertFalse(controller.busy)
        self.assertEqual(controller.apps, [])

    def test_busy_blocks_second_load(self) -> None:
        workers: list = []
        controller = self.make_controller([NOTEPAD], spawn=workers.append)

        self.assertTrue(controller.load_apps())
        self.assertFalse(controller.load_apps(force=True))
        self.assertTrue(controller.busy)

        workers[0]()
        self.assertFalse(controller.busy)

    def test_commands_are_refused_while_busy(self) -> None:
        workers: list = []
        controller = self.make_controller([NOTEPAD], spawn=workers.append)
        controller.load_apps()

        self.assertFalse(controller.toggle(NOTEPAD.id))
        self.assertFalse(controller.select_all([NOTEPAD.id]))
        self.assertFalse(controller.clear_all([NOTEPAD.id]))
        self.assertFalse(controller.run())
        self.assertIsNone(controller.plan())


class SelectionTest(ControllerTestBase):
    def test_toggle_adds_and_removes_and_saves(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()

        self.assertTrue(controller.toggle(NOTEPAD.id))
        self.assertTrue(controller.is_selected(NOTEPAD.id))
        self.assertEqual(load_settings(self.settings_path)["selected_ids"], [NOTEPAD.id])

        self.assertTrue(controller.toggle(NOTEPAD.id))
        self.assertFalse(controller.is_selected(NOTEPAD.id))
        self.assertEqual(load_settings(self.settings_path)["selected_ids"], [])

    def test_select_all_and_clear_all_only_touch_given_ids(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        controller.select_all([NOTEPAD.id, CALC.id])

        controller.select_all([NOTEPAD.id])
        self.assertEqual(controller.selected_ids, {NOTEPAD.id, CALC.id})

        controller.clear_all([NOTEPAD.id])
        self.assertEqual(controller.selected_ids, {CALC.id})

    def test_selected_count_limits_to_visible(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        controller.select_all([NOTEPAD.id, CALC.id])

        self.assertEqual(controller.selected_count([NOTEPAD.id]), 1)
        self.assertEqual(controller.selected_count(), 2)

    def test_visible_apps_filters_by_name_case_insensitively(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()

        self.assertEqual([app.id for app in controller.visible_apps("блок")], [NOTEPAD.id])
        self.assertEqual([app.id for app in controller.visible_apps("  ")], [NOTEPAD.id, CALC.id])
        self.assertEqual(controller.visible_apps("нет такого"), [])


class PlanTest(ControllerTestBase):
    def test_plan_is_dry_run(self) -> None:
        controller = self.make_controller(
            [NOTEPAD, CALC],
            snapshot=lambda: NOTEPAD_RUNNING,
        )
        controller.start()
        controller.select_all([CALC.id])

        with mock.patch("app_control.close_app") as close, mock.patch(
            "app_control.launch_app"
        ) as launch:
            result = controller.plan()

        self.assertIsNotNone(result)
        self.assertEqual(result.planned_close, ["Блокнот"])
        self.assertEqual(result.planned_launch, ["Калькулятор"])
        self.assertTrue(result.dry_run)
        close.assert_not_called()
        launch.assert_not_called()

    def test_plan_uses_one_snapshot(self) -> None:
        calls: list[int] = []

        def snapshot() -> ProcessSnapshot:
            calls.append(1)
            return NOTEPAD_RUNNING

        controller = self.make_controller([NOTEPAD], snapshot=snapshot)
        controller.start()
        calls.clear()

        controller.plan()

        self.assertEqual(len(calls), 1)


class RunTest(ControllerTestBase):
    def test_run_passes_selection_and_emits_result(self) -> None:
        calls: list[tuple] = []

        def fake_apply(selected, apps, **kwargs):
            calls.append((set(selected), list(apps), kwargs))
            return OperationResult(launched=["Калькулятор"])

        controller = self.make_controller([NOTEPAD, CALC], apply=fake_apply)
        controller.start()
        controller.select_all([CALC.id])
        drain(controller)

        self.assertTrue(controller.run())

        self.assertEqual(
            calls[0],
            (
                {CALC.id},
                [NOTEPAD, CALC],
                {
                    "graceful": True,
                    "graceful_timeout": 5.0,
                    "force_after_timeout": False,
                    "close_tray_apps": True,
                },
            ),
        )
        events = drain(controller)
        self.assertEqual([event.kind for event in events], ["busy", "result", "busy"])
        self.assertEqual(events[1].payload.launched, ["Калькулятор"])
        self.assertFalse(controller.busy)

    def test_run_error_becomes_event(self) -> None:
        def fake_apply(*_args, **_kwargs):
            raise RuntimeError("процесс не отвечает")

        controller = self.make_controller([NOTEPAD], apply=fake_apply)

        with self.assertLogs("controller", level="ERROR"):
            self.assertTrue(controller.run())

        events = drain(controller)
        self.assertIn("error", [event.kind for event in events])
        self.assertFalse(controller.busy)


class CloseOptionsTest(ControllerTestBase):
    def test_defaults_are_safe(self) -> None:
        controller = self.make_controller()

        self.assertEqual(
            controller.close_options(),
            {
                "graceful": True,
                "graceful_timeout": 5.0,
                "force_after_timeout": False,
                "close_tray_apps": True,
            },
        )

    def test_settings_override_defaults(self) -> None:
        save_settings(
            self.settings_path,
            {
                "graceful_close": False,
                "graceful_timeout_seconds": 7.5,
                "force_close_after_timeout": True,
                "close_tray_apps": False,
            },
        )
        controller = self.make_controller()

        self.assertEqual(
            controller.close_options(),
            {
                "graceful": False,
                "graceful_timeout": 7.5,
                "force_after_timeout": True,
                "close_tray_apps": False,
            },
        )

    def test_bad_timeout_falls_back(self) -> None:
        save_settings(self.settings_path, {"graceful_timeout_seconds": "soon"})
        controller = self.make_controller()

        self.assertEqual(controller.close_options()["graceful_timeout"], 5.0)

    def test_timeout_is_clamped(self) -> None:
        for raw, expected in ((0, 0.5), (1000, 60.0)):
            with self.subTest(raw=raw):
                save_settings(self.settings_path, {"graceful_timeout_seconds": raw})
                controller = self.make_controller()
                self.assertEqual(
                    controller.close_options()["graceful_timeout"], expected
                )


class SettingsTest(ControllerTestBase):
    def test_warning_is_shown_once(self) -> None:
        controller = self.make_controller()
        self.assertTrue(controller.needs_warning())

        controller.acknowledge_warning()
        self.assertFalse(controller.needs_warning())

        restored = self.make_controller()
        self.assertFalse(restored.needs_warning())

    def test_save_settings_writes_sorted_ids(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        controller.select_all([NOTEPAD.id, CALC.id])
        controller.save_settings()

        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["selected_ids"], ["calc", "notepad"])

    def test_snapshot_delegates_to_injected_function(self) -> None:
        marker = ProcessSnapshot(names={"marker.exe"})
        controller = self.make_controller(snapshot=lambda: marker)

        self.assertIs(controller.refresh_snapshot(), marker)


class ArchitectureTest(unittest.TestCase):
    def test_controller_does_not_depend_on_tkinter(self) -> None:
        source = Path(controller_module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import tkinter", source)
        self.assertNotIn("from tkinter", source)

    def test_gui_does_not_contain_business_logic(self) -> None:
        source = (Path(controller_module.__file__).parent / "gui.py").read_text(
            encoding="utf-8"
        )
        for forbidden in (
            "apply_actions",
            "load_or_discover",
            "from discovery",
            "import storage",
            "running_process_snapshot",
        ):
            self.assertNotIn(forbidden, source, f"gui.py не должен использовать {forbidden}")


if __name__ == "__main__":
    unittest.main()
