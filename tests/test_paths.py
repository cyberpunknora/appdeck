from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import paths
import version


class VersionTest(unittest.TestCase):
    def test_release_name_version_and_links(self) -> None:
        self.assertEqual(version.APP_NAME, "AppDeck")
        self.assertRegex(version.APP_VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(
            version.GITHUB_URL, "https://github.com/cyberpunknora/appdeck"
        )
        self.assertTrue(version.ISSUES_URL.startswith(version.GITHUB_URL))
        self.assertTrue(version.ISSUES_URL.endswith("/issues/new"))

    def test_data_directory_name(self) -> None:
        self.assertEqual(paths.DATA_DIR.name, version.APP_DATA_DIR)

    def test_icon_assets_exist(self) -> None:
        root = Path(__file__).resolve().parents[1]
        self.assertTrue((root / "assets" / "app.ico").is_file())
        self.assertTrue((root / "assets" / "icons" / "app.svg").is_file())


class MigrateLegacyDataTest(unittest.TestCase):
    def test_copies_missing_files_without_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            old = root / "old"
            older = root / "older"
            data.mkdir()
            old.mkdir()
            older.mkdir()
            (old / "settings.json").write_text('{"old": true}', encoding="utf-8")
            (older / "settings.json").write_text(
                '{"older": true}', encoding="utf-8"
            )
            (old / "apps.json").write_text('{"apps": []}', encoding="utf-8")
            (data / "apps.json").write_text('{"keep": true}', encoding="utf-8")
            (old / "unrelated.txt").write_text("x", encoding="utf-8")
            with (
                patch.object(paths, "DATA_DIR", data),
                patch.object(paths, "legacy_dirs", return_value=(old, older)),
            ):
                copied = paths.migrate_legacy_data()

            self.assertEqual(
                copied, [data / "settings.json"]
            )
            self.assertEqual(
                (data / "settings.json").read_text(encoding="utf-8"),
                '{"old": true}',
            )
            self.assertEqual(
                (data / "apps.json").read_text(encoding="utf-8"),
                '{"keep": true}',
            )
            self.assertFalse((data / "unrelated.txt").exists())

            with (
                patch.object(paths, "DATA_DIR", data),
                patch.object(paths, "legacy_dirs", return_value=(old, older)),
            ):
                self.assertEqual(paths.migrate_legacy_data(), [])

    def test_frozen_uses_executable_dir_not_source_base_dir(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            exe_dir = root / "dist" / "AppDeck"
            base_dir = root / "repo"
            appdata = root / "appdata"
            with (
                patch.object(paths.sys, "frozen", True, create=True),
                patch.object(
                    paths, "executable_dir", return_value=exe_dir
                ),
                patch.object(paths, "BASE_DIR", base_dir),
                patch.object(paths, "_appdata_root", return_value=appdata),
            ):
                dirs = paths.legacy_dirs()
            self.assertIn(exe_dir, dirs)
            self.assertNotIn(base_dir, dirs)
            self.assertIn(appdata / "apps-opener", dirs)

    def test_missing_legacy_directories_are_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / "data"
            with (
                patch.object(paths, "DATA_DIR", data),
                patch.object(
                    paths, "legacy_dirs", return_value=(root / "missing",)
                ),
            ):
                self.assertEqual(paths.migrate_legacy_data(), [])
            self.assertTrue(data.is_dir())


if __name__ == "__main__":
    unittest.main()
