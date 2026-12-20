"""
Модульный экран управления напоминаниями (RemindersView) для Desktop Hub Акакия 2.0.
"""

import tkinter as tk
from tkinter import messagebox
from typing import Any, Dict, Optional

from ui.pagination import PagedListController, PaginationBar
from ui.views.base import BaseView, _bind_hover


class RemindersView(BaseView):
    """
    Экран управления напоминаниями (Reminders).
    Обеспечивает создание, поиск/фильтрацию, пагинацию, просмотр,
    проверку наступивших и удаление напоминаний.
    """

    def __init__(self, master: tk.Widget, shell: Any = None, **kwargs):
        super().__init__(master, shell=shell, **kwargs)
        self.entry_rem_search: Optional[tk.Entry] = None
        self.entry_rem_text: Optional[tk.Entry] = None
        self.entry_rem_time: Optional[tk.Entry] = None
        self.rems_list_frame: Optional[tk.Frame] = None
        self.pagination_bar: Optional[PaginationBar] = None
        self.paged_controller: Optional[PagedListController] = None
        self.render()

    def render(self) -> None:
        """Построение интерфейса управления напоминаниями."""
        for w in self.winfo_children():
            w.destroy()

        header_row = tk.Frame(self, bg=self.BG_MAIN)
        header_row.pack(fill="x", pady=(0, 16))

        tk.Label(
            header_row,
            text="НАПОМИНАНИЯ (REMINDERS)",
            font=(self.DISPLAY_FAMILY, 14, "bold"),
            fg=self.FG_WHITE,
            bg=self.BG_MAIN
        ).pack(side="left")

        btn_check = tk.Button(
            header_row,
            text="🔔 Проверить наступившие",
            font=(self.UI_FAMILY, 9, "bold"),
            bg=self.ACCENT_PURPLE,
            fg=self.FG_WHITE,
            bd=0,
            padx=12,
            pady=4,
            cursor="hand2",
            command=self.ui_check_reminders
        )
        btn_check.pack(side="right", padx=(8, 0))
        _bind_hover(btn_check, self.ACCENT_PURPLE, "#b78bf9")

        # Поиск напоминаний
        search_box = tk.Frame(header_row, bg=self.BG_MAIN)
        search_box.pack(side="right")

        tk.Label(
            search_box,
            text="Поиск:",
            font=self.FONT_BODY,
            fg=self.FG_MUTED,
            bg=self.BG_MAIN
        ).pack(side="left", padx=4)

        self.entry_rem_search = tk.Entry(
            search_box,
            font=(self.UI_FAMILY, 10),
            bg=self.BG_CARD,
            fg=self.FG_WHITE,
            width=20,
            bd=1,
            relief="solid"
        )
        self.entry_rem_search.pack(side="left", padx=4)
        self.entry_rem_search.bind("<KeyRelease>", lambda e: self._on_search_changed())
        self.attach_entry_context_menu(self.entry_rem_search)

        # Форма добавления
        add_box = tk.Frame(self, bg=self.BG_CARD, bd=1, relief="solid")
        add_box.pack(fill="x", pady=(0, 16), ipady=4)

        tk.Label(
            add_box,
            text="О чём напомнить:",
            font=(self.UI_FAMILY, 9, "bold"),
            fg=self.FG_WHITE,
            bg=self.BG_CARD
        ).pack(side="left", padx=12)

        self.entry_rem_text = tk.Entry(
            add_box,
            font=(self.UI_FAMILY, 10),
            bg="#13171f",
            fg=self.FG_WHITE,
            bd=1,
            relief="solid"
        )
        self.entry_rem_text.pack(side="left", fill="x", expand=True, padx=6, pady=8)
        self.attach_entry_context_menu(self.entry_rem_text)

        tk.Label(
            add_box,
            text="Время (19:00 / каждый день в 10:00 / каждые 2 ч):",
            font=(self.UI_FAMILY, 9, "bold"),
            fg=self.FG_WHITE,
            bg=self.BG_CARD
        ).pack(side="left", padx=12)

        self.entry_rem_time = tk.Entry(
            add_box,
            font=(self.UI_FAMILY, 10),
            bg="#13171f",
            fg=self.FG_WHITE,
            bd=1,
            relief="solid",
            width=22
        )
        self.entry_rem_time.pack(side="left", padx=6, pady=8)
        self.attach_entry_context_menu(self.entry_rem_time)

        btn_add = tk.Button(
            add_box,
            text="Установить",
            font=(self.UI_FAMILY, 9, "bold"),
            bg=self.ACCENT_PURPLE,
            fg=self.FG_WHITE,
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self.ui_create_reminder
        )
        btn_add.pack(side="left", padx=12)
        _bind_hover(btn_add, self.ACCENT_PURPLE, "#b78bf9")

        # Контейнер списка + панель пагинации
        self.rems_list_frame = tk.Frame(self, bg=self.BG_CARD, bd=1, relief="solid")
        self.rems_list_frame.pack(fill="both", expand=True)

        self.pagination_bar = PaginationBar(self, bg=self.BG_MAIN)
        self.pagination_bar.pack(fill="x", pady=(8, 0))

        self.paged_controller = PagedListController[Dict[str, Any]](
            content_frame=self.rems_list_frame,
            pagination_bar=self.pagination_bar,
            render_item=self._render_reminder_item,
            filter_fn=self._filter_reminder,
            page_size=8,
            empty_text="Напоминаний нет.",
            no_results_text="Напоминания не найдены.",
            empty_bg=self.BG_CARD,
            empty_fg=self.FG_MUTED,
        )

        self.refresh()

    def _filter_reminder(self, reminder: Dict[str, Any], query: str) -> bool:
        """Предикат фильтрации напоминаний по тексту, времени или номеру."""
        q = query.strip().lower()
        if not q:
            return True
        clean_q = q.lstrip("#")
        text = str(reminder.get("text", "")).lower()
        remind_at = str(reminder.get("remind_at", "")).lower()
        rem_id = str(reminder.get("id", ""))
        return (
            q in text
            or q in remind_at
            or clean_q == rem_id
            or f"#{rem_id}" == q
        )

    def _on_search_changed(self) -> None:
        """Обработка ввода в строку поиска напоминаний."""
        if not self.paged_controller:
            return
        query = self.entry_rem_search.get().strip() if self.entry_rem_search else ""
        self.paged_controller.set_filter(query)

    def _render_reminder_item(self, parent: tk.Widget, r: Dict[str, Any]) -> None:
        """Отрисовка одной строки напоминания."""
        from tools.datetime_utils import format_repeat_rule

        row = tk.Frame(parent, bg="#13171f", bd=1, relief="solid")
        row.pack(fill="x", padx=16, pady=4)

        icon = "🔔" if not r.get("triggered") else "✔"
        tk.Label(
            row,
            text=icon,
            font=(self.UI_FAMILY, 11),
            fg=self.ACCENT_PURPLE,
            bg="#13171f"
        ).pack(side="left", padx=12, pady=8)

        lbl_rem = tk.Label(
            row,
            text=f"#{r['id']} {r['text']}",
            font=(self.UI_FAMILY, 10),
            fg=self.FG_WHITE,
            bg="#13171f"
        )
        lbl_rem.pack(side="left", padx=4)
        self.attach_widget_copy_menu(row, lambda text=r["text"]: text, label="Копировать напоминание")
        self.attach_widget_copy_menu(lbl_rem, lambda text=r["text"]: text, label="Копировать напоминание")

        repeat_val = r.get("repeat")
        if repeat_val:
            rep_text = format_repeat_rule(repeat_val)
            tk.Label(
                row,
                text=f"🔁 {rep_text}",
                font=(self.UI_FAMILY, 9, "italic"),
                fg="#a78bfa",
                bg="#13171f"
            ).pack(side="left", padx=8)

        btn_del = tk.Button(
            row,
            text="✕",
            font=(self.UI_FAMILY, 9),
            fg=self.ACCENT_RED,
            bg="#13171f",
            bd=0,
            cursor="hand2",
            command=lambda rid=r["id"]: self.ui_delete_reminder(rid)
        )
        btn_del.pack(side="right", padx=8)

        btn_done = tk.Button(
            row,
            text="✓",
            font=(self.UI_FAMILY, 9, "bold"),
            fg=self.ACCENT_GREEN,
            bg="#13171f",
            bd=0,
            cursor="hand2",
            command=lambda rid=r["id"]: self.ui_complete_reminder(rid)
        )
        btn_done.pack(side="right", padx=4)

        tk.Label(
            row,
            text=f"Время: {r['remind_at']}",
            font=(self.MONO_FAMILY, 9),
            fg=self.ACCENT_CYAN,
            bg="#13171f"
        ).pack(side="right", padx=12)

    def ui_create_reminder(self) -> None:
        """Создание нового напоминания."""
        if not self.entry_rem_text or not self.entry_rem_time:
            return
        txt = self.entry_rem_text.get().strip()
        tm = self.entry_rem_time.get().strip()
        if txt and tm and self.household:
            res = self.household.create_reminder(txt, tm)
            if isinstance(res, dict) and res.get("success") is False:
                messagebox.showwarning("Напоминание", res.get("error", "Не удалось создать напоминание."))
                return
            self.entry_rem_text.delete(0, tk.END)
            self.entry_rem_time.delete(0, tk.END)
            self.refresh()

    def ui_check_reminders(self) -> None:
        """Проверка наступивших напоминаний."""
        if self.household:
            res = self.household.check_due_reminders()
            messagebox.showinfo("Напоминания", res["message"])
            self.refresh()

    def refresh(self) -> None:
        """Реактивное обновление списка напоминаний."""
        if not self.rems_list_frame or not self.rems_list_frame.winfo_exists():
            return

        if not self.household:
            for w in self.rems_list_frame.winfo_children():
                w.destroy()
            tk.Label(
                self.rems_list_frame,
                text="Сервис напоминаний недоступен.",
                font=(self.UI_FAMILY, 11),
                fg=self.FG_MUTED,
                bg=self.BG_CARD
            ).pack(pady=40)
            if self.pagination_bar and self.paged_controller:
                self.pagination_bar.update_state(self.paged_controller.model)
            return

        rems = self.household.list_reminders(include_triggered=True)["reminders"]
        query = self.entry_rem_search.get().strip() if self.entry_rem_search else ""
        if self.paged_controller:
            self.paged_controller.model.set_filter(query)
            self.paged_controller.set_items(list(reversed(rems)))

    def ui_complete_reminder(self, reminder_id: Any) -> None:
        """Отметка выполнения напоминания."""
        if self.household:
            self.household.complete_reminder(reminder_id)
            self.refresh()

    def ui_delete_reminder(self, reminder_id: Any) -> None:
        """Удаление напоминания с подтверждением пользователя."""
        if messagebox.askyesno("Подтверждение", f"Удалить напоминание #{reminder_id}?"):
            if self.household:
                self.household.delete_reminder(reminder_id)
                self.refresh()

