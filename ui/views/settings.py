"""
Модульный экран настроек и диагностики (SettingsView) для Desktop Hub Акакия 2.0.
"""

import sys
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Any, Callable, Optional

from tools.backup import export_data, import_data
from tools.validation import validate_project
from ui.views.base import BaseView, _bind_hover


class SettingsView(BaseView):
    """
    Экран настроек и системной диагностики (Settings).
    Обеспечивает отображение конфигурации бэкенда, хранилищ данных, резервное копирование и валидацию.
    """

    def __init__(self, master: tk.Widget, shell: Any = None, **kwargs):
        super().__init__(master, shell=shell, **kwargs)
        self.lbl_val_res: tk.Label = None
        self.lbl_backup_res: tk.Label = None
        self.btn_toggle_sound: tk.Button = None
        self.btn_toggle_tts: tk.Button = None
        self.var_llm_mode: Optional[tk.StringVar] = None
        self.entry_cloud_url: Optional[tk.Entry] = None
        self.entry_cloud_model: Optional[tk.Entry] = None
        self.entry_cloud_key: Optional[tk.Entry] = None
        self.var_cloud_memory = None
        self.var_cloud_files = None
        self.var_allow_network = None
        self.lbl_cloud_status = None
        self.render()

    def render(self) -> None:
        """Построение интерфейса настроек и диагностики."""
        for w in self.winfo_children():
            w.destroy()

        header_row = tk.Frame(self, bg=self.BG_MAIN)
        header_row.pack(fill="x", pady=(0, 16))

        tk.Label(
            header_row,
            text="НАСТРОЙКИ И ДИАГНОСТИКА СИСТЕМЫ",
            font=(self.DISPLAY_FAMILY, 14, "bold"),
            fg=self.FG_WHITE,
            bg=self.BG_MAIN
        ).pack(side="left")

        panel = tk.Frame(self, bg=self.BG_CARD, bd=1, relief="solid")
        panel.pack(fill="both", expand=True, padx=0, pady=0)

        # 1. Секция моделей
        tk.Label(
            panel,
            text="ИНТЕЛЛЕКТУАЛЬНЫЙ БЭКЕНД",
            font=(self.DISPLAY_FAMILY, 11, "bold"),
            fg=self.ACCENT_CYAN,
            bg=self.BG_CARD
        ).pack(anchor="w", padx=20, pady=(20, 8))

        from infrastructure.ollama_manager import DEFAULT_MODEL, DEFAULT_VISION_MODEL
        raw_vision = getattr(self.settings, "vision_model", None) if self.settings is not None else None
        vision_model = raw_vision.strip() if isinstance(raw_vision, str) and raw_vision.strip() else DEFAULT_VISION_MODEL

        tk.Label(
            panel,
            text=f"• LLM Engine: Ollama Local Server (http://localhost:11434)\n"
                 f"• Основная модель (LLM): {DEFAULT_MODEL}\n"
                 f"• Vision-модель (VLM): {vision_model}\n"
                 f"• Skills Registry: project, memory, household\n"
                 f"• Context Manager: Sliding Window + Data Injection Shield",
            font=self.FONT_BODY,
            fg=self.FG_MAIN,
            bg=self.BG_CARD,
            justify="left"
        ).pack(anchor="w", padx=20, pady=(0, 16))

        # 2. Секция валидации
        tk.Label(
            panel,
            text="ПРОВЕРКА ЦЕЛОСТНОСТИ ПРОЕКТА",
            font=(self.DISPLAY_FAMILY, 11, "bold"),
            fg=self.ACCENT_GREEN,
            bg=self.BG_CARD
        ).pack(anchor="w", padx=20, pady=(10, 8))

        btn_val = tk.Button(
            panel,
            text="Запустить validate_project()",
            font=(self.UI_FAMILY, 9, "bold"),
            bg=self.ACCENT_GREEN,
            fg="#0d1117",
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self.ui_run_validation
        )
        btn_val.pack(anchor="w", padx=20, pady=(0, 8))
        _bind_hover(btn_val, self.ACCENT_GREEN, "#56d364", "#0d1117", "#0d1117")

        self.lbl_val_res = tk.Label(
            panel,
            text="",
            font=(self.MONO_FAMILY, 9),
            fg=self.FG_MUTED,
            bg=self.BG_CARD
        )
        self.lbl_val_res.pack(anchor="w", padx=20, pady=(0, 16))

        # 3. Секция хранилищ
        tk.Label(
            panel,
            text="ЛОКАЛЬНЫЕ ДАННЫЕ",
            font=(self.DISPLAY_FAMILY, 11, "bold"),
            fg=self.ACCENT_PURPLE,
            bg=self.BG_CARD
        ).pack(anchor="w", padx=20, pady=(10, 8))

        tk.Label(
            panel,
            text="• Долговременная память: data/memory.json (изолировано)\n"
                 "• Бытовой слой: data/household.json (Tasks, Reminders, Notes, Lists)\n"
                 "• Резервное копирование: безопасный экспорт/импорт в JSON с валидацией",
            font=self.FONT_BODY,
            fg=self.FG_MAIN,
            bg=self.BG_CARD,
            justify="left"
        ).pack(anchor="w", padx=20, pady=(0, 12))

        btn_box = tk.Frame(panel, bg=self.BG_CARD)
        btn_box.pack(anchor="w", padx=20, pady=(0, 10))

        btn_export = tk.Button(
            btn_box,
            text="⬆ Экспорт данных...",
            font=(self.UI_FAMILY, 9, "bold"),
            bg="#21262d",
            fg=self.FG_WHITE,
            bd=1,
            relief="solid",
            padx=14,
            pady=6,
            cursor="hand2",
            command=self.ui_export_data
        )
        btn_export.pack(side="left", padx=(0, 10))
        _bind_hover(btn_export, "#21262d", "#30363d", self.FG_WHITE, self.FG_WHITE)

        btn_import = tk.Button(
            btn_box,
            text="⬇ Импорт данных...",
            font=(self.UI_FAMILY, 9, "bold"),
            bg="#21262d",
            fg=self.FG_WHITE,
            bd=1,
            relief="solid",
            padx=14,
            pady=6,
            cursor="hand2",
            command=self.ui_import_data
        )
        btn_import.pack(side="left")
        _bind_hover(btn_import, "#21262d", "#30363d", self.FG_WHITE, self.FG_WHITE)

        self.lbl_backup_res = tk.Label(
            panel,
            text="",
            font=self.FONT_BODY,
            fg=self.FG_MUTED,
            bg=self.BG_CARD
        )
        self.lbl_backup_res.pack(anchor="w", padx=20, pady=(0, 16))

        # 4. Секция уведомлений и звука
        tk.Label(
            panel,
            text="УВЕДОМЛЕНИЯ И ЗВУК",
            font=(self.DISPLAY_FAMILY, 11, "bold"),
            fg=self.ACCENT_AMBER,
            bg=self.BG_CARD
        ).pack(anchor="w", padx=20, pady=(10, 8))

        # Ряд 1: Звук уведомлений
        row_sound = tk.Frame(panel, bg=self.BG_CARD)
        row_sound.pack(fill="x", padx=20, pady=(0, 10))

        sound_info = tk.Frame(row_sound, bg=self.BG_CARD)
        sound_info.pack(side="left", fill="x", expand=True)

        tk.Label(
            sound_info,
            text="Звук уведомлений",
            font=self.FONT_HEADING,
            fg=self.FG_WHITE,
            bg=self.BG_CARD
        ).pack(anchor="w")

        tk.Label(
            sound_info,
            text="Воспроизведение системного звука Windows при появлении уведомлений",
            font=self.FONT_BODY,
            fg=self.FG_MUTED,
            bg=self.BG_CARD
        ).pack(anchor="w")

        self.btn_toggle_sound = tk.Button(
            row_sound,
            text="",
            font=(self.UI_FAMILY, 9, "bold"),
            bd=1,
            relief="solid",
            padx=16,
            pady=4,
            cursor="hand2",
            command=self.toggle_notification_sound
        )
        self.btn_toggle_sound.pack(side="right", padx=(10, 0))

        # Ряд 2: Озвучивание напоминаний
        row_tts = tk.Frame(panel, bg=self.BG_CARD)
        row_tts.pack(fill="x", padx=20, pady=(0, 10))

        tts_info = tk.Frame(row_tts, bg=self.BG_CARD)
        tts_info.pack(side="left", fill="x", expand=True)

        tk.Label(
            tts_info,
            text="Озвучивать напоминания (TTS)",
            font=self.FONT_HEADING,
            fg=self.FG_WHITE,
            bg=self.BG_CARD
        ).pack(anchor="w")

        tk.Label(
            tts_info,
            text="Произносить текст наступившего напоминания голосом через синтезатор речи",
            font=self.FONT_BODY,
            fg=self.FG_MUTED,
            bg=self.BG_CARD
        ).pack(anchor="w")

        self.btn_toggle_tts = tk.Button(
            row_tts,
            text="",
            font=(self.UI_FAMILY, 9, "bold"),
            bd=1,
            relief="solid",
            padx=16,
            pady=4,
            cursor="hand2",
            command=self.toggle_speak_reminders
        )
        self.btn_toggle_tts.pack(side="right", padx=(10, 0))

        # Ряд 3: Кнопка проверки звука
        btn_test = tk.Button(
            panel,
            text="🔊 Проверить звук уведомления",
            font=(self.UI_FAMILY, 9, "bold"),
            bg="#21262d",
            fg=self.FG_WHITE,
            bd=1,
            relief="solid",
            padx=14,
            pady=5,
            cursor="hand2",
            command=self.test_notification_sound
        )
        btn_test.pack(anchor="w", padx=20, pady=(0, 20))
        _bind_hover(btn_test, "#21262d", "#30363d", self.FG_WHITE, self.FG_WHITE)

        self._update_sound_buttons()
        self._render_cloud_gateway_section(panel)

    def _render_cloud_gateway_section(self, panel: tk.Frame) -> None:
        """Секция настройки гибридного Cloud LLM шлюза (DPAPI + Privacy Guard)."""
        tk.Label(
            panel,
            text="ГИБРИДНЫЙ CLOUD LLM ШЛЮЗ (ЭТАП 47)",
            font=(self.DISPLAY_FAMILY, 11, "bold"),
            fg=self.ACCENT_CYAN,
            bg=self.BG_CARD
        ).pack(anchor="w", padx=20, pady=(6, 6))

        raw_mode = getattr(self.settings, "llm_mode", "local_only") if self.settings is not None else "local_only"
        cur_mode = raw_mode if isinstance(raw_mode, str) and raw_mode in ("local_only", "cloud_with_fallback", "smart_hybrid", "cloud_only") else "local_only"
        raw_url = getattr(self.settings, "cloud_provider_url", "") if self.settings is not None else ""
        cur_url = raw_url if isinstance(raw_url, str) else ""
        raw_model = getattr(self.settings, "cloud_model", "") if self.settings is not None else ""
        cur_model = raw_model if isinstance(raw_model, str) else ""
        raw_mem = getattr(self.settings, "cloud_share_memory", False) if self.settings is not None else False
        cur_mem = raw_mem if isinstance(raw_mem, bool) else False
        raw_files = getattr(self.settings, "cloud_allow_files", False) if self.settings is not None else False
        cur_files = raw_files if isinstance(raw_files, bool) else False

        has_key = False
        try:
            from tools.secrets import get_secrets_manager
            has_key = bool(get_secrets_manager().has_secret("cloud_llm_api_key"))
        except Exception:
            has_key = False

        form = tk.Frame(panel, bg=self.BG_CARD)
        form.pack(fill="x", padx=20, pady=(0, 18))

        # Режим работы LLM
        row_mode = tk.Frame(form, bg=self.BG_CARD)
        row_mode.pack(fill="x", pady=3)
        tk.Label(row_mode, text="Режим маршрутизации LLM:", font=self.FONT_BODY, fg=self.FG_MAIN, bg=self.BG_CARD, width=28, anchor="w").pack(side="left")
        self.var_llm_mode = tk.StringVar(value=cur_mode)
        opt_mode = tk.OptionMenu(row_mode, self.var_llm_mode, "local_only", "cloud_with_fallback", "smart_hybrid", "cloud_only")
        opt_mode.config(bg="#21262d", fg=self.FG_WHITE, highlightthickness=0, bd=1, relief="solid")
        opt_mode.pack(side="left", padx=(6, 0))

        # URL провайдера
        row_url = tk.Frame(form, bg=self.BG_CARD)
        row_url.pack(fill="x", pady=3)
        tk.Label(row_url, text="Provider Base URL (HTTPS):", font=self.FONT_BODY, fg=self.FG_MAIN, bg=self.BG_CARD, width=28, anchor="w").pack(side="left")
        self.entry_cloud_url = tk.Entry(row_url, bg="#0d1117", fg=self.FG_WHITE, insertbackground=self.FG_WHITE, bd=1, relief="solid", width=42)
        self.entry_cloud_url.pack(side="left", padx=(6, 0))
        if cur_url:
            self.entry_cloud_url.insert(0, cur_url)

        # Модель облачного LLM
        row_model = tk.Frame(form, bg=self.BG_CARD)
        row_model.pack(fill="x", pady=3)
        tk.Label(row_model, text="Cloud Model Name:", font=self.FONT_BODY, fg=self.FG_MAIN, bg=self.BG_CARD, width=28, anchor="w").pack(side="left")
        self.entry_cloud_model = tk.Entry(row_model, bg="#0d1117", fg=self.FG_WHITE, insertbackground=self.FG_WHITE, bd=1, relief="solid", width=42)
        self.entry_cloud_model.pack(side="left", padx=(6, 0))
        if cur_model:
            self.entry_cloud_model.insert(0, cur_model)

        # API-ключ (хранится только в Windows DPAPI data/secrets.bin)
        row_key = tk.Frame(form, bg=self.BG_CARD)
        row_key.pack(fill="x", pady=3)
        tk.Label(row_key, text="API Key (DPAPI-шифрование):", font=self.FONT_BODY, fg=self.FG_MAIN, bg=self.BG_CARD, width=28, anchor="w").pack(side="left")
        self.entry_cloud_key = tk.Entry(row_key, show="*", bg="#0d1117", fg=self.FG_WHITE, insertbackground=self.FG_WHITE, bd=1, relief="solid", width=32)
        self.entry_cloud_key.pack(side="left", padx=(6, 8))
        tk.Label(
            row_key,
            text=("🔐 Ключ сохранён" if has_key else "Ключ не задан"),
            font=(self.UI_FAMILY, 8),
            fg=(self.ACCENT_GREEN if has_key else self.FG_MUTED),
            bg=self.BG_CARD,
        ).pack(side="left")

        # Флаги приватности и сети
        raw_net = getattr(self.settings, "allow_network_tools", False) if self.settings is not None else False
        cur_net = raw_net if isinstance(raw_net, bool) else False
        self.var_cloud_memory = tk.BooleanVar(value=cur_mem)
        self.var_cloud_files = tk.BooleanVar(value=cur_files)
        self.var_allow_network = tk.BooleanVar(value=cur_net)
        tk.Checkbutton(
            form,
            text="Разрешить передачу долговременной памяти (MemoryManager) в облачный LLM",
            variable=self.var_cloud_memory,
            bg=self.BG_CARD, fg=self.FG_MAIN, selectcolor="#0d1117",
            activebackground=self.BG_CARD, activeforeground=self.FG_WHITE,
        ).pack(anchor="w", pady=(6, 2))
        tk.Checkbutton(
            form,
            text="Разрешить автоматическую отправку содержимого файлов/буфера/скриншотов в облачный LLM",
            variable=self.var_cloud_files,
            bg=self.BG_CARD, fg=self.FG_MAIN, selectcolor="#0d1117",
            activebackground=self.BG_CARD, activeforeground=self.FG_WHITE,
        ).pack(anchor="w", pady=(0, 2))
        tk.Checkbutton(
            form,
            text="Разрешить сетевые инструменты ResearchAgent (Википедия, погода, ЦБ РФ, RSS)",
            variable=self.var_allow_network,
            bg=self.BG_CARD, fg=self.FG_MAIN, selectcolor="#0d1117",
            activebackground=self.BG_CARD, activeforeground=self.FG_WHITE,
        ).pack(anchor="w", pady=(0, 8))

        btn_row = tk.Frame(form, bg=self.BG_CARD)
        btn_row.pack(anchor="w", pady=(2, 4))
        btn_save_cloud = tk.Button(
            btn_row, text="Сохранить Cloud LLM",
            font=(self.UI_FAMILY, 9, "bold"),
            bg=self.ACCENT_CYAN, fg="#0d1117", bd=0, padx=14, pady=5, cursor="hand2",
            command=self.save_cloud_settings,
        )
        btn_save_cloud.pack(side="left", padx=(0, 8))

        btn_ping_cloud = tk.Button(
            btn_row, text="Проверить связь с облаком",
            font=(self.UI_FAMILY, 9, "bold"),
            bg="#21262d", fg=self.FG_WHITE, bd=1, relief="solid", padx=14, pady=5, cursor="hand2",
            command=self.test_cloud_connection,
        )
        btn_ping_cloud.pack(side="left")

        self.lbl_cloud_status = tk.Label(form, text="", font=self.FONT_BODY, fg=self.FG_MUTED, bg=self.BG_CARD, justify="left")
        self.lbl_cloud_status.pack(anchor="w", pady=(6, 0))

    def save_cloud_settings(self) -> dict:
        """Сохраняет параметры Cloud LLM шлюза (URL/модель/режим в settings.json, ключ в DPAPI secrets.bin)."""
        mode = self.var_llm_mode.get() if self.var_llm_mode else "local_only"
        url = self.entry_cloud_url.get().strip() if self.entry_cloud_url else ""
        model = self.entry_cloud_model.get().strip() if self.entry_cloud_model else ""
        api_key = self.entry_cloud_key.get().strip() if self.entry_cloud_key else ""
        share_mem = bool(self.var_cloud_memory.get()) if self.var_cloud_memory else False
        allow_files = bool(self.var_cloud_files.get()) if self.var_cloud_files else False
        allow_net = bool(self.var_allow_network.get()) if self.var_allow_network else False

        if url:
            try:
                from tools.cloud_llm import validate_provider_url
                url = validate_provider_url(url)
            except Exception as err:
                if self.lbl_cloud_status and self.lbl_cloud_status.winfo_exists():
                    self.lbl_cloud_status.config(text=f"✗ Некорректный URL провайдера: {err}", fg=self.ACCENT_RED)
                return {"success": False, "error": str(err)}

        if self.settings is not None and hasattr(self.settings, "from_dict"):
            self.settings.from_dict({
                "llm_mode": mode,
                "cloud_provider_url": url,
                "cloud_model": model,
                "cloud_share_memory": share_mem,
                "cloud_allow_files": allow_files,
                "allow_network_tools": allow_net,
            }, save=True)

        if api_key:
            from tools.secrets import get_secrets_manager
            get_secrets_manager().set_secret("cloud_llm_api_key", api_key)
            if self.entry_cloud_key:
                self.entry_cloud_key.delete(0, "end")

        if self.shell and hasattr(self.shell, "agent") and hasattr(self.shell.agent, "refresh_ai_client"):
            try:
                self.shell.agent.refresh_ai_client()
            except Exception:
                pass
        if self.shell and hasattr(self.shell, "_update_llm_chip"):
            try:
                self.shell._update_llm_chip()
            except Exception:
                pass

        if self.lbl_cloud_status and self.lbl_cloud_status.winfo_exists():
            self.lbl_cloud_status.config(text=f"✓ Настройки шлюза сохранены (режим: {mode}).", fg=self.ACCENT_GREEN)
        return {"success": True, "llm_mode": mode}

    def test_cloud_connection(self) -> dict:
        """Проверяет соединение с настроенным OpenAI-совместимым Cloud LLM провайдером."""
        url = self.entry_cloud_url.get().strip() if self.entry_cloud_url else ""
        model = self.entry_cloud_model.get().strip() if self.entry_cloud_model else ""
        api_key = self.entry_cloud_key.get().strip() if self.entry_cloud_key else ""
        if not api_key:
            try:
                from tools.secrets import get_secrets_manager
                api_key = get_secrets_manager().get_secret("cloud_llm_api_key") or ""
            except Exception:
                api_key = ""
        try:
            from tools.cloud_llm import OpenAICompatibleClient
            client = OpenAICompatibleClient(base_url=url, model=model or "gpt-4o-mini", api_key=api_key, timeout=15)
            ok, msg = client.test_connection()
        except Exception as err:
            ok, msg = False, str(err)

        if self.lbl_cloud_status and self.lbl_cloud_status.winfo_exists():
            self.lbl_cloud_status.config(
                text=(f"✓ {msg}" if ok else f"✗ {msg}"),
                fg=(self.ACCENT_GREEN if ok else self.ACCENT_RED),
            )
        return {"success": ok, "message": msg}

    def _update_sound_buttons(self) -> None:
        """Обновляет визуальное состояние кнопок-тумблеров звука и TTS."""
        if not self.btn_toggle_sound or not self.btn_toggle_sound.winfo_exists():
            return

        sound_on = getattr(self.settings, "notification_sound", True)
        if sound_on:
            self.btn_toggle_sound.config(
                text="[ ВКЛ ]",
                bg="#112d1b",
                fg=self.ACCENT_GREEN,
                activebackground="#1b4d2e",
                activeforeground=self.ACCENT_GREEN
            )
        else:
            self.btn_toggle_sound.config(
                text="[ ВЫКЛ ]",
                bg="#21262d",
                fg=self.FG_MUTED,
                activebackground="#30363d",
                activeforeground=self.FG_MUTED
            )

        if not self.btn_toggle_tts or not self.btn_toggle_tts.winfo_exists():
            return

        tts_on = getattr(self.settings, "speak_reminders", True)
        if tts_on:
            self.btn_toggle_tts.config(
                text="[ ВКЛ ]",
                bg="#112d1b",
                fg=self.ACCENT_GREEN,
                activebackground="#1b4d2e",
                activeforeground=self.ACCENT_GREEN
            )
        else:
            self.btn_toggle_tts.config(
                text="[ ВЫКЛ ]",
                bg="#21262d",
                fg=self.FG_MUTED,
                activebackground="#30363d",
                activeforeground=self.FG_MUTED
            )

    def toggle_notification_sound(self) -> None:
        """Переключает настройку системного звука уведомлений."""
        cur = getattr(self.settings, "notification_sound", True)
        self.settings.notification_sound = not cur
        self.settings.save()
        self._update_sound_buttons()
        if self.shell and hasattr(self.shell, "_append_log"):
            status_str = "включён" if self.settings.notification_sound else "выключен"
            self.shell._append_log("SETTINGS", f"Звук уведомлений {status_str}.")

    def toggle_speak_reminders(self) -> None:
        """Переключает настройку озвучивания напоминаний через TTS."""
        cur = getattr(self.settings, "speak_reminders", True)
        self.settings.speak_reminders = not cur
        self.settings.save()
        self._update_sound_buttons()
        if self.shell and hasattr(self.shell, "_append_log"):
            status_str = "включено" if self.settings.speak_reminders else "выключено"
            self.shell._append_log("SETTINGS", f"Озвучивание напоминаний {status_str}.")

    def test_notification_sound(self) -> None:
        """Тестовое воспроизведение системного звука Windows."""
        from notifications.sound import play_system_sound
        play_system_sound()
        if self.shell and hasattr(self.shell, "_append_log"):
            self.shell._append_log("AUDIO", "Тестовый звуковой сигнал воспроизведён.")

    def refresh(self) -> None:
        """Реактивное обновление экрана настроек (контракт BaseView)."""
        self._update_sound_buttons()

    def ui_export_data(self) -> Optional[dict]:
        """Экспорт пользовательских данных в выбранный пользователем JSON-файл."""
        file_path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON Backup", "*.json"), ("All Files", "*.*")],
            title="Сохранить резервную копию Акакия"
        )
        if not file_path:
            return None

        res = export_data(
            output_path=file_path,
            household=self.household,
            memory=self.memory
        )

        if not self.lbl_backup_res or not self.lbl_backup_res.winfo_exists():
            return res

        if res.get("success"):
            self.lbl_backup_res.config(
                text=f"✓ {res.get('message')}",
                fg=self.ACCENT_GREEN
            )
            if self.shell and hasattr(self.shell, "_append_log"):
                self.shell._append_log("BACKUP", res.get("message"))
        else:
            self.lbl_backup_res.config(
                text=f"✗ {res.get('error')}",
                fg=self.ACCENT_RED
            )
        return res

    def ui_import_data(self) -> Optional[dict]:
        """Импорт пользовательских данных из выбранного JSON-файла."""
        file_path = filedialog.askopenfilename(
            defaultextension=".json",
            filetypes=[("JSON Backup", "*.json"), ("All Files", "*.*")],
            title="Выберите файл резервной копии Акакия"
        )
        if not file_path:
            return None

        confirm = messagebox.askyesno(
            "Подтверждение импорта",
            f"Вы уверены, что хотите восстановить данные из файла:\n{file_path}?\n\n"
            "Текущие задачи, напоминания, заметки, списки и память будут заменены."
        )
        if not confirm:
            return None

        res = import_data(
            input_path=file_path,
            household=self.household,
            memory=self.memory
        )

        if not self.lbl_backup_res or not self.lbl_backup_res.winfo_exists():
            return res

        if res.get("success"):
            self.lbl_backup_res.config(
                text=f"✓ {res.get('message')}",
                fg=self.ACCENT_GREEN
            )
            if self.shell:
                if hasattr(self.shell, "_append_log"):
                    self.shell._append_log("BACKUP", res.get("message"))
                if hasattr(self.shell, "refresh_current_view"):
                    self.shell.refresh_current_view()
        else:
            self.lbl_backup_res.config(
                text=f"✗ {res.get('error')}",
                fg=self.ACCENT_RED
            )
        return res

    def ui_run_validation(self, val_func: Optional[Callable[[], dict]] = None) -> dict:
        """Запуск проверки целостности проекта и вывод статуса."""
        if val_func is None:
            gui_mod = sys.modules.get("gui")
            val_func = getattr(gui_mod, "validate_project", validate_project) if gui_mod else validate_project

        res = val_func()
        if not self.lbl_val_res or not self.lbl_val_res.winfo_exists():
            return res

        if res.get("success"):
            self.lbl_val_res.config(
                text=f"✓ Проект валиден: проверено {res.get('files_checked')} файлов, 0 синтаксических ошибок.",
                fg=self.ACCENT_GREEN
            )
        else:
            self.lbl_val_res.config(
                text=f"✗ Ошибки валидации: {res.get('errors')}",
                fg=self.ACCENT_RED
            )
        return res
