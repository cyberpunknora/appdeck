from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from storage import (
    APP_STATE_DEFAULTS,
    APP_STATUS_FIELDS,
    COLUMN_WIDTH_DEFAULTS,
    DEFAULT_APPS_CONFIG,
    DIALOG_SIZE_DEFAULTS,
    MAX_APP_NAME_LENGTH,
    MAX_COLUMN_WIDTH,
    MIN_COLUMN_WIDTH,
    PROFILE_COLORS,
    PROFILE_NAME_MAX_LENGTH,
    SCAN_SOURCE_DEFAULTS,
    SECURITY_DEFAULTS,
    SETTINGS_SCHEMA_VERSION,
    StorageError,
    UI_DEFAULTS,
    add_manual_app,
    entry_key,
    get_app_state,
    load_apps_config,
    load_settings,
    normalize_app_state,
    normalize_column_widths,
    normalize_dialog_sizes,
    normalize_profiles,
    normalize_settings,
    remove_manual_app,
    save_apps_config,
    save_settings,
    set_app_state_value,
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


class NormalizeSettingsTest(StorageTestBase):
    def test_empty_settings_get_ui_defaults_and_version(self) -> None:
        normalized = normalize_settings({})

        self.assertEqual(normalized["ui"], dict(UI_DEFAULTS))
        self.assertEqual(normalized["schema_version"], SETTINGS_SCHEMA_VERSION)

    def test_existing_keys_are_preserved(self) -> None:
        normalized = normalize_settings(
            {"selected_ids": ["notepad"], "warning_shown": True}
        )

        self.assertEqual(normalized["selected_ids"], ["notepad"])
        self.assertTrue(normalized["warning_shown"])

    def test_broken_ui_section_is_replaced(self) -> None:
        for raw in (None, "on", [True]):
            with self.subTest(raw=raw):
                self.assertEqual(
                    normalize_settings({"ui": raw})["ui"],
                    dict(UI_DEFAULTS),
                )

    def test_bad_value_type_falls_back_to_default(self) -> None:
        normalized = normalize_settings({"ui": {"show_path": "нет"}})

        self.assertIs(normalized["ui"]["show_path"], True)

    def test_security_section_defaults_and_ignores_wrong_type(self) -> None:
        self.assertEqual(
            normalize_settings({})["security"], dict(SECURITY_DEFAULTS)
        )
        self.assertEqual(
            normalize_settings({"security": "off"})["security"],
            dict(SECURITY_DEFAULTS),
        )
        self.assertIs(
            normalize_settings(
                {"security": {"allow_close_system_protected": 1}}
            )["security"]["allow_close_system_protected"],
            False,
        )
        self.assertIs(
            normalize_settings(
                {"security": {"allow_close_system_protected": True}}
            )["security"]["allow_close_system_protected"],
            True,
        )

    def test_scan_sources_default_to_all_and_are_validated(self) -> None:
        self.assertEqual(
            normalize_settings({})["scan_sources"],
            dict(SCAN_SOURCE_DEFAULTS),
        )
        self.assertEqual(
            normalize_settings({"scan_sources": "all"})["scan_sources"],
            dict(SCAN_SOURCE_DEFAULTS),
        )
        normalized = normalize_settings(
            {
                "scan_sources": {
                    "shortcuts": False,
                    "uwp": "нет",
                    "portable": 0,
                    "unknown": False,
                }
            }
        )["scan_sources"]
        self.assertEqual(
            normalized,
            {
                "shortcuts": False,
                "registry": True,
                "uwp": True,
                "portable": True,
            },
        )

    def test_language_and_theme_defaults_and_validation(self) -> None:
        normalized = normalize_settings({})["ui"]
        self.assertEqual(normalized["language"], "system")
        self.assertEqual(normalized["theme"], "dark")
        self.assertEqual(normalized["accent"], "mono")

        normalized = normalize_settings(
            {"ui": {"language": "en", "theme": "system", "accent": "sage"}}
        )["ui"]
        self.assertEqual(normalized["language"], "en")
        self.assertEqual(normalized["theme"], "system")
        self.assertEqual(normalized["accent"], "sage")

        normalized = normalize_settings(
            {"ui": {"language": "system", "theme": "light"}}
        )["ui"]
        self.assertEqual(normalized["language"], "system")
        self.assertEqual(normalized["theme"], "light")

        for language in ("ru", "en", "zh"):
            normalized = normalize_settings(
                {"ui": {"language": language}}
            )["ui"]
            self.assertEqual(normalized["language"], language)

        for ui in (
            {"language": "de", "theme": "blue", "accent": "blue"},
            {"language": 1, "theme": True, "accent": 1},
        ):
            with self.subTest(ui=ui):
                fixed = normalize_settings({"ui": ui})["ui"]
                self.assertEqual(fixed["language"], "system")
                self.assertEqual(fixed["theme"], "dark")
                self.assertEqual(fixed["accent"], "mono")

    def test_scan_sources_default_to_all_and_are_validated(self) -> None:
        normalized = normalize_settings(
            {"ui": {"details_open": True, "theme": "dark"}}
        )

        self.assertIs(normalized["ui"]["details_open"], True)
        self.assertEqual(normalized["ui"]["theme"], "dark")

    def test_newer_schema_version_is_not_downgraded(self) -> None:
        normalized = normalize_settings({"schema_version": 99})

        self.assertEqual(normalized["schema_version"], 99)

    def test_junk_schema_version_is_replaced(self) -> None:
        for raw in (None, "1", True, 0):
            with self.subTest(raw=raw):
                self.assertEqual(
                    normalize_settings({"schema_version": raw})["schema_version"],
                    SETTINGS_SCHEMA_VERSION,
                )

    def test_column_widths_get_defaults(self) -> None:
        normalized = normalize_settings({})

        self.assertEqual(
            normalized["ui"]["column_widths"], dict(COLUMN_WIDTH_DEFAULTS)
        )

    def test_column_widths_are_validated(self) -> None:
        normalized = normalize_settings(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "ui": {
                    "column_widths": {
                        "check": 60,
                        "status": 150,
                        "name": 280,
                        "path": True,
                        "bogus": 100,
                    }
                }
            }
        )

        expected = dict(COLUMN_WIDTH_DEFAULTS)
        expected.update(check=60, status=150, name=280)
        self.assertEqual(normalized["ui"]["column_widths"], expected)

    def test_column_widths_are_clamped(self) -> None:
        normalized = normalize_settings(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "ui": {
                    "column_widths": {
                        "check": 1,
                        "status": 1,
                        "name": 1,
                        "path": 100_000,
                    }
                }
            }
        )

        expected = dict(COLUMN_WIDTH_DEFAULTS)
        expected.update(
            check=MIN_COLUMN_WIDTH,
            status=MIN_COLUMN_WIDTH,
            name=MIN_COLUMN_WIDTH,
            path=MAX_COLUMN_WIDTH,
        )
        self.assertEqual(normalized["ui"]["column_widths"], expected)

    def test_old_action_widths_are_dropped(self) -> None:
        normalized = normalize_settings(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "ui": {
                    "column_widths": {
                        "check": 60,
                        "status": 200,
                        "actions": 210,
                        "more": 40,
                        "name": 400,
                        "path": 350,
                    }
                }
            }
        )

        widths = normalized["ui"]["column_widths"]
        self.assertNotIn("actions", widths)
        self.assertNotIn("more", widths)
        self.assertEqual(widths["check"], 60)
        self.assertEqual(widths["status"], 200)
        self.assertEqual(widths["name"], 400)
        self.assertEqual(widths["path"], 350)

    def test_obsolete_context_actions_setting_is_dropped(self) -> None:
        normalized = normalize_settings(
            {"ui": {"actions_in_context_menu": True}}
        )

        self.assertNotIn("actions_in_context_menu", normalized["ui"])

    def test_legacy_column_widths_reset_to_defaults(self) -> None:
        normalized = normalize_settings(
            {
                "ui": {
                    "column_widths": {
                        "status": 58,
                        "name": 225,
                        "path": 627,
                    }
                }
            }
        )

        self.assertEqual(
            normalized["ui"]["column_widths"], dict(COLUMN_WIDTH_DEFAULTS)
        )

    def test_show_path_defaults_to_true(self) -> None:
        self.assertIs(normalize_settings({})["ui"]["show_path"], True)
        self.assertIs(
            normalize_settings({"ui": {"show_path": "да"}})["ui"]["show_path"],
            True,
        )
        self.assertIs(
            normalize_settings({"ui": {"show_path": True}})["ui"]["show_path"],
            True,
        )

    def test_details_open_defaults_to_false_and_validates_type(self) -> None:
        self.assertIs(normalize_settings({})["ui"]["details_open"], False)
        self.assertIs(
            normalize_settings({"ui": {"details_open": 1}})["ui"][
                "details_open"
            ],
            False,
        )
        self.assertIs(
            normalize_settings({"ui": {"details_open": True}})["ui"][
                "details_open"
            ],
            True,
        )

    def test_schema2_widths_and_geometry_reset_once(self) -> None:
        normalized = normalize_settings(
            {
                "schema_version": 2,
                "ui": {
                    "column_widths": {
                        "check": 60,
                        "status": 200,
                        "name": 400,
                        "path": 350,
                    },
                    "column_widths_custom": True,
                    "geometry": "QUJD",
                },
            }
        )

        ui = normalized["ui"]
        self.assertEqual(ui["column_widths"], dict(COLUMN_WIDTH_DEFAULTS))
        self.assertIs(ui["column_widths_custom"], True)
        self.assertEqual(ui["geometry"], "")
        self.assertIs(ui["filters_open"], False)
        self.assertEqual(ui["dialog_sizes"], dict(DIALOG_SIZE_DEFAULTS))
        self.assertEqual(normalized["schema_version"], SETTINGS_SCHEMA_VERSION)

    def test_schema3_layout_resets_once_and_keeps_other_settings(self) -> None:
        raw = {
            "schema_version": 3,
            "ui": {
                "show_path": True,
                "show_checkboxes": False,
                "details_open": True,
                "filters_open": True,
                "active_filter": "running",
                "sort": {"key": "path", "descending": False},
                "column_widths": {
                    "check": 60,
                    "status": 200,
                    "name": 400,
                    "path": 350,
                },
                "column_widths_custom": True,
                "geometry": "QUJD",
                "dialog_sizes": {
                    "settings": [700, 500],
                    "running_apps": [1200, 800],
                },
            },
        }
        normalized = normalize_settings(raw)
        ui = normalized["ui"]
        self.assertEqual(ui["column_widths"], dict(COLUMN_WIDTH_DEFAULTS))
        self.assertIs(ui["column_widths_custom"], True)
        self.assertEqual(ui["geometry"], "")
        self.assertIs(ui["filters_open"], False)
        self.assertEqual(ui["dialog_sizes"], dict(DIALOG_SIZE_DEFAULTS))
        self.assertIs(ui["show_path"], True)
        self.assertIs(ui["show_checkboxes"], False)
        self.assertIs(ui["details_open"], True)
        self.assertEqual(ui["active_filter"], "running")
        self.assertEqual(ui["sort"], {"key": "path", "descending": False})
        self.assertEqual(normalized["schema_version"], SETTINGS_SCHEMA_VERSION)

        # Повторная нормализация уже мигрированного файла ничего не сбрасывает.
        kept = normalize_settings(normalized)
        self.assertEqual(kept["ui"], ui)

        # В актуальной схеме ручные ширины, геометрия и размеры диалогов живут.
        raw["schema_version"] = SETTINGS_SCHEMA_VERSION
        current = normalize_settings(raw)["ui"]
        self.assertEqual(current["column_widths"]["name"], 400)
        self.assertEqual(current["geometry"], "QUJD")
        self.assertEqual(current["dialog_sizes"]["settings"], (700, 500))
        self.assertIs(current["filters_open"], True)

    def test_old_schema_layout_resets_to_calibrated_defaults(self) -> None:
        for version in (4, 5, 6, 7):
            with self.subTest(version=version):
                normalized = normalize_settings(
                    {
                        "schema_version": version,
                        "ui": {
                            "show_path": False,
                            "filters_open": True,
                            "details_open": True,
                            "column_widths": {
                                "check": 52,
                                "status": 118,
                                "name": 293,
                                "path": 621,
                            },
                            "column_widths_custom": True,
                            "geometry": "QUJD",
                            "dialog_sizes": {
                                "settings": [868, 496],
                                "profile_editor": [724, 400],
                                "profile_picker": [958, 475],
                                "running_apps": [937, 541],
                            },
                        },
                    }
                )
                ui = normalized["ui"]
                self.assertEqual(ui["column_widths"], dict(COLUMN_WIDTH_DEFAULTS))
                self.assertIs(ui["column_widths_custom"], True)
                self.assertEqual(ui["geometry"], "")
                self.assertIs(ui["filters_open"], False)
                self.assertEqual(ui["dialog_sizes"], dict(DIALOG_SIZE_DEFAULTS))
                self.assertIs(ui["show_path"], True)
                self.assertIs(ui["details_open"], True)
                self.assertEqual(
                    normalized["schema_version"], SETTINGS_SCHEMA_VERSION
                )

    def test_calibrated_defaults(self) -> None:
        normalized = normalize_settings({})
        ui = normalized["ui"]
        self.assertEqual(
            ui["column_widths"],
            {"check": 50, "status": 120, "name": 320, "path": 600},
        )
        self.assertIs(ui["column_widths_custom"], True)
        self.assertIs(ui["show_path"], True)
        self.assertIs(ui["details_open"], False)
        self.assertIs(ui["filters_open"], False)
        self.assertEqual(ui["dialog_sizes"], dict(DIALOG_SIZE_DEFAULTS))
        self.assertEqual(normalized["schema_version"], SETTINGS_SCHEMA_VERSION)
        self.assertEqual(ui["dialog_sizes"]["settings"], (940, 480))
        self.assertEqual(ui["dialog_sizes"]["profile_editor"], (700, 400))
        self.assertEqual(ui["dialog_sizes"]["running_apps"], (840, 480))
        self.assertEqual(ui["dialog_sizes"]["profile_picker"], (780, 440))

    def test_custom_widths_are_kept_in_current_schema(self) -> None:
        normalized = normalize_settings(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "ui": {
                    "column_widths": {
                        "check": 60,
                        "status": 200,
                        "name": 400,
                        "path": 350,
                    },
                    "column_widths_custom": "да",
                    "geometry": "  QUJD  ",
                },
            }
        )

        ui = normalized["ui"]
        self.assertEqual(ui["column_widths"]["name"], 400)
        self.assertIs(ui["column_widths_custom"], True)
        self.assertEqual(ui["geometry"], "QUJD")

    def test_geometry_defaults_to_empty_and_validates_type(self) -> None:
        self.assertEqual(normalize_settings({})["ui"]["geometry"], "")
        self.assertEqual(
            normalize_settings({"ui": {"geometry": 5}})["ui"]["geometry"], ""
        )
        self.assertEqual(
            normalize_settings(
                {
                    "schema_version": SETTINGS_SCHEMA_VERSION,
                    "ui": {"geometry": "  QUJD  "},
                }
            )["ui"]["geometry"],
            "QUJD",
        )

    def test_filters_open_defaults_to_false_and_validates_type(self) -> None:
        self.assertIs(normalize_settings({})["ui"]["filters_open"], False)
        self.assertIs(
            normalize_settings({"ui": {"filters_open": "нет"}})["ui"][
                "filters_open"
            ],
            False,
        )
        self.assertIs(
            normalize_settings(
                {
                    "schema_version": SETTINGS_SCHEMA_VERSION,
                    "ui": {"filters_open": True},
                }
            )["ui"]["filters_open"],
            True,
        )

    def test_dialog_sizes_default_and_clamp(self) -> None:
        self.assertEqual(
            normalize_dialog_sizes(None), dict(DIALOG_SIZE_DEFAULTS)
        )
        self.assertEqual(
            normalize_dialog_sizes(
                {
                    "settings": [10, 5000],
                    "profile_editor": ["700", 400],
                    "profile_picker": [700],
                    "running_apps": (1200, 800),
                    "bogus": [100, 100],
                }
            ),
            {
                "settings": (200, 4000),
                "profile_editor": DIALOG_SIZE_DEFAULTS["profile_editor"],
                "profile_picker": DIALOG_SIZE_DEFAULTS["profile_picker"],
                "running_apps": (1200, 800),
                "help": DIALOG_SIZE_DEFAULTS["help"],
            },
        )
        normalized = normalize_settings(
            {
                "schema_version": SETTINGS_SCHEMA_VERSION,
                "ui": {"dialog_sizes": {"settings": [700, 500]}},
            }
        )
        self.assertEqual(normalized["ui"]["dialog_sizes"]["settings"], (700, 500))
        self.assertEqual(
            normalized["ui"]["dialog_sizes"]["running_apps"],
            DIALOG_SIZE_DEFAULTS["running_apps"],
        )

    def test_active_filter_defaults_to_all_and_validates_key(self) -> None:
        self.assertEqual(normalize_settings({})["ui"]["active_filter"], "all")
        for bogus in (None, 5, True, "bogus", ["hidden"]):
            with self.subTest(raw=bogus):
                self.assertEqual(
                    normalize_settings({"ui": {"active_filter": bogus}})[
                        "ui"
                    ]["active_filter"],
                    "all",
                )
        for key in (
            "running",
            "favorite",
            "system",
            "protected",
            "admin",
            "hidden",
            "all",
        ):
            with self.subTest(key=key):
                self.assertEqual(
                    normalize_settings({"ui": {"active_filter": key}})[
                        "ui"
                    ]["active_filter"],
                    key,
                )

    def test_sort_defaults_and_validates(self) -> None:
        self.assertEqual(
            normalize_settings({})["ui"]["sort"],
            {"key": "name", "descending": True},
        )
        for bogus in (None, 5, "name", ["status"]):
            with self.subTest(raw=bogus):
                self.assertEqual(
                    normalize_settings({"ui": {"sort": bogus}})["ui"]["sort"],
                    {"key": "name", "descending": True},
                )
        for key in ("name", "status", "check", "path"):
            with self.subTest(key=key):
                sort = normalize_settings(
                    {
                        "ui": {
                            "sort": {
                                "key": key,
                                "descending": False,
                                "extra": "x",
                            }
                        }
                    }
                )["ui"]["sort"]
                self.assertEqual(
                    sort, {"key": key, "descending": False}
                )
        self.assertEqual(
            normalize_settings(
                {"ui": {"sort": {"key": "bogus", "descending": "да"}}}
            )["ui"]["sort"],
            {"key": "name", "descending": True},
        )

    def test_old_schema_status_default_migrates_to_name_once(self) -> None:
        old = normalize_settings(
            {
                "schema_version": 1,
                "ui": {"sort": {"key": "status", "descending": True}},
            }
        )
        self.assertEqual(
            old["ui"]["sort"], {"key": "name", "descending": True}
        )
        self.assertEqual(old["schema_version"], SETTINGS_SCHEMA_VERSION)

        explicit = normalize_settings(
            {
                "schema_version": 2,
                "ui": {"sort": {"key": "status", "descending": True}},
            }
        )
        self.assertEqual(
            explicit["ui"]["sort"], {"key": "status", "descending": True}
        )
        custom = normalize_settings(
            {
                "schema_version": 1,
                "ui": {"sort": {"key": "status", "descending": False}},
            }
        )
        self.assertEqual(
            custom["ui"]["sort"], {"key": "status", "descending": False}
        )

    def test_sort_pinned_obsolete_setting_is_dropped(self) -> None:
        normalized = normalize_settings({"ui": {"sort_pinned": True}})
        self.assertNotIn("sort_pinned", normalized["ui"])

    def test_obsolete_layout_keys_are_dropped(self) -> None:
        normalized = normalize_settings(
            {
                "ui": {
                    "splitter_sizes": [420, 160],
                    "plan_splitter_sizes": [620, 240],
                    "body_splitter_sizes": [600, 260],
                    "side_splitter_sizes": [220, 220],
                    "collapsed_groups": {"hidden": True},
                    "show_plan": True,
                    "show_log": False,
                    "sort_pinned": True,
                    "details_open": True,
                }
            }
        )

        for key in (
            "splitter_sizes",
            "plan_splitter_sizes",
            "body_splitter_sizes",
            "side_splitter_sizes",
            "collapsed_groups",
            "show_plan",
            "show_log",
            "sort_pinned",
        ):
            self.assertNotIn(key, normalized["ui"])
        self.assertIs(normalized["ui"]["details_open"], True)


class NormalizeColumnWidthsTest(unittest.TestCase):
    def test_non_dict_gives_defaults(self) -> None:
        for raw in (None, "wide", [300], 300):
            with self.subTest(raw=raw):
                self.assertEqual(
                    normalize_column_widths(raw), dict(COLUMN_WIDTH_DEFAULTS)
                )

    def test_bool_is_not_a_width(self) -> None:
        self.assertEqual(
            normalize_column_widths({"status": True, "path": False}),
            dict(COLUMN_WIDTH_DEFAULTS),
        )

    def test_result_is_a_new_dict(self) -> None:
        first = normalize_column_widths({"status": 200})
        first["status"] = 999

        self.assertEqual(
            normalize_column_widths({})["status"],
            COLUMN_WIDTH_DEFAULTS["status"],
        )



class AppStateTest(unittest.TestCase):
    def test_defaults_are_complete(self) -> None:
        self.assertEqual(
            set(APP_STATE_DEFAULTS),
            {"favorite", "hidden", "locked", "run_as_admin", "name"},
        )
        self.assertEqual(
            set(APP_STATUS_FIELDS),
            {"favorite", "hidden", "locked", "run_as_admin"},
        )

    def test_normalize_keeps_only_valid_non_default_fields(self) -> None:
        raw = {
            "good": {
                "favorite": True,
                "hidden": False,
                "locked": "yes",
                "run_as_admin": 1,
                "name": "  Мой блокнот  ",
                "bogus": True,
            },
            "empty": {"favorite": False, "name": "   "},
            "broken": "text",
            "": {"favorite": True},
        }

        self.assertEqual(
            normalize_app_state(raw),
            {"good": {"favorite": True, "name": "Мой блокнот"}},
        )

    def test_normalize_truncates_long_name(self) -> None:
        normalized = normalize_app_state(
            {"a": {"name": "я" * (MAX_APP_NAME_LENGTH + 20)}}
        )

        self.assertEqual(
            len(normalized["a"]["name"]), MAX_APP_NAME_LENGTH
        )

    def test_bool_is_not_a_name_and_string_is_not_a_flag(self) -> None:
        normalized = normalize_app_state(
            {"a": {"favorite": "да", "hidden": True, "name": True}}
        )

        self.assertEqual(normalized, {"a": {"hidden": True}})

    def test_non_dict_gives_empty_state(self) -> None:
        for raw in (None, "state", [1, 2], 5):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_app_state(raw), {})

    def test_get_app_state_fills_defaults(self) -> None:
        settings = {"app_state": {"a": {"favorite": True, "locked": "x"}}}

        state = get_app_state(settings, "a")

        self.assertEqual(state, {**APP_STATE_DEFAULTS, "favorite": True})
        self.assertEqual(
            get_app_state(settings, "missing"), dict(APP_STATE_DEFAULTS)
        )
        self.assertEqual(
            get_app_state({"app_state": "broken"}, "a"),
            dict(APP_STATE_DEFAULTS),
        )

    def test_set_value_compacts_defaults(self) -> None:
        settings: dict = {}

        self.assertTrue(
            set_app_state_value(settings, "a", "favorite", True)
        )
        self.assertEqual(settings["app_state"], {"a": {"favorite": True}})

        self.assertTrue(
            set_app_state_value(settings, "a", "favorite", False)
        )
        self.assertNotIn("a", settings["app_state"])

    def test_set_value_rejects_unknown_field_and_bad_type(self) -> None:
        settings: dict = {}

        self.assertFalse(set_app_state_value(settings, "a", "system", True))
        self.assertFalse(set_app_state_value(settings, "a", "favorite", 1))
        self.assertFalse(set_app_state_value(settings, "", "favorite", True))
        self.assertNotIn("app_state", settings)

    def test_normalize_settings_adds_empty_app_state(self) -> None:
        self.assertEqual(normalize_settings({})["app_state"], {})

    def test_normalize_settings_cleans_app_state(self) -> None:
        normalized = normalize_settings(
            {"app_state": {"a": {"locked": True, "secret": 1}}}
        )

        self.assertEqual(normalized["app_state"], {"a": {"locked": True}})


class ProfileStorageTest(unittest.TestCase):
    def test_settings_get_empty_profiles_list(self) -> None:
        self.assertEqual(normalize_settings({})["profiles"], [])

    def test_valid_profiles_are_normalized(self) -> None:
        raw = [
            {
                "id": "work",
                "name": "  Работа  ",
                "app_ids": ["chrome", "notepad", "chrome", "", 3],
                "close_app_ids": ["notepad", "chrome", "calc", "calc", 5],
                "close_unselected": False,
                "color": "#C42B1C",
                "order": 1,
            },
            {
                "id": "study",
                "name": "Учёба",
                "app_ids": ["word"],
                "close_app_ids": ["word", "calc"],
                "order": 0,
                "ignored": True,
            },
        ]

        profiles = normalize_profiles(raw)

        self.assertEqual(
            profiles,
            [
                {
                    "id": "study",
                    "name": "Учёба",
                    "app_ids": ["word"],
                    "close_app_ids": [],
                    "close_mode": "all_others",
                    "color": "#2e6bf5",
                    "order": 0,
                },
                {
                    "id": "work",
                    "name": "Работа",
                    "app_ids": ["chrome", "notepad"],
                    "close_app_ids": ["calc"],
                    "close_mode": "selected",
                    "color": "#c42b1c",
                    "order": 1,
                },
            ],
        )
        self.assertEqual(normalize_settings({"profiles": raw})["profiles"], profiles)

    def test_bad_color_is_replaced_by_position(self) -> None:
        profiles = normalize_profiles(
            [
                {"id": "a", "name": "A", "color": "red"},
                {"id": "b", "name": "B", "color": "#ffffff"},
                {"id": "c", "name": "C", "color": 5},
            ]
        )

        for position, profile in enumerate(profiles):
            self.assertEqual(
                profile["color"], PROFILE_COLORS[position % len(PROFILE_COLORS)]
            )

    def test_broken_profiles_value_gives_empty_list(self) -> None:
        for raw in (None, "profiles", {"id": "x"}, [None, 5, "x"]):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_profiles(raw), [])

    def test_missing_and_duplicate_ids_are_replaced(self) -> None:
        profiles = normalize_profiles(
            [
                {"name": "Без id", "app_ids": ["a"]},
                {"id": "dup", "name": "Первый"},
                {"id": "dup", "name": "Второй"},
                {"id": "  ", "name": "Пустой id"},
            ]
        )

        ids = [profile["id"] for profile in profiles]
        self.assertEqual(len(ids), 4)
        self.assertEqual(len(set(ids)), 4)
        self.assertTrue(all(ids))
        self.assertEqual(ids[1], "dup")
        self.assertEqual(profiles[2]["name"], "Второй")

    def test_names_are_trimmed_bounded_and_never_empty(self) -> None:
        long_name = "Я" * (PROFILE_NAME_MAX_LENGTH + 20)
        profiles = normalize_profiles(
            [
                {"id": "a", "name": "   "},
                {"id": "b", "name": 42},
                {"id": "c", "name": long_name},
            ]
        )

        self.assertEqual(profiles[0]["name"], "Профиль")
        self.assertEqual(profiles[1]["name"], "Профиль")
        self.assertEqual(len(profiles[2]["name"]), PROFILE_NAME_MAX_LENGTH)

    def test_legacy_close_unselected_migrates_to_close_mode(self) -> None:
        profiles = normalize_profiles(
            [
                {
                    "id": "a",
                    "name": "A",
                    "close_unselected": "нет",
                    "close_app_ids": ["one"],
                },
                {"id": "b", "name": "B", "close_unselected": 0},
                {
                    "id": "c",
                    "name": "C",
                    "close_unselected": False,
                    "close_app_ids": ["two"],
                },
                {
                    "id": "d",
                    "name": "D",
                    "close_unselected": True,
                    "close_app_ids": ["three"],
                },
            ]
        )

        self.assertEqual(profiles[0]["close_mode"], "all_others")
        self.assertEqual(profiles[0]["close_app_ids"], [])
        self.assertEqual(profiles[1]["close_mode"], "all_others")
        self.assertEqual(profiles[2]["close_mode"], "selected")
        self.assertEqual(profiles[2]["close_app_ids"], ["two"])
        self.assertEqual(profiles[3]["close_mode"], "all_others")
        self.assertEqual(profiles[3]["close_app_ids"], [])
        for profile in profiles:
            self.assertNotIn("close_unselected", profile)

    def test_close_mode_values_and_bad_mode_fallback(self) -> None:
        profiles = normalize_profiles(
            [
                {"id": "a", "name": "A", "close_mode": "none",
                 "close_app_ids": ["one"]},
                {"id": "b", "name": "B", "close_mode": "selected",
                 "close_app_ids": ["two"]},
                {"id": "c", "name": "C", "close_mode": "all_others",
                 "close_app_ids": ["three"]},
                {"id": "d", "name": "D", "close_mode": "all_except",
                 "close_app_ids": ["four"]},
                {"id": "e", "name": "E", "close_mode": "bad",
                 "close_unselected": False, "close_app_ids": ["five"]},
                {"id": "f", "name": "F", "close_mode": 5},
            ]
        )

        modes = {profile["id"]: profile["close_mode"] for profile in profiles}
        self.assertEqual(
            modes,
            {
                "a": "none",
                "b": "selected",
                "c": "all_others",
                "d": "all_except",
                "e": "selected",
                "f": "all_others",
            },
        )
        ids = {profile["id"]: profile["close_app_ids"] for profile in profiles}
        self.assertEqual(ids["a"], [])
        self.assertEqual(ids["b"], ["two"])
        self.assertEqual(ids["c"], [])
        self.assertEqual(ids["d"], ["four"])
        self.assertEqual(ids["e"], ["five"])
        self.assertEqual(ids["f"], [])

    def test_close_ids_still_exclude_launch_ids(self) -> None:
        profiles = normalize_profiles(
            [
                {
                    "id": "a",
                    "name": "A",
                    "app_ids": ["one"],
                    "close_app_ids": ["one", "two"],
                    "close_mode": "selected",
                }
            ]
        )

        self.assertEqual(profiles[0]["close_app_ids"], ["two"])

    def test_order_is_sorted_and_reindexed(self) -> None:
        profiles = normalize_profiles(
            [
                {"id": "late", "name": "Поздний", "order": 10},
                {"id": "no-order", "name": "Без номера"},
                {"id": "first", "name": "Первый", "order": 0},
            ]
        )

        self.assertEqual(
            [profile["id"] for profile in profiles],
            ["first", "no-order", "late"],
        )
        self.assertEqual(
            [profile["order"] for profile in profiles], [0, 1, 2]
        )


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

    def test_remove_deletes_only_matching_entry(self) -> None:
        add_manual_app(self.apps_path, self.make_entry())
        add_manual_app(self.apps_path, self.make_entry(args=["--new"]))

        removed = remove_manual_app(
            self.apps_path, r"C:\Windows\System32\notepad.exe"
        )

        self.assertTrue(removed)
        config = load_apps_config(self.apps_path)
        self.assertEqual(len(config["manual_apps"]), 1)
        self.assertEqual(config["manual_apps"][0]["args"], ["--new"])

    def test_remove_unknown_entry_returns_false(self) -> None:
        self.assertFalse(
            remove_manual_app(self.apps_path, r"C:\Tools\missing.exe")
        )

    def test_remove_keeps_apps_json_when_entry_not_found(self) -> None:
        add_manual_app(self.apps_path, self.make_entry())

        remove_manual_app(self.apps_path, r"C:\Tools\missing.exe")

        config = load_apps_config(self.apps_path)
        self.assertEqual(len(config["manual_apps"]), 1)

    def test_remove_from_broken_config_raises(self) -> None:
        self.apps_path.write_text("oops", encoding="utf-8")
        with self.assertRaises(StorageError):
            remove_manual_app(self.apps_path, r"C:\Tools\app.exe")


if __name__ == "__main__":
    unittest.main()
