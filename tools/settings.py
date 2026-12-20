"""
Модуль настроек приложения Акакия (AppSettings).

Обеспечивает централизованное хранение и персистентность пользовательских настроек:
- Звуковые уведомления (notification_sound);
- Голосовое озвучивание напоминаний (speak_reminders);
- Дополнительные пользовательские параметры.

Хранилище: data/settings.json (потокобезопасная атомарная запись через .tmp и os.replace).
"""

import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Dict, Optional, Union

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS_PATH = Path(__file__).resolve().parent.parent / "data" / "settings.json"
DEFAULT_LOCAL_MODEL = "qwen3:8b"
DEFAULT_VISION_MODEL = "qwen3-vl:4b"
DEFAULT_LLM_MODE = "local_only"
VALID_LLM_MODES = ("local_only", "cloud_with_fallback", "smart_hybrid", "cloud_only")
DEFAULT_TTS_ENGINE = "gemini_tts"
VALID_TTS_ENGINES = ("gemini_tts", "silero", "custom_clone", "sapi")
DEFAULT_TTS_VOICE = "Charon"
DEFAULT_TTS_RATE = "+0%"
DEFAULT_TTS_PITCH = "+0Hz"
DEFAULT_TTS_GEMINI_MODEL = "gemini-2.5-flash-preview-tts"
_CORE_SETTING_KEYS = (
    "notification_sound",
    "speak_reminders",
    "local_model",
    "vision_model",
    "llm_mode",
    "cloud_provider_url",
    "cloud_model",
    "cloud_share_memory",
    "cloud_allow_files",
    "allow_network_tools",
    "tts_engine",
    "tts_voice",
    "tts_rate",
    "tts_pitch",
    "tts_gemini_model",
    "tts_ref_audio",
    "tts_ref_text",
)


class AppSettings:
    """
    Класс настроек приложения с автоматической персистентностью в JSON.
    """

    def __init__(self, storage_path: Optional[Union[str, Path]] = None):
        self.storage_path = Path(storage_path) if storage_path else DEFAULT_SETTINGS_PATH
        self._lock = threading.RLock()

        # Значения по умолчанию
        self.notification_sound: bool = True
        self.speak_reminders: bool = True
        self.local_model: str = DEFAULT_LOCAL_MODEL
        self.vision_model: str = DEFAULT_VISION_MODEL
        self.llm_mode: str = DEFAULT_LLM_MODE
        self.cloud_provider_url: str = ""
        self.cloud_model: str = ""
        self.cloud_share_memory: bool = False
        self.cloud_allow_files: bool = False
        self.allow_network_tools: bool = False
        self.tts_engine: str = DEFAULT_TTS_ENGINE
        self.tts_voice: str = DEFAULT_TTS_VOICE
        self.tts_rate: str = DEFAULT_TTS_RATE
        self.tts_pitch: str = DEFAULT_TTS_PITCH
        self.tts_gemini_model: str = DEFAULT_TTS_GEMINI_MODEL
        self.tts_ref_audio: str = ""
        self.tts_ref_text: str = ""
        self.extra_settings: Dict[str, Any] = {}

        self.load()

    @staticmethod
    def _normalize_llm_mode(value: Any) -> str:
        raw = str(value or "").strip().lower()
        return raw if raw in VALID_LLM_MODES else DEFAULT_LLM_MODE

    @staticmethod
    def _normalize_tts_engine(value: Any) -> str:
        raw = str(value or "").strip().lower()
        return raw if raw in VALID_TTS_ENGINES else DEFAULT_TTS_ENGINE

    def load(self) -> bool:
        """Загружает настройки из JSON-файла, если он существует."""
        with self._lock:
            if not self.storage_path.exists():
                return False

            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                if isinstance(data, dict):
                    self.notification_sound = bool(data.get("notification_sound", True))
                    self.speak_reminders = bool(data.get("speak_reminders", True))
                    raw_local = data.get("local_model")
                    self.local_model = (
                        str(raw_local).strip()
                        if isinstance(raw_local, str) and raw_local.strip()
                        else DEFAULT_LOCAL_MODEL
                    )
                    raw_vision = data.get("vision_model")
                    self.vision_model = (
                        str(raw_vision).strip()
                        if isinstance(raw_vision, str) and raw_vision.strip()
                        else DEFAULT_VISION_MODEL
                    )
                    self.llm_mode = self._normalize_llm_mode(data.get("llm_mode"))
                    self.cloud_provider_url = str(data.get("cloud_provider_url") or "").strip()
                    self.cloud_model = str(data.get("cloud_model") or "").strip()
                    self.cloud_share_memory = bool(data.get("cloud_share_memory", False))
                    self.cloud_allow_files = bool(data.get("cloud_allow_files", False))
                    self.allow_network_tools = bool(data.get("allow_network_tools", False))
                    self.tts_engine = self._normalize_tts_engine(data.get("tts_engine"))
                    self.tts_voice = str(data.get("tts_voice") or DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
                    self.tts_rate = str(data.get("tts_rate") or DEFAULT_TTS_RATE).strip() or DEFAULT_TTS_RATE
                    self.tts_pitch = str(data.get("tts_pitch") or DEFAULT_TTS_PITCH).strip() or DEFAULT_TTS_PITCH
                    self.tts_gemini_model = str(data.get("tts_gemini_model") or DEFAULT_TTS_GEMINI_MODEL).strip() or DEFAULT_TTS_GEMINI_MODEL
                    self.tts_ref_audio = str(data.get("tts_ref_audio") or "").strip()
                    self.tts_ref_text = str(data.get("tts_ref_text") or "").strip()
                    self.extra_settings = {
                        k: v for k, v in data.items()
                        if k not in _CORE_SETTING_KEYS
                    }
                    return True
            except Exception as e:
                logger.error(f"Ошибка чтения файла настроек {self.storage_path}: {e}")
                return False

        return False

    def save(self) -> bool:
        """Атомарно сохраняет настройки в JSON-файл через временный файл."""
        with self._lock:
            try:
                self.storage_path.parent.mkdir(parents=True, exist_ok=True)
                data = self.to_dict()

                tmp_path = self.storage_path.with_suffix(".tmp")
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)

                os.replace(tmp_path, self.storage_path)
                return True
            except Exception as e:
                logger.error(f"Ошибка сохранения настроек {self.storage_path}: {e}")
                return False

    def to_dict(self) -> Dict[str, Any]:
        """Преобразует настройки в словарь."""
        with self._lock:
            res = {
                "notification_sound": self.notification_sound,
                "speak_reminders": self.speak_reminders,
                "local_model": self.local_model,
                "vision_model": self.vision_model,
                "llm_mode": self.llm_mode,
                "cloud_provider_url": self.cloud_provider_url,
                "cloud_model": self.cloud_model,
                "cloud_share_memory": self.cloud_share_memory,
                "cloud_allow_files": self.cloud_allow_files,
                "allow_network_tools": self.allow_network_tools,
                "tts_engine": self.tts_engine,
                "tts_voice": self.tts_voice,
                "tts_rate": self.tts_rate,
                "tts_pitch": self.tts_pitch,
                "tts_gemini_model": self.tts_gemini_model,
                "tts_ref_audio": self.tts_ref_audio,
                "tts_ref_text": self.tts_ref_text,
            }
            res.update(self.extra_settings)
            return res

    def from_dict(self, data: Dict[str, Any], save: bool = True) -> None:
        """Обновляет настройки из словаря."""
        if not isinstance(data, dict):
            return

        with self._lock:
            if "notification_sound" in data:
                self.notification_sound = bool(data["notification_sound"])
            if "speak_reminders" in data:
                self.speak_reminders = bool(data["speak_reminders"])
            if "local_model" in data:
                raw_local = data["local_model"]
                self.local_model = (
                    str(raw_local).strip()
                    if isinstance(raw_local, str) and raw_local.strip()
                    else DEFAULT_LOCAL_MODEL
                )
            if "vision_model" in data:
                raw_vision = data["vision_model"]
                self.vision_model = (
                    str(raw_vision).strip()
                    if isinstance(raw_vision, str) and raw_vision.strip()
                    else DEFAULT_VISION_MODEL
                )
            if "llm_mode" in data:
                self.llm_mode = self._normalize_llm_mode(data["llm_mode"])
            if "cloud_provider_url" in data:
                self.cloud_provider_url = str(data["cloud_provider_url"] or "").strip()
            if "cloud_model" in data:
                self.cloud_model = str(data["cloud_model"] or "").strip()
            if "cloud_share_memory" in data:
                self.cloud_share_memory = bool(data["cloud_share_memory"])
            if "cloud_allow_files" in data:
                self.cloud_allow_files = bool(data["cloud_allow_files"])
            if "allow_network_tools" in data:
                self.allow_network_tools = bool(data["allow_network_tools"])
            if "tts_engine" in data:
                self.tts_engine = self._normalize_tts_engine(data["tts_engine"])
            if "tts_voice" in data:
                self.tts_voice = str(data["tts_voice"] or DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
            if "tts_rate" in data:
                self.tts_rate = str(data["tts_rate"] or DEFAULT_TTS_RATE).strip() or DEFAULT_TTS_RATE
            if "tts_pitch" in data:
                self.tts_pitch = str(data["tts_pitch"] or DEFAULT_TTS_PITCH).strip() or DEFAULT_TTS_PITCH
            if "tts_gemini_model" in data:
                self.tts_gemini_model = str(data["tts_gemini_model"] or DEFAULT_TTS_GEMINI_MODEL).strip() or DEFAULT_TTS_GEMINI_MODEL
            if "tts_ref_audio" in data:
                self.tts_ref_audio = str(data["tts_ref_audio"] or "").strip()
            if "tts_ref_text" in data:
                self.tts_ref_text = str(data["tts_ref_text"] or "").strip()

            for k, v in data.items():
                if k not in _CORE_SETTING_KEYS:
                    self.extra_settings[k] = v

            if save:
                self.save()

    def get(self, key: str, default: Any = None) -> Any:
        """Получение произвольной настройки по ключу."""
        with self._lock:
            if key in _CORE_SETTING_KEYS:
                return getattr(self, key)
            return self.extra_settings.get(key, default)

    def set(self, key: str, value: Any, save: bool = True) -> None:
        """Установка произвольной настройки по ключу."""
        with self._lock:
            if key == "notification_sound":
                self.notification_sound = bool(value)
            elif key == "speak_reminders":
                self.speak_reminders = bool(value)
            elif key == "local_model":
                self.local_model = (
                    str(value).strip()
                    if isinstance(value, str) and value.strip()
                    else DEFAULT_LOCAL_MODEL
                )
            elif key == "vision_model":
                self.vision_model = (
                    str(value).strip()
                    if isinstance(value, str) and value.strip()
                    else DEFAULT_VISION_MODEL
                )
            elif key == "llm_mode":
                self.llm_mode = self._normalize_llm_mode(value)
            elif key == "cloud_provider_url":
                self.cloud_provider_url = str(value or "").strip()
            elif key == "cloud_model":
                self.cloud_model = str(value or "").strip()
            elif key == "cloud_share_memory":
                self.cloud_share_memory = bool(value)
            elif key == "cloud_allow_files":
                self.cloud_allow_files = bool(value)
            elif key == "allow_network_tools":
                self.allow_network_tools = bool(value)
            elif key == "tts_engine":
                self.tts_engine = self._normalize_tts_engine(value)
            elif key == "tts_voice":
                self.tts_voice = str(value or DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
            elif key == "tts_rate":
                self.tts_rate = str(value or DEFAULT_TTS_RATE).strip() or DEFAULT_TTS_RATE
            elif key == "tts_pitch":
                self.tts_pitch = str(value or DEFAULT_TTS_PITCH).strip() or DEFAULT_TTS_PITCH
            elif key == "tts_gemini_model":
                self.tts_gemini_model = str(value or DEFAULT_TTS_GEMINI_MODEL).strip() or DEFAULT_TTS_GEMINI_MODEL
            elif key == "tts_ref_audio":
                self.tts_ref_audio = str(value or "").strip()
            elif key == "tts_ref_text":
                self.tts_ref_text = str(value or "").strip()
            else:
                self.extra_settings[key] = value

            if save:
                self.save()


# Синглтон настроек приложения
_global_app_settings: Optional[AppSettings] = None
_global_settings_lock = threading.Lock()


def get_app_settings(storage_path: Optional[Union[str, Path]] = None) -> AppSettings:
    """Возвращает глобальный синглтон AppSettings."""
    global _global_app_settings
    with _global_settings_lock:
        if _global_app_settings is None or (storage_path is not None and _global_app_settings.storage_path != Path(storage_path)):
            _global_app_settings = AppSettings(storage_path=storage_path)
        return _global_app_settings


def reset_app_settings() -> None:
    """Сбрасывает синглтон (для изолированных тестов)."""
    global _global_app_settings
    with _global_settings_lock:
        _global_app_settings = None
