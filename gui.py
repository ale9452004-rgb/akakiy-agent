"""
Акакий 2.0 // Futuristic Desktop Hub (GUI 2.0).

Главный интерфейс локального ИИ-ассистента:
1. Главный дизайн-канвас: 1920x1280 (адаптивный, minsize 1280x800).
2. Архитектура:
   - Topbar: 80px (брендинг, часы, системные индикаторы, переключатель голоса);
   - Sidebar: 280px (Главная, Чат, Задачи, Напоминания, Заметки, Списки, Память, Настройки);
   - Main Workspace: 8 специализированных экранов;
   - Command Bar: 96px (поле «✦ Что сделать?», микрофон, отправка в Agent).
3. Neural Core (ui/neural_core.py): 3D процедурная нейросфера с 6 состояниями.
4. Прямой доступ к Household & Memory бэкенду для мгновенного отклика без LLM.
5. Интеграция с Native Tool Calling, Confirmation Dialog и VoiceService.
"""

import logging
from datetime import datetime
import math
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Dict, List, Optional, Tuple

# Добавляем корень проекта в sys.path
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

logger = logging.getLogger(__name__)

from tools.agent import Agent
from tools.dispatcher import (
    get_confirmation_details_text,
    set_action_observer,
    set_confirmation_handler
)
from tools.household import get_household_manager
from tools.image_context import DEFAULT_IMAGE_CONTEXT_PATH
from tools.memory import get_memory_manager
from tools.settings import get_app_settings
from tools.validation import validate_project
from ui.akakiy_core import AkakiyCore
from ui.neural_core import NeuralCore
from ui.cloud import AkakiyCloud
from ui.typography import typography, configure_tkinter_fonts
from voice import VoiceService, GlobalHotKeyManager
from notifications import NotificationService, ReminderMonitor
from infrastructure.ollama_manager import get_ollama_manager, OllamaManager
from infrastructure.comfyui_manager import get_comfyui_manager, ComfyUIManager
from ui.clipboard import attach_entry_context_menu
from ui.gui_views_mixin import GuiViewsMixin
from ui.work_results import build_work_result_entry


from ui.views import (
    BaseView,
    _bind_hover,
    HomeView,
    ChatView,
    TasksView,
    RemindersView,
    NotesView,
    ListsView,
    MemoryView,
    SettingsView
)


class AkakiyGUI(GuiViewsMixin):
    """
    Полноэкранный Desktop Hub Акакия 2.0.
    """

    # Базовая палитра Visual Direction 2.0 (Deep Graphite & Electric Cyan)
    BG_MAIN = "#070a0f"
    BG_PANEL = "#070a0f"
    BG_CARD = "#0c111c"
    BG_HOVER = "#0e1524"
    BG_ACTIVE = "#0f172a"
    BORDER_COL = "#131b28"
    BORDER_SUBTLE = "#141c2a"
    BORDER_LIGHT = "#1e293b"

    FG_WHITE = "#f8fafc"
    FG_MAIN = "#cbd5e1"
    FG_MUTED = "#64748b"
    FG_DIM = "#475569"

    ACCENT_BLUE = "#0284c7"
    ACCENT_CYAN = "#38bdf8"
    ACCENT_PURPLE = "#a78bfa"
    ACCENT_GREEN = "#34d399"
    ACCENT_AMBER = "#fbbf24"
    ACCENT_RED = "#fb7185"

    FONT_DISPLAY = typography.FONT_DISPLAY
    FONT_TITLE = typography.FONT_TITLE
    FONT_HEADING = typography.FONT_HEADING
    FONT_BODY = typography.FONT_BODY
    FONT_CAPTION = typography.FONT_CAPTION
    FONT_MONO = typography.FONT_MONO

    DISPLAY_FAMILY = typography.display_family
    UI_FAMILY = typography.ui_family
    MONO_FAMILY = typography.mono_family

    def __init__(self, root: tk.Tk, agent: Agent = None, household = None, memory = None, voice = None, ollama_mgr: Optional[OllamaManager] = None, comfyui_mgr: Optional[ComfyUIManager] = None):
        self.root = root
        self.ollama_mgr = ollama_mgr
        self.comfyui_mgr = comfyui_mgr if comfyui_mgr is not None else get_comfyui_manager()
        configure_tkinter_fonts(self.root, typography)
        self.root.title("АКAKИЙ 2.0 // NEURAL HUB")

        # 1. Полноэкранный канвас 1920x1280 (или адаптация к монитору)
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        target_w = min(1920, max(1280, screen_w - 40))
        target_h = min(1280, max(800, screen_h - 60))
        self.root.geometry(f"{target_w}x{target_h}+20+10")
        self.root.minsize(1240, 780)
        self.root.configure(bg=self.BG_MAIN)

        # 2. Инициализация логики и бэкенда (с поддержкой dependency injection)
        self.agent = agent if agent is not None else Agent(image_context_path=DEFAULT_IMAGE_CONTEXT_PATH, enable_llm_image_routing=True)
        self.household = household if household is not None else get_household_manager()
        self.memory = memory if memory is not None else get_memory_manager()
        self.household_mgr = self.household
        self.memory_mgr = self.memory
        self.queue = queue.Queue()
        self.confirm_event = threading.Event()
        self.confirm_result = False
        self.is_busy = False
        self.voice_enabled = False
        self.current_section = "home"
        self.current_selected_list = ""
        self.current_state = "idle"
        self.home_view = None
        self.chat_view = None
        self.tasks_view = None
        self.reminders_view = None
        self.notes_view = None
        self.lists_view = None
        self.memory_view = None
        self.settings_view = None
        self.chat_text = None
        self.log_text = None
        self.entry_task = None
        self.entry_task_search = None
        self.entry_rem_text = None
        self.entry_rem_time = None
        self.entry_note_search = None
        self.entry_note_title = None
        self.entry_note_content = None
        self.entry_new_list = None
        self._entry_item_text = None
        self.entry_mem = None
        self.lbl_val_res = None
        self.lbl_backup_res = None
        self.tasks_list_frame = None
        self.rems_list_frame = None
        self.notes_list_frame = None
        self.list_names_box = None
        self.list_items_box = None
        self.mem_list_frame = None
        self.chat_messages: List[Tuple[str, str, str]] = []  # [(author, message, time_str)]
        self.log_messages: List[Tuple[str, str, str]] = []   # [(prefix, text, time_str)]
        self.recent_work_results: list = []  # Структурированные результаты Agent/Sub-Agent/Planner/Tools
        self._last_submitted_query: str = ""
        self._active_agent_name: Optional[str] = None
        self._active_agent_step: Optional[str] = None
        self._is_closing = False
        self._clock_after_id = None
        self._poll_after_id = None
        self._success_after_id = None

        # Голосовой сервис
        if voice is not None:
            self.voice = voice
        else:
            try:
                self.voice = VoiceService(agent=self.agent, event_sink=self._on_voice_event)
            except Exception:
                self.voice = None

        # Регистрация обработчиков подтверждения и наблюдателя
        set_confirmation_handler(self._on_confirmation_requested)
        set_action_observer(self._on_action_observed)

        # Настройки приложения (персистентность в data/settings.json)
        self.settings = get_app_settings()

        # Модульная система уведомлений и мониторинга напоминаний
        self.notification_service = NotificationService(master=self.root, settings=self.settings)
        if self.household is not None:
            self.reminder_monitor = ReminderMonitor(
                household=self.household,
                on_reminder=self._on_reminder_due,
                interval_sec=5.0
            )
            self.reminder_monitor.start()
        else:
            self.reminder_monitor = None

        # Глобальный хоткей Push-to-Talk (Ctrl+Shift+Space)
        self.hotkey_manager = None
        if sys.platform == "win32" and self.voice is not None:
            try:
                self.hotkey_manager = GlobalHotKeyManager(
                    on_press=self._on_hotkey_press,
                    on_release=self._on_hotkey_release
                )
                self.hotkey_manager.start()
            except Exception:
                self.hotkey_manager = None

        # 3. Построение UI
        self._create_layout()
        self._start_clock()
        self._poll_queue()

        # Первичная загрузка главного экрана
        self._switch_section("home")

        # Асинхронный неблокирующий запуск ComfyUI Worker
        if self.comfyui_mgr is not None:
            self.comfyui_mgr.start_async(callback=self._on_comfyui_status)

        # Обработка чистого закрытия окна (в т.ч. при прямом root.destroy() в тестах)
        try:
            self.root.protocol("WM_DELETE_WINDOW", self._on_window_close)
            self.root.bind("<Destroy>", self._on_root_destroyed, add="+")
            self.root.bind("<Control-k>", lambda _e: self.open_command_palette(), add="+")
            self.root.bind("<Control-K>", lambda _e: self.open_command_palette(), add="+")
        except Exception as e:
            logger.debug(f"GUI init: не удалось привязать обработчики закрытия окна: {e}")

    def _on_comfyui_status(self, success: bool, msg: str):
        """Передаёт событие статуса ComfyUI Worker в очередь главного потока GUI."""
        try:
            self.queue.put(("comfyui_status", (success, msg)))
        except Exception as e:
            logger.debug(f"GUI: не удалось поместить статус ComfyUI в очередь: {e}")

    @property
    def current_view_name(self) -> str:
        return self.current_section

    def switch_view(self, code: str):
        self._switch_section(code)

    def switch_section(self, code: str):
        self._switch_section(code)

    def destroy(self):
        self._on_window_close()

    def _on_power_off_models(self):
        """
        Принудительно выгружает все активные модели из видеопамяти (VRAM)
        и освобождает ресурсы ComfyUI и Ollama без закрытия самого приложения Акакий.
        """
        def _worker():
            results = []
            # 1. Выгрузка Ollama
            if hasattr(self, "ollama_mgr") and self.ollama_mgr:
                ok, msg = self.ollama_mgr.unload_models()
                results.append(f"Ollama: {msg}")
            else:
                try:
                    from infrastructure.ollama_manager import get_ollama_manager
                    mgr = get_ollama_manager()
                    ok, msg = mgr.unload_models()
                    results.append(f"Ollama: {msg}")
                except Exception as e:
                    results.append(f"Ollama: {e}")

            # 2. Выгрузка ComfyUI
            if hasattr(self, "comfyui_mgr") and self.comfyui_mgr:
                ok, msg = self.comfyui_mgr.unload_models()
                results.append(f"ComfyUI: {msg}")
            else:
                try:
                    from infrastructure.comfyui_manager import get_comfyui_manager
                    mgr = get_comfyui_manager()
                    ok, msg = mgr.unload_models()
                    results.append(f"ComfyUI: {msg}")
                except Exception as e:
                    results.append(f"ComfyUI: {e}")

            summary = " • ".join(results)
            try:
                self.queue.put(("power_off_done", summary))
            except Exception as e:
                logger.debug(f"GUI: не удалось передать power_off_done в очередь: {e}")

        self._set_state("thinking")
        self._append_log("SYS", "Выгрузка моделей и освобождение VRAM...")
        if hasattr(self, "btn_power"):
            self.btn_power.config(text="⏻ ВЫГРУЗКА...", state="disabled")
        if hasattr(self, "btn_sidebar_power"):
            self.btn_sidebar_power.config(text="⏻ Выгрузка...", state="disabled")

        threading.Thread(target=_worker, name="PowerOffModelsThread", daemon=True).start()

    def _cancel_after_jobs(self):
        """Безопасно отменяет запланированные Tk after-таймеры при закрытии окна."""
        if hasattr(self, "pomodoro_widget") and self.pomodoro_widget is not None:
            try:
                self.pomodoro_widget.stop()
            except Exception as e:
                logger.debug(f"GUI shutdown: не удалось остановить pomodoro_widget: {e}")
        self._hide_slash_menu()
        for attr in ("_clock_after_id", "_poll_after_id", "_success_after_id"):
            job_id = getattr(self, attr, None)
            if job_id is not None:
                try:
                    self.root.after_cancel(job_id)
                except Exception as e:
                    logger.debug(f"GUI shutdown: не удалось отменить таймер {attr}: {e}")
                setattr(self, attr, None)

    def _on_root_destroyed(self, event=None):
        """Очищает ресурсы при прямом разрушении Tk root."""
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        if not getattr(self, "_is_closing", False):
            self._cleanup_on_close(destroy_root=False)

    def _cleanup_on_close(self, destroy_root: bool = True):
        if getattr(self, "_cleanup_done", False):
            return
        self._cleanup_done = True
        self._is_closing = True
        self._cancel_after_jobs()
        try:
            set_confirmation_handler(None)
            set_action_observer(None)
        except Exception as e:
            logger.debug(f"GUI shutdown: ошибка сброса обработчиков dispatcher: {e}")
        try:
            self.confirm_result = False
            self.confirm_event.set()
        except Exception:
            pass
        try:
            if hasattr(self, "reminder_monitor") and self.reminder_monitor:
                self.reminder_monitor.stop()
        except Exception as e:
            logger.debug(f"GUI shutdown: ошибка остановки reminder_monitor: {e}")
        try:
            if hasattr(self, "hotkey_manager") and self.hotkey_manager:
                self.hotkey_manager.stop()
        except Exception as e:
            logger.debug(f"GUI shutdown: ошибка остановки hotkey_manager: {e}")
        try:
            if hasattr(self, "notification_service") and self.notification_service:
                self.notification_service.close_all()
        except Exception as e:
            logger.debug(f"GUI shutdown: ошибка закрытия notification_service: {e}")
        try:
            if hasattr(self, "neural_core") and self.neural_core:
                self.neural_core.stop()
        except Exception as e:
            logger.debug(f"GUI shutdown: ошибка остановки neural_core: {e}")
        try:
            if hasattr(self, "voice") and self.voice:
                if hasattr(self.voice, "shutdown") and callable(self.voice.shutdown):
                    self.voice.shutdown()
                elif hasattr(self.voice, "stop_session") and callable(self.voice.stop_session):
                    self.voice.stop_session()
                elif hasattr(self.voice, "stop") and callable(self.voice.stop):
                    self.voice.stop()
        except Exception as e:
            logger.warning(f"GUI shutdown: ошибка остановки voice service: {e}")
        try:
            if hasattr(self, "comfyui_mgr") and self.comfyui_mgr:
                self.comfyui_mgr.cleanup()
        except Exception as e:
            logger.warning(f"GUI shutdown: ошибка cleanup comfyui_mgr: {e}")
        try:
            if hasattr(self, "ollama_mgr") and self.ollama_mgr:
                self.ollama_mgr.cleanup()
        except Exception as e:
            logger.warning(f"GUI shutdown: ошибка cleanup ollama_mgr: {e}")
        if destroy_root:
            try:
                self.root.destroy()
            except Exception:
                pass

    def _on_window_close(self):
        self._cleanup_on_close(destroy_root=True)

    # =========================================================================
    # Структура UI (Topbar, Sidebar, Workspace, Command Bar)
    # =========================================================================

    def _create_layout(self):
        # -------------------------------------------------------------
        # 1. Topbar (72px)
        # -------------------------------------------------------------
        self.topbar = tk.Frame(self.root, bg=self.BG_PANEL, height=72, bd=0)
        self.topbar.pack(side="top", fill="x", padx=0, pady=0)
        self.topbar.pack_propagate(False)

        self._build_topbar_content()

        # Тонкий разделитель под Topbar
        tk.Frame(self.root, bg=self.BORDER_COL, height=1).pack(side="top", fill="x")

        # -------------------------------------------------------------
        # 2. Command Bar (80px) - внизу экрана
        # -------------------------------------------------------------
        tk.Frame(self.root, bg=self.BORDER_COL, height=1).pack(side="bottom", fill="x")

        self.cmd_bar = tk.Frame(self.root, bg=self.BG_PANEL, height=80, bd=0)
        self.cmd_bar.pack(side="bottom", fill="x", padx=0, pady=0)
        self.cmd_bar.pack_propagate(False)

        self._build_command_bar_content()

        # -------------------------------------------------------------
        # 3. Центральное тело: Sidebar (220px) + Main Workspace
        # -------------------------------------------------------------
        self.center_body = tk.Frame(self.root, bg=self.BG_MAIN)
        self.center_body.pack(side="top", fill="both", expand=True)

        # Sidebar (220px)
        self.sidebar = tk.Frame(self.center_body, bg=self.BG_PANEL, width=220)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        self._build_sidebar_content()

        # Тонкий вертикальный разделитель
        tk.Frame(self.center_body, bg=self.BORDER_COL, width=1).pack(side="left", fill="y")

        # Main Workspace Container
        self.workspace = tk.Frame(self.center_body, bg=self.BG_MAIN)
        self.workspace.pack(side="left", fill="both", expand=True, padx=20, pady=16)
        self.main_workspace = self.workspace
        self.command_bar = self.cmd_bar

    # =========================================================================
    # 1. Topbar (72px)
    # =========================================================================

    def _build_topbar_content(self):
        # Левая колонка: Логотип и статус
        left_box = tk.Frame(self.topbar, bg=self.BG_PANEL)
        left_box.pack(side="left", padx=20, pady=(6, 6))

        logo_row = tk.Frame(left_box, bg=self.BG_PANEL)
        logo_row.pack(anchor="w")

        tk.Label(
            logo_row,
            text="✦  А К А К И Й",
            font=(self.DISPLAY_FAMILY, 15, "bold"),
            fg=self.FG_WHITE,
            bg=self.BG_PANEL
        ).pack(side="left")

        tk.Label(
            logo_row,
            text="2.0  •  DESKTOP HUB",
            font=self.FONT_CAPTION,
            fg=self.FG_MUTED,
            bg=self.BG_PANEL
        ).pack(side="left", padx=(12, 0))

        status_row = tk.Frame(left_box, bg=self.BG_PANEL)
        status_row.pack(anchor="w", pady=(2, 0))

        self.status_badge = tk.Label(
            status_row,
            text="● ГОТОВ",
            font=self.FONT_HEADING,
            fg=self.ACCENT_CYAN,
            bg="#0e1726",
            padx=10, pady=2,
            bd=0,
            highlightthickness=1,
            highlightbackground=self.BORDER_LIGHT
        )
        self.status_badge.pack(side="left")

        # Правая колонка: Часы, Дата и Индикаторы
        right_box = tk.Frame(self.topbar, bg=self.BG_PANEL)
        right_box.pack(side="right", padx=20, pady=(6, 6))

        # Индикаторы сервисов
        chips_box = tk.Frame(right_box, bg=self.BG_PANEL)
        chips_box.pack(side="left", padx=(0, 20))

        self.chip_ollama = tk.Label(
            chips_box,
            text="QWEN3:8B ●",
            font=self.FONT_MONO,
            fg=self.ACCENT_GREEN,
            bg="#091b12",
            padx=8, pady=2,
            bd=0,
            highlightthickness=1,
            highlightbackground="#133b25"
        )
        self.chip_ollama.pack(side="left", padx=4)
        self._update_llm_chip()

        self.chip_comfyui = tk.Label(
            chips_box,
            text="COMFYUI: СТАРТ",
            font=self.FONT_MONO,
            fg=self.FG_MUTED,
            bg="#0d131f",
            padx=8, pady=2,
            bd=0,
            highlightthickness=1,
            highlightbackground=self.BORDER_LIGHT
        )
        self.chip_comfyui.pack(side="left", padx=4)

        self.chip_voice = tk.Label(
            chips_box,
            text="ГОЛОС: ВЫКЛ",
            font=self.FONT_MONO,
            fg=self.FG_MUTED,
            bg="#0d131f",
            padx=8, pady=2,
            bd=0,
            highlightthickness=1,
            highlightbackground=self.BORDER_LIGHT
        )
        self.chip_voice.pack(side="left", padx=4)

        # Кнопка быстрой выгрузки моделей и освобождения VRAM
        self.btn_power = tk.Button(
            chips_box,
            text="⏻ ВЫКЛ МОДЕЛИ",
            font=self.FONT_MONO,
            fg=self.ACCENT_RED,
            bg="#180b0e",
            activeforeground="#ffffff",
            activebackground="#7f1d1d",
            padx=8, pady=2,
            bd=0,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground="#4c1d24",
            command=self._on_power_off_models
        )
        self.btn_power.pack(side="left", padx=6)
        _bind_hover(self.btn_power, "#180b0e", "#371318", self.ACCENT_RED, "#ffffff")

        # Компактный Pomodoro-таймер (Desktop Hub UX 2.5)
        from ui.ux_extras import PomodoroWidget
        self.pomodoro_widget = PomodoroWidget(
            chips_box,
            on_finish=self._on_pomodoro_finish,
            bg="#0d131f",
            fg=self.FG_WHITE,
            accent=self.ACCENT_AMBER,
        )
        self.pomodoro_widget.pack(side="left", padx=4)

        # Часы
        clock_box = tk.Frame(right_box, bg=self.BG_PANEL)
        clock_box.pack(side="right")

        self.lbl_time = tk.Label(
            clock_box,
            text="00:00:00",
            font=self.FONT_TITLE,
            fg=self.FG_MAIN,
            bg=self.BG_PANEL
        )
        self.lbl_time.pack(anchor="e")

        self.lbl_date = tk.Label(
            clock_box,
            text="Понедельник, 1 января 2026",
            font=self.FONT_CAPTION,
            fg=self.FG_MUTED,
            bg=self.BG_PANEL
        )
        self.lbl_date.pack(anchor="e")

    def _start_clock(self):
        def update():
            if getattr(self, "_is_closing", False):
                self._clock_after_id = None
                return
            now = datetime.now()
            self.lbl_time.config(text=now.strftime("%H:%M:%S"))
            # Русские дни недели
            days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
            months = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
            d_name = days[now.weekday()]
            m_name = months[now.month - 1]
            self.lbl_date.config(text=f"{d_name}, {now.day} {m_name} {now.year}")
            if not getattr(self, "_is_closing", False):
                try:
                    self._clock_after_id = self.root.after(1000, update)
                except Exception:
                    self._clock_after_id = None
        update()

    # =========================================================================
    # 2. Sidebar (280px)
    # =========================================================================

    def _build_sidebar_content(self):
        nav_header = tk.Frame(self.sidebar, bg=self.BG_PANEL)
        nav_header.pack(fill="x", padx=16, pady=(16, 8))

        tk.Label(
            nav_header,
            text="НАВИГАЦИЯ",
            font=self.FONT_CAPTION,
            fg=self.FG_DIM,
            bg=self.BG_PANEL
        ).pack(anchor="w")

        self.nav_buttons = {}
        items = [
            ("home", "⌂  Главная"),
            ("chat", "💬  Чат"),
            ("tasks", "✓  Задачи"),
            ("reminders", "🔔  События"),
            ("notes", "📝  Заметки"),
            ("lists", "📋  Списки"),
            ("memory", "🧠  Память"),
            ("settings", "⚙  Настройки"),
        ]

        for code, label in items:
            btn = tk.Button(
                self.sidebar,
                text=label,
                font=self.FONT_HEADING,
                fg=self.FG_MUTED,
                bg=self.BG_PANEL,
                activeforeground=self.FG_WHITE,
                activebackground=self.BG_HOVER,
                anchor="w",
                padx=16, pady=7,
                bd=0,
                relief="flat",
                cursor="hand2",
                command=lambda c=code: self._switch_section(c)
            )
            btn.pack(fill="x", padx=6, pady=1)
            _bind_hover(btn, self.BG_PANEL, self.BG_HOVER, self.FG_MUTED, self.FG_WHITE)
            self.nav_buttons[code] = btn

        # Нижний информационный блок Sidebar
        sidebar_footer = tk.Frame(
            self.sidebar,
            bg=self.BG_CARD,
            bd=0,
            highlightbackground=self.BORDER_SUBTLE,
            highlightthickness=1
        )
        sidebar_footer.pack(side="bottom", fill="x", padx=10, pady=14)

        tk.Label(
            sidebar_footer,
            text="АКAKИЙ CORE",
            font=self.FONT_MONO,
            fg=self.ACCENT_CYAN,
            bg=self.BG_CARD
        ).pack(anchor="w", padx=10, pady=(8, 2))

        tk.Label(
            sidebar_footer,
            text="Autonomous Agent Hub\nNative Tool Calling: Active",
            font=self.FONT_CAPTION,
            fg=self.FG_MUTED,
            bg=self.BG_CARD,
            justify="left"
        ).pack(anchor="w", padx=10, pady=(0, 6))

        self.btn_sidebar_power = tk.Button(
            sidebar_footer,
            text="⏻ Выключить модели",
            font=self.FONT_CAPTION,
            fg=self.ACCENT_RED,
            bg="#180b0e",
            activeforeground="#ffffff",
            activebackground="#7f1d1d",
            bd=0,
            cursor="hand2",
            padx=8, pady=4,
            relief="flat",
            command=self._on_power_off_models
        )
        self.btn_sidebar_power.pack(fill="x", padx=8, pady=(0, 8))
        _bind_hover(self.btn_sidebar_power, "#180b0e", "#371318", self.ACCENT_RED, "#ffffff")

    # =========================================================================
    # 3. Command Bar (80px)
    # =========================================================================

    def _build_command_bar_content(self):
        box = tk.Frame(self.cmd_bar, bg=self.BG_PANEL)
        box.pack(fill="both", expand=True, padx=20, pady=10)

        # Контейнер для поля ввода (Floating Pill Frame)
        input_wrap = tk.Frame(
            box,
            bg="#0d131f",
            bd=0,
            highlightbackground=self.BORDER_LIGHT,
            highlightthickness=1
        )
        input_wrap.pack(side="left", fill="both", expand=True, padx=(0, 10))

        tk.Label(
            input_wrap,
            text="✦",
            font=self.FONT_HEADING,
            fg=self.ACCENT_CYAN,
            bg="#0d131f"
        ).pack(side="left", padx=(12, 6))

        self.cmd_input = tk.Entry(
            input_wrap,
            font=self.FONT_BODY,
            bg="#0d131f",
            fg=self.FG_WHITE,
            insertbackground=self.ACCENT_CYAN,
            bd=0
        )
        self.cmd_input.pack(side="left", fill="both", expand=True, pady=6)
        self.cmd_input.bind("<Return>", lambda e: self._on_send_command())
        self.cmd_input.bind("<KeyRelease>", self._on_cmd_key_release, add="+")
        self.cmd_input.bind("<Escape>", lambda _e: self._hide_slash_menu(), add="+")
        self.cmd_input.bind("<Control-v>", self._on_ctrl_v_paste, add="+")
        self.cmd_input.bind("<Control-V>", self._on_ctrl_v_paste, add="+")

        self._attached_clipboard_image: Optional[str] = None
        self.lbl_attached_img = tk.Label(
            input_wrap,
            text="",
            font=self.FONT_CAPTION,
            fg=self.ACCENT_GREEN,
            bg="#0d131f",
        )
        # Показывается только когда прикреплено изображение из буфера обмена

        # Placeholder
        self.cmd_placeholder = "Спросите что-нибудь, введите '/' для команд или Ctrl+K..."
        self.cmd_input.insert(0, self.cmd_placeholder)
        self.cmd_input.config(fg=self.FG_MUTED)

        def on_focus_in(e):
            input_wrap.config(highlightbackground=self.ACCENT_BLUE)
            if self.cmd_input.get() == self.cmd_placeholder:
                self.cmd_input.delete(0, tk.END)
                self.cmd_input.config(fg=self.FG_WHITE)

        def on_focus_out(e):
            input_wrap.config(highlightbackground=self.BORDER_LIGHT)
            if not self.cmd_input.get().strip():
                self.cmd_input.insert(0, self.cmd_placeholder)
                self.cmd_input.config(fg=self.FG_MUTED)

        self.cmd_input.bind("<FocusIn>", on_focus_in)
        self.cmd_input.bind("<FocusOut>", on_focus_out)
        attach_entry_context_menu(self.cmd_input, placeholder=self.cmd_placeholder)

        # Кнопка голосового режима
        self.btn_mic = tk.Button(
            box,
            text="🎙 Голос",
            font=self.FONT_CAPTION,
            fg=self.FG_WHITE,
            bg="#131c2e",
            activeforeground=self.FG_WHITE,
            activebackground=self.ACCENT_BLUE,
            bd=0,
            highlightthickness=1,
            highlightbackground=self.BORDER_LIGHT,
            padx=14, pady=6,
            cursor="hand2",
            command=self._on_toggle_voice
        )
        self.btn_mic.pack(side="left", padx=(0, 8))
        _bind_hover(self.btn_mic, "#131c2e", "#1e293b", self.FG_WHITE, self.FG_WHITE)

        # Кнопка отправки команды
        self.btn_send = tk.Button(
            box,
            text="Выполнить ➔",
            font=self.FONT_HEADING,
            fg="#070a0f",
            bg=self.ACCENT_CYAN,
            activeforeground="#070a0f",
            activebackground="#7dd3fc",
            bd=0,
            padx=16, pady=6,
            cursor="hand2",
            command=self._on_send_command
        )
        self.btn_send.pack(side="left")
        _bind_hover(self.btn_send, self.ACCENT_CYAN, "#7dd3fc", "#070a0f", "#070a0f")

    # =========================================================================
    # ЭКРАН 2: ЧАТ И АССИСТЕНТ (построение ChatView вынесено в GuiViewsMixin)
    # =========================================================================

    def _insert_chat_ui(self, author: str, message: str, t_str: str, artifacts: Optional[List[Any]] = None, domain_badge: Optional[str] = None):
        if hasattr(self, "chat_view") and self.chat_view:
            return self.chat_view.insert_chat_ui(author, message, t_str, artifacts=artifacts, domain_badge=domain_badge)
        elif hasattr(self, "chat_text") and self.chat_text and self.chat_text.winfo_exists():
            self.chat_text.insert(tk.END, "\n")
            author_upper = author.upper()
            if "ВЫ" in author_upper:
                self.chat_text.insert(tk.END, f"● {author_upper}  ", "user_title")
                self.chat_text.insert(tk.END, f"[{t_str}]\n", "time")
                self.chat_text.insert(tk.END, f"{message}\n", "user_body")
            else:
                self.chat_text.insert(tk.END, f"● {author_upper}  ", "akakiy_title")
                if domain_badge:
                    self.chat_text.insert(tk.END, f"[{domain_badge}]  ", "domain_badge")
                self.chat_text.insert(tk.END, f"[{t_str}]\n", "time")
                self.chat_text.insert(tk.END, f"{message}\n", "akakiy_body")

            if artifacts:
                try:
                    from ui.artifact_card import create_artifact_card
                    for art in artifacts:
                        card = create_artifact_card(self.chat_text, art, compact=False, on_edit=self.select_image_for_edit)
                        self.chat_text.insert(tk.END, "\n")
                        self.chat_text.window_create(tk.END, window=card)
                        self.chat_text.insert(tk.END, "\n")
                except Exception as e:
                    logger.warning(f"GUI: ошибка рендера карточки артефакта в чате: {e}")

            self.chat_text.insert(tk.END, "─" * 48 + "\n", "div")
            self.chat_text.see(tk.END)

    def select_image_for_edit(self, file_path: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Устанавливает выбранное изображение активным для редактирования и переводит фокус на ввод."""
        if not file_path:
            return
        meta = metadata if isinstance(metadata, dict) else {}
        prompt_hint = meta.get("prompt")
        if hasattr(self, "agent") and self.agent is not None and getattr(self.agent, "image_context", None) is not None:
            ok, _, msg = self.agent.image_context.select_active_image(
                file_path=file_path,
                prompt=prompt_hint,
                validate_disk=True,
            )
            if ok:
                self.agent._last_image_result = self.agent.image_context.to_legacy_dict(validate_disk=True)
                self._append_log("INFO", f"Активное изображение для правки: {Path(file_path).name}")
            else:
                self._append_log("ERR", msg)
                return
        else:
            self._append_log("INFO", f"Выбрано изображение: {Path(file_path).name}")

        if hasattr(self, "cmd_input") and self.cmd_input and self.cmd_input.winfo_exists():
            try:
                cur_val = self.cmd_input.get()
                if cur_val == getattr(self, "cmd_placeholder", ""):
                    self.cmd_input.delete(0, tk.END)
                    self.cmd_input.config(fg=self.FG_WHITE)
                self.cmd_input.focus_set()
                self.cmd_input.icursor(tk.END)
            except Exception:
                pass

    def _append_chat(self, author: str, message: str, artifacts: Optional[List[Any]] = None, domain_badge: Optional[str] = None):
        t_str = time.strftime("%H:%M:%S")
        self.chat_messages.append((author, message, t_str, artifacts or [], domain_badge))
        self._insert_chat_ui(author, message, t_str, artifacts=artifacts, domain_badge=domain_badge)

    def _insert_log_ui(self, prefix: str, text: str, t_str: str):
        if hasattr(self, "chat_view") and self.chat_view:
            return self.chat_view.insert_log_ui(prefix, text, t_str)
        elif hasattr(self, "log_text") and self.log_text and self.log_text.winfo_exists():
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

    def _append_log(self, prefix: str, text: str):
        t_str = time.strftime("%H:%M:%S")
        self.log_messages.append((prefix, text, t_str))
        self._insert_log_ui(prefix, text, t_str)

    def _clear_chat(self):
        self.chat_messages.clear()
        self.log_messages.clear()
        if hasattr(self, "chat_view") and self.chat_view:
            self.chat_view.clear_chat()
        elif hasattr(self, "chat_text") and self.chat_text and self.chat_text.winfo_exists():
            self.chat_text.delete("1.0", tk.END)
        if hasattr(self, "log_text") and self.log_text and self.log_text.winfo_exists():
            self.log_text.delete("1.0", tk.END)
        if hasattr(self.agent, "context_mgr") and hasattr(self.agent.context_mgr, "clear_history"):
            self.agent.context_mgr.clear_history()

    # =========================================================================
    # Выполнение команд (Command Bar & Worker)
    # =========================================================================

    def record_work_result(self, payload: Any, query: str = "") -> dict:
        """
        Регистрирует структурированный рабочий результат выполнения Agent/Sub-Agent/Planner/Tools
        для отображения на Главном экране (Desktop Hub) и в истории сеанса.
        """
        entry = build_work_result_entry(
            payload,
            query=query,
            active_agent_name=getattr(self, "_active_agent_name", None),
        )
        self.recent_work_results.append(entry)
        if len(self.recent_work_results) > 25:
            self.recent_work_results.pop(0)
        return entry

    def _on_send_command(self):
        self._hide_slash_menu()
        text = self.cmd_input.get().strip()
        if not text or text == self.cmd_placeholder:
            return

        self.cmd_input.delete(0, tk.END)
        if getattr(self, "_attached_clipboard_image", None):
            self._attached_clipboard_image = None
            if hasattr(self, "lbl_attached_img") and self.lbl_attached_img:
                try:
                    self.lbl_attached_img.pack_forget()
                except Exception:
                    pass
        self._append_chat("Вы", text)
        self._append_log("USER", text)
        self._last_submitted_query = text

        # Чат остаётся отдельным рабочим экраном, а не центром всего приложения.
        # Пользователь остаётся на текущем активном экране (Главная, Задачи и т.д.),
        # а результаты и изменения отображаются реактивно через refresh_current_view.

        self.is_busy = True
        self.btn_send.config(state="disabled")
        self._set_state("thinking")

        threading.Thread(target=self._worker_process, args=(text,), daemon=True).start()

    def _worker_process(self, user_input: str):
        try:
            resp = self.agent.process(user_input)
            self.queue.put(("process_result", resp))
        except Exception as e:
            self.queue.put(("process_error", str(e)))

    def _on_confirmation_requested(self, tool_name: str, kwargs: dict) -> bool:
        """Потокобезопасный вызов модального подтверждения в GUI."""
        if getattr(self, "_is_closing", False):
            return False
        self.confirm_event.clear()
        self.queue.put(("request_confirmation", (tool_name, kwargs)))
        while not self.confirm_event.wait(timeout=0.25):
            if getattr(self, "_is_closing", False):
                return False
        return self.confirm_result

    def _on_action_observed(self, event_type: str, data: dict):
        self.queue.put(("action_observed", (event_type, data)))

    def _on_voice_event(self, event_type: str, data: dict):
        self.queue.put(("voice_event", (event_type, data)))

    def _on_reminder_due(self, reminder: dict):
        """Потокобезопасная передача наступившего напоминания в очередь GUI."""
        self.queue.put(("reminder_due", reminder))

    def _handle_reminder_due(self, reminder: dict):
        """Отображение всплывающего уведомления о наступившем напоминании."""
        rem_id = reminder.get("id")
        rem_text = reminder.get("text", "")
        rem_time = reminder.get("remind_at", "")

        def on_complete():
            if self.household and rem_id is not None:
                res = self.household.complete_reminder(rem_id)
                self.refresh_current_view()
                if isinstance(res, dict) and not res.get("success", False):
                    err_txt = res.get("error") or res.get("message") or "не удалось завершить напоминание"
                    self._append_log("ERR", f"Напоминание #{rem_id}: {err_txt}")
                elif isinstance(res, dict) and (res.get("rescheduled") or reminder.get("repeat")):
                    self._append_log("DONE", f"Повторяющееся напоминание #{rem_id} выполнено.")
                else:
                    self._append_log("DONE", f"Напоминание #{rem_id} выполнено.")

        def on_snooze():
            if self.household:
                self.household.create_reminder(rem_text, "через 10 минут")
                self.refresh_current_view()
                self._append_log("INFO", f"Напоминание '{rem_text}' отложено на 10 минут.")

        if hasattr(self, "notification_service") and self.notification_service:
            self.notification_service.show_reminder(
                title="Напоминание",
                text=rem_text,
                timestamp_str=rem_time,
                on_complete=on_complete,
                on_snooze=on_snooze,
                reminder_id=f"rem_{rem_id}"
            )

        # Озвучивание напоминания через существующий VoiceService/TTS (если включено и голос не занят)
        speak_enabled = getattr(self.settings, "speak_reminders", True) if self.settings else True
        voice_busy = (
            self.voice is not None
            and hasattr(self.voice, "is_busy")
            and callable(self.voice.is_busy)
            and self.voice.is_busy() is True
        )
        if speak_enabled and not voice_busy and self.voice and hasattr(self.voice, "tts") and self.voice.tts:
            try:
                speech_phrase = f"Напоминание: {rem_text}"
                self.voice.tts.speak(speech_phrase)
            except Exception as e:
                logger.warning(f"Ошибка озвучивания напоминания #{rem_id}: {e}")

    def _on_hotkey_press(self):
        """Коллбэк нажатия глобального хоткея (вызывается из фонового потока)."""
        if getattr(self, "_is_closing", False):
            return
        try:
            self.root.after(0, self._handle_hotkey_press)
        except Exception as e:
            logger.debug(f"GUI: ошибка планирования _handle_hotkey_press: {e}")

    def _handle_hotkey_press(self):
        """Обработка нажатия хоткея в главном UI-потоке."""
        if self._is_closing or not hasattr(self, "voice") or self.voice is None:
            return
        self._on_toggle_voice()

    def _on_hotkey_release(self):
        """Коллбэк отпускания глобального хоткея после удержания (Push-to-Talk)."""
        if getattr(self, "_is_closing", False):
            return
        try:
            self.root.after(0, self._handle_hotkey_release)
        except Exception as e:
            logger.debug(f"GUI: ошибка планирования _handle_hotkey_release: {e}")

    def _handle_hotkey_release(self):
        """Обработка отпускания хоткея в главном UI-потоке."""
        if self._is_closing or not hasattr(self, "voice") or self.voice is None:
            return
        if getattr(self.voice, "state", None) == "listening" and hasattr(self.voice, "finish_listening"):
            self.voice.finish_listening()

    def _on_toggle_voice(self):
        if not hasattr(self, "voice") or self.voice is None:
            self._append_log("VOICE", "Голосовой модуль недоступен.")
            return

        if self.voice_enabled or self.voice.is_busy():
            self.voice_enabled = False
            self.btn_mic.config(text="🎙 Голос", bg="#21262d", fg=self.FG_WHITE)
            self.chip_voice.config(text="ГОЛОС: ВЫКЛ", fg=self.FG_MUTED)
            self.voice.stop_session()
            self._set_state("idle")
            self._append_log("VOICE", "Голосовой режим отключён.")
        else:
            if self.is_busy:
                self._append_log("VOICE", "Акакий занят выполнением другой задачи.")
                return

            started = self.voice.start_session(continuous=True)
            if started:
                self.voice_enabled = True
                self.btn_mic.config(text="⏹ Стоп", bg=self.ACCENT_RED, fg=self.FG_WHITE)
                self.chip_voice.config(text="ГОЛОС: ВКЛ", fg=self.ACCENT_GREEN)
                self._set_state("listening")
                self._append_log("VOICE", "Голосовой сеанс начат. Слушаю...")
            else:
                self._append_log("VOICE", "Не удалось запустить голосовой сеанс.")

    def _set_state(
        self,
        state_name: str,
        active_agent: Optional[str] = None,
        active_step: Optional[str] = None
    ):
        states_map = {
            "idle": ("✓ ГОТОВ", self.ACCENT_BLUE, "#111c2e"),
            "thinking": ("◌ ДУМАЕТ...", self.ACCENT_PURPLE, "#21153b"),
            "working": ("⚙ ВЫПОЛНЯЕТ ДЕЙСТВИЕ", self.ACCENT_GREEN, "#112d1b"),
            "listening": ("🎙 СЛУШАЕТ...", self.ACCENT_CYAN, "#112b3c"),
            "speaking": ("🔊 ОТВЕЧАЕТ (ОТВЕТ)...", self.ACCENT_GREEN, "#112d1b"),
            "success": ("✦ УСПЕШНО", self.ACCENT_CYAN, "#0f2b38"),
            "error": ("✖ ОШИБКА", self.ACCENT_RED, "#361414"),
        }
        self.current_state = state_name

        if active_agent is not None:
            self._active_agent_name = active_agent
        elif state_name in ("idle", "success", "error"):
            self._active_agent_name = None

        if active_step is not None:
            self._active_agent_step = active_step
        elif state_name in ("idle", "success", "error"):
            self._active_agent_step = None

        if state_name in states_map:
            txt, fg_col, bg_col = states_map[state_name]
            if state_name == "working" and self._active_agent_name:
                clean_name = self._active_agent_name.strip()
                if clean_name.startswith("🏠") or clean_name.startswith("🔍"):
                    txt = clean_name.upper()
                else:
                    txt = f"⚙ {clean_name.upper()}"
            self.status_badge.config(text=txt, fg=fg_col, bg=bg_col)
            if hasattr(self, "neural_core") and self.neural_core:
                self.neural_core.set_state(state_name)
            if hasattr(self, "home_view") and self.home_view and hasattr(self.home_view, "update_state_display"):
                self.home_view.update_state_display(
                    state_name,
                    active_agent=self._active_agent_name,
                    active_step=self._active_agent_step
                )

        if self._success_after_id is not None:
            try:
                self.root.after_cancel(self._success_after_id)
            except Exception:
                pass
            self._success_after_id = None

        if state_name == "success" and not getattr(self, "_is_closing", False):
            try:
                self._success_after_id = self.root.after(
                    1800,
                    lambda: self._set_state("idle") if self.current_state == "success" and not self._is_closing else None
                )
            except Exception:
                self._success_after_id = None

    def refresh_current_view(self):
        """Реактивно обновляет данные текущего активного экрана без перезагрузки GUI."""
        sec = self.current_section
        if sec == "home":
            if hasattr(self, "home_view") and self.home_view and self.home_view.winfo_exists():
                self.home_view.refresh()
            else:
                self._switch_section("home")
        elif sec == "chat":
            if hasattr(self, "chat_view") and self.chat_view and self.chat_view.winfo_exists():
                self.chat_view.refresh()
        elif sec == "tasks":
            if hasattr(self, "tasks_view") and self.tasks_view and self.tasks_view.winfo_exists():
                self.tasks_view.refresh()
            elif hasattr(self, "tasks_list_frame") and self.tasks_list_frame and self.tasks_list_frame.winfo_exists():
                self._refresh_tasks_list()
        elif sec == "reminders":
            if hasattr(self, "reminders_view") and self.reminders_view and self.reminders_view.winfo_exists():
                self.reminders_view.refresh()
            elif hasattr(self, "rems_list_frame") and self.rems_list_frame and self.rems_list_frame.winfo_exists():
                self._refresh_reminders_list()
        elif sec == "notes":
            if hasattr(self, "notes_view") and self.notes_view and self.notes_view.winfo_exists():
                self.notes_view.refresh()
            elif hasattr(self, "notes_list_frame") and self.notes_list_frame and self.notes_list_frame.winfo_exists():
                self._refresh_notes_list()
        elif sec == "lists":
            if hasattr(self, "lists_view") and self.lists_view and self.lists_view.winfo_exists():
                self.lists_view.refresh()
            elif hasattr(self, "list_names_box") and self.list_names_box and self.list_names_box.winfo_exists():
                self._refresh_lists_menu()
        elif sec == "memory":
            if hasattr(self, "memory_view") and self.memory_view and self.memory_view.winfo_exists():
                self.memory_view.refresh()
            elif hasattr(self, "mem_list_frame") and self.mem_list_frame and self.mem_list_frame.winfo_exists():
                self._refresh_memory_list()
        elif sec == "settings":
            if hasattr(self, "settings_view") and self.settings_view and self.settings_view.winfo_exists():
                self.settings_view.refresh()

    # =========================================================================
    # Опрос очереди событий (Queue Polling)
    # =========================================================================

    def _poll_queue(self):
        if getattr(self, "_is_closing", False):
            self._poll_after_id = None
            return
        try:
            while True:
                msg_type, data = self.queue.get_nowait()

                if msg_type == "process_result":
                    self.is_busy = False
                    self.btn_send.config(state="normal")

                    work_entry = self.record_work_result(data, query=getattr(self, "_last_submitted_query", ""))
                    has_err = not work_entry.get("success", True)
                    err_msg = work_entry.get("error") or ""
                    d_badge = work_entry.get("domain_badge")

                    if has_err:
                        self._set_state("error")
                        err_text = f"Ошибка: {err_msg or 'Действие не выполнено.'}"
                        self._append_chat("Акакий", err_text, domain_badge=d_badge)
                        self._append_log("ERR", err_text)
                    else:
                        self._set_state("success")
                        ans = work_entry.get("message") or "Действие выполнено."
                        chat_ans = ans
                        c_files = work_entry.get("created_files") or []
                        if c_files:
                            c_names = [Path(f).name for f in c_files]
                            if not any(f in chat_ans for f in c_files):
                                chat_ans += f"\n\n✦ Созданные артефакты:\n" + "\n".join(f"  • {f}" for f in c_files)
                            self._append_log("DONE", f"Артефакты ({len(c_names)}): {', '.join(c_names)}")
                        artifacts = work_entry.get("artifacts") or []
                        self._append_chat("Акакий", chat_ans, artifacts=artifacts, domain_badge=d_badge)
                        self._append_log("DONE", f"Запрос успешно обработан [{work_entry.get('type')}].")
                        if hasattr(self, "chat_view") and self.chat_view and hasattr(self.chat_view, "set_suggestions"):
                            from ui.ux_extras import suggest_followups
                            self.chat_view.set_suggestions(suggest_followups(data if isinstance(data, dict) else work_entry))
                    self.refresh_current_view()

                elif msg_type == "process_error":
                    self.is_busy = False
                    self.btn_send.config(state="normal")
                    self._set_state("error")
                    self.record_work_result({"type": "error", "error": str(data), "success": False}, query=getattr(self, "_last_submitted_query", ""))
                    self._append_chat("Акакий", f"Ошибка: {data}")
                    self._append_log("ERR", str(data))
                    self.refresh_current_view()

                elif msg_type == "action_observed":
                    ev_type, payload = data
                    if ev_type == "before_tool":
                        t_name = payload.get("tool")
                        self._set_state("working")
                        self._append_log("TOOL", f"Запуск инструмента: {t_name}")
                    elif ev_type == "after_tool":
                        t_name = payload.get("tool")
                        t_res = payload.get("result")
                        if isinstance(t_res, dict) and (t_res.get("success") is False or "error" in t_res):
                            err_detail = t_res.get("error") or t_res.get("message") or "Сбой выполнения"
                            self._append_log("ERR", f"Инструмент {t_name} завершился с ошибкой: {err_detail}")
                        else:
                            self._append_log("DONE", f"Инструмент {t_name} выполнен.")
                        self.refresh_current_view()
                    elif ev_type == "before_agent":
                        agent_raw = payload.get("display_name") or payload.get("agent") or "Агент"
                        if "household" in agent_raw.lower() or "домашн" in agent_raw.lower():
                            agent_display = "🏠 Домашние дела"
                        elif "research" in agent_raw.lower() or "исследован" in agent_raw.lower():
                            agent_display = "🔍 Исследования"
                        elif "coding" in agent_raw.lower() or "разработк" in agent_raw.lower():
                            agent_display = "💻 Разработка"
                        else:
                            agent_display = agent_raw
                        self._active_agent_name = agent_display
                        self._active_agent_step = "Маршрутизация…"
                        self._set_state("working", active_agent=agent_display, active_step="Маршрутизация…")
                        self._append_log("AGENT", f"Запуск агента: {agent_display}")
                    elif ev_type == "agent_progress":
                        step_txt = payload.get("step", "")
                        agent_raw = payload.get("display_name") or payload.get("agent") or self._active_agent_name or "Агент"
                        if "household" in agent_raw.lower() or "домашн" in agent_raw.lower():
                            agent_display = "🏠 Домашние дела"
                        elif "research" in agent_raw.lower() or "исследован" in agent_raw.lower():
                            agent_display = "🔍 Исследования"
                        elif "coding" in agent_raw.lower() or "разработк" in agent_raw.lower():
                            agent_display = "💻 Разработка"
                        else:
                            agent_display = agent_raw
                        self._active_agent_name = agent_display
                        self._active_agent_step = step_txt
                        self._set_state("working", active_agent=agent_display, active_step=step_txt)
                        self._append_log("STEP", f"{agent_display}: {step_txt}")
                    elif ev_type == "after_agent":
                        agent_raw = payload.get("display_name") or payload.get("agent") or self._active_agent_name or "Агент"
                        if "household" in agent_raw.lower() or "домашн" in agent_raw.lower():
                            agent_display = "🏠 Домашние дела"
                        elif "research" in agent_raw.lower() or "исследован" in agent_raw.lower():
                            agent_display = "🔍 Исследования"
                        elif "coding" in agent_raw.lower() or "разработк" in agent_raw.lower():
                            agent_display = "💻 Разработка"
                        else:
                            agent_display = agent_raw
                        is_ok = payload.get("success", True)
                        if is_ok:
                            self._append_log("DONE", f"{agent_display} завершил работу.")
                        else:
                            self._append_log("ERR", f"{agent_display} завершился с ошибкой.")
                        self.refresh_current_view()

                elif msg_type == "voice_event":
                    ev_type, payload = data
                    if ev_type == "voice_state":
                        st = payload.get("state", "idle")
                        self._set_state(st)
                    elif ev_type == "voice_audio_level":
                        lvl = payload.get("level", 0.0)
                        if hasattr(self, "neural_core") and self.neural_core:
                            self.neural_core.set_audio_level(lvl)
                    elif ev_type == "voice_recognized":
                        txt = payload.get("text", "")
                        if txt:
                            self._append_chat("Вы (Голос)", txt)
                            self._append_log("VOICE", f"Распознано: {txt}")
                    elif ev_type == "voice_agent_result":
                        res_payload = payload.get("payload", {})
                        v_query = payload.get("query", "")
                        work_entry = self.record_work_result(res_payload, query=v_query)
                        has_err = not work_entry.get("success", True)
                        err_msg = work_entry.get("error") or ""
                        d_badge = work_entry.get("domain_badge")

                        if has_err:
                            self._set_state("error")
                            ans = f"Ошибка: {err_msg or 'Действие не выполнено.'}"
                            self._append_chat("Акакий (Голос)", ans, domain_badge=d_badge)
                            self._append_log("ERR", ans)
                        else:
                            ans = work_entry.get("message") or ""
                            chat_ans = ans
                            c_files = work_entry.get("created_files") or []
                            if c_files:
                                if not any(f in chat_ans for f in c_files):
                                    chat_ans += f"\n\n✦ Созданные артефакты:\n" + "\n".join(f"  • {f}" for f in c_files)
                                c_names = [Path(f).name for f in c_files]
                                self._append_log("DONE", f"Артефакты ({len(c_names)}): {', '.join(c_names)}")
                            artifacts = work_entry.get("artifacts") or []
                            if chat_ans:
                                self._append_chat("Акакий (Голос)", chat_ans, artifacts=artifacts, domain_badge=d_badge)
                                self._append_log("DONE", f"Голосовой ответ сформирован [{work_entry.get('type')}].")
                        self.refresh_current_view()
                    elif ev_type == "voice_mode_toggle":
                        enabled = payload.get("enabled", False) if isinstance(payload, dict) else bool(payload)
                        if not enabled and self.voice_enabled:
                            self.voice_enabled = False
                            self.btn_mic.config(text="🎙 Голос", bg="#21262d", fg=self.FG_WHITE)
                            self.chip_voice.config(text="ГОЛОС: ВЫКЛ", fg=self.FG_MUTED)
                            self._set_state("idle")
                            self._append_log("VOICE", "Голосовой режим отключён командой.")
                    elif ev_type == "voice_error":
                        err_msg = payload.get("message", "Сбой голосового сеанса") if isinstance(payload, dict) else str(payload)
                        self._set_state("error")
                        self._append_log("ERR", f"Голосовой сбой: {err_msg}")

                elif msg_type == "request_confirmation":
                    tool_name, kwargs = data
                    details = get_confirmation_details_text(tool_name, kwargs)
                    prompt = f"Требуется подтверждение для действия:\n\nИнструмент: {tool_name}\n\n{details}\n\nРазрешить выполнение?"
                    self.confirm_result = messagebox.askyesno("Подтверждение безопасности", prompt)
                    self.confirm_event.set()

                elif msg_type == "reminder_due":
                    self._handle_reminder_due(data)

                elif msg_type == "comfyui_status":
                    success, text = data
                    if hasattr(self, "chip_comfyui") and self.chip_comfyui:
                        if success:
                            self.chip_comfyui.config(
                                text="COMFYUI ●",
                                fg=self.ACCENT_GREEN,
                                bg="#091b12",
                                highlightbackground="#133b25"
                            )
                        else:
                            self.chip_comfyui.config(
                                text="COMFYUI: ВЫКЛ",
                                fg=self.ACCENT_RED,
                                bg="#210a0a",
                                highlightbackground="#441515"
                            )
                    if success:
                        logger.info(f"ComfyUI Worker: {text}")
                    else:
                        logger.warning(f"ComfyUI Worker: {text}")
                        self._append_log("ERR", f"ComfyUI Worker: {text}")

                elif msg_type == "power_off_done":
                    summary = str(data or "")
                    self._set_state("idle")
                    self._append_log("SYS", f"Модели выгружены: {summary}")
                    self._append_chat("Акакий", "Все нейросетевые модели успешно выгружены из видеопамяти. VRAM освобождена.")
                    if hasattr(self, "btn_power"):
                        self.btn_power.config(text="⏻ ВЫКЛ МОДЕЛИ", state="normal")
                    if hasattr(self, "btn_sidebar_power"):
                        self.btn_sidebar_power.config(text="⏻ Выключить модели", state="normal")

        except queue.Empty:
            pass

        if not getattr(self, "_is_closing", False):
            try:
                self._poll_after_id = self.root.after(40, self._poll_queue)
            except Exception:
                self._poll_after_id = None

    def submit_command_text(self, prompt_text: str) -> None:
        """Программно вставляет и отправляет команду через Command Bar (для чипсов и палитры)."""
        clean = str(prompt_text or "").strip()
        if not clean or getattr(self, "is_busy", False):
            return
        if hasattr(self, "cmd_input") and self.cmd_input:
            self.cmd_input.delete(0, tk.END)
            self.cmd_input.config(fg=self.FG_WHITE)
            self.cmd_input.insert(0, clean)
            self._on_send_command()

    def open_command_palette(self) -> None:
        """Открывает быструю палитру поиска и переходов Ctrl+K."""
        try:
            from ui.ux_extras import CommandPaletteDialog
            existing = getattr(self, "_palette_dialog", None)
            if existing is not None and existing.winfo_exists():
                existing.lift()
                existing.entry.focus_set()
                return
            self._palette_dialog = CommandPaletteDialog(self.root, on_execute=self._execute_palette_item)
        except Exception as e:
            logger.debug("Ошибка открытия палитры Ctrl+K: %s", e)

    def _execute_palette_item(self, item: Dict[str, str]) -> None:
        kind = item.get("kind")
        target = item.get("target", "")
        if kind == "nav":
            self._switch_section(target)
        elif kind == "pomodoro" and hasattr(self, "pomodoro_widget") and self.pomodoro_widget:
            self.pomodoro_widget.toggle()
        elif kind == "power_off":
            self._on_power_off_models()
        elif kind == "prompt" and target:
            self.submit_command_text(target)

    def _on_ctrl_v_paste(self, event=None):
        """Обработчик Ctrl+V: если в буфере изображение, прикрепляет его для inspect_image/edit_image."""
        attached = self.paste_clipboard_image()
        if attached:
            return "break"
        return None

    def paste_clipboard_image(self, grab_fn=None) -> Optional[str]:
        """Пытается сохранить изображение из буфера обмена и сделать его активным в ImageContext."""
        try:
            from ui.ux_extras import save_clipboard_image
            saved = save_clipboard_image(grab_fn=grab_fn)
            if saved is None:
                return None
            saved_str = str(saved)
            self._attached_clipboard_image = saved_str
            if hasattr(self, "agent") and self.agent is not None and hasattr(self.agent, "image_context"):
                self.agent.image_context.set_active_image(saved_str, source="clipboard", prompt="Изображение из буфера")
            if hasattr(self, "lbl_attached_img") and self.lbl_attached_img and self.lbl_attached_img.winfo_exists():
                self.lbl_attached_img.config(text=f"📎 {saved.name}")
                self.lbl_attached_img.pack(side="right", padx=(6, 8))
            if hasattr(self, "cmd_input") and self.cmd_input:
                cur = self.cmd_input.get().strip()
                if not cur or cur == self.cmd_placeholder:
                    self.cmd_input.delete(0, tk.END)
                    self.cmd_input.config(fg=self.FG_WHITE)
                    self.cmd_input.insert(0, "опиши что на картинке")
            self._append_log("INFO", f"Прикреплено изображение из буфера: {saved_str}")
            return saved_str
        except Exception as e:
            logger.debug("Ошибка вставки изображения из буфера: %s", e)
            return None

    def _on_cmd_key_release(self, event=None) -> None:
        if not hasattr(self, "cmd_input") or not self.cmd_input:
            return
        val = self.cmd_input.get()
        if val == self.cmd_placeholder or not val.startswith("/"):
            self._hide_slash_menu()
            return
        from ui.ux_extras import filter_slash_commands
        matches = filter_slash_commands(val)
        if not matches:
            self._hide_slash_menu()
            return
        self._show_slash_menu(matches)

    def _show_slash_menu(self, matches: List[Dict[str, str]]) -> None:
        self._slash_matches = matches
        if not hasattr(self, "_slash_popup") or self._slash_popup is None or not self._slash_popup.winfo_exists():
            popup = tk.Toplevel(self.root)
            popup.overrideredirect(True)
            popup.configure(bg="#161b22")
            lb = tk.Listbox(
                popup,
                bg="#0d1117", fg=self.FG_WHITE,
                selectbackground=self.ACCENT_BLUE, selectforeground="#ffffff",
                font=self.FONT_BODY, height=min(7, len(matches)), bd=1, relief="solid",
            )
            lb.pack(fill="both", expand=True)
            lb.bind("<Double-Button-1>", lambda _e: self._on_slash_selected())
            lb.bind("<Return>", lambda _e: self._on_slash_selected())
            self._slash_popup = popup
            self._slash_listbox = lb
        else:
            self._slash_listbox.delete(0, tk.END)
            self._slash_listbox.config(height=min(7, len(matches)))

        for item in matches:
            self._slash_listbox.insert(tk.END, f"{item['cmd']} — {item['desc']}")
        if matches:
            self._slash_listbox.selection_set(0)

        try:
            x = self.cmd_input.winfo_rootx()
            popup_h = min(7, len(matches)) * 22 + 8
            y = max(20, self.cmd_input.winfo_rooty() - popup_h - 6)
            self._slash_popup.geometry(f"460x{popup_h}+{x}+{y}")
        except Exception:
            pass

    def _hide_slash_menu(self) -> None:
        popup = getattr(self, "_slash_popup", None)
        if popup is not None:
            try:
                if popup.winfo_exists():
                    popup.destroy()
            except Exception:
                pass
            self._slash_popup = None

    def _on_slash_selected(self) -> None:
        lb = getattr(self, "_slash_listbox", None)
        matches = getattr(self, "_slash_matches", [])
        if lb is None or not matches:
            return
        sel = lb.curselection()
        if not sel:
            return
        item = matches[sel[0]]
        self._hide_slash_menu()
        action = item.get("action", "")
        if action.startswith("nav:"):
            self.cmd_input.delete(0, tk.END)
            self._switch_section(action.split(":", 1)[1])
            return
        if action == "pomodoro:toggle":
            self.cmd_input.delete(0, tk.END)
            if hasattr(self, "pomodoro_widget") and self.pomodoro_widget:
                self.pomodoro_widget.toggle()
            return
        insert_txt = item.get("insert", "")
        if insert_txt:
            self.cmd_input.delete(0, tk.END)
            self.cmd_input.config(fg=self.FG_WHITE)
            self.cmd_input.insert(0, insert_txt)
            self.cmd_input.focus_set()

    def _on_pomodoro_finish(self, mode: str) -> None:
        msg = "Фокус-сессия Pomodoro (25 мин) завершена! Время сделать перерыв." if mode == "work" else "Перерыв завершён! Можно вернуться к задачам."
        self._append_log("DONE", msg)
        self._append_chat("Акакий", msg)
        try:
            from tools.settings import get_app_settings
            if getattr(get_app_settings(), "notification_sound", True):
                from notifications.sound import play_system_sound
                play_system_sound()
        except Exception:
            pass

    def _update_llm_chip(self) -> None:
        """Обновляет индикатор активного LLM-движка (локальный / гибрид / облако)."""
        if not hasattr(self, "chip_ollama") or not self.chip_ollama:
            return
        try:
            if not self.chip_ollama.winfo_exists():
                return
        except Exception:
            return
        try:
            from tools.settings import get_app_settings
            s = getattr(self, "settings", None) or get_app_settings()
            mode = getattr(s, "llm_mode", "local_only")
            cloud_model = getattr(s, "cloud_model", "") or ""
            if mode == "cloud_only" and cloud_model:
                self.chip_ollama.config(
                    text=f"CLOUD: {cloud_model[:18]} ●",
                    fg=self.ACCENT_CYAN,
                    bg="#071a26",
                    highlightbackground="#12425e",
                )
            elif mode in ("cloud_with_fallback", "smart_hybrid") and cloud_model:
                self.chip_ollama.config(
                    text=f"HYBRID: {cloud_model[:15]} ●",
                    fg=self.ACCENT_CYAN,
                    bg="#071a26",
                    highlightbackground="#12425e",
                )
            else:
                self.chip_ollama.config(
                    text="QWEN3:8B ●",
                    fg=self.ACCENT_GREEN,
                    bg="#091b12",
                    highlightbackground="#133b25",
                )
        except Exception as e:
            logger.debug("Ошибка обновления индикатора LLM: %s", e)


def main():
    """Точка входа для отдельного запуска GUI."""
    from tools.settings import get_app_settings
    ollama_mgr = None
    if getattr(get_app_settings(), "llm_mode", "local_only") == "cloud_only":
        logger.info("LLM startup: режим cloud_only — запуск локального Ollama пропущен.")
    else:
        ollama_mgr = get_ollama_manager()
        success, status_msg = ollama_mgr.start_or_connect()
        if not success:
            logger.warning(f"Ollama startup: {status_msg}")
        else:
            logger.info(f"Ollama startup: {status_msg}")

    comfyui_mgr = get_comfyui_manager()

    root = tk.Tk()
    app = AkakiyGUI(root, ollama_mgr=ollama_mgr, comfyui_mgr=comfyui_mgr)
    try:
        root.mainloop()
    finally:
        try:
            comfyui_mgr.cleanup()
        except Exception:
            pass
        try:
            if ollama_mgr is not None:
                ollama_mgr.cleanup()
        except Exception:
            pass


if __name__ == "__main__":
    main()
