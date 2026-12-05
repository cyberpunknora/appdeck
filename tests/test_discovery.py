from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app_control import AppInfo
from discovery import (
    _collapse_same_names,
    _is_excluded,
    _manual_apps,
    _merge_apps,
    _never_close_names,
    _prefer,
    make_id,
    normalize_target,
    parse_arguments,
)


def make_app(
    name: str,
    target: str,
    *,
    args: tuple[str, ...] = (),
    processes: tuple[str, ...] = (),
    source: str = "start_menu",
) -> AppInfo:
    return AppInfo(
        id=make_id(target),
        name=name,
        target=target,
        args=args,
        processes=processes,
        working_directory=str(Path(target).parent),
        source=source,
    )


class DiscoveryHelpersTest(unittest.TestCase):
    def test_id_is_stable_for_path_variants(self) -> None:
        first = make_id(r"C:\Program Files\App\app.exe")
        second = make_id(r"c:/program files/app/app.exe")
        self.assertEqual(first, second)

    def test_id_includes_arguments(self) -> None:
        target = r"C:\Riot Games\Riot Client\RiotClientServices.exe"
        plain = make_id(target)
        league = make_id(target, ("--launch-product=league_of_legends",))
        tft = make_id(target, ("--launch-product=teamfighttactics",))
        self.assertNotEqual(plain, league)
        self.assertNotEqual(league, tft)
        self.assertEqual(league, make_id(target, ("--launch-product=league_of_legends",)))

    def test_merge_keeps_launcher_presets(self) -> None:
        target = r"C:\Riot Games\Riot Client\RiotClientServices.exe"
        plain = make_app("Riot Client", target)
        league = make_app(
            "League of Legends",
            target,
            args=("--launch-product=league_of_legends",),
        )
        merged = _merge_apps([plain, league], [])
        self.assertEqual(len(merged), 2)
        self.assertEqual(
            [app.name for app in merged],
            ["League of Legends", "Riot Client"],
        )

    def test_same_name_and_target_collapses_to_simplest(self) -> None:
        target = r"C:\Discord\Discord.exe"
        plain = make_app("Discord", target)
        with_args = make_app("Discord", target, args=("--processStart", "Discord.exe"))
        result = _collapse_same_names([with_args, plain])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].args, ())

    def test_same_target_different_names_are_kept(self) -> None:
        target = r"C:\Riot Games\Riot Client\RiotClientServices.exe"
        plain = make_app("Riot Client", target)
        league = make_app("League of Legends", target, args=("--launch-product=lol",))
        result = _collapse_same_names([plain, league])
        self.assertEqual(len(result), 2)

    def test_normalize_target_is_case_insensitive(self) -> None:
        self.assertEqual(
            normalize_target(r"C:\Foo\Bar.exe"),
            normalize_target(r"c:\foo\bar.exe"),
        )

    def test_parse_arguments_empty(self) -> None:
        self.assertEqual(parse_arguments(""), ())
        self.assertEqual(parse_arguments(None), ())

    def test_parse_arguments_simple(self) -> None:
        self.assertEqual(
            parse_arguments("--source-shortcut-location=start-menu"),
            ("--source-shortcut-location=start-menu",),
        )

    def test_parse_arguments_quoted_path(self) -> None:
        parsed = parse_arguments(r'"C:\Program Files\App\app.exe" --flag')
        self.assertEqual(parsed, (r"C:\Program Files\App\app.exe", "--flag"))

    def test_exclude_by_name(self) -> None:
        config = {"exclude_name_patterns": ["unins*"], "exclude_target_patterns": []}
        self.assertTrue(_is_excluded("Uninstall App", Path(r"C:\App\unins.exe"), config))
        self.assertFalse(_is_excluded("Google Chrome", Path(r"C:\App\chrome.exe"), config))

    def test_exclude_by_target(self) -> None:
        config = {
            "exclude_name_patterns": [],
            "exclude_target_patterns": [r"*\Windows\System32\*"],
        }
        self.assertTrue(
            _is_excluded(
                "Notepad",
                Path(r"C:\Windows\System32\notepad.exe"),
                config,
            )
        )

    def test_prefer_shortcut_without_arguments(self) -> None:
        plain = make_app("Discord", r"C:\Discord\Discord.exe")
        with_args = make_app(
            "Discord",
            r"C:\Discord\Discord.exe",
            args=("--processStart", "Discord.exe"),
        )
        self.assertTrue(_prefer(plain, with_args))
        self.assertFalse(_prefer(with_args, plain))

    def test_manual_apps_default_process(self) -> None:
        config = {
            "manual_apps": [
                {
                    "name": "Блокнот",
                    "target": r"C:\Windows\System32\notepad.exe",
                }
            ]
        }
        apps = _manual_apps(config, set())
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].processes, ("notepad.exe",))
        self.assertEqual(apps[0].source, "manual")

    def test_manual_apps_reject_protected_process(self) -> None:
        config = {
            "manual_apps": [
                {
                    "name": "Explorer",
                    "target": r"C:\Windows\explorer.exe",
                    "processes": ["explorer.exe"],
                }
            ]
        }
        self.assertEqual(_manual_apps(config, set()), [])

    def test_never_close_names_include_opencode(self) -> None:
        names = _never_close_names({})
        self.assertIn("opencode.exe", names)

    def test_never_close_names_from_config(self) -> None:
        names = _never_close_names({"never_close_processes": ["MyGame.exe"]})
        self.assertIn("mygame.exe", names)
        self.assertIn("opencode.exe", names)

    def test_manual_app_can_be_protected(self) -> None:
        config = {
            "manual_apps": [
                {
                    "name": "OpenCode",
                    "target": r"C:\Apps\OpenCode.exe",
                    "processes": ["OpenCode.exe"],
                }
            ]
        }
        apps = _manual_apps(config, _never_close_names({}))
        self.assertEqual(len(apps), 1)
        self.assertTrue(apps[0].protected)

    def test_manual_app_overrides_discovered(self) -> None:
        auto = make_app(
            "Riot Client",
            r"C:\Riot Games\Riot Client\RiotClientServices.exe",
            processes=("RiotClientServices.exe",),
        )
        manual = make_app(
            "Riot Client",
            r"C:\Riot Games\Riot Client\RiotClientServices.exe",
            processes=("RiotClientServices.exe", "RiotClientCrashHandler.exe"),
            source="manual",
        )
        merged = _merge_apps([auto], [manual])
        self.assertEqual(len(merged), 1)
        self.assertEqual(
            merged[0].processes,
            ("RiotClientServices.exe", "RiotClientCrashHandler.exe"),
        )
        self.assertEqual(merged[0].source, "manual")


if __name__ == "__main__":
    unittest.main()
