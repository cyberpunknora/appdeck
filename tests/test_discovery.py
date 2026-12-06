from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app_control import AppInfo
from discovery import (
    _collapse_same_names,
    _discover_uwp_apps,
    _is_excluded,
    _is_system_protected,
    _manifest_executables,
    _manual_apps,
    _merge_apps,
    _never_close_names,
    _prefer,
    _shortcut_directories,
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


def write_manifest(directory: Path, applications: dict[str, str]) -> None:
    body = "".join(
        f'<Application Id="{app_id}" Executable="{executable}" />'
        for app_id, executable in applications.items()
    )
    (directory / "AppxManifest.xml").write_text(
        f"<Package><Applications>{body}</Applications></Package>",
        encoding="utf-8",
    )


class UwpDiscoveryTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = {
            "exclude_name_patterns": [],
            "exclude_target_patterns": [],
            "exclude_aumid_patterns": [],
        }

    def package(self, name: str, applications: dict[str, str]) -> str:
        location = self.root / name
        location.mkdir()
        write_manifest(location, applications)
        return str(location)

    def discover(
        self, items: list[tuple[str, str]], packages: dict[str, str], reserved: set[str] | None = None
    ) -> list[AppInfo]:
        with mock.patch("discovery._apps_folder_items", return_value=items), mock.patch(
            "discovery._installed_packages", return_value=packages
        ):
            return _discover_uwp_apps(self.config, reserved or set())

    def test_manifest_executables_reads_application_tags(self) -> None:
        location = self.package(
            "pkg", {"App": r"Tool\SnippingTool.exe", "Other": r"Other.exe"}
        )
        self.assertEqual(
            _manifest_executables(location),
            {"App": "SnippingTool.exe", "Other": "Other.exe"},
        )

    def test_manifest_executables_ignores_missing_file(self) -> None:
        self.assertEqual(_manifest_executables(self.root / "absent"), {})

    def test_uwp_app_targets_shell_folder(self) -> None:
        location = self.package("pkg", {"App": r"Tool\SnippingTool.exe"})
        apps = self.discover(
            [("Snipping Tool", "Microsoft.ScreenSketch_8wekyb3d8bbwe!App")],
            {"Microsoft.ScreenSketch_8wekyb3d8bbwe": location},
        )

        self.assertEqual(len(apps), 1)
        app = apps[0]
        self.assertEqual(app.name, "Snipping Tool")
        self.assertEqual(app.processes, ("SnippingTool.exe",))
        self.assertEqual(
            app.target,
            "shell:AppsFolder\\Microsoft.ScreenSketch_8wekyb3d8bbwe!App",
        )
        self.assertEqual(app.source, "uwp")
        self.assertFalse(app.protected)
        self.assertEqual(app.id, make_id(app.target))

    def test_uwp_app_is_skipped_when_process_already_known(self) -> None:
        location = self.package("pkg", {"App": r"Notepad.exe"})
        apps = self.discover(
            [("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App")],
            {"Microsoft.WindowsNotepad_8wekyb3d8bbwe": location},
            reserved={"notepad.exe"},
        )
        self.assertEqual(apps, [])

    def test_uwp_app_without_package_or_exe_is_skipped(self) -> None:
        location = self.package("pkg", {"Other": r"Other.exe"})
        apps = self.discover(
            [
                ("Unknown", "Missing.Package_123!App"),
                ("No executable", "Known.Package_123!App"),
            ],
            {"Known.Package_123": location},
        )
        self.assertEqual(apps, [])

    def test_uwp_apps_with_same_name_are_collapsed(self) -> None:
        location = self.package("pkg", {"App": r"One.exe", "Other": r"Two.exe"})
        apps = self.discover(
            [
                ("Same", "Known.Package_123!App"),
                ("Same", "Known.Package_123!Other"),
            ],
            {"Known.Package_123": location},
        )
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].processes, ("One.exe",))

    def test_system_uwp_apps_are_protected(self) -> None:
        location = self.package("settings", {"App": r"SystemSettings.exe"})
        apps = self.discover(
            [("Settings", "windows.immersivecontrolpanel_cw5n1h2txyewy!App")],
            {"windows.immersivecontrolpanel_cw5n1h2txyewy": location},
        )
        self.assertEqual(len(apps), 1)
        self.assertTrue(apps[0].protected)

    def test_system_tools_are_protected_but_shown(self) -> None:
        self.assertTrue(
            _is_system_protected(
                "Command Prompt", r"C:\Windows\System32\cmd.exe", ("cmd.exe",)
            )
        )
        self.assertTrue(
            _is_system_protected("Settings", r"shell:AppsFolder\x", ())
        )
        self.assertFalse(
            _is_system_protected(
                "Character Map",
                r"C:\Windows\System32\charmap.exe",
                ("charmap.exe",),
            )
        )

    def test_shell_target_is_not_normalized_as_path(self) -> None:
        target = "shell:AppsFolder\\Microsoft.ScreenSketch_8wekyb3d8bbwe!App"
        self.assertEqual(normalize_target(target), target.casefold())
        self.assertEqual(make_id(target), make_id(target.casefold()))

    def test_aumid_exclusion_patterns_are_applied(self) -> None:
        config = {
            "exclude_name_patterns": [],
            "exclude_target_patterns": [],
            "exclude_aumid_patterns": ["microsoft.sechealthui_*"],
        }
        self.assertTrue(
            _is_excluded(
                "Windows Security",
                "microsoft.sechealthui_8wekyb3d8bbwe!SecHealthUI",
                config,
            )
        )


class ShortcutSourcesTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.programs_public = (
            self.root / "ProgramData" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        )
        self.programs_user = (
            self.root / "AppData" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        )
        self.public_desktop = self.root / "Public" / "Desktop"
        self.user_desktop = self.root / "User" / "Desktop"
        for directory in (
            self.programs_public,
            self.programs_user,
            self.public_desktop,
            self.user_desktop,
        ):
            directory.mkdir(parents=True)

        self.env = {
            "ProgramData": str(self.root / "ProgramData"),
            "APPDATA": str(self.root / "AppData"),
            "PUBLIC": str(self.root / "Public"),
            "USERPROFILE": str(self.root / "User"),
            "OneDrive": "",
            "OneDriveConsumer": "",
            "OneDriveCommercial": "",
        }

    def test_start_menu_and_desktop_are_scanned(self) -> None:
        with mock.patch.dict(os.environ, self.env):
            directories = _shortcut_directories()

        start_menu = [path for path, source in directories if source == "start_menu"]
        desktop = [path for path, source in directories if source == "desktop"]

        self.assertEqual(
            [path.resolve() for path in start_menu],
            [self.programs_public.resolve(), self.programs_user.resolve()],
        )
        self.assertEqual(
            [path.resolve() for path in desktop],
            [self.public_desktop.resolve(), self.user_desktop.resolve()],
        )

    def test_onedrive_desktop_is_deduplicated(self) -> None:
        env = dict(self.env, OneDrive=str(self.root / "User"))
        with mock.patch.dict(os.environ, env):
            directories = _shortcut_directories()

        desktop = [path for path, source in directories if source == "desktop"]
        self.assertEqual(
            [path.resolve() for path in desktop],
            [self.public_desktop.resolve(), self.user_desktop.resolve()],
        )

    def test_start_menu_wins_over_desktop_for_same_target(self) -> None:
        target = r"C:\Program Files\App\app.exe"
        from_start = make_app("App", target, source="start_menu")
        from_desktop = make_app("App (desktop)", target, source="desktop")

        self.assertTrue(_prefer(from_start, from_desktop))
        self.assertFalse(_prefer(from_desktop, from_start))


if __name__ == "__main__":
    unittest.main()
