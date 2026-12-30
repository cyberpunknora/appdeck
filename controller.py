"""Состояние и оркестрация App Opener, независимые от интерфейса.

Здесь живёт всё, что решает «что показать и что сделать»: список приложений,
выбор, настройки, пробный прогон и ПУСК. Модуль не импортирует ни Tkinter,
ни Qt, поэтому представление (Tkinter сейчас, Qt позже) можно заменить,
не переписывая логику.

Долгие операции (скан ярлыков, закрытие и запуск процессов) выполняются
в фоновом потоке. Результат приходит представлению через очередь событий:
Tkinter можно трогать только из главного потока.
"""

from __future__ import annotations
from i18n import tr, trn

import logging
import os
import queue
import threading
import unicodedata
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

import discovery
import perf
import storage
from app_control import (
    ALREADY_RUNNING,
    DEFAULT_GRACEFUL_TIMEOUT,
    PROTECTED_PROCESSES,
    AppInfo,
    CloseOutcome,
    OperationResult,
    PlanOverview,
    PlanPreview,
    ProcessSnapshot,
    RunningApplication,
    apply_actions,
    apply_close_actions,
    apply_profile_actions,
    close_app,
    has_listed_ancestor,
    launch_app,
    list_running_applications,
    list_window_applications,
    plan_profile_actions,
    plan_rows,
    plan_stop_rows,
    running_process_snapshot,
    same_app_family,
    same_installation,
    snapshot_query,
)
from discovery import (
    cache_refreshed_at,
    has_cache,
    is_system_protected,
    load_cache,
    load_or_discover,
    make_id,
    normalize_target,
)

LOG = logging.getLogger(__name__)
PROFILE_COLORS = storage.PROFILE_COLORS
PROFILE_CLOSE_MODES = storage.PROFILE_CLOSE_MODES
DEFAULT_PROFILE_CLOSE_MODE = storage.DEFAULT_PROFILE_CLOSE_MODE
# Умолчания оформления — единый источник правды в storage; представление
# (gui_qt) берёт их отсюда, не импортируя storage напрямую.
COLUMN_WIDTH_DEFAULTS = storage.COLUMN_WIDTH_DEFAULTS
DIALOG_SIZE_DEFAULTS = storage.DIALOG_SIZE_DEFAULTS
LAUNCHER_DEFAULTS = storage.LAUNCHER_DEFAULTS
LANGUAGE_KEYS = storage.LANGUAGE_KEYS
SCAN_SOURCE_DEFAULTS = storage.SCAN_SOURCE_DEFAULTS
THEME_KEYS = storage.THEME_KEYS
SMALL_COLUMN_WIDTH_DEFAULTS = storage.SMALL_COLUMN_WIDTH_DEFAULTS
MIN_COLUMN_WIDTH = storage.MIN_COLUMN_WIDTH
MIN_DIALOG_SIDE = storage.MIN_DIALOG_SIDE
MAX_DIALOG_SIDE = storage.MAX_DIALOG_SIDE
MAIN_WINDOW_WIDTH = storage.MAIN_WINDOW_WIDTH
MAIN_WINDOW_HEIGHT = storage.MAIN_WINDOW_HEIGHT
MAIN_WINDOW_MIN_WIDTH = storage.MAIN_WINDOW_MIN_WIDTH
MAIN_WINDOW_MIN_HEIGHT = storage.MAIN_WINDOW_MIN_HEIGHT

DiscoverFunc = Callable[[bool], list[AppInfo]]
ApplyFunc = Callable[..., OperationResult]
SnapshotFunc = Callable[[], ProcessSnapshot]
SpawnFunc = Callable[[Callable[[], None]], None]
ListRunningFunc = Callable[[], list[RunningApplication]]
ListWindowsFunc = Callable[[], list[RunningApplication]]
CacheTimeFunc = Callable[[], datetime | None]
CacheAppsFunc = Callable[[], list[AppInfo] | None]


class ManualAppError(ValueError):
    """Ручную запись нельзя добавить или сохранить; текст — для пользователя."""


@dataclass(frozen=True)
class ControllerEvent:
    """Событие контроллера для представления.

    kind: "apps" | "result" | "error" | "log" | "busy" | "app_action" |
    "snapshot" | "profiles".
    """

    kind: str
    payload: Any = None


@dataclass(frozen=True)
class Profile:
    """Именованный сценарий: что запустить и что закрыть при активации.

    ``app_ids`` — приложения, которые запускаются (их профиль не закрывает);
    ``close_mode`` — режим закрытия: ``none`` (ничего), ``selected``
    (перечисленные в ``close_app_ids``), ``all_others`` (все запущенные
    управляемые, кроме ``app_ids``), ``all_except`` (все запущенные
    управляемые, кроме ``app_ids`` и исключений ``close_app_ids``).
    ``color`` — цвет точки на капсуле; ``order`` — позиция в списке.
    """

    id: str
    name: str
    app_ids: tuple[str, ...] = ()
    close_mode: str = DEFAULT_PROFILE_CLOSE_MODE
    order: int = 0
    close_app_ids: tuple[str, ...] = ()
    color: str = ""


def _profile_from_dict(raw: dict[str, Any]) -> Profile:
    """Profile из словаря settings (с миграцией старого ``close_unselected``)."""

    raw_mode = raw.get("close_mode")
    if raw_mode in PROFILE_CLOSE_MODES:
        close_mode = raw_mode
    else:
        legacy = raw.get("close_unselected", True)
        close_mode = (
            "selected" if legacy is False else DEFAULT_PROFILE_CLOSE_MODE
        )
    close_app_ids = tuple(
        str(item) for item in raw.get("close_app_ids", [])
    )
    if close_mode in ("none", "all_others"):
        close_app_ids = ()
    return Profile(
        id=str(raw.get("id", "")),
        name=str(raw.get("name", "")),
        app_ids=tuple(str(item) for item in raw.get("app_ids", [])),
        close_mode=close_mode,
        order=int(raw.get("order", 0)),
        close_app_ids=close_app_ids,
        color=str(raw.get("color", "")),
    )


def _profile_to_dict(profile: Profile) -> dict[str, Any]:
    """Словарь профиля для settings.json."""

    return {
        "id": profile.id,
        "name": profile.name,
        "app_ids": list(profile.app_ids),
        "close_app_ids": list(profile.close_app_ids),
        "close_mode": profile.close_mode,
        "color": profile.color,
        "order": profile.order,
    }


def _copy_profile_name(base: str, used: set[str]) -> str:
    """Уникальное имя копии профиля: «Имя (копия)», «Имя (копия 2)»…"""

    counter = 1
    while True:
        suffix = (
            tr("controller.profile.copy_suffix")
            if counter == 1
            else tr("controller.profile.copy_suffix_number", counter=counter)
        )
        room = storage.PROFILE_NAME_MAX_LENGTH - len(suffix)
        candidate = base[: max(1, room)].rstrip() + suffix
        if candidate.casefold() not in used:
            return candidate
        counter += 1


@dataclass(frozen=True)
class StatusSnapshot:
    """Снимок статусов и выбора для отмены массового изменения.

    ``states`` хранит полное состояние каждой затронутой записи (включая
    умолчания), ``selected_ids`` — весь набор галочек до операции. Снимок
    неизменяемый: отмена не должна испортиться, если его покажут в плашке.
    """

    app_ids: tuple[str, ...]
    states: dict[str, dict[str, Any]]
    selected_ids: frozenset[str]
    changed: bool = False


def _close_message(app: AppInfo, outcome: CloseOutcome) -> tuple[bool, str]:
    """Текст результата закрытия одного приложения для журнала."""

    if outcome.errors:
        return False, "; ".join(outcome.errors)
    if not outcome.matched:
        return True, tr("controller.log.close_not_running", name=app.name)
    if outcome.awaiting_user:
        return False, tr("controller.log.close_awaiting", name=app.name)
    if outcome.forced_closed and not outcome.graceful_closed:
        return True, tr("controller.log.close_forced", name=app.name)
    return True, tr("controller.log.close_done", name=app.name)


def _spawn_thread(worker: Callable[[], None]) -> None:
    threading.Thread(target=worker, daemon=True).start()


class _SettingsWriter:
    """Фоновый писатель settings.json с коалесценцией запросов.

    Один поток: новые снимки заменяют ещё не записанный — на диске
    оказывается последнее состояние, лишние fsync не выполняются.
    ``flush`` ждёт завершения всех поставленных снимков; синхронная
    запись (для откатов и закрытия) ждёт очередь и пишет под тем же lock.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._cond = threading.Condition()
        self._write_lock = threading.Lock()
        self._pending: dict[str, Any] | None = None
        self._generation = 0
        self._written = 0
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, name="app-opener-settings", daemon=True
        )
        self._thread.start()

    def submit(self, settings: dict[str, Any]) -> None:
        with self._cond:
            if self._closed:
                return
            self._generation += 1
            self._pending = settings
            self._cond.notify()

    def _run(self) -> None:
        while True:
            with self._cond:
                while self._pending is None and not self._closed:
                    self._cond.wait()
                if self._pending is None:
                    self._cond.notify_all()
                    return
                payload = self._pending
                self._pending = None
                generation = self._generation
            try:
                started = perf.now()
                with self._write_lock:
                    storage.save_settings(self.path, payload)
                perf.measure("settings_save_async", started)
            except Exception:
                LOG.exception(tr("controller.log.settings_write_failed"))
            finally:
                with self._cond:
                    self._written = max(self._written, generation)
                    self._cond.notify_all()

    def flush(self) -> None:
        with self._cond:
            target = self._generation
            while self._written < target:
                self._cond.wait()

    def write_now(self, settings: dict[str, Any]) -> bool:
        with self._write_lock:
            return storage.save_settings(self.path, settings)

    def stop(self) -> None:
        self.flush()
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        self._thread.join(timeout=2.0)


@lru_cache(maxsize=8192)
def _sort_text(value: str) -> str:
    """Нормализованный текст для сортировки: без учёта регистра и формы."""

    return (
        unicodedata.normalize("NFC", value or "")
        .casefold()
        .replace("ё", "е")
    )


def app_search_haystack(app: AppInfo) -> str:
    """Одна строка для поиска по имени, исходному имени, пути и процессам."""

    parts = [
        app.name.casefold(),
        (app.original_name or "").casefold(),
        app.target.casefold(),
        *(name.casefold() for name in app.process_names),
    ]
    return "\0".join(parts)


def sort_apps(
    apps: Iterable[AppInfo],
    *,
    key: str = "name",
    descending: bool = True,
    running_ids: Iterable[str] = (),
    selected_ids: Iterable[str] = (),
    name_keys: Mapping[str, str] | None = None,
    target_keys: Mapping[str, str] | None = None,
) -> list[AppInfo]:
    """Отсортировать приложения без изменения исходного списка.

    ``descending=True`` — основной порядок (шеврон вниз): ``name`` и
    ``path`` по алфавиту, ``status`` — по большему количеству активных
    статусов (запущено, избранное, скрытое, защита, админ), ``check`` —
    отмеченные выше. ``descending=False`` меняет порядок на обратный.
    При равных ключах порядок — по имени в том же направлении.
    Неизвестный ключ ведёт себя как ``name``. Сортировка стабильная.
    """

    items = list(apps)
    if not items:
        return []
    if key not in storage.SORT_KEYS:
        key = "name"

    running = frozenset(running_ids)
    selected = frozenset(selected_ids)
    name_reverse = not descending
    names = name_keys or {}
    targets = target_keys or {}

    def name_key(app: AppInfo) -> str:
        value = names.get(app.id)
        return _sort_text(app.name) if value is None else value

    if key == "status":

        def count(app: AppInfo) -> int:
            return sum(
                (
                    app.id in running,
                    app.favorite,
                    app.hidden,
                    app.is_protected,
                    app.run_as_admin,
                )
            )

        ordered = sorted(items, key=name_key, reverse=name_reverse)
        return sorted(ordered, key=count, reverse=descending)

    if key == "check":
        ordered = sorted(items, key=name_key, reverse=name_reverse)
        return sorted(
            ordered,
            key=lambda app: app.id in selected,
            reverse=descending,
        )

    if key == "path":

        def path_key(app: AppInfo) -> tuple[str, str]:
            value = targets.get(app.id)
            return (
                _sort_text(app.target) if value is None else value,
                name_key(app),
            )

        return sorted(
            items,
            key=path_key,
            reverse=name_reverse,
        )

    return sorted(items, key=name_key, reverse=name_reverse)


SEARCH_OPERATORS: tuple[str, ...] = (
    "running",
    "favorite",
    "hidden",
    "system",
)


def parse_search_query(query: str) -> tuple[tuple[str, ...], str]:
    """Разобрать строку поиска на операторы ``is:…`` и обычный текст.

    Известные операторы: ``is:running``, ``is:favorite``, ``is:hidden``,
    ``is:system`` (без учёта регистра). Неизвестный ``is:что-то`` остаётся
    обычным текстом. Текст без операторов ищется одной фразой.
    """

    operators: list[str] = []
    words: list[str] = []
    for token in (query or "").split():
        folded = token.casefold()
        if folded.startswith("is:") and folded[3:] in SEARCH_OPERATORS:
            if folded[3:] not in operators:
                operators.append(folded[3:])
        else:
            words.append(token)
    return tuple(operators), " ".join(words).casefold()


def app_matches_search(
    app: AppInfo,
    text: str,
    operators: Iterable[str],
    running_ids: set[str] | frozenset[str],
    *,
    haystack: str | None = None,
) -> bool:
    """Подходит ли приложение строке поиска и её операторам.

    Текст ищется без учёта регистра в имени, исходном имени, пути и именах
    процессов приложения. Операторы действуют как условия И. Готовая
    строка ``haystack`` позволяет не пересчитывать casefold на каждый поиск.
    """

    for operator in operators:
        if operator == "running":
            if app.id not in running_ids:
                return False
        elif operator == "favorite":
            if not app.favorite:
                return False
        elif operator == "hidden":
            if not app.hidden:
                return False
        elif operator == "system":
            if not app.system:
                return False
    if not text:
        return True
    if haystack is not None:
        return text in haystack
    if text in app.name.casefold():
        return True
    if text in (app.original_name or "").casefold():
        return True
    if text in app.target.casefold():
        return True
    return any(text in name.casefold() for name in app.process_names)


def matches_filter(
    app: AppInfo,
    filter_key: str,
    running_ids: set[str] | frozenset[str],
    *,
    allow_hidden: bool = False,
) -> bool:
    """Подходит ли приложение активному чипу фильтра.

    Скрытые видны только в чипе «Скрытые»; остальные чипы их не показывают.
    «Все» — все нескрытые приложения. Неизвестный ключ ведёт себя как «Все».
    ``allow_hidden=True`` пропускает скрытые через «Все» и остальные чипы:
    так оператор поиска ``is:hidden`` может явно запросить их.
    """

    if filter_key == "hidden":
        return app.hidden
    if app.hidden and not allow_hidden:
        return False
    if filter_key == "running":
        return app.id in running_ids
    if filter_key == "favorite":
        return app.favorite
    if filter_key == "system":
        return app.system
    if filter_key == "protected":
        return app.is_protected
    if filter_key == "admin":
        return app.run_as_admin
    return True


class AppController:
    """Единственное место, где живёт состояние приложения."""

    def __init__(
        self,
        *,
        settings_path: Path = storage.SETTINGS_PATH,
        apps_path: Path = storage.APPS_CONFIG_PATH,
        discover: DiscoverFunc = load_or_discover,
        apply: ApplyFunc = apply_actions,
        apply_close: ApplyFunc = apply_close_actions,
        apply_profile: ApplyFunc = apply_profile_actions,
        snapshot: SnapshotFunc = running_process_snapshot,
        spawn: SpawnFunc = _spawn_thread,
        list_running: ListRunningFunc = list_running_applications,
        list_windows: ListWindowsFunc = list_window_applications,
        cache_time: CacheTimeFunc = cache_refreshed_at,
        load_cached: CacheAppsFunc | None = None,
        deferred_saves: bool = False,
    ) -> None:
        self.settings_path = Path(settings_path)
        self.apps_path = Path(apps_path)
        self.events: queue.Queue[ControllerEvent] = queue.Queue()

        self.settings = storage.normalize_settings(
            storage.load_settings(self.settings_path)
        )
        self.selected_ids: set[str] = self._load_selection()
        self.profiles: list[Profile] = self._load_profiles()
        self._apps_loaded = False
        self._base_apps: list[AppInfo] = []
        self.apps: list[AppInfo] = []
        self._text_index_ref: list[AppInfo] | None = None
        self._search_haystacks: dict[str, str] = {}
        self._sort_names: dict[str, str] = {}
        self._sort_targets: dict[str, str] = {}
        self.busy = False
        self.busy_reason = ""
        # True у загрузки/скана/обновления: таблица прячется под спиннер;
        # у СТАРТ/СТОП/профиля строки остаются видны.
        self.busy_hides_rows = False
        self._app_busy: set[str] = set()
        self._snapshot_in_flight = False
        self.last_refresh_at: datetime | None = cache_time()

        self._discover = discover
        self._apply = apply
        self._apply_close = apply_close
        self._apply_profile = apply_profile
        self._snapshot = snapshot
        self._spawn = spawn
        self._list_running = list_running
        self._list_windows = list_windows
        self._cache_time = cache_time
        if load_cached is not None:
            self._load_cached: CacheAppsFunc | None = load_cached
        elif discover is load_or_discover:
            self._load_cached = load_cache
        else:
            self._load_cached = None
        # Первый запуск: нет ни settings.json, ни кэша автопоиска. Флаг
        # запоминается при создании: после выбора источников настройки уже
        # записаны, а экран выбора показывается один раз.
        standard_cache = (
            load_cached is load_cache
            or (load_cached is None and discover is load_or_discover)
        )
        self._first_run = not self.settings_path.exists() and not (
            standard_cache and has_cache()
        )
        self._settings_writer: _SettingsWriter | None = (
            _SettingsWriter(self.settings_path) if deferred_saves else None
        )
        self._lock = threading.RLock()

    @property
    def is_first_run(self) -> bool:
        """Первый запуск (на момент создания контроллера не было настроек и кэша)."""

        return self._first_run

    def icon_cache_dir(self) -> Path:
        """Папка дискового кэша иконок рядом с кэшем автопоиска."""

        return discovery.CACHE_PATH.parent / "icons_cache"

    def scan_sources(self) -> dict[str, bool]:
        """Включённые группы источников автопоиска."""

        with self._lock:
            return storage.normalize_scan_sources(
                self.settings.get("scan_sources")
            )

    def set_scan_sources(self, sources: Any) -> bool:
        """Сохранить выбор источников. Пересканирование запускает вызывающий."""

        if isinstance(sources, Mapping):
            raw: dict[str, Any] = dict(sources)
        else:
            try:
                enabled = {str(item) for item in sources}
            except TypeError:
                return False
            raw = {
                key: key in enabled for key in storage.SCAN_SOURCE_DEFAULTS
            }
        value = storage.normalize_scan_sources(raw)
        with self._lock:
            self.settings["scan_sources"] = value
        return self._persist_settings()

    # ---------------------------------------------------------------- загрузка

    def start(self) -> bool:
        """Первичная загрузка списка приложений (обычно из кэша)."""

        return self.load_apps(force=False)

    def prefill_from_cache(self) -> bool:
        """Заполнить список из кэша синхронно до первого кадра.

        Ручные записи и фоновый скан не выполняются: их доделает
        ``load_apps``. False — кэша нет или список уже загружен.
        """

        loader = self._load_cached
        if loader is None:
            return False
        with self._lock:
            if self._apps_loaded or self.apps:
                return bool(self.apps)
        started = perf.now()
        try:
            cached = loader()
        except Exception:
            LOG.exception(tr("controller.log.cache_read_failed"))
            return False
        if not cached:
            return False
        with self._lock:
            if self._apps_loaded or self.apps:
                return bool(self.apps)
            self._base_apps = list(cached)
            self.apps = [self._apply_app_state(app) for app in self._base_apps]
            self._ensure_text_index_locked()
        perf.measure("prefill_cache", started, detail=f"{len(cached)} apps")
        return True

    def _discover_for_scan(self, force: bool) -> list[AppInfo]:
        """Скан с учётом выбранных источников (для стандартного discovery)."""

        if self._discover is load_or_discover:
            return load_or_discover(force, sources=self.scan_sources())
        return self._discover(force)

    def load_apps(self, force: bool = False) -> bool:
        """Загрузить приложения в фоне. False — уже идёт другая операция."""

        if force:
            reason = tr("app.bottom.refresh.tooltip_busy")
        elif self._first_run and not self._apps_loaded:
            reason = tr("app.busy.scan")
        else:
            reason = tr("app.busy.loading")
        with self._lock:
            if self.busy:
                return False
            self.busy = True
            self.busy_reason = reason
            self.busy_hides_rows = True
        self._emit("busy", True)

        def worker() -> None:
            started = perf.now()
            try:
                apps = self._discover_for_scan(force)
            except Exception as error:  # ошибка скана не должна падать в потоке
                LOG.exception(tr("controller.log.apps_load_failed"))
                self._emit("error", str(error))
                self._set_idle()
                return
            perf.measure("apps_load", started, detail=f"{len(apps)} apps")

            refreshed_at = (
                datetime.now(timezone.utc)
                if force
                else self._cache_time() or datetime.now(timezone.utc)
            )
            with self._lock:
                self._base_apps = list(apps)
                self.apps = [
                    self._apply_app_state(app) for app in self._base_apps
                ]
                valid_ids = {app.id for app in self.apps}
                self.selected_ids &= valid_ids
                # Скрытые приложения не участвуют в массовом ПУСК без
                # явного выбора: старая галочка не должна закрыть их молча.
                hidden_ids = {app.id for app in self.apps if app.hidden}
                self.selected_ids -= hidden_ids
                pruned_profiles = [
                    replace(
                        profile,
                        app_ids=tuple(
                            app_id
                            for app_id in profile.app_ids
                            if app_id in valid_ids
                        ),
                        close_app_ids=tuple(
                            app_id
                            for app_id in profile.close_app_ids
                            if app_id in valid_ids
                            and app_id not in profile.app_ids
                        ),
                    )
                    for profile in self.profiles
                ]
                profiles_changed = pruned_profiles != self.profiles
                self.profiles = pruned_profiles
                self._apps_loaded = True
                self.last_refresh_at = refreshed_at
                self._ensure_text_index_locked()

            self._persist_settings()
            self._emit(
                "log",
                tr("controller.log.apps_loaded", count=len(self.apps)),
            )
            if self._allow_protected_close():
                self._emit("log", tr("controller.log.security_enabled"))
            self._emit("apps", list(self.apps))
            if profiles_changed:
                self._emit("profiles", list(self.profiles))
            self._set_idle()

        self._spawn(worker)
        return True

    def _capture_snapshot(self) -> ProcessSnapshot:
        """Снять процессы с запросом деталей по текущему списку приложений."""

        if self._snapshot is running_process_snapshot:
            with self._lock:
                apps = list(self.apps)
            return running_process_snapshot(snapshot_query(apps))
        return self._snapshot()

    def refresh_snapshot(self) -> ProcessSnapshot:
        """Один проход по процессам: хватает для статусов всех приложений."""

        return self._capture_snapshot()

    def request_snapshot(self) -> bool:
        """Запросить снимок процессов в фоне; ответ придёт событием snapshot.

        False — идёт операция или предыдущий запрос ещё выполняется. Один
        запрос за раз: медленный проход psutil не должен копиться в очереди.
        """

        with self._lock:
            if self.busy or self._snapshot_in_flight:
                return False
            self._snapshot_in_flight = True

        def worker() -> None:
            snapshot: ProcessSnapshot | None = None
            started = perf.now()
            try:
                snapshot = self._capture_snapshot()
            except Exception:
                LOG.exception(tr("controller.log.snapshot_failed"))
            finally:
                with self._lock:
                    self._snapshot_in_flight = False
            perf.measure("snapshot", started, detail=f"{len(snapshot.names) if snapshot else 0} names")
            if snapshot is not None:
                self._emit("snapshot", snapshot)

        self._spawn(worker)
        return True

    # ------------------------------------------------------------------ выбор

    def toggle(self, app_id: str, *, save: bool = True) -> bool:
        """Переключить галочку; ``save=False`` откладывает запись выбора."""

        with self._lock:
            if self.busy:
                return False
            if app_id in self.selected_ids:
                self.selected_ids.remove(app_id)
            else:
                self.selected_ids.add(app_id)
        if save:
            self._persist_settings()
        return True

    def select_all(
        self, app_ids: Iterable[str], *, save: bool = True
    ) -> bool:
        """Отметить указанные приложения (обычно — видимые после поиска).

        Протяжка мышью вызывает метод с ``save=False`` на каждое движение,
        а запись файла откладывает до конца протяжки.
        """

        with self._lock:
            if self.busy:
                return False
            self.selected_ids.update(app_ids)
        if save:
            self._persist_settings()
        return True

    def clear_all(
        self, app_ids: Iterable[str], *, save: bool = True
    ) -> bool:
        """Снять отметки с указанных приложений (``save=False`` — см. select_all)."""

        with self._lock:
            if self.busy:
                return False
            self.selected_ids.difference_update(app_ids)
        if save:
            self._persist_settings()
        return True

    def is_selected(self, app_id: str) -> bool:
        with self._lock:
            return app_id in self.selected_ids

    def selected_count(self, app_ids: Iterable[str] | None = None) -> int:
        with self._lock:
            if app_ids is None:
                return len(self.selected_ids)
            return sum(1 for app_id in app_ids if app_id in self.selected_ids)

    def _ensure_text_index_locked(self) -> None:
        """Предвычислить поисковые и сортировочные строки текущего списка."""

        if self._text_index_ref is self.apps:
            return
        self._search_haystacks = {
            app.id: app_search_haystack(app) for app in self.apps
        }
        self._sort_names = {
            app.id: _sort_text(app.name) for app in self.apps
        }
        self._sort_targets = {
            app.id: _sort_text(app.target) for app in self.apps
        }
        self._text_index_ref = self.apps

    def visible_apps(
        self,
        query: str = "",
        filter_key: str | None = None,
        running_ids: Iterable[str] = (),
    ) -> list[AppInfo]:
        """Отфильтровать список по поиску и активному чипу фильтра.

        Поиск без учёта регистра идёт по новому или исходному имени (после
        переименования пользователь может помнить как старое название, так
        и новое), пути и именам процессов. Операторы ``is:running``,
        ``is:favorite``, ``is:hidden``, ``is:system`` сужают выдачу; явный
        ``is:hidden`` показывает скрытые даже в чипе «Все». ``filter_key=None``
        — без фильтра чипа (старое поведение Tk-версии); ``"all"`` не
        показывает скрытые, скрытые видны только в чипе ``"hidden"``.
        ``running_ids`` нужен чипу «Запущенные» и оператору ``is:running``.
        """

        with self._lock:
            self._ensure_text_index_locked()
            apps = list(self.apps)
            haystacks = self._search_haystacks

        running = frozenset(running_ids)
        operators, text = parse_search_query(query)
        if filter_key is not None:
            allow_hidden = "hidden" in operators
            apps = [
                app
                for app in apps
                if matches_filter(
                    app, filter_key, running, allow_hidden=allow_hidden
                )
            ]

        if not operators and not text:
            return apps
        return [
            app
            for app in apps
            if app_matches_search(
                app,
                text,
                operators,
                running,
                haystack=haystacks.get(app.id),
            )
        ]

    def count_visible(
        self,
        query: str = "",
        filter_key: str | None = None,
        running_ids: Iterable[str] = (),
    ) -> int:
        """Сколько приложений видно по поиску и фильтру, без сборки списка."""

        running = frozenset(running_ids)
        operators, text = parse_search_query(query)
        allow_hidden = "hidden" in operators
        has_search = bool(operators or text)
        count = 0
        with self._lock:
            self._ensure_text_index_locked()
            apps = self.apps
            haystacks = self._search_haystacks
            for app in apps:
                if filter_key is not None and not matches_filter(
                    app, filter_key, running, allow_hidden=allow_hidden
                ):
                    continue
                if has_search and not app_matches_search(
                    app,
                    text,
                    operators,
                    running,
                    haystack=haystacks.get(app.id),
                ):
                    continue
                count += 1
        return count

    def sort_apps(
        self,
        apps: Iterable[AppInfo],
        *,
        key: str = "name",
        descending: bool = True,
        running_ids: Iterable[str] = (),
        selected_ids: Iterable[str] | None = None,
    ) -> list[AppInfo]:
        """Отсортировать переданный список; см. ``sort_apps`` модуля."""

        with self._lock:
            self._ensure_text_index_locked()
            name_keys = self._sort_names
            target_keys = self._sort_targets
            if selected_ids is None:
                selected_ids = frozenset(self.selected_ids)
        return sort_apps(
            apps,
            key=key,
            descending=descending,
            running_ids=running_ids,
            selected_ids=selected_ids,
            name_keys=name_keys,
            target_keys=target_keys,
        )

    # ------------------------------------------------------------ статусы

    def set_app_status(self, app_id: str, key: str, value: bool) -> bool:
        """Изменить статус приложения и сразу сохранить settings.json.

        Допустимы только ``favorite``, ``hidden``, ``locked`` и
        ``run_as_admin``. ``system`` и базовая защита не меняются:
        защищённую утилиту разблокировать нельзя, а замок только добавляет
        защиту. Включение избранного снимает скрытие и наоборот.
        """

        if key not in storage.APP_STATUS_FIELDS:
            return False
        if type(value) is not bool:
            return False

        with self._lock:
            if not any(app.id == app_id for app in self.apps):
                return False
            # Избранное и скрытое — взаимоисключающие списки: приложение
            # не может быть одновременно в обоих.
            if key == "favorite" and value:
                storage.set_app_state_value(
                    self.settings, app_id, "hidden", False
                )
            elif key == "hidden" and value:
                storage.set_app_state_value(
                    self.settings, app_id, "favorite", False
                )
            if not storage.set_app_state_value(
                self.settings, app_id, key, value
            ):
                return False
            # Скрытие снимает галочку: скрытое приложение не должно
            # закрываться массовым ПУСК без явного выбора.
            if key == "hidden" and value:
                self.selected_ids.discard(app_id)
            self._remerge_apps()

        saved = self._persist_settings()
        self._emit("apps", list(self.apps))
        return saved

    def set_apps_status(
        self, app_ids: Iterable[str], key: str, value: bool
    ) -> StatusSnapshot | None:
        """Массово изменить статус: одно сохранение и одно событие.

        Возвращает снимок прежних состояний и галочек для отмены. ``None`` —
        неизвестный статус, неверный тип, занятость или пустой список.
        ``locked`` меняется только у приложений без действующей системной
        защиты: её нельзя снять замком, поэтому такие записи пропускаются.
        """

        if key not in storage.APP_STATUS_FIELDS:
            return None
        if type(value) is not bool:
            return None

        unique_ids = list(dict.fromkeys(str(app_id) for app_id in app_ids))
        with self._lock:
            if self.busy:
                return None
            by_id = {app.id: app for app in self.apps}
            targets = [app_id for app_id in unique_ids if app_id in by_id]
            if key == "locked":
                targets = [
                    app_id
                    for app_id in targets
                    if not by_id[app_id].system_protected
                ]
            if not targets:
                return None

            states = {
                app_id: storage.get_app_state(self.settings, app_id)
                for app_id in targets
            }
            snapshot = StatusSnapshot(
                app_ids=tuple(targets),
                states=states,
                selected_ids=frozenset(self.selected_ids),
            )
            changed = False
            for app_id in targets:
                state = states[app_id]
                if value and key in ("favorite", "hidden"):
                    # Избранное и скрытое — взаимоисключающие списки.
                    other = "hidden" if key == "favorite" else "favorite"
                    if state[other]:
                        storage.set_app_state_value(
                            self.settings, app_id, other, False
                        )
                        changed = True
                if state[key] != value:
                    if storage.set_app_state_value(
                        self.settings, app_id, key, value
                    ):
                        changed = True
                # Скрытие снимает галочку: скрытое не должно закрываться
                # массовым ПУСК без явного выбора.
                if key == "hidden" and value:
                    if app_id in self.selected_ids:
                        self.selected_ids.discard(app_id)
                        changed = True
            if not changed:
                return snapshot

            self._remerge_apps()
            snapshot = replace(snapshot, changed=True)

        saved = self._persist_settings()
        self._emit("apps", list(self.apps))
        if not saved:
            LOG.warning(tr("controller.log.status_mass_save_failed"))
        return snapshot

    def restore_apps_state(self, snapshot: StatusSnapshot) -> StatusSnapshot | None:
        """Вернуть статусы и галочки из снимка.

        Возвращает снимок состояния до восстановления — он же служит
        снимком для повторного применения («Вперёд»). ``None`` — идёт
        другая операция.
        """

        with self._lock:
            if self.busy:
                return None
            known = {app.id for app in self.apps}
            app_ids = tuple(
                app_id for app_id in snapshot.app_ids if app_id in known
            )
            current = StatusSnapshot(
                app_ids=app_ids,
                states={
                    app_id: storage.get_app_state(self.settings, app_id)
                    for app_id in app_ids
                },
                selected_ids=frozenset(self.selected_ids),
                changed=True,
            )
            for app_id, state in snapshot.states.items():
                if app_id not in known:
                    continue
                for key in storage.APP_STATUS_FIELDS:
                    storage.set_app_state_value(
                        self.settings, app_id, key, bool(state.get(key))
                    )
            self.selected_ids = set(snapshot.selected_ids)
            self._remerge_apps()

        saved = self._persist_settings()
        self._emit("apps", list(self.apps))
        if not saved:
            LOG.warning(tr("controller.log.status_restore_failed"))
        return current

    def rename_app(self, app_id: str, name: str) -> bool:
        """Переименовать приложение. Пустое имя отклоняется."""

        title = str(name).strip()
        if not title:
            return False
        if len(title) > storage.MAX_APP_NAME_LENGTH:
            title = title[: storage.MAX_APP_NAME_LENGTH]

        with self._lock:
            app = self._find_app(app_id)
            if app is None:
                return False
            original = app.original_name or app.name
            value = "" if title == original else title
            if not storage.set_app_state_value(
                self.settings, app_id, "name", value
            ):
                return False
            self._remerge_apps()

        saved = self.save_settings()
        self._emit("apps", list(self.apps))
        return saved

    def reset_name(self, app_id: str) -> bool:
        """Вернуть имя из автопоиска или apps.json."""

        with self._lock:
            if self._find_app(app_id) is None:
                return False
            if not storage.set_app_state_value(
                self.settings, app_id, "name", ""
            ):
                return False
            self._remerge_apps()

        saved = self.save_settings()
        self._emit("apps", list(self.apps))
        return saved

    def _apply_app_state(self, app: AppInfo) -> AppInfo:
        """Наложить app_state на результат поиска. Вызывается под `_lock`."""

        state = storage.get_app_state(self.settings, app.id)
        original = app.original_name or app.name
        custom = str(state["name"] or "").strip()
        return replace(
            app,
            name=custom or original,
            original_name=original,
            custom_name=custom,
            favorite=bool(state["favorite"]),
            hidden=bool(state["hidden"]),
            locked=bool(state["locked"]),
            run_as_admin=bool(state["run_as_admin"]),
            protected=bool(app.protected),
            allow_protected_close=self._allow_protected_close(),
        )

    def _remerge_apps(self) -> None:
        """Пересобрать список из последнего поиска. Вызывается под `_lock`."""

        self.apps = [
            self._apply_app_state(app) for app in self._base_apps
        ]

    def _find_app(self, app_id: str) -> AppInfo | None:
        return next((app for app in self.apps if app.id == app_id), None)

    # -------------------------------------------------------- ручные приложения

    def add_manual_app(
        self,
        name: str,
        target: str,
        args: Iterable[str] = (),
        working_directory: str = "",
    ) -> bool:
        """Добавить приложение вручную.

        True — новая запись, False — обновили существующую с тем же
        (target, args). Ошибки ввода и записи приходят как ManualAppError
        с текстом, который можно показать пользователю.
        """

        title = str(name).strip()
        if not title:
            raise ManualAppError(tr("controller.error.name_required"))

        path = Path(os.path.abspath(os.path.expandvars(str(target).strip())))
        if path.suffix.casefold() != ".exe":
            raise ManualAppError(
                tr("controller.error.not_exe", path=str(path))
            )
        if not path.is_file():
            raise ManualAppError(
                tr("controller.error.file_not_found", path=str(path))
            )
        if path.name.casefold() in PROTECTED_PROCESSES:
            raise ManualAppError(
                tr("controller.error.protected", file_name=path.name)
            )

        arguments = tuple(str(argument) for argument in args)
        directory = str(working_directory).strip() or str(path.parent)
        entry = {
            "name": title,
            "target": str(path),
            "args": list(arguments),
            "processes": [path.name],
            "working_directory": directory,
        }

        with self._lock:
            if self.busy:
                raise ManualAppError(tr("controller.error.busy"))
            duplicate = self._find_entry(path, arguments)
            if duplicate is None and not arguments:
                duplicate = self._find_same_process(str(path))
            if duplicate is not None:
                raise ManualAppError(
                    tr("controller.error.already_exists", name=duplicate.name)
                )

        try:
            added = storage.add_manual_app(self.apps_path, entry)
            never_close = self._never_close_names()
        except storage.StorageError as error:
            raise ManualAppError(str(error)) from error

        app = AppInfo(
            id=make_id(path, arguments),
            name=title,
            target=str(path),
            args=arguments,
            processes=(path.name,),
            working_directory=directory,
            source="manual",
            protected=(
                path.name.casefold() in never_close
                or is_system_protected(title, path, (path.name,))
            ),
        )

        with self._lock:
            self._base_apps = [
                current
                for current in self._base_apps
                if (normalize_target(current.target), current.args)
                != (normalize_target(path), arguments)
            ]
            self._base_apps.append(app)
            self._base_apps.sort(key=lambda item: item.name.casefold())
            self._remerge_apps()

        self._emit("apps", list(self.apps))
        return added

    def running_applications(self) -> list[RunningApplication]:
        """Запущенные приложения и приложения с открытыми окнами.

        Один exe с одной командной строкой — одна строка. Запись из окна
        добавляет заголовок и аргументы, поэтому разные пресеты одного
        консольного exe остаются отдельными вариантами.
        """

        applications = list(self._list_running())
        try:
            applications.extend(self._list_windows())
        except Exception:  # ошибка перечисления окон не должна ломать импорт
            LOG.exception(tr("controller.log.windows_read_failed"))

        merged: dict[tuple[str, tuple[str, ...]], RunningApplication] = {}
        for application in applications:
            key = (
                os.path.normcase(os.path.abspath(application.exe)),
                tuple(application.args),
            )
            current = merged.get(key)
            if current is None:
                merged[key] = application
            elif not current.window_title and application.window_title:
                merged[key] = application

        with self._lock:
            listed_exes = {
                os.path.normcase(os.path.normpath(app.target))
                for app in self.apps
                if not str(app.target).casefold().startswith("shell:")
            }

        return sorted(
            (
                application
                for application in merged.values()
                if not has_listed_ancestor(
                    application.pid, listed_exes, application.exe
                )
            ),
            key=lambda application: (
                application.name.casefold(),
                application.exe.casefold(),
            ),
        )

    def find_by_target(self, target: str) -> AppInfo | None:
        """Приложение, которое запускается этим же exe (аргументы не важны)."""

        with self._lock:
            exact = self._find_entry(target, ())
            if exact is not None:
                return exact
            installation = next(
                (
                    app
                    for app in self.apps
                    if same_installation(app.target, target)
                ),
                None,
            )
            if installation is not None:
                return installation
            return self._find_same_process(target)

    def is_listed(self, target: str, args: Iterable[str] = ()) -> bool:
        """Есть ли в списке это приложение с такими же аргументами."""

        arguments = tuple(args)
        with self._lock:
            if self._find_entry(target, arguments) is not None:
                return True
            if arguments:
                return False
            return self._find_same_process(target) is not None

    def _find_same_process(self, target: str) -> AppInfo | None:
        """Автопоиск мог найти UWP-версию того же exe под другим путём.

        Ручная запись notepad.exe не должна дублировать Store-приложение
        Notepad: цели разные (путь и AUMID), а процесс один. Сравниваем
        ровно один процесс без аргументов, чтобы не склеить пресеты
        консольных утилит и приложения с вспомогательными процессами.
        Вызывается под `_lock`.
        """

        process = Path(str(target)).name.casefold()
        if not process:
            return None
        return next(
            (
                app
                for app in self.apps
                if str(app.target).casefold().startswith("shell:")
                and not app.args
                and {name.casefold() for name in app.process_names} == {process}
            ),
            None,
        )

    def _find_entry(
        self, target: str | os.PathLike[str], args: tuple[str, ...]
    ) -> AppInfo | None:
        """Найти запись по пути и аргументам с учётом вложенных папок.

        Точное совпадение пути — приоритет; иначе тот же exe в подпапке
        (Discord: ярлык ``...\\Discord\\Discord.exe``, процесс
        ``...\\Discord\\app-1.0.9271\\Discord.exe``).

        Если у запущенной записи аргументов нет, они не сравниваются: ярлык
        Chrome на панели задач несёт ``--source-shortcut-location=taskbar``,
        но это тот же Chrome. Аргументы консольного пресета важны: у одного
        ``winws2.exe`` их десятки, и пресеты — разные приложения.
        Вызывается под `_lock`.
        """

        key = (normalize_target(target), tuple(args))
        for app in self.apps:
            if (normalize_target(app.target), app.args) == key:
                return app
        for app in self.apps:
            if not same_installation(app.target, target):
                continue
            if args and app.args != tuple(args):
                continue
            return app
        for app in self.apps:
            if same_installation(app.target, target):
                continue
            if same_app_family(app.target, target):
                return app
        return None

    def add_running_apps(
        self, applications: Iterable[RunningApplication]
    ) -> tuple[list[str], list[str]]:
        """Добавить выбранные запущенные приложения.

        Возвращает (добавленные имена, ошибки). Одна ошибка не мешает
        добавить остальные записи. Аргументы сохраняются: консольный
        пресет должен запускаться с теми же параметрами.
        """

        added: list[str] = []
        errors: list[str] = []
        for application in applications:
            try:
                self.add_manual_app(
                    application.name,
                    application.exe,
                    args=application.args,
                )
            except ManualAppError as error:
                errors.append(f"{application.name}: {error}")
                continue
            added.append(application.name)
        return added, errors

    def _allow_protected_close(self) -> bool:
        """Действует ли настройка, разрешающая закрывать protected."""

        raw = self.settings.get("security")
        if not isinstance(raw, dict):
            return False
        return raw.get("allow_close_system_protected", False) is True

    def _never_close_names(self) -> set[str]:
        """Процессы из apps.json, которые показываем, но не закрываем."""

        config = storage.load_apps_config(self.apps_path)
        return {
            str(value).strip().casefold()
            for value in config.get("never_close_processes", [])
            if str(value).strip()
        }

    def remove_manual_app(self, app_id: str) -> bool:
        """Удалить ручную запись, снять галочку и закрыть запущенный процесс.

        False — запись не ручная, защищена, не найдена, идёт другая операция
        или apps.json не записался. Строка исчезает сразу; закрытие процесса
        выполняется в фоне, результат попадает в журнал. Найденные
        автопоиском приложения так не удаляются: их вернёт следующий скан.
        """

        with self._lock:
            if self.busy or app_id in self._app_busy:
                return False
            app = self._find_app(app_id)
            if app is None or app.source != "manual" or app.is_protected:
                return False
            self._app_busy.add(app_id)

        try:
            removed = storage.remove_manual_app(
                self.apps_path, app.target, app.args
            )
        except storage.StorageError as error:
            LOG.warning(
                "%s", tr("controller.log.remove_failed", error=str(error))
            )
            with self._lock:
                self._app_busy.discard(app_id)
            self._emit("error", str(error))
            return False

        if not removed:
            with self._lock:
                self._app_busy.discard(app_id)
            self._emit(
                "log", tr("controller.log.remove_already", name=app.name)
            )
            return False

        with self._lock:
            self._app_busy.discard(app_id)
            self._base_apps = [
                item for item in self._base_apps if item.id != app_id
            ]
            self.selected_ids.discard(app_id)
            self._remerge_apps()

        self.save_settings()
        self._emit("apps", list(self.apps))
        self._emit("log", tr("controller.log.remove_done", name=app.name))
        self._close_removed(app)
        return True

    # --------------------------------------------------- быстрые действия

    def app_busy(self, app_id: str) -> bool:
        """Идёт ли действие именно с этим приложением."""

        with self._lock:
            return app_id in self._app_busy

    def launch_one(self, app_id: str) -> bool:
        """Запустить одно приложение в фоне.

        False — приложение не найдено, идёт общий прогон или с этим
        приложением уже выполняется действие. Результат приходит событием
        ``app_action``.
        """

        with self._lock:
            if self.busy or app_id in self._app_busy:
                return False
            app = self._find_app(app_id)
            if app is None:
                return False
            self._app_busy.add(app_id)

        self._emit_app_action(app_id, "launch", busy=True)

        def worker() -> None:
            try:
                ok, detail = launch_app(app)
            except Exception as error:
                LOG.exception(
                    "%s", tr("controller.log.launch_failed", name=app.name)
                )
                ok, detail = False, str(error)

            if ok:
                message = tr("controller.log.launch_done", name=app.name)
                if detail:
                    message += f" ({detail})"
            elif detail == ALREADY_RUNNING:
                ok = True
                message = tr("controller.log.launch_already", name=app.name)
            else:
                message = tr(
                    "controller.log.launch_error",
                    name=app.name,
                    detail=detail,
                )

            self._finish_app_action(app_id, "launch", ok, message)

        self._spawn(worker)
        return True

    def close_one(self, app_id: str) -> bool:
        """Закрыть одно приложение в фоне.

        False — приложение не найдено, защищено, занято другой операцией.
        Результат приходит событием ``app_action``.
        """

        with self._lock:
            if self.busy or app_id in self._app_busy:
                return False
            app = self._find_app(app_id)
            if app is None:
                return False
            if app.is_protected:
                self._emit(
                    "log",
                    tr("controller.log.close_error_protected", name=app.name),
                )
                return False
            self._app_busy.add(app_id)

        options = self.close_options()
        self._emit_app_action(app_id, "close", busy=True)

        def worker() -> None:
            try:
                outcome = close_app(app, **options)
            except Exception as error:
                LOG.exception(
                    "%s", tr("controller.log.close_failed", name=app.name)
                )
                self._finish_app_action(
                    app_id, "close", False, f"{app.name}: {error}"
                )
                return
            ok, message = _close_message(app, outcome)
            self._finish_app_action(app_id, "close", ok, message)

        self._spawn(worker)
        return True

    def _close_removed(self, app: AppInfo) -> None:
        """Закрыть процесс удалённой записи, не блокируя интерфейс."""

        options = self.close_options()

        def worker() -> None:
            try:
                outcome = close_app(app, **options)
            except Exception as error:
                LOG.exception(tr("controller.log.close_removed_error"))
                self._emit(
                    "log",
                    tr(
                        "controller.log.close_removed_failed",
                        name=app.name,
                        error=str(error),
                    ),
                )
                return
            if not outcome.matched:
                return
            ok, message = _close_message(app, outcome)
            self._emit(
                "log",
                message if ok else tr("common.error_prefix", message=message),
            )

        self._spawn(worker)

    def _emit_app_action(self, app_id: str, action: str, *, busy: bool) -> None:
        self._emit(
            "app_action",
            {
                "app_id": app_id,
                "action": action,
                "busy": busy,
                "ok": True,
                "message": "",
            },
        )

    def _finish_app_action(
        self, app_id: str, action: str, ok: bool, message: str
    ) -> None:
        with self._lock:
            self._app_busy.discard(app_id)
        self._emit(
            "app_action",
            {
                "app_id": app_id,
                "action": action,
                "busy": False,
                "ok": ok,
                "message": message,
            },
        )

    # ------------------------------------------------------------- прогон ПУСК

    def plan(self) -> OperationResult | None:
        """Пробный прогон без действий. None — сейчас занято."""

        with self._lock:
            if self.busy:
                return None
            selected = set(self.selected_ids)
            apps = list(self.apps)

        return self._apply(
            selected,
            apps,
            dry_run=True,
            running=self._snapshot(),
        )

    def plan_preview(
        self,
        running: ProcessSnapshot | set[str] | None = None,
    ) -> PlanPreview | None:
        """План обоих сценариев без выполнения: ПУСК и СТОП.

        ``running`` — снимок, который представление уже получило для
        статусов: панель не делает лишний проход psutil на каждый клик.
        ``None`` — взять свежий снимок. ``None`` в ответе означает, что
        идёт операция и план нужно заморозить.
        """

        with self._lock:
            if self.busy:
                return None
            selected = set(self.selected_ids)
            apps = list(self.apps)
        snapshot = running if running is not None else self._snapshot()
        return PlanPreview(
            start=plan_rows(selected, apps, running=snapshot),
            stop=plan_stop_rows(selected, apps, running=snapshot),
        )

    def plan_profile(
        self,
        profile_id: str,
        running: ProcessSnapshot | set[str] | None = None,
    ) -> PlanOverview | None:
        """Предпросмотр сценария профиля без выполнения.

        ``None`` — профиль не найден или идёт операция.
        """

        with self._lock:
            if self.busy:
                return None
            profile = next(
                (item for item in self.profiles if item.id == profile_id),
                None,
            )
            apps = list(self.apps)
        if profile is None:
            return None
        snapshot = running if running is not None else self._snapshot()
        return plan_profile_actions(
            profile.app_ids,
            profile.close_app_ids,
            profile.close_mode,
            apps,
            running=snapshot,
        )

    def plan_draft_profile(
        self,
        app_ids: Iterable[str],
        close_app_ids: Iterable[str],
        close_mode: str,
        running: ProcessSnapshot | set[str] | None = None,
    ) -> PlanOverview:
        """Предпросмотр ещё не сохранённого профиля (редактор)."""

        with self._lock:
            apps = list(self.apps)
        snapshot = running if running is not None else self._snapshot()
        return plan_profile_actions(
            app_ids,
            close_app_ids,
            close_mode,
            apps,
            running=snapshot,
        )

    def run(self) -> bool:
        """Реальный ПУСК в фоне. False — сейчас занято."""

        with self._lock:
            if self.busy:
                return False
            self.busy = True
            self.busy_reason = tr("app.busy.run")
            self.busy_hides_rows = False
            selected = set(self.selected_ids)
            apps = list(self.apps)
        close_options = self.close_options()
        self._emit("busy", True)

        def worker() -> None:
            try:
                result = self._apply(selected, apps, **close_options)
            except Exception as error:
                LOG.exception(tr("controller.log.run_error"))
                self._emit("error", str(error))
                self._set_idle()
                return

            self._emit("result", result)
            self._set_idle()

        self._spawn(worker)
        return True

    def stop(self) -> bool:
        """СТОП: закрыть только выбранные запущенные приложения.

        False — сейчас занято. Ничего не запускается, невыбранные
        приложения остаются открытыми. Результат приходит событием
        ``result`` с ``close_only=True``.
        """

        with self._lock:
            if self.busy:
                return False
            self.busy = True
            self.busy_reason = tr("app.busy.stop")
            self.busy_hides_rows = False
            selected = set(self.selected_ids)
            apps = list(self.apps)
        close_options = self.close_options()
        self._emit("busy", True)

        def worker() -> None:
            try:
                result = self._apply_close(selected, apps, **close_options)
            except Exception as error:
                LOG.exception(tr("controller.log.stop_error"))
                self._emit("error", str(error))
                self._set_idle()
                return

            self._emit("result", result)
            self._set_idle()

        self._spawn(worker)
        return True

    def run_profile(self, profile_id: str) -> bool:
        """Применить выбор профиля и выполнить его сценарий в фоне.

        False — сейчас занято, профиль не найден или профиль пустой и его
        режим закрытия ничего не закрывает (см. ``_profile_actionable``).
        """

        with self._lock:
            if self.busy:
                return False
            profile = next(
                (item for item in self.profiles if item.id == profile_id),
                None,
            )
            if profile is None:
                return False
            apps = list(self.apps)
            known = {app.id for app in apps}
            launch_ids = [
                app_id for app_id in profile.app_ids if app_id in known
            ]
            close_ids = [
                app_id for app_id in profile.close_app_ids if app_id in known
            ]
            if not self._profile_actionable(
                profile.close_mode, launch_ids, close_ids
            ):
                return False
            self.busy = True
            self.busy_reason = tr("app.busy.profile")
            self.busy_hides_rows = False
        self._persist_settings()
        close_options = self.close_options()
        self._emit("busy", True)

        def worker() -> None:
            try:
                result = self._apply_profile(
                    profile.app_ids,
                    profile.close_app_ids,
                    profile.close_mode,
                    apps,
                    **close_options,
                )
            except Exception as error:
                LOG.exception(tr("controller.log.profile_error"))
                self._emit("error", str(error))
                self._set_idle()
                return

            self._emit("result", result)
            self._set_idle()

        self._spawn(worker)
        return True

    @staticmethod
    def _profile_actionable(
        close_mode: str,
        launch_ids: Iterable[str],
        close_ids: Iterable[str],
    ) -> bool:
        """Есть ли у профиля работа: запуск или режим реально закрывает.

        ``all_others``/``all_except`` закрывают всё подходящее всегда, даже
        при пустых списках профиля; ``selected`` — только при непустом
        списке закрытия; ``none`` — только при наличии запуска.
        """

        if any(True for _ in launch_ids):
            return True
        if close_mode in ("all_others", "all_except"):
            return True
        if close_mode == "selected":
            return any(True for _ in close_ids)
        return False

    def close_options(self) -> dict[str, Any]:
        """Настройки мягкого закрытия из settings.json с безопасными умолчаниями."""

        raw_timeout = self.settings.get(
            "graceful_timeout_seconds", DEFAULT_GRACEFUL_TIMEOUT
        )
        try:
            timeout = float(raw_timeout)
        except (TypeError, ValueError):
            timeout = DEFAULT_GRACEFUL_TIMEOUT
        timeout = min(max(timeout, 0.5), 60.0)

        return {
            "graceful": bool(self.settings.get("graceful_close", True)),
            "graceful_timeout": timeout,
            "force_after_timeout": bool(
                self.settings.get("force_close_after_timeout", False)
            ),
            "close_tray_apps": bool(
                self.settings.get("close_tray_apps", True)
            ),
        }

    # --------------------------------------------------------------- профили

    def get_profiles(self) -> list[Profile]:
        """Копия списка профилей в порядке показа."""

        with self._lock:
            return list(self.profiles)

    def profile(self, profile_id: str) -> Profile | None:
        """Профиль по id или None."""

        with self._lock:
            return next(
                (item for item in self.profiles if item.id == profile_id),
                None,
            )

    def save_profile(
        self,
        name: str,
        app_ids: Iterable[str],
        close_mode: str = DEFAULT_PROFILE_CLOSE_MODE,
        *,
        close_app_ids: Iterable[str] = (),
        color: str = "",
        profile_id: str | None = None,
    ) -> Profile | None:
        """Создать новый профиль или обновить существующий.

        None — пустое имя, неверный режим/цвет или неизвестный profile_id.
        ``close_mode``: none | selected | all_others | all_except.
        app_ids запускаются, close_app_ids — закрываемые (selected) или
        исключения (all_except); для none/all_others список очищается.
        Пересечение с app_ids решается в пользу запуска. После загрузки
        приложений несуществующие id отбрасываются; порядок выбранных
        приложений сохраняется. Пустой цвет — цвет по умолчанию (у нового)
        или прежний (при обновлении).
        """

        if not isinstance(name, str) or close_mode not in PROFILE_CLOSE_MODES:
            return None
        clean_name = name.strip()[: storage.PROFILE_NAME_MAX_LENGTH]
        if not clean_name:
            return None
        if isinstance(app_ids, str) or isinstance(close_app_ids, str):
            return None
        if not isinstance(color, str):
            return None
        clean_color = color.strip().lower()
        if clean_color and clean_color not in PROFILE_COLORS:
            return None
        try:
            raw_ids = list(app_ids)
            raw_close_ids = list(close_app_ids)
        except TypeError:
            return None
        ids: list[str] = []
        for item in raw_ids:
            if not isinstance(item, str):
                continue
            app_id = item.strip()
            if app_id and app_id not in ids:
                ids.append(app_id)
        close_ids: list[str] = []
        for item in raw_close_ids:
            if not isinstance(item, str):
                continue
            app_id = item.strip()
            if app_id and app_id not in ids and app_id not in close_ids:
                close_ids.append(app_id)
        if close_mode in ("none", "all_others"):
            close_ids = []

        with self._lock:
            if self._apps_loaded:
                valid_ids = {app.id for app in self.apps}
                ids = [app_id for app_id in ids if app_id in valid_ids]
                close_ids = [
                    app_id for app_id in close_ids if app_id in valid_ids
                ]
            if profile_id is not None:
                index = next(
                    (
                        position
                        for position, item in enumerate(self.profiles)
                        if item.id == profile_id
                    ),
                    None,
                )
                if index is None:
                    return None
                previous = self.profiles[index]
                chosen_color = clean_color or previous.color or (
                    PROFILE_COLORS[
                        previous.order % len(PROFILE_COLORS)
                    ]
                )
                updated = Profile(
                    id=previous.id,
                    name=clean_name,
                    app_ids=tuple(ids),
                    close_mode=close_mode,
                    order=previous.order,
                    close_app_ids=tuple(close_ids),
                    color=chosen_color,
                )
                new_profiles = list(self.profiles)
                new_profiles[index] = updated
            else:
                order = len(self.profiles)
                chosen_color = clean_color or PROFILE_COLORS[
                    order % len(PROFILE_COLORS)
                ]
                updated = Profile(
                    id=self._new_profile_id(),
                    name=clean_name,
                    app_ids=tuple(ids),
                    close_mode=close_mode,
                    order=order,
                    close_app_ids=tuple(close_ids),
                    color=chosen_color,
                )
                new_profiles = [*self.profiles, updated]
            if not self._commit_profiles(new_profiles):
                return None
        self._emit("profiles", list(new_profiles))
        return updated

    def delete_profile(self, profile_id: str) -> bool:
        """Удалить профиль. False — не найден или не удалось сохранить."""

        with self._lock:
            if not any(item.id == profile_id for item in self.profiles):
                return False
            remaining = [
                replace(item, order=position)
                for position, item in enumerate(
                    item for item in self.profiles if item.id != profile_id
                )
            ]
            if not self._commit_profiles(remaining):
                return False
        self._emit("profiles", list(remaining))
        return True

    def duplicate_profile(self, profile_id: str) -> Profile | None:
        """Создать копию профиля с уникальным именем в конце списка."""

        with self._lock:
            source = next(
                (item for item in self.profiles if item.id == profile_id),
                None,
            )
            if source is None:
                return None
            used = {item.name.casefold() for item in self.profiles}
            copy = Profile(
                id=self._new_profile_id(),
                name=_copy_profile_name(source.name, used),
                app_ids=source.app_ids,
                close_mode=source.close_mode,
                order=len(self.profiles),
                close_app_ids=source.close_app_ids,
                color=source.color,
            )
            new_profiles = [*self.profiles, copy]
            if not self._commit_profiles(new_profiles):
                return None
        self._emit("profiles", list(new_profiles))
        return copy

    def _load_profiles(self) -> list[Profile]:
        raw = self.settings.get("profiles")
        if not isinstance(raw, list):
            return []
        return [
            _profile_from_dict(item)
            for item in raw
            if isinstance(item, dict)
        ]

    def _new_profile_id(self) -> str:
        existing = {item.id for item in self.profiles}
        while True:
            profile_id = f"profile-{uuid.uuid4().hex[:12]}"
            if profile_id not in existing:
                return profile_id

    def _commit_profiles(self, profiles: list[Profile]) -> bool:
        previous = self.profiles
        self.profiles = list(profiles)
        if self.save_settings():
            return True
        self.profiles = previous
        self.settings["profiles"] = [
            _profile_to_dict(item) for item in previous
        ]
        return False

    # -------------------------------------------------------------- настройки

    def ui_settings(self) -> dict[str, Any]:
        """Настройки интерфейса с безопасными умолчаниями."""

        with self._lock:
            raw = self.settings.get("ui")
            if isinstance(raw, dict) and all(
                key in raw for key in storage.UI_DEFAULTS
            ):
                result = dict(raw)
                widths = result.get("column_widths")
                if isinstance(widths, dict):
                    result["column_widths"] = dict(widths)
                sort = result.get("sort")
                if isinstance(sort, dict):
                    result["sort"] = dict(sort)
                sizes = result.get("dialog_sizes")
                if isinstance(sizes, dict):
                    result["dialog_sizes"] = dict(sizes)
                small = result.get("small_column_widths")
                if isinstance(small, dict):
                    result["small_column_widths"] = dict(small)
                return result
            normalized = storage.normalize_settings(self.settings)
            return dict(normalized["ui"])

    def set_ui_setting(self, key: str, value: Any) -> bool:
        """Изменить настройку интерфейса и сразу сохранить файл.

        False — ключ неизвестен, тип значения не совпадает с умолчанием
        или запись не удалась. Неизвестные ключи не создаются: иначе опечатка
        в имени превращалась бы в мусор в settings.json.
        """

        if key not in storage.UI_DEFAULTS:
            return False
        default = storage.UI_DEFAULTS[key]
        if type(value) is not type(default):
            return False
        if key == "column_widths":
            value = storage.normalize_column_widths(value)
        elif key == "active_filter":
            if value not in storage.FILTER_KEYS:
                return False
        elif key == "language":
            if value not in storage.LANGUAGE_KEYS:
                return False
        elif key == "theme":
            if value not in storage.THEME_KEYS:
                return False
        elif key == "accent":
            if value not in storage.ACCENT_KEYS:
                return False
        elif key == "sort":
            if not isinstance(value, dict):
                return False
            sort_key = value.get("key")
            descending = value.get("descending")
            if (
                not isinstance(sort_key, str)
                or sort_key not in storage.SORT_KEYS
                or type(descending) is not bool
            ):
                return False
            value = {"key": sort_key, "descending": descending}
        elif key == "geometry":
            value = storage.normalize_geometry(value)
        elif key == "dialog_sizes":
            value = storage.normalize_dialog_sizes(value)
        elif key == "small_column_widths":
            value = storage.normalize_small_column_widths(value)

        with self._lock:
            raw_ui = self.settings.get("ui")
            ui = dict(raw_ui) if isinstance(raw_ui, dict) else {}
            ui[key] = value
            self.settings["ui"] = ui
        return self._persist_settings()

    def appearance_settings(self) -> dict[str, str]:
        """Текущие тема и акцент оформления (для живого применения)."""

        settings = self.ui_settings()
        return {
            "theme": str(settings.get("theme", "dark")),
            "accent": str(settings.get("accent", "mono")),
        }

    def set_theme(self, theme: str) -> bool:
        """Выбрать тему оформления: ``system``/``dark``/``light``."""

        return self.set_ui_setting("theme", theme)

    def set_accent(self, accent: str) -> bool:
        """Выбрать акцент оформления из пяти пресетов."""

        return self.set_ui_setting("accent", accent)

    def reset_ui_settings(self) -> bool:
        """Сбросить всё оформление к умолчаниям и сохранить настройки."""

        with self._lock:
            previous_ui = self.settings.get("ui")
            defaults = storage.normalize_settings({})["ui"]
            self.settings["ui"] = defaults
        if self._persist_settings():
            return True
        with self._lock:
            if previous_ui is None:
                self.settings.pop("ui", None)
            else:
                self.settings["ui"] = previous_ui
        return False

    def security_settings(self) -> dict[str, Any]:
        """Настройки безопасности с безопасными умолчаниями."""

        with self._lock:
            return storage.normalize_security(self.settings.get("security"))

    def set_security_setting(self, key: str, value: Any) -> bool:
        """Изменить настройку безопасности, пересобрать список и сохранить.

        При включении разрешения закрывать защищённые приложения запись
        о смене попадает в журнал. False — неизвестный ключ, неверный тип
        или запись settings.json не удалась.
        """

        if key not in storage.SECURITY_DEFAULTS:
            return False
        if type(value) is not type(storage.SECURITY_DEFAULTS[key]):
            return False

        with self._lock:
            raw = self.settings.get("security")
            security = dict(raw) if isinstance(raw, dict) else {}
            security[key] = value
            self.settings["security"] = security
            self._remerge_apps()

        saved = self._persist_settings()
        self._emit("apps", list(self.apps))
        if key == "allow_close_system_protected":
            if value:
                message = tr("controller.log.security_enabled")
            else:
                message = (
                    tr("controller.log.security_disabled")
                )
            self._emit("log", message)
        return saved

    def launcher_settings(self) -> dict[str, bool]:
        """Настройки режима лаунчера (трей, автозапуск, горячая клавиша)."""

        with self._lock:
            return storage.normalize_launcher(self.settings.get("launcher"))

    def set_launcher_setting(self, key: str, value: Any) -> bool:
        """Изменить настройку лаунчера и сохранить settings.json."""

        if key not in storage.LAUNCHER_DEFAULTS:
            return False
        if type(value) is not bool:
            return False
        with self._lock:
            raw = self.settings.get("launcher")
            launcher = dict(raw) if isinstance(raw, dict) else {}
            launcher[key] = value
            self.settings["launcher"] = launcher
        return self._persist_settings()

    def needs_warning(self) -> bool:
        """Показывать ли предупреждение о закрытии невыбранных приложений."""

        return not self.settings.get("warning_shown")

    def acknowledge_warning(self) -> None:
        self.settings["warning_shown"] = True
        self.save_settings()

    def _settings_snapshot(self) -> dict[str, Any]:
        """Нормализованный снимок настроек под блокировкой."""

        with self._lock:
            self.settings["selected_ids"] = sorted(self.selected_ids)
            self.settings["profiles"] = [
                _profile_to_dict(profile) for profile in self.profiles
            ]
            self.settings = storage.normalize_settings(self.settings)
            return dict(self.settings)

    def _persist_settings(self) -> bool:
        """Сохранить настройки: синхронно или через фоновый писатель."""

        writer = self._settings_writer
        if writer is None:
            return self.save_settings()
        with self._lock:
            snapshot = self._settings_snapshot()
            writer.submit(snapshot)
        return True

    def schedule_settings_save(self) -> bool:
        """Поставить сохранение настроек в очередь (для обработчиков GUI)."""

        return self._persist_settings()

    def flush_settings(self) -> bool:
        """Дождаться записи всех отложенных снимков настроек."""

        writer = self._settings_writer
        if writer is not None:
            writer.flush()
        return True

    def stop_settings_writer(self) -> None:
        """Дождаться записи и остановить фоновый поток (для тестов/выхода)."""

        writer = self._settings_writer
        if writer is not None:
            writer.stop()

    def save_settings(self) -> bool:
        """Сохранить выбор и настройки. Ошибка записи не роняет приложение."""

        writer = self._settings_writer
        if writer is None:
            snapshot = self._settings_snapshot()
            started = perf.now()
            saved = storage.save_settings(self.settings_path, snapshot)
            perf.measure("settings_save", started)
            return saved
        with self._lock:
            snapshot = self._settings_snapshot()
            writer.flush()
            started = perf.now()
            saved = writer.write_now(snapshot)
            perf.measure("settings_save_sync", started)
            return saved

    # ------------------------------------------------------------- внутреннее

    def _load_selection(self) -> set[str]:
        raw = self.settings.get("selected_ids", [])
        if not isinstance(raw, list):
            return set()
        return {str(value) for value in raw}

    def _emit(self, kind: str, payload: Any = None) -> None:
        self.events.put(ControllerEvent(kind, payload))

    def _set_idle(self) -> None:
        with self._lock:
            self.busy = False
            self.busy_reason = ""
            self.busy_hides_rows = False
        self._emit("busy", False)
