from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import discovery as discovery_module
from app_control import AppInfo
from discovery import (
    _collapse_same_names,
    _discover_app_paths,
    _discover_portable,
    _discover_shortcuts,
    _discover_uninstall,
    _discover_uwp_apps,
    _exe_from_display_icon,
    _is_excluded,
    _is_system_protected,
    _is_uninstall_noise,
    _manifest_executables,
    _manual_apps,
    _merge_apps,
    _never_close_names,
    _prefer,
    _shortcut_directories,
    _uninstall_entry_to_app,
    discover_apps,
    is_system_component,
    is_system_target,
    load_cache,
    make_id,
    normalize_target,
    parse_arguments,
    save_cache,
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

    def test_never_close_names_are_empty_by_default(self) -> None:
        self.assertEqual(_never_close_names({}), set())

    def test_never_close_names_from_config(self) -> None:
        names = _never_close_names({"never_close_processes": ["MyGame.exe"]})
        self.assertEqual(names, {"mygame.exe"})

    def test_manual_app_can_be_protected(self) -> None:
        config = {
            "manual_apps": [
                {
                    "name": "OpenCode",
                    "target": r"C:\Apps\OpenCode.exe",
                    "processes": ["OpenCode.exe"],
                }
            ],
            "never_close_processes": ["opencode.exe"],
        }
        apps = _manual_apps(config, _never_close_names(config))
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

    def test_manual_copy_of_uwp_app_is_dropped(self) -> None:
        auto = make_app(
            "Notepad",
            r"shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            processes=("Notepad.exe",),
            source="uwp",
        )
        manual = make_app(
            "Блокнот",
            r"C:\Windows\System32\notepad.exe",
            processes=("notepad.exe",),
            source="manual",
        )

        merged = _merge_apps([auto], [manual])

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].name, "Notepad")
        self.assertEqual(merged[0].source, "uwp")

    def test_manual_preset_with_arguments_is_kept(self) -> None:
        auto = make_app(
            "Notepad",
            r"shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            processes=("Notepad.exe",),
            source="uwp",
        )
        manual = make_app(
            "Notepad preset",
            r"C:\Windows\System32\notepad.exe",
            args=("--open", "notes.txt"),
            processes=("notepad.exe",),
            source="manual",
        )

        merged = _merge_apps([auto], [manual])

        self.assertEqual(len(merged), 2)

    def test_manual_app_does_not_block_uwp_discovery(self) -> None:
        manual = make_app(
            "Блокнот",
            r"C:\Windows\System32\notepad.exe",
            processes=("notepad.exe",),
            source="manual",
        )
        uwp = make_app(
            "Notepad",
            r"shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            processes=("Notepad.exe",),
            source="uwp",
        )
        seen_reserved: list[set[str]] = []

        def discover_uwp(
            _config: dict, reserved: set[str]
        ) -> list[AppInfo]:
            seen_reserved.append(set(reserved))
            return [] if "notepad.exe" in reserved else [uwp]

        with (
            mock.patch.object(discovery_module, "load_manual_config", return_value={}),
            mock.patch.object(discovery_module, "_never_close_names", return_value=set()),
            mock.patch.object(
                discovery_module, "_manual_apps", return_value=[manual]
            ),
            mock.patch.object(
                discovery_module, "_discover_shortcuts", return_value=[]
            ),
            mock.patch.object(
                discovery_module, "_discover_uwp_apps", side_effect=discover_uwp
            ),
            mock.patch.object(
                discovery_module, "_discover_app_paths", return_value=[]
            ),
            mock.patch.object(
                discovery_module, "_discover_uninstall", return_value=[]
            ),
            mock.patch.object(
                discovery_module, "_discover_portable", return_value=[]
            ),
        ):
            apps = discover_apps({})

        self.assertEqual(seen_reserved, [set()])
        self.assertEqual([app.name for app in apps], ["Notepad"])
        self.assertEqual(apps[0].source, "uwp")

    def test_portable_folder_with_uninstaller_is_found(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "GTA San Andreas"
            folder.mkdir()
            (folder / "gta_sa.exe").write_bytes(b"MZ" * 100)
            (folder / "unins000.exe").write_bytes(b"MZ")

            apps = _discover_portable({}, set(), roots=[root])

        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].name, "GTA San Andreas")
        self.assertEqual(Path(apps[0].target).name, "gta_sa.exe")
        self.assertEqual(apps[0].source, "portable")

    def test_portable_folder_without_uninstaller_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "Some Game"
            folder.mkdir()
            (folder / "game.exe").write_bytes(b"MZ")

            apps = _discover_portable({}, set(), roots=[root])

        self.assertEqual(apps, [])

    def test_portable_scan_skips_crash_handler(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "Risk of Rain 2"
            folder.mkdir()
            (folder / "Risk of Rain 2.exe").write_bytes(b"MZ" * 10)
            (folder / "UnityCrashHandler64.exe").write_bytes(b"MZ" * 100)
            (folder / "unins000.exe").write_bytes(b"MZ")

            apps = _discover_portable({}, set(), roots=[root])

        self.assertEqual(len(apps), 1)
        self.assertEqual(Path(apps[0].target).name, "Risk of Rain 2.exe")

    def test_portable_scan_goes_one_level_deep(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "Games" / "My Game"
            folder.mkdir(parents=True)
            (folder / "mygame.exe").write_bytes(b"MZ")
            (folder / "unins000.exe").write_bytes(b"MZ")

            apps = _discover_portable({}, set(), roots=[root])

        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].name, "My Game")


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
        self.assertTrue(
            _is_system_protected(
                "Terminal",
                "shell:AppsFolder\\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App",
                ("WindowsTerminal.exe",),
            )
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
        self.taskbar = (
            self.root
            / "AppData"
            / "Microsoft"
            / "Internet Explorer"
            / "Quick Launch"
            / "User Pinned"
            / "TaskBar"
        )
        for directory in (
            self.programs_public,
            self.programs_user,
            self.public_desktop,
            self.user_desktop,
            self.taskbar,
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
        taskbar = [path for path, source in directories if source == "taskbar"]

        self.assertEqual(
            [path.resolve() for path in start_menu],
            [self.programs_public.resolve(), self.programs_user.resolve()],
        )
        self.assertEqual(
            [path.resolve() for path in desktop],
            [self.public_desktop.resolve(), self.user_desktop.resolve()],
        )
        self.assertEqual([path.resolve() for path in taskbar], [self.taskbar.resolve()])

    def test_pinned_taskbar_app_is_picked_up(self) -> None:
        target = self.root / "Apps" / "v2rayN.exe"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"MZ")
        item = mock.Mock()
        item.TargetPath = str(target)
        item.Arguments = ""
        item.WorkingDirectory = str(target.parent)
        shell = mock.Mock()
        shell.CreateShortcut.return_value = item

        with mock.patch.dict(os.environ, self.env), mock.patch(
            "discovery.win32com"
        ) as win32com, mock.patch("discovery.pythoncom"), mock.patch(
            "discovery._collapse_same_names", side_effect=lambda apps: apps
        ):
            win32com.client.Dispatch.return_value = shell
            (self.taskbar / "v2rayN.lnk").write_bytes(b"")

            found = _discover_shortcuts({}, set())

        self.assertEqual([app.name for app in found], ["v2rayN"])
        self.assertEqual(found[0].source, "taskbar")

    def test_taskbar_wins_over_start_menu_for_same_target(self) -> None:
        target = r"C:\Program Files\App\app.exe"
        from_taskbar = make_app("App", target, source="taskbar")
        from_start = make_app("App (start)", target, source="start_menu")

        self.assertTrue(_prefer(from_taskbar, from_start))
        self.assertFalse(_prefer(from_start, from_taskbar))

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


class RegistryDiscoveryTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = {
            "exclude_name_patterns": [],
            "exclude_target_patterns": [],
            "exclude_aumid_patterns": [],
        }
        self.never_close = _never_close_names({})

    def exe(self, name: str, folder: Path | None = None) -> Path:
        path = (folder or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        return path

    def uninstall_entry(self, exe: Path, **values: object) -> dict[str, object]:
        entry: dict[str, object] = {
            "DisplayName": "My App",
            "DisplayIcon": f'"{exe}",0',
        }
        entry.update(values)
        return entry

    def test_display_icon_cleans_index_and_quotes(self) -> None:
        self.assertEqual(
            _exe_from_display_icon(r'"C:\Program Files\App\app.exe",0'),
            Path(r"C:\Program Files\App\app.exe"),
        )
        self.assertEqual(
            _exe_from_display_icon(r"C:\App\app.exe,-1"),
            Path(r"C:\App\app.exe"),
        )
        self.assertEqual(
            _exe_from_display_icon(r'"C:\App\app.exe"'),
            Path(r"C:\App\app.exe"),
        )

    def test_display_icon_expands_environment_variables(self) -> None:
        with mock.patch.dict(os.environ, {"MYAPPDIR": r"C:\Apps\MyApp"}):
            self.assertEqual(
                _exe_from_display_icon(r"%MYAPPDIR%\app.exe,0"),
                Path(r"C:\Apps\MyApp\app.exe"),
            )

    def test_display_icon_rejects_non_executable(self) -> None:
        self.assertIsNone(_exe_from_display_icon(r"C:\App\icon.dll,0"))
        self.assertIsNone(_exe_from_display_icon(""))
        self.assertIsNone(_exe_from_display_icon(None))

    def test_uninstall_noise_flags(self) -> None:
        self.assertTrue(_is_uninstall_noise({"SystemComponent": 1}))
        self.assertTrue(_is_uninstall_noise({"SystemComponent": "1"}))
        self.assertTrue(_is_uninstall_noise({"ParentKeyName": "Windows"}))
        for release_type in ("Update", "Hotfix", "Security Update", "security update"):
            self.assertTrue(_is_uninstall_noise({"ReleaseType": release_type}))
        self.assertFalse(_is_uninstall_noise({"DisplayName": "My App"}))

    def test_uninstall_entry_builds_app(self) -> None:
        exe = self.exe("MyApp.exe")
        app = _uninstall_entry_to_app(
            self.uninstall_entry(exe), self.config, self.never_close
        )

        self.assertIsNotNone(app)
        assert app is not None
        self.assertEqual(app.name, "My App")
        self.assertEqual(app.target, str(exe))
        self.assertEqual(app.processes, ("MyApp.exe",))
        self.assertEqual(app.working_directory, str(exe.parent))
        self.assertEqual(app.source, "registry_uninstall")
        self.assertFalse(app.protected)

    def test_uninstall_entry_requires_name_and_existing_exe(self) -> None:
        exe = self.exe("MyApp.exe")
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe, DisplayName=""),
                self.config,
                self.never_close,
            )
        )
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe, DisplayIcon=f'"{exe.parent / "icon.dll"}",0'),
                self.config,
                self.never_close,
            )
        )
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe, DisplayIcon=r"C:\Missing\app.exe,0"),
                self.config,
                self.never_close,
            )
        )

    def test_uninstall_entry_skips_installers(self) -> None:
        for name in ("unins000.exe", "uninstall.exe", "setup.exe", "update.exe"):
            exe = self.exe(name)
            self.assertIsNone(
                _uninstall_entry_to_app(
                    self.uninstall_entry(exe), self.config, self.never_close
                ),
                name,
            )

    def test_uninstall_entry_skips_system_components(self) -> None:
        exe = self.exe("MyApp.exe")
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe, SystemComponent=1),
                self.config,
                self.never_close,
            )
        )
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe, ParentKeyName="Windows"),
                self.config,
                self.never_close,
            )
        )

    def test_uninstall_entry_skips_noise_folders(self) -> None:
        exe = self.exe("app.exe", self.root / "Package Cache" / "{GUID}")
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe), self.config, self.never_close
            )
        )

    def test_uninstall_entry_skips_protected_process(self) -> None:
        exe = self.exe("explorer.exe")
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe), self.config, self.never_close
            )
        )

    def test_uninstall_entry_respects_exclude_patterns(self) -> None:
        exe = self.exe("Noisy.exe")
        config = dict(self.config, exclude_name_patterns=["Noisy*"])
        self.assertIsNone(
            _uninstall_entry_to_app(
                self.uninstall_entry(exe, DisplayName="Noisy App"),
                config,
                self.never_close,
            )
        )

    def test_app_paths_adds_existing_executable(self) -> None:
        exe = self.exe("MyTool.exe")
        with mock.patch(
            "discovery._app_path_entries", return_value=[("MyTool.exe", str(exe))]
        ):
            apps = _discover_app_paths(self.config, self.never_close)

        self.assertEqual(len(apps), 1)
        app = apps[0]
        self.assertEqual(app.name, "MyTool")
        self.assertEqual(app.target, str(exe))
        self.assertEqual(app.processes, ("MyTool.exe",))
        self.assertEqual(app.source, "registry_app_paths")

    def test_app_paths_skips_missing_and_non_executable(self) -> None:
        dll = self.root / "tool.dll"
        dll.write_bytes(b"")
        entries = [
            ("Missing.exe", str(self.root / "missing.exe")),
            ("Tool.dll", str(dll)),
        ]
        with mock.patch("discovery._app_path_entries", return_value=entries):
            self.assertEqual(
                _discover_app_paths(self.config, self.never_close), []
            )

    def test_app_paths_skips_system_root_and_windows_apps(self) -> None:
        windows = self.root / "Windows"
        system_exe = self.exe("tool.exe", windows / "System32")
        packaged_exe = self.exe(
            "helper.exe", self.root / "Program Files" / "WindowsApps" / "Package"
        )
        entries = [
            ("Tool.exe", str(system_exe)),
            ("Helper.exe", str(packaged_exe)),
        ]
        with mock.patch.dict(os.environ, {"SystemRoot": str(windows)}), mock.patch(
            "discovery._app_path_entries", return_value=entries
        ):
            self.assertEqual(
                _discover_app_paths(self.config, self.never_close), []
            )

    def test_app_paths_skips_reserved_process_and_name(self) -> None:
        exe = self.exe("MyTool.exe")
        entries = [("MyTool.exe", str(exe))]
        with mock.patch("discovery._app_path_entries", return_value=entries):
            self.assertEqual(
                _discover_app_paths(
                    self.config, self.never_close, {"mytool.exe"}, set()
                ),
                [],
            )
            self.assertEqual(
                _discover_app_paths(
                    self.config, self.never_close, set(), {"mytool"}
                ),
                [],
            )

    def test_app_paths_does_not_duplicate_same_target(self) -> None:
        exe = self.exe("MyTool.exe")
        entries = [
            ("MyTool.exe", str(exe)),
            ("MyTool.exe", str(exe)),
        ]
        with mock.patch("discovery._app_path_entries", return_value=entries):
            apps = _discover_app_paths(self.config, self.never_close)
        self.assertEqual(len(apps), 1)

    def test_registry_system_tool_is_protected(self) -> None:
        exe = self.exe("cmd.exe")
        with mock.patch(
            "discovery._app_path_entries", return_value=[("Command Prompt", str(exe))]
        ):
            apps = _discover_app_paths(self.config, self.never_close)

        self.assertEqual(len(apps), 1)
        self.assertTrue(apps[0].protected)

    def test_uninstall_skips_duplicates_from_other_sources(self) -> None:
        exe = self.exe("MyApp.exe")
        entry = self.uninstall_entry(exe)
        with mock.patch("discovery._uninstall_entries", return_value=[entry]):
            self.assertEqual(
                _discover_uninstall(
                    self.config, self.never_close, {"myapp.exe"}, set()
                ),
                [],
            )
            self.assertEqual(
                _discover_uninstall(
                    self.config, self.never_close, set(), {"my app"}
                ),
                [],
            )

    def test_merge_prefers_start_menu_over_registry(self) -> None:
        target = r"C:\Program Files\App\app.exe"
        from_start = make_app(
            "App", target, processes=("app.exe",), source="start_menu"
        )
        from_registry = make_app(
            "App 1.0", target, processes=("app.exe",), source="registry_uninstall"
        )

        merged = _merge_apps([from_registry, from_start], [])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].source, "start_menu")


class SystemDetectionTest(unittest.TestCase):
    def test_system32_and_syswow64_are_system(self) -> None:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        for folder in ("System32", "SysWOW64"):
            with self.subTest(folder=folder):
                self.assertTrue(
                    is_system_target(os.path.join(root, folder, "tool.exe"))
                )
                self.assertTrue(
                    is_system_target(
                        os.path.join(root, folder, "sub", "tool.exe")
                    )
                )

    def test_program_files_and_shell_targets_are_not_system(self) -> None:
        self.assertFalse(
            is_system_target(r"C:\Program Files\App\app.exe")
        )
        self.assertFalse(
            is_system_component(
                "Store App", "shell:AppsFolder\\Microsoft.SomeApp_123!App"
            )
        )

    def test_protected_executable_is_system(self) -> None:
        self.assertTrue(
            is_system_component(
                "Command Prompt",
                r"C:\Tools\cmd.exe",
                ("cmd.exe",),
            )
        )

    def test_manual_system32_app_is_system_but_not_protected(self) -> None:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        target = os.path.join(root, "System32", "notepad.exe")
        config = {
            "manual_apps": [{"name": "Блокнот", "target": target}],
        }

        apps = _manual_apps(config, set())

        self.assertEqual(len(apps), 1)
        self.assertTrue(apps[0].system)
        self.assertFalse(apps[0].protected)
        self.assertFalse(apps[0].is_protected)

    def test_manual_protected_tool_in_system32_stays_protected(self) -> None:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        target = os.path.join(root, "System32", "cmd.exe")
        config = {
            "manual_apps": [{"name": "Command Prompt", "target": target}],
        }

        apps = _manual_apps(config, set())

        self.assertEqual(len(apps), 1)
        self.assertTrue(apps[0].system)
        self.assertTrue(apps[0].protected)
        self.assertTrue(apps[0].is_protected)

    def test_manual_app_outside_windows_is_not_system(self) -> None:
        config = {
            "manual_apps": [
                {"name": "Tool", "target": r"C:\Tools\tool.exe"}
            ],
        }

        apps = _manual_apps(config, set())

        self.assertEqual(len(apps), 1)
        self.assertFalse(apps[0].system)
        self.assertFalse(apps[0].protected)


class CacheAppFieldsTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache_path = Path(temp.name) / "apps_cache.json"

    def test_roundtrip_keeps_system_and_original_name(self) -> None:
        app = AppInfo(
            id="notepad",
            name="Блокнот",
            target=r"C:\Windows\System32\notepad.exe",
            processes=("notepad.exe",),
            protected=True,
            system=True,
            favorite=True,
            locked=True,
        )

        with mock.patch.object(
            discovery_module, "CACHE_PATH", self.cache_path
        ):
            save_cache([app])
            loaded = load_cache()

        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded), 1)
        cached = loaded[0]
        self.assertTrue(cached.system)
        self.assertTrue(cached.protected)
        self.assertEqual(cached.original_name, "Блокнот")
        # Пользовательские статусы в кэше не хранятся и не восстанавливаются.
        self.assertFalse(cached.favorite)
        self.assertFalse(cached.locked)


class CacheTimestampTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache_path = Path(temp.name) / "apps_cache.json"

    def read_with(self, payload: dict) -> datetime | None:
        self.cache_path.write_text(
            json.dumps(payload), encoding="utf-8"
        )
        with mock.patch.object(
            discovery_module, "CACHE_PATH", self.cache_path
        ):
            return discovery_module.cache_refreshed_at()

    def test_roundtrip_after_save_cache(self) -> None:
        with mock.patch.object(
            discovery_module, "CACHE_PATH", self.cache_path
        ):
            discovery_module.save_cache([])
            moment = discovery_module.cache_refreshed_at()

        self.assertIsNotNone(moment)
        self.assertLess(
            abs((datetime.now(timezone.utc) - moment).total_seconds()), 5
        )

    def test_missing_or_broken_file_returns_none(self) -> None:
        with mock.patch.object(
            discovery_module, "CACHE_PATH", self.cache_path
        ):
            self.assertIsNone(discovery_module.cache_refreshed_at())

        self.cache_path.write_text("не json", encoding="utf-8")
        with mock.patch.object(
            discovery_module, "CACHE_PATH", self.cache_path
        ):
            self.assertIsNone(discovery_module.cache_refreshed_at())

    def test_wrong_version_or_field_returns_none(self) -> None:
        self.assertIsNone(
            self.read_with(
                {
                    "version": discovery_module.CACHE_VERSION - 1,
                    "discovered_at": "2026-12-09T10:00:00+00:00",
                }
            )
        )
        self.assertIsNone(
            self.read_with(
                {
                    "version": discovery_module.CACHE_VERSION,
                    "discovered_at": "вчера",
                }
            )
        )
        self.assertIsNone(
            self.read_with({"version": discovery_module.CACHE_VERSION})
        )

    def test_naive_timestamp_is_treated_as_utc(self) -> None:
        moment = self.read_with(
            {
                "version": discovery_module.CACHE_VERSION,
                "discovered_at": "2026-12-09T10:00:00",
            }
        )
        self.assertEqual(
            moment, datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
        )


class ScanSourcesTest(unittest.TestCase):
    def test_default_sources_run_all_groups(self) -> None:
        shortcut = make_app("Short", r"C:\Apps\short.exe")
        uwp = make_app("Uwp", r"C:\Apps\uwp.exe", source="uwp")
        portable = make_app("Port", r"C:\Apps\port.exe", source="portable")
        app_path = make_app("Path", r"C:\Apps\path.exe", source="registry_app_paths")
        uninstall = make_app(
            "Uninst", r"C:\Apps\uninst.exe", source="registry_uninstall"
        )
        with (
            mock.patch.object(discovery_module, "pythoncom", None),
            mock.patch(
                "discovery._discover_shortcuts", return_value=[shortcut]
            ) as shortcuts,
            mock.patch("discovery._discover_uwp_apps", return_value=[uwp]) as uwp_fn,
            mock.patch(
                "discovery._discover_portable", return_value=[portable]
            ) as portable_fn,
            mock.patch(
                "discovery._discover_app_paths", return_value=[app_path]
            ) as paths,
            mock.patch(
                "discovery._discover_uninstall", return_value=[uninstall]
            ) as uninstall_fn,
        ):
            apps = discover_apps({"manual_apps": []}, None)

        self.assertTrue(shortcuts.called)
        self.assertTrue(uwp_fn.called)
        self.assertTrue(portable_fn.called)
        self.assertTrue(paths.called)
        self.assertTrue(uninstall_fn.called)
        self.assertEqual(
            {app.source for app in apps},
            {
                "start_menu",
                "uwp",
                "portable",
                "registry_app_paths",
                "registry_uninstall",
            },
        )

    def test_only_selected_groups_run_and_manual_always_loaded(self) -> None:
        manual = make_app("Manual", r"C:\Tools\manual.exe", source="manual")
        shortcut = make_app("Short", r"C:\Apps\short.exe")
        with (
            mock.patch.object(discovery_module, "pythoncom", None),
            mock.patch(
                "discovery._discover_shortcuts", return_value=[shortcut]
            ) as shortcuts,
            mock.patch("discovery._discover_uwp_apps") as uwp_fn,
            mock.patch("discovery._discover_portable") as portable_fn,
            mock.patch("discovery._discover_app_paths") as paths,
            mock.patch("discovery._discover_uninstall") as uninstall_fn,
            mock.patch(
                "discovery._manual_apps", return_value=[manual]
            ) as manual_fn,
        ):
            apps = discover_apps({}, sources={"shortcuts"})

        self.assertTrue(shortcuts.called)
        self.assertTrue(manual_fn.called)
        for skipped in (uwp_fn, portable_fn, paths, uninstall_fn):
            skipped.assert_not_called()
        self.assertEqual({app.id for app in apps}, {shortcut.id, manual.id})

    def test_empty_sources_still_load_manual_apps(self) -> None:
        manual = make_app("Manual", r"C:\Tools\manual.exe", source="manual")
        with (
            mock.patch.object(discovery_module, "pythoncom", None),
            mock.patch("discovery._discover_shortcuts") as shortcuts,
            mock.patch("discovery._discover_uwp_apps") as uwp_fn,
            mock.patch("discovery._discover_portable") as portable_fn,
            mock.patch("discovery._discover_app_paths") as paths,
            mock.patch("discovery._discover_uninstall") as uninstall_fn,
            mock.patch("discovery._manual_apps", return_value=[manual]),
        ):
            apps = discover_apps({}, sources=())

        for skipped in (shortcuts, uwp_fn, portable_fn, paths, uninstall_fn):
            skipped.assert_not_called()
        self.assertEqual([app.id for app in apps], [manual.id])

    def test_mapping_sources_use_only_enabled_values(self) -> None:
        self.assertEqual(
            discovery_module.normalize_scan_sources(
                {
                    "shortcuts": True,
                    "registry": False,
                    "uwp": True,
                    "portable": False,
                }
            ),
            {"shortcuts", "uwp"},
        )
        self.assertEqual(
            discovery_module.normalize_scan_sources({"bogus": True}),
            set(),
        )

        shortcut = make_app("Short", r"C:\Apps\short.exe")
        with (
            mock.patch.object(discovery_module, "pythoncom", None),
            mock.patch(
                "discovery._discover_shortcuts", return_value=[shortcut]
            ) as shortcuts,
            mock.patch("discovery._discover_uwp_apps") as uwp_fn,
            mock.patch("discovery._discover_portable") as portable_fn,
            mock.patch("discovery._discover_app_paths") as paths,
            mock.patch("discovery._discover_uninstall") as uninstall_fn,
        ):
            apps = discover_apps(
                {"manual_apps": []},
                sources={
                    "shortcuts": True,
                    "registry": False,
                    "uwp": False,
                    "portable": False,
                },
            )

        self.assertTrue(shortcuts.called)
        for skipped in (uwp_fn, portable_fn, paths, uninstall_fn):
            skipped.assert_not_called()
        self.assertEqual([app.id for app in apps], [shortcut.id])

    def test_unknown_sources_are_ignored_and_none_means_all(self) -> None:
        self.assertEqual(
            discovery_module.normalize_scan_sources(None),
            set(discovery_module.SCAN_SOURCE_KEYS),
        )
        self.assertEqual(
            discovery_module.normalize_scan_sources(["uwp", "bogus", 3]),
            {"uwp"},
        )
        self.assertEqual(
            discovery_module.normalize_scan_sources("shortcuts"),
            {"shortcuts"},
        )
        self.assertEqual(
            discovery_module.normalize_scan_sources(42),
            set(discovery_module.SCAN_SOURCE_KEYS),
        )
        self.assertEqual(
            discovery_module.normalize_scan_sources("bogus"), set()
        )

    def test_load_or_discover_passes_sources_only_on_real_scan(self) -> None:
        cached = make_app("Cached", r"C:\Apps\cached.exe")
        fresh = make_app("Fresh", r"C:\Apps\fresh.exe")
        from discovery import load_or_discover

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cache_path = Path(temp.name) / "apps_cache.json"
        with (
            mock.patch.object(discovery_module, "CACHE_PATH", cache_path),
            mock.patch.object(
                discovery_module, "load_manual_config", return_value={}
            ),
            mock.patch.object(discovery_module, "save_cache") as save,
            mock.patch.object(
                discovery_module, "discover_apps", return_value=[fresh]
            ) as discover,
        ):
            self.assertEqual([app.id for app in load_or_discover(False, {"uwp"})], [fresh.id])
            discover.assert_called_once_with({}, {"uwp"})
            save.assert_called_once()

            save_cache([cached])
            discover.reset_mock()
            save.reset_mock()
            self.assertEqual(
                [app.id for app in load_or_discover(False, {"uwp"})],
                [cached.id],
            )
            discover.assert_not_called()
            save.assert_not_called()

            load_or_discover(True, {"registry"})
            discover.assert_called_once_with({}, {"registry"})

    def test_has_cache_reflects_cache_file(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cache_path = Path(temp.name) / "apps_cache.json"
        with mock.patch.object(discovery_module, "CACHE_PATH", cache_path):
            self.assertFalse(discovery_module.has_cache())
            cache_path.write_text("{}", encoding="utf-8")
            self.assertTrue(discovery_module.has_cache())


if __name__ == "__main__":
    unittest.main()
