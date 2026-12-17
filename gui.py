"""Tkinter-представление App Opener.

Здесь только виджеты, диалоги и реакция на события контроллера. Никаких
решений «что закрыть», никакой работы с файлами и процессов: всё это
в controller.py. Благодаря этому вид можно заменить на Qt, не трогая логику.
"""

from __future__ import annotations

import logging
import queue
from datetime import datetime
from typing import Callable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app_control import AppInfo, OperationResult, RunningApplication, display_name
from controller import AppController, ControllerEvent, ManualAppError

LOG = logging.getLogger(__name__)


def app_status_text(app: AppInfo, is_running: bool) -> str:
    """Текст колонки «Статус»."""

    if app.protected:
        return "запущено 🔒" if is_running else "🔒 защищено"
    return "запущено" if is_running else "—"


class RunningAppsDialog:
    """Модальное окно выбора приложений из запущенных процессов и окон.

    Ничего не решает: показывает список, отдаёт выбранные записи callback
    и закрывается. Список перечитывается кнопкой «Обновить список»: новые
    окна появляются, не закрывая диалог. Добавлением в apps.json занимается
    контроллер.
    """

    def __init__(
        self,
        parent: tk.Misc,
        load: Callable[[], list[RunningApplication]],
        is_listed: Callable[[str, tuple[str, ...]], bool],
        on_add: Callable[[list[RunningApplication]], list[str]],
    ) -> None:
        self.load = load
        self.is_listed = is_listed
        self.on_add = on_add
        self.items: dict[str, RunningApplication] = {}
        self.listed_ids: set[str] = set()

        self.window = tk.Toplevel(parent)
        self.window.title("Добавить из запущенных и окон")
        self.window.geometry("1000x480")
        self.window.minsize(760, 340)
        self.window.transient(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)

        main = ttk.Frame(self.window, padding=12)
        main.pack(fill="both", expand=True)

        ttk.Label(
            main,
            text="Процессы и приложения с открытыми окнами. "
            "Выберите одно или несколько (Ctrl или Shift). "
            "Записи, которые уже есть в списке, отмечены.",
        ).pack(anchor="w", pady=(0, 8))

        tree_frame = ttk.Frame(main)
        tree_frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(
            tree_frame,
            columns=("name", "path", "window", "status"),
            show="headings",
            selectmode="extended",
        )
        self.tree.heading("name", text="Имя")
        self.tree.heading("path", text="Путь")
        self.tree.heading("window", text="Окно")
        self.tree.heading("status", text="Статус")
        self.tree.column("name", width=200, anchor="w")
        self.tree.column("path", width=380, anchor="w")
        self.tree.column("window", width=250, anchor="w")
        self.tree.column("status", width=140, anchor="center", stretch=False)
        self.tree.tag_configure("listed", foreground="#6c757d")

        scrollbar = ttk.Scrollbar(
            tree_frame, orient="vertical", command=self.tree.yview
        )
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Return>", self._on_return)
        self.window.bind("<Escape>", lambda _event: self.window.destroy())
        self.window.bind("<F5>", lambda _event: self.reload())
        self.tree.focus_set()

        footer = ttk.Frame(main)
        footer.pack(fill="x", pady=(8, 0))

        self.count_var = tk.StringVar()
        ttk.Label(footer, textvariable=self.count_var).pack(side="left")

        ttk.Button(footer, text="Отмена", command=self.window.destroy).pack(
            side="right"
        )
        self.add_button = ttk.Button(
            footer, text="Добавить", command=self._add_selected
        )
        self.add_button.pack(side="right", padx=(0, 8))
        self.refresh_button = ttk.Button(
            footer, text="Обновить список", command=self.reload
        )
        self.refresh_button.pack(side="right", padx=(0, 8))

        self.reload()

        try:
            self.window.grab_set()
        except tk.TclError:
            pass

    def reload(self) -> bool:
        """Перечитать список процессов и окон, не закрывая диалог."""

        try:
            running = self.load()
        except Exception as error:
            LOG.exception("Ошибка чтения запущенных приложений и окон")
            messagebox.showerror(
                "Из запущенных и окон", str(error), parent=self.window
            )
            return False

        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        self.listed_ids.clear()

        for index, application in enumerate(running):
            iid = str(index)
            self.items[iid] = application
            listed = self.is_listed(application.exe, application.args)
            if listed:
                self.listed_ids.add(iid)
            self.tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    application.name,
                    application.exe,
                    application.window_title,
                    "уже в списке" if listed else "",
                ),
                tags=("listed",) if listed else (),
            )

        self.count_var.set(
            f"Запущено и открыто: {len(running)} | "
            f"Уже в списке: {len(self.listed_ids)}"
        )
        return True

    def _add_selected(self) -> None:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo(
                "Из запущенных и окон",
                "Выберите приложение.",
                parent=self.window,
            )
            return

        chosen = [
            self.items[iid] for iid in selection if iid not in self.listed_ids
        ]
        if not chosen:
            messagebox.showinfo(
                "Из запущенных и окон",
                "Все выбранные приложения уже есть в списке.",
                parent=self.window,
            )
            return

        if self._submit(chosen):
            self.window.destroy()

    def _on_double_click(self, event: tk.Event) -> None:
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if iid in self.listed_ids:
            messagebox.showinfo(
                "Из запущенных и окон",
                "Это приложение уже есть в списке.",
                parent=self.window,
            )
            return
        if self._submit([self.items[iid]]):
            self.window.destroy()

    def _on_return(self, _event: tk.Event) -> str:
        self._add_selected()
        return "break"

    def _submit(self, applications: list[RunningApplication]) -> bool:
        errors = self.on_add(applications)
        if errors:
            messagebox.showwarning(
                "Из запущенных и окон",
                "\n".join(errors),
                parent=self.window,
            )
            return False
        return True


class App:
    def __init__(self, root: tk.Tk, controller: AppController) -> None:
        self.root = root
        self.controller = controller
        self.visible_ids: list[str] = []

        self._setup_window()
        self._build_ui()

        if self.controller.start():
            self.status_var.set("Загрузка списка приложений...")
        self._set_busy(self.controller.busy)

        self.root.after(100, self._poll_events)
        self.root.after(3000, self._refresh_statuses)

    def _setup_window(self) -> None:
        self.root.title("App Opener")
        self.root.geometry("760x640")
        self.root.minsize(640, 480)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        top = ttk.Frame(main)
        top.pack(fill="x", pady=(0, 8))

        ttk.Label(top, text="Поиск:").pack(side="left")
        self.search_var = tk.StringVar()
        search = ttk.Entry(top, textvariable=self.search_var, width=32)
        search.pack(side="left", padx=(6, 12), fill="x", expand=True)
        self.search_var.trace_add("write", self._on_search)

        self.refresh_button = ttk.Button(
            top, text="Обновить список", command=self._on_refresh
        )
        self.refresh_button.pack(side="right")

        actions = ttk.Frame(main)
        actions.pack(fill="x", pady=(0, 8))

        self.start_button = ttk.Button(actions, text="ПУСК", command=self._on_start)
        self.start_button.pack(side="left")

        self.check_button = ttk.Button(
            actions, text="Проверить", command=self._on_check
        )
        self.check_button.pack(side="left", padx=(8, 0))

        self.select_all_button = ttk.Button(
            actions, text="Выбрать все", command=self._select_all_visible
        )
        self.select_all_button.pack(side="left", padx=(24, 0))

        self.clear_all_button = ttk.Button(
            actions, text="Снять все", command=self._clear_all_visible
        )
        self.clear_all_button.pack(side="left", padx=(8, 0))

        self.add_button = ttk.Menubutton(
            actions, text="Добавить приложение"
        )
        self.add_menu = tk.Menu(self.add_button, tearoff=False)
        self.add_menu.add_command(label="Вручную…", command=self._on_add_app)
        self.add_menu.add_command(
            label="Из запущенных…", command=self._on_add_running
        )
        self.add_button.configure(menu=self.add_menu)
        self.add_button.pack(side="left", padx=(24, 0))

        tree_frame = ttk.Frame(main)
        tree_frame.pack(fill="both", expand=True)

        columns = ("check", "name", "status")
        self.tree = ttk.Treeview(
            tree_frame,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        self.tree.heading("check", text="✓")
        self.tree.heading("name", text="Приложение")
        self.tree.heading("status", text="Статус")
        self.tree.column("check", width=44, anchor="center", stretch=False)
        self.tree.column("name", width=430, anchor="w")
        self.tree.column("status", width=150, anchor="center", stretch=False)
        self.tree.tag_configure("running", foreground="#1a7f37")
        self.tree.tag_configure("protected", foreground="#8a5a00")

        scrollbar = ttk.Scrollbar(
            tree_frame, orient="vertical", command=self.tree.yview
        )
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<space>", self._on_tree_space)

        status = ttk.Frame(main)
        status.pack(fill="x", pady=(6, 0))
        self.status_var = tk.StringVar(value="Загрузка списка приложений...")
        ttk.Label(status, textvariable=self.status_var).pack(side="left")

        log_frame = ttk.LabelFrame(main, text="Журнал", padding=6)
        log_frame.pack(fill="x", pady=(8, 0))

        self.log_text = tk.Text(log_frame, height=8, state="disabled", wrap="word")
        log_scroll = ttk.Scrollbar(
            log_frame, orient="vertical", command=self.log_text.yview
        )
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")

    # ---------------------------------------------------- события контроллера

    def _poll_events(self) -> None:
        while True:
            try:
                event = self.controller.events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(event)

        self.root.after(100, self._poll_events)

    def _handle_event(self, event: ControllerEvent) -> None:
        if event.kind == "apps":
            self._populate_tree()
        elif event.kind == "result":
            self._on_result(event.payload)
        elif event.kind == "error":
            self._on_error(str(event.payload))
        elif event.kind == "log":
            self._log(str(event.payload))
        elif event.kind == "busy":
            self._set_busy(bool(event.payload))

    # ------------------------------------------------------------------ список

    def _populate_tree(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

        apps = self.controller.visible_apps(self.search_var.get())
        snapshot = self.controller.refresh_snapshot()
        self.visible_ids = []

        for app in apps:
            self.visible_ids.append(app.id)
            is_running = snapshot.matches(app, self.controller.apps)
            tag = "protected" if app.protected else ("running" if is_running else "")
            self.tree.insert(
                "",
                "end",
                iid=app.id,
                values=(
                    "☑" if self.controller.is_selected(app.id) else "☐",
                    app.name,
                    app_status_text(app, is_running),
                ),
                tags=(tag,) if tag else (),
            )

        self._update_counts()

    def _update_counts(self) -> None:
        self.status_var.set(
            f"Найдено: {len(self.controller.apps)} | "
            f"Показано: {len(self.visible_ids)} | "
            f"Выбрано: {self.controller.selected_count(self.visible_ids)}"
        )

    def _on_search(self, *_args: object) -> None:
        self._populate_tree()

    def _on_tree_click(self, event: tk.Event) -> None:
        if self.controller.busy:
            return
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        app_id = self.tree.identify_row(event.y)
        if app_id:
            self._toggle(app_id)

    def _on_tree_space(self, _event: tk.Event) -> str:
        if self.controller.busy:
            return "break"
        selection = self.tree.selection()
        if selection:
            self._toggle(selection[0])
        return "break"

    def _toggle(self, app_id: str) -> None:
        if not self.controller.toggle(app_id):
            return
        try:
            self.tree.set(
                app_id,
                "check",
                "☑" if self.controller.is_selected(app_id) else "☐",
            )
        except tk.TclError:
            pass
        self._update_counts()

    def _select_all_visible(self) -> None:
        if self.controller.select_all(self.visible_ids):
            self._populate_tree()

    def _clear_all_visible(self) -> None:
        if self.controller.clear_all(self.visible_ids):
            self._populate_tree()

    # --------------------------------------------------------------- действия

    def _on_add_app(self) -> None:
        if self.controller.busy:
            return

        target = filedialog.askopenfilename(
            parent=self.root,
            title="Добавить приложение",
            filetypes=[("Программы", "*.exe")],
        )
        if not target:
            return

        existing = self.controller.find_by_target(target)
        if existing is not None:
            messagebox.showinfo(
                "Добавить приложение",
                f"«{existing.name}» уже есть в списке.",
                parent=self.root,
            )
            return

        title = display_name(target)
        try:
            self.controller.add_manual_app(title, target)
        except ManualAppError as error:
            messagebox.showerror("Добавить приложение", str(error), parent=self.root)
            return

        self._log("Добавлено: " + title)

    def _on_add_running(self) -> None:
        if self.controller.busy:
            return

        try:
            running = self.controller.running_applications()
        except Exception as error:
            LOG.exception("Ошибка чтения запущенных приложений и окон")
            messagebox.showerror("Из запущенных и окон", str(error), parent=self.root)
            return

        if not running:
            messagebox.showinfo(
                "Из запущенных и окон",
                "Подходящих запущенных приложений и окон не найдено.",
                parent=self.root,
            )
            return

        def add(applications: list[RunningApplication]) -> list[str]:
            added, errors = self.controller.add_running_apps(applications)
            if added:
                self._log("Добавлено из запущенных и окон: " + ", ".join(added))
            return errors

        RunningAppsDialog(
            self.root,
            self.controller.running_applications,
            self.controller.is_listed,
            add,
        )

    def _on_refresh(self) -> None:
        if self.controller.load_apps(force=True):
            self.status_var.set("Обновление списка приложений...")

    def _on_check(self) -> None:
        if self.controller.busy:
            return
        if not self.controller.apps:
            messagebox.showinfo("Проверка", "Список приложений пока пуст.", parent=self.root)
            return

        try:
            result = self.controller.plan()
        except Exception as error:
            LOG.exception("Ошибка пробного прогона")
            messagebox.showerror("Ошибка", str(error), parent=self.root)
            return

        if result is None:
            return

        parts: list[str] = []
        if result.planned_launch:
            parts.append("Будет запущено:\n" + "\n".join(result.planned_launch))
        if result.planned_close:
            parts.append("Будет закрыто:\n" + "\n".join(result.planned_close))
        if result.skipped:
            parts.append("Уже запущено (останется):\n" + "\n".join(result.skipped))
        if result.protected_skipped:
            parts.append(
                "Защищено от закрытия (останется):\n"
                + "\n".join(result.protected_skipped)
            )
        if not parts:
            parts.append("Изменений нет.")

        messagebox.showinfo("Проверка", "\n\n".join(parts), parent=self.root)

    def _on_start(self) -> None:
        if self.controller.busy:
            return
        if not self.controller.apps:
            messagebox.showinfo("ПУСК", "Список приложений пока пуст.", parent=self.root)
            return

        if not self.controller.selected_ids:
            close_all = messagebox.askyesno(
                "Ничего не выбрано",
                "Закрыть все приложения из списка?",
                parent=self.root,
            )
            if not close_all:
                return

        if self.controller.needs_warning():
            messagebox.showwarning(
                "Внимание",
                "ПУСК закрывает невыбранные приложения из списка без дополнительного "
                "подтверждения.\n\n"
                "Несохранённые данные могут быть потеряны. Используйте «Проверить», "
                "чтобы сначала увидеть план действий.",
                parent=self.root,
            )
            self.controller.acknowledge_warning()

        if self.controller.run():
            self.status_var.set("Выполняется...")

    def _on_result(self, result: OperationResult) -> None:
        if result.launched:
            self._log("Запущено: " + ", ".join(result.launched))
        if result.graceful_closed:
            self._log("Закрыто: " + ", ".join(result.graceful_closed))
        if result.forced_closed:
            self._log("Закрыто принудительно: " + ", ".join(result.forced_closed))
        if result.awaiting_user:
            self._log(
                "Ожидает подтверждения: " + ", ".join(result.awaiting_user)
            )
        if result.skipped:
            self._log("Уже запущено: " + ", ".join(result.skipped))
        if result.protected_skipped:
            self._log(
                "Защищено, не закрываем: " + ", ".join(result.protected_skipped)
            )
        for note in result.notes:
            self._log(note)
        if result.errors:
            for error in result.errors:
                self._log("Ошибка: " + error)
            messagebox.showwarning(
                "Ошибки",
                "\n".join(result.errors),
                parent=self.root,
            )
        if result.awaiting_user:
            messagebox.showwarning(
                "Ожидают подтверждения",
                "Эти приложения не закрыты: они показывают диалог сохранения "
                "или закрытие приложений в трее отключено в настройках "
                "(close_tray_apps).\n\n" + "\n".join(result.awaiting_user),
                parent=self.root,
            )
        if not any(
            (
                result.launched,
                result.graceful_closed,
                result.forced_closed,
                result.awaiting_user,
                result.skipped,
                result.protected_skipped,
                result.notes,
                result.errors,
            )
        ):
            self._log("Изменений нет.")

        self._populate_tree()

    def _on_error(self, message: str) -> None:
        self.status_var.set("Ошибка")
        self._log("Ошибка: " + message)
        messagebox.showerror("Ошибка", message, parent=self.root)

    # ------------------------------------------------------------- оформление

    def _refresh_statuses(self) -> None:
        if not self.controller.busy and self.controller.apps:
            snapshot = self.controller.refresh_snapshot()
            for app in self.controller.apps:
                is_running = snapshot.matches(
                    app, self.controller.apps
                )
                tag = "protected" if app.protected else ("running" if is_running else "")
                try:
                    self.tree.set(
                        app.id,
                        "status",
                        app_status_text(app, is_running),
                    )
                    self.tree.item(app.id, tags=(tag,) if tag else ())
                except tk.TclError:
                    continue

        self.root.after(3000, self._refresh_statuses)

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for button in (
            self.start_button,
            self.check_button,
            self.refresh_button,
            self.select_all_button,
            self.clear_all_button,
            self.add_button,
        ):
            button.configure(state=state)

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{timestamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        LOG.info(message)

    def _on_close(self) -> None:
        self.controller.save_settings()
        self.root.destroy()
