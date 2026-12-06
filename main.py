"""Точка входа App Opener."""

from __future__ import annotations

import ctypes
import logging
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from elevation import elevated_close_main

BASE_DIR = Path(__file__).resolve().parent
LOG_PATH = BASE_DIR / "app.log"

LOG = logging.getLogger("app_opener")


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


def report_callback_exception(exc_type: type[BaseException], exc_value: BaseException, exc_tb: object) -> None:
    LOG.exception("Необработанная ошибка", exc_info=(exc_type, exc_value, exc_tb))
    messagebox.showerror("Ошибка", f"{exc_type.__name__}: {exc_value}")


def main(argv: list[str] | None = None) -> None:
    arguments = list(sys.argv[1:] if argv is None else argv)

    # Повышенный помощник: никакого Tk и тяжёлых импортов, только завершение
    # процессов по идентификаторам. Запускается через UAC из elevation.py.
    if arguments[:1] == ["--elevated-close"]:
        raise SystemExit(elevated_close_main(arguments))

    # Импортируем GUI только для обычного режима: помощнику он не нужен.
    from controller import AppController
    from gui import App

    configure_logging()
    enable_dpi_awareness()
    controller = AppController()
    root = tk.Tk()
    root.report_callback_exception = report_callback_exception
    App(root, controller)
    root.mainloop()


if __name__ == "__main__":
    main()
