"""Шаг 18a: токены тем, акценты и их нормализация."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ui import theme


def _luminance(color: str) -> float:
    value = color.lstrip("#")
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]

    def linear(channel: float) -> float:
        if channel <= 0.03928:
            return channel / 12.92
        return ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


SURFACES = (
    "page",
    "bg",
    "surface",
    "surface_solid",
    "surface_alt",
    "surface_hover",
    "surface_pressed",
    "selection_bg",
    "hover_row",
    "accent_soft",
)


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
        self.assertEqual(theme.ACCENT, "#85553b")
        palette = self.application.palette()
        self.assertEqual(
            palette.color(palette.ColorRole.Window).name(), "#f6f5f3"
        )
        self.assertIn("#85553b", self.application.styleSheet())

    def test_text_and_accent_contrast_for_all_themes_and_accents(self) -> None:
        for mode in ("light", "dark"):
            for accent in theme.ACCENT_KEYS:
                theme.set_theme(mode, accent)
                tokens = theme.TOKENS
                for foreground in ("text", "text_muted"):
                    for surface in SURFACES:
                        with self.subTest(
                            mode=mode,
                            accent=accent,
                            foreground=foreground,
                            surface=surface,
                        ):
                            self.assertGreaterEqual(
                                _contrast(
                                    tokens[foreground], tokens[surface]
                                ),
                                4.5,
                            )
                for foreground in ("accent", "success", "danger", "warning"):
                    for surface in SURFACES:
                        with self.subTest(
                            mode=mode,
                            accent=accent,
                            foreground=foreground,
                            surface=surface,
                        ):
                            self.assertGreaterEqual(
                                _contrast(
                                    tokens[foreground], tokens[surface]
                                ),
                                4.5,
                            )
                for state in (
                    "accent",
                    "accent_hover",
                    "accent_pressed",
                ):
                    with self.subTest(
                        mode=mode, accent=accent, state=state
                    ):
                        self.assertGreaterEqual(
                            _contrast(tokens["on_accent"], tokens[state]),
                            4.5,
                        )

    def test_muted_icons_have_non_text_contrast(self) -> None:
        for mode in ("light", "dark"):
            theme.set_theme(mode, "mono")
            for surface in SURFACES:
                with self.subTest(mode=mode, surface=surface):
                    self.assertGreaterEqual(
                        _contrast(
                            theme.ICON_MUTED, theme.TOKENS[surface]
                        ),
                        3.0,
                    )


if __name__ == "__main__":
    unittest.main()
