"""Собрать locales/ru.tsv из docs/strings.tsv.

Колонка «ваш вариант» приоритетнее «текущий текст». Английский каталог
locales/en.tsv ведётся отдельно; скрипт его не перезаписывает.
"""

from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STRINGS_PATH = ROOT / "docs" / "strings.tsv"
LOCALES_DIR = ROOT / "locales"


def read_source(path: Path = STRINGS_PATH) -> list[tuple[str, str]]:
    raw = path.read_bytes().decode("utf-8-sig")
    lines = raw.splitlines()
    if not lines:
        return []
    header = lines[0].split("\t")
    if header[0] != "key" or len(header) < 5:
        raise ValueError("Ожидался 5-колоночный docs/strings.tsv")
    rows: list[tuple[str, str]] = []
    for line in lines[1:]:
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        key = parts[0]
        variant = parts[4].strip()
        text = variant if variant else parts[3]
        rows.append((key, text))
    return rows


def write_catalog(path: Path, rows: list[tuple[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["key\ttext"]
    lines.extend(f"{key}\t{text}" for key, text in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=STRINGS_PATH)
    parser.add_argument("--out", type=Path, default=LOCALES_DIR / "ru.tsv")
    args = parser.parse_args()
    rows = read_source(args.source)
    write_catalog(args.out, rows)
    print(f"{args.out}: {len(rows)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
