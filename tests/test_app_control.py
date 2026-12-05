from __future__ import annotations

import sys
import unittest
from pathlib import Path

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
) -> AppInfo:
    return AppInfo(
        id=name.casefold(),
        name=name,
        target=target,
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


if __name__ == "__main__":
    unittest.main()
