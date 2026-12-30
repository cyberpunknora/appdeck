from __future__ import annotations

import json
import queue
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import i18n  # noqa: E402

i18n.set_language("ru")

import controller as controller_module
from app_control import (
    ALREADY_RUNNING,
    PLAN_LAUNCH,
    AppInfo,
    CloseOutcome,
    OperationResult,
    ProcessSnapshot,
    RunningApplication,
    apply_actions,
    apply_close_actions,
    apply_profile_actions,
)
from controller import (
    AppController,
    ControllerEvent,
    ManualAppError,
    PROFILE_COLORS,
    parse_search_query,
    sort_apps,
)
from storage import (
    COLUMN_WIDTH_DEFAULTS,
    DIALOG_SIZE_DEFAULTS,
    SETTINGS_SCHEMA_VERSION,
    load_apps_config,
    load_settings,
    save_apps_config,
    save_settings,
)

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


def forbid_real_launch(*_args, **_kwargs) -> None:
    raise AssertionError("тест попытался запустить настоящее приложение")


class ControllerTestBase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp_dir = Path(temp.name)
        self.settings_path = self.temp_dir / "settings.json"
        self.apps_path = self.temp_dir / "apps.json"
        # Реальные приложения не должны запускаться из тестов контроллера:
        # точечные mock.patch внутри тестов по-прежнему перекрывают эту защиту.
        for target, name in (
            ("app_control.launch_app", "launch_app"),
            (controller_module, "launch_app"),
        ):
            patcher = (
                mock.patch(target, side_effect=forbid_real_launch)
                if isinstance(target, str)
                else mock.patch.object(
                    target, name, side_effect=forbid_real_launch
                )
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_controller(
        self,
        apps: list[AppInfo] | None = None,
        *,
        discover=None,
        apply=None,
        apply_close=None,
        apply_profile=None,
        snapshot=None,
        spawn=run_inline,
        list_running=None,
        list_windows=None,
        cache_time=None,
        load_cached=None,
        deferred_saves: bool = False,
    ) -> AppController:
        found = list(apps or [])

        def default_discover(_force: bool) -> list[AppInfo]:
            return found

        return AppController(
            settings_path=self.settings_path,
            apps_path=self.apps_path,
            discover=discover or default_discover,
            apply=apply or apply_actions,
            apply_close=apply_close or apply_close_actions,
            apply_profile=apply_profile or apply_profile_actions,
            snapshot=snapshot or (lambda: ProcessSnapshot()),
            spawn=spawn,
            list_running=list_running or (lambda: []),
            list_windows=list_windows or (lambda: []),
            cache_time=cache_time or (lambda: None),
            load_cached=load_cached,
            deferred_saves=deferred_saves,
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
        self.assertFalse(controller.stop())
        self.assertIsNone(controller.plan())


class LastRefreshTest(ControllerTestBase):
    MOMENT = datetime(2026, 12, 9, 10, 30, tzinfo=timezone.utc)

    def test_initial_value_comes_from_cache(self) -> None:
        controller = self.make_controller(cache_time=lambda: self.MOMENT)
        self.assertEqual(controller.last_refresh_at, self.MOMENT)

    def test_cache_load_keeps_cached_timestamp(self) -> None:
        controller = self.make_controller(
            [NOTEPAD], cache_time=lambda: self.MOMENT
        )
        controller.start()
        self.assertEqual(controller.last_refresh_at, self.MOMENT)

    def test_force_scan_sets_current_time(self) -> None:
        controller = self.make_controller(
            [NOTEPAD],
            cache_time=lambda: datetime(2020, 1, 1, tzinfo=timezone.utc),
        )
        before = datetime.now(timezone.utc)

        controller.load_apps(force=True)

        self.assertIsNotNone(controller.last_refresh_at)
        self.assertGreaterEqual(controller.last_refresh_at, before)
        self.assertLessEqual(
            controller.last_refresh_at - before, timedelta(seconds=5)
        )

    def test_load_without_cache_stamps_now(self) -> None:
        controller = self.make_controller([NOTEPAD], cache_time=lambda: None)
        before = datetime.now(timezone.utc)

        controller.start()

        self.assertIsNotNone(controller.last_refresh_at)
        self.assertGreaterEqual(controller.last_refresh_at, before)

    def test_failed_load_keeps_previous_timestamp(self) -> None:
        def discover(_force: bool) -> list[AppInfo]:
            raise RuntimeError("нет доступа")

        controller = self.make_controller(
            discover=discover, cache_time=lambda: self.MOMENT
        )
        with self.assertLogs("controller", level="ERROR"):
            controller.start()
        self.assertEqual(controller.last_refresh_at, self.MOMENT)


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

    def test_select_all_and_clear_all_without_save_defer_write(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()

        self.assertTrue(controller.select_all([NOTEPAD.id], save=False))
        self.assertEqual(controller.selected_ids, {NOTEPAD.id})
        self.assertEqual(load_settings(self.settings_path)["selected_ids"], [])

        self.assertTrue(controller.save_settings())
        self.assertEqual(
            load_settings(self.settings_path)["selected_ids"], [NOTEPAD.id]
        )

        self.assertTrue(controller.clear_all([NOTEPAD.id], save=False))
        self.assertEqual(controller.selected_ids, set())
        self.assertEqual(
            load_settings(self.settings_path)["selected_ids"], [NOTEPAD.id]
        )

    def test_select_and_clear_blocked_while_busy(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()
        controller.busy = True

        self.assertFalse(controller.select_all([NOTEPAD.id], save=False))
        self.assertFalse(controller.clear_all([NOTEPAD.id], save=False))
        self.assertEqual(controller.selected_ids, set())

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

    def test_visible_apps_filters_by_chip_and_running_state(self) -> None:
        system = AppInfo(
            id="system",
            name="Системная утилита",
            target=r"C:\Windows\System32\mstsc.exe",
            system=True,
        )
        locked = AppInfo(
            id="locked",
            name="С защитой",
            target=r"C:\Apps\locked.exe",
            protected=True,
        )
        admin = AppInfo(
            id="admin",
            name="Админ",
            target=r"C:\Apps\admin.exe",
        )
        controller = self.make_controller(
            [NOTEPAD, CALC, system, locked, admin]
        )
        controller.start()
        controller.set_app_status(NOTEPAD.id, "favorite", True)
        controller.set_app_status(CALC.id, "hidden", True)
        controller.set_app_status(admin.id, "run_as_admin", True)

        def ids(query: str = "", key: str | None = None, running=()) -> list[str]:
            return [
                app.id
                for app in controller.visible_apps(query, key, running)
            ]

        self.assertEqual(
            ids(), ["notepad", "calc", "system", "locked", "admin"]
        )
        self.assertEqual(
            ids("", "all"), ["notepad", "system", "locked", "admin"]
        )
        self.assertEqual(ids("", "hidden"), ["calc"])
        self.assertEqual(ids("", "favorite"), ["notepad"])
        self.assertEqual(ids("", "system"), ["system"])
        self.assertEqual(ids("", "protected"), ["locked"])
        self.assertEqual(ids("", "admin"), ["admin"])
        self.assertEqual(ids("", "running", {"notepad"}), ["notepad"])
        self.assertEqual(ids("", "running", {"calc"}), [])
        self.assertEqual(ids("блок", "all"), ["notepad"])
        self.assertEqual(ids("кальк", "all"), [])
        self.assertEqual(ids("кальк", "hidden"), ["calc"])


class SearchQueryTest(ControllerTestBase):
    def make_search_controller(self) -> AppController:
        game = AppInfo(
            id="game",
            name="Riot Client",
            target=r"C:\Riot Games\Riot Client\RiotClientServices.exe",
            processes=("RiotClientServices.exe",),
        )
        calc = AppInfo(
            id="calc",
            name="Калькулятор",
            target=r"C:\Windows\System32\calc.exe",
            processes=("CalculatorApp.exe",),
            system=True,
        )
        hidden = AppInfo(
            id="hidden",
            name="Тихая утилита",
            target=r"C:\Tools\hidden.exe",
        )
        weird = AppInfo(
            id="weird",
            name="is:unknown Утилита",
            target=r"C:\Tools\weird.exe",
        )
        controller = self.make_controller([game, calc, hidden, weird])
        controller.start()
        controller.set_app_status("game", "favorite", True)
        controller.set_app_status("hidden", "hidden", True)
        return controller

    def ids(
        self,
        controller: AppController,
        query: str = "",
        key: str | None = "all",
        running=(),
    ) -> list[str]:
        return [
            app.id
            for app in controller.visible_apps(query, key, running)
        ]

    def test_parse_search_query_splits_known_operators(self) -> None:
        self.assertEqual(
            parse_search_query("  Riot IS:Favorite is:unknown  is:running "),
            (("favorite", "running"), "riot is:unknown"),
        )
        self.assertEqual(parse_search_query("   "), ((), ""))

    def test_search_matches_name_path_and_process_names(self) -> None:
        controller = self.make_search_controller()

        self.assertEqual(self.ids(controller, "riot client"), ["game"])
        self.assertEqual(self.ids(controller, "riot games"), ["game"])
        self.assertEqual(
            self.ids(controller, "RIOTCLIENTSERVICES.EXE"), ["game"]
        )
        # Имя процесса может отличаться от имени exe в пути.
        self.assertEqual(self.ids(controller, "calculatorapp"), ["calc"])
        self.assertEqual(self.ids(controller, r"system32\calc"), ["calc"])
        self.assertEqual(self.ids(controller, "УТИЛИТА"), ["weird"])

    def test_search_operators_filter_and_combine(self) -> None:
        controller = self.make_search_controller()

        self.assertEqual(
            self.ids(controller, "is:favorite"), ["game"]
        )
        self.assertEqual(self.ids(controller, "is:system"), ["calc"])
        self.assertEqual(
            self.ids(controller, "is:running", running={"calc"}), ["calc"]
        )
        self.assertEqual(
            self.ids(controller, "is:running", running=set()), []
        )
        self.assertEqual(
            self.ids(controller, "IS:RUNNING riot", running={"game"}),
            ["game"],
        )
        self.assertEqual(
            self.ids(controller, "riot is:favorite"), ["game"]
        )
        self.assertEqual(
            self.ids(controller, "тихая is:favorite"), []
        )
        self.assertEqual(
            self.ids(
                controller, "is:running is:system", running={"calc"}
            ),
            ["calc"],
        )

    def test_is_hidden_operator_shows_hidden_in_all_chip(self) -> None:
        controller = self.make_search_controller()

        self.assertEqual(self.ids(controller), ["game", "calc", "weird"])
        self.assertEqual(self.ids(controller, "is:hidden"), ["hidden"])
        self.assertEqual(
            self.ids(controller, "IS:HIDDEN тихая"), ["hidden"]
        )
        self.assertEqual(
            self.ids(controller, "is:hidden", "hidden"), ["hidden"]
        )
        self.assertEqual(
            self.ids(controller, "тихая", "all"), []
        )

    def test_unknown_operator_is_plain_text(self) -> None:
        controller = self.make_search_controller()

        self.assertEqual(self.ids(controller, "is:unknown"), ["weird"])
        self.assertEqual(
            self.ids(controller, "is:unknown утилита"), ["weird"]
        )
        self.assertEqual(self.ids(controller, "is:foo"), [])

    def test_empty_result_for_operator_and_text(self) -> None:
        controller = self.make_search_controller()

        self.assertEqual(controller.visible_apps("is:foo"), [])
        self.assertEqual(
            self.ids(controller, "is:favorite нет такого"), []
        )
        self.assertEqual(self.ids(controller, "  is:hidden  "), ["hidden"])


class SortAppsTest(ControllerTestBase):
    def app(self, app_id: str, name: str, **changes) -> AppInfo:
        target = changes.pop("target", rf"C:\Apps\{app_id}.exe")
        return AppInfo(
            id=app_id, name=name, target=target, **changes
        )

    def ids(self, apps: list[AppInfo], **kwargs) -> list[str]:
        return [app.id for app in sort_apps(apps, **kwargs)]

    def test_default_sort_by_name_case_insensitive_and_russian(self) -> None:
        apps = [
            self.app("apple", "Яблоко"),
            self.app("orange", "апельсин"),
            self.app("banana", "Банан"),
            self.app("ezh", "ёж"),
            self.app("elka", "Ёлка"),
        ]
        self.assertEqual(
            self.ids(apps),
            ["orange", "banana", "ezh", "elka", "apple"],
        )
        self.assertEqual(
            self.ids(apps, descending=False),
            ["apple", "elka", "ezh", "banana", "orange"],
        )

    def test_equal_keys_keep_source_order(self) -> None:
        apps = [
            self.app("one", "одинаковое"),
            self.app("two", "Одинаковое"),
            self.app("three", "другое"),
        ]
        self.assertEqual(self.ids(apps), ["three", "one", "two"])
        self.assertEqual(
            self.ids(apps, descending=False),
            ["one", "two", "three"],
        )

    def test_status_sort_orders_by_status_count(self) -> None:
        apps = [
            self.app("plain", "Альфа"),
            self.app("admin", "Бета", run_as_admin=True),
            self.app("prot", "Гамма", protected=True),
            self.app("hid", "Дельта", hidden=True),
            self.app("fav", "Епсилон", favorite=True),
            self.app("two", "Жета", favorite=True, run_as_admin=True),
            self.app("run", "Зета"),
        ]
        self.assertEqual(
            self.ids(apps, key="status", running_ids={"run"}),
            ["two", "admin", "prot", "hid", "fav", "run", "plain"],
        )
        self.assertEqual(
            self.ids(
                apps, key="status", descending=False, running_ids={"run"}
            ),
            ["plain", "run", "fav", "hid", "prot", "admin", "two"],
        )
        ordinary = [self.app("first", "Яблоко"), self.app("second", "Абрикос")]
        self.assertEqual(
            self.ids(ordinary, key="status"), ["second", "first"]
        )
        self.assertEqual(
            self.ids(ordinary, key="status", descending=False),
            ["first", "second"],
        )

    def test_check_sort_puts_selected_first_and_breaks_ties_by_name(self) -> None:
        apps = [
            self.app("b", "Бета"),
            self.app("a", "Альфа"),
            self.app("c", "Вектор"),
        ]
        self.assertEqual(
            self.ids(apps, key="check", selected_ids={"c", "b"}),
            ["b", "c", "a"],
        )
        self.assertEqual(
            self.ids(
                apps,
                key="check",
                descending=False,
                selected_ids={"c", "b"},
            ),
            ["a", "c", "b"],
        )
        self.assertEqual(self.ids(apps, key="check"), ["a", "b", "c"])

    def test_path_sort_is_case_insensitive(self) -> None:
        apps = [
            self.app("b", "B", target=r"C:\B\B.exe"),
            self.app("a", "A", target=r"c:\a\A.exe"),
            self.app("d", "D", target=r"D:\a\A.exe"),
        ]
        self.assertEqual(self.ids(apps, key="path"), ["a", "b", "d"])
        self.assertEqual(
            self.ids(apps, key="path", descending=False), ["d", "b", "a"]
        )

    def test_path_sort_uses_full_path_and_name_as_tiebreak(self) -> None:
        apps = [
            self.app("z", "Яблоко", target=r"C:\One\same.exe"),
            self.app("a", "Абрикос", target=r"C:\One\same.exe"),
            self.app("other", "Другое", target=r"C:\Two\other.exe"),
        ]
        self.assertEqual(
            self.ids(apps, key="path"), ["a", "z", "other"]
        )
        self.assertEqual(
            self.ids(apps, key="path", descending=False),
            ["other", "z", "a"],
        )

    def test_empty_unknown_key_and_source_not_mutated(self) -> None:
        self.assertEqual(sort_apps([]), [])
        apps = [
            self.app("b", "Бета"),
            self.app("a", "Альфа"),
        ]
        original = list(apps)
        self.assertEqual(self.ids(apps, key="bogus"), ["a", "b"])
        self.assertEqual(apps, original)

        controller = self.make_controller()
        self.assertEqual(
            [app.id for app in controller.sort_apps(apps)],
            ["a", "b"],
        )


class ManualAppTest(ControllerTestBase):
    def make_exe(self, name: str = "tool.exe", folder: str = "Tools") -> Path:
        directory = self.temp_dir / folder
        directory.mkdir(parents=True, exist_ok=True)
        exe = directory / name
        exe.write_bytes(b"MZ")
        return exe

    def test_add_writes_config_and_shows_app(self) -> None:
        exe = self.make_exe()
        controller = self.make_controller()

        self.assertTrue(controller.add_manual_app("Мой инструмент", str(exe)))

        config = load_apps_config(self.apps_path)
        self.assertEqual(len(config["manual_apps"]), 1)
        entry = config["manual_apps"][0]
        self.assertEqual(entry["name"], "Мой инструмент")
        self.assertEqual(entry["target"], str(exe))
        self.assertEqual(entry["args"], [])
        self.assertEqual(entry["processes"], ["tool.exe"])
        self.assertEqual(entry["working_directory"], str(exe.parent))

        self.assertEqual([app.name for app in controller.apps], ["Мой инструмент"])
        app = controller.apps[0]
        self.assertEqual(app.source, "manual")
        self.assertEqual(app.processes, ("tool.exe",))
        self.assertFalse(app.protected)

        events = drain(controller)
        self.assertIn("apps", [event.kind for event in events])

    def test_second_add_is_refused_as_duplicate(self) -> None:
        exe = self.make_exe()
        controller = self.make_controller()
        controller.add_manual_app("Старое имя", str(exe))

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("Новое имя", str(exe))

        config = load_apps_config(self.apps_path)
        self.assertEqual(len(config["manual_apps"]), 1)
        self.assertEqual(config["manual_apps"][0]["name"], "Старое имя")
        self.assertEqual([app.name for app in controller.apps], ["Старое имя"])

    def test_find_by_target_ignores_args(self) -> None:
        exe = self.make_exe()
        controller = self.make_controller()
        controller.add_manual_app("Riot", str(exe), args=("--launch",))

        found = controller.find_by_target(str(exe))
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(found.name, "Riot")
        self.assertIsNone(controller.find_by_target(str(self.make_exe("other.exe"))))

    def test_same_exe_with_other_args_is_another_app(self) -> None:
        exe = self.make_exe("RiotClientServices.exe")
        controller = self.make_controller()

        self.assertTrue(controller.add_manual_app("Riot", str(exe)))
        self.assertTrue(
            controller.add_manual_app("League", str(exe), args=("--launch",))
        )

        self.assertEqual(len(controller.apps), 2)
        self.assertEqual(len(load_apps_config(self.apps_path)["manual_apps"]), 2)

    def test_working_directory_can_be_overridden(self) -> None:
        exe = self.make_exe()
        controller = self.make_controller()

        controller.add_manual_app(
            "Инструмент", str(exe), working_directory=str(self.temp_dir)
        )

        self.assertEqual(controller.apps[0].working_directory, str(self.temp_dir))
        self.assertEqual(
            load_apps_config(self.apps_path)["manual_apps"][0]["working_directory"],
            str(self.temp_dir),
        )

    def test_missing_file_is_rejected(self) -> None:
        controller = self.make_controller()
        missing = self.temp_dir / "gone.exe"

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("Нет файла", str(missing))

        self.assertEqual(controller.apps, [])
        self.assertEqual(load_apps_config(self.apps_path)["manual_apps"], [])

    def test_non_exe_is_rejected(self) -> None:
        document = self.temp_dir / "notes.txt"
        document.write_text("x", encoding="utf-8")
        controller = self.make_controller()

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("Заметки", str(document))

        self.assertEqual(controller.apps, [])

    def test_protected_process_is_rejected(self) -> None:
        exe = self.make_exe("python.exe")
        controller = self.make_controller()

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("Python", str(exe))

        self.assertEqual(load_apps_config(self.apps_path)["manual_apps"], [])

    def test_empty_name_is_rejected(self) -> None:
        exe = self.make_exe()
        controller = self.make_controller()

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("   ", str(exe))

        self.assertEqual(controller.apps, [])

    def test_opencode_is_added_without_builtin_protection(self) -> None:
        exe = self.make_exe("opencode.exe")
        controller = self.make_controller()

        self.assertTrue(controller.add_manual_app("OpenCode", str(exe)))

        self.assertFalse(controller.apps[0].protected)
        self.assertFalse(controller.apps[0].is_protected)

    def test_system_executable_is_added_as_protected(self) -> None:
        exe = self.make_exe("cmd.exe")
        controller = self.make_controller()

        self.assertTrue(controller.add_manual_app("Командная строка", str(exe)))

        self.assertTrue(controller.apps[0].protected)

    def test_configured_never_close_app_is_protected(self) -> None:
        save_apps_config(self.apps_path, {"never_close_processes": ["tool.exe"]})
        exe = self.make_exe()
        controller = self.make_controller()

        controller.add_manual_app("Инструмент", str(exe))
        self.assertTrue(controller.apps[0].protected)

        controller.set_security_setting("allow_close_system_protected", True)
        self.assertTrue(controller.apps[0].allow_protected_close)
        self.assertFalse(controller.apps[0].is_protected)

    def test_add_is_refused_while_busy(self) -> None:
        exe = self.make_exe()
        workers: list = []
        controller = self.make_controller(spawn=workers.append)
        controller.load_apps()

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("Инструмент", str(exe))

        self.assertEqual(load_apps_config(self.apps_path)["manual_apps"], [])


class RunningAppsTest(ControllerTestBase):
    def make_exe(self, name: str = "tool.exe", folder: str = "Tools") -> Path:
        directory = self.temp_dir / folder
        directory.mkdir(parents=True, exist_ok=True)
        exe = directory / name
        exe.write_bytes(b"MZ")
        return exe

    def test_running_applications_uses_injected_lister(self) -> None:
        running = [
            RunningApplication(
                "Мой инструмент", r"C:\Tools\tool.exe", 100, "tool.exe"
            )
        ]
        controller = self.make_controller(list_running=lambda: running)

        self.assertEqual(controller.running_applications(), running)

    def test_is_listed_matches_normalized_path(self) -> None:
        controller = self.make_controller(apps=[NOTEPAD])
        controller.load_apps()

        self.assertTrue(controller.is_listed(r"c:\windows\system32\NOTEPAD.exe"))
        self.assertFalse(controller.is_listed(r"C:\Tools\notepad.exe"))

    def test_is_listed_matches_nested_app_version_folder(self) -> None:
        folder = self.temp_dir / "Discord"
        folder.mkdir()
        launcher = folder / "Discord.exe"
        launcher.write_bytes(b"MZ")
        versioned = folder / "app-1.0.9271" / "Discord.exe"
        versioned.parent.mkdir()
        versioned.write_bytes(b"MZ")

        controller = self.make_controller(
            apps=[
                AppInfo(
                    id="discord",
                    name="Discord",
                    target=str(launcher),
                    processes=("Discord.exe",),
                )
            ]
        )
        controller.load_apps()

        self.assertTrue(controller.is_listed(str(versioned)))
        self.assertIsNotNone(controller.find_by_target(str(versioned)))

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("Discord", str(versioned))

        self.assertEqual(load_apps_config(self.apps_path)["manual_apps"], [])

    def test_uwp_app_matches_same_process_without_duplicate(self) -> None:
        uwp = AppInfo(
            id="uwp-notepad",
            name="Notepad",
            target=(
                r"shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"
            ),
            processes=("Notepad.exe",),
            source="uwp",
        )
        controller = self.make_controller(apps=[uwp])
        controller.load_apps()

        exe = self.make_exe("notepad.exe")
        self.assertIs(controller.find_by_target(str(exe)), controller.apps[0])
        self.assertTrue(controller.is_listed(str(exe)))

        with self.assertRaises(ManualAppError):
            controller.add_manual_app("Блокнот", str(exe))

        self.assertEqual(load_apps_config(self.apps_path)["manual_apps"], [])

    def test_same_exe_with_other_args_is_not_listed(self) -> None:
        exe = self.make_exe("RiotClientServices.exe")
        controller = self.make_controller()
        controller.add_manual_app("Riot", str(exe), args=("--launch",))

        self.assertTrue(controller.is_listed(str(exe), ("--launch",)))
        self.assertTrue(controller.is_listed(str(exe)))

        added, errors = controller.add_running_apps(
            [
                RunningApplication(
                    "League",
                    str(exe),
                    100,
                    "RiotClientServices.exe",
                    args=("--game",),
                )
            ]
        )

        self.assertEqual(added, ["League"])
        self.assertEqual(errors, [])
        self.assertEqual(len(controller.apps), 2)

    def test_window_without_args_matches_shortcut_with_args(self) -> None:
        exe = self.make_exe("chrome.exe")
        controller = self.make_controller(
            apps=[
                AppInfo(
                    id="chrome",
                    name="Google Chrome",
                    target=str(exe),
                    args=("--source-shortcut-location=taskbar",),
                    processes=("chrome.exe",),
                )
            ]
        )
        controller.load_apps()

        self.assertTrue(controller.is_listed(str(exe)))
        self.assertTrue(controller.is_listed(str(exe), ()))

    def test_helper_of_listed_app_is_not_offered(self) -> None:
        folder = self.temp_dir / "Riot Client"
        folder.mkdir()
        services = folder / "RiotClientServices.exe"
        services.write_bytes(b"MZ")
        helper = folder / "RiotClientCrashHandler.exe"
        helper.write_bytes(b"MZ")

        controller = self.make_controller(
            apps=[
                AppInfo(
                    id="riot",
                    name="Riot Client",
                    target=str(services),
                    processes=("RiotClientServices.exe",),
                )
            ]
        )
        controller.load_apps()

        self.assertTrue(controller.is_listed(str(helper)))

    def test_add_running_apps_writes_config(self) -> None:
        exe = self.make_exe()
        controller = self.make_controller()

        added, errors = controller.add_running_apps(
            [RunningApplication("Мой инструмент", str(exe), 100, "tool.exe")]
        )

        self.assertEqual(added, ["Мой инструмент"])
        self.assertEqual(errors, [])
        self.assertEqual([app.name for app in controller.apps], ["Мой инструмент"])
        self.assertTrue(controller.is_listed(str(exe)))
        entry = load_apps_config(self.apps_path)["manual_apps"][0]
        self.assertEqual(entry["name"], "Мой инструмент")
        self.assertEqual(entry["target"], str(exe))

    def test_add_running_apps_continues_after_error(self) -> None:
        exe = self.make_exe()
        missing = self.temp_dir / "gone.exe"
        controller = self.make_controller()

        added, errors = controller.add_running_apps(
            [
                RunningApplication("Нет файла", str(missing), 1, "gone.exe"),
                RunningApplication("Есть файл", str(exe), 2, "tool.exe"),
            ]
        )

        self.assertEqual(added, ["Есть файл"])
        self.assertEqual(len(errors), 1)
        self.assertIn("Нет файла", errors[0])
        self.assertEqual([app.name for app in controller.apps], ["Есть файл"])

    def test_add_running_apps_keeps_command_line_args(self) -> None:
        exe = self.make_exe("winws2.exe")
        controller = self.make_controller()

        added, errors = controller.add_running_apps(
            [
                RunningApplication(
                    "zapret: general (ALT11)",
                    str(exe),
                    100,
                    "winws2.exe",
                    args=("--wf-tcp-out=80,443", "--new"),
                    window_title="zapret: general (ALT11)",
                )
            ]
        )

        self.assertEqual(added, ["zapret: general (ALT11)"])
        self.assertEqual(errors, [])
        self.assertEqual(controller.apps[0].args, ("--wf-tcp-out=80,443", "--new"))
        self.assertTrue(
            controller.is_listed(
                str(exe), ("--wf-tcp-out=80,443", "--new")
            )
        )
        self.assertTrue(controller.is_listed(str(exe)))

        added, errors = controller.add_running_apps(
            [
                RunningApplication(
                    "zapret: general",
                    str(exe),
                    101,
                    "winws2.exe",
                    args=("--wf-tcp-out=80",),
                )
            ]
        )

        self.assertEqual(added, ["zapret: general"])
        self.assertEqual(errors, [])
        self.assertEqual(len(controller.apps), 2)

    def test_importing_same_preset_twice_is_refused(self) -> None:
        exe = self.make_exe("winws2.exe")
        controller = self.make_controller()
        entry = RunningApplication(
            "zapret: general (ALT11)",
            str(exe),
            100,
            "winws2.exe",
            args=("--wf-tcp-out=80,443",),
        )

        controller.add_running_apps([entry])
        added, errors = controller.add_running_apps([entry])

        self.assertEqual(added, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("уже есть в списке", errors[0])
        self.assertEqual(len(controller.apps), 1)

    def test_running_applications_merges_processes_and_windows(self) -> None:
        exe = self.make_exe()
        process_entry = RunningApplication(
            "Инструмент", str(exe), 100, "tool.exe"
        )
        other = self.make_exe("other.exe")
        window_entry = RunningApplication(
            "other window",
            str(other),
            101,
            "other.exe",
            args=("--preset",),
            window_title="other window",
        )
        controller = self.make_controller(
            list_running=lambda: [process_entry],
            list_windows=lambda: [window_entry],
        )

        result = controller.running_applications()

        self.assertEqual([app.name for app in result], ["other window", "Инструмент"])
        self.assertEqual(result[0].args, ("--preset",))
        self.assertEqual(result[0].window_title, "other window")

    def test_running_applications_adds_window_title_to_process_entry(self) -> None:
        exe = self.make_exe()
        controller = self.make_controller(
            list_running=lambda: [
                RunningApplication("Инструмент", str(exe), 100, "tool.exe")
            ],
            list_windows=lambda: [
                RunningApplication(
                    "Инструмент",
                    str(exe),
                    100,
                    "tool.exe",
                    window_title="Инструмент — окно",
                )
            ],
        )

        result = controller.running_applications()

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].window_title, "Инструмент — окно")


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
        self.assertEqual(result.planned_close, [])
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

    def test_plan_preview_returns_rows(self) -> None:
        controller = self.make_controller(
            [NOTEPAD, CALC],
            snapshot=lambda: NOTEPAD_RUNNING,
        )
        controller.start()
        controller.select_all([CALC.id])

        overview = controller.plan_preview()

        self.assertIsNotNone(overview)
        self.assertEqual(
            [(row.name, row.section) for row in overview.start.rows],
            [("Калькулятор", PLAN_LAUNCH)],
        )
        self.assertFalse(overview.start.empty_selection)

    def test_plan_preview_has_stop_scenario(self) -> None:
        controller = self.make_controller(
            [NOTEPAD, CALC],
            snapshot=lambda: NOTEPAD_RUNNING,
        )
        controller.start()
        controller.select_all([NOTEPAD.id])

        preview = controller.plan_preview()

        self.assertIsNotNone(preview)
        self.assertEqual(
            [app.name for app in preview.stop.to_close], ["Блокнот"]
        )
        self.assertEqual(
            [app.name for app in preview.stop.not_running], []
        )

    def test_plan_preview_uses_given_snapshot(self) -> None:
        calls: list[int] = []

        def snapshot() -> ProcessSnapshot:
            calls.append(1)
            return ProcessSnapshot()

        controller = self.make_controller([NOTEPAD], snapshot=snapshot)
        controller.start()
        calls.clear()

        overview = controller.plan_preview(ProcessSnapshot())

        self.assertEqual(calls, [])
        self.assertIsNotNone(overview)
        self.assertEqual(overview.start.rows, [])
        self.assertEqual(overview.stop.to_close, [])

    def test_plan_preview_is_frozen_while_busy(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.busy = True

        self.assertIsNone(controller.plan_preview(ProcessSnapshot()))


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


class StopTest(ControllerTestBase):
    def test_stop_passes_selection_and_close_options(self) -> None:
        calls: list[tuple] = []

        def fake_close(selected, apps, **kwargs):
            calls.append((set(selected), list(apps), kwargs))
            return OperationResult(
                closed=["Блокнот"], planned_close=["Блокнот"], close_only=True
            )

        controller = self.make_controller([NOTEPAD, CALC], apply_close=fake_close)
        controller.start()
        controller.select_all([NOTEPAD.id])
        drain(controller)

        self.assertTrue(controller.stop())

        self.assertEqual(
            calls[0],
            (
                {NOTEPAD.id},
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
        self.assertTrue(events[1].payload.close_only)
        self.assertEqual(events[1].payload.closed, ["Блокнот"])
        self.assertFalse(controller.busy)

    def test_stop_does_not_use_run_action(self) -> None:
        calls: list[str] = []

        def fake_apply(_selected, _apps, **_kwargs):
            calls.append("run")
            return OperationResult()

        def fake_close(_selected, _apps, **_kwargs):
            calls.append("stop")
            return OperationResult(close_only=True)

        controller = self.make_controller(
            [NOTEPAD], apply=fake_apply, apply_close=fake_close
        )

        self.assertTrue(controller.stop())

        self.assertEqual(calls, ["stop"])

    def test_stop_error_becomes_event(self) -> None:
        def fake_close(*_args, **_kwargs):
            raise RuntimeError("процесс не отвечает")

        controller = self.make_controller([NOTEPAD], apply_close=fake_close)

        with self.assertLogs("controller", level="ERROR"):
            self.assertTrue(controller.stop())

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

    def test_request_snapshot_emits_event(self) -> None:
        marker = ProcessSnapshot(names={"marker.exe"})
        controller = self.make_controller(snapshot=lambda: marker)

        self.assertTrue(controller.request_snapshot())

        events = drain(controller)
        self.assertEqual([event.kind for event in events], ["snapshot"])
        self.assertIs(events[0].payload, marker)

    def test_request_snapshot_is_single_flight(self) -> None:
        marker = ProcessSnapshot(names={"marker.exe"})
        pending: list[Callable[[], None]] = []
        controller = self.make_controller(
            snapshot=lambda: marker, spawn=pending.append
        )

        self.assertTrue(controller.request_snapshot())
        self.assertFalse(controller.request_snapshot())
        self.assertEqual(len(pending), 1)

        pending.pop()()
        self.assertIs(drain(controller)[0].payload, marker)
        self.assertTrue(controller.request_snapshot())
        self.assertEqual(len(pending), 1)

    def test_request_snapshot_skips_while_busy(self) -> None:
        controller = self.make_controller(snapshot=lambda: ProcessSnapshot())
        controller.busy = True

        self.assertFalse(controller.request_snapshot())

    def test_ui_settings_have_safe_defaults(self) -> None:
        controller = self.make_controller()

        self.assertEqual(
            controller.ui_settings(),
            {
                "show_path": True,
                "show_checkboxes": True,
                "column_widths": dict(COLUMN_WIDTH_DEFAULTS),
                "column_widths_custom": True,
                "details_open": False,
                "filters_open": False,
                "active_filter": "all",
                "sort": {"key": "name", "descending": True},
                "geometry": "",
                "dialog_sizes": dict(DIALOG_SIZE_DEFAULTS),
                "small_column_widths": {},
                "language": "system",
                "theme": "dark",
                "accent": "mono",
            },
        )

    def test_language_and_theme_are_saved_and_validated(self) -> None:
        controller = self.make_controller()

        self.assertTrue(controller.set_ui_setting("language", "en"))
        self.assertTrue(controller.set_ui_setting("theme", "light"))
        self.assertTrue(controller.set_theme("system"))
        self.assertTrue(controller.set_accent("sage"))
        self.assertFalse(controller.set_ui_setting("language", "de"))
        self.assertFalse(controller.set_ui_setting("theme", "blue"))
        self.assertFalse(controller.set_ui_setting("accent", "blue"))
        self.assertFalse(controller.set_ui_setting("language", True))
        restored = self.make_controller()
        self.assertEqual(restored.ui_settings()["language"], "en")
        self.assertEqual(restored.ui_settings()["theme"], "system")
        self.assertEqual(restored.appearance_settings(), {"theme": "system", "accent": "sage"})

    def test_set_ui_setting_is_saved_immediately(self) -> None:
        controller = self.make_controller()

        self.assertTrue(controller.set_ui_setting("details_open", True))

        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertIs(raw["ui"]["details_open"], True)
        self.assertEqual(raw["schema_version"], SETTINGS_SCHEMA_VERSION)
        self.assertTrue(self.make_controller().ui_settings()["details_open"])

    def test_unknown_ui_setting_is_rejected(self) -> None:
        controller = self.make_controller()

        self.assertFalse(controller.set_ui_setting("details_opened", True))
        self.assertFalse(self.settings_path.exists())

    def test_filter_settings_are_saved_and_validated(self) -> None:
        controller = self.make_controller()

        self.assertTrue(controller.set_ui_setting("filters_open", False))
        self.assertTrue(controller.set_ui_setting("active_filter", "hidden"))
        self.assertEqual(controller.ui_settings()["filters_open"], False)
        self.assertEqual(controller.ui_settings()["active_filter"], "hidden")

        self.assertTrue(controller.set_ui_setting("active_filter", "protected"))
        self.assertTrue(controller.set_ui_setting("active_filter", "admin"))
        self.assertEqual(controller.ui_settings()["active_filter"], "admin")
        self.assertFalse(controller.set_ui_setting("active_filter", "bogus"))
        self.assertFalse(controller.set_ui_setting("active_filter", 1))
        self.assertEqual(controller.ui_settings()["active_filter"], "admin")
        restored = self.make_controller()
        self.assertEqual(restored.ui_settings()["filters_open"], False)
        self.assertEqual(restored.ui_settings()["active_filter"], "admin")

    def test_sort_settings_are_saved_and_validated(self) -> None:
        controller = self.make_controller()

        self.assertTrue(
            controller.set_ui_setting(
                "sort", {"key": "path", "descending": False, "extra": 1}
            )
        )
        self.assertEqual(
            controller.ui_settings()["sort"],
            {"key": "path", "descending": False},
        )
        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(
            raw["ui"]["sort"], {"key": "path", "descending": False}
        )
        self.assertTrue(
            controller.set_ui_setting("sort", {"key": "check", "descending": True})
        )
        self.assertEqual(
            controller.ui_settings()["sort"],
            {"key": "check", "descending": True},
        )
        self.assertFalse(
            controller.set_ui_setting("sort", {"key": "bogus", "descending": True})
        )
        self.assertFalse(
            controller.set_ui_setting("sort", {"key": "path", "descending": 1})
        )
        self.assertFalse(controller.set_ui_setting("sort", "path"))
        self.assertEqual(
            self.make_controller().ui_settings()["sort"],
            {"key": "check", "descending": True},
        )

        self.assertFalse(controller.set_ui_setting("sort_pinned", True))
        self.assertNotIn("sort_pinned", controller.ui_settings())
        self.assertNotIn(
            "sort_pinned", self.make_controller().ui_settings()
        )

    def test_wrong_ui_setting_type_is_rejected(self) -> None:
        controller = self.make_controller()

        self.assertFalse(controller.set_ui_setting("details_open", "нет"))
        self.assertEqual(controller.ui_settings()["details_open"], False)
        self.assertFalse(self.settings_path.exists())

    def test_flat_settings_survive_ui_change(self) -> None:
        save_settings(self.settings_path, {"graceful_close": False})
        controller = self.make_controller()

        self.assertTrue(controller.set_ui_setting("details_open", True))

        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertIs(raw["graceful_close"], False)
        self.assertIs(raw["ui"]["details_open"], True)

    def test_column_widths_are_normalized_before_save(self) -> None:
        controller = self.make_controller()

        self.assertTrue(
            controller.set_ui_setting(
                "column_widths",
                {"status": 5, "path": 99999, "bogus": "wide"},
            )
        )

        expected = dict(COLUMN_WIDTH_DEFAULTS)
        expected.update(status=40, path=4000)
        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["ui"]["column_widths"], expected)
        self.assertEqual(
            self.make_controller().ui_settings()["column_widths"], expected
        )

    def test_column_widths_reject_non_dict(self) -> None:
        controller = self.make_controller()

        self.assertFalse(controller.set_ui_setting("column_widths", 300))
        self.assertFalse(self.settings_path.exists())

    def test_dialog_sizes_are_normalized_and_saved(self) -> None:
        controller = self.make_controller()

        self.assertTrue(
            controller.set_ui_setting(
                "dialog_sizes",
                {"settings": [700, 500], "running_apps": [10, 9000]},
            )
        )
        expected = dict(DIALOG_SIZE_DEFAULTS)
        expected.update(settings=(700, 500), running_apps=(200, 4000))
        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(
            raw["ui"]["dialog_sizes"],
            {
                key: list(value) for key, value in expected.items()
            },
        )
        self.assertEqual(
            self.make_controller().ui_settings()["dialog_sizes"], expected
        )
        self.assertFalse(controller.set_ui_setting("dialog_sizes", []))
        self.assertFalse(controller.set_ui_setting("dialog_sizes", None))

    def test_reset_ui_settings_restores_defaults_and_persists(self) -> None:
        controller = self.make_controller()
        controller.set_ui_setting("show_path", True)
        controller.set_ui_setting("show_checkboxes", False)
        controller.set_ui_setting("details_open", True)
        controller.set_ui_setting("filters_open", True)
        controller.set_ui_setting("active_filter", "hidden")
        controller.set_ui_setting("sort", {"key": "path", "descending": False})
        controller.set_ui_setting(
            "column_widths",
            {"check": 60, "status": 200, "name": 400, "path": 350},
        )
        controller.set_ui_setting("geometry", "QUJD")
        controller.set_ui_setting("dialog_sizes", {"settings": [700, 500]})

        self.assertTrue(controller.reset_ui_settings())

        expected = self.make_controller().ui_settings()
        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["ui"]["column_widths"], dict(COLUMN_WIDTH_DEFAULTS))
        self.assertEqual(
            raw["ui"]["dialog_sizes"],
            {key: list(value) for key, value in DIALOG_SIZE_DEFAULTS.items()},
        )
        self.assertEqual(raw["ui"]["show_path"], True)
        self.assertEqual(raw["ui"]["filters_open"], False)
        self.assertEqual(raw["ui"]["details_open"], False)
        self.assertEqual(raw["ui"]["active_filter"], "all")
        self.assertEqual(raw["ui"]["sort"], {"key": "name", "descending": True})
        self.assertEqual(raw["ui"]["geometry"], "")
        self.assertEqual(raw["ui"]["column_widths_custom"], True)
        self.assertEqual(controller.ui_settings(), expected)
        self.assertEqual(
            expected,
            {
                "show_path": True,
                "show_checkboxes": True,
                "column_widths": dict(COLUMN_WIDTH_DEFAULTS),
                "column_widths_custom": True,
                "details_open": False,
                "filters_open": False,
                "active_filter": "all",
                "sort": {"key": "name", "descending": True},
                "geometry": "",
                "dialog_sizes": dict(DIALOG_SIZE_DEFAULTS),
                "small_column_widths": {},
                "language": "system",
                "theme": "dark",
                "accent": "mono",
            },
        )

    def test_reset_ui_settings_rolls_back_when_save_fails(self) -> None:
        controller = self.make_controller()
        controller.set_ui_setting("show_path", True)
        before = controller.ui_settings()

        with mock.patch.object(
            controller_module.storage, "save_settings", return_value=False
        ):
            self.assertFalse(controller.reset_ui_settings())

        self.assertEqual(controller.ui_settings(), before)
        self.assertTrue(
            self.make_controller().ui_settings()["show_path"]
        )


class PerformanceControllerTest(ControllerTestBase):
    def test_count_visible_matches_visible_apps(self) -> None:
        hidden = AppInfo(
            id="hid",
            name="Скрытая",
            target=r"C:\Tools\hid.exe",
            hidden=True,
        )
        favorite = AppInfo(
            id="fav",
            name="Любимая",
            target=r"C:\Tools\fav.exe",
            favorite=True,
        )
        controller = self.make_controller([NOTEPAD, CALC, hidden, favorite])

        cases = [
            ("", "all", ()),
            ("блок", "all", ()),
            ("no-such", "all", ()),
            ("is:hidden", "all", ()),
            ("is:running", "all", {NOTEPAD.id}),
            ("", "favorite", ()),
            ("", "running", {NOTEPAD.id, CALC.id}),
            ("", "hidden", ()),
        ]
        for query, filter_key, running in cases:
            with self.subTest(query=query, filter_key=filter_key):
                self.assertEqual(
                    controller.count_visible(query, filter_key, running),
                    len(
                        controller.visible_apps(query, filter_key, running)
                    ),
                )

    def test_prefill_from_cache_uses_loader_without_discovery(self) -> None:
        loads: list[int] = []

        def load_cached() -> list[AppInfo]:
            loads.append(1)
            return [NOTEPAD, CALC]

        controller = self.make_controller(
            load_cached=load_cached,
            discover=lambda _force: self.fail("discover не должен вызываться"),
        )
        self.assertEqual(controller.apps, [])
        self.assertTrue(controller.prefill_from_cache())
        self.assertEqual(
            [app.id for app in controller.apps], [NOTEPAD.id, CALC.id]
        )
        self.assertTrue(controller.prefill_from_cache())
        self.assertEqual(len(loads), 1)

    def test_prefill_from_cache_returns_false_without_loader(self) -> None:
        controller = self.make_controller([NOTEPAD])
        self.assertFalse(controller.prefill_from_cache())
        self.assertEqual(controller.apps, [])

    def test_deferred_saves_flush_latest_settings(self) -> None:
        controller = self.make_controller(
            [NOTEPAD, CALC], deferred_saves=True
        )
        self.addCleanup(controller.stop_settings_writer)
        controller.start()
        controller.select_all([NOTEPAD.id])
        controller.clear_all([NOTEPAD.id])
        controller.select_all([CALC.id])
        controller.set_ui_setting("details_open", True)
        self.assertTrue(controller.flush_settings())

        raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["selected_ids"], [CALC.id])
        self.assertIs(raw["ui"]["details_open"], True)

    def test_deferred_profile_save_keeps_rollback_on_failure(self) -> None:
        controller = self.make_controller(
            [NOTEPAD], deferred_saves=True
        )
        self.addCleanup(controller.stop_settings_writer)
        controller.start()
        drain(controller)
        with mock.patch.object(
            controller_module.storage, "save_settings", return_value=False
        ):
            self.assertIsNone(controller.save_profile("Работа", [NOTEPAD.id]))
        self.assertEqual(controller.get_profiles(), [])


class AppStateTest(ControllerTestBase):
    def start_with(
        self,
        apps: list[AppInfo],
        settings: dict | None = None,
    ) -> AppController:
        if settings:
            save_settings(self.settings_path, settings)
        controller = self.make_controller(apps)
        controller.start()
        drain(controller)
        return controller

    def saved_state(self) -> dict:
        return json.loads(
            self.settings_path.read_text(encoding="utf-8")
        ).get("app_state", {})

    def test_load_merges_saved_state_with_search_results(self) -> None:
        controller = self.start_with(
            [NOTEPAD],
            {
                "app_state": {
                    "notepad": {
                        "favorite": True,
                        "hidden": True,
                        "locked": True,
                        "run_as_admin": True,
                        "name": "Мой блокнот",
                    }
                }
            },
        )

        app = controller.apps[0]
        self.assertEqual(app.name, "Мой блокнот")
        self.assertEqual(app.custom_name, "Мой блокнот")
        self.assertEqual(app.original_name, "Блокнот")
        self.assertTrue(app.favorite)
        self.assertTrue(app.hidden)
        self.assertTrue(app.locked)
        self.assertTrue(app.run_as_admin)
        self.assertFalse(app.protected)
        self.assertTrue(app.is_protected)

    def test_status_is_saved_and_remerged(self) -> None:
        controller = self.start_with([NOTEPAD])

        self.assertTrue(
            controller.set_app_status("notepad", "favorite", True)
        )
        self.assertTrue(controller.apps[0].favorite)
        self.assertTrue(self.saved_state()["notepad"]["favorite"])

        self.assertTrue(
            controller.set_app_status("notepad", "locked", True)
        )
        self.assertTrue(controller.apps[0].is_protected)

        self.assertTrue(
            controller.set_app_status("notepad", "locked", False)
        )
        self.assertFalse(controller.apps[0].is_protected)
        self.assertNotIn("locked", self.saved_state()["notepad"])

    def test_status_change_keeps_selection(self) -> None:
        controller = self.start_with([NOTEPAD])
        controller.toggle("notepad")

        controller.set_app_status("notepad", "favorite", True)

        self.assertTrue(controller.is_selected("notepad"))

    def test_hiding_clears_selection(self) -> None:
        controller = self.start_with([NOTEPAD])
        controller.toggle("notepad")

        self.assertTrue(
            controller.set_app_status("notepad", "hidden", True)
        )

        self.assertFalse(controller.is_selected("notepad"))
        self.assertEqual(
            load_settings(self.settings_path)["selected_ids"], []
        )

    def test_loading_drops_hidden_apps_from_selection(self) -> None:
        controller = self.start_with(
            [NOTEPAD, CALC],
            {
                "selected_ids": ["notepad", "calc"],
                "app_state": {"notepad": {"hidden": True}},
            },
        )

        self.assertEqual(controller.selected_ids, {"calc"})

    def test_status_rejects_unknown_field_app_and_type(self) -> None:
        controller = self.start_with([NOTEPAD])

        self.assertFalse(
            controller.set_app_status("notepad", "system", True)
        )
        self.assertFalse(
            controller.set_app_status("missing", "favorite", True)
        )
        self.assertFalse(
            controller.set_app_status("notepad", "favorite", 1)
        )

    def test_system_protection_cannot_be_removed(self) -> None:
        system_notepad = AppInfo(
            id="notepad",
            name="Блокнот",
            target=r"C:\Windows\System32\notepad.exe",
            processes=("notepad.exe",),
            protected=True,
            system=True,
        )
        controller = self.start_with([system_notepad])

        controller.set_app_status("notepad", "locked", True)
        controller.set_app_status("notepad", "locked", False)

        app = controller.apps[0]
        self.assertTrue(app.system)
        self.assertTrue(app.protected)
        self.assertTrue(app.is_protected)

    def test_system32_app_without_protection_can_be_locked(self) -> None:
        notepad = AppInfo(
            id="notepad",
            name="Блокнот",
            target=r"C:\Windows\System32\notepad.exe",
            processes=("notepad.exe",),
            system=True,
        )
        controller = self.start_with([notepad])

        self.assertTrue(
            controller.set_app_status("notepad", "locked", True)
        )
        self.assertTrue(controller.apps[0].locked)
        self.assertFalse(controller.apps[0].protected)
        self.assertTrue(controller.apps[0].is_protected)

        self.assertTrue(
            controller.set_app_status("notepad", "locked", False)
        )
        self.assertFalse(controller.apps[0].is_protected)

    def test_hidden_is_stored_but_row_stays_visible_until_step_14(self) -> None:
        controller = self.start_with([NOTEPAD])

        controller.set_app_status("notepad", "hidden", True)

        self.assertTrue(controller.apps[0].hidden)
        self.assertEqual(
            [app.id for app in controller.visible_apps()], ["notepad"]
        )

    def test_rename_updates_search_and_survives_reload(self) -> None:
        controller = self.start_with([NOTEPAD])

        self.assertTrue(controller.rename_app("notepad", "Блокнотик"))

        app = controller.apps[0]
        self.assertEqual(app.name, "Блокнотик")
        self.assertEqual(app.custom_name, "Блокнотик")
        self.assertEqual(app.original_name, "Блокнот")
        self.assertEqual(
            self.saved_state()["notepad"]["name"], "Блокнотик"
        )
        self.assertEqual(
            [item.id for item in controller.visible_apps("блокнотик")],
            ["notepad"],
        )
        self.assertEqual(
            [item.id for item in controller.visible_apps("блокнот")],
            ["notepad"],
        )

        reloaded = self.make_controller([NOTEPAD])
        reloaded.start()

        self.assertEqual(reloaded.apps[0].name, "Блокнотик")

    def test_rename_rejects_empty_name(self) -> None:
        controller = self.start_with([NOTEPAD])

        self.assertFalse(controller.rename_app("notepad", "   "))
        self.assertFalse(controller.rename_app("missing", "Новое"))
        self.assertEqual(controller.apps[0].name, "Блокнот")

    def test_reset_name_returns_original(self) -> None:
        controller = self.start_with([NOTEPAD])
        controller.rename_app("notepad", "Блокнотик")

        self.assertTrue(controller.reset_name("notepad"))

        app = controller.apps[0]
        self.assertEqual(app.name, "Блокнот")
        self.assertEqual(app.custom_name, "")
        self.assertEqual(app.original_name, "Блокнот")
        self.assertNotIn("name", self.saved_state().get("notepad", {}))

    def test_rename_to_original_clears_custom_name(self) -> None:
        controller = self.start_with([NOTEPAD])
        controller.rename_app("notepad", "Блокнотик")

        self.assertTrue(controller.rename_app("notepad", "Блокнот"))

        self.assertEqual(controller.apps[0].custom_name, "")
        self.assertNotIn("notepad", self.saved_state())

    def test_state_for_unknown_app_is_ignored(self) -> None:
        controller = self.start_with(
            [NOTEPAD], {"app_state": {"ghost": {"favorite": True}}}
        )

        self.assertEqual(len(controller.apps), 1)
        self.assertEqual(controller.apps[0].name, "Блокнот")


class SecuritySettingsTest(ControllerTestBase):
    def make_console(self) -> AppInfo:
        return AppInfo(
            id="cmd",
            name="Командная строка",
            target=r"C:\Windows\System32\cmd.exe",
            processes=("cmd.exe",),
            protected=True,
            system=True,
        )

    @staticmethod
    def app_by_id(controller: AppController, app_id: str) -> AppInfo:
        return next(app for app in controller.apps if app.id == app_id)

    def test_defaults_and_validation(self) -> None:
        controller = self.make_controller()

        self.assertEqual(
            controller.security_settings(),
            {"allow_close_system_protected": False},
        )
        self.assertFalse(controller.set_security_setting("unknown", True))
        self.assertFalse(
            controller.set_security_setting(
                "allow_close_system_protected", 1
            )
        )

    def test_toggle_remerges_persists_and_logs(self) -> None:
        console = self.make_console()
        locked = AppInfo(
            id="locked",
            name="Замок",
            target=r"C:\Tools\locked.exe",
            processes=("locked.exe",),
            locked=True,
        )
        controller = self.make_controller(apps=[console, locked], snapshot=lambda: ProcessSnapshot())
        controller.load_apps()
        drain(controller)
        controller.set_app_status("locked", "locked", True)

        self.assertTrue(self.app_by_id(controller, "cmd").system_protected)
        self.assertTrue(controller.set_security_setting(
            "allow_close_system_protected", True
        ))
        self.assertEqual(
            load_settings(self.settings_path)["security"],
            {"allow_close_system_protected": True},
        )
        allowed = self.app_by_id(controller, "cmd")
        self.assertTrue(allowed.protected)
        self.assertTrue(allowed.allow_protected_close)
        self.assertFalse(allowed.system_protected)
        self.assertFalse(allowed.is_protected)
        self.assertTrue(self.app_by_id(controller, "locked").is_protected)

        events = drain(controller)
        self.assertIn(
            "Защита системных утилит и консолей отключена",
            "\n".join(
                str(event.payload) for event in events if event.kind == "log"
            ),
        )
        self.assertIn("apps", [event.kind for event in events])

        self.assertTrue(controller.set_security_setting(
            "allow_close_system_protected", False
        ))
        restored = self.app_by_id(controller, "cmd")
        self.assertFalse(restored.allow_protected_close)
        self.assertTrue(restored.system_protected)
        self.assertTrue(restored.is_protected)

    def test_enabled_setting_warns_on_startup(self) -> None:
        save_settings(
            self.settings_path,
            {"security": {"allow_close_system_protected": True}},
        )
        controller = self.make_controller(apps=[self.make_console()])

        controller.load_apps()

        logs = [
            str(event.payload)
            for event in drain(controller)
            if event.kind == "log"
        ]
        self.assertTrue(
            any(
                "Защита системных утилит и консолей отключена" in line
                for line in logs
            ),
            logs,
        )

    def test_lock_status_allowed_for_system_protected_when_enabled(self) -> None:
        console = self.make_console()
        controller = self.make_controller(apps=[console], snapshot=lambda: ProcessSnapshot())
        controller.load_apps()
        drain(controller)

        blocked = controller.set_apps_status(["cmd"], "locked", True)
        self.assertIsNone(blocked)

        controller.set_security_setting("allow_close_system_protected", True)
        drain(controller)
        allowed = controller.set_apps_status(["cmd"], "locked", True)
        self.assertIsNotNone(allowed)
        self.assertTrue(self.app_by_id(controller, "cmd").locked)

    def test_profile_plan_uses_enabled_setting(self) -> None:
        console = self.make_console()
        snapshot = ProcessSnapshot(names={"cmd.exe"})
        controller = self.make_controller(
            apps=[console], snapshot=lambda: snapshot
        )
        controller.load_apps()
        drain(controller)

        before = controller.plan_draft_profile([], [], "all_others", snapshot)
        self.assertEqual(before.to_close, [])
        self.assertEqual(
            [app.id for app in before.protected_skipped], ["cmd"]
        )

        controller.set_security_setting("allow_close_system_protected", True)
        after = controller.plan_draft_profile([], [], "all_others", snapshot)
        self.assertEqual([app.id for app in after.to_close], ["cmd"])


class ScanSourcesTest(ControllerTestBase):
    def test_defaults_and_persistence(self) -> None:
        controller = self.make_controller()

        self.assertEqual(
            controller.scan_sources(),
            {
                "shortcuts": True,
                "registry": True,
                "uwp": True,
                "portable": True,
            },
        )
        self.assertTrue(
            controller.set_scan_sources(
                {"shortcuts": False, "uwp": "нет", "bogus": True}
            )
        )
        self.assertEqual(
            controller.scan_sources(),
            {
                "shortcuts": False,
                "registry": True,
                "uwp": True,
                "portable": True,
            },
        )
        self.assertEqual(
            load_settings(self.settings_path)["scan_sources"],
            {
                "shortcuts": False,
                "registry": True,
                "uwp": True,
                "portable": True,
            },
        )
        self.assertTrue(controller.set_scan_sources(["registry", "portable"]))
        self.assertEqual(
            controller.scan_sources(),
            {
                "shortcuts": False,
                "registry": True,
                "uwp": False,
                "portable": True,
            },
        )
        self.assertFalse(controller.set_scan_sources(42))

    def test_first_run_detection(self) -> None:
        self.assertTrue(self.make_controller().is_first_run)

        save_settings(self.settings_path, {"schema_version": 8})
        self.assertFalse(self.make_controller().is_first_run)

        self.settings_path.unlink()
        with mock.patch.object(controller_module, "has_cache", return_value=True):
            controller = AppController(
                settings_path=self.settings_path,
                apps_path=self.apps_path,
                discover=controller_module.load_or_discover,
                apply=apply_actions,
                apply_close=apply_close_actions,
                apply_profile=apply_profile_actions,
                snapshot=lambda: ProcessSnapshot(),
                spawn=run_inline,
                list_running=lambda: [],
                list_windows=lambda: [],
                cache_time=lambda: None,
            )
        self.assertFalse(controller.is_first_run)

    def test_standard_discovery_receives_configured_sources(self) -> None:
        calls: list[tuple[bool, object]] = []

        def fake_standard(force: bool = False, sources=None) -> list[AppInfo]:
            calls.append((force, sources))
            return [NOTEPAD]

        with mock.patch.object(
            controller_module, "load_or_discover", side_effect=fake_standard
        ):
            standard = controller_module.load_or_discover
            controller = AppController(
                settings_path=self.settings_path,
                apps_path=self.apps_path,
                discover=standard,
                apply=apply_actions,
                apply_close=apply_close_actions,
                apply_profile=apply_profile_actions,
                snapshot=lambda: ProcessSnapshot(),
                spawn=run_inline,
                list_running=lambda: [],
                list_windows=lambda: [],
                cache_time=lambda: None,
            )
            controller.set_scan_sources(
                {"shortcuts": True, "registry": False, "uwp": False, "portable": True}
            )
            controller.load_apps(force=True)
            drain(controller)

        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0])
        self.assertEqual(
            calls[0][1],
            {"shortcuts": True, "registry": False, "uwp": False, "portable": True},
        )
        # Убедиться, что выключенные пункты реально отфильтровываются
        # при передаче словаря в discovery (баг «возвращает всё»).
        import discovery

        self.assertEqual(
            discovery.normalize_scan_sources(calls[0][1]),
            {"shortcuts", "portable"},
        )

    def test_busy_reason_is_reported_and_cleared(self) -> None:
        workers: list = []
        controller = self.make_controller([NOTEPAD], spawn=workers.append)

        self.assertTrue(controller.load_apps(force=True))
        self.assertEqual(controller.busy_reason, "Обновление списка…")
        self.assertTrue(controller.busy_hides_rows)
        events = drain(controller)
        self.assertEqual(events[0].kind, "busy")

        workers[0]()
        self.assertFalse(controller.busy)
        self.assertEqual(controller.busy_reason, "")
        self.assertFalse(controller.busy_hides_rows)

        calls: list[tuple] = []

        def fake_apply(*args, **kwargs):
            calls.append((args, kwargs))
            return OperationResult()

        workers = []
        controller = self.make_controller(
            [NOTEPAD], apply=fake_apply, spawn=workers.append
        )
        controller.start()
        workers[-1]()
        drain(controller)
        controller.toggle(NOTEPAD.id)
        self.assertTrue(controller.run())
        self.assertEqual(
            controller.busy_reason, "Запуск выбранных приложений…"
        )
        self.assertFalse(controller.busy_hides_rows)
        workers[-1]()
        self.assertEqual(len(calls), 1)
        self.assertEqual(controller.busy_reason, "")
        self.assertFalse(controller.busy)


class BatchStatusTest(ControllerTestBase):
    """Массовые статусы: один вызов, одно сохранение, снимок для отмены."""

    def started(self, apps: list[AppInfo]) -> AppController:
        controller = self.make_controller(apps)
        controller.start()
        drain(controller)
        return controller

    def test_batch_sets_status_with_one_save_and_one_event(self) -> None:
        controller = self.started([NOTEPAD, CALC])

        with mock.patch.object(
            controller, "save_settings", wraps=controller.save_settings
        ) as save:
            snapshot = controller.set_apps_status(
                ["notepad", "calc"], "favorite", True
            )

        self.assertEqual(save.call_count, 1)
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertTrue(snapshot.changed)
        self.assertEqual(set(snapshot.app_ids), {"notepad", "calc"})
        self.assertEqual(
            [event.kind for event in drain(controller)], ["apps"]
        )
        self.assertEqual(
            [app.favorite for app in controller.apps], [True, True]
        )
        self.assertTrue(
            load_settings(self.settings_path)["app_state"]["notepad"][
                "favorite"
            ]
        )

    def test_favorite_and_hidden_are_mutually_exclusive(self) -> None:
        controller = self.started([NOTEPAD, CALC])
        controller.set_app_status("notepad", "hidden", True)

        controller.set_apps_status(
            ["notepad", "calc"], "favorite", True
        )

        notepad = next(app for app in controller.apps if app.id == "notepad")
        self.assertFalse(notepad.hidden)
        self.assertTrue(notepad.favorite)

        controller.set_apps_status(["notepad", "calc"], "hidden", True)

        notepad = next(app for app in controller.apps if app.id == "notepad")
        self.assertFalse(notepad.favorite)
        self.assertTrue(notepad.hidden)

    def test_hidden_clears_selection_and_undo_restores_it(self) -> None:
        controller = self.started([NOTEPAD, CALC])
        controller.toggle("notepad")
        controller.toggle("calc")

        snapshot = controller.set_apps_status(
            ["notepad", "calc"], "hidden", True
        )

        assert snapshot is not None
        self.assertEqual(controller.selected_ids, set())
        self.assertTrue(all(app.hidden for app in controller.apps))

        redo = controller.restore_apps_state(snapshot)

        self.assertIsNotNone(redo)
        self.assertEqual(controller.selected_ids, {"notepad", "calc"})
        self.assertFalse(any(app.hidden for app in controller.apps))

        self.assertIsNotNone(controller.restore_apps_state(redo))
        self.assertEqual(controller.selected_ids, set())
        self.assertTrue(all(app.hidden for app in controller.apps))

    def test_restore_returns_previous_statuses(self) -> None:
        controller = self.started([NOTEPAD, CALC])
        controller.set_app_status("notepad", "favorite", True)

        snapshot = controller.set_apps_status(
            ["notepad", "calc"], "run_as_admin", True
        )
        self.assertTrue(controller.restore_apps_state(snapshot))

        notepad = next(app for app in controller.apps if app.id == "notepad")
        calc = next(app for app in controller.apps if app.id == "calc")
        self.assertTrue(notepad.favorite)
        self.assertFalse(notepad.run_as_admin)
        self.assertFalse(calc.run_as_admin)

    def test_lock_skips_system_protected_apps(self) -> None:
        protected = AppInfo(
            id="prot",
            name="Защищённое",
            target=r"C:\prot.exe",
            protected=True,
        )
        controller = self.started([NOTEPAD, protected])

        snapshot = controller.set_apps_status(
            ["notepad", "prot"], "locked", True
        )

        assert snapshot is not None
        self.assertEqual(snapshot.app_ids, ("notepad",))
        notepad = next(app for app in controller.apps if app.id == "notepad")
        protected_app = next(
            app for app in controller.apps if app.id == "prot"
        )
        self.assertTrue(notepad.locked)
        self.assertFalse(protected_app.locked)
        self.assertTrue(protected_app.is_protected)

    def test_batch_without_changes_is_not_marked_changed(self) -> None:
        controller = self.started([NOTEPAD])

        first = controller.set_apps_status(["notepad"], "favorite", True)
        drain(controller)
        second = controller.set_apps_status(["notepad"], "favorite", True)

        assert first is not None and second is not None
        self.assertTrue(first.changed)
        self.assertFalse(second.changed)
        self.assertEqual(drain(controller), [])

    def test_batch_rejects_bad_input(self) -> None:
        controller = self.started([NOTEPAD])

        self.assertIsNone(
            controller.set_apps_status(["notepad"], "system", True)
        )
        self.assertIsNone(
            controller.set_apps_status(["notepad"], "favorite", 1)
        )
        self.assertIsNone(
            controller.set_apps_status(["missing"], "favorite", True)
        )
        self.assertIsNone(controller.set_apps_status([], "favorite", True))

        controller.busy = True
        self.assertIsNone(
            controller.set_apps_status(["notepad"], "favorite", True)
        )


class QuickActionTest(ControllerTestBase):
    def make_exe(self, name: str = "tool.exe") -> Path:
        directory = self.temp_dir / "Tools"
        directory.mkdir(parents=True, exist_ok=True)
        exe = directory / name
        exe.write_bytes(b"MZ")
        return exe

    def make_manual_controller(self) -> tuple[AppController, AppInfo]:
        exe = self.make_exe()
        controller = self.make_controller()
        controller.add_manual_app("Мой инструмент", str(exe))
        drain(controller)
        return controller, controller.apps[0]

    def test_launch_one_runs_in_background_and_reports_result(self) -> None:
        controller, app = self.make_manual_controller()

        with mock.patch.object(
            controller_module, "launch_app", return_value=(True, "")
        ) as launch:
            self.assertTrue(controller.launch_one(app.id))

        launch.assert_called_once()
        self.assertFalse(controller.app_busy(app.id))
        events = [event for event in drain(controller) if event.kind == "app_action"]
        self.assertEqual(
            [(event.payload["busy"], event.payload["ok"]) for event in events],
            [(True, True), (False, True)],
        )
        self.assertIn("Запущено", events[-1].payload["message"])

    def test_launch_one_reports_already_running_as_success(self) -> None:
        controller, app = self.make_manual_controller()

        with mock.patch.object(
            controller_module,
            "launch_app",
            return_value=(False, ALREADY_RUNNING),
        ):
            self.assertTrue(controller.launch_one(app.id))

        done = [
            event.payload
            for event in drain(controller)
            if event.kind == "app_action" and not event.payload["busy"]
        ]
        self.assertTrue(done[0]["ok"])
        self.assertIn("уже запущено", done[0]["message"])

    def test_launch_one_reports_error(self) -> None:
        controller, app = self.make_manual_controller()

        with mock.patch.object(
            controller_module, "launch_app", return_value=(False, "файл не найден")
        ):
            controller.launch_one(app.id)

        done = [
            event.payload
            for event in drain(controller)
            if event.kind == "app_action" and not event.payload["busy"]
        ]
        self.assertFalse(done[0]["ok"])
        self.assertIn("файл не найден", done[0]["message"])

    def test_launch_one_is_refused_while_app_is_busy(self) -> None:
        controller, app = self.make_manual_controller()
        workers: list = []
        controller._spawn = workers.append

        self.assertTrue(controller.launch_one(app.id))
        self.assertTrue(controller.app_busy(app.id))
        self.assertFalse(controller.launch_one(app.id))
        self.assertEqual(len(workers), 1)

        with mock.patch.object(
            controller_module, "launch_app", return_value=(True, "")
        ):
            workers[0]()

        self.assertFalse(controller.app_busy(app.id))

    def test_close_one_uses_close_options_and_reports(self) -> None:
        controller, app = self.make_manual_controller()
        controller.settings["graceful_timeout_seconds"] = 3.0

        outcome = CloseOutcome(matched=1, graceful_closed=True)
        with mock.patch.object(
            controller_module, "close_app", return_value=outcome
        ) as close:
            self.assertTrue(controller.close_one(app.id))

        self.assertEqual(close.call_args.kwargs["graceful_timeout"], 3.0)
        done = [
            event.payload
            for event in drain(controller)
            if event.kind == "app_action" and not event.payload["busy"]
        ]
        self.assertTrue(done[0]["ok"])
        self.assertEqual(done[0]["action"], "close")

    def test_close_one_refuses_protected_app(self) -> None:
        controller, app = self.make_manual_controller()
        protected = AppInfo(
            id=app.id,
            name=app.name,
            target=app.target,
            args=app.args,
            processes=app.processes,
            working_directory=app.working_directory,
            source=app.source,
            protected=True,
        )
        controller.apps = [protected]
        controller._base_apps = [protected]

        with mock.patch.object(controller_module, "close_app") as close:
            self.assertFalse(controller.close_one(app.id))

        close.assert_not_called()
        self.assertIn("защищено", drain(controller)[0].payload)

    def test_close_one_reports_awaiting_user(self) -> None:
        controller, app = self.make_manual_controller()
        outcome = CloseOutcome(matched=1, awaiting_user=True)

        with mock.patch.object(
            controller_module, "close_app", return_value=outcome
        ):
            controller.close_one(app.id)

        done = [
            event.payload
            for event in drain(controller)
            if event.kind == "app_action" and not event.payload["busy"]
        ]
        self.assertFalse(done[0]["ok"])
        self.assertIn("не закрыто", done[0]["message"])

    def test_remove_manual_app_deletes_record_and_selection(self) -> None:
        controller, app = self.make_manual_controller()
        controller.toggle(app.id)

        with mock.patch.object(
            controller_module, "close_app", return_value=CloseOutcome()
        ) as close:
            self.assertTrue(controller.remove_manual_app(app.id))

        close.assert_called_once()  # запущен ли процесс, решает close_app
        self.assertEqual(controller.apps, [])
        self.assertEqual(load_apps_config(self.apps_path)["manual_apps"], [])
        self.assertNotIn(app.id, load_settings(self.settings_path)["selected_ids"])
        messages = [
            event.payload for event in drain(controller) if event.kind == "log"
        ]
        self.assertIn("Удалено: Мой инструмент", messages)

    def test_remove_manual_app_closes_running_app(self) -> None:
        controller, app = self.make_manual_controller()
        outcome = CloseOutcome(matched=1, graceful_closed=True)

        with mock.patch.object(
            controller_module, "close_app", return_value=outcome
        ) as close:
            controller.remove_manual_app(app.id)

        self.assertEqual(close.call_args.args[0].name, "Мой инструмент")
        self.assertIn(
            "Закрыто: Мой инструмент",
            [
                event.payload
                for event in drain(controller)
                if event.kind == "log"
            ],
        )

    def test_remove_refuses_discovered_app(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()

        self.assertFalse(controller.remove_manual_app(NOTEPAD.id))
        self.assertEqual(len(controller.apps), 1)

    def test_remove_refuses_protected_manual_app(self) -> None:
        save_apps_config(
            self.apps_path,
            {
                "manual_apps": [],
                "never_close_processes": ["tool.exe"],
            },
        )
        controller, app = self.make_manual_controller()

        self.assertTrue(app.is_protected)
        self.assertFalse(controller.remove_manual_app(app.id))
        self.assertEqual(len(controller.apps), 1)

    def test_remove_refuses_while_busy(self) -> None:
        controller, app = self.make_manual_controller()
        controller.busy = True

        self.assertFalse(controller.remove_manual_app(app.id))
        self.assertEqual(len(controller.apps), 1)

    def test_remove_storage_error_keeps_record(self) -> None:
        controller, app = self.make_manual_controller()
        self.apps_path.write_text("oops", encoding="utf-8")

        self.assertFalse(controller.remove_manual_app(app.id))
        self.assertEqual(len(controller.apps), 1)
        self.assertIn(
            "error", [event.kind for event in drain(controller)]
        )

    def test_favorite_and_hidden_are_mutually_exclusive(self) -> None:
        controller, app = self.make_manual_controller()

        self.assertTrue(controller.set_app_status(app.id, "favorite", True))
        self.assertTrue(controller.apps[0].favorite)
        self.assertFalse(controller.apps[0].hidden)

        self.assertTrue(controller.set_app_status(app.id, "hidden", True))
        self.assertFalse(controller.apps[0].favorite)
        self.assertTrue(controller.apps[0].hidden)

        self.assertTrue(controller.set_app_status(app.id, "favorite", True))
        self.assertTrue(controller.apps[0].favorite)
        self.assertFalse(controller.apps[0].hidden)

    def test_disabling_status_keeps_the_other_off(self) -> None:
        controller, app = self.make_manual_controller()
        controller.set_app_status(app.id, "favorite", True)

        self.assertTrue(controller.set_app_status(app.id, "favorite", False))
        self.assertFalse(controller.apps[0].favorite)
        self.assertFalse(controller.apps[0].hidden)


class ArchitectureTest(unittest.TestCase):
    def test_controller_does_not_depend_on_tkinter(self) -> None:
        source = Path(controller_module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import tkinter", source)
        self.assertNotIn("from tkinter", source)

    def test_controller_does_not_depend_on_qt(self) -> None:
        source = Path(controller_module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import PySide6", source)
        self.assertNotIn("from PySide6", source)

    def test_gui_qt_does_not_contain_business_logic(self) -> None:
        source = (
            Path(controller_module.__file__).parent / "gui_qt.py"
        ).read_text(encoding="utf-8")
        for forbidden in (
            "apply_actions",
            "load_or_discover",
            "from discovery",
            "import storage",
            "running_process_snapshot",
        ):
            self.assertNotIn(
                forbidden,
                source,
                f"gui_qt.py не должен использовать {forbidden}",
            )


class ProfileControllerTest(ControllerTestBase):
    def test_profiles_load_from_settings_and_prune_missing_apps(self) -> None:
        save_settings(
            self.settings_path,
            {
                "profiles": [
                    {
                        "id": "work",
                        "name": "Работа",
                        "app_ids": [NOTEPAD.id, "gone", NOTEPAD.id],
                        "close_app_ids": [CALC.id, "gone", NOTEPAD.id],
                        "close_unselected": False,
                        "color": "#0f7b0f",
                        "order": 0,
                    },
                    {
                        "id": "empty",
                        "name": "Пустой",
                        "app_ids": ["gone"],
                        "close_app_ids": ["gone"],
                        "order": 1,
                    },
                ]
            },
        )
        controller = self.make_controller([NOTEPAD, CALC])

        controller.start()

        profiles = controller.get_profiles()
        self.assertEqual([item.id for item in profiles], ["work", "empty"])
        self.assertEqual(profiles[0].app_ids, (NOTEPAD.id,))
        self.assertEqual(profiles[0].close_app_ids, (CALC.id,))
        self.assertEqual(profiles[0].color, "#0f7b0f")
        self.assertEqual(profiles[0].close_mode, "selected")
        self.assertEqual(profiles[1].app_ids, ())
        self.assertEqual(profiles[1].close_app_ids, ())
        self.assertEqual(profiles[1].close_mode, "all_others")
        events = drain(controller)
        profile_events = [e for e in events if e.kind == "profiles"]
        self.assertEqual(len(profile_events), 1)
        self.assertEqual(len(profile_events[0].payload), 2)
        stored = load_settings(self.settings_path)["profiles"]
        self.assertEqual(stored[0]["app_ids"], [NOTEPAD.id])
        self.assertEqual(stored[0]["close_app_ids"], [CALC.id])
        self.assertEqual(stored[0]["close_mode"], "selected")
        self.assertEqual(stored[0]["color"], "#0f7b0f")
        self.assertEqual(stored[1]["app_ids"], [])
        self.assertEqual(stored[1]["close_app_ids"], [])
        self.assertEqual(stored[1]["close_mode"], "all_others")
        self.assertNotIn("close_unselected", stored[0])
        self.assertNotIn("close_unselected", stored[1])

    def test_profile_from_dict_migrates_legacy_close_unselected(self) -> None:
        legacy_all = controller_module._profile_from_dict(
            {
                "id": "a",
                "name": "A",
                "close_unselected": True,
                "close_app_ids": ["x"],
            }
        )
        legacy_selected = controller_module._profile_from_dict(
            {
                "id": "b",
                "name": "B",
                "close_unselected": False,
                "close_app_ids": ["x"],
            }
        )

        self.assertEqual(legacy_all.close_mode, "all_others")
        self.assertEqual(legacy_all.close_app_ids, ())
        self.assertEqual(legacy_selected.close_mode, "selected")
        self.assertEqual(legacy_selected.close_app_ids, ("x",))
        self.assertEqual(
            controller_module._profile_to_dict(legacy_selected)["close_mode"],
            "selected",
        )

    def test_profiles_without_changes_do_not_emit_profiles_event(self) -> None:
        save_settings(
            self.settings_path,
            {
                "profiles": [
                    {"id": "work", "name": "Работа", "app_ids": [NOTEPAD.id]}
                ]
            },
        )
        controller = self.make_controller([NOTEPAD])
        controller.start()

        self.assertNotIn("profiles", [event.kind for event in drain(controller)])

    def test_save_profile_creates_persisted_profile(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        drain(controller)

        created = controller.save_profile(
            "  Работа  ",
            [CALC.id, NOTEPAD.id, CALC.id, "gone", 5],
            close_mode="selected",
        )

        self.assertIsNotNone(created)
        assert created is not None
        self.assertTrue(created.id.startswith("profile-"))
        self.assertEqual(created.name, "Работа")
        self.assertEqual(created.app_ids, (CALC.id, NOTEPAD.id))
        self.assertEqual(created.close_mode, "selected")
        self.assertEqual(created.order, 0)
        self.assertEqual(controller.get_profiles(), [created])
        self.assertEqual(
            [event.kind for event in drain(controller)], ["profiles"]
        )
        restored = self.make_controller([NOTEPAD, CALC])
        self.assertEqual(restored.get_profiles(), [created])

    def test_save_profile_defaults_close_mode_to_all_others(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()

        profile = controller.save_profile("Один", [NOTEPAD.id])

        assert profile is not None
        self.assertEqual(profile.close_mode, "all_others")
        self.assertEqual(profile.app_ids, (NOTEPAD.id,))
        self.assertEqual(profile.close_app_ids, ())
        self.assertEqual(profile.color, PROFILE_COLORS[0])

    def test_save_profile_stores_close_list_and_color(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        drain(controller)

        profile = controller.save_profile(
            "Работа",
            [NOTEPAD.id],
            close_mode="selected",
            close_app_ids=[CALC.id, NOTEPAD.id, CALC.id, "gone", 3],
            color="#8A5CF6",
        )

        assert profile is not None
        self.assertEqual(profile.app_ids, (NOTEPAD.id,))
        self.assertEqual(profile.close_mode, "selected")
        self.assertEqual(profile.close_app_ids, (CALC.id,))
        self.assertEqual(profile.color, "#8a5cf6")
        self.assertEqual(
            [event.kind for event in drain(controller)], ["profiles"]
        )
        stored = load_settings(self.settings_path)["profiles"][0]
        self.assertEqual(stored["close_app_ids"], [CALC.id])
        self.assertEqual(stored["color"], "#8a5cf6")

    def test_save_profile_keeps_close_list_only_for_selected_and_except(
        self,
    ) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()

        none_profile = controller.save_profile(
            "Ничего",
            [NOTEPAD.id],
            "none",
            close_app_ids=[CALC.id],
        )
        all_others = controller.save_profile(
            "Остальные",
            [NOTEPAD.id],
            "all_others",
            close_app_ids=[CALC.id],
        )
        all_except = controller.save_profile(
            "Все кроме",
            [NOTEPAD.id],
            "all_except",
            close_app_ids=[CALC.id, NOTEPAD.id],
        )
        selected = controller.save_profile(
            "Выбранные",
            [NOTEPAD.id],
            "selected",
            close_app_ids=[CALC.id],
        )

        assert None not in (none_profile, all_others, all_except, selected)
        assert none_profile is not None
        assert all_others is not None
        assert all_except is not None
        assert selected is not None
        self.assertEqual(none_profile.close_app_ids, ())
        self.assertEqual(all_others.close_app_ids, ())
        self.assertEqual(all_except.close_app_ids, (CALC.id,))
        self.assertEqual(selected.close_app_ids, (CALC.id,))

    def test_save_profile_updates_existing_in_place(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        first = controller.save_profile("Работа", [NOTEPAD.id])
        second = controller.save_profile("Учёба", [CALC.id])
        assert first is not None and second is not None
        drain(controller)

        updated = controller.save_profile(
            "Дела",
            [CALC.id],
            close_mode="selected",
            close_app_ids=[NOTEPAD.id],
            profile_id=first.id,
        )

        assert updated is not None
        self.assertEqual(updated.id, first.id)
        self.assertEqual(updated.order, first.order)
        self.assertEqual(updated.name, "Дела")
        self.assertEqual(updated.app_ids, (CALC.id,))
        self.assertEqual(updated.close_mode, "selected")
        self.assertEqual(updated.close_app_ids, (NOTEPAD.id,))
        self.assertEqual(
            [item.id for item in controller.get_profiles()],
            [first.id, second.id],
        )

    def test_save_profile_rejects_bad_input(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()

        self.assertIsNone(controller.save_profile("   ", [NOTEPAD.id]))
        self.assertIsNone(controller.save_profile("Имя", [NOTEPAD.id], 1))
        self.assertIsNone(
            controller.save_profile("Имя", [NOTEPAD.id], "bad")
        )
        self.assertIsNone(
            controller.save_profile(
                "Имя", [NOTEPAD.id], color="#ffffff"
            )
        )
        self.assertIsNone(
            controller.save_profile(
                "Имя", [NOTEPAD.id], close_app_ids=NOTEPAD.id
            )
        )
        self.assertIsNone(
            controller.save_profile(
                "Имя", [NOTEPAD.id], profile_id="missing"
            )
        )
        self.assertEqual(controller.get_profiles(), [])

    def test_save_profile_unloaded_keeps_ids_until_apps_load(self) -> None:
        controller = self.make_controller([NOTEPAD])

        created = controller.save_profile("Заранее", ["future", NOTEPAD.id])

        assert created is not None
        self.assertEqual(created.app_ids, ("future", NOTEPAD.id))
        controller.start()
        assert controller.get_profiles()[0].app_ids == (NOTEPAD.id,)

    def test_delete_profile_removes_and_reindexes(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        first = controller.save_profile("Первый", [NOTEPAD.id])
        second = controller.save_profile("Второй", [CALC.id])
        third = controller.save_profile("Третий", [NOTEPAD.id])
        assert first is not None and second is not None and third is not None
        drain(controller)

        self.assertTrue(controller.delete_profile(second.id))
        self.assertFalse(controller.delete_profile(second.id))

        remaining = controller.get_profiles()
        self.assertEqual([item.id for item in remaining], [first.id, third.id])
        self.assertEqual([item.order for item in remaining], [0, 1])
        self.assertEqual(
            [event.kind for event in drain(controller)], ["profiles"]
        )

    def test_duplicate_profile_gets_unique_name(self) -> None:
        controller = self.make_controller([NOTEPAD, CALC])
        controller.start()
        source = controller.save_profile(
            "Работа",
            [NOTEPAD.id],
            close_mode="selected",
            close_app_ids=[CALC.id],
            color="#c19c00",
        )
        assert source is not None
        drain(controller)

        first_copy = controller.duplicate_profile(source.id)
        second_copy = controller.duplicate_profile(source.id)
        missing = controller.duplicate_profile("missing")

        assert first_copy is not None and second_copy is not None
        self.assertIsNone(missing)
        self.assertNotEqual(first_copy.id, source.id)
        self.assertEqual(first_copy.name, "Работа (копия)")
        self.assertEqual(second_copy.name, "Работа (копия 2)")
        self.assertEqual(first_copy.app_ids, source.app_ids)
        self.assertEqual(first_copy.close_app_ids, source.close_app_ids)
        self.assertEqual(first_copy.color, source.color)
        self.assertEqual(first_copy.close_mode, "selected")
        self.assertEqual(first_copy.close_mode, source.close_mode)
        self.assertEqual(
            [item.order for item in controller.get_profiles()], [0, 1, 2]
        )

    def test_profile_changes_roll_back_when_save_fails(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()
        original = controller.save_profile("Работа", [NOTEPAD.id])
        assert original is not None
        drain(controller)

        with mock.patch.object(
            controller_module.storage, "save_settings", return_value=False
        ):
            self.assertIsNone(controller.save_profile("Новый", [NOTEPAD.id]))
            self.assertIsNone(controller.duplicate_profile(original.id))
            self.assertFalse(controller.delete_profile(original.id))
            updated = controller.save_profile(
                "Другое", [NOTEPAD.id], profile_id=original.id
            )
            self.assertIsNone(updated)

        self.assertEqual(controller.get_profiles(), [original])


class ProfileRunTest(ControllerTestBase):
    def test_run_profile_applies_selection_and_passes_scenario(self) -> None:
        calls: list[tuple] = []

        def fake_apply(launch_ids, close_ids, close_mode, apps, **kwargs):
            calls.append(
                (
                    tuple(launch_ids),
                    tuple(close_ids),
                    close_mode,
                    apps,
                    kwargs,
                )
            )
            return OperationResult(launched=["Блокнот"], close_only=False)

        controller = self.make_controller(
            [NOTEPAD, CALC], apply_profile=fake_apply
        )
        controller.start()
        controller.select_all([CALC.id])
        profile = controller.save_profile(
            "Работа",
            [NOTEPAD.id],
            close_mode="selected",
            close_app_ids=[CALC.id],
        )
        assert profile is not None
        drain(controller)

        self.assertTrue(controller.run_profile(profile.id))

        self.assertEqual(controller.selected_ids, {CALC.id})
        self.assertEqual(calls[0][0], (NOTEPAD.id,))
        self.assertEqual(calls[0][1], (CALC.id,))
        self.assertEqual(calls[0][2], "selected")
        self.assertEqual(calls[0][3], [NOTEPAD, CALC])
        self.assertEqual(
            calls[0][4],
            {
                "graceful": True,
                "graceful_timeout": 5.0,
                "force_after_timeout": False,
                "close_tray_apps": True,
            },
        )
        events = drain(controller)
        self.assertEqual(
            [event.kind for event in events], ["busy", "result", "busy"]
        )
        self.assertEqual(events[1].payload.launched, ["Блокнот"])
        self.assertFalse(controller.busy)

    def test_run_profile_explicit_hidden_is_selected(self) -> None:
        hidden = AppInfo(
            id="hidden",
            name="Скрытое",
            target=r"C:\Windows\System32\hidden.exe",
            processes=("hidden.exe",),
            hidden=True,
        )
        calls: list[tuple] = []

        def fake_apply(launch_ids, *_args, **_kwargs):
            calls.append(launch_ids)
            return OperationResult()

        controller = self.make_controller(
            [NOTEPAD, CALC, hidden], apply_profile=fake_apply
        )
        controller.start()
        profile = controller.save_profile(
            "Работа", [hidden.id], close_mode="selected"
        )
        assert profile is not None
        drain(controller)

        self.assertTrue(controller.run_profile(profile.id))

        self.assertEqual(calls, [(hidden.id,)])
        self.assertEqual(controller.selected_ids, set())
        self.assertFalse(controller.busy)

    def test_run_profile_error_becomes_event(self) -> None:
        def fake_apply(*_args, **_kwargs):
            raise RuntimeError("сбой сценария")

        controller = self.make_controller(
            [NOTEPAD], apply_profile=fake_apply
        )
        controller.start()
        profile = controller.save_profile("Работа", [NOTEPAD.id])
        assert profile is not None
        drain(controller)

        with self.assertLogs("controller", level="ERROR"):
            self.assertTrue(controller.run_profile(profile.id))

        events = drain(controller)
        self.assertIn("error", [event.kind for event in events])
        self.assertFalse(controller.busy)

    def test_empty_profile_with_none_mode_does_not_run(self) -> None:
        calls: list[tuple] = []

        def fake_apply(*args, **kwargs):
            calls.append((args, kwargs))
            return OperationResult()

        controller = self.make_controller(
            [NOTEPAD, CALC], apply_profile=fake_apply
        )
        controller.start()
        profile = controller.save_profile("Пустой", [], close_mode="none")
        assert profile is not None
        drain(controller)

        self.assertFalse(controller.run_profile(profile.id))
        self.assertEqual(calls, [])
        self.assertFalse(controller.busy)

    def test_empty_profile_with_all_others_or_all_except_runs(self) -> None:
        calls: list[tuple] = []

        def fake_apply(launch_ids, close_ids, close_mode, apps, **_kwargs):
            calls.append(
                (tuple(launch_ids), tuple(close_ids), close_mode, apps)
            )
            return OperationResult()

        controller = self.make_controller(
            [NOTEPAD, CALC], apply_profile=fake_apply
        )
        controller.start()
        all_others = controller.save_profile(
            "Все остальные", [], close_mode="all_others"
        )
        all_except = controller.save_profile(
            "Все кроме", [], close_mode="all_except"
        )
        assert all_others is not None and all_except is not None
        drain(controller)

        self.assertTrue(controller.run_profile(all_others.id))
        self.assertTrue(controller.run_profile(all_except.id))
        self.assertEqual(
            [(call[0], call[1], call[2]) for call in calls],
            [
                ((), (), "all_others"),
                ((), (), "all_except"),
            ],
        )

    def test_selected_mode_is_actionable_only_with_close_list(self) -> None:
        calls: list[tuple] = []

        def fake_apply(launch_ids, close_ids, close_mode, apps, **_kwargs):
            calls.append((tuple(launch_ids), tuple(close_ids), close_mode))
            return OperationResult()

        controller = self.make_controller(
            [NOTEPAD, CALC], apply_profile=fake_apply
        )
        controller.start()
        empty = controller.save_profile(
            "Пустой выбор", [], close_mode="selected"
        )
        with_close = controller.save_profile(
            "Закрыть калькулятор",
            [],
            close_mode="selected",
            close_app_ids=[CALC.id],
        )
        assert empty is not None and with_close is not None
        drain(controller)

        self.assertFalse(controller.run_profile(empty.id))
        self.assertTrue(controller.run_profile(with_close.id))
        self.assertEqual(calls, [((), (CALC.id,), "selected")])

    def test_missing_only_profile_does_not_run(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()
        profile = controller.save_profile(
            "Чужой", ["gone"], close_mode="none"
        )
        assert profile is not None
        drain(controller)

        self.assertFalse(controller.run_profile(profile.id))
        self.assertFalse(controller.busy)

    def test_run_profile_when_busy_is_rejected(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()
        profile = controller.save_profile("Работа", [NOTEPAD.id])
        assert profile is not None
        controller.busy = True

        self.assertFalse(controller.run_profile(profile.id))

    def test_unknown_profile_is_rejected(self) -> None:
        controller = self.make_controller([NOTEPAD])
        controller.start()

        self.assertFalse(controller.run_profile("missing"))
        self.assertFalse(controller.busy)


if __name__ == "__main__":
    unittest.main()
