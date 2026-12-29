"""Шаг 18e: раскладка Qt при масштабе 100/125/150 % (offscreen)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCALES = ("1.0", "1.25", "1.5")


def _run_worker(scale: str) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_SCALE_FACTOR"] = scale
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    import tempfile

    from PySide6.QtWidgets import QApplication

    from app_control import AppInfo, ProcessSnapshot
    from controller import AppController
    from gui_qt import App
    from ui.widgets import ElidedLabel

    application = QApplication.instance() or QApplication([])
    items = [
        AppInfo(
            id=f"dpi-{index:02d}",
            name=f"Приложение {index:02d}",
            target=rf"C:\Tools\Dpi{index:02d}\dpi{index:02d}.exe",
        )
        for index in range(40)
    ]
    with tempfile.TemporaryDirectory() as folder:
        folder_path = Path(folder)
        controller = AppController(
            settings_path=folder_path / "settings.json",
            apps_path=folder_path / "apps.json",
            discover=lambda _force: list(items),
            snapshot=lambda: ProcessSnapshot(names=set()),
            spawn=lambda worker: worker(),
            deferred_saves=True,
        )
        window = App(controller)  # type: ignore[arg-type]
        window.resize(1280, 720)
        window.show()
        application.processEvents()
        window._poll_events()
        application.processEvents()

        pixmap = window.grab()
        bottom = window.bottom_bar
        widgets = (
            window.refresh_button,
            window.summary_widget,
            window.details_toggle_button,
        )
        inside = all(
            widget.mapTo(bottom, widget.rect().topLeft()).x() >= 0
            and widget.mapTo(bottom, widget.rect().topRight()).x()
            <= bottom.width()
            for widget in widgets
        )
        result = {
            "logical": [window.width(), window.height()],
            "dpr": window.devicePixelRatioF(),
            "pixmap": [pixmap.width(), pixmap.height()],
            "minimum": [window.minimumWidth(), window.minimumHeight()],
            "elided": isinstance(window.updated_label, ElidedLabel),
            "updated_text": window.updated_label.text(),
            "bottom_inside": inside,
        }

        window.resize(760, 560)
        application.processEvents()
        result["min_logical"] = [window.width(), window.height()]
        result["min_bottom_width"] = bottom.width()
        result["min_inside"] = all(
            widget.mapTo(bottom, widget.rect().topLeft()).x() >= 0
            and widget.mapTo(bottom, widget.rect().topRight()).x()
            <= bottom.width()
            for widget in widgets
        )
        result["min_updated_width"] = window.updated_label.width()
        result["min_updated_text"] = window.updated_label.text()

        window.close()
        controller.flush_settings()
        controller.stop_settings_writer()
        window.deleteLater()
        application.processEvents()

    print("RESULT:" + json.dumps(result))


class DpiScaleTest(unittest.TestCase):
    def test_layout_and_grab_at_100_125_150_percent(self) -> None:
        for scale in SCALES:
            with self.subTest(scale=scale):
                environment = os.environ.copy()
                environment["QT_QPA_PLATFORM"] = "offscreen"
                completed = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), scale],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env=environment,
                    timeout=60,
                    check=False,
                )
                self.assertEqual(
                    completed.returncode,
                    0,
                    msg=f"{completed.stdout}\n{completed.stderr}",
                )
                line = next(
                    (
                        item
                        for item in completed.stdout.splitlines()
                        if item.startswith("RESULT:")
                    ),
                    "",
                )
                self.assertTrue(line, msg=completed.stdout)
                result = json.loads(line.split(":", 1)[1])
                value = float(scale)
                self.assertEqual(result["logical"], [1280, 720])
                self.assertEqual(result["minimum"], [760, 560])
                self.assertEqual(result["min_logical"], [760, 560])
                self.assertAlmostEqual(result["dpr"], value, places=2)
                self.assertEqual(
                    result["pixmap"],
                    [round(1280 * value), round(720 * value)],
                )
                self.assertTrue(result["elided"])
                self.assertTrue(result["updated_text"])
                self.assertEqual(result["min_updated_text"], result["updated_text"])
                self.assertTrue(result["bottom_inside"])
                self.assertEqual(result["min_bottom_width"], 760)
                self.assertTrue(result["min_inside"])
                self.assertGreater(result["min_updated_width"], 0)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        _run_worker(sys.argv[1])
    else:
        unittest.main()
