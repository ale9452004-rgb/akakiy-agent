"""
Модульный экран чата и логов (ChatView) для Desktop Hub Акакия 2.0.
"""

import time
import tkinter as tk
from typing import Any, Dict, List, Optional, Tuple

from ui.clipboard import attach_text_copy_handler, copy_to_clipboard
from ui.views.base import BaseView, _bind_hover


class ChatView(BaseView):
    """
    Экран интерактивного диалога с ассистентом (Chat) и системного лога.
    Обеспечивает отображение переписки, подсветку сообщений, вывод системных логов инструментов
    и очистку сессии.
    """

    def __init__(self, master: tk.Widget, shell: Any = None, **kwargs):
        super().__init__(master, shell=shell, **kwargs)
        self.chat_text: tk.Text = None
        self.log_text: tk.Text = None
        self.chips_frame: tk.Frame = None
        self._suggestion_chips: List[Tuple[str, str]] = []
        self._local_chat_messages: List[Tuple[str, str, str]] = []
        self._local_log_messages: List[Tuple[str, str, str]] = []
        self._message_records: List[Dict[str, Any]] = []
        self.render()

    @property
    def chat_messages(self) -> List[Tuple[str, str, str]]:
        if self.shell and hasattr(self.shell, "chat_messages"):
            return self.shell.chat_messages
        return self._local_chat_messages

    @property
    def log_messages(self) -> List[Tuple[str, str, str]]:
        if self.shell and hasattr(self.shell, "log_messages"):
            return self.shell.log_messages
        return self._local_log_messages

    def render(self) -> None:
        """Построение двухколоночного интерфейса диалога и системного лога."""
        for w in self.winfo_children():
            w.destroy()

        self._message_records.clear()
        chat_split = tk.Frame(self, bg=self.BG_MAIN)
        chat_split.pack(fill="both", expand=True)

        # Левая колонка: Лента диалога
        left_chat = tk.Frame(chat_split, bg=self.BG_CARD, bd=1, relief="solid")
        left_chat.pack(side="left", fill="both", expand=True, padx=(0, 14))

        chat_header = tk.Frame(left_chat, bg=self.BG_CARD)
        chat_header.pack(fill="x", padx=16, pady=12)

        tk.Label(
            chat_header,
            text="ДИАЛОГ С АКАКИЕМ",
            font=(self.DISPLAY_FAMILY, 11, "bold"),
            fg=self.FG_WHITE,
            bg=self.BG_CARD
        ).pack(side="left")

        btn_clear = tk.Button(
            chat_header,
            text="Очистить",
            font=self.FONT_CAPTION,
            fg=self.FG_MUTED,
            bg="#21262d",
            bd=0,
            cursor="hand2",
            command=self.clear_chat
        )
        btn_clear.pack(side="right")
        _bind_hover(btn_clear, "#21262d", "#30363d")

        self.chat_text = tk.Text(
            left_chat,
            bg="#0d1117",
            fg=self.FG_MAIN,
            font=(self.UI_FAMILY, 10),
            wrap="word",
            bd=0,
            padx=14,
            pady=14
        )
        self.chat_text.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        # Теги для подсветки сообщений
        self.chat_text.tag_config("user_title", foreground=self.ACCENT_CYAN, font=(self.UI_FAMILY, 9, "bold"))
        self.chat_text.tag_config("akakiy_title", foreground=self.ACCENT_GREEN, font=(self.UI_FAMILY, 9, "bold"))
        self.chat_text.tag_config("domain_badge", foreground=self.ACCENT_PURPLE, font=(self.UI_FAMILY, 9, "bold"))
        self.chat_text.tag_config("time", foreground=self.FG_DIM, font=self.FONT_CAPTION)
        self.chat_text.tag_config("user_body", foreground=self.FG_WHITE)
        self.chat_text.tag_config("akakiy_body", foreground=self.FG_MAIN)
        self.chat_text.tag_config("artifact", foreground=self.ACCENT_CYAN, font=(self.MONO_FAMILY, 9))
        self.chat_text.tag_config("div", foreground=self.BORDER_COL)

        # Панель быстрых кликабельных чипсов-подсказок под чатом
        self.chips_frame = tk.Frame(left_chat, bg=self.BG_CARD)
        self.chips_frame.pack(fill="x", padx=12, pady=(0, 10))
        from ui.ux_extras import DEFAULT_SUGGESTION_CHIPS
        if not self._suggestion_chips:
            self._suggestion_chips = list(DEFAULT_SUGGESTION_CHIPS)
        self.set_suggestions(self._suggestion_chips)

        # Правая колонка: Лог инструментов и процессов
        right_log = tk.Frame(chat_split, bg=self.BG_CARD, bd=1, relief="solid", width=380)
        right_log.pack(side="right", fill="both")
        right_log.pack_propagate(False)

        tk.Label(
            right_log,
            text="СИСТЕМНЫЙ ЛОГ И ИНСТРУМЕНТЫ",
            font=self.FONT_HEADING,
            fg=self.FG_MUTED,
            bg=self.BG_CARD
        ).pack(anchor="w", padx=16, pady=12)

        self.log_text = tk.Text(
            right_log,
            bg="#0d1117",
            fg=self.FG_MUTED,
            font=self.FONT_MONO,
            wrap="word",
            bd=0,
            padx=10,
            pady=10
        )
        self.log_text.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.log_text.tag_config("info", foreground=self.ACCENT_CYAN)
        self.log_text.tag_config("tool", foreground=self.ACCENT_PURPLE)
        self.log_text.tag_config("agent", foreground=self.ACCENT_PURPLE, font=(self.MONO_FAMILY, 9, "bold"))
        self.log_text.tag_config("step", foreground=self.ACCENT_BLUE)
        self.log_text.tag_config("done", foreground=self.ACCENT_GREEN)
        self.log_text.tag_config("err", foreground=self.ACCENT_RED)

        # Подключение обработчиков выделения, копирования (Ctrl+C) и контекстного меню
        attach_text_copy_handler(self.chat_text, get_message_fallback=self._get_chat_message_fallback)
        attach_text_copy_handler(self.log_text, get_message_fallback=self._get_log_line_fallback)

        # Синхронизация виджетов с Shell
        if self.shell:
            self.shell.chat_text = self.chat_text
            self.shell.log_text = self.log_text

        # Восстановление сохранённых сообщений сессии
        if not self.chat_messages:
            self.append_chat("Акакий", "Привет! Чем я могу помочь? Задавай вопросы, управляй делами или работай с проектом.")
        else:
            for item in list(self.chat_messages):
                author = item[0]
                message = item[1]
                t_str = item[2]
                artifacts = item[3] if len(item) > 3 else None
                domain_badge = item[4] if len(item) > 4 else None
                self.insert_chat_ui(author, message, t_str, artifacts=artifacts, domain_badge=domain_badge)

        for prefix, text, t_str in list(self.log_messages):
            self.insert_log_ui(prefix, text, t_str)

    def insert_chat_ui(self, author: str, message: str, t_str: str, artifacts: Optional[List[Any]] = None, domain_badge: Optional[str] = None) -> None:
        """Вставка отформатированного сообщения в ленту чата с поддержкой артефактов и бейджа домена."""
        if not self.chat_text or not self.chat_text.winfo_exists():
            return
        msg_idx = len(self._message_records)
        msg_tag = f"msg_{msg_idx}"
        body_tag = f"msg_body_{msg_idx}"
        self._message_records.append({
            "idx": msg_idx,
            "tag": msg_tag,
            "body_tag": body_tag,
            "author": author,
            "message": message,
            "time": t_str,
            "domain_badge": domain_badge
        })

        self.chat_text.insert(tk.END, "\n", (msg_tag,))
        author_upper = author.upper()
        if "ВЫ" in author_upper:
            self.chat_text.insert(tk.END, f"● {author_upper}  ", ("user_title", msg_tag))
            self.chat_text.insert(tk.END, f"[{t_str}]\n", ("time", msg_tag))
            self.chat_text.insert(tk.END, f"{message}\n", ("user_body", msg_tag, body_tag))
        else:
            self.chat_text.insert(tk.END, f"● {author_upper}  ", ("akakiy_title", msg_tag))
            if domain_badge:
                self.chat_text.insert(tk.END, f"[{domain_badge}]  ", ("domain_badge", msg_tag))
            self.chat_text.insert(tk.END, f"[{t_str}]\n", ("time", msg_tag))
            if "\n\n✦" in message:
                parts = message.split("\n\n✦", 1)
                self.chat_text.insert(tk.END, f"{parts[0]}\n", ("akakiy_body", msg_tag, body_tag))
                self.chat_text.insert(tk.END, f"\n✦{parts[1]}\n", ("artifact", msg_tag, body_tag))
            else:
                self.chat_text.insert(tk.END, f"{message}\n", ("akakiy_body", msg_tag, body_tag))

        # Встраивание интерактивных карточек артефактов (включая IMAGE с preview)
        if artifacts:
            from ui.artifact_card import create_artifact_card
            edit_cb = None
            if self.shell and callable(getattr(self.shell, "select_image_for_edit", None)):
                edit_cb = self.shell.select_image_for_edit
            for art in artifacts:
                try:
                    card = create_artifact_card(self.chat_text, art, compact=False, on_edit=edit_cb)
                    self.chat_text.insert(tk.END, "\n", (msg_tag,))
                    self.chat_text.window_create(tk.END, window=card)
                    self.chat_text.insert(tk.END, "\n", (msg_tag,))
                except Exception:
                    pass

        self.chat_text.insert(tk.END, "─" * 48 + "\n", ("div", msg_tag))
        self.chat_text.see(tk.END)

    def append_chat(self, author: str, message: str, artifacts: Optional[List[Any]] = None, domain_badge: Optional[str] = None) -> None:
        """Добавление сообщения в историю и отображение в интерфейсе."""
        t_str = time.strftime("%H:%M:%S")
        self.chat_messages.append((author, message, t_str, artifacts or [], domain_badge))
        self.insert_chat_ui(author, message, t_str, artifacts=artifacts, domain_badge=domain_badge)

    def insert_log_ui(self, prefix: str, text: str, t_str: str) -> None:
        """Вставка строки лога в системную панель."""
        if not self.log_text or not self.log_text.winfo_exists():
            return
        tag = "info"
        if prefix == "TOOL":
            tag = "tool"
        elif prefix == "AGENT":
            tag = "agent"
        elif prefix == "STEP":
            tag = "step"
        elif prefix in ("DONE", "OK"):
            tag = "done"
        elif prefix in ("ERR", "FAIL"):
            tag = "err"
        self.log_text.insert(tk.END, f"[{t_str}] [{prefix}] {text}\n", tag)
        self.log_text.see(tk.END)

    def append_log(self, prefix: str, text: str) -> None:
        """Добавление записи лога в историю и отображение в интерфейсе."""
        t_str = time.strftime("%H:%M:%S")
        self.log_messages.append((prefix, text, t_str))
        self.insert_log_ui(prefix, text, t_str)

    def clear_chat(self) -> None:
        """Очистка диалога, системного лога и контекстной истории агента."""
        self.chat_messages.clear()
        self.log_messages.clear()
        self._message_records.clear()
        if self.chat_text and self.chat_text.winfo_exists():
            self.chat_text.delete("1.0", tk.END)
        if self.log_text and self.log_text.winfo_exists():
            self.log_text.delete("1.0", tk.END)
        if self.agent and hasattr(self.agent, "context_mgr") and hasattr(self.agent.context_mgr, "clear_history"):
            self.agent.context_mgr.clear_history()

    def _get_chat_message_fallback(self, text_widget: tk.Text, index: str) -> str:
        """Извлечение полного текста сообщения по позиции курсора или клика."""
        if not self._message_records:
            return ""

        # Проверяем теги непосредственно под индексом
        try:
            tags = text_widget.tag_names(index)
        except Exception:
            tags = ()

        for t in tags:
            if t.startswith("msg_") and not t.startswith("msg_body_"):
                try:
                    idx = int(t.split("_")[1])
                    if 0 <= idx < len(self._message_records):
                        return self._message_records[idx]["message"]
                except Exception:
                    pass

        # Если кликнули на границу строки, проверяем соседний символ слева
        try:
            prev_tags = text_widget.tag_names(f"{index}-1c")
            for t in prev_tags:
                if t.startswith("msg_") and not t.startswith("msg_body_"):
                    idx = int(t.split("_")[1])
                    if 0 <= idx < len(self._message_records):
                        return self._message_records[idx]["message"]
        except Exception:
            pass

        # Fallback: ближайшее сообщение выше по тексту
        try:
            line_num = int(str(index).split(".")[0])
            for l in range(line_num, 0, -1):
                line_tags = text_widget.tag_names(f"{l}.0")
                for t in line_tags:
                    if t.startswith("msg_") and not t.startswith("msg_body_"):
                        idx = int(t.split("_")[1])
                        if 0 <= idx < len(self._message_records):
                            return self._message_records[idx]["message"]
        except Exception:
            pass

        return self._message_records[-1]["message"] if self._message_records else ""

    def _get_log_line_fallback(self, text_widget: tk.Text, index: str) -> str:
        """Извлечение полной строки лога по позиции курсора или клика."""
        try:
            line_idx = str(index).split(".")[0]
            return text_widget.get(f"{line_idx}.0", f"{line_idx}.end").strip()
        except Exception:
            return ""

    def set_suggestions(self, chips: List[Tuple[str, str]]) -> None:
        """Обновляет панель кликабельных подсказок внизу экрана чата."""
        self._suggestion_chips = list(chips or [])
        if not self.chips_frame or not self.chips_frame.winfo_exists():
            return
        for child in self.chips_frame.winfo_children():
            child.destroy()
        for label, prompt in self._suggestion_chips[:5]:
            btn = tk.Button(
                self.chips_frame,
                text=label,
                font=self.FONT_CAPTION,
                fg=self.ACCENT_CYAN,
                bg="#131c2e",
                activeforeground=self.FG_WHITE,
                activebackground=self.ACCENT_BLUE,
                bd=0,
                highlightthickness=1,
                highlightbackground=self.BORDER_LIGHT,
                padx=10,
                pady=3,
                cursor="hand2",
                command=lambda p=prompt: self._on_chip_click(p),
            )
            btn.pack(side="left", padx=(0, 6))
            _bind_hover(btn, "#131c2e", "#1e293b", self.ACCENT_CYAN, self.FG_WHITE)

    def _on_chip_click(self, prompt: str) -> None:
        if self.shell and callable(getattr(self.shell, "submit_command_text", None)):
            self.shell.submit_command_text(prompt)

    def refresh(self) -> None:
        """Реактивное обновление ленты чата (контракт BaseView)."""
        pass
