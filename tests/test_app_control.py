from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import i18n  # noqa: E402

i18n.set_language("ru")

from app_control import (
    ALREADY_RUNNING,
    PLAN_CLOSE,
    PLAN_LAUNCH,
    PLAN_RUNNING,
    AppInfo,
    CloseOutcome,
    ProcessSnapshot,
    _blocking_window_handles,
    _display_name,
    _is_launcher_preset,
    _norm_dir,
    _running_dependent,
    _uwp_window_pids,
    _visible_window_handles,
    app_family_prefix,
    app_group_key,
    apply_actions,
    apply_close_actions,
    apply_profile_actions,
    close_app,
    has_listed_ancestor,
    is_running,
    launch_app,
    list_running_applications,
    list_window_applications,
    plan_actions,
    plan_close_actions,
    plan_profile_actions,
    plan_rows,
    plan_stop_rows,
    running_ids_for_snapshot,
    running_process_snapshot,
    same_app_family,
    same_installation,
    snapshot_query,
)
from elevation import ElevationResult, FailedProcess, ProcessIdentity


def make_app(
    name: str,
    target: str,
    *,
    processes: tuple[str, ...] = (),
    protected: bool = False,
    system: bool = False,
    locked: bool = False,
    args: tuple[str, ...] = (),
) -> AppInfo:
    return AppInfo(
        id=name.casefold(),
        name=name,
        target=target,
        args=args,
        processes=processes,
        protected=protected,
        system=system,
        locked=locked,
    )


NOTEPAD = make_app(
    "Блокнот",
    r"C:\Windows\System32\notepad.exe",
    processes=("notepad.exe",),
)
CALC = make_app(
    "Калькулятор",
    r"C:\Windows\System32\calc.exe",
    processes=("CalculatorApp.exe",),
)
OPENCODE = make_app(
    "OpenCode",
    r"C:\Users\User\AppData\Local\Programs\ai.opencode.desktop\OpenCode.exe",
    processes=("opencode.exe",),
    protected=True,
)


class ProcessControlTest(unittest.TestCase):
    def test_process_names_default_to_exe_name(self) -> None:
        app = make_app("Блокнот", r"C:\Windows\System32\notepad.exe")
        self.assertEqual(app.process_names, {"notepad.exe"})

    def test_is_running_uses_provided_names(self) -> None:
        self.assertTrue(is_running(NOTEPAD, {"notepad.exe"}))
        self.assertFalse(is_running(NOTEPAD, {"calc.exe"}))

    def test_is_protected_uses_base_protection_and_lock_only(self) -> None:
        self.assertFalse(NOTEPAD.is_protected)
        self.assertFalse(
            make_app(
                "Блокнот", r"C:\Windows\System32\notepad.exe", system=True
            ).is_protected
        )
        self.assertTrue(
            make_app(
                "Заблокированный", r"C:\Tools\tool.exe", locked=True
            ).is_protected
        )
        self.assertTrue(
            make_app(
                "Защищённый", r"C:\Tools\tool.exe", protected=True
            ).is_protected
        )

    def test_allow_protected_close_disables_system_protection_only(self) -> None:
        allowed = make_app(
            "Разрешённый",
            r"C:\Tools\cmd.exe",
            processes=("cmd.exe",),
            protected=True,
        )
        allowed = AppInfo(
            **{**allowed.__dict__, "allow_protected_close": True}
        )
        self.assertTrue(allowed.protected)
        self.assertFalse(allowed.system_protected)
        self.assertFalse(allowed.is_protected)

        locked = AppInfo(
            id="locked-allowed",
            name="Замок",
            target=r"C:\Tools\tool.exe",
            protected=True,
            locked=True,
            allow_protected_close=True,
        )
        self.assertEqual(locked.is_protected, True)
        self.assertEqual(locked.system_protected, False)

    def test_locked_app_is_refused_by_close(self) -> None:
        app = make_app(
            "Заблокированный", r"C:\Tools\tool.exe", locked=True
        )

        outcome = close_app(app)

        self.assertEqual(outcome.matched, 0)
        self.assertEqual(
            outcome.errors, ["Заблокированный: защищено от закрытия"]
        )

    def test_locked_app_is_allowed_for_profile(self) -> None:
        app = make_app(
            "Заблокированный профилем",
            r"C:\Tools\no-such-locked-app.exe",
            processes=("no-such-locked-app.exe",),
            locked=True,
        )

        with mock.patch("app_control._matching_processes", return_value=[]):
            outcome = close_app(app, allow_locked=True)

        self.assertEqual(outcome.matched, 0)
        self.assertEqual(outcome.errors, [])

    def test_locked_app_is_left_alone_by_start(self) -> None:
        locked = make_app(
            "Tool",
            r"C:\Tools\tool.exe",
            processes=("tool.exe",),
            locked=True,
        )

        to_close, _launch, _skipped, protected = plan_actions(
            [], [locked], running={"tool.exe"}
        )

        self.assertEqual(to_close, [])
        self.assertEqual(protected, [])

    def test_protected_process_is_never_running(self) -> None:
        explorer = make_app(
            "Explorer",
            r"C:\Windows\explorer.exe",
            processes=("explorer.exe",),
        )
        self.assertFalse(is_running(explorer, {"explorer.exe"}))

    def test_dry_run_leaves_unselected_running_app(self) -> None:
        result = apply_actions(
            selected_ids=[],
            apps=[NOTEPAD, CALC],
            dry_run=True,
            running={"notepad.exe"},
        )
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.planned_launch, [])
        self.assertEqual(result.closed, [])
        self.assertTrue(result.dry_run)

    def test_dry_run_launches_selected_stopped_app(self) -> None:
        result = apply_actions(
            selected_ids=[CALC.id],
            apps=[NOTEPAD, CALC],
            dry_run=True,
            running={"notepad.exe"},
        )
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.planned_launch, ["Калькулятор"])

    def test_selected_running_app_is_skipped(self) -> None:
        result = apply_actions(
            selected_ids=[NOTEPAD.id],
            apps=[NOTEPAD, CALC],
            dry_run=True,
            running={"notepad.exe"},
        )
        self.assertEqual(result.skipped, ["Блокнот"])
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.planned_launch, [])

    def test_protected_process_close_is_refused(self) -> None:
        explorer = make_app(
            "Explorer",
            r"C:\Windows\explorer.exe",
            processes=("explorer.exe",),
        )
        outcome = close_app(explorer)
        self.assertEqual(outcome.matched, 0)
        self.assertTrue(outcome.errors)

    def test_protected_process_launch_is_refused(self) -> None:
        explorer = make_app(
            "Explorer",
            r"C:\Windows\explorer.exe",
            processes=("explorer.exe",),
        )
        ok, error = launch_app(explorer)
        self.assertFalse(ok)
        self.assertIn("защищённый", error)

    def test_running_protected_app_is_not_touched(self) -> None:
        result = apply_actions(
            selected_ids=[],
            apps=[NOTEPAD, OPENCODE],
            dry_run=True,
            running={"notepad.exe", "opencode.exe"},
        )
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.protected_skipped, [])

    def test_protected_app_chosen_to_launch_is_not_closed(self) -> None:
        result = apply_actions(
            selected_ids=[OPENCODE.id],
            apps=[OPENCODE],
            dry_run=True,
            running={"opencode.exe"},
        )
        self.assertEqual(result.skipped, ["OpenCode"])
        self.assertEqual(result.protected_skipped, [])

    def test_unselected_running_terminal_is_left_open(self) -> None:
        terminal = make_app(
            "Terminal",
            "shell:AppsFolder\\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App",
            processes=("WindowsTerminal.exe",),
            protected=True,
        )
        result = apply_actions(
            selected_ids=[],
            apps=[terminal],
            dry_run=True,
            running={"windowsterminal.exe"},
        )
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.protected_skipped, [])

    def test_selected_running_terminal_is_not_relaunched(self) -> None:
        terminal = make_app(
            "Terminal",
            "shell:AppsFolder\\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App",
            processes=("WindowsTerminal.exe",),
            protected=True,
        )
        result = apply_actions(
            selected_ids=[terminal.id],
            apps=[terminal],
            dry_run=True,
            running={"windowsterminal.exe"},
        )
        self.assertEqual(result.skipped, ["Terminal"])
        self.assertEqual(result.planned_launch, [])

    def test_protected_app_close_is_refused(self) -> None:
        for kwargs in ({}, {"allow_locked": True}):
            with self.subTest(kwargs=kwargs):
                outcome = close_app(OPENCODE, **kwargs)
                self.assertEqual(outcome.matched, 0)
                self.assertTrue(outcome.errors)
                self.assertIn("защищено", outcome.errors[0])

    def test_never_close_guard_works_without_flag(self) -> None:
        unmarked = make_app(
            "OpenCode",
            r"C:\Apps\OpenCode.exe",
            processes=("opencode.exe",),
        )
        unmarked = AppInfo(
            **{**unmarked.__dict__, "allow_protected_close": True}
        )
        with mock.patch("app_control._matching_processes", return_value=[]):
            outcome = close_app(unmarked)

        self.assertEqual(outcome.matched, 0)
        self.assertEqual(outcome.errors, [])

    def test_allow_protected_close_refuses_protected_process_list(self) -> None:
        explorer = make_app(
            "Explorer",
            r"C:\Windows\explorer.exe",
            processes=("explorer.exe",),
            protected=True,
        )
        explorer = AppInfo(
            **{**explorer.__dict__, "allow_protected_close": True}
        )

        outcome = close_app(explorer)

        self.assertEqual(outcome.matched, 0)
        self.assertIn("защищённый процесс", outcome.errors[0])

    def test_allow_protected_close_refuses_locked_and_own_pid(self) -> None:
        locked = AppInfo(
            id="locked",
            name="Замок",
            target=r"C:\Tools\locked.exe",
            processes=("locked.exe",),
            locked=True,
            allow_protected_close=True,
        )
        outcome = close_app(locked)
        self.assertEqual(outcome.matched, 0)
        self.assertIn("защищено", outcome.errors[0])

        allowed = make_app(
            "Блокнот",
            r"C:\Tools\notepad.exe",
            processes=("notepad.exe",),
            protected=True,
        )
        allowed = AppInfo(
            **{**allowed.__dict__, "allow_protected_close": True}
        )
        own_pid = os.getpid()
        process = mock.Mock(pid=own_pid)
        process.children.return_value = []
        with mock.patch(
            "app_control._matching_processes", return_value=[process]
        ), mock.patch("app_control._visible_window_handles", return_value=[]):
            outcome = close_app(allowed)
        self.assertEqual(outcome.matched, 0)
        self.assertEqual(outcome.errors, [])

    def test_allow_protected_close_permits_console_and_never_close(self) -> None:
        console = AppInfo(
            id="cmd",
            name="Командная строка",
            target=r"C:\Tools\cmd.exe",
            processes=("cmd.exe",),
            protected=True,
            allow_protected_close=True,
        )
        process = mock.Mock(pid=123)
        process.children.return_value = []
        with mock.patch(
            "app_control._matching_processes", return_value=[process]
        ), mock.patch(
            "app_control._protected_pids", return_value=set()
        ), mock.patch(
            "app_control._visible_window_handles", return_value=[]
        ), mock.patch(
            "app_control._process_alive", return_value=True
        ), mock.patch(
            "app_control._force_terminate", return_value=[]
        ) as force_terminate:
            outcome = close_app(console)

        self.assertEqual(outcome.errors, [])
        self.assertEqual(outcome.matched, 1)
        force_terminate.assert_called_once()

    def test_protected_pids_keep_only_own_process(self) -> None:
        from app_control import _protected_pids

        self.assertEqual(_protected_pids(), {os.getpid()})

    def test_plan_close_honors_allow_protected_close(self) -> None:
        console = AppInfo(
            id="cmd",
            name="Командная строка",
            target=r"C:\Tools\cmd.exe",
            processes=("cmd.exe",),
            protected=True,
            allow_protected_close=True,
        )
        overview = plan_profile_actions(
            [],
            [],
            "all_others",
            [console],
            running={"cmd.exe"},
        )
        self.assertEqual([app.id for app in overview.to_close], ["cmd"])

        locked = AppInfo(
            id="locked",
            name="Замок",
            target=r"C:\Tools\locked.exe",
            processes=("locked.exe",),
            locked=True,
        )
        overview = plan_profile_actions(
            [], [], "all_others", [locked], running={"locked.exe"}
        )
        self.assertEqual([app.id for app in overview.to_close], ["locked"])


RIOT_TARGET = r"C:\Riot Games\Riot Client\RiotClientServices.exe"
RIOT_DIR = r"C:\Riot Games\Riot Client"

RIOT = make_app("Riot Client", RIOT_TARGET)
LEAGUE = make_app(
    "League of Legends",
    RIOT_TARGET,
    args=("--launch-product=league_of_legends", "--launch-patchline=live"),
)
TFT = make_app(
    "Teamfight Tactics",
    RIOT_TARGET,
    args=("--launch-product=teamfighttactics", "--launch-patchline=live"),
)
RIOT_GROUP = [RIOT, LEAGUE, TFT]
RIOT_RUNNING = ProcessSnapshot(names={"riotclientservices.exe"})


class UniversalMatchingTest(unittest.TestCase):
    def test_family_prefix_truncates_to_eight_chars(self) -> None:
        self.assertEqual(app_family_prefix(RIOT), "riotclie")

    def test_helper_process_in_same_dir_counts_as_running(self) -> None:
        snapshot = ProcessSnapshot(
            names={"riotclientcrashhandler.exe"},
            by_dir={_norm_dir(RIOT_DIR): ("riotclientcrashhandler.exe",)},
        )
        self.assertTrue(snapshot.matches(RIOT))

    def test_neighbour_app_in_same_dir_is_not_matched(self) -> None:
        git_bash = make_app("Git Bash", r"C:\Program Files\Git\git-bash.exe")
        snapshot = ProcessSnapshot(
            names={"git-cmd.exe"},
            by_dir={_norm_dir(r"C:\Program Files\Git"): ("git-cmd.exe",)},
        )
        self.assertFalse(snapshot.matches(git_bash))

    def test_same_helper_name_in_other_dir_is_not_matched(self) -> None:
        snapshot = ProcessSnapshot(
            names={"riotclientcrashhandler.exe"},
            by_dir={_norm_dir(r"C:\Other"): ("riotclientcrashhandler.exe",)},
        )
        self.assertFalse(snapshot.matches(RIOT))

    def test_snapshot_never_matches_protected_process(self) -> None:
        explorer = make_app(
            "Explorer",
            r"C:\Windows\explorer.exe",
            processes=("explorer.exe",),
        )
        self.assertFalse(ProcessSnapshot(names={"explorer.exe"}).matches(explorer))

    def test_launcher_variants_require_matching_process_arguments(self) -> None:
        league_args = (
            "--launch-product=league_of_legends",
            "--launch-patchline=live",
        )
        riot_running = ProcessSnapshot(
            names={"riotclientservices.exe"},
            arguments={"riotclientservices.exe": ((),)},
        )

        self.assertTrue(riot_running.matches(RIOT, RIOT_GROUP))
        self.assertFalse(riot_running.matches(LEAGUE, RIOT_GROUP))
        self.assertFalse(riot_running.matches(TFT, RIOT_GROUP))

        league_running = ProcessSnapshot(
            names={"riotclientservices.exe"},
            arguments={
                "riotclientservices.exe": (
                    (league_args[0], league_args[1], "--extra"),
                )
            },
        )
        self.assertTrue(league_running.matches(LEAGUE, RIOT_GROUP))
        self.assertFalse(league_running.matches(TFT, RIOT_GROUP))
        self.assertTrue(league_running.matches(RIOT, RIOT_GROUP))

    def test_argument_match_ignores_case_and_quotes(self) -> None:
        snapshot = ProcessSnapshot(
            names={"riotclientservices.exe"},
            arguments={
                "riotclientservices.exe": (
                    (
                        '"--launch-product=league_of_legends"',
                        "--LAUNCH-PATCHLINE=live",
                    ),
                )
            },
        )
        self.assertTrue(snapshot.matches(LEAGUE, RIOT_GROUP))
        self.assertFalse(snapshot.matches(TFT, RIOT_GROUP))

    def test_single_app_with_arguments_still_matches_by_name(self) -> None:
        chrome = make_app(
            "Google Chrome",
            r"C:\Program Files\Google\Chrome\chrome.exe",
            args=("--source-shortcut-location=taskbar",),
            processes=("chrome.exe",),
        )
        snapshot = ProcessSnapshot(
            names={"chrome.exe"},
            arguments={"chrome.exe": ((),)},
        )
        self.assertTrue(snapshot.matches(chrome, [chrome]))

    def test_plan_does_not_close_unselected_running_app(self) -> None:
        snapshot = ProcessSnapshot(
            names={"riotclientcrashhandler.exe"},
            by_dir={_norm_dir(RIOT_DIR): ("riotclientcrashhandler.exe",)},
        )
        result = apply_actions([], [RIOT], dry_run=True, running=snapshot)
        self.assertEqual(result.planned_close, [])

    def test_plan_keeps_selected_app_when_only_helper_is_running(self) -> None:
        snapshot = ProcessSnapshot(
            names={"riotclientcrashhandler.exe"},
            by_dir={_norm_dir(RIOT_DIR): ("riotclientcrashhandler.exe",)},
        )
        result = apply_actions([RIOT.id], [RIOT], dry_run=True, running=snapshot)
        self.assertEqual(result.skipped, ["Riot Client"])
        self.assertEqual(result.planned_launch, [])


class LivePlanTest(unittest.TestCase):
    """Живой план ПУСКА: секции и фильтр защищённых."""

    @staticmethod
    def sections(overview) -> dict[str, list[str]]:
        result = {PLAN_RUNNING: [], PLAN_LAUNCH: [], PLAN_CLOSE: []}
        for row in overview.rows:
            result[row.section].append(row.name)
        return result

    def test_plan_launches_only_selected(self) -> None:
        overview = plan_rows(
            [CALC.id], [NOTEPAD, CALC], running={"notepad.exe"}
        )

        self.assertEqual(
            self.sections(overview),
            {
                PLAN_RUNNING: [],
                PLAN_LAUNCH: ["Калькулятор"],
                PLAN_CLOSE: [],
            },
        )
        self.assertFalse(overview.empty_selection)

    def test_selected_running_app_is_in_running_section(self) -> None:
        overview = plan_rows(
            [NOTEPAD.id], [NOTEPAD, CALC], running={"notepad.exe"}
        )

        self.assertEqual(self.sections(overview)[PLAN_RUNNING], ["Блокнот"])
        self.assertEqual(self.sections(overview)[PLAN_LAUNCH], [])
        self.assertEqual(self.sections(overview)[PLAN_CLOSE], [])

    def test_unselected_protected_app_is_not_in_plan(self) -> None:
        overview = plan_rows(
            [],
            [NOTEPAD, OPENCODE],
            running={"notepad.exe", "opencode.exe"},
        )

        self.assertEqual(self.sections(overview)[PLAN_CLOSE], [])
        self.assertEqual(overview.rows, [])
        self.assertEqual(overview.protected_skipped, [])

    def test_empty_selection_is_reported(self) -> None:
        overview = plan_rows([], [NOTEPAD], running={"notepad.exe"})

        self.assertTrue(overview.empty_selection)
        self.assertEqual(self.sections(overview)[PLAN_CLOSE], [])

    def test_non_empty_selection_has_no_warning(self) -> None:
        overview = plan_rows([NOTEPAD.id], [NOTEPAD], running=set())

        self.assertFalse(overview.empty_selection)

    def test_empty_list_has_no_warning(self) -> None:
        overview = plan_rows([], [], running=set())

        self.assertFalse(overview.empty_selection)
        self.assertEqual(overview.rows, [])

    def test_launcher_preset_is_shown_as_launching(self) -> None:
        overview = plan_rows([LEAGUE.id], RIOT_GROUP, running=RIOT_RUNNING)

        self.assertEqual(
            self.sections(overview)[PLAN_LAUNCH], ["League of Legends"]
        )
        self.assertEqual(self.sections(overview)[PLAN_CLOSE], [])

    def test_apply_actions_fills_plan_rows(self) -> None:
        result = apply_actions(
            [CALC.id], [NOTEPAD, CALC], dry_run=True, running={"notepad.exe"}
        )

        self.assertEqual(
            [(row.name, row.section) for row in result.plan_rows],
            [("Калькулятор", PLAN_LAUNCH)],
        )

    def test_stop_plan_has_only_selected_running(self) -> None:
        overview = plan_stop_rows(
            [NOTEPAD.id], [NOTEPAD, CALC], running={"notepad.exe"}
        )
        self.assertEqual(
            [app.name for app in overview.to_close], ["Блокнот"]
        )
        self.assertEqual(overview.not_running, [])

    def test_stop_plan_reports_selected_stopped_app(self) -> None:
        overview = plan_stop_rows(
            [CALC.id], [NOTEPAD, CALC], running={"notepad.exe"}
        )
        self.assertEqual(overview.to_close, [])
        self.assertEqual(
            [app.name for app in overview.not_running], ["Калькулятор"]
        )

    def test_stop_plan_skips_protected(self) -> None:
        overview = plan_stop_rows(
            [OPENCODE.id],
            [OPENCODE],
            running={"opencode.exe"},
        )
        self.assertEqual(overview.to_close, [])
        self.assertEqual(
            [app.name for app in overview.protected_skipped], ["OpenCode"]
        )

    def test_stop_plan_keeps_launcher_with_dependent_app(self) -> None:
        with mock.patch(
            "app_control._running_dependent", return_value=NOTEPAD
        ):
            overview = plan_stop_rows(
                [RIOT.id],
                [NOTEPAD, RIOT],
                running={"notepad.exe", "riotclientservices.exe"},
            )

        self.assertEqual(overview.to_close, [])
        self.assertTrue(
            any("зависит Блокнот" in note for note in overview.notes)
        )


class ProfilePlanTest(unittest.TestCase):
    @staticmethod
    def make_hidden() -> AppInfo:
        return AppInfo(
            id="hidden",
            name="Скрытое",
            target=r"C:\Windows\System32\hidden.exe",
            processes=("hidden.exe",),
            hidden=True,
        )

    def test_profile_all_others_closes_hidden_and_skips_protected(self) -> None:
        hidden = self.make_hidden()
        overview = plan_profile_actions(
            [NOTEPAD.id],
            [],
            "all_others",
            [NOTEPAD, CALC, OPENCODE, hidden],
            running={
                "notepad.exe",
                "calculatorapp.exe",
                "opencode.exe",
                "hidden.exe",
            },
        )
        self.assertEqual(overview.to_launch, [])
        self.assertEqual([app.name for app in overview.skipped], ["Блокнот"])
        self.assertEqual(
            [app.name for app in overview.to_close],
            ["Калькулятор", "Скрытое"],
        )
        self.assertEqual(
            [app.name for app in overview.protected_skipped], ["OpenCode"]
        )

    def test_profile_selected_mode_closes_only_listed(self) -> None:
        hidden = self.make_hidden()
        overview = plan_profile_actions(
            [NOTEPAD.id],
            [hidden.id],
            "selected",
            [NOTEPAD, CALC, hidden],
            running={"calculatorapp.exe", "hidden.exe"},
        )
        self.assertEqual([app.id for app in overview.to_close], [hidden.id])
        self.assertEqual(
            [row.section for row in overview.rows],
            [PLAN_CLOSE, PLAN_LAUNCH],
        )

    def test_profile_none_mode_closes_nothing(self) -> None:
        overview = plan_profile_actions(
            [NOTEPAD.id],
            [CALC.id],
            "none",
            [NOTEPAD, CALC],
            running={"calculatorapp.exe"},
        )
        self.assertEqual(overview.to_close, [])
        self.assertEqual(
            [app.id for app in overview.to_launch], [NOTEPAD.id]
        )

    def test_profile_all_except_mode_keeps_launch_and_exceptions(self) -> None:
        hidden = self.make_hidden()
        overview = plan_profile_actions(
            [NOTEPAD.id],
            [CALC.id],
            "all_except",
            [NOTEPAD, CALC, OPENCODE, hidden],
            running={
                "notepad.exe",
                "calculatorapp.exe",
                "opencode.exe",
                "hidden.exe",
            },
        )
        self.assertEqual([app.id for app in overview.to_close], [hidden.id])
        self.assertEqual(
            [app.name for app in overview.protected_skipped], ["OpenCode"]
        )

    def test_profile_ignores_user_lock_but_honors_system_protection(self) -> None:
        locked = make_app(
            "Замок",
            r"C:\Tools\locked.exe",
            processes=("locked.exe",),
            locked=True,
        )
        protected = make_app(
            "Защита",
            r"C:\Tools\protected.exe",
            processes=("protected.exe",),
            protected=True,
        )
        overview = plan_profile_actions(
            [],
            [],
            "all_others",
            [locked, protected],
            running={"locked.exe", "protected.exe"},
        )

        self.assertEqual([app.id for app in overview.to_close], [locked.id])
        self.assertEqual(
            [app.id for app in overview.protected_skipped], [protected.id]
        )
        to_close, _not_running, skipped = plan_close_actions(
            [locked.id], [locked], running={"locked.exe"}
        )
        self.assertEqual(to_close, [])
        self.assertEqual([app.id for app in skipped], [locked.id])

    def test_profile_locked_app_is_closed_even_if_in_launch_list(self) -> None:
        locked = make_app(
            "Замок",
            r"C:\Tools\locked.exe",
            processes=("locked.exe",),
            locked=True,
        )
        overview = plan_profile_actions(
            [locked.id],
            [],
            "all_others",
            [locked, CALC],
            running={"locked.exe", "calculatorapp.exe"},
        )
        self.assertEqual([app.id for app in overview.to_close], [CALC.id])
        self.assertEqual(overview.to_launch, [])

    def test_profile_reports_missing_apps(self) -> None:
        overview = plan_profile_actions(
            [NOTEPAD.id, "gone-1"],
            ["gone-2"],
            "selected",
            [NOTEPAD],
            running=set(),
        )
        self.assertEqual(overview.missing, ["gone-1", "gone-2"])
        self.assertEqual(
            [app.id for app in overview.to_launch], [NOTEPAD.id]
        )

    def test_profile_unknown_mode_closes_nothing(self) -> None:
        overview = plan_profile_actions(
            [NOTEPAD.id],
            [CALC.id],
            "unknown",
            [NOTEPAD, CALC],
            running={"calculatorapp.exe"},
        )
        self.assertEqual(overview.to_close, [])

    def test_apply_profile_closes_before_launching(self) -> None:
        order: list[str] = []
        allow_locked_values: list[bool] = []

        def fake_close(app, **kwargs):
            order.append("close:" + app.id)
            allow_locked_values.append(kwargs.get("allow_locked", False))
            return CloseOutcome(graceful_closed=True, matched=1)

        def fake_launch(app, **_kwargs):
            order.append("launch:" + app.id)
            return True, ""

        with (
            mock.patch("app_control.close_app", side_effect=fake_close),
            mock.patch("app_control.launch_app", side_effect=fake_launch),
        ):
            result = apply_profile_actions(
                [NOTEPAD.id],
                [CALC.id],
                "selected",
                [NOTEPAD, CALC],
                running={"calculatorapp.exe"},
            )

        self.assertEqual(order, ["close:" + CALC.id, "launch:" + NOTEPAD.id])
        self.assertEqual(allow_locked_values, [True])
        self.assertEqual(result.closed, ["Калькулятор"])
        self.assertEqual(result.launched, ["Блокнот"])
        self.assertFalse(result.close_only)

    def test_apply_profile_dry_run_changes_nothing(self) -> None:
        with (
            mock.patch("app_control.close_app") as close,
            mock.patch("app_control.launch_app") as launch,
        ):
            result = apply_profile_actions(
                [NOTEPAD.id],
                [],
                "all_others",
                [NOTEPAD, CALC],
                dry_run=True,
                running={"calculatorapp.exe"},
            )

        close.assert_not_called()
        launch.assert_not_called()
        self.assertTrue(result.dry_run)
        self.assertEqual(result.planned_launch, ["Блокнот"])
        self.assertEqual(result.planned_close, ["Калькулятор"])


class RunningApplicationsTest(unittest.TestCase):
    @staticmethod
    def make_process(pid: int, name: str, exe: str | None) -> mock.Mock:
        process = mock.Mock()
        process.pid = pid
        process.info = {"pid": pid, "name": name, "exe": exe}
        return process

    @staticmethod
    def patch_running(protected: set[int] | None = None):
        return mock.patch(
            "app_control._protected_pids",
            return_value=set() if protected is None else protected,
        )

    def test_lists_user_apps_sorted_by_name(self) -> None:
        processes = [
            self.make_process(
                10,
                "chrome.exe",
                r"C:\Program Files\Google\Chrome\chrome.exe",
            ),
            self.make_process(11, "notepad.exe", r"C:\Tools\notepad.exe"),
        ]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual([app.name for app in result], ["chrome", "notepad"])
        self.assertEqual(result[0].app_name, "chrome.exe")
        self.assertEqual(result[0].pid, 10)
        self.assertEqual(
            result[0].exe, r"C:\Program Files\Google\Chrome\chrome.exe"
        )

    def test_protected_process_name_is_skipped(self) -> None:
        processes = [
            self.make_process(20, "python.exe", r"C:\Tools\python.exe"),
            self.make_process(21, "tool.exe", r"C:\Tools\tool.exe"),
        ]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual([app.app_name for app in result], ["tool.exe"])

    def test_own_process_and_parents_are_skipped(self) -> None:
        processes = [self.make_process(30, "tool.exe", r"C:\Tools\tool.exe")]

        with self.patch_running({30}), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual(result, [])

    def test_process_without_exe_is_skipped(self) -> None:
        processes = [self.make_process(40, "ghost.exe", None)]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual(result, [])

    def test_non_absolute_or_non_exe_path_is_skipped(self) -> None:
        processes = [
            self.make_process(41, "MemCompression", "MemCompression"),
            self.make_process(42, "helper.dll", r"C:\Tools\helper.dll"),
            self.make_process(43, "tool.exe", r"C:\Tools\tool.exe"),
        ]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual([app.app_name for app in result], ["tool.exe"])

    def test_windows_folder_is_skipped(self) -> None:
        windows = os.environ.get("SystemRoot", r"C:\Windows")
        system_exe = str(Path(windows) / "System32" / "notepad.exe")
        processes = [
            self.make_process(50, "notepad.exe", system_exe),
            self.make_process(51, "tool.exe", r"C:\Tools\tool.exe"),
        ]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual([app.app_name for app in result], ["tool.exe"])

    def test_system_console_from_windows_is_listed(self) -> None:
        windows = os.environ.get("SystemRoot", r"C:\Windows")
        cmd = str(Path(windows) / "System32" / "cmd.exe")
        process = self.make_process(52, "cmd.exe", cmd)
        process.cmdline.return_value = [cmd, "/k", "dir"]
        processes = [process]

        with self.patch_running(), mock.patch(
            "app_control._display_name", return_value="Windows Command Processor"
        ), mock.patch("app_control._is_console_executable", return_value=True):
            result = list_running_applications(processes)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].app_name, "cmd.exe")
        self.assertEqual(result[0].name, "Windows Command Processor")
        self.assertEqual(result[0].args, ("/k", "dir"))

    def test_windows_apps_package_is_skipped(self) -> None:
        processes = [
            self.make_process(
                55,
                "WindowsTerminal.exe",
                r"C:\Program Files\WindowsApps\Microsoft.WindowsTerminal\WindowsTerminal.exe",
            ),
            self.make_process(56, "tool.exe", r"C:\Tools\tool.exe"),
        ]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual([app.app_name for app in result], ["tool.exe"])

    def test_service_process_is_skipped(self) -> None:
        service = self.make_process(
            57, "warp-svc.exe", r"C:\Program Files\Cloudflare\warp-svc.exe"
        )
        service_parent = mock.Mock()
        service_parent.name.return_value = "services.exe"
        service.parents.return_value = [service_parent]
        user_app = self.make_process(58, "tool.exe", r"C:\Tools\tool.exe")

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications([service, user_app])

        self.assertEqual([app.app_name for app in result], ["tool.exe"])

    def test_service_child_process_is_skipped(self) -> None:
        helper = self.make_process(
            59,
            "DefenderSessionHelper.exe",
            r"C:\ProgramData\Microsoft\Windows Defender\DefenderSessionHelper.exe",
        )
        service_parent = mock.Mock()
        service_parent.name.return_value = "MsMpEng.exe"
        service_grandparent = mock.Mock()
        service_grandparent.name.return_value = "services.exe"
        helper.parents.return_value = [service_parent, service_grandparent]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications([helper])

        self.assertEqual(result, [])

    def test_same_exe_is_one_row(self) -> None:
        processes = [
            self.make_process(60, "tool.exe", r"C:\Apps\Tool\tool.exe"),
            self.make_process(61, "tool.exe", r"c:\apps\tool\TOOL.exe"),
        ]

        with self.patch_running(), mock.patch(
            "app_control._display_name", side_effect=lambda path: Path(path).stem
        ):
            result = list_running_applications(processes)

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].pid, 60)

    def test_display_name_falls_back_to_stem(self) -> None:
        with mock.patch("app_control._file_description", return_value=""):
            self.assertEqual(_display_name(r"C:\Unique\Fancy Tool.exe"), "Fancy Tool")

    def test_display_name_prefers_file_description(self) -> None:
        with mock.patch(
            "app_control._file_description", return_value="Fancy Application"
        ):
            self.assertEqual(
                _display_name(r"C:\Unique\fancy-tool.exe"), "Fancy Application"
            )


class ListedAncestorTest(unittest.TestCase):
    @staticmethod
    def make_parent(exe: str | None) -> mock.Mock:
        parent = mock.Mock()
        parent.exe.return_value = exe
        return parent

    def test_child_of_listed_app_is_detected(self) -> None:
        parents = [self.make_parent(r"D:\v2rayN-windows-64\v2rayN.exe")]
        with mock.patch("app_control.psutil.Process") as process:
            process.return_value.parents.return_value = parents
            self.assertTrue(
                has_listed_ancestor(
                    100,
                    {r"d:\v2rayn-windows-64\v2rayn.exe"},
                    r"D:\v2rayN-windows-64\bin\sing_box\sing-box.exe",
                )
            )

    def test_ancestor_with_same_exe_is_ignored(self) -> None:
        parents = [self.make_parent(r"C:\Program Files\Google\Chrome\chrome.exe")]
        with mock.patch("app_control.psutil.Process") as process:
            process.return_value.parents.return_value = parents
            self.assertFalse(
                has_listed_ancestor(
                    100,
                    {r"c:\program files\google\chrome\chrome.exe"},
                    r"C:\Program Files\Google\Chrome\chrome.exe",
                )
            )

    def test_unrelated_parent_is_not_listed(self) -> None:
        parents = [self.make_parent(r"C:\Windows\explorer.exe")]
        with mock.patch("app_control.psutil.Process") as process:
            process.return_value.parents.return_value = parents
            self.assertFalse(
                has_listed_ancestor(100, {r"c:\tools\app.exe"}, r"C:\Tools\tool.exe")
            )

    def test_missing_process_is_not_an_error(self) -> None:
        with mock.patch("app_control.psutil.Process", side_effect=psutil.NoSuchProcess(1)):
            self.assertFalse(has_listed_ancestor(1, {r"c:\tools\app.exe"}))


class SameInstallationTest(unittest.TestCase):
    def test_nested_app_directory_is_the_same_app(self) -> None:
        self.assertTrue(
            same_installation(
                r"C:\Users\U\AppData\Local\Discord\Discord.exe",
                r"C:\Users\U\AppData\Local\Discord\app-1.0.9271\Discord.exe",
            )
        )

    def test_same_directory_is_the_same_app(self) -> None:
        self.assertTrue(
            same_installation(r"C:\Apps\Tool\tool.exe", r"c:\apps\TOOL\TOOL.exe")
        )

    def test_different_executable_name_is_another_app(self) -> None:
        self.assertFalse(
            same_installation(r"C:\Program Files\Git\git-bash.exe", r"C:\Program Files\Git\cmd\git.exe")
        )

    def test_neighbour_in_common_folder_is_another_app(self) -> None:
        self.assertFalse(
            same_installation(r"C:\Apps\A\tool.exe", r"C:\Apps\B\tool.exe")
        )

    def test_shell_targets_compare_exactly(self) -> None:
        aumid = r"shell:AppsFolder\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"
        self.assertTrue(same_installation(aumid, aumid))
        self.assertFalse(same_installation(aumid, r"C:\Tools\tool.exe"))

    def test_helper_process_is_the_same_app_family(self) -> None:
        self.assertTrue(
            same_app_family(
                r"C:\Riot Games\Riot Client\RiotClientServices.exe",
                r"C:\Riot Games\Riot Client\RiotClientCrashHandler.exe",
            )
        )

    def test_process_from_other_folder_is_not_same_family(self) -> None:
        self.assertFalse(
            same_app_family(
                r"C:\Riot Games\Riot Client\RiotClientServices.exe",
                r"D:\Other\RiotClientHelper.exe",
            )
        )

    def test_different_prefix_in_same_folder_is_not_same_family(self) -> None:
        self.assertFalse(
            same_app_family(
                r"C:\Program Files\Git\git-bash.exe",
                r"C:\Program Files\Git\git-cmd.exe",
            )
        )


class WindowApplicationsTest(unittest.TestCase):
    @staticmethod
    def make_process(
        pid: int,
        name: str,
        exe: str | None,
        *,
        cmdline: tuple[str, ...] = (),
        parent: mock.Mock | None = None,
        parents: tuple[mock.Mock, ...] = (),
    ) -> mock.Mock:
        process = mock.Mock()
        process.pid = pid
        process.name.return_value = name
        process.exe.return_value = exe
        process.cmdline.return_value = list(cmdline)
        process.parent.return_value = parent
        process.parents.return_value = list(parents)
        return process

    def patch_running(self):
        return mock.patch("app_control._protected_pids", return_value=set())

    def test_console_window_is_skipped(self) -> None:
        host = self.make_process(
            501,
            "conhost.exe",
            r"C:\Windows\System32\conhost.exe",
        )
        factory = lambda pid: {501: host}[pid]

        with self.patch_running():
            result = list_window_applications(
                [(501, "zapret: general (ALT11)")],
                process_factory=factory,
            )

        self.assertEqual(result, [])

    def test_console_class_window_is_skipped(self) -> None:
        app = self.make_process(
            502,
            "cmd.exe",
            r"C:\Windows\System32\cmd.exe",
        )
        factory = lambda pid: {502: app}[pid]

        with self.patch_running():
            result = list_window_applications(
                [(502, "Demo", "ConsoleWindowClass")],
                process_factory=factory,
            )

        self.assertEqual(result, [])

    def test_window_app_is_listed_without_arguments(self) -> None:
        app = self.make_process(
            505,
            "editor.exe",
            r"C:\Tools\editor.exe",
            cmdline=(r"C:\Tools\editor.exe", "--open"),
        )
        factory = lambda pid: {505: app}[pid]

        with self.patch_running(), mock.patch(
            "app_control._display_name", return_value="Editor"
        ):
            result = list_window_applications(
                [(505, "document.txt - Editor")],
                process_factory=factory,
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].name, "Editor")
        self.assertEqual(result[0].args, ())
        self.assertEqual(result[0].window_title, "document.txt - Editor")

    def test_windows_folder_noise_is_skipped(self) -> None:
        settings = self.make_process(
            510,
            "ApplicationFrameHost.exe",
            r"C:\Windows\System32\ApplicationFrameHost.exe",
        )
        terminal = self.make_process(
            511,
            "WindowsTerminal.exe",
            r"C:\Program Files\WindowsApps\Microsoft.WindowsTerminal\WindowsTerminal.exe",
        )
        factory = lambda pid: {510: settings, 511: terminal}[pid]

        with self.patch_running():
            result = list_window_applications(
                [(510, "Settings"), (511, "PowerShell")],
                process_factory=factory,
            )

        self.assertEqual(result, [])

    def test_service_window_is_skipped(self) -> None:
        service_parent = mock.Mock()
        service_parent.name.return_value = "services.exe"
        app = self.make_process(
            530,
            "tool.exe",
            r"C:\Tools\tool.exe",
            parents=(service_parent,),
        )
        factory = lambda pid: {530: app}[pid]

        with self.patch_running():
            result = list_window_applications(
                [(530, "Service window")],
                process_factory=factory,
            )

        self.assertEqual(result, [])

    def test_window_of_protected_process_is_skipped(self) -> None:
        app = self.make_process(
            540, "python.exe", r"C:\Tools\python.exe"
        )
        factory = lambda pid: {540: app}[pid]

        with self.patch_running():
            result = list_window_applications(
                [(540, "Python")], process_factory=factory
            )

        self.assertEqual(result, [])

    def test_same_exe_from_two_windows_is_one_row(self) -> None:
        app = self.make_process(
            550,
            "editor.exe",
            r"C:\Tools\editor.exe",
        )
        factory = lambda pid: {550: app}[pid]

        with self.patch_running(), mock.patch(
            "app_control._display_name", return_value="Editor"
        ):
            result = list_window_applications(
                [(550, "A - Editor"), (550, "B - Editor")],
                process_factory=factory,
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].name, "Editor")


class DetectionAndProtectionTest(unittest.TestCase):
    def test_snapshot_keeps_protected_console_process(self) -> None:
        process = mock.Mock()
        process.info = {
            "pid": 11172,
            "name": "WindowsTerminal.exe",
            "exe": r"C:\Program Files\WindowsApps\Microsoft.WindowsTerminal\WindowsTerminal.exe",
        }

        with mock.patch(
            "app_control._iter_processes", return_value=[process]
        ), mock.patch(
            "app_control._protected_pids", return_value={11172}
        ):
            snapshot = running_process_snapshot()

        self.assertIn("windowsterminal.exe", snapshot.names)

    def test_snapshot_captures_process_arguments(self) -> None:
        process = mock.Mock()
        process.info = {
            "pid": 1200,
            "name": "RiotClientServices.exe",
            "exe": RIOT_TARGET,
            "cmdline": [
                RIOT_TARGET,
                "--launch-product=league_of_legends",
                "--launch-patchline=live",
            ],
        }

        with mock.patch(
            "app_control._iter_processes", return_value=[process]
        ):
            snapshot = running_process_snapshot()

        self.assertEqual(
            snapshot.arguments["riotclientservices.exe"],
            (
                (
                    "--launch-product=league_of_legends",
                    "--launch-patchline=live",
                ),
            ),
        )
        self.assertTrue(snapshot.matches(LEAGUE, RIOT_GROUP))
        self.assertFalse(snapshot.matches(TFT, RIOT_GROUP))

    def test_snapshot_query_collects_launcher_arguments_and_family_dirs(
        self,
    ) -> None:
        query = snapshot_query(RIOT_GROUP)
        self.assertEqual(
            query.argument_names, frozenset({"riotclientservices.exe"})
        )
        self.assertIn("riotclie", query.family_prefixes)
        self.assertIn(_norm_dir(RIOT_DIR), query.wanted_dirs)

        chrome = make_app(
            "Chrome",
            r"C:\Program Files\Chrome\chrome.exe",
            processes=("chrome.exe",),
            args=("--profile-directory=Default",),
        )
        self.assertEqual(
            snapshot_query([chrome]).argument_names, frozenset()
        )

    def test_toolhelp_snapshot_reads_details_only_for_needed_processes(
        self,
    ) -> None:
        entries = [
            (1, "notepad.exe"),
            (2, "riotclientservices.exe"),
            (3, "riotclientcrashhandler.exe"),
            (4, "explorer.exe"),
            (5, "other.exe"),
        ]
        created: list[int] = []

        def make_process(pid: int) -> mock.Mock:
            created.append(pid)
            process = mock.Mock()
            process.exe.return_value = (
                RIOT_TARGET if pid in (2, 3) else r"C:\Other\other.exe"
            )
            process.cmdline.return_value = (
                [RIOT_TARGET, *LEAGUE.args] if pid == 2 else [RIOT_TARGET]
            )
            return process

        with mock.patch(
            "app_control._toolhelp_processes", return_value=entries
        ), mock.patch(
            "app_control.psutil.Process", side_effect=make_process
        ):
            snapshot = running_process_snapshot(snapshot_query(RIOT_GROUP))

        self.assertEqual(created, [2, 3])
        self.assertEqual(
            snapshot.names,
            {
                "notepad.exe",
                "riotclientservices.exe",
                "riotclientcrashhandler.exe",
                "other.exe",
            },
        )
        self.assertFalse(snapshot.matches(TFT, RIOT_GROUP))
        self.assertTrue(snapshot.matches(LEAGUE, RIOT_GROUP))
        self.assertTrue(snapshot.matches(RIOT, RIOT_GROUP))
        self.assertEqual(
            snapshot.by_dir[_norm_dir(RIOT_DIR)],
            ("riotclientservices.exe", "riotclientcrashhandler.exe"),
        )

    def test_running_ids_skip_unchanged_snapshot_sections(self) -> None:
        alpha = make_app("Alpha", r"C:\A\alpha.exe")
        beta = make_app("Beta", r"C:\B\beta.exe")
        apps = [alpha, beta]
        first = ProcessSnapshot(names={"alpha.exe"})
        previous_ids = {"alpha", "beta"}

        unchanged = running_ids_for_snapshot(
            ProcessSnapshot(names={"alpha.exe"}),
            apps,
            previous=first,
            previous_running_ids=previous_ids,
            previous_app_ids={"alpha", "beta"},
        )
        self.assertEqual(unchanged, previous_ids)

        changed = running_ids_for_snapshot(
            ProcessSnapshot(names={"alpha.exe", "beta.exe"}),
            apps,
            previous=first,
            previous_running_ids={"alpha"},
            previous_app_ids={"alpha", "beta"},
        )
        self.assertEqual(changed, {"alpha", "beta"})

        stopped = running_ids_for_snapshot(
            ProcessSnapshot(),
            apps,
            previous=ProcessSnapshot(names={"alpha.exe", "beta.exe"}),
            previous_running_ids={"alpha", "beta"},
            previous_app_ids={"alpha", "beta"},
        )
        self.assertEqual(stopped, set())

    def test_protected_child_is_not_terminated(self) -> None:
        parent = mock.Mock(pid=100)
        parent.create_time.return_value = 1.0
        child = mock.Mock(pid=200)
        child.create_time.return_value = 2.0
        parent.children.return_value = [child]

        with mock.patch(
            "app_control._matching_processes", return_value=[parent]
        ), mock.patch(
            "app_control._protected_pids", return_value={200}
        ), mock.patch(
            "app_control._visible_window_handles", return_value=[]
        ), mock.patch("app_control._process_alive", return_value=True), mock.patch(
            "app_control._force_terminate"
        ) as force_terminate:
            outcome = close_app(REVO)

        self.assertEqual(outcome.matched, 1)
        targets = force_terminate.call_args.args[0]
        self.assertEqual([process.pid for process in targets], [100])


class LauncherGroupTest(unittest.TestCase):
    def test_group_entry_launches_when_launcher_is_stopped(self) -> None:
        result = apply_actions([LEAGUE.id], RIOT_GROUP, dry_run=True, running=set())
        self.assertEqual(result.planned_launch, ["League of Legends"])
        self.assertEqual(result.planned_close, [])

    def test_game_preset_is_sent_to_running_launcher(self) -> None:
        result = apply_actions(
            [LEAGUE.id], RIOT_GROUP, dry_run=True, running=RIOT_RUNNING
        )
        self.assertEqual(result.planned_launch, ["League of Legends"])
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.skipped, [])

    def test_running_group_is_left_alone_when_nothing_selected(self) -> None:
        result = apply_actions([], RIOT_GROUP, dry_run=True, running=RIOT_RUNNING)
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.planned_launch, [])
        self.assertEqual(result.skipped, [])

    def test_selected_launcher_is_not_closed_while_running(self) -> None:
        result = apply_actions(
            [RIOT.id], RIOT_GROUP, dry_run=True, running=RIOT_RUNNING
        )
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.skipped, ["Riot Client"])

    def test_most_specific_preset_wins_when_several_selected(self) -> None:
        result = apply_actions(
            [RIOT.id, LEAGUE.id, TFT.id],
            RIOT_GROUP,
            dry_run=True,
            running=set(),
        )
        self.assertEqual(result.planned_launch, ["League of Legends"])


class LauncherPresetTest(unittest.TestCase):
    def test_running_launcher_receives_preset(self) -> None:
        with mock.patch(
            "app_control.launch_app", return_value=(True, "")
        ) as launch:
            result = apply_actions(
                [LEAGUE.id], RIOT_GROUP, running=RIOT_RUNNING
            )

        self.assertEqual(result.launched, ["League of Legends"])
        self.assertEqual(result.errors, [])
        self.assertTrue(launch.call_args.kwargs["allow_running"])

    def test_plain_app_is_not_launched_twice(self) -> None:
        app = make_app(
            "Блокнот",
            r"C:\Windows\System32\notepad.exe",
            processes=("notepad.exe",),
        )

        with mock.patch(
            "app_control.launch_app", return_value=(True, "")
        ) as launch:
            apply_actions([app.id], [app], running=set())

        self.assertFalse(launch.call_args.kwargs["allow_running"])

    def test_already_running_is_quiet(self) -> None:
        app = make_app(
            "Блокнот",
            r"C:\Windows\System32\notepad.exe",
            processes=("notepad.exe",),
        )

        with mock.patch(
            "app_control.launch_app", return_value=(False, ALREADY_RUNNING)
        ):
            result = apply_actions([app.id], [app], running=set())

        self.assertEqual(result.skipped, ["Блокнот"])
        self.assertEqual(result.errors, [])

    def test_launcher_preset_detection(self) -> None:
        self.assertTrue(_is_launcher_preset(LEAGUE, RIOT_GROUP))
        self.assertFalse(_is_launcher_preset(RIOT, RIOT_GROUP))


class LauncherDependencyTest(unittest.TestCase):
    def test_running_child_blocks_parent_close(self) -> None:
        steam = make_app(
            "Steam",
            r"C:\Program Files (x86)\Steam\steam.exe",
            processes=("steam.exe",),
        )
        game = make_app(
            "Игра",
            r"C:\Games\Game\game.exe",
            processes=("game.exe",),
        )
        parent = mock.Mock()
        parent.pid = 10
        child = mock.Mock()
        child.pid = 11
        parent.children.return_value = [child]
        child.parents.return_value = [parent]

        def matching(app: AppInfo) -> list[mock.Mock]:
            return [parent] if app is steam else [child]

        with mock.patch("app_control._matching_processes", side_effect=matching):
            self.assertIs(_running_dependent(steam, [game]), game)

    def test_unrelated_app_is_not_a_dependency(self) -> None:
        steam = make_app(
            "Steam",
            r"C:\Program Files (x86)\Steam\steam.exe",
            processes=("steam.exe",),
        )
        game = make_app(
            "Игра",
            r"C:\Games\Game\game.exe",
            processes=("game.exe",),
        )
        parent = mock.Mock()
        parent.pid = 10
        parent.children.return_value = []
        child = mock.Mock()
        child.pid = 11
        child.parents.return_value = []

        def matching(app: AppInfo) -> list[mock.Mock]:
            return [parent] if app is steam else [child]

        with mock.patch("app_control._matching_processes", side_effect=matching):
            self.assertIsNone(_running_dependent(steam, [game]))

    def test_dependent_launcher_is_left_open_with_note(self) -> None:
        steam = make_app(
            "Steam",
            r"C:\Program Files (x86)\Steam\steam.exe",
            processes=("steam.exe",),
        )
        game = make_app(
            "Игра",
            r"C:\Games\Game\game.exe",
            processes=("game.exe",),
        )
        snapshot = ProcessSnapshot(names={"steam.exe", "game.exe"})

        with mock.patch(
            "app_control._running_dependent", return_value=game
        ), mock.patch("app_control.close_app") as close:
            result = apply_close_actions(
                [steam.id], [steam, game], running=snapshot
            )

        close.assert_not_called()
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.closed, [])
        self.assertTrue(
            any("Steam" in note and "Игра" in note for note in result.notes)
        )
        self.assertEqual(result.errors, [])


class CloseOnlyPlanTest(unittest.TestCase):
    def test_only_selected_running_app_is_closed(self) -> None:
        snapshot = ProcessSnapshot(
            names={"notepad.exe", "calculatorapp.exe"}
        )

        to_close, not_running, protected = plan_close_actions(
            [NOTEPAD.id], [NOTEPAD, CALC], running=snapshot
        )

        self.assertEqual([app.id for app in to_close], [NOTEPAD.id])
        self.assertEqual(not_running, [])
        self.assertEqual(protected, [])

    def test_selected_stopped_app_is_reported_not_closed(self) -> None:
        to_close, not_running, protected = plan_close_actions(
            [NOTEPAD.id], [NOTEPAD, CALC], running=set()
        )

        self.assertEqual(to_close, [])
        self.assertEqual([app.id for app in not_running], [NOTEPAD.id])
        self.assertEqual(protected, [])

    def test_nothing_selected_closes_nothing(self) -> None:
        snapshot = ProcessSnapshot(names={"notepad.exe"})

        to_close, not_running, protected = plan_close_actions(
            [], [NOTEPAD, CALC], running=snapshot
        )

        self.assertEqual(to_close, [])
        self.assertEqual(not_running, [])
        self.assertEqual(protected, [])

    def test_protected_selection_is_skipped(self) -> None:
        snapshot = ProcessSnapshot(names={"opencode.exe"})

        to_close, _not_running, protected = plan_close_actions(
            [OPENCODE.id], [OPENCODE], running=snapshot
        )

        self.assertEqual(to_close, [])
        self.assertEqual([app.id for app in protected], [OPENCODE.id])

    def test_never_close_process_names_are_skipped(self) -> None:
        terminal = make_app(
            "Терминал", r"C:\Tools\pwsh.exe", processes=("pwsh.exe",)
        )
        snapshot = ProcessSnapshot(names={"pwsh.exe"})

        to_close, _not_running, protected = plan_close_actions(
            [terminal.id], [terminal], running=snapshot
        )

        self.assertEqual(to_close, [])
        self.assertEqual([app.id for app in protected], [terminal.id])

    def test_launcher_family_closes_once(self) -> None:
        to_close, not_running, protected = plan_close_actions(
            [LEAGUE.id], RIOT_GROUP, running=RIOT_RUNNING
        )

        self.assertEqual([app.id for app in to_close], [LEAGUE.id])
        self.assertEqual(not_running, [])
        self.assertEqual(protected, [])

    def test_selected_variant_closes_running_group(self) -> None:
        to_close, _not_running, _protected = plan_close_actions(
            [TFT.id], RIOT_GROUP, running=RIOT_RUNNING
        )

        self.assertEqual(len(to_close), 1)
        self.assertEqual(to_close[0].id, TFT.id)


class CloseOnlyApplyTest(unittest.TestCase):
    def test_dry_run_reports_without_closing(self) -> None:
        snapshot = ProcessSnapshot(names={"notepad.exe"})

        with mock.patch("app_control.close_app") as close:
            result = apply_close_actions(
                [NOTEPAD.id], [NOTEPAD, CALC], dry_run=True, running=snapshot
            )

        close.assert_not_called()
        self.assertEqual(result.planned_close, ["Блокнот"])
        self.assertTrue(result.dry_run)
        self.assertTrue(result.close_only)

    def test_unselected_running_app_stays_open(self) -> None:
        snapshot = ProcessSnapshot(
            names={"notepad.exe", "calculatorapp.exe"}
        )

        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, graceful_closed=True),
        ) as close:
            result = apply_close_actions(
                [NOTEPAD.id], [NOTEPAD, CALC], running=snapshot
            )

        close.assert_called_once()
        self.assertIs(close.call_args.args[0], NOTEPAD)
        self.assertEqual(result.closed, ["Блокнот"])
        self.assertEqual(result.errors, [])

    def test_nothing_is_launched(self) -> None:
        snapshot = ProcessSnapshot(names={"notepad.exe"})

        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, graceful_closed=True),
        ), mock.patch("app_control.launch_app") as launch:
            apply_close_actions([NOTEPAD.id], [NOTEPAD], running=snapshot)

        launch.assert_not_called()

    def test_stopped_selection_is_reported_as_skipped(self) -> None:
        with mock.patch("app_control.close_app") as close:
            result = apply_close_actions(
                [NOTEPAD.id], [NOTEPAD], running=set()
            )

        close.assert_not_called()
        self.assertEqual(result.skipped, ["Блокнот"])
        self.assertEqual(result.closed, [])

    def test_protected_selection_is_not_closed(self) -> None:
        snapshot = ProcessSnapshot(names={"opencode.exe"})

        with mock.patch("app_control.close_app") as close:
            result = apply_close_actions(
                [OPENCODE.id], [OPENCODE], running=snapshot
            )

        close.assert_not_called()
        self.assertEqual(result.protected_skipped, ["OpenCode"])

    def test_one_failing_close_does_not_abort_the_run(self) -> None:
        first = make_app("Первый", r"C:\A\a.exe")
        second = make_app("Второй", r"C:\B\b.exe")
        snapshot = ProcessSnapshot(names={"a.exe", "b.exe"})

        with mock.patch(
            "app_control.close_app", side_effect=RuntimeError("boom")
        ):
            result = apply_close_actions(
                [first.id, second.id], [first, second], running=snapshot
            )

        self.assertEqual(result.errors, ["Первый: boom", "Второй: boom"])

    def test_awaiting_user_is_reported(self) -> None:
        snapshot = ProcessSnapshot(names={"notepad.exe"})

        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, awaiting_user=True),
        ):
            result = apply_close_actions(
                [NOTEPAD.id], [NOTEPAD], running=snapshot
            )

        self.assertEqual(result.awaiting_user, ["Блокнот"])
        self.assertEqual(result.closed, [])

    def test_forced_close_is_reported(self) -> None:
        snapshot = ProcessSnapshot(names={"notepad.exe"})

        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, forced_closed=True),
        ):
            result = apply_close_actions(
                [NOTEPAD.id], [NOTEPAD], running=snapshot
            )

        self.assertEqual(result.forced_closed, ["Блокнот"])

    def test_unselected_dependent_keeps_launcher_open(self) -> None:
        steam = make_app(
            "Steam",
            r"C:\Program Files (x86)\Steam\steam.exe",
            processes=("steam.exe",),
        )
        game = make_app(
            "Игра",
            r"C:\Games\Game\game.exe",
            processes=("game.exe",),
        )
        snapshot = ProcessSnapshot(names={"steam.exe", "game.exe"})

        with mock.patch(
            "app_control._running_dependent", return_value=game
        ), mock.patch("app_control.close_app") as close:
            result = apply_close_actions(
                [steam.id], [steam, game], running=snapshot
            )

        close.assert_not_called()
        self.assertEqual(result.planned_close, [])
        self.assertEqual(result.closed, [])
        self.assertTrue(
            any("Steam" in note and "Игра" in note for note in result.notes)
        )
        self.assertEqual(result.errors, [])

    def test_mass_close_runs_sequentially_in_queue(self) -> None:
        first = make_app("Первый", r"C:\A\a.exe")
        second = make_app("Второй", r"C:\B\b.exe")
        third = make_app("Третий", r"C:\C\c.exe")
        apps = [first, second, third]
        snapshot = ProcessSnapshot(names={"a.exe", "b.exe", "c.exe"})
        calls: list[str] = []

        def fake_close(app, **_options):
            calls.append(app.name)
            return CloseOutcome(matched=1, graceful_closed=True)

        with mock.patch("app_control.close_app", side_effect=fake_close):
            result = apply_close_actions(
                [app.id for app in apps], apps, running=snapshot
            )

        self.assertEqual(calls, ["Первый", "Второй", "Третий"])
        self.assertEqual(result.closed, ["Первый", "Второй", "Третий"])
        self.assertEqual(result.errors, [])

    def test_mass_launch_runs_sequentially_in_queue(self) -> None:
        first = make_app("Первый", r"C:\A\a.exe")
        second = make_app("Второй", r"C:\B\b.exe")
        third = make_app("Третий", r"C:\C\c.exe")
        apps = [first, second, third]
        calls: list[str] = []

        def fake_launch(app, **_options):
            calls.append(app.name)
            return True, ""

        with mock.patch("app_control.launch_app", side_effect=fake_launch):
            result = apply_actions(
                [app.id for app in apps], apps, running=set()
            )

        self.assertEqual(calls, ["Первый", "Второй", "Третий"])
        self.assertEqual(result.launched, ["Первый", "Второй", "Третий"])
        self.assertEqual(result.errors, [])

    def test_selected_dependent_does_not_keep_launcher_open(self) -> None:
        steam = make_app(
            "Steam",
            r"C:\Program Files (x86)\Steam\steam.exe",
            processes=("steam.exe",),
        )
        game = make_app(
            "Игра",
            r"C:\Games\Game\game.exe",
            processes=("game.exe",),
        )
        snapshot = ProcessSnapshot(names={"steam.exe", "game.exe"})

        def dependent(_app: AppInfo, stay_open: list[AppInfo]):
            return game if game in stay_open else None

        with mock.patch(
            "app_control._running_dependent", side_effect=dependent
        ), mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, graceful_closed=True),
        ) as close:
            result = apply_close_actions(
                [steam.id, game.id], [steam, game], running=snapshot
            )

        self.assertEqual(close.call_count, 2)
        self.assertEqual(result.closed, ["Steam", "Игра"])
        self.assertEqual(result.notes, [])


class ErrorIsolationTest(unittest.TestCase):
    def test_one_failing_app_does_not_abort_the_run(self) -> None:
        first = make_app("Первый", r"C:\A\a.exe")
        second = make_app("Второй", r"C:\B\b.exe")
        snapshot = ProcessSnapshot(names={"a.exe", "b.exe"})

        with mock.patch("app_control.close_app", side_effect=RuntimeError("boom")):
            result = apply_close_actions(
                [first.id, second.id], [first, second], running=snapshot
            )

        self.assertEqual(result.errors, ["Первый: boom", "Второй: boom"])


REVO_TARGET = r"C:\Program Files\Revo Uninstaller\RevoUnin.exe"
REVO = make_app("Revo Uninstaller", REVO_TARGET, processes=("RevoUnin.exe",))
REVO_RUNNING = ProcessSnapshot(names={"revounin.exe"})
DENIED_IDENTITY = ProcessIdentity(
    pid=12596,
    create_time=1765000000.123,
    name="RevoUnin.exe",
    app_name="Revo Uninstaller",
)


def make_denied_process(pid: int = 12596) -> mock.Mock:
    process = mock.Mock()
    process.pid = pid
    process.info = {"name": "RevoUnin.exe"}
    process.create_time.return_value = 1765000000.123
    process.children.return_value = []
    return process


class EscalationTest(unittest.TestCase):
    def test_access_denied_is_collected_without_duplicate_error(self) -> None:
        process = make_denied_process()
        process.terminate.side_effect = psutil.AccessDenied(pid=process.pid)
        denied: list[ProcessIdentity] = []

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles", return_value=[]
        ), mock.patch("app_control.psutil.wait_procs", return_value=([], [process])):
            outcome = close_app(REVO, denied=denied)

        self.assertEqual(outcome.matched, 1)
        self.assertEqual(outcome.errors, [])
        self.assertEqual(len(denied), 1)
        self.assertEqual(denied[0].pid, 12596)
        self.assertEqual(denied[0].name, "RevoUnin.exe")
        self.assertEqual(denied[0].app_name, "Revo Uninstaller")
        self.assertAlmostEqual(denied[0].create_time, 1765000000.123)

    def test_access_denied_without_bucket_stays_an_error(self) -> None:
        process = make_denied_process()
        process.terminate.side_effect = psutil.AccessDenied(pid=process.pid)

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles", return_value=[]
        ), mock.patch("app_control.psutil.wait_procs", return_value=([], [process])):
            outcome = close_app(REVO)

        self.assertEqual(len(outcome.errors), 1)
        self.assertIn(
            "запустите AppDeck от имени администратора", outcome.errors[0]
        )

    def test_all_denied_apps_share_one_uac_request(self) -> None:
        identities = [
            ProcessIdentity(1, 1.0, "revounin.exe", "Revo Uninstaller"),
            ProcessIdentity(2, 2.0, "calculatorapp.exe", "Калькулятор"),
        ]
        calls: list[list[ProcessIdentity]] = []

        def fake_close(app, denied=None, **kwargs):
            denied.append(next(item for item in identities if item.app_name == app.name))
            return CloseOutcome(matched=1, graceful_closed=True)

        def fake_elevated(requests, timeout=20.0):
            calls.append(list(requests))
            return ElevationResult(closed=[item.pid for item in identities])

        with mock.patch("app_control.close_app", side_effect=fake_close), mock.patch(
            "app_control.close_elevated", side_effect=fake_elevated
        ):
            result = apply_close_actions([REVO.id, CALC.id], [REVO, CALC], running=ProcessSnapshot(names={"revounin.exe", "calculatorapp.exe"}))

        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0]), 2)
        self.assertTrue(result.elevated)
        self.assertIn("Revo Uninstaller", result.closed)
        self.assertIn("Калькулятор", result.closed)
        self.assertTrue(any("с правами администратора" in note for note in result.notes))

    def test_cancelled_uac_is_reported_after_other_apps_are_done(self) -> None:
        def fake_close(app, denied=None, **kwargs):
            denied.append(DENIED_IDENTITY)
            return CloseOutcome(matched=1, graceful_closed=True)

        def fake_elevated(requests, timeout=20.0):
            return ElevationResult(cancelled=True, errors=["запуск отменён в окне UAC"])

        with mock.patch("app_control.close_app", side_effect=fake_close), mock.patch(
            "app_control.close_elevated", side_effect=fake_elevated
        ):
            result = apply_close_actions([REVO.id], [REVO], running=REVO_RUNNING)

        self.assertTrue(result.elevated)
        self.assertEqual(result.errors, ["запуск отменён в окне UAC"])

    def test_helper_failure_is_merged_into_errors(self) -> None:
        def fake_close(app, denied=None, **kwargs):
            denied.append(DENIED_IDENTITY)
            return CloseOutcome(matched=1, graceful_closed=True)

        def fake_elevated(requests, timeout=20.0):
            return ElevationResult(
                failed=[FailedProcess(12596, "нет прав даже от администратора", "Revo Uninstaller")]
            )

        with mock.patch("app_control.close_app", side_effect=fake_close), mock.patch(
            "app_control.close_elevated", side_effect=fake_elevated
        ):
            result = apply_close_actions([REVO.id], [REVO], running=REVO_RUNNING)

        self.assertEqual(
            result.errors,
            ["Revo Uninstaller: нет прав даже от администратора"],
        )

    def test_helper_exception_does_not_abort_the_run(self) -> None:
        def fake_close(app, denied=None, **kwargs):
            denied.append(DENIED_IDENTITY)
            return CloseOutcome(matched=1, graceful_closed=True)

        with mock.patch("app_control.close_app", side_effect=fake_close), mock.patch(
            "app_control.close_elevated", side_effect=RuntimeError("boom")
        ):
            result = apply_close_actions([REVO.id], [REVO], running=REVO_RUNNING)

        self.assertEqual(len(result.errors), 1)
        self.assertIn("boom", result.errors[0])

    def test_no_denied_processes_means_no_uac(self) -> None:
        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, graceful_closed=True),
        ), mock.patch("app_control.close_elevated") as elevation:
            result = apply_close_actions([REVO.id], [REVO], running=REVO_RUNNING)

        elevation.assert_not_called()
        self.assertFalse(result.elevated)

    def test_dry_run_never_escalates(self) -> None:
        with mock.patch("app_control.close_app") as close, mock.patch(
            "app_control.close_elevated"
        ) as elevation:
            result = apply_close_actions(
                [REVO.id], [REVO], dry_run=True, running=REVO_RUNNING
            )

        close.assert_not_called()
        elevation.assert_not_called()
        self.assertTrue(result.dry_run)


class GracefulCloseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.app = make_app(
            "Тестовое",
            r"C:\Apps\grace.exe",
            processes=("grace.exe",),
        )
        self.snapshot = ProcessSnapshot(names={"grace.exe"})
        uwp = mock.patch("app_control._uwp_window_pids", return_value=set())
        self.addCleanup(uwp.stop)
        self.uwp_windows = uwp.start()

    def make_process(self) -> mock.Mock:
        process = mock.Mock()
        process.pid = 500
        process.info = {"name": "grace.exe"}
        process.create_time.return_value = 100.0
        process.children.return_value = []
        process.is_running.return_value = True
        return process

    def test_window_gets_wm_close_and_app_closes_itself(self) -> None:
        process = self.make_process()
        process.is_running.return_value = False

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles", return_value=[(100, process.pid)]
        ), mock.patch("app_control._post_wm_close", return_value=1) as post:
            outcome = close_app(self.app, graceful_timeout=0.05)

        post.assert_called_once_with([100])
        self.assertEqual(outcome.matched, 1)
        self.assertTrue(outcome.graceful_closed)
        self.assertFalse(outcome.forced_closed)
        self.assertFalse(outcome.awaiting_user)
        process.terminate.assert_not_called()

    def test_window_that_ignores_close_awaits_user(self) -> None:
        process = self.make_process()

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles", return_value=[(100, process.pid)]
        ), mock.patch(
            "app_control._blocking_window_handles", return_value=[(100, process.pid)]
        ), mock.patch("app_control._post_wm_close", return_value=1):
            outcome = close_app(self.app, graceful_timeout=0)

        self.assertTrue(outcome.awaiting_user)
        self.assertFalse(outcome.graceful_closed)
        self.assertFalse(outcome.forced_closed)
        process.terminate.assert_not_called()
        process.kill.assert_not_called()

    def test_uwp_window_is_force_terminated(self) -> None:
        process = self.make_process()

        with mock.patch(
            "app_control._matching_processes", return_value=[process]
        ), mock.patch(
            "app_control._visible_window_handles",
            return_value=[(100, process.pid)],
        ), mock.patch(
            "app_control._uwp_window_pids", return_value={process.pid}
        ), mock.patch("app_control._post_wm_close") as post, mock.patch(
            "app_control.psutil.wait_procs",
            side_effect=[([], [process]), ([], [])],
        ):
            outcome = close_app(self.app, graceful_timeout=0)

        post.assert_not_called()
        self.assertTrue(outcome.forced_closed)
        self.assertFalse(outcome.awaiting_user)
        self.assertFalse(outcome.graceful_closed)
        process.terminate.assert_called_once()

    def test_window_hidden_to_tray_is_force_terminated(self) -> None:
        process = self.make_process()

        with mock.patch(
            "app_control._matching_processes", return_value=[process]
        ), mock.patch(
            "app_control._visible_window_handles", return_value=[(100, process.pid)]
        ), mock.patch(
            "app_control._blocking_window_handles", return_value=[]
        ), mock.patch(
            "app_control._post_wm_close", return_value=1
        ), mock.patch(
            "app_control.psutil.wait_procs",
            side_effect=[([], [process]), ([], [])],
        ):
            outcome = close_app(self.app, graceful_timeout=0)

        self.assertTrue(outcome.forced_closed)
        self.assertFalse(outcome.awaiting_user)
        self.assertFalse(outcome.graceful_closed)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()

    def test_tray_close_can_be_disabled(self) -> None:
        process = self.make_process()

        with mock.patch(
            "app_control._matching_processes", return_value=[process]
        ), mock.patch(
            "app_control._visible_window_handles", return_value=[(100, process.pid)]
        ), mock.patch(
            "app_control._blocking_window_handles", return_value=[(100, process.pid)]
        ), mock.patch("app_control._post_wm_close", return_value=1):
            outcome = close_app(
                self.app,
                graceful_timeout=0,
                close_tray_apps=False,
            )

        self.assertTrue(outcome.awaiting_user)
        self.assertFalse(outcome.forced_closed)
        process.terminate.assert_not_called()

    def test_close_actions_pass_close_tray_option(self) -> None:
        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, forced_closed=True),
        ) as close:
            apply_close_actions(
                [self.app.id],
                [self.app],
                running=self.snapshot,
                close_tray_apps=False,
            )

        self.assertFalse(close.call_args.kwargs["close_tray_apps"])

    def test_force_after_timeout_kills_window(self) -> None:
        process = self.make_process()

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles", return_value=[(100, process.pid)]
        ), mock.patch(
            "app_control._blocking_window_handles", return_value=[(100, process.pid)]
        ), mock.patch("app_control._post_wm_close", return_value=1), mock.patch(
            "app_control.psutil.wait_procs",
            side_effect=[([], [process]), ([], [])],
        ):
            outcome = close_app(
                self.app,
                graceful_timeout=0,
                force_after_timeout=True,
            )

        self.assertTrue(outcome.forced_closed)
        self.assertFalse(outcome.awaiting_user)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()

    def test_process_without_windows_is_terminated(self) -> None:
        process = self.make_process()

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles", return_value=[]
        ), mock.patch("app_control.psutil.wait_procs", return_value=([], [])):
            outcome = close_app(self.app)

        self.assertTrue(outcome.forced_closed)
        self.assertFalse(outcome.graceful_closed)
        process.terminate.assert_called_once()

    def test_exit_race_after_kill_is_not_an_error(self) -> None:
        process = self.make_process()
        process.wait.return_value = 0

        with mock.patch(
            "app_control._matching_processes", return_value=[process]
        ), mock.patch(
            "app_control._visible_window_handles", return_value=[]
        ), mock.patch(
            "app_control.psutil.wait_procs",
            side_effect=[([], [process]), ([], [process])],
        ):
            outcome = close_app(self.app)

        self.assertTrue(outcome.forced_closed)
        self.assertEqual(outcome.errors, [])
        process.kill.assert_called_once()

    def test_process_lingering_after_kill_is_not_an_error(self) -> None:
        process = self.make_process()
        process.wait.side_effect = psutil.TimeoutExpired(1.5)

        with mock.patch(
            "app_control._matching_processes", return_value=[process]
        ), mock.patch(
            "app_control._visible_window_handles", return_value=[]
        ), mock.patch(
            "app_control.psutil.wait_procs",
            side_effect=[([], [process]), ([], [process])],
        ):
            outcome = close_app(self.app)

        self.assertTrue(outcome.forced_closed)
        self.assertEqual(outcome.errors, [])
        process.kill.assert_called_once()

    def test_graceful_disabled_skips_windows(self) -> None:
        process = self.make_process()

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles"
        ) as windows, mock.patch("app_control.psutil.wait_procs", return_value=([], [])):
            outcome = close_app(self.app, graceful=False)

        windows.assert_not_called()
        self.assertTrue(outcome.forced_closed)

    def test_failed_wm_close_falls_back_to_force(self) -> None:
        process = self.make_process()

        with mock.patch("app_control._matching_processes", return_value=[process]), mock.patch(
            "app_control._visible_window_handles", return_value=[(100, process.pid)]
        ), mock.patch("app_control._post_wm_close", return_value=0), mock.patch(
            "app_control.psutil.wait_procs", return_value=([], [])
        ):
            outcome = close_app(self.app)

        self.assertTrue(outcome.forced_closed)
        self.assertFalse(outcome.awaiting_user)

    def test_close_actions_report_awaiting_user(self) -> None:
        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, awaiting_user=True),
        ):
            result = apply_close_actions(
                [self.app.id], [self.app], running=self.snapshot
            )

        self.assertEqual(result.awaiting_user, [self.app.name])
        self.assertEqual(result.closed, [])
        self.assertEqual(result.graceful_closed, [])
        self.assertEqual(result.forced_closed, [])

    def test_close_actions_report_forced_close(self) -> None:
        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, forced_closed=True),
        ):
            result = apply_close_actions(
                [self.app.id], [self.app], running=self.snapshot
            )

        self.assertEqual(result.forced_closed, [self.app.name])
        self.assertEqual(result.closed, [self.app.name])
        self.assertEqual(result.graceful_closed, [])

    def test_close_actions_report_graceful_close(self) -> None:
        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=1, graceful_closed=True),
        ):
            result = apply_close_actions(
                [self.app.id], [self.app], running=self.snapshot
            )

        self.assertEqual(result.graceful_closed, [self.app.name])
        self.assertEqual(result.closed, [self.app.name])

    def test_helpers_force_closed_still_count_as_graceful_app(self) -> None:
        with mock.patch(
            "app_control.close_app",
            return_value=CloseOutcome(matched=2, graceful_closed=True, forced_closed=True),
        ):
            result = apply_close_actions(
                [self.app.id], [self.app], running=self.snapshot
            )

        self.assertEqual(result.graceful_closed, [self.app.name])
        self.assertEqual(result.forced_closed, [])

    def test_close_dry_run_sends_no_wm_close(self) -> None:
        with mock.patch("app_control.close_app") as close, mock.patch(
            "app_control._post_wm_close"
        ) as post:
            result = apply_close_actions(
                [self.app.id], [self.app], dry_run=True, running=self.snapshot
            )

        close.assert_not_called()
        post.assert_not_called()
        self.assertEqual(result.planned_close, [self.app.name])


class WindowDetectionTest(unittest.TestCase):
    def make_user32(self, *, iconic: bool, visible: bool = True) -> mock.Mock:
        user32 = mock.Mock()

        def get_pid(_hwnd: int, ref: object) -> None:
            ref._obj.value = 500  # type: ignore[attr-defined]

        user32.GetWindowThreadProcessId.side_effect = get_pid
        user32.IsWindowVisible.return_value = 1 if visible else 0
        user32.IsIconic.return_value = 1 if iconic else 0
        user32.GetWindowTextLengthW.return_value = 7
        user32.EnumWindows.side_effect = lambda callback, _lparam: callback(100, 0)
        return user32

    def test_iconic_window_is_visible_but_not_blocking(self) -> None:
        user32 = self.make_user32(iconic=True)

        with mock.patch("app_control.ctypes.WinDLL", return_value=user32):
            self.assertEqual(_visible_window_handles({500}), [(100, 500)])
            self.assertEqual(_blocking_window_handles({500}), [])

    def test_normal_window_is_blocking(self) -> None:
        user32 = self.make_user32(iconic=False)

        with mock.patch("app_control.ctypes.WinDLL", return_value=user32):
            self.assertEqual(_blocking_window_handles({500}), [(100, 500)])

    def test_invisible_window_is_skipped(self) -> None:
        user32 = self.make_user32(iconic=False, visible=False)

        with mock.patch("app_control.ctypes.WinDLL", return_value=user32):
            self.assertEqual(_visible_window_handles({500}), [])

    @staticmethod
    def set_class_name(user32: mock.Mock, name: str) -> None:
        def get_class(_hwnd: int, buffer: object, _size: int) -> int:
            buffer.value = name  # type: ignore[attr-defined]
            return len(name)

        user32.GetClassNameW.side_effect = get_class

    def test_uwp_core_window_is_detected(self) -> None:
        user32 = self.make_user32(iconic=False)
        self.set_class_name(user32, "Windows.UI.Core.CoreWindow")

        with mock.patch("app_control.ctypes.WinDLL", return_value=user32):
            self.assertEqual(_uwp_window_pids({500}), {500})
            self.assertEqual(_uwp_window_pids({600}), set())

    def test_regular_window_is_not_uwp(self) -> None:
        user32 = self.make_user32(iconic=False)
        self.set_class_name(user32, "Chrome_WidgetWin_1")

        with mock.patch("app_control.ctypes.WinDLL", return_value=user32):
            self.assertEqual(_uwp_window_pids({500}), set())


class ShellLaunchTest(unittest.TestCase):
    TARGET = "shell:AppsFolder\\Microsoft.ScreenSketch_8wekyb3d8bbwe!App"

    def make_app(self) -> AppInfo:
        return AppInfo(
            id="uwp-1",
            name="Snipping Tool",
            target=self.TARGET,
            processes=("SnippingTool.exe",),
            working_directory="",
            source="uwp",
        )

    def test_shell_target_is_launched_via_shell(self) -> None:
        app = self.make_app()

        with mock.patch("app_control.is_running", return_value=False), mock.patch(
            "app_control.os.startfile"
        ) as startfile, mock.patch(
            "app_control._wait_until_running", return_value=True
        ) as wait:
            ok, detail = launch_app(app)

        self.assertTrue(ok)
        self.assertEqual(detail, "")
        startfile.assert_called_once_with(self.TARGET)
        wait.assert_called_once()

    def test_shell_target_does_not_require_file_on_disk(self) -> None:
        app = self.make_app()

        with mock.patch("app_control.is_running", return_value=False), mock.patch(
            "app_control.os.startfile"
        ), mock.patch("app_control._wait_until_running", return_value=True), mock.patch(
            "app_control.Path"
        ) as path_type:
            ok, _detail = launch_app(app)

        self.assertTrue(ok)
        path_type.assert_not_called()

    def test_slow_shell_launch_is_still_success_without_note(self) -> None:
        app = self.make_app()

        with mock.patch("app_control.is_running", return_value=False), mock.patch(
            "app_control.os.startfile"
        ), mock.patch("app_control._wait_until_running", return_value=False):
            ok, detail = launch_app(app)

        self.assertTrue(ok)
        self.assertEqual(detail, "")

    def test_shell_launch_error_is_reported(self) -> None:
        app = self.make_app()

        with mock.patch("app_control.is_running", return_value=False), mock.patch(
            "app_control.os.startfile", side_effect=OSError("нет доступа")
        ):
            ok, detail = launch_app(app)

        self.assertFalse(ok)
        self.assertIn("нет доступа", detail)

    def test_shell_targets_group_case_insensitively(self) -> None:
        upper = AppInfo(
            id="a",
            name="A",
            target=self.TARGET.upper(),
            processes=("SnippingTool.exe",),
        )
        lower = AppInfo(
            id="b",
            name="B",
            target=self.TARGET,
            processes=("SnippingTool.exe",),
        )
        other = AppInfo(
            id="c",
            name="C",
            target="shell:AppsFolder\\Other.Package_1!App",
            processes=("Other.exe",),
        )

        self.assertEqual(app_group_key(upper), app_group_key(lower))
        self.assertEqual(app_group_key(lower), self.TARGET.casefold())
        self.assertNotEqual(app_group_key(lower), app_group_key(other))


if __name__ == "__main__":
    unittest.main()
