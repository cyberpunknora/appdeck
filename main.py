"""Точка входа App Opener."""

from __future__ import annotations

import ctypes
import logging
import tkinter as tk
from tkinter import messagebox

from gui import App


LOG = logging.getLogger("app_opener")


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


def main() -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    root.report_callback_exception = report_callback_exception
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
