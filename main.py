"""Точка входа AppDeck."""

from __future__ import annotations

import i18n
from i18n import tr

import logging
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import paths
import perf
import window_activation
from elevation import elevated_close_main
from single_instance import SingleInstance

if TYPE_CHECKING:
    from controller import AppController

BASE_DIR = Path(__file__).resolve().parent
LOG_PATH = paths.DATA_DIR / "app.log"

LOG = logging.getLogger("appdeck")

FRESH_FLAG = "--fresh"
PROFILE_FLAG = "--profile"


def configure_logging(path: Path | None = None) -> None:
    """Журнал в файл данных приложения.

    Выполняется до создания контроллера, чтобы фоновые потоки тоже писали
    в app.log, а не только в консоль.
    """

    target = LOG_PATH if path is None else Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    logging.basicConfig(
        filename=target,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )


def close_logging() -> None:
    """Закрыть файловые обработчики журнала перед очисткой временной папки."""

    logging.shutdown()
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass


def is_fresh_run(arguments: list[str]) -> bool:
    """Запуск как у нового пользователя: ``--fresh`` игнорирует данные."""

    return FRESH_FLAG in arguments


def is_profile_run(arguments: list[str]) -> bool:
    """Печатать тайминги запуска и операций (``--profile``)."""

    return PROFILE_FLAG in arguments


@contextmanager
def fresh_environment(directory: Path) -> Iterator[Path]:
    """Направить кэш и apps.json автопоиска во временную папку ``--fresh``."""

    import discovery

    fresh_dir = Path(directory)
    old_cache = discovery.CACHE_PATH
    old_apps = discovery.APPS_CONFIG_PATH
    old_override = i18n.OVERRIDE_PATH
    discovery.CACHE_PATH = fresh_dir / "apps_cache.json"
    discovery.APPS_CONFIG_PATH = fresh_dir / "apps.json"
    i18n.OVERRIDE_PATH = fresh_dir / i18n.OVERRIDE_FILENAME
    try:
        yield fresh_dir
    finally:
        discovery.CACHE_PATH = old_cache
        discovery.APPS_CONFIG_PATH = old_apps
        i18n.OVERRIDE_PATH = old_override


def configure_language(controller: AppController) -> None:
    """Включить сохранённый язык интерфейса и override-файл."""

    settings = controller.ui_settings()
    i18n.set_language(settings.get("language", i18n.DEFAULT_LANGUAGE))


def first_run_sources(
    controller: AppController,
) -> dict[str, object] | None:
    """Экран первого запуска: источники, язык и тема или None при отмене."""

    from PySide6.QtWidgets import QDialog

    from gui_qt import FirstRunWindow

    setup = FirstRunWindow(
        controller.scan_sources(), ui=controller.ui_settings()
    )
    if setup.exec() != QDialog.DialogCode.Accepted:
        return None
    appearance = setup.appearance()
    return {
        "scan_sources": setup.sources(),
        "language": appearance["language"],
        "theme": appearance["theme"],
    }


def run_qt(controller: AppController, *, manage_system: bool = True) -> None:
    started = perf.now()
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    configure_language(controller)
    import gui_qt
    from gui_qt import install_exception_hook

    gui_qt.refresh_texts()
    perf.measure("import_qt", started, detail="PySide6 + gui_qt")
    started = perf.now()
    application = QApplication([sys.argv[0]])
    icon_path = paths.BASE_DIR / "assets" / "app.ico"
    if icon_path.is_file():
        application.setWindowIcon(QIcon(str(icon_path)))
    perf.measure("qt_application", started)
    install_exception_hook()
    if getattr(controller, "is_first_run", False):
        selection = first_run_sources(controller)
        if selection is None:
            return
        if not controller.set_ui_setting(
            "language", str(selection["language"])
        ):
            LOG.warning(tr("app.log.error.save_language"))
        if not controller.set_ui_setting("theme", str(selection["theme"])):
            LOG.warning(tr("app.log.error.save_theme"))
        if not controller.set_scan_sources(selection["scan_sources"]):
            LOG.warning(tr("app.log.error.save_scan_sources"))
        configure_language(controller)
        gui_qt.refresh_texts()
    started = perf.now()
    window = gui_qt.App(controller, manage_system=manage_system)
    perf.measure("window_init", started)
    started = perf.now()
    if not window.starts_minimized:
        window.show()
    perf.measure("window_show", started)
    application.exec()


def handle_second_instance() -> None:
    """Повторный запуск: активировать окно первого экземпляра или уведомить."""

    if window_activation.activate_running_instance(tr("app.window_title")):
        LOG.info(tr("app.log.single_instance_activated"))
        return
    LOG.info(tr("app.log.single_instance"))
    window_activation.notify_already_running(
        tr("dialog.single_instance.title"),
        tr("dialog.single_instance.message"),
    )


def _run_fresh(directory: Path) -> None:
    with fresh_environment(directory) as fresh_dir:
        configure_logging(fresh_dir / "app.log")
        from controller import AppController

        controller = AppController(
            settings_path=fresh_dir / "settings.json",
            apps_path=fresh_dir / "apps.json",
            deferred_saves=True,
        )
        try:
            run_qt(controller, manage_system=False)
        finally:
            try:
                controller.flush_settings()
                controller.stop_settings_writer()
            finally:
                # app.log открыт FileHandler'ом: без закрытия Windows
                # не даст TemporaryDirectory удалить папку --fresh.
                close_logging()


def main(argv: list[str] | None = None) -> None:
    arguments = list(sys.argv[1:] if argv is None else argv)

    # Повышенный помощник: никакого GUI и тяжёлых импортов, только завершение
    # процессов по идентификаторам. Запускается через UAC из elevation.py.
    if arguments[:1] == ["--elevated-close"]:
        raise SystemExit(elevated_close_main(arguments))

    fresh = is_fresh_run(arguments)
    if is_profile_run(arguments):
        perf.enable()
        perf.mark("start")

    if fresh:
        # Временный профиль: пустые settings.json и apps.json, без кэша —
        # первый запуск с чистого листа, реальные файлы пользователя не
        # читаются и не меняются.
        with tempfile.TemporaryDirectory(prefix="appdeck-fresh-") as directory:
            _run_fresh(Path(directory))
        return

    paths.migrate_legacy_data()
    configure_logging()
    instance: SingleInstance | None = SingleInstance()
    if not instance.acquire():
        handle_second_instance()
        return
    window_activation.write_instance_pid()

    try:
        started = perf.now()
        from controller import AppController

        perf.measure("import_controller", started)
        controller = AppController(deferred_saves=True)
        try:
            run_qt(controller)
        finally:
            try:
                controller.flush_settings()
                controller.stop_settings_writer()
            finally:
                close_logging()
    finally:
        window_activation.clear_instance_pid()
        instance.release()


if __name__ == "__main__":
    main()
