from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from storage import (
    DEFAULT_APPS_CONFIG,
    StorageError,
    add_manual_app,
    entry_key,
    load_apps_config,
    load_settings,
    save_apps_config,
    save_settings,
)


class StorageTestBase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.settings_path = self.dir / "settings.json"
        self.apps_path = self.dir / "apps.json"


class SettingsTest(StorageTestBase):
    def test_settings_roundtrip_keeps_cyrillic(self) -> None:
        settings = {"selected_ids": ["a", "b"], "warning_shown": True}
        self.assertTrue(save_settings(self.settings_path, settings))
        self.assertEqual(load_settings(self.settings_path), settings)

        text = self.settings_path.read_text(encoding="utf-8")
        self.assertNotIn("\\u", text)

    def test_missing_settings_give_empty_dict(self) -> None:
        self.assertEqual(load_settings(self.settings_path), {})

    def test_broken_settings_do_not_raise(self) -> None:
        self.settings_path.write_text("{ not json", encoding="utf-8")
        with self.assertLogs("storage", level="WARNING"):
            self.assertEqual(load_settings(self.settings_path), {})

    def test_settings_are_written_atomically(self) -> None:
        save_settings(self.settings_path, {"selected_ids": []})

        leftovers = [path.name for path in self.dir.iterdir() if path.suffix == ".tmp"]
        self.assertEqual(leftovers, [])
        self.assertEqual(
            json.loads(self.settings_path.read_text(encoding="utf-8")),
            {"selected_ids": []},
        )

    def test_save_failure_returns_false(self) -> None:
        # Путь занят папкой: запись невозможна, но приложение не падает.
        with self.assertLogs("storage", level="WARNING"):
            self.assertFalse(save_settings(self.dir, {"selected_ids": []}))


class AppsConfigTest(StorageTestBase):
    def test_missing_config_gives_defaults(self) -> None:
        config = load_apps_config(self.apps_path)
        self.assertEqual(set(config), set(DEFAULT_APPS_CONFIG))
        self.assertEqual(config["manual_apps"], [])

    def test_defaults_are_not_shared_between_calls(self) -> None:
        config = load_apps_config(self.apps_path)
        config["manual_apps"].append({"name": "X"})
        self.assertEqual(load_apps_config(self.apps_path)["manual_apps"], [])

    def test_broken_config_raises(self) -> None:
        self.apps_path.write_text("[]", encoding="utf-8")
        with self.assertRaises(StorageError):
            load_apps_config(self.apps_path)

    def test_save_keeps_unknown_keys(self) -> None:
        config = load_apps_config(self.apps_path)
        config["custom_key"] = {"nested": True}
        save_apps_config(self.apps_path, config)

        saved = json.loads(self.apps_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["custom_key"], {"nested": True})
        self.assertEqual(saved["never_close_processes"], [])

    def test_entry_key_normalizes_target(self) -> None:
        first = entry_key({"target": r"C:\Apps\App.exe", "args": ["--x"]})
        second = entry_key({"target": "c:/apps/app.exe", "args": ["--x"]})
        self.assertEqual(first, second)

    def test_entry_key_includes_arguments(self) -> None:
        plain = entry_key({"target": r"C:\Riot\RiotClientServices.exe"})
        league = entry_key(
            {
                "target": r"C:\Riot\RiotClientServices.exe",
                "args": ["--launch-product=league_of_legends"],
            }
        )
        self.assertNotEqual(plain, league)


class ManualAppsTest(StorageTestBase):
    def make_entry(self, name: str = "Блокнот", **overrides: object) -> dict:
        entry = {
            "name": name,
            "target": r"C:\Windows\System32\notepad.exe",
            "args": [],
            "processes": ["notepad.exe"],
            "working_directory": r"C:\Windows\System32",
        }
        entry.update(overrides)
        return entry

    def test_add_creates_entry(self) -> None:
        self.assertTrue(add_manual_app(self.apps_path, self.make_entry()))

        config = json.loads(self.apps_path.read_text(encoding="utf-8"))
        self.assertEqual(len(config["manual_apps"]), 1)
        self.assertEqual(config["manual_apps"][0]["name"], "Блокнот")
        self.assertEqual(config["manual_apps"][0]["target"], r"C:\Windows\System32\notepad.exe")

    def test_add_writes_readable_cyrillic(self) -> None:
        add_manual_app(self.apps_path, self.make_entry())
        raw = self.apps_path.read_text(encoding="utf-8")
        self.assertIn("Блокнот", raw)
        self.assertNotIn("\\u0411", raw)

    def test_second_add_updates_instead_of_duplicating(self) -> None:
        add_manual_app(self.apps_path, self.make_entry())
        added = add_manual_app(
            self.apps_path,
            self.make_entry(name="Блокнот Windows", target=r"c:/windows/system32/notepad.exe"),
        )
        self.assertFalse(added)

        config = json.loads(self.apps_path.read_text(encoding="utf-8"))
        self.assertEqual(len(config["manual_apps"]), 1)
        self.assertEqual(config["manual_apps"][0]["name"], "Блокнот Windows")

    def test_same_target_with_other_args_is_another_entry(self) -> None:
        add_manual_app(self.apps_path, self.make_entry())
        added = add_manual_app(
            self.apps_path,
            self.make_entry(name="Блокнот с аргументом", args=["--new"]),
        )
        self.assertTrue(added)

        config = json.loads(self.apps_path.read_text(encoding="utf-8"))
        self.assertEqual(len(config["manual_apps"]), 2)

    def test_add_preserves_other_config_sections(self) -> None:
        config = load_apps_config(self.apps_path)
        config["never_close_processes"] = ["opencode.exe"]
        save_apps_config(self.apps_path, config)

        add_manual_app(self.apps_path, self.make_entry())

        saved = load_apps_config(self.apps_path)
        self.assertEqual(saved["never_close_processes"], ["opencode.exe"])
        self.assertEqual(len(saved["manual_apps"]), 1)

    def test_add_to_broken_config_raises(self) -> None:
        self.apps_path.write_text("oops", encoding="utf-8")
        with self.assertRaises(StorageError):
            add_manual_app(self.apps_path, self.make_entry())


if __name__ == "__main__":
    unittest.main()
