from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import discovery  # noqa: E402
import main as main_module  # noqa: E402
from storage import (  # noqa: E402
    COLUMN_WIDTH_DEFAULTS,
    DIALOG_SIZE_DEFAULTS,
)
from main import (  # noqa: E402
    fresh_environment,
    is_fresh_run,
    is_profile_run,
)


class CliFlagsTest(unittest.TestCase):
    def test_fresh_flag_is_recognized(self) -> None:
        self.assertTrue(is_fresh_run(["--fresh"]))
        self.assertFalse(is_fresh_run([]))
        self.assertFalse(is_fresh_run(["--freshness"]))

    def test_profile_flag_is_recognized(self) -> None:
        self.assertTrue(is_profile_run(["--profile"]))
        self.assertFalse(is_profile_run([]))
        self.assertFalse(is_profile_run(["--profiles"]))

    def test_legacy_ui_flag_is_gone(self) -> None:
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("tkinter", source)
        self.assertNotIn("parse_ui_argument", source)
        self.assertFalse((ROOT / "gui.py").exists())


class SingleInstanceMainTest(unittest.TestCase):
    class RejectedInstance:
        def __init__(self) -> None:
            self.acquire_calls = 0
            self.release_calls = 0

        def acquire(self) -> bool:
            self.acquire_calls += 1
            return False

        def release(self) -> None:
            self.release_calls += 1

    def test_second_instance_activates_running_window(self) -> None:
        instance = self.RejectedInstance()
        with (
            patch.object(main_module, "configure_logging"),
            patch.object(
                main_module, "SingleInstance", return_value=instance
            ),
            patch.object(
                main_module.window_activation,
                "activate_running_instance",
                return_value=True,
            ) as activate,
            patch.object(
                main_module.window_activation, "notify_already_running"
            ) as notify,
        ):
            main_module.main([])
        activate.assert_called_once_with(main_module.tr("app.window_title"))
        notify.assert_not_called()
        self.assertEqual(instance.acquire_calls, 1)
        self.assertEqual(instance.release_calls, 0)

    def test_second_instance_notifies_when_window_not_found(self) -> None:
        instance = self.RejectedInstance()
        with (
            patch.object(main_module, "configure_logging"),
            patch.object(
                main_module, "SingleInstance", return_value=instance
            ),
            patch.object(
                main_module.window_activation,
                "activate_running_instance",
                return_value=False,
            ),
            patch.object(
                main_module.window_activation, "notify_already_running"
            ) as notify,
        ):
            main_module.main([])
        notify.assert_called_once_with(
            main_module.tr("dialog.single_instance.title"),
            main_module.tr("dialog.single_instance.message"),
        )
        self.assertEqual(instance.acquire_calls, 1)
        self.assertEqual(instance.release_calls, 0)

    def test_first_instance_writes_and_clears_pid_file(self) -> None:
        class AcceptedInstance:
            def __init__(self) -> None:
                self.release_calls = 0

            def acquire(self) -> bool:
                return True

            def release(self) -> None:
                self.release_calls += 1

        class FakeController:
            def __init__(self, **kwargs: object) -> None:
                self.kwargs = kwargs

            def flush_settings(self) -> bool:
                return True

            def stop_settings_writer(self) -> None:
                return None

        instance = AcceptedInstance()
        with (
            patch.object(main_module, "configure_logging"),
            patch.object(
                main_module, "SingleInstance", return_value=instance
            ),
            patch.object(
                main_module.window_activation, "write_instance_pid"
            ) as write_pid,
            patch.object(
                main_module.window_activation, "clear_instance_pid"
            ) as clear_pid,
            patch("controller.AppController", FakeController),
            patch.object(main_module, "run_qt"),
        ):
            main_module.main([])
        write_pid.assert_called_once_with()
        clear_pid.assert_called_once_with()
        self.assertEqual(instance.release_calls, 1)


class FreshEnvironmentTest(unittest.TestCase):
    def test_fresh_paths_are_isolated_and_restored(self) -> None:
        import i18n

        old_cache = discovery.CACHE_PATH
        old_apps = discovery.APPS_CONFIG_PATH
        old_override = i18n.OVERRIDE_PATH
        with tempfile.TemporaryDirectory() as directory:
            fresh_dir = Path(directory)
            with fresh_environment(fresh_dir):
                self.assertEqual(
                    discovery.CACHE_PATH, fresh_dir / "apps_cache.json"
                )
                self.assertEqual(
                    discovery.APPS_CONFIG_PATH, fresh_dir / "apps.json"
                )
                self.assertEqual(
                    i18n.OVERRIDE_PATH,
                    fresh_dir / i18n.OVERRIDE_FILENAME,
                )
                self.assertFalse((fresh_dir / "settings.json").exists())
                self.assertFalse((fresh_dir / "apps.json").exists())
                config = discovery.load_manual_config()
                self.assertEqual(config["manual_apps"], [])
                self.assertEqual(config["exclude_name_patterns"], [])
            self.assertEqual(discovery.CACHE_PATH, old_cache)
            self.assertEqual(discovery.APPS_CONFIG_PATH, old_apps)
            self.assertEqual(i18n.OVERRIDE_PATH, old_override)

    def test_fresh_environment_restores_paths_after_error(self) -> None:
        old_cache = discovery.CACHE_PATH
        old_apps = discovery.APPS_CONFIG_PATH
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(RuntimeError):
                with fresh_environment(Path(directory)):
                    raise RuntimeError("boom")
        self.assertEqual(discovery.CACHE_PATH, old_cache)
        self.assertEqual(discovery.APPS_CONFIG_PATH, old_apps)

    def test_main_fresh_closes_log_before_removing_temp_directory(self) -> None:
        log_dirs: list[Path] = []
        root = logging.getLogger()
        saved_handlers = list(root.handlers)
        for handler in saved_handlers:
            root.removeHandler(handler)

        def fake_run_qt(controller, *, manage_system: bool = True) -> None:
            for handler in root.handlers:
                filename = getattr(handler, "baseFilename", None)
                if filename and Path(filename).name == "app.log":
                    log_dirs.append(Path(filename).parent)
                    logging.getLogger(__name__).warning("fresh log")
        try:
            with patch.object(
                main_module, "run_qt", side_effect=fake_run_qt
            ):
                main_module.main(["--fresh"])
            self.assertEqual(len(log_dirs), 1)
            self.assertFalse(log_dirs[0].exists())
            self.assertFalse(
                [
                    handler
                    for handler in root.handlers
                    if getattr(handler, "baseFilename", None)
                ]
            )
        finally:
            main_module.close_logging()
            for handler in saved_handlers:
                root.addHandler(handler)

    def test_main_fresh_starts_with_defaults_in_temp_directory(self) -> None:
        captured: dict[str, object] = {}

        def fake_run_qt(controller, *, manage_system: bool = True) -> None:
            captured["manage_system"] = manage_system
            captured["settings_path"] = controller.settings_path
            captured["apps_path"] = controller.apps_path
            captured["cache_path"] = discovery.CACHE_PATH
            captured["apps_config_path"] = discovery.APPS_CONFIG_PATH
            captured["ui"] = controller.ui_settings()
            captured["profiles"] = list(controller.profiles)
            captured["selected"] = set(controller.selected_ids)
            captured["first_run"] = controller.is_first_run
            captured["scan_sources"] = controller.scan_sources()
            controller.set_ui_setting("show_path", True)

        old_cache = discovery.CACHE_PATH
        old_apps = discovery.APPS_CONFIG_PATH
        with (
            patch.object(main_module, "configure_logging"),
            patch.object(main_module, "run_qt", side_effect=fake_run_qt),
        ):
            main_module.main(["--fresh"])

        settings_path = captured["settings_path"]
        assert isinstance(settings_path, Path)
        self.assertFalse(settings_path.exists())
        self.assertNotEqual(settings_path, old_cache.parent / "settings.json")
        self.assertNotEqual(captured["apps_path"], old_apps)
        self.assertEqual(
            captured["cache_path"], settings_path.parent / "apps_cache.json"
        )
        self.assertEqual(
            captured["apps_config_path"],
            settings_path.parent / "apps.json",
        )
        self.assertEqual(captured["profiles"], [])
        self.assertEqual(captured["selected"], set())
        self.assertTrue(captured["first_run"])
        self.assertFalse(captured["manage_system"])
        self.assertEqual(
            captured["scan_sources"],
            {
                "shortcuts": True,
                "registry": True,
                "uwp": True,
                "portable": True,
            },
        )
        default_ui = captured["ui"]
        assert isinstance(default_ui, dict)
        self.assertTrue(default_ui["show_path"])
        self.assertTrue(default_ui["show_checkboxes"])
        self.assertTrue(default_ui["column_widths_custom"])
        self.assertEqual(
            default_ui["column_widths"], {"check": 50, "status": 120, "name": 320, "path": 600}
        )
        self.assertFalse(default_ui["details_open"])
        self.assertFalse(default_ui["filters_open"])
        self.assertEqual(default_ui["active_filter"], "all")
        self.assertEqual(default_ui["sort"]["key"], "name")
        self.assertTrue(default_ui["sort"]["descending"])
        self.assertEqual(default_ui["geometry"], "")
        self.assertEqual(default_ui["dialog_sizes"], DIALOG_SIZE_DEFAULTS)
        self.assertEqual(discovery.CACHE_PATH, old_cache)
        self.assertEqual(discovery.APPS_CONFIG_PATH, old_apps)


if __name__ == "__main__":
    unittest.main()
