"""Локализация AppDeck: каталоги ru/en/zh, override-файл и плейсхолдеры.

Каталоги лежат в ``locales/ru.tsv``, ``locales/en.tsv`` и ``locales/zh.tsv`` (UTF-8, колонки
``key`` и ``text``). Пользовательский override читается из
``%APPDATA%\\AppDeck\\strings_override.tsv`` поверх активного языка.
Язык по умолчанию — системный (``system``) с запасным английским.
Смена языка применяется при следующем запуске окна/приложения.
"""

from __future__ import annotations

import locale
import logging
import os
import re
from pathlib import Path
from typing import Any

from version import APP_DATA_DIR

LOG = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
LOCALES_DIR = BASE_DIR / "locales"
SUPPORTED_LANGUAGES: tuple[str, ...] = ("ru", "en", "zh")
DEFAULT_LANGUAGE = "system"
FALLBACK_LANGUAGE = "en"
CATALOG_FALLBACK_LANGUAGE = "ru"
OVERRIDE_FILENAME = "strings_override.tsv"
OVERRIDE_PATH: Path | None = None

_PLACEHOLDER_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")

_catalogs: dict[str, dict[str, str]] = {}
_active_language = FALLBACK_LANGUAGE
_active_catalog: dict[str, str] = {}
_override: dict[str, str] = {}
_loaded = False


def default_override_path() -> Path:
    """Путь пользовательского override-файла рядом с данными приложения."""

    appdata = os.environ.get("APPDATA") or str(Path.home())
    return Path(appdata) / APP_DATA_DIR / OVERRIDE_FILENAME


def _unescape(text: str) -> str:
    return text.replace("\\n", "\n")


def _parse_tsv(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    try:
        raw = path.read_bytes().decode("utf-8-sig")
    except OSError as error:
        LOG.warning("Не удалось прочитать каталог строк %s: %s", path, error)
        return result
    lines = raw.splitlines()
    if not lines:
        return result
    header = lines[0].split("\t")
    # Поддерживаем как 2-колоночный каталог (key/text), так и 5-колоночный
    # формат docs/strings.tsv — ключ всегда первый, текст последний непустой.
    has_header = bool(header) and header[0] == "key"
    start = 1 if has_header else 0
    for number, line in enumerate(lines[start:], start + 1):
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        key = parts[0].strip()
        if not key:
            continue
        if len(parts) >= 5:
            # 5-колоночный docs/strings.tsv: «ваш вариант» приоритетнее.
            variant = parts[4].strip()
            text = variant if variant else parts[3]
        else:
            text = parts[1]
        if not text:
            continue
        result[key] = _unescape(text)
    return result


def _load_base_catalog(language: str, locales_dir: Path | None = None) -> dict[str, str]:
    directory = LOCALES_DIR if locales_dir is None else Path(locales_dir)
    path = directory / f"{language}.tsv"
    return _parse_tsv(path)


def _placeholders(text: str) -> set[str]:
    return set(_PLACEHOLDER_RE.findall(text))


def load_override(
    path: Path | None = None,
    base: dict[str, str] | None = None,
) -> dict[str, str]:
    """Прочитать override и оставить только валидные строки.

    Ключ должен существовать в базовом каталоге, а набор плейсхолдеров —
    совпадать с базовым (иначе строка игнорируется с предупреждением).
    """

    target = (
        (OVERRIDE_PATH if OVERRIDE_PATH is not None else default_override_path())
        if path is None
        else Path(path)
    )
    if not target.exists():
        return {}
    base_catalog = _catalog_for(_active_language) if base is None else base
    raw = _parse_tsv(target)
    result: dict[str, str] = {}
    for key, text in raw.items():
        base_text = base_catalog.get(key)
        if base_text is None:
            LOG.warning("Override: неизвестный ключ %s", key)
            continue
        if _placeholders(text) != _placeholders(base_text):
            LOG.warning(
                "Override: не совпадают плейсхолдеры для ключа %s", key
            )
            continue
        result[key] = text
    return result


def _catalog_for(language: str) -> dict[str, str]:
    if language not in _catalogs:
        _catalogs[language] = _load_base_catalog(language)
    return _catalogs[language]


def resolve_language(value: Any) -> str:
    """Определить язык: ``ru``/``en`` или ``system`` с fallback ``en``."""

    if isinstance(value, str):
        candidate = value.strip().lower()
        if candidate in SUPPORTED_LANGUAGES:
            return candidate
        if candidate == "system":
            return _system_language()
    return FALLBACK_LANGUAGE


def _system_language() -> str:
    candidates: list[str] = []
    try:
        language, _encoding = locale.getlocale()
    except (ValueError, TypeError):
        language = None
    if language:
        candidates.append(language)
    for variable in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(variable)
        if value:
            candidates.append(value)
    try:
        import ctypes

        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        primary = int(lang_id) & 0x3FF
        if primary == 0x19:
            candidates.insert(0, "ru")
        elif primary == 0x04:
            candidates.insert(0, "zh")
        else:
            candidates.insert(0, "en")
    except Exception:
        pass
    for candidate in candidates:
        prefix = candidate.replace("-", "_").split("_", 1)[0].lower()
        if prefix in SUPPORTED_LANGUAGES:
            return prefix
    return FALLBACK_LANGUAGE


def set_language(language: Any) -> str:
    """Включить язык и перечитать каталог с override."""

    global _active_language, _active_catalog, _override, _loaded
    resolved = resolve_language(language)
    _active_language = resolved
    _active_catalog = _catalog_for(resolved)
    _override = load_override(OVERRIDE_PATH, _active_catalog)
    _loaded = True
    return resolved


def configure(language: Any = DEFAULT_LANGUAGE, override_path: Path | None = None) -> str:
    """Настройка для запуска/тестов: язык и путь override-файла."""

    global OVERRIDE_PATH
    OVERRIDE_PATH = None if override_path is None else Path(override_path)
    return set_language(language)


def active_language() -> str:
    if not _loaded:
        set_language(DEFAULT_LANGUAGE)
    return _active_language


def available_languages() -> tuple[str, ...]:
    return SUPPORTED_LANGUAGES


def catalog(language: str | None = None) -> dict[str, str]:
    return dict(_catalog_for(language or active_language()))


def override_entries() -> dict[str, str]:
    if not _loaded:
        set_language(DEFAULT_LANGUAGE)
    return dict(_override)


def reload() -> None:
    """Сбросить кэш каталогов (для тестов/перезагрузки)."""

    global _catalogs, _loaded, _active_catalog, _override
    _catalogs = {}
    _loaded = False
    _active_catalog = {}
    _override = {}
    set_language(_active_language)


def tr(message_key: str, **kwargs: Any) -> str:
    """Строка по ключу для активного языка.

    Если перевода нет — берётся русский каталог, затем сам ключ.
    Неизвестные плейсхолдеры не роняют интерфейс: возвращается шаблон.
    """

    if not _loaded:
        set_language(DEFAULT_LANGUAGE)
    text = _override.get(message_key)
    if text is None:
        text = _active_catalog.get(message_key)
    if text is None:
        text = _catalog_for(CATALOG_FALLBACK_LANGUAGE).get(message_key)
    if text is None:
        text = message_key
    if not kwargs:
        return text
    try:
        return text.format(**kwargs)
    except (KeyError, ValueError, IndexError):
        return text


def trn(base_key: str, count: int, **kwargs: Any) -> str:
    """Плюральная форма: ``base_key.one/.few/.many``."""

    if active_language() == "en":
        if count == 1:
            suffix = "one"
        else:
            suffix = "few"
    elif active_language() == "zh":
        suffix = "many"
    else:
        if count % 10 == 1 and count % 100 != 11:
            suffix = "one"
        elif 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
            suffix = "few"
        else:
            suffix = "many"
    key = f"{base_key}.{suffix}"
    if not _loaded:
        set_language(DEFAULT_LANGUAGE)
    fallback_catalog = _catalog_for(CATALOG_FALLBACK_LANGUAGE)
    if key not in _override and key not in _active_catalog and key not in fallback_catalog:
        key = f"{base_key}.many"
        if key not in _override and key not in _active_catalog and key not in fallback_catalog:
            return tr(base_key, count=count, **kwargs)
    kwargs.pop("count", None)
    return tr(key, count=count, **kwargs)


def validate_placeholders(text: str, template: str) -> bool:
    """Совпадают ли именованные плейсхолдеры строки и шаблона."""

    if text.count("{") != text.count("}"):
        return False
    return _placeholders(text) == _placeholders(template)
