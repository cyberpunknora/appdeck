from __future__ import annotations

import ctypes
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import autostart  # noqa: E402
import hotkey  # noqa: E402
from single_instance import SingleInstance  # noqa: E402
from storage import (  # noqa: E402
    LAUNCHER_DEFAULTS,
    SETTINGS_SCHEMA_VERSION,
    normalize_launcher,
    normalize_settings,
)


class LauncherSettingsTest(unittest.TestCase):
    def test_defaults_are_safe_and_close_to_tray_is_off(self) -> None:
        self.assertEqual(
            normalize_settings({})["launcher"], LAUNCHER_DEFAULTS
        )
        self.assertEqual(
            normalize_settings({})["schema_version"],
            SETTINGS_SCHEMA_VERSION,
        )
        self.assertGreaterEqual(SETTINGS_SCHEMA_VERSION, 11)
        self.assertIs(LAUNCHER_DEFAULTS["close_to_tray"], False)
        self.assertIs(LAUNCHER_DEFAULTS["start_minimized"], False)
        self.assertIs(LAUNCHER_DEFAULTS["autostart"], False)

    def test_bad_values_and_unknown_keys_are_dropped(self) -> None:
        normalized = normalize_launcher(
            {
                "close_to_tray": True,
                "start_minimized": "yes",
                "autostart": 1,
                "global_hotkey": False,
                "unknown": True,
            }
        )
        self.assertEqual(
            normalized,
            {
                "close_to_tray": True,
                "start_minimized": False,
                "autostart": False,
                "global_hotkey": False,
                "tray_hint_shown": False,
            },
        )
        self.assertEqual(
            normalize_launcher("broken"), dict(LAUNCHER_DEFAULTS)
        )


class AutostartTest(unittest.TestCase):
    def test_build_command_quotes_both_paths(self) -> None:
        executable = Path(r"C:\Python\pythonw.exe")
        script = Path(r"C:\Dev\app opener\main.py")
        command = autostart.build_command(
            executable=executable,
            script=script,
        )
        self.assertEqual(
            command,
            f'"{executable.resolve()}" "{script.resolve()}"',
        )

    def test_sync_enables_when_entry_missing(self) -> None:
        with (
            patch.object(autostart, "current_command", return_value=None),
            patch.object(
                autostart, "set_registered", return_value=True
            ) as setter,
        ):
            self.assertTrue(autostart.sync_registered(True))
        setter.assert_called_once_with(True)

    def test_sync_skips_when_command_matches(self) -> None:
        command = autostart.build_command(
            executable=Path(r"C:\Python\pythonw.exe"),
            script=Path(r"C:\Dev\apps-opener\main.py"),
        )
        with (
            patch.object(
                autostart, "current_command", return_value=command
            ),
            patch.object(autostart, "set_registered") as setter,
            patch.object(
                autostart, "build_command", return_value=command
            ),
        ):
            self.assertTrue(autostart.sync_registered(True))
        setter.assert_not_called()

    def test_sync_disables_existing_entry(self) -> None:
        with (
            patch.object(
                autostart, "current_command", return_value='"app"'
            ),
            patch.object(
                autostart, "set_registered", return_value=True
            ) as setter,
        ):
            self.assertTrue(autostart.sync_registered(False))
        setter.assert_called_once_with(False)

    def test_sync_disable_does_nothing_without_entry(self) -> None:
        with (
            patch.object(autostart, "current_command", return_value=None),
            patch.object(autostart, "set_registered") as setter,
        ):
            self.assertTrue(autostart.sync_registered(False))
        setter.assert_not_called()

    def test_task_manager_disabled_flag_is_recognized(self) -> None:
        with patch.object(
            autostart,
            "startup_approved_value",
            return_value=b"\x03\x00\x00\x00" + b"\x00" * 8,
        ):
            self.assertTrue(autostart.is_startup_disabled())
        with patch.object(
            autostart,
            "startup_approved_value",
            return_value=b"\x02\x00\x00\x00" + b"\x00" * 8,
        ):
            self.assertFalse(autostart.is_startup_disabled())

    def test_is_enabled_respects_registry_and_task_manager(self) -> None:
        with (
            patch.object(autostart, "current_command", return_value='"app"'),
            patch.object(
                autostart,
                "startup_approved_value",
                return_value=b"\x03\x00\x00\x00",
            ),
        ):
            self.assertFalse(autostart.is_enabled())
        with (
            patch.object(autostart, "current_command", return_value='"app"'),
            patch.object(autostart, "startup_approved_value", return_value=None),
        ):
            self.assertTrue(autostart.is_enabled())
        with (
            patch.object(autostart, "current_command", return_value=None),
            patch.object(autostart, "startup_approved_value", return_value=None),
        ):
            self.assertFalse(autostart.is_enabled())


@unittest.skipUnless(sys.platform == "win32", "Windows named mutex")
class SingleInstanceTest(unittest.TestCase):
    def test_second_instance_is_rejected_until_release(self) -> None:
        name = f"Local\\AppOpenerTest-{uuid.uuid4().hex}"
        first = SingleInstance(name)
        second = SingleInstance(name)
        self.assertTrue(first.acquire())
        try:
            self.assertFalse(second.acquire())
        finally:
            first.release()
        try:
            self.assertTrue(second.acquire())
        finally:
            second.release()

    def test_release_is_idempotent(self) -> None:
        instance = SingleInstance(f"Local\\AppOpenerTest-{uuid.uuid4().hex}")
        self.assertTrue(instance.acquire())
        instance.release()
        instance.release()


class GlobalHotkeyTest(unittest.TestCase):
    def test_register_and_unregister_use_same_id(self) -> None:
        with (
            patch.object(
                hotkey, "register_global_hotkey", return_value=True
            ) as register,
            patch.object(
                hotkey, "unregister_global_hotkey", return_value=True
            ) as unregister,
        ):
            handler = hotkey.GlobalHotkey(lambda: None)
            self.assertTrue(handler.register())
            self.assertTrue(handler.registered)
            self.assertTrue(handler.register())
            register.assert_called_once_with(
                hotkey.HOTKEY_ID,
                hotkey.DEFAULT_MODIFIERS,
                hotkey.DEFAULT_VK,
            )
            handler.unregister()
            unregister.assert_called_once_with(hotkey.HOTKEY_ID)
            self.assertFalse(handler.registered)

    def test_failed_registration_is_reported(self) -> None:
        with patch.object(
            hotkey, "register_global_hotkey", return_value=False
        ):
            handler = hotkey.GlobalHotkey(lambda: None)
            self.assertFalse(handler.register())
            self.assertFalse(handler.registered)

    @unittest.skipUnless(sys.platform == "win32", "Windows native message")
    def test_native_filter_handles_wm_hotkey(self) -> None:
        from ctypes import wintypes

        called: list[str] = []

        def callback() -> None:
            called.append("hotkey")

        handler = hotkey.GlobalHotkey(callback)
        handler._registered = True
        message = wintypes.MSG()
        message.message = hotkey.WM_HOTKEY
        message.wParam = hotkey.HOTKEY_ID
        with patch.object(hotkey.QTimer, "singleShot") as shot:
            handled = handler.nativeEventFilter(
                b"windows_generic_MSG", ctypes.addressof(message)
            )
        self.assertEqual(handled, (True, 0))
        shot.assert_called_once()
        self.assertEqual(shot.call_args.args[0], 0)
        self.assertIs(shot.call_args.args[1], callback)
        self.assertEqual(called, [])

    @unittest.skipUnless(sys.platform == "win32", "Windows native message")
    def test_native_filter_ignores_other_messages(self) -> None:
        from ctypes import wintypes

        handler = hotkey.GlobalHotkey(lambda: None)
        handler._registered = True
        message = wintypes.MSG()
        message.message = hotkey.WM_HOTKEY
        message.wParam = hotkey.HOTKEY_ID + 1
        with patch.object(hotkey.QTimer, "singleShot") as shot:
            self.assertEqual(
                handler.nativeEventFilter(
                    b"windows_generic_MSG", ctypes.addressof(message)
                ),
                (False, 0),
            )
        shot.assert_not_called()


if __name__ == "__main__":
    unittest.main()
