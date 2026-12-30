from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import shortcut  # noqa: E402


class ShortcutTargetTest(unittest.TestCase):
    def test_source_run_targets_pythonw_and_main_script(self) -> None:
        target, arguments, working, icon = shortcut.shortcut_target()
        root = ROOT
        python = Path(sys.executable)
        windowless = python.with_name("pythonw.exe")
        expected_python = windowless if windowless.is_file() else python
        self.assertEqual(target, str(expected_python))
        self.assertIn(str(root / "main.py"), arguments)
        self.assertEqual(working, str(root))
        self.assertTrue(icon.endswith(",0"))
        self.assertIn("app.ico", icon)

    def test_frozen_targets_executable_with_own_icon(self) -> None:
        exe = Path(tempfile.gettempdir()) / "AppDeck" / "AppDeck.exe"
        with patch.object(
            shortcut.sys,
            "frozen",
            True,
            create=True,
        ), patch.object(shortcut.sys, "executable", str(exe)):
            target, arguments, working, icon = shortcut.shortcut_target()
        self.assertEqual(target, str(exe.resolve()))
        self.assertEqual(arguments, "")
        self.assertEqual(working, str(exe.resolve().parent))
        self.assertEqual(icon, f"{exe.resolve()},0")

    def test_desktop_dir_falls_back_to_profile_desktop(self) -> None:
        with (
            patch.object(shortcut.sys, "platform", "linux"),
            patch.dict(
                shortcut.os.environ,
                {"USERPROFILE": r"C:\Users\Tester"},
            ),
        ):
            desktop = shortcut.desktop_dir()
        self.assertEqual(desktop, Path(r"C:\Users\Tester") / "Desktop")


class DesktopShortcutTest(unittest.TestCase):
    def test_create_shortcut_saves_link_in_desktop_folder(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            calls: list[tuple[object, ...]] = []

            def fake_save(link_path, *args):
                calls.append((link_path, *args))
                Path(link_path).write_text("link", encoding="utf-8")

            with patch.object(
                shortcut, "_save_shortcut", side_effect=fake_save
            ), patch.object(
                shortcut,
                "shortcut_target",
                return_value=("C:/App.exe", "", "C:/", "C:/App.exe,0"),
            ):
                link = shortcut.create_desktop_shortcut(folder)

            self.assertEqual(link, folder / shortcut.SHORTCUT_FILENAME)
            self.assertTrue(link.is_file())
            self.assertEqual(
                calls,
                [
                    (
                        folder / shortcut.SHORTCUT_FILENAME,
                        "C:/App.exe",
                        "",
                        "C:/",
                        "C:/App.exe,0",
                    )
                ],
            )

    def test_create_shortcut_wraps_com_errors(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                shortcut, "_save_shortcut", side_effect=OSError("denied")
            ):
                with self.assertRaises(shortcut.ShortcutError) as context:
                    shortcut.create_desktop_shortcut(Path(directory))
        self.assertIn("denied", str(context.exception))

    def test_missing_desktop_folder_raises(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "nope"
            with self.assertRaises(shortcut.ShortcutError):
                shortcut.create_desktop_shortcut(missing)

    def test_missing_link_after_save_raises(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(shortcut, "_save_shortcut"):
                with self.assertRaises(shortcut.ShortcutError):
                    shortcut.create_desktop_shortcut(Path(directory))

    def test_save_shortcut_uses_wscript_shell(self) -> None:
        link = Path(tempfile.gettempdir()) / "AppDeck-test.lnk"
        link_data: dict[str, str] = {}
        saved: list[bool] = []

        class FakeLink:
            def __setattr__(self, name: str, value: str) -> None:
                link_data[name] = value

            def Save(self) -> None:  # noqa: N802
                saved.append(True)

        class FakeShell:
            def CreateShortcut(self, path: str):  # noqa: N802
                link_data["Path"] = path
                return FakeLink()

        def co_init() -> None:
            link_data["com"] = "init"

        def co_uninit() -> None:
            link_data["com"] = "uninit"

        pythoncom = SimpleNamespace(
            CoInitialize=co_init,
            CoUninitialize=co_uninit,
        )
        client = SimpleNamespace(Dispatch=lambda _name: FakeShell())
        with patch.dict(
            sys.modules,
            {
                "pythoncom": pythoncom,
                "win32com": SimpleNamespace(client=client),
                "win32com.client": client,
            },
        ):
            shortcut._save_shortcut(
                link, "C:/App.exe", "--flag", "C:/", "C:/App.exe,0"
            )
        self.assertEqual(saved, [True])
        self.assertEqual(link_data["Path"], str(link))
        self.assertEqual(link_data["TargetPath"], "C:/App.exe")
        self.assertEqual(link_data["Arguments"], "--flag")
        self.assertEqual(link_data["WorkingDirectory"], "C:/")
        self.assertEqual(link_data["IconLocation"], "C:/App.exe,0")
        self.assertEqual(link_data["com"], "uninit")


if __name__ == "__main__":
    unittest.main()
