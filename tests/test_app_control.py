from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app_control import (
    AppInfo,
    ProcessSnapshot,
    _norm_dir,
    app_family_prefix,
    apply_actions,
    close_app,
    is_running,
    launch_app,
)


def make_app(
    name: str,
    target: str,
    *,
    processes: tuple[str, ...] = (),
    protected: bool = False,
    args: tuple[str, ...] = (),
) -> AppInfo:
    return AppInfo(
        id=name.casefold(),
        name=name,
        target=target,
        args=args,
        processes=processes,
        protected=protected,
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

    def test_protected_process_is_never_running(self) -> None:
        explorer = make_app(
            "Explorer",
            r"C:\Windows\explorer.exe",
            processes=("explorer.exe",),
        )
        self.assertFalse(is_running(explorer, {"explorer.exe"}))

    def test_dry_run_closes_unselected_running_app(self) -> None:
        result = apply_actions(
            selected_ids=[],
            apps=[NOTEPAD, CALC],
            dry_run=True,
            running={"notepad.exe"},
        )
        self.assertEqual(result.planned_close, ["Блокнот"])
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
        self.assertEqual(result.planned_close, ["Блокнот"])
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
        count, errors = close_app(explorer)
        self.assertEqual(count, 0)
        self.assertTrue(errors)

    def test_protected_process_launch_is_refused(self) -> None:
        explorer = make_app(
            "Explorer",
            r"C:\Windows\explorer.exe",
            processes=("explorer.exe",),
        )
        ok, error = launch_app(explorer)
        self.assertFalse(ok)
        self.assertIn("защищённый", error)

    def test_running_protected_app_is_not_closed(self) -> None:
        result = apply_actions(
            selected_ids=[],
            apps=[NOTEPAD, OPENCODE],
            dry_run=True,
            running={"notepad.exe", "opencode.exe"},
        )
        self.assertEqual(result.planned_close, ["Блокнот"])
        self.assertEqual(result.protected_skipped, ["OpenCode"])

    def test_protected_app_chosen_to_launch_is_not_closed(self) -> None:
        result = apply_actions(
            selected_ids=[OPENCODE.id],
            apps=[OPENCODE],
            dry_run=True,
            running={"opencode.exe"},
        )
        self.assertEqual(result.skipped, ["OpenCode"])
        self.assertEqual(result.protected_skipped, [])

    def test_protected_app_close_is_refused(self) -> None:
        count, errors = close_app(OPENCODE)
        self.assertEqual(count, 0)
        self.assertTrue(errors)
        self.assertIn("защищено", errors[0])

    def test_never_close_guard_works_without_flag(self) -> None:
        unmarked = make_app(
            "OpenCode",
            r"C:\Apps\OpenCode.exe",
            processes=("opencode.exe",),
        )
        count, errors = close_app(unmarked)
        self.assertEqual(count, 0)
        self.assertTrue(errors)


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

    def test_plan_closes_app_when_only_helper_is_running(self) -> None:
        snapshot = ProcessSnapshot(
            names={"riotclientcrashhandler.exe"},
            by_dir={_norm_dir(RIOT_DIR): ("riotclientcrashhandler.exe",)},
        )
        result = apply_actions([], [RIOT], dry_run=True, running=snapshot)
        self.assertEqual(result.planned_close, ["Riot Client"])

    def test_plan_keeps_selected_app_when_only_helper_is_running(self) -> None:
        snapshot = ProcessSnapshot(
            names={"riotclientcrashhandler.exe"},
            by_dir={_norm_dir(RIOT_DIR): ("riotclientcrashhandler.exe",)},
        )
        result = apply_actions([RIOT.id], [RIOT], dry_run=True, running=snapshot)
        self.assertEqual(result.skipped, ["Riot Client"])
        self.assertEqual(result.planned_launch, [])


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

    def test_running_group_is_closed_once_when_nothing_selected(self) -> None:
        result = apply_actions([], RIOT_GROUP, dry_run=True, running=RIOT_RUNNING)
        self.assertEqual(result.planned_close, ["Riot Client"])
        self.assertEqual(result.planned_launch, [])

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


class ErrorIsolationTest(unittest.TestCase):
    def test_one_failing_app_does_not_abort_the_run(self) -> None:
        first = make_app("Первый", r"C:\A\a.exe")
        second = make_app("Второй", r"C:\B\b.exe")
        snapshot = ProcessSnapshot(names={"a.exe", "b.exe"})

        with mock.patch("app_control.close_app", side_effect=RuntimeError("boom")):
            result = apply_actions([], [first, second], running=snapshot)

        self.assertEqual(result.errors, ["Первый: boom", "Второй: boom"])


if __name__ == "__main__":
    unittest.main()
