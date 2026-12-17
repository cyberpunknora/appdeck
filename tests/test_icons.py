from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import icons  # noqa: E402

EXPECTED = {
    "star",
    "pencil",
    "lock",
    "eye",
    "eye-off",
    "shield",
    "play",
    "stop",
    "trash",
    "chevron",
    "check",
    "refresh",
    "settings",
    "search",
}


class IconsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        icons.clear_cache()

    def test_expected_icons_exist(self) -> None:
        self.assertTrue(EXPECTED.issubset(set(icons.icon_names())))
        for name in EXPECTED:
            self.assertTrue((icons.ICONS_DIR / f"{name}.svg").is_file(), name)

    def test_pixmap_renders_with_requested_color(self) -> None:
        pixmap = icons.pixmap("star", "#ff0000")

        self.assertFalse(pixmap.isNull())
        image = pixmap.toImage()
        self.assertEqual(
            (image.width(), image.height()),
            (icons.ICON_SIZE, icons.ICON_SIZE),
        )
        opaque = [
            image.pixelColor(x, y)
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() > 0
        ]
        self.assertTrue(opaque)
        self.assertTrue(any(color.red() > 200 for color in opaque))
        self.assertFalse(any(color.blue() > 150 for color in opaque))

    def test_icon_wraps_pixmap(self) -> None:
        icon = icons.icon("play", "#1a7f37")

        self.assertFalse(icon.isNull())
        self.assertFalse(icon.pixmap(icons.ICON_SIZE).isNull())

    def test_icon_can_have_disabled_variant(self) -> None:
        icon = icons.icon(
            "undo", "#000000", disabled_color="#cccccc"
        )
        normal = icon.pixmap(icons.ICON_SIZE, QIcon.Mode.Normal).toImage()
        disabled = icon.pixmap(
            icons.ICON_SIZE, QIcon.Mode.Disabled
        ).toImage()

        self.assertNotEqual(normal, disabled)

    def test_unknown_icon_raises(self) -> None:
        with self.assertRaises(icons.IconError):
            icons.pixmap("missing", "#000000")
        with self.assertRaises(icons.IconError):
            icons.icon("missing", "#000000")

    def test_cache_returns_same_pixmap(self) -> None:
        first = icons.pixmap("lock", "#57606a")
        second = icons.pixmap("lock", "#57606a")
        other = icons.pixmap("lock", "#cf222e")

        self.assertIs(first, second)
        self.assertIsNot(first, other)

    def test_clear_cache_forces_new_render(self) -> None:
        first = icons.pixmap("eye", "#57606a")
        icons.clear_cache()
        second = icons.pixmap("eye", "#57606a")

        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
