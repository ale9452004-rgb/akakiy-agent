"""
Миксин навигации и контроллеров модульных экранов (Views) для AkakiyGUI.
"""

import sys

from ui.views import (
    HomeView,
    ChatView,
    TasksView,
    RemindersView,
    NotesView,
    ListsView,
    MemoryView,
    SettingsView,
)


class GuiViewsMixin:
    """Миксин переключения экранов Workspace и тонких делегатов действий для каждого View."""

    def _switch_section(self, code: str):
        self.current_section = code

        for c, btn in self.nav_buttons.items():
            if c == code:
                btn.config(bg=self.BG_ACTIVE, fg=self.ACCENT_CYAN, font=self.FONT_HEADING)
            else:
                btn.config(bg=self.BG_PANEL, fg=self.FG_MUTED, font=self.FONT_BODY)

        for child in self.workspace.winfo_children():
            child.destroy()

        renderers = {
            "home": self._render_home_view,
            "chat": self._render_chat_view,
            "tasks": self._render_tasks_view,
            "reminders": self._render_reminders_view,
            "notes": self._render_notes_view,
            "lists": self._render_lists_view,
            "memory": self._render_memory_view,
            "settings": self._render_settings_view,
        }
        renderer = renderers.get(code)
        if renderer:
            renderer()

    def _render_home_view(self):
        self.home_view = HomeView(self.workspace, shell=self)
        self.home_view.pack(fill="both", expand=True)
        if hasattr(self.home_view, "neural_core") and self.home_view.neural_core:
            self.neural_core = self.home_view.neural_core

    def _quick_complete_task(self, task_id: int):
        if hasattr(self, "home_view") and self.home_view:
            return self.home_view.quick_complete_task(task_id)
        if self.household:
            self.household.complete_task(task_id)

    def _render_chat_view(self):
        self.chat_view = ChatView(self.workspace, shell=self)
        self.chat_view.pack(fill="both", expand=True)
        self.chat_text = self.chat_view.chat_text
        self.log_text = self.chat_view.log_text

    def _render_tasks_view(self):
        self.tasks_view = TasksView(self.workspace, shell=self)
        self.tasks_view.pack(fill="both", expand=True)
        self.entry_task = self.tasks_view.entry_task
        self.entry_task_search = getattr(self.tasks_view, "entry_task_search", None)
        self.tasks_list_frame = self.tasks_view.tasks_list_frame

    def _ui_create_task(self):
        if hasattr(self, "tasks_view") and self.tasks_view:
            return self.tasks_view.ui_create_task()

    def _ui_toggle_task(self, task_id):
        if hasattr(self, "tasks_view") and self.tasks_view:
            return self.tasks_view.ui_toggle_task(task_id)

    def _ui_delete_task(self, task_id):
        if hasattr(self, "tasks_view") and self.tasks_view:
            return self.tasks_view.ui_delete_task(task_id)

    def _ui_clear_all_tasks(self):
        if hasattr(self, "tasks_view") and self.tasks_view:
            return self.tasks_view.ui_clear_all_tasks()
        if self.household:
            return self.household.clear_tasks()

    def _refresh_tasks_list(self):
        if hasattr(self, "tasks_view") and self.tasks_view:
            return self.tasks_view.refresh()

    def _render_reminders_view(self):
        self.reminders_view = RemindersView(self.workspace, shell=self)
        self.reminders_view.pack(fill="both", expand=True)
        self.entry_rem_text = self.reminders_view.entry_rem_text
        self.entry_rem_time = self.reminders_view.entry_rem_time
        self.rems_list_frame = self.reminders_view.rems_list_frame

    def _ui_create_reminder(self):
        if hasattr(self, "reminders_view") and self.reminders_view:
            return self.reminders_view.ui_create_reminder()

    def _ui_check_reminders(self):
        if hasattr(self, "reminders_view") and self.reminders_view:
            return self.reminders_view.ui_check_reminders()

    def _ui_delete_reminder(self, reminder_id):
        if hasattr(self, "reminders_view") and self.reminders_view:
            return self.reminders_view.ui_delete_reminder(reminder_id)

    def _refresh_reminders_list(self):
        if hasattr(self, "reminders_view") and self.reminders_view:
            return self.reminders_view.refresh()

    def _render_notes_view(self):
        self.notes_view = NotesView(self.workspace, shell=self)
        self.notes_view.pack(fill="both", expand=True)
        self.entry_note_search = self.notes_view.entry_note_search
        self.entry_note_title = self.notes_view.entry_note_title
        self.entry_note_content = self.notes_view.entry_note_content
        self.notes_list_frame = self.notes_view.notes_list_frame

    def _ui_create_note(self):
        if hasattr(self, "notes_view") and self.notes_view:
            return self.notes_view.ui_create_note()

    def _ui_delete_note(self, note_id):
        if hasattr(self, "notes_view") and self.notes_view:
            return self.notes_view.ui_delete_note(note_id)

    def _ui_clear_all_notes(self):
        if hasattr(self, "notes_view") and self.notes_view:
            return self.notes_view.ui_clear_all_notes()
        if self.household:
            return self.household.clear_notes()

    def _refresh_notes_list(self):
        if hasattr(self, "notes_view") and self.notes_view:
            return self.notes_view.refresh()

    def _render_lists_view(self):
        self.lists_view = ListsView(self.workspace, shell=self)
        self.lists_view.pack(fill="both", expand=True)
        self.entry_new_list = self.lists_view.entry_new_list
        self.list_names_box = self.lists_view.list_names_box
        self.list_items_box = self.lists_view.list_items_box
        self.current_selected_list = self.lists_view.current_selected_list

    @property
    def entry_item_text(self):
        if hasattr(self, "lists_view") and self.lists_view and hasattr(self.lists_view, "entry_item_text"):
            return self.lists_view.entry_item_text
        return getattr(self, "_entry_item_text", None)

    @entry_item_text.setter
    def entry_item_text(self, val):
        self._entry_item_text = val
        if hasattr(self, "lists_view") and self.lists_view:
            self.lists_view.entry_item_text = val

    def _refresh_lists_menu(self):
        if hasattr(self, "lists_view") and self.lists_view:
            return self.lists_view.refresh()

    def _select_list(self, name: str):
        if hasattr(self, "lists_view") and self.lists_view:
            res = self.lists_view.select_list(name)
            self.current_selected_list = self.lists_view.current_selected_list
            return res

    def _render_selected_list_items(self, list_name: str):
        if hasattr(self, "lists_view") and self.lists_view:
            res = self.lists_view.render_selected_list_items(list_name)
            self.current_selected_list = self.lists_view.current_selected_list
            return res

    def _ui_create_list(self):
        if hasattr(self, "lists_view") and self.lists_view:
            res = self.lists_view.ui_create_list()
            self.current_selected_list = self.lists_view.current_selected_list
            return res

    def _ui_add_item(self, list_name: str):
        if hasattr(self, "lists_view") and self.lists_view:
            return self.lists_view.ui_add_item(list_name)

    def _ui_toggle_item(self, list_name: str, item_id: int):
        if hasattr(self, "lists_view") and self.lists_view:
            return self.lists_view.ui_toggle_item(list_name, item_id)

    def _ui_delete_item(self, list_name: str, item_id: int):
        if hasattr(self, "lists_view") and self.lists_view:
            return self.lists_view.ui_delete_item(list_name, item_id)

    def _ui_delete_entire_list(self, list_name: str):
        if hasattr(self, "lists_view") and self.lists_view:
            res = self.lists_view.ui_delete_entire_list(list_name)
            self.current_selected_list = self.lists_view.current_selected_list
            return res

    def _render_memory_view(self):
        self.memory_view = MemoryView(self.workspace, shell=self)
        self.memory_view.pack(fill="both", expand=True)
        self.entry_mem = self.memory_view.entry_mem
        self.mem_list_frame = self.memory_view.mem_list_frame

    def _ui_remember(self):
        if hasattr(self, "memory_view") and self.memory_view:
            return self.memory_view.ui_remember()

    def _refresh_memory_list(self):
        if hasattr(self, "memory_view") and self.memory_view:
            return self.memory_view.refresh()

    def _ui_forget(self, mem_id):
        if hasattr(self, "memory_view") and self.memory_view:
            return self.memory_view.ui_forget(mem_id)

    def _render_settings_view(self):
        self.settings_view = SettingsView(self.workspace, shell=self)
        self.settings_view.pack(fill="both", expand=True)
        self.lbl_val_res = self.settings_view.lbl_val_res
        self.lbl_backup_res = getattr(self.settings_view, "lbl_backup_res", None)

    def _ui_run_validation(self):
        if hasattr(self, "settings_view") and self.settings_view:
            gui_mod = sys.modules.get(self.__class__.__module__)
            val_fn = getattr(gui_mod, "validate_project", None) if gui_mod else None
            if val_fn is None:
                from tools.validation import validate_project as val_fn
            res = self.settings_view.ui_run_validation(val_func=val_fn)
            self.lbl_val_res = self.settings_view.lbl_val_res
            return res

    def _ui_export_data(self):
        if hasattr(self, "settings_view") and self.settings_view:
            return self.settings_view.ui_export_data()

    def _ui_import_data(self):
        if hasattr(self, "settings_view") and self.settings_view:
            return self.settings_view.ui_import_data()
