from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import patch  # noqa: E402

from PySide6.QtGui import QColor, QIcon, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import app_icons, icons  # noqa: E402

EXPECTED = {
    "star",
    "star-filled",
    "pencil",
    "pencil-filled",
    "lock",
    "lock-filled",
    "eye",
    "eye-off",
    "eye-off-filled",
    "shield",
    "shield-filled",
    "play",
    "stop",
    "trash",
    "chevron",
    "check",
    "refresh",
    "settings",
    "search",
    "help",
    "bug",
    "arrow-left",
    "arrow-right",
    "shortcut",
    "app",
}


def _solid_icon(color: str = "#0969da", size: int = 32) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


class _FakeProvider:
    def __init__(self, icon: QIcon | None = None) -> None:
        self.icon_value = icon if icon is not None else _solid_icon()
        self.calls: list[str] = []

    def icon(self, info: object) -> QIcon:
        self.calls.append(info.filePath())  # type: ignore[attr-defined]
        return self.icon_value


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

    def test_filled_status_icons_keep_contour_and_tint(self) -> None:
        for name in (
            "star-filled",
            "eye-off-filled",
            "lock-filled",
            "shield-filled",
            "pencil-filled",
        ):
            text = (icons.ICONS_DIR / f"{name}.svg").read_text(
                encoding="utf-8"
            )
            self.assertIn("fill-opacity", text, name)
            self.assertIn("stroke", text, name)
            self.assertIn("fill=\"currentColor\"", text, name)
            pixmap = icons.pixmap(name, "#ff0000")
            self.assertFalse(pixmap.isNull(), name)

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

    def test_app_icon_fallback_for_shell_and_missing_targets(self) -> None:
        provider = _FakeProvider()
        cache = app_icons.AppIconCache(provider)

        for target in (
            "",
            r"shell:AppsFolder\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
            r"C:\no-such-folder\demo.exe",
        ):
            with self.subTest(target=target):
                pixmap = cache.pixmap(target)
                self.assertFalse(pixmap.isNull())
                self.assertAlmostEqual(
                    pixmap.width() / pixmap.devicePixelRatio(),
                    app_icons.APP_ICON_SIZE,
                )

        self.assertEqual(provider.calls, [])
        self.assertEqual(len(cache), 3)

    def test_app_icon_uses_provider_for_existing_file_and_caches(self) -> None:
        provider = _FakeProvider()
        cache = app_icons.AppIconCache(provider)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "tool.exe"
            target.write_bytes(b"")

            first = cache.pixmap(str(target))
            second = cache.pixmap(str(target))

            self.assertFalse(first.isNull())
            self.assertIs(first, second)
            self.assertEqual([Path(path) for path in provider.calls], [target])
            self.assertEqual(len(cache), 1)
            center = first.toImage().pixelColor(
                first.width() // 2, first.height() // 2
            )
            self.assertEqual(center.name(), "#0969da")

    def test_app_icon_falls_back_when_provider_has_no_icon(self) -> None:
        provider = _FakeProvider(QIcon())
        cache = app_icons.AppIconCache(provider)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "tool.exe"
            target.write_bytes(b"")

            pixmap = cache.pixmap(str(target))

            self.assertFalse(pixmap.isNull())
            self.assertEqual([Path(path) for path in provider.calls], [target])

    def test_app_icon_cache_evicts_least_recently_used(self) -> None:
        provider = _FakeProvider()
        cache = app_icons.AppIconCache(provider, max_entries=2)
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for name in ("a.exe", "b.exe", "c.exe"):
                path = Path(folder) / name
                path.write_bytes(b"")
                paths.append(path)

            cache.pixmap(str(paths[0]))
            cache.pixmap(str(paths[1]))
            cache.pixmap(str(paths[0]))
            cache.pixmap(str(paths[2]))

            self.assertEqual(len(cache), 2)
            self.assertEqual(
                [Path(path) for path in provider.calls], paths
            )

            cache.pixmap(str(paths[0]))
            self.assertEqual(len(provider.calls), 3)
            cache.pixmap(str(paths[1]))
            self.assertEqual(len(provider.calls), 4)

    def test_app_icon_respects_device_pixel_ratio(self) -> None:
        cache = app_icons.AppIconCache()
        with patch.object(icons, "device_pixel_ratio", return_value=1.5):
            pixmap = cache.pixmap(r"C:\no-such-folder\demo.exe")
            names = (pixmap.width(), pixmap.height())
            ratio = pixmap.devicePixelRatio()
        expected = round(app_icons.APP_ICON_SIZE * 1.5)
        self.assertEqual(names, (expected, expected))
        self.assertEqual(ratio, 1.5)

    def test_lookup_does_not_load_or_check_file(self) -> None:
        provider = _FakeProvider()
        cache = app_icons.AppIconCache(provider)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "tool.exe"
            target.write_bytes(b"")

            self.assertIsNone(cache.lookup(str(target)))
            self.assertEqual(provider.calls, [])

            fallback = cache.fallback_pixmap()
            self.assertFalse(fallback.isNull())
            self.assertEqual(len(cache), 0)

            first = cache.pixmap(str(target))
            self.assertIs(cache.lookup(str(target)), first)
            self.assertEqual([Path(path) for path in provider.calls], [target])

    def test_file_check_result_is_cached_including_negative(self) -> None:
        provider = _FakeProvider()
        cache = app_icons.AppIconCache(provider)
        with patch.object(Path, "is_file", return_value=True) as check:
            self.assertTrue(cache.is_file_target(r"C:\Tools\a.exe"))
            self.assertTrue(cache.is_file_target(r"C:\Tools\a.exe"))
        self.assertEqual(check.call_count, 1)

        with patch.object(Path, "is_file", return_value=False) as check:
            self.assertFalse(cache.is_file_target(r"C:\Tools\missing.exe"))
            self.assertFalse(cache.is_file_target(r"C:\Tools\missing.exe"))
            pixmap = cache.pixmap(r"C:\Tools\missing.exe")
        self.assertEqual(check.call_count, 1)
        self.assertFalse(pixmap.isNull())

    def test_app_icon_cache_has_reserve_for_tables_and_dialogs(self) -> None:
        self.assertGreaterEqual(app_icons.APP_ICON_CACHE_SIZE, 512)
        self.assertLessEqual(app_icons.APP_ICON_CACHE_SIZE, 1024)

    def test_app_icon_disk_cache_reuses_png_without_provider(self) -> None:
        provider = _FakeProvider()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "tool.exe"
            target.write_bytes(b"")
            cache_dir = Path(folder) / "icons_cache"
            first_cache = app_icons.AppIconCache(
                provider, cache_dir=cache_dir
            )
            first = first_cache.pixmap(str(target))
            self.assertFalse(first.isNull())
            self.assertEqual(len(provider.calls), 1)
            self.assertEqual(len(list(cache_dir.glob("*.png"))), 1)

            provider.calls.clear()
            second_cache = app_icons.AppIconCache(
                provider, cache_dir=cache_dir
            )
            second = second_cache.pixmap(str(target))
            self.assertFalse(second.isNull())
            self.assertEqual(provider.calls, [])
            center = second.toImage().pixelColor(
                second.width() // 2, second.height() // 2
            )
            self.assertEqual(center.name(), "#0969da")

            # Изменение файла меняет ключ кэша: берётся новая иконка.
            target.write_bytes(b"changed")
            os.utime(target, ns=(1, 1))
            third_cache = app_icons.AppIconCache(
                provider, cache_dir=cache_dir
            )
            third_cache.pixmap(str(target))
            self.assertEqual(len(provider.calls), 1)

    def test_app_icon_honors_custom_size(self) -> None:
        cache = app_icons.AppIconCache()

        pixmap = cache.pixmap("shell:AppsFolder\\Example!App", size=24)

        self.assertAlmostEqual(
            pixmap.width() / pixmap.devicePixelRatio(), 24
        )
        self.assertAlmostEqual(
            pixmap.deviceIndependentSize().width(), 24
        )


if __name__ == "__main__":
    unittest.main()
