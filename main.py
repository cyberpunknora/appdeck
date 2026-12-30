"""Точка входа App Opener."""

from __future__ import annotations

import i18n
from i18n import tr, trn

import ctypes
import logging
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import perf
import window_activation
from elevation import elevated_close_main
from single_instance import SingleInstance

if TYPE_CHECKING:
    from controller import AppController

BASE_DIR = Path(__file__).resolve().parent
LOG_PATH = BASE_DIR / "app.log"

LOG = logging.getLogger("app_opener")

UI_CHOICES = ("qt", "tk")
FRESH_FLAG = "--fresh"
PROFILE_FLAG = "--profile"


def configure_logging() -> None:
    """Журнал в файл рядом с приложением.

    Выполняется до создания контроллера, чтобы фоновые потоки тоже писали
    в app.log, а не только в консоль.
    """

    logging.basicConfig(
        filename=LOG_PATH,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def report_callback_exception(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: object,
) -> None:
    from tkinter import messagebox

    LOG.exception(tr("app.log.error.unhandled"), exc_info=(exc_type, exc_value, exc_tb))
    messagebox.showerror(tr("common.error"), f"{exc_type.__name__}: {exc_value}")


def parse_ui_argument(arguments: list[str]) -> str:
    """Выбрать интерфейс: `--ui qt` или `--ui tk` (по умолчанию Qt).

    Флаг можно писать и как `--ui=qt`. Неизвестное значение — ошибка
    запуска, чтобы опечатка не переключала интерфейс молча.
    """

    ui = "qt"
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == "--ui":
            if index + 1 >= len(arguments):
                raise SystemExit(tr("cli.ui_argument_required"))
            ui = arguments[index + 1]
            index += 2
            continue
        if argument.startswith("--ui="):
            ui = argument.split("=", 1)[1]
            index += 1
            continue
        index += 1

    if ui not in UI_CHOICES:
        raise SystemExit(tr("cli.ui_argument_unknown", ui=repr(ui)))
    return ui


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


def run_tk(controller: AppController) -> None:
    import tkinter as tk

    configure_language(controller)
    from gui import App

    # Tk не включает DPI-awareness сам. Qt 6 делает это лучше и раньше,
    # поэтому для Qt этот вызов не нужен и может ухудшить масштабирование.
    enable_dpi_awareness()
    root = tk.Tk()
    root.report_callback_exception = report_callback_exception
    App(root, controller)
    root.mainloop()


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
    from PySide6.QtWidgets import QApplication

    configure_language(controller)
    import gui_qt
    from gui_qt import install_exception_hook

    gui_qt.refresh_texts()
    perf.measure("import_qt", started, detail="PySide6 + gui_qt")
    started = perf.now()
    application = QApplication([sys.argv[0]])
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


def main(argv: list[str] | None = None) -> None:
    arguments = list(sys.argv[1:] if argv is None else argv)

    # Повышенный помощник: никакого GUI и тяжёлых импортов, только завершение
    # процессов по идентификаторам. Запускается через UAC из elevation.py.
    if arguments[:1] == ["--elevated-close"]:
        raise SystemExit(elevated_close_main(arguments))

    ui = parse_ui_argument(arguments)
    fresh = is_fresh_run(arguments)
    if is_profile_run(arguments):
        perf.enable()
        perf.mark("start")

    configure_logging()
    instance: SingleInstance | None = None
    if not fresh:
        instance = SingleInstance()
        if not instance.acquire():
            handle_second_instance()
            return
        window_activation.write_instance_pid()

    try:
        started = perf.now()
        from controller import AppController

        perf.measure("import_controller", started)
        if fresh:
            # Временный профиль: пустые settings.json и apps.json, без кэша —
            # первый запуск с чистого листа, реальные файлы пользователя не
            # читаются и не меняются.
            with tempfile.TemporaryDirectory(
                prefix="app-opener-fresh-"
            ) as directory:
                with fresh_environment(Path(directory)) as fresh_dir:
                    controller = AppController(
                        settings_path=fresh_dir / "settings.json",
                        apps_path=fresh_dir / "apps.json",
                        deferred_saves=ui == "qt",
                    )
                    try:
                        if ui == "qt":
                            run_qt(controller, manage_system=False)
                        else:
                            run_tk(controller)
                    finally:
                        controller.flush_settings()
                        controller.stop_settings_writer()
            return

        controller = AppController(deferred_saves=ui == "qt")
        try:
            if ui == "qt":
                run_qt(controller)
            else:
                run_tk(controller)
        finally:
            controller.flush_settings()
            controller.stop_settings_writer()
    finally:
        if instance is not None:
            window_activation.clear_instance_pid()
            instance.release()


if __name__ == "__main__":
    main()
