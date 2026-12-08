from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from main import parse_ui_argument  # noqa: E402


class UiArgumentTest(unittest.TestCase):
    def test_default_is_tk(self) -> None:
        self.assertEqual(parse_ui_argument([]), "tk")

    def test_qt_flag(self) -> None:
        self.assertEqual(parse_ui_argument(["--ui", "qt"]), "qt")

    def test_equals_form(self) -> None:
        self.assertEqual(parse_ui_argument(["--ui=tk"]), "tk")

    def test_last_value_wins(self) -> None:
        self.assertEqual(parse_ui_argument(["--ui", "qt", "--ui=tk"]), "tk")

    def test_unknown_value_is_rejected(self) -> None:
        with self.assertRaises(SystemExit):
            parse_ui_argument(["--ui", "gtk"])

    def test_missing_value_is_rejected(self) -> None:
        with self.assertRaises(SystemExit):
            parse_ui_argument(["--ui"])

    def test_unrelated_arguments_are_ignored(self) -> None:
        self.assertEqual(parse_ui_argument(["--verbose", "main.py"]), "tk")


if __name__ == "__main__":
    unittest.main()
