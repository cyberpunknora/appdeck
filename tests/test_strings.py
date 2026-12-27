from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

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


if __name__ == "__main__":
    unittest.main()
