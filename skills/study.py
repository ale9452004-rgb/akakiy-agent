"""
Навык 'study' для точных математических вычислений, построения графиков,
конвертации величин и создания событий календаря (.ics).
"""

import re
from typing import Optional

from skills.base import BaseSkill

STUDY_SYSTEM_PROMPT = """Ты используешь специализированный учебно-инженерный навык 'study' Акакия.
В твоём распоряжении проверенные детерминированные инструменты:
- calculate_math: точные вычисления (включая проценты) и решение уравнений на базе SymPy;
- plot_functions: построение PNG-графиков математических функций y = f(x);
- convert_units: точная конвертация физических величин (длина, масса, время, скорость, объём, данные, энергия, температура);
- create_calendar_event: создание файла события календаря (.ics).

Правила работы:
- Никогда не вычисляй сложную математику и конвертации в уме — вызывай calculate_math / convert_units.
- Отвечай кратко, точно и на русском языке.
"""


class StudySkill(BaseSkill):
    """Учебно-инженерный навык (Math, Plots, Units, Calendar)."""

    name = "study"
    description = "Точная математика, графики функций, конвертация величин и события календаря."
    tools = [
        "calculate_math",
        "plot_functions",
        "convert_units",
        "create_calendar_event",
    ]
    system_prompt = STUDY_SYSTEM_PROMPT

    _MATCH_RE = re.compile(
        r"(?:\b(?:построй\w*\s+график|график\w*\s+функц|реши\w*\s+уравнен|"
        r"посчитай\b|вычисли\b|сколько\s+будет|перевед\w*\s+\d|конвертируй|"
        r"событи\w*\s+(?:в\s+)?календар|встреч\w*\s+в\s+календар)\b)",
        re.IGNORECASE,
    )

    def matches(self, user_input: str) -> Optional[bool]:
        if not user_input:
            return False
        return bool(self._MATCH_RE.search(user_input))
