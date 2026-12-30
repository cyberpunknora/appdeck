from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import i18n  # noqa: E402

STRINGS_PATH = ROOT / "docs" / "strings.tsv"
HEADER = (
    "key",
    "экран/контекст",
    "тип",
    "текущий текст",
    "ваш вариант",
)
KEY_RE = re.compile(r"^[a-z][a-z0-9_.]*$")
PLACEHOLDER_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class StringsCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = STRINGS_PATH.read_bytes()
        cls.text = cls.raw.decode("utf-8-sig")
        lines = cls.text.splitlines()
        cls.header = lines[0].split("\t")
        cls.rows = [line.split("\t") for line in lines[1:]]

    def test_file_is_utf8_with_bom(self) -> None:
        self.assertTrue(self.raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(tuple(self.header), HEADER)

    def test_every_row_has_five_columns(self) -> None:
        for row in self.rows:
            self.assertEqual(len(row), 5, row[:1])
            self.assertTrue(row[0], row)
            self.assertTrue(row[1], row[:1])
            self.assertTrue(row[2], row[:1])
            self.assertTrue(row[3], row[:1])

    def test_keys_are_unique_and_normalized(self) -> None:
        keys = [row[0] for row in self.rows]
        self.assertEqual(len(keys), len(set(keys)))
        for key in keys:
            self.assertRegex(key, KEY_RE)
            self.assertNotIn("..", key)
            self.assertNotIn("__", key)

    def test_placeholders_are_named_and_balanced(self) -> None:
        for row in self.rows:
            text = row[3]
            self.assertEqual(text.count("{"), text.count("}"), row[0])
            for name in re.findall(r"\{([^}]*)\}", text):
                self.assertRegex(name, PLACEHOLDER_RE, row[0])

    def test_row_for_variant_is_empty_or_single_line(self) -> None:
        for row in self.rows:
            self.assertNotIn("\r", row[4], row[0])
            self.assertNotIn("\n", row[4], row[0])


class LocalesCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        source_text = STRINGS_PATH.read_bytes().decode("utf-8-sig")
        source_lines = source_text.splitlines()
        cls.source_rows = {}
        for line in source_lines[1:]:
            columns = line.split("\t")
            cls.source_rows[columns[0]] = columns[4].strip() or columns[3]
        cls.ru = i18n._load_base_catalog("ru", ROOT / "locales")
        cls.en = i18n._load_base_catalog("en", ROOT / "locales")
        cls.zh = i18n._load_base_catalog("zh", ROOT / "locales")

    def test_catalogs_have_same_keys_as_source(self) -> None:
        self.assertEqual(set(self.ru), set(self.source_rows))
        self.assertEqual(set(self.en), set(self.source_rows))
        self.assertEqual(set(self.zh), set(self.source_rows))

    def test_russian_catalog_prefers_user_variant(self) -> None:
        for key, text in self.source_rows.items():
            self.assertEqual(self.ru[key], text.replace("\\n", "\n"), key)

    def test_english_placeholders_match_russian(self) -> None:
        for key, ru_text in self.ru.items():
            en_text = self.en[key]
            self.assertEqual(
                i18n._placeholders(en_text),
                i18n._placeholders(ru_text),
                key,
            )

    def test_english_and_chinese_placeholders_match_russian(self) -> None:
        for language_name, catalog in (("en", self.en), ("zh", self.zh)):
            for key, ru_text in self.ru.items():
                text = catalog[key]
                self.assertEqual(
                    i18n._placeholders(text),
                    i18n._placeholders(ru_text),
                    f"{language_name}:{key}",
                )

    def test_no_empty_translations(self) -> None:
        for language_name, catalog in (("en", self.en), ("zh", self.zh)):
            for key, text in catalog.items():
                self.assertTrue(text.strip(), f"{language_name}:{key}")


class I18nRuntimeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._old_language = i18n._active_language
        self._old_override = i18n.OVERRIDE_PATH
        i18n.configure("ru", override_path=Path(tempfile.gettempdir()) / "no-override.tsv")

    def tearDown(self) -> None:
        i18n.OVERRIDE_PATH = self._old_override
        i18n.reload()
        i18n.set_language(self._old_language)

    def test_default_is_russian_and_switch_to_english(self) -> None:
        self.assertEqual(i18n.active_language(), "ru")
        self.assertEqual(i18n.tr("common.save"), "Сохранить")
        i18n.set_language("en")
        self.assertEqual(i18n.active_language(), "en")
        self.assertEqual(i18n.tr("common.save"), "Save")

    def test_unknown_key_returns_key(self) -> None:
        self.assertEqual(i18n.tr("no.such.key"), "no.such.key")

    def test_missing_english_key_falls_back_to_russian(self) -> None:
        i18n.set_language("en")
        with patch.dict(i18n._catalogs["en"], {}, clear=False):
            i18n._active_catalog.pop("common.save", None)
            self.assertEqual(i18n.tr("common.save"), "Сохранить")

    def test_formatting_and_missing_placeholder(self) -> None:
        self.assertEqual(
            i18n.tr("common.clear_selection.tooltip", count=3),
            "Снять выбор (3)",
        )
        self.assertEqual(
            i18n.tr("common.clear_selection.tooltip"),
            "Снять выбор ({count})",
        )

    def test_plural_russian_and_english(self) -> None:
        self.assertEqual(
            i18n.trn("app.start.tooltip", 1),
            "Запустить: 1 приложение",
        )
        self.assertEqual(
            i18n.trn("app.start.tooltip", 2),
            "Запустить: 2 приложения",
        )
        self.assertEqual(
            i18n.trn("app.start.tooltip", 5),
            "Запустить: 5 приложений",
        )
        i18n.set_language("en")
        self.assertEqual(i18n.trn("app.start.tooltip", 1), "Launch: 1 application")
        self.assertEqual(i18n.trn("app.start.tooltip", 2), "Launch: 2 applications")

    def test_resolve_language(self) -> None:
        self.assertEqual(i18n.DEFAULT_LANGUAGE, "system")
        self.assertEqual(i18n.resolve_language("ru"), "ru")
        self.assertEqual(i18n.resolve_language("en"), "en")
        self.assertEqual(i18n.resolve_language("zh"), "zh")
        self.assertEqual(i18n.resolve_language("de"), "en")
        with patch.object(i18n, "_system_language", return_value="en"):
            self.assertEqual(i18n.resolve_language("system"), "en")
        with patch.object(i18n, "_system_language", return_value="ru"):
            self.assertEqual(i18n.resolve_language("system"), "ru")
        with patch.object(i18n, "_system_language", return_value="zh"):
            self.assertEqual(i18n.resolve_language("system"), "zh")

    def test_chinese_catalog_and_plurals(self) -> None:
        import gui_qt

        self.assertEqual(i18n.available_languages(), ("ru", "en", "zh"))
        result = i18n.set_language("zh")
        self.assertEqual(result, "zh")
        self.assertEqual(i18n.tr("common.save"), "保存")
        self.assertEqual(
            i18n.trn("app.start.tooltip", 3), "启动：3 个应用程序"
        )
        old_language = i18n._active_language
        try:
            gui_qt.refresh_texts()
            self.assertEqual(gui_qt.FIRST_RUN_LANGUAGE_OPTIONS[-1][0], "zh")
        finally:
            i18n.set_language(old_language)
            gui_qt.refresh_texts()

    def test_override_applies_and_validates_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "strings_override.tsv"
            path.write_text(
                "key\ttext\n"
                "common.save\tПрименить\n"
                "common.clear_selection.tooltip\tСнять все ({wrong})\n"
                "no.such.key\tТекст\n",
                encoding="utf-8",
            )
            i18n.configure("ru", override_path=path)
            self.assertEqual(i18n.tr("common.save"), "Применить")
            self.assertEqual(
                i18n.tr("common.clear_selection.tooltip", count=2),
                "Снять выбор (2)",
            )
            self.assertEqual(i18n.tr("no.such.key"), "no.such.key")

    def test_override_supports_five_column_format(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "strings_override.tsv"
            path.write_text(
                "\ufeffkey\tcontext\ttype\tcurrent\tvariant\n"
                "common.save\tctx\tbutton\tSave\tСохранить как\n",
                encoding="utf-8",
            )
            i18n.configure("en", override_path=path)
            self.assertEqual(i18n.tr("common.save"), "Сохранить как")

    def test_missing_override_file_is_ignored(self) -> None:
        i18n.configure(
            "ru",
            override_path=Path(tempfile.gettempdir()) / "missing-override.tsv",
        )
        self.assertEqual(i18n.override_entries(), {})
        self.assertEqual(i18n.tr("common.save"), "Сохранить")

    def test_validate_placeholders(self) -> None:
        self.assertTrue(
            i18n.validate_placeholders("Снять выбор ({count})", "Clear ({count})")
        )
        self.assertFalse(i18n.validate_placeholders("Снять всё", "Clear ({count})"))
        self.assertFalse(
            i18n.validate_placeholders("({count", "Clear ({count})")
        )


if __name__ == "__main__":
    unittest.main()
