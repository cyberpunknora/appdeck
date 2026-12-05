"""Tkinter-интерфейс App Opener."""

from __future__ import annotations

import json
import logging
import queue
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import messagebox, ttk

from app_control import AppInfo, OperationResult, apply_actions, running_process_names
from discovery import load_or_discover


BASE_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = BASE_DIR / "settings.json"
LOG_PATH = BASE_DIR / "app.log"

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    encoding="utf-8",
)
LOG = logging.getLogger("app_opener")


def load_settings() -> dict[str, Any]:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError) as error:
        LOG.warning("Не удалось прочитать настройки: %s", error)
        return {}


def save_settings(settings: dict[str, Any]) -> None:
    try:
        SETTINGS_PATH.write_text(
            json.dumps(settings, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as error:
        LOG.warning("Не удалось сохранить настройки: %s", error)


def app_status_text(app: AppInfo, is_running: bool) -> str:
    """Текст колонки «Статус»."""

    if app.protected:
        return "запущено 🔒" if is_running else "🔒 защищено"
    return "запущено" if is_running else "—"


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.apps: list[AppInfo] = []
        self.selected_ids: set[str] = set()
        self.visible_ids: list[str] = []
        self.settings = load_settings()
        self.selected_ids = {
            str(value) for value in self.settings.get("selected_ids", [])
        }
        self.messages: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.busy = False

        self._setup_window()
        self._build_ui()
        self._load_apps_async(force=False)

        self.root.after(100, self._poll_messages)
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
            top, text="Обновить список", command=lambda: self._load_apps_async(force=True)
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

    def _load_apps_async(self, force: bool) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self.status_var.set(
            "Обновление списка приложений..." if force else "Загрузка списка приложений..."
        )
        threading.Thread(
            target=self._load_apps_worker,
            args=(force,),
            daemon=True,
        ).start()

    def _load_apps_worker(self, force: bool) -> None:
        try:
            apps = load_or_discover(force=force)
            self.messages.put(("apps", apps))
        except Exception as error:  # показываем пользователю понятную ошибку
            LOG.exception("Ошибка загрузки приложений")
            self.messages.put(("error", str(error)))

    def _set_apps(self, apps: list[AppInfo]) -> None:
        self.apps = list(apps)
        valid_ids = {app.id for app in self.apps}
        self.selected_ids &= valid_ids
        self._save_settings()
        self._populate_tree()
        self._set_busy(False)
        self._log(f"Загружено приложений: {len(self.apps)}")

    def _populate_tree(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

        query = self.search_var.get().strip().casefold()
        running_names = running_process_names()
        self.visible_ids = []

        for app in self.apps:
            if query and query not in app.name.casefold():
                continue
            self.visible_ids.append(app.id)
            is_running = bool(app.process_names & running_names)
            tag = "protected" if app.protected else ("running" if is_running else "")
            self.tree.insert(
                "",
                "end",
                iid=app.id,
                values=(
                    "☑" if app.id in self.selected_ids else "☐",
                    app.name,
                    app_status_text(app, is_running),
                ),
                tags=(tag,) if tag else (),
            )

        self._update_counts()

    def _update_counts(self) -> None:
        selected_visible = sum(
            1 for app_id in self.visible_ids if app_id in self.selected_ids
        )
        self.status_var.set(
            f"Найдено: {len(self.apps)} | Показано: {len(self.visible_ids)} | "
            f"Выбрано: {selected_visible}"
        )

    def _on_search(self, *_args: object) -> None:
        self._populate_tree()

    def _on_tree_click(self, event: tk.Event) -> None:
        if self.busy:
            return
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        app_id = self.tree.identify_row(event.y)
        if app_id:
            self._toggle(app_id)

    def _on_tree_space(self, _event: tk.Event) -> str:
        if self.busy:
            return "break"
        selection = self.tree.selection()
        if selection:
            self._toggle(selection[0])
        return "break"

    def _toggle(self, app_id: str) -> None:
        if self.busy:
            return
        if app_id in self.selected_ids:
            self.selected_ids.remove(app_id)
        else:
            self.selected_ids.add(app_id)

        self._save_settings()
        try:
            self.tree.set(
                app_id,
                "check",
                "☑" if app_id in self.selected_ids else "☐",
            )
        except tk.TclError:
            pass
        self._update_counts()

    def _select_all_visible(self) -> None:
        if self.busy:
            return
        self.selected_ids.update(self.visible_ids)
        self._save_settings()
        self._populate_tree()

    def _clear_all_visible(self) -> None:
        if self.busy:
            return
        self.selected_ids.difference_update(self.visible_ids)
        self._save_settings()
        self._populate_tree()

    def _on_check(self) -> None:
        if self.busy:
            return
        if not self.apps:
            messagebox.showinfo("Проверка", "Список приложений пока пуст.", parent=self.root)
            return

        try:
            result = apply_actions(self.selected_ids, self.apps, dry_run=True)
        except Exception as error:
            LOG.exception("Ошибка пробного прогона")
            messagebox.showerror("Ошибка", str(error), parent=self.root)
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
        if self.busy:
            return
        if not self.apps:
            messagebox.showinfo("ПУСК", "Список приложений пока пуст.", parent=self.root)
            return

        if not self.selected_ids:
            close_all = messagebox.askyesno(
                "Ничего не выбрано",
                "Закрыть все приложения из списка?",
                parent=self.root,
            )
            if not close_all:
                return

        if not self.settings.get("warning_shown"):
            messagebox.showwarning(
                "Внимание",
                "ПУСК закрывает невыбранные приложения из списка без дополнительного "
                "подтверждения.\n\n"
                "Несохранённые данные могут быть потеряны. Используйте «Проверить», "
                "чтобы сначала увидеть план действий.",
                parent=self.root,
            )
            self.settings["warning_shown"] = True
            self._save_settings()

        selected = set(self.selected_ids)
        apps = list(self.apps)
        self._set_busy(True)
        self.status_var.set("Выполняется...")
        threading.Thread(
            target=self._apply_worker,
            args=(selected, apps),
            daemon=True,
        ).start()

    def _apply_worker(self, selected: set[str], apps: list[AppInfo]) -> None:
        try:
            result = apply_actions(selected, apps)
            self.messages.put(("result", result))
        except Exception as error:
            LOG.exception("Ошибка выполнения ПУСК")
            self.messages.put(("error", str(error)))

    def _on_result(self, result: OperationResult) -> None:
        self._set_busy(False)

        if result.launched:
            self._log("Запущено: " + ", ".join(result.launched))
        if result.closed:
            self._log("Закрыто: " + ", ".join(result.closed))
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
        if not any(
            (
                result.launched,
                result.closed,
                result.skipped,
                result.protected_skipped,
                result.notes,
                result.errors,
            )
        ):
            self._log("Изменений нет.")

        self._populate_tree()

    def _on_error(self, message: str) -> None:
        self._set_busy(False)
        self.status_var.set("Ошибка")
        self._log("Ошибка: " + message)
        messagebox.showerror("Ошибка", message, parent=self.root)

    def _poll_messages(self) -> None:
        while True:
            try:
                kind, payload = self.messages.get_nowait()
            except queue.Empty:
                break

            if kind == "apps":
                self._set_apps(payload)
            elif kind == "result":
                self._on_result(payload)
            elif kind == "error":
                self._on_error(payload)

        self.root.after(100, self._poll_messages)

    def _refresh_statuses(self) -> None:
        if not self.busy and self.apps:
            running_names = running_process_names()
            for app in self.apps:
                is_running = bool(app.process_names & running_names)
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
        self.busy = busy
        state = "disabled" if busy else "normal"
        for button in (
            self.start_button,
            self.check_button,
            self.refresh_button,
            self.select_all_button,
            self.clear_all_button,
        ):
            button.configure(state=state)

    def _save_settings(self) -> None:
        self.settings["selected_ids"] = sorted(self.selected_ids)
        save_settings(self.settings)

    def _log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{timestamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        LOG.info(message)

    def _on_close(self) -> None:
        self._save_settings()
        self.root.destroy()
