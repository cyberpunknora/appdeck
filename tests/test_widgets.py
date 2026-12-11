from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

from ui import icons  # noqa: E402
from ui.widgets import (  # noqa: E402
    PLAQUE_HEIGHT,
    ROUND_BUTTON_SIZE,
    IconPlaque,
    round_icon_button,
)


class WidgetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_round_button_is_icon_only(self) -> None:
        button = round_icon_button(icons.icon("refresh", "#000000"), "Обновить")

        self.assertIsInstance(button, QToolButton)
        self.assertEqual(button.objectName(), "roundIconButton")
        self.assertEqual(button.text(), "")
        self.assertEqual(
            (button.width(), button.height()),
            (ROUND_BUTTON_SIZE, ROUND_BUTTON_SIZE),
        )
        self.assertFalse(button.icon().isNull())
        self.assertEqual(button.toolTip(), "Обновить")

    def test_plaque_groups_buttons_in_one_row(self) -> None:
        first = round_icon_button(icons.icon("undo", "#000000"), "Отменить")
        second = round_icon_button(icons.icon("redo", "#000000"), "Повторить")
        plaque = IconPlaque([first, second])

        self.assertEqual(plaque.objectName(), "iconPlaque")
        self.assertEqual(plaque.height(), PLAQUE_HEIGHT)
        self.assertEqual(first.parent(), plaque)
        self.assertEqual(second.parent(), plaque)
        self.assertEqual(plaque.buttons, [first, second])
        self.assertGreater(plaque.width(), ROUND_BUTTON_SIZE * 2)


if __name__ == "__main__":
    unittest.main()
