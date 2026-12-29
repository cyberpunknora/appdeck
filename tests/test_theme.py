"""Шаг 18a: токены тем, акценты и их нормализация."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui import theme


class ThemeTokensTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def tearDown(self) -> None:
        theme.set_theme("dark", "mono")

    def test_light_and_dark_base_tokens(self) -> None:
        theme.set_theme("light", "mono")
        self.assertEqual(theme.BG, "#f6f5f3")
        self.assertEqual(theme.PAGE, "#e8e6e2")
        self.assertEqual(theme.TEXT, "#1b1a18")

        theme.set_theme("dark", "mono")
        self.assertEqual(theme.BG, "#0d0d0e")
        self.assertEqual(theme.PAGE, "#060607")
        self.assertEqual(theme.SURFACE, "#131314")

    def test_five_accents_change_accent_and_on_accent(self) -> None:
        seen = set()
        for key in theme.ACCENT_KEYS:
            theme.set_theme("light", key)
            seen.add(theme.ACCENT)
            self.assertNotEqual(theme.ACCENT, theme.ON_ACCENT)
            self.assertIn(theme.ACCENT, theme.stylesheet())
        self.assertEqual(len(seen), 5)

        theme.set_theme("dark", "mono")
        self.assertEqual(theme.ACCENT, "#c7c4be")
        self.assertEqual(theme.ON_ACCENT, "#141415")

    def test_unknown_values_fall_back_to_defaults(self) -> None:
        theme.set_theme("blue", "unknown")
        self.assertEqual(theme.current_mode(), "dark")
        self.assertEqual(theme.current_accent(), "mono")
        self.assertEqual(theme.ACCENT, "#c7c4be")

    def test_system_mode_resolves_to_light_or_dark(self) -> None:
        with mock.patch.object(theme, "system_prefers_dark", return_value=True):
            self.assertEqual(theme.resolve_mode("system"), "dark")
        with mock.patch.object(theme, "system_prefers_dark", return_value=False):
            self.assertEqual(theme.resolve_mode("system"), "light")

    def test_check_icon_contrasts_with_accent(self) -> None:
        theme.set_theme("light", "mono")
        light_qss = theme.stylesheet()
        self.assertIn("check.svg", light_qss)
        self.assertNotIn("check-dark.svg", light_qss)
        self.assertIn("chevron-muted-light.svg", light_qss)

        theme.set_theme("dark", "mono")
        dark_qss = theme.stylesheet()
        self.assertIn("check-dark.svg", dark_qss)
        self.assertIn("chevron-muted-dark.svg", dark_qss)

    def test_apply_updates_palette_and_stylesheet(self) -> None:
        theme.apply(self.application, "light", "copper")
        self.assertEqual(theme.BG, "#f6f5f3")
        self.assertEqual(theme.ACCENT, "#945f42")
        palette = self.application.palette()
        self.assertEqual(
            palette.color(palette.ColorRole.Window).name(), "#f6f5f3"
        )
        self.assertIn("#945f42", self.application.styleSheet())


if __name__ == "__main__":
    unittest.main()
