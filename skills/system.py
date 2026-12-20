"""
Навык 'system' для управления программами, окнами, буфером обмена и настройками Windows.
"""

import re
from typing import Optional

from skills.base import BaseSkill

SYSTEM_SYSTEM_PROMPT = """Ты используешь системный навык 'system' Акакия для управления Windows.
В твоём распоряжении проверенные инструменты:
- open_program / close_program: запуск и мягкое закрытие приложений Windows;
- list_windows / control_window / show_desktop: управление открытыми окнами (фокус, свернуть, развернуть, левая/правая половина экрана);
- copy_text / read_clipboard / type_text: буфер обмена и безопасная вставка текста в текстовые окна.

Правила работы:
- Потенциально опасные действия (close_program, read_clipboard, type_text) требуют подтверждения через PermissionManager.
- Отвечай кратко и точно на русском языке.
"""


class SystemSkill(BaseSkill):
    """Системный навык управления ПК и окнами Windows."""

    name = "system"
    description = "Запуск и закрытие программ, управление окнами Windows, буфер обмена."
    tools = [
        "open_program",
        "close_program",
        "list_windows",
        "control_window",
        "show_desktop",
        "copy_text",
        "read_clipboard",
        "type_text",
        "set_volume",
        "control_media",
        "set_windows_theme",
        "open_windows_settings",
        "system_status",
        "power_control",
        "take_screenshot",
    ]
    system_prompt = SYSTEM_SYSTEM_PROMPT

    _MATCH_RE = re.compile(
        r"(?:\b(?:открой|запусти|закрой)\s+(?:программ\w*|приложен\w*|блокнот|браузер|хром|телеграм|телегу|проводник|калькулятор|паинт|ворд|эксель|поверпоинт|настройки|параметры|диспетчер\s+задач)\b"
        r"|\b(?:список\s+окон|открытые\s+окна|покажи\s+окна|сверни\s+окно|разверни\s+окно|поставь\s+.*половину\s+экрана|рабочий\s+стол|буфер\s+обмена|громкост\w*|скриншот|снимок\s+экрана|статус\s+системы|нагрузк\w*|т[её]мн\w*\s+тем\w*|светл\w*\s+тем\w*|выключи\s+компьютер|заблокируй\s+компьютер)\b)",
        re.IGNORECASE,
    )

    def matches(self, user_input: str) -> Optional[bool]:
        if not user_input:
            return False
        return bool(self._MATCH_RE.search(user_input))
