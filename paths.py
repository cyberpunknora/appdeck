"""Пути пользовательских данных AppDeck и перенос старых файлов.

Данные приложения хранятся в ``%APPDATA%\\AppDeck``. При первом запуске
после перехода на новую папку файлы из папки программы (или прежней
``%APPDATA%\\apps-opener``) копируются по одному разу; существующие файлы
в новой папке никогда не перезаписываются.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from version import APP_DATA_DIR

BASE_DIR = Path(__file__).resolve().parent

DATA_FILES: tuple[str, ...] = (
    "settings.json",
    "apps.json",
    "apps_cache.json",
    "strings_override.tsv",
)


def _appdata_root() -> Path:
    root = os.environ.get("APPDATA")
    if root:
        return Path(root)
    return Path.home() / "AppData" / "Roaming"


def executable_dir() -> Path:
    """Папка exe для собранной версии или папка исходников."""

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return BASE_DIR


DATA_DIR = _appdata_root() / APP_DATA_DIR


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def legacy_dirs() -> tuple[Path, ...]:
    """Где могли лежать данные до перехода на ``%APPDATA%\\AppDeck``."""

    root = _appdata_root()
    dirs: list[Path] = [executable_dir()]
    # В собранной версии __file__ может указывать на исходную папку сборки:
    # не переносим из неё случайные settings.json/apps.json разработчика.
    if not getattr(sys, "frozen", False) and BASE_DIR not in dirs:
        dirs.append(BASE_DIR)
    dirs.extend((root / "apps-opener", root / "App Opener"))
    return tuple(dirs)


def migrate_legacy_data() -> list[Path]:
    """Скопировать отсутствующие пользовательские файлы из старых мест."""

    ensure_data_dir()
    copied: list[Path] = []
    seen_sources: set[Path] = set()
    for filename in DATA_FILES:
        destination = DATA_DIR / filename
        if destination.exists():
            continue
        for legacy in legacy_dirs():
            source = legacy / filename
            try:
                if not source.is_file():
                    continue
                resolved = source.resolve()
            except OSError:
                continue
            if resolved == destination.resolve() or resolved in seen_sources:
                continue
            if resolved.parent == DATA_DIR:
                continue
            seen_sources.add(resolved)
            if _copy_file(source, destination):
                copied.append(destination)
                break
    return copied


def _copy_file(source: Path, destination: Path) -> bool:
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        return True
    except OSError:
        return False
