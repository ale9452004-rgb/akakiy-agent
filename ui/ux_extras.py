"""
Компоненты Desktop Hub UX 2.5 (Этап 49):
- Каталог и фильтрация Ctrl+K палитры команд (CommandPaletteDialog);
- Выпадающее меню `/` слэш-команд в Command Bar (SlashCommandMenu);
- Извлечение изображения из буфера обмена для Ctrl+V (save_clipboard_image);
- Компактный Pomodoro-таймер для Topbar (PomodoroWidget);
- Контекстные подсказки-чипсы для ChatView (DEFAULT_SUGGESTION_CHIPS, suggest_followups).
"""

from __future__ import annotations

import os
from pathlib import Path
import time
import tkinter as tk
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from PIL import Image, ImageGrab

CLIPBOARD_DIR = Path("data/generated/clipboard")

SLASH_COMMANDS: List[Dict[str, str]] = [
    {"cmd": "/help", "desc": "Справка по возможностям Акакия", "insert": ":help"},
    {"cmd": "/briefing", "desc": "Утренняя сводка дел и напоминаний", "insert": "сводка дня"},
    {"cmd": "/tasks", "desc": "Перейти к задачам", "action": "nav:tasks"},
    {"cmd": "/screenshot", "desc": "Сделать скриншот экрана", "insert": "сделай скриншот"},
    {"cmd": "/status", "desc": "Состояние CPU, RAM и диска", "insert": "статус системы"},
    {"cmd": "/quiz", "desc": "Создать интерактивную HTML-викторину", "insert": "создай викторину по python"},
    {"cmd": "/flashcards", "desc": "Создать HTML флэш-карточки", "insert": "сделай флэш-карточки по английскому"},
    {"cmd": "/pomodoro", "desc": "Запустить или открыть Pomodoro", "action": "pomodoro:toggle"},
    {"cmd": "/calc", "desc": "Безопасный математический расчёт", "insert": "посчитай "},
    {"cmd": "/expenses", "desc": "Показать статистику расходов", "insert": "покажи расходы"},
    {"cmd": "/sort", "desc": "Сортировка файлов в папке", "insert": "отсортируй папку "},
    {"cmd": "/voice_rec", "desc": "Начать запись с микрофона", "insert": "запиши голос"},
    {"cmd": "/settings", "desc": "Открыть настройки и Cloud LLM", "action": "nav:settings"},
]

PALETTE_ACTIONS: List[Dict[str, str]] = [
    {"label": "Перейти: Главная", "kind": "nav", "target": "home", "keywords": "home главная дашборд"},
    {"label": "Перейти: Чат и логи", "kind": "nav", "target": "chat", "keywords": "chat чат лог диалог"},
    {"label": "Перейти: Задачи", "kind": "nav", "target": "tasks", "keywords": "tasks задачи"},
    {"label": "Перейти: Напоминания", "kind": "nav", "target": "reminders", "keywords": "reminders напоминания"},
    {"label": "Перейти: Заметки", "kind": "nav", "target": "notes", "keywords": "notes заметки"},
    {"label": "Перейти: Списки", "kind": "nav", "target": "lists", "keywords": "lists списки"},
    {"label": "Перейти: Память", "kind": "nav", "target": "memory", "keywords": "memory память"},
    {"label": "Перейти: Настройки (Cloud LLM)", "kind": "nav", "target": "settings", "keywords": "settings настройки cloud llm dpapi"},
    {"label": "Действие: Старт/Пауза Pomodoro", "kind": "pomodoro", "target": "toggle", "keywords": "pomodoro таймер фокус"},
    {"label": "Действие: Сделать скриншот экрана", "kind": "prompt", "target": "сделай скриншот", "keywords": "screenshot скриншот экран"},
    {"label": "Действие: Сводка дня", "kind": "prompt", "target": "сводка дня", "keywords": "briefing сводка утро"},
    {"label": "Действие: Выгрузить модели VRAM", "kind": "power_off", "target": "power_off", "keywords": "vram ollama comfyui выгрузить модели"},
]

DEFAULT_SUGGESTION_CHIPS: List[Tuple[str, str]] = [
    ("Сводка дня", "сводка дня"),
    ("Скриншот", "сделай скриншот"),
    ("Статус ПК", "статус системы"),
    ("Викторина Python", "создай викторину по python"),
    ("Расходы", "покажи расходы"),
]


def filter_slash_commands(prefix: str) -> List[Dict[str, str]]:
    """Фильтрует слэш-команды по началу ввода ('/...')."""
    q = str(prefix or "").strip().lower()
    if not q.startswith("/"):
        return []
    if q == "/":
        return list(SLASH_COMMANDS)
    return [
        item for item in SLASH_COMMANDS
        if q in item["cmd"].lower() or q.lstrip("/") in item["desc"].lower()
    ]


def filter_palette_actions(query: str) -> List[Dict[str, str]]:
    """Фильтрует пункты Ctrl+K палитры по подстроке в названии и ключевых словах."""
    q = str(query or "").strip().lower()
    if not q:
        return list(PALETTE_ACTIONS)
    return [
        item for item in PALETTE_ACTIONS
        if q in item["label"].lower() or q in item["keywords"].lower()
    ]


def suggest_followups(resp_payload: Optional[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """Подбирает 3-5 контекстных чипсов-подсказок по типу ответа агента."""
    if not isinstance(resp_payload, dict):
        return list(DEFAULT_SUGGESTION_CHIPS)
    r_type = str(resp_payload.get("type") or "").lower()
    tool = str(resp_payload.get("tool") or "").lower()
    if r_type == "image" or tool in ("generate_image", "edit_image", "take_screenshot"):
        return [
            ("Опиши картинку (Vision)", "опиши что на картинке"),
            ("Сделай ч/б", "сделай изображение черно-белым"),
            ("Поверни на 90°", "поверни картинку на 90 градусов"),
            ("Убери EXIF", "удали exif данные"),
        ]
    if r_type == "web_artifact":
        return [
            ("Сделай ещё карточки", "сделай флэш-карточки по python"),
            ("HTML Калькулятор", "создай интерактивный калькулятор"),
            ("Сводка дня", "сводка дня"),
        ]
    return list(DEFAULT_SUGGESTION_CHIPS)


def save_clipboard_image(
    grab_fn: Optional[Callable[[], Any]] = None,
    output_dir: Optional[Union[str, Path]] = None,
) -> Optional[Path]:
    """
    Проверяет буфер обмена на наличие изображения (PIL Image или список путей к PNG/JPG/WEBP).
    Сохраняет нормализованный PNG в output_dir и возвращает Path или None, если в буфере текст/пусто.
    """
    fn = grab_fn or ImageGrab.grabclipboard
    try:
        clip_data = fn()
    except Exception:
        return None

    img_obj: Optional[Image.Image] = None
    if isinstance(clip_data, Image.Image):
        img_obj = clip_data
    elif isinstance(clip_data, (list, tuple)) and clip_data:
        first = Path(str(clip_data[0]))
        if first.is_file() and first.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            try:
                with Image.open(first) as opened:
                    img_obj = opened.copy()
            except Exception:
                return None

    if img_obj is None:
        return None

    dest_dir = Path(output_dir) if output_dir else CLIPBOARD_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"clipboard_{int(time.time() * 1000)}.png"
    img_obj.save(out_path, format="PNG")
    return out_path


class PomodoroWidget(tk.Frame):
    """Компактный интерактивный Pomodoro-таймер для Topbar."""

    def __init__(
        self,
        master: tk.Widget,
        work_minutes: int = 25,
        break_minutes: int = 5,
        on_finish: Optional[Callable[[str], None]] = None,
        bg: str = "#0d131f",
        fg: str = "#e6edf3",
        accent: str = "#d29922",
    ):
        super().__init__(master, bg=bg, highlightthickness=1, highlightbackground="#30363d")
        self.work_seconds = max(1, int(work_minutes)) * 60
        self.break_seconds = max(1, int(break_minutes)) * 60
        self.remaining_seconds = self.work_seconds
        self.mode = "work"  # work | break
        self.is_running = False
        self.on_finish = on_finish
        self._after_id: Optional[str] = None
        self._accent = accent
        self._fg = fg

        self.btn_toggle = tk.Button(
            self,
            text=self._format_label(),
            font=("Consolas", 9, "bold"),
            fg=fg,
            bg=bg,
            activeforeground=accent,
            activebackground="#161b22",
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            command=self.toggle,
        )
        self.btn_toggle.pack(side="left")

        self.btn_mode = tk.Button(
            self,
            text="↻",
            font=("Segoe UI", 9, "bold"),
            fg="#8b949e",
            bg=bg,
            activeforeground=fg,
            activebackground="#161b22",
            bd=0,
            padx=4,
            pady=2,
            cursor="hand2",
            command=self.cycle_mode,
        )
        self.btn_mode.pack(side="left")

    def _format_label(self) -> str:
        mins, secs = divmod(max(0, self.remaining_seconds), 60)
        icon = "🍅" if self.mode == "work" else "☕"
        state = "▶" if self.is_running else ""
        return f"{icon} {mins:02d}:{secs:02d}{state}"

    def _refresh_ui(self) -> None:
        try:
            if self.btn_toggle.winfo_exists():
                self.btn_toggle.config(
                    text=self._format_label(),
                    fg=(self._accent if self.is_running else self._fg),
                )
        except Exception:
            pass

    def toggle(self) -> None:
        if self.is_running:
            self.pause()
        else:
            self.start()

    def start(self) -> None:
        if self.is_running:
            return
        self.is_running = True
        self._refresh_ui()
        self._schedule_tick()

    def pause(self) -> None:
        self.is_running = False
        self.stop()
        self._refresh_ui()

    def reset(self, mode: Optional[str] = None) -> None:
        self.stop()
        self.is_running = False
        if mode in ("work", "break"):
            self.mode = mode
        self.remaining_seconds = self.work_seconds if self.mode == "work" else self.break_seconds
        self._refresh_ui()

    def cycle_mode(self) -> None:
        next_mode = "break" if self.mode == "work" else "work"
        self.reset(next_mode)

    def _schedule_tick(self) -> None:
        self.stop()
        try:
            self._after_id = self.after(1000, self._tick)
        except Exception:
            self._after_id = None

    def _tick(self) -> None:
        self._after_id = None
        if not self.is_running:
            return
        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            self._refresh_ui()
        if self.remaining_seconds <= 0:
            self.is_running = False
            self._refresh_ui()
            if callable(self.on_finish):
                try:
                    self.on_finish(self.mode)
                except Exception:
                    pass
            return
        self._schedule_tick()

    def stop(self) -> None:
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None


class CommandPaletteDialog(tk.Toplevel):
    """Быстрая палитра команд и переходов (Ctrl+K)."""

    def __init__(self, master: tk.Widget, on_execute: Callable[[Dict[str, str]], None]):
        super().__init__(master)
        self.on_execute = on_execute
        self.overrideredirect(False)
        self.title("Палитра команд (Ctrl+K)")
        self.configure(bg="#161b22")
        self.geometry("520x340")
        self.transient(master)

        self.entry = tk.Entry(
            self,
            bg="#0d1117",
            fg="#e6edf3",
            insertbackground="#58a6ff",
            font=("Segoe UI", 11),
            bd=1,
            relief="solid",
        )
        self.entry.pack(fill="x", padx=12, pady=(12, 8))

        self.listbox = tk.Listbox(
            self,
            bg="#0d1117",
            fg="#e6edf3",
            selectbackground="#1f6feb",
            selectforeground="#ffffff",
            font=("Segoe UI", 10),
            bd=0,
            highlightthickness=0,
        )
        self.listbox.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        self._filtered: List[Dict[str, str]] = []
        self._refresh_list("")

        self.entry.bind("<KeyRelease>", lambda _e: self._refresh_list(self.entry.get()))
        self.entry.bind("<Return>", lambda _e: self._trigger_selected())
        self.listbox.bind("<Return>", lambda _e: self._trigger_selected())
        self.listbox.bind("<Double-Button-1>", lambda _e: self._trigger_selected())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.entry.focus_set()

    def _refresh_list(self, query: str) -> None:
        self._filtered = filter_palette_actions(query)
        self.listbox.delete(0, tk.END)
        for item in self._filtered:
            self.listbox.insert(tk.END, item["label"])
        if self._filtered:
            self.listbox.selection_set(0)

    def _trigger_selected(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self._filtered):
            item = self._filtered[idx]
            self.destroy()
            self.on_execute(item)
