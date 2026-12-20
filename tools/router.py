"""
Модуль детерминированной маршрутизации команд Акакия (CommandRouter).

Отвечает за:
- быстрый детерминированный роутинг CLI-команд проекта (find_file, list_files, search_files);
- быстрый роутинг бытовых команд (household: tasks, notes, reminders, lists);
- распознавание команд долговременной памяти (remember, recall, forget, search, clear);
- распознавание команд управления планами (create, execute, get, clear);
- предоставление единой точки входа для fast-path без лишних LLM-вызовов.
"""

from typing import Any, Dict, Optional
import re

from tools.router_image import (
    CALL_PREFIX_REGEX,
    NON_IMAGE_TARGET_PATTERN,
    strip_call_prefixes,
    ImageRoutingMixin,
)


class CommandRouter(ImageRoutingMixin):
    """
    Детерминированный маршрутизатор команд.

    Определяет намерение пользователя по формальным синтаксическим шаблонам
    и возвращает структурированное решение о маршрутизации.
    """

    def __init__(
        self,
        edit_planner: Optional[Any] = None,
        intent_classifier: Optional[Any] = None,
        enable_intent_model: bool = True,
    ):
        self._edit_planner = edit_planner
        self._intent_classifier = intent_classifier
        self.enable_intent_model = bool(enable_intent_model)
        self._init_patterns()

    def strip_call_prefixes(self, text: str) -> str:
        """Удаляет обращения и вводные слова вежливости в начале запроса."""
        return strip_call_prefixes(text)

    def _init_patterns(self):
        # 1. Файлы проекта
        self.file_search_patterns = [
            re.compile(r"^(?:найди|найти)(?:\s+мне)?(?:\s+в\s+проекте)?\s+файл\s+([^\s,!?;:]+)$", re.IGNORECASE),
        ]
        self.list_files_exact = {
            "покажи список файлов проекта",
            "покажи файлы проекта",
            "список файлов проекта",
            "перечисли файлы проекта",
            "покажи список файлов",
            "покажи файлы",
            "список файлов",
            "перечисли файлы",
            "файлы проекта",
            "покажи мне список файлов проекта",
            "покажи мне файлы проекта",
            "покажи мне список файлов",
            "покажи мне файлы",
        }
        self.structure_exact = {
            "покажи структуру проекта",
            "покажи структуру проекта акакия",
            "структура проекта",
            "покажи мне структуру проекта",
            "покажи мне структуру проекта акакия",
        }
        self.func_pattern = re.compile(r"^(?:найди|найти)(?:\s+мне)?\s+функцию\s+([a-zA-Z_0-9]+)$", re.IGNORECASE)
        self.search_pattern = re.compile(r"^(?:поиск\s+по\s+проекту|(?:найди|найти)(?:\s+мне)?\s+в\s+проекте\s+текст)\s+(.+)$", re.IGNORECASE)

        # 2. Бытовые команды: Задачи
        self.task_create_p1 = re.compile(r"^(?:создай|добавь|новая)(?:\s+мне)?\s+задач[ауе]\s+(.+)$", re.IGNORECASE)
        self.task_create_p2 = re.compile(r"^задача:\s*(.+)$", re.IGNORECASE)
        self.task_list_all = {
            "покажи задачи", "покажи все задачи", "список задач", "мои задачи", "задачи", "показать задачи",
            "покажи мне задачи", "покажи мне все задачи", "показать мне задачи"
        }
        self.task_list_pending = {"активные задачи", "покажи активные задачи", "невыполненные задачи", "покажи мне активные задачи"}
        self.task_list_completed = {"выполненные задачи", "покажи выполненные задачи", "завершенные задачи", "покажи мне выполненные задачи"}
        self.task_done_p = re.compile(r"^(?:выполни|отметь\s+(?:выполненной|сделанной)|закрой|сделай)\s+задач[уе]\s+([#№]?\d+|.+)$", re.IGNORECASE)
        self.task_del_p1 = re.compile(r"^(?:удали|удалить|сотри)\s+задач[уие]?\s+(.+)$", re.IGNORECASE)
        self.task_del_p2 = re.compile(r"^(?:удали|удалить|сотри)\s+(?:все\s+)?(последн(?:юю|ие|их|яя)(?:\s+(?:\d+|[а-яё]+))?)\s+задач[иа-я]*$", re.IGNORECASE)

        # 3. Бытовые команды: Заметки
        self.note_create_p1 = re.compile(r"^(?:создай|добавь|новая|запиши)(?:\s+мне)?\s+заметк[ауе]\s+([^:]+?)(?:\s*:\s*|\s+текст\s+)(.+)$", re.IGNORECASE)
        self.note_create_p2 = re.compile(r"^(?:создай|добавь|новая|запиши)(?:\s+мне)?\s+заметк[ауе]\s+(.+)$", re.IGNORECASE)
        self.note_list_exact = {
            "покажи заметки", "список заметок", "мои заметки", "заметки", "показать заметки", "все заметки",
            "покажи мне заметки", "показать мне заметки", "покажи мне все заметки"
        }
        self.note_search_p = re.compile(r"^(?:найди|поиск)(?:\s+в)?\s+заметк[а-я]*\s+(.+)$", re.IGNORECASE)
        self.note_del_p1 = re.compile(r"^(?:удали|удалить|сотри)\s+заметк[уие]?\s+(.+)$", re.IGNORECASE)
        self.note_del_p2 = re.compile(r"^(?:удали|удалить|сотри)\s+(?:все\s+)?(последн(?:юю|ие|их|яя)(?:\s+(?:\d+|[а-яё]+))?)\s+заметк[иа-я]*$", re.IGNORECASE)

        # 4. Бытовые команды: Напоминания
        self.rem_create_p = re.compile(r"^(?:напомни(?:\s+мне)?|создай(?:\s+мне)?\s+напоминание|новое\s+напоминание)\s+(.+?)\s+((?:в|через|завтра|каждый|каждую|каждые|по\s+будням|ежедневно)\s+.+)$", re.IGNORECASE)
        self.rem_list_exact = {
            "покажи напоминания", "список напоминаний", "мои напоминания", "напоминания", "показать напоминания",
            "покажи мне напоминания", "показать мне напоминания"
        }
        self.rem_done_p = re.compile(r"^(?:выполни|отметь\s+(?:выполненным|сделанным)|закрой|сделай)\s+напоминани[ея]?\s+([#№]?\d+|.+)$", re.IGNORECASE)
        self.rem_del_p1 = re.compile(r"^(?:удали|удалить|сотри)\s+напоминани[ея]?\s+(.+)$", re.IGNORECASE)
        self.rem_del_p2 = re.compile(r"^(?:удали|удалить|сотри)\s+(?:все\s+)?(последн(?:ее|ие|их)(?:\s+(?:\d+|[а-яё]+))?)\s+напоминан[иеа-я]*$", re.IGNORECASE)

        # 5. Бытовые команды: Списки
        self.list_show_all = {
            "покажи списки", "список списков", "списки", "показать списки",
            "покажи мне списки", "показать мне списки"
        }
        self.list_show_p = re.compile(r"^(?:покажи|открой)(?:\s+мне)?\s+список\s+(.+)$", re.IGNORECASE)
        self.list_create_p = re.compile(r"^(?:создай|добавь|новый)(?:\s+мне)?\s+список\s+(.+)$", re.IGNORECASE)
        self.list_add_p = re.compile(r"^добавь\s+в\s+список\s+([^\s]+)\s+(.+)$", re.IGNORECASE)

        # 6. Команды памяти (Memory)
        self.mem_rem_p = re.compile(r"^(?:запомни|сохрани\s+в\s+память)[:\s]+(.+)$", re.IGNORECASE)
        self.mem_rem_result_exact = {
            "запомни результат",
            "сохрани результат",
            "сохрани результат в память",
            "сохранить результат в память",
            "запомни последний результат",
            "сохрани последний результат",
            "сохрани последний результат в память",
            "запомнить результат",
            "запомнить результат в память",
            "запомнить результат задачи",
            "сохрани результат задачи в память",
            "запомни результат задачи",
            "сохранить результат задачи",
        }
        self.mem_rem_result_p = re.compile(
            r"^(?:запомни|сохрани(?:\s+в\s+память)?)\s+(?:последний\s+)?результат(?:\s+задачи)?(?:\s+в\s+память)?\s*[:\s]+\s*(.+)$",
            re.IGNORECASE
        )
        self.mem_recall_exact = {
            "что ты помнишь",
            "что помнишь",
            "покажи память",
            "список памяти",
            "что в памяти",
            "память",
            "показать память",
            "покажи мне память",
            "показать мне память",
        }
        self.mem_forg_p = re.compile(r"^(?:забудь|удали\s+из\s+памяти)[:\s]+(.+)$", re.IGNORECASE)
        self.mem_search_p = re.compile(r"^(?:найди\s+в\s+памяти|вспомни)[:\s]+(.+)$", re.IGNORECASE)
        self.mem_clear_exact = {
            "очисти память",
            "очистить память",
            "забудь всё",
            "забудь все",
            "сбрось память",
            "сбросить память",
        }

        # 7. Команды управления планами (Planning)
        self.plan_create_p = re.compile(r"^(?:создай|составь|сделай)(?:\s+мне)?\s+план(?:\s*:\s*|\s+)(.+)$", re.IGNORECASE)
        self.plan_create_exact = {"создай план", "создать план", "составь план", "составить план", "создай мне план", "составь мне план"}
        self.plan_execute_exact = {"выполни план", "выполнить план", "запусти план"}
        self.plan_get_exact = {"покажи план", "текущий план", "показать план", "покажи мне план"}
        self.plan_clear_exact = {"очисти план", "удали план", "сбрось план"}

        # 8. Дневной брифинг (Daily Briefing)
        self.briefing_exact = {
            "что у меня сегодня",
            "что на сегодня",
            "план на день",
            "план на сегодня",
            "сводка дня",
            "сводка на сегодня",
            "дневной брифинг",
            "брифинг на сегодня",
            "что сегодня",
        }
        self.briefing_pattern = re.compile(
            r"^(?:акакий[,\s]+)?(?:что\s+(?:у\s+меня\s+)?(?:запланировано\s+)?на\s+сегодня|какие\s+планы\s+на\s+сегодня|что\s+по\s+планам\s+на\s+сегодня)\??$",
            re.IGNORECASE
        )

        # 9. Генерация изображений (Image Generation)
        self.image_with_noun_p = re.compile(
            r"^(?:акакий[,\s]+)?(?:пожалуйста[,\s]+)?(?:создай|создайте|создать|сгенерируй|сгенерируйте|сгенерировать|сделай|сделайте|сделать|нарисуй|нарисуйте|нарисовать|изобрази|изобразите|изобразить|отрисуй|отрисуйте|отрисовать)(?:\s+мне)?(?:[,\s]+пожалуйста)?\s+(?:изображение|изображения|картинку|картинки|рисунок|рисунки|иллюстрацию|иллюстрации|арт|арты|фото|фотографию|фотографии)(?:\s*:\s*|[,\s]+)(.+)$",
            re.IGNORECASE
        )
        self.image_draw_verb_p = re.compile(
            r"^(?:акакий[,\s]+)?(?:пожалуйста[,\s]+)?(?:нарисуй|нарисуйте|нарисовать|изобрази|изобразите|изобразить|отрисуй|отрисуйте|отрисовать)(?:\s+мне)?(?:[,\s]+пожалуйста)?(?:\s*:\s*|[,\s]+)(.+)$",
            re.IGNORECASE
        )

        # 10. Явный вызов субагента (Sub-Agent invocation)
        self.subagent_explicit_p = re.compile(
            r"^(?:(?:запусти|вызови|делегируй|передай)\s+(?:субагент[уа]?|агент[уа]?)|субагент|агент)\s+([a-zA-Z0-9_\-]+)(?:\s*:\s*|\s+)(.+)$",
            re.IGNORECASE
        )

    def match_memory(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос детерминированной командой памяти.
        Возвращает словарь с параметрами действия или None.
        """
        raw_trimmed = strip_call_prefixes(user_input.strip())
        normalized = raw_trimmed.lower().rstrip(".,!?;:")

        # 1. Очистить память (проверяем перед forget, чтобы "забудь всё" трактовалось как clear)
        if normalized in self.mem_clear_exact:
            return {
                "action": "clear"
            }

        # 2. Вспомнить всё / список памяти
        if normalized in self.mem_recall_exact:
            return {
                "action": "recall"
            }

        # 2.1. Сохранить результат в долговременную память
        if normalized in self.mem_rem_result_exact:
            return {
                "action": "remember_result"
            }

        m_res = self.mem_rem_result_p.match(raw_trimmed)
        if m_res:
            return {
                "action": "remember_result",
                "text": m_res.group(1).strip()
            }

        # 3. Запомнить
        m = self.mem_rem_p.match(raw_trimmed)
        if m:
            return {
                "action": "remember",
                "text": m.group(1).strip()
            }

        # 4. Забыть
        m = self.mem_forg_p.match(raw_trimmed)
        if m:
            return {
                "action": "forget",
                "target": m.group(1).strip()
            }

        # 5. Поиск в памяти
        m = self.mem_search_p.match(raw_trimmed)
        if m:
            return {
                "action": "search",
                "query": m.group(1).strip()
            }

        return None


    def match_plan(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой создания или управления планом.
        Возвращает словарь с параметрами действия или None.
        """
        raw_trimmed = strip_call_prefixes(user_input.strip())
        u_lower = raw_trimmed.lower()

        if u_lower.startswith("план:"):
            return {
                "action": "create",
                "request": raw_trimmed[5:].strip()
            }

        create_m = self.plan_create_p.match(raw_trimmed)
        if create_m:
            return {
                "action": "create",
                "request": create_m.group(1).strip()
            }

        normalized = u_lower.rstrip(".,!?;:")

        if normalized in self.plan_create_exact:
            return {
                "action": "create",
                "request": ""
            }

        if normalized in self.plan_execute_exact:
            return {
                "action": "execute"
            }

        if normalized in self.plan_get_exact:
            return {
                "action": "get"
            }

        if normalized in self.plan_clear_exact:
            return {
                "action": "clear"
            }

        return None


    def match_subagent(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет явный вызов специализированного sub-agent'а.
        Например:
        - 'субагент echo: тестовое сообщение'
        - 'запусти субагента image: нарисуй кота'
        - 'вызови агента echo привет'
        """
        raw_trimmed = strip_call_prefixes(user_input.strip())
        if not raw_trimmed:
            return None


        m = self.subagent_explicit_p.match(raw_trimmed)
        if m:
            agent_name = m.group(1).strip().lower()
            task_text = m.group(2).strip()
            if agent_name and task_text:
                return {
                    "action": "run",
                    "agent": agent_name,
                    "task": task_text
                }
        return None


    def match_presentation(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой создания презентации.
        Распознает естественные шаблоны:
        - 'создай презентацию [по/на тему/про] ...'
        - 'сделай презентацию [по/на тему/про] ...'
        - 'сгенерируй презентацию [по/на тему/про] ...'
        - 'презентация [по/на тему/про]: ...'
        - 'создай слайды [по/на тему/про] ...'
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None


        body = strip_call_prefixes(raw_trimmed)

        # 1. Шаблоны с управляющими глаголами
        verb_pattern = re.compile(
            r"^(?:создай|создайте|создать|сделай|сделайте|сделать|сгенерируй|сгенерируйте|сгенерировать|подготовь|подготовьте|подготовить)"
            r"(?:\s+мне)?\s+(?:презентаци\w*|слайд\w*)(?:\s*(?:на\s+тему|про|по|о|об))?(?:\s*:\s*|[,\s]+)",
            re.IGNORECASE
        )
        m = verb_pattern.match(body)
        if m:
            remainder = body[m.end():].strip().strip("\"'«»“”")
            if remainder:
                return {
                    "action": "create",
                    "prompt": remainder,
                    "title": remainder
                }

        # 2. Шаблоны прямого ввода темы: "презентация: <тема>" или "презентация на тему <тема>"
        intro_pattern = re.compile(
            r"^(?:презентаци\w*|слайд\w*)(?:\s*(?:на\s+тему|про|по|о|об))?(?:\s*:\s*|[,\s]+)",
            re.IGNORECASE
        )
        m2 = intro_pattern.match(body)
        if m2:
            remainder = body[m2.end():].strip().strip("\"'«»“”")
            if remainder:
                return {
                    "action": "create",
                    "prompt": remainder,
                    "title": remainder
                }

        return None


    def match_document(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой создания документа (.docx).
        Распознает естественные шаблоны:
        - 'создай документ [по/на тему/про] ...'
        - 'сделай документ [по/на тему/про] ...'
        - 'сгенерируй документ [по/на тему/про] ...'
        - 'подготовь документ [по/на тему/про] ...'
        - 'напиши документ [по/на тему/про] ...'
        - 'документ: <тема>'
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None


        body = strip_call_prefixes(raw_trimmed)

        # 1. Шаблоны с управляющими глаголами
        verb_pattern = re.compile(
            r"^(?:создай|создайте|создать|сделай|сделайте|сделать|сгенерируй|сгенерируйте|сгенерировать|подготовь|подготовьте|подготовить|напиши|напишите|написать)"
            r"(?:\s+мне)?\s+(?:документ\w*|отчет\w*)(?:\s*(?:на\s+тему|про|по|о|об))?(?:\s*:\s*|[,\s]+)",
            re.IGNORECASE
        )
        m = verb_pattern.match(body)
        if m:
            remainder = body[m.end():].strip().strip("\"'«»“”")
            if remainder:
                return {
                    "action": "create",
                    "prompt": remainder,
                    "title": remainder
                }

        # 2. Шаблоны прямого ввода темы: "документ: <тема>" или "документ на тему <тема>"
        intro_pattern = re.compile(
            r"^(?:документ\w*|отчет\w*)(?:\s*(?:на\s+тему|про|по|о|об))?(?:\s*:\s*|[,\s]+)",
            re.IGNORECASE
        )
        m2 = intro_pattern.match(body)
        if m2:
            remainder = body[m2.end():].strip().strip("\"'«»“”")
            if remainder:
                return {
                    "action": "create",
                    "prompt": remainder,
                    "title": remainder
                }

        return None

    def match_web_artifact(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой создания локального HTML веб-артефакта (WebArtifactAgent):
        квиз/викторина, флэш-карточки, автономное HTML мини-приложение.
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None
        low_full = raw_trimmed.lower()
        if re.search(r"\b(?:unittest|pytest|юнит[\s\-]*тест|автотест)\b", low_full):
            return None

        body = strip_call_prefixes(raw_trimmed)
        kind_group = (
            r"(?:(?:интерактивн\w*|автономн\w*|локальн\w*|веб|html)\s+)?"
            r"(?P<kind>викторин\w*|квиз\w*|фл[еэ]ш[\s\-]*карт\w*|карточк\w*\s+для\s+запоминан\w*"
            r"|веб[\s\-]*приложен\w*|веб[\s\-]*артефакт\w*|мини[\s\-]*приложен\w*"
            r"|html[\s\-]*(?:приложен\w*|страниц\w*|квиз\w*|калькулятор\w*|таймер\w*)"
            r"|интерактивн\w*\s+(?:тест\w*|калькулятор\w*|таймер\w*|помодоро|доск\w*))"
        )

        verb_re = re.compile(
            r"^(?:создай|создайте|создать|сделай|сделайте|сделать|сгенерируй|сгенерируйте|сгенерировать|подготовь|подготовьте|подготовить|напиши|напишите|написать|собери|собрать)"
            r"(?:\s+мне)?\s+" + kind_group + r"(?:\s*(?:на\s+тему|про|по|о|об|для))?(?:\s*:\s*|[,\s]+)?(.*)$",
            re.IGNORECASE,
        )
        m = verb_re.match(body)
        if not m:
            prefix_re = re.compile(
                r"^" + kind_group + r"(?:\s*(?:на\s+тему|про|по|о|об|для))?(?:\s*:\s*|[,\s]+)(.+)$",
                re.IGNORECASE,
            )
            m = prefix_re.match(body)

        if not m:
            return None

        kind_txt = (m.group("kind") or "").lower()
        remainder = (m.group(2) or "").strip().strip("\"'«»“”")
        if re.search(r"(?:викторин|квиз|тест)", kind_txt):
            kind = "quiz"
        elif re.search(r"(?:фл[еэ]ш|карточ)", kind_txt):
            kind = "flashcards"
        else:
            kind = "app"

        prompt = remainder or kind_txt
        return {
            "action": "create",
            "kind": kind,
            "prompt": prompt,
            "title": remainder or body,
        }


    def match_research(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой проведения исследования (ResearchAgent).
        Распознает естественные шаблоны:
        - 'исследуй [тему/вопрос/про] ...'
        - 'проведи исследование [по/на тему/про] ...'
        - 'сделай исследование [по/на тему/про] ...'
        - 'исследовать [тему/про] ...'
        - 'исследование: <тема>'
        - 'исследование [по/на тему/про] ...'
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None


        body = strip_call_prefixes(raw_trimmed)

        # 1. Шаблоны с управляющими глаголами исследования
        verb_pattern = re.compile(
            r"^(?:исследуй|исследуйте|исследовать"
            r"|(?:проведи|проведите|провести|сделай|сделайте|сделать|подготовь|подготовьте|подготовить)(?:\s+мне)?\s+исследован\w*"
            r"|(?:найди|найти|собери|собрать)(?:\s+мне)?\s+информаци\w*)"
            r"(?:\s+мне)?(?:\s+(?:на\s+тему|тему|вопрос\w*|про|по|о|об))?(?:\s*:\s*|[,\s]+)",
            re.IGNORECASE
        )
        m = verb_pattern.match(body)
        if m:
            remainder = body[m.end():].strip().strip("\"'«»“”")
            if remainder:
                return {
                    "action": "research",
                    "prompt": remainder,
                    "topic": remainder
                }

        # 2. Шаблоны прямого ввода темы: "исследование: <тема>" или "исследование на тему <тема>"
        intro_pattern = re.compile(
            r"^(?:исследован\w*|анализ\w*)(?:\s*(?:на\s+тему|про|по|о|об))?(?:\s*:\s*|[,\s]+)",
            re.IGNORECASE
        )
        m2 = intro_pattern.match(body)
        if m2:
            remainder = body[m2.end():].strip().strip("\"'«»“”")
            if remainder:
                return {
                    "action": "research",
                    "prompt": remainder,
                    "topic": remainder
                }

        return None


    def match_coding(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой для CodingAgent.
        Распознает явные и естественные шаблоны:
        - 'кодинг: <задача>'
        - 'код: <задача>'
        - 'измени код [в файле] ...'
        - 'исправь код [в файле] ...'
        - 'отредактируй [код в файле / файл] ...'
        - 'проанализируй код [в файле] ...'
        - 'примени правку / патч [к файлу] ...'
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None


        body = strip_call_prefixes(raw_trimmed)

        # 1. Шаблоны с явным префиксом: "кодинг: ...", "код: ..."
        prefix_pattern = re.compile(
            r"^(?:кодинг|coding|код)(?:\s*:\s*|[,\s]+)(.+)$",
            re.IGNORECASE
        )
        m1 = prefix_pattern.match(body)
        if m1:
            task_text = m1.group(1).strip()
            if task_text:
                return {
                    "action": "coding",
                    "prompt": task_text,
                    "task": task_text
                }

        # 2. Шаблоны с управляющими глаголами модификации и анализа кода
        verb_pattern = re.compile(
            r"^(?:(?:измени|исправь|отредактируй|обнови|модифицируй|проанализируй|проверь)(?:\s+мне)?\s+(?:код|исходный\s+код|файл|скрипт)|(?:примени|выполни)(?:\s+мне)?\s+(?:правку|патч|изменени\w*))"
            r"(?:\s+(?:в\s+файле|к\s+файлу|для\s+файла|в|к|по))?(?:\s*:\s*|[,\s]+)(.+)$",
            re.IGNORECASE
        )
        m2 = verb_pattern.match(body)
        if m2:
            remainder = m2.group(1).strip()
            if remainder:
                return {
                    "action": "coding",
                    "prompt": remainder,
                    "task": remainder
                }

        return None


    def match_file(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой для FileAgent.
        Распознает явные и естественные шаблоны:
        - 'файл: <задача>'
        - 'файлы: <задача>'
        - 'file: <задача>'
        - 'файловый агент: <задача>'
        - 'скопируй файл <src> в <dst>'
        - 'перемести файл <src> в <dst>'
        - 'переименуй файл <src> в <dst>'
        - 'метаданные файла <path>'
        - 'информация о файле <path>'
        - 'статистика файла <path>'
        - 'прочитай файл <path>'
        - 'создай файл <path> с содержимым <content>'
        - 'запиши в файл <path>: <content>'
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None


        body = strip_call_prefixes(raw_trimmed)

        # 1. Шаблоны с явным префиксом: "файл: ...", "файлы: ...", "file: ...", "файловый агент: ..."
        prefix_pattern = re.compile(
            r"^(?:файловый\s+агент|файл[ыа]?|files?)(?:\s*:\s*|[,\s]+)(.+)$",
            re.IGNORECASE
        )
        m1 = prefix_pattern.match(body)
        if m1:
            task_text = m1.group(1).strip()
            if task_text:
                return {
                    "action": "file",
                    "prompt": task_text,
                    "task": task_text
                }

        # 2. Шаблоны копирования: "скопируй [файл] <src> в [файл] <dst>"
        copy_pattern = re.compile(
            r"^(?:скопируй|скопировать|копируй|копировать|copy|cp)(?:\s+мне)?\s+(?:файл\s+)?([^\s]+)\s+(?:в|to|в\s+файл)\s+([^\s]+)$",
            re.IGNORECASE
        )
        m2 = copy_pattern.match(body)
        if m2:
            return {
                "action": "copy",
                "source": m2.group(1).strip(),
                "destination": m2.group(2).strip(),
                "prompt": body,
                "task": body
            }

        # 3. Шаблоны перемещения / переименования: "перемести / переименуй [файл] <src> в <dst>"
        move_pattern = re.compile(
            r"^(?:перемести|переместить|переименуй|переименовать|move|mv|rename)(?:\s+мне)?\s+(?:файл\s+)?([^\s]+)\s+(?:в|to|на|в\s+файл)\s+([^\s]+)$",
            re.IGNORECASE
        )
        m3 = move_pattern.match(body)
        if m3:
            return {
                "action": "move",
                "source": m3.group(1).strip(),
                "destination": m3.group(2).strip(),
                "prompt": body,
                "task": body
            }

        # 4. Шаблоны метаданных: "метаданные / информация о файле <path>"
        meta_pattern = re.compile(
            r"^(?:метаданные|информация|инфо|статистика|stat|metadata|info)(?:\s+мне)?\s+(?:о\s+файле\s+|файла\s+|файл\s+)?([^\s]+)$",
            re.IGNORECASE
        )
        m4 = meta_pattern.match(body)
        if m4:
            return {
                "action": "metadata",
                "file": m4.group(1).strip(),
                "prompt": body,
                "task": body
            }

        # 5. Шаблоны чтения файла: "прочитай / покажи содержимое файла <path>"
        read_pattern = re.compile(
            r"^(?:прочитай|прочитать|чтение|read|покажи\s+содержимое|содержимое)(?:\s+мне)?\s+(?:файла\s+|файл\s+)([^\s]+)$",
            re.IGNORECASE
        )
        m5 = read_pattern.match(body)
        if m5:
            return {
                "action": "read",
                "file": m5.group(1).strip(),
                "prompt": body,
                "task": body
            }

        # 5.1 Архивы, дубликаты и сортировка папок (Этап 41)
        if re.match(r"^(?:отмени|отменить|верни)\s+(?:последнюю\s+)?сортировк\w*", body, re.IGNORECASE):
            return {"action": "undo_sort", "prompt": body, "task": body}

        m_sort = re.match(
            r"^(?:отсортируй|отсортировать|разложи|упорядочи)\s+(?:файлы\s+в\s+папке\s+|файлы\s+в\s+|папку\s+|директорию\s+)?(.+?)(?:\s+по\s+типам)?$",
            body,
            re.IGNORECASE,
        )
        if m_sort:
            return {"action": "sort", "file": m_sort.group(1).strip().strip("\"'"), "prompt": body, "task": body}

        if re.search(r"\b(?:найди\s+дубликат\w*|поиск\s+дубликат\w*|одинаковые\s+файлы)\b", body, re.IGNORECASE):
            m_dup = re.search(r"(?:в\s+папке|в\s+директории|в)\s+([^\s\"']+|\"[^\"]+\"|'[^']+')\s*$", body, re.IGNORECASE)
            folder_val = m_dup.group(1).strip().strip("\"'") if m_dup else "."
            return {"action": "duplicates", "file": folder_val, "prompt": body, "task": body}

        m_ext = re.match(
            r"^(?:распакуй|распаковать|извлеки|unzip|extract)\s+(?:архив\s+)?([^\s]+)(?:\s+(?:в|to)\s+([^\s]+))?$",
            body,
            re.IGNORECASE,
        )
        if m_ext:
            return {
                "action": "extract",
                "source": m_ext.group(1).strip(),
                "destination": m_ext.group(2).strip() if m_ext.group(2) else None,
                "prompt": body,
                "task": body,
            }

        m_arc = re.match(
            r"^(?:упакуй|заархивируй|архивируй|сделай\s+архив|создай\s+(?:zip|архив)|zip)\s+(.+?)\s+(?:в|to|как)\s+(?:архив\s+|файл\s+)?([^\s]+)$",
            body,
            re.IGNORECASE,
        )
        if m_arc:
            return {
                "action": "archive",
                "sources": [s.strip().strip("\"'") for s in re.split(r"[,;]+", m_arc.group(1)) if s.strip()],
                "destination": m_arc.group(2).strip().strip("\"'"),
                "prompt": body,
                "task": body,
            }

        # 6. Шаблоны создания файла: "создай / запиши файл <path> с содержимым <content>"
        create_pattern = re.compile(
            r"^(?:создай|создать|запиши|записать|create|write)(?:\s+мне)?\s+(?:файл\s+)([^\s:]+)(?:\s*:\s*|\s+(?:с\s+содержимым|содержимое)\s+)(.+)$",
            re.IGNORECASE
        )
        m6 = create_pattern.match(body)
        if m6:
            return {
                "action": "create",
                "file": m6.group(1).strip(),
                "content": m6.group(2).strip(),
                "prompt": body,
                "task": body
            }

        # 7. Склейка PDF: "объедини/склей pdf a.pdf, b.pdf в out.pdf"
        m_pdf_merge = re.match(
            r"^(?:объедини|склей|слей|merge)\s+pdf\s+(?:файлы\s+)?(.+?)\s+(?:в|to|как)\s+(.+)$",
            body,
            re.IGNORECASE,
        )
        if m_pdf_merge:
            return {
                "action": "merge_pdfs",
                "sources": [s.strip().strip("\"'") for s in re.split(r"[,;]+", m_pdf_merge.group(1)) if s.strip()],
                "destination": m_pdf_merge.group(2).strip().strip("\"'"),
                "prompt": body,
                "task": body,
            }

        # 8. Извлечение страниц PDF: "извлеки страницы 1,3 из pdf doc.pdf [в out.pdf]"
        m_pdf_ext = re.match(
            r"^(?:извлеки|вырежи|разбей|extract)\s+(?:страниц\w*\s+)?(?:([0-9,\-\s]+)\s+)?(?:из\s+)?(?:pdf\s+)?([^\s\"']+\.pdf)(?:\s+(?:в|to)\s+([^\s\"']+\.pdf))?$",
            body,
            re.IGNORECASE,
        )
        if m_pdf_ext:
            return {
                "action": "extract_pdf_pages",
                "pages": (m_pdf_ext.group(1) or "1").strip(),
                "source": m_pdf_ext.group(2).strip().strip("\"'"),
                "destination": (m_pdf_ext.group(3) or "").strip().strip("\"'") or None,
                "prompt": body,
                "task": body,
            }

        return None

    def match_spreadsheet(self, user_input: str) -> Optional[Dict[str, Any]]:
        """Распознаёт команды создания Excel-таблиц (.xlsx) для SpreadsheetAgent."""
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None
        body = strip_call_prefixes(raw_trimmed)
        m = re.match(
            r"^(?:создай|создайте|создать|сделай|сделайте|сделать|сгенерируй|собери|построй)"
            r"(?:\s+мне)?\s+(?:excel[\s\-]*таблиц\w*|xlsx[\s\-]*таблиц\w*|таблиц\w*\s+excel|электронн\w*\s+таблиц\w*|таблиц\w*\s+в\s+excel)"
            r"(?:\s*(?:на\s+тему|про|по|для))?(?:\s*:\s*|[,\s]+)?(.*)$",
            body,
            re.IGNORECASE,
        )
        if not m:
            m = re.match(r"^(?:excel|xlsx|spreadsheet)(?:\s*:\s*|[,\s]+)(.+)$", body, re.IGNORECASE)
        if not m:
            return None
        prompt = (m.group(1) or "").strip().strip("\"'«»“”") or body
        return {"action": "create", "prompt": prompt, "title": prompt}


    def choose_tool(self, user_input: str) -> Dict[str, Any]:
        """
        Определяет инструмент для детерминированных fast-path команд (CLI, Household, Memory).
        Возвращает словарь вида {"tool": str | None, "arguments": dict}.
        """
        raw_trimmed = strip_call_prefixes(user_input.strip())
        raw_clean = raw_trimmed.rstrip(".,!?;:")
        normalized = raw_clean.lower()

        # =================================================
        # 0. Дневной брифинг (Daily Briefing)
        # =================================================
        if normalized in self.briefing_exact or self.briefing_pattern.match(raw_clean):
            return {
                "tool": "daily_briefing",
                "arguments": {}
            }

        # =================================================
        # 1. Поиск конкретного файла
        # =================================================
        for pattern in self.file_search_patterns:
            match = pattern.match(raw_clean)
            if match:
                filename = match.group(1).strip().rstrip(".,!?;:")
                return {
                    "tool": "find_file",
                    "arguments": {"filename": filename}
                }

        # =================================================
        # 2. Просмотр списка файлов проекта
        # =================================================
        if normalized in self.list_files_exact:
            return {
                "tool": "list_files",
                "arguments": {}
            }

        # =================================================
        # 3. Анализ структуры проекта
        # =================================================
        if normalized in self.structure_exact:
            return {
                "tool": "list_files",
                "arguments": {}
            }

        # =================================================
        # 4. Поиск функции
        # =================================================
        func_match = self.func_pattern.match(raw_clean)
        if func_match:
            search_query = f"def {func_match.group(1).strip()}"
            return {
                "tool": "search_files",
                "arguments": {"query": search_query}
            }

        # =================================================
        # 5. Поиск по проекту
        # =================================================
        search_match = self.search_pattern.match(raw_clean)
        if search_match:
            search_query = search_match.group(1).strip()
            return {
                "tool": "search_files",
                "arguments": {"query": search_query}
            }

        # =================================================
        # 6. Бытовые команды (Household)
        # =================================================

        # --- Задачи (Tasks) ---
        task_create_m = self.task_create_p1.match(raw_clean) or self.task_create_p2.match(raw_clean)
        if task_create_m:
            return {"tool": "create_task", "arguments": {"title": task_create_m.group(1).strip()}}

        if normalized in self.task_list_all:
            return {"tool": "list_tasks", "arguments": {"status": "all"}}
        if normalized in self.task_list_pending:
            return {"tool": "list_tasks", "arguments": {"status": "pending"}}
        if normalized in self.task_list_completed:
            return {"tool": "list_tasks", "arguments": {"status": "completed"}}

        task_done_m = self.task_done_p.match(raw_clean)
        if task_done_m:
            return {"tool": "complete_task", "arguments": {"task_id": task_done_m.group(1).strip()}}

        task_del_m = self.task_del_p1.match(raw_clean) or self.task_del_p2.match(raw_clean)
        if task_del_m:
            return {"tool": "delete_task", "arguments": {"task_id": task_del_m.group(1).strip()}}

        # --- Заметки (Notes) ---
        note_create_m = self.note_create_p1.match(raw_clean)
        if note_create_m:
            return {"tool": "create_note", "arguments": {"title": note_create_m.group(1).strip(), "content": note_create_m.group(2).strip()}}
        note_create_m2 = self.note_create_p2.match(raw_clean)
        if note_create_m2:
            n_text = note_create_m2.group(1).strip()
            return {"tool": "create_note", "arguments": {"title": n_text, "content": n_text}}

        if normalized in self.note_list_exact:
            return {"tool": "list_notes", "arguments": {}}

        note_search_m = self.note_search_p.match(raw_clean)
        if note_search_m:
            return {"tool": "search_notes", "arguments": {"query": note_search_m.group(1).strip()}}

        note_del_m = self.note_del_p1.match(raw_clean) or self.note_del_p2.match(raw_clean)
        if note_del_m:
            return {"tool": "delete_note", "arguments": {"note_id": note_del_m.group(1).strip()}}

        # --- Напоминания (Reminders) ---
        rem_create_m = self.rem_create_p.match(raw_clean)
        if rem_create_m:
            return {"tool": "create_reminder", "arguments": {"text": rem_create_m.group(1).strip(), "remind_at": rem_create_m.group(2).strip()}}

        if normalized in self.rem_list_exact:
            return {"tool": "list_reminders", "arguments": {}}

        rem_done_m = self.rem_done_p.match(raw_clean)
        if rem_done_m:
            return {"tool": "complete_reminder", "arguments": {"reminder_id": rem_done_m.group(1).strip()}}

        rem_del_m = self.rem_del_p1.match(raw_clean) or self.rem_del_p2.match(raw_clean)
        if rem_del_m:
            return {"tool": "delete_reminder", "arguments": {"reminder_id": rem_del_m.group(1).strip()}}

        # --- Списки (Lists) ---
        if normalized in self.list_show_all:
            return {"tool": "show_list", "arguments": {}}

        list_show_m = self.list_show_p.match(raw_clean)
        if list_show_m:
            return {"tool": "show_list", "arguments": {"name": list_show_m.group(1).strip()}}

        list_create_m = self.list_create_p.match(raw_clean)
        if list_create_m:
            return {"tool": "create_list", "arguments": {"name": list_create_m.group(1).strip()}}

        list_add_m = self.list_add_p.match(raw_clean)
        if list_add_m:
            return {"tool": "add_list_item", "arguments": {"list_name": list_add_m.group(1).strip(), "text": list_add_m.group(2).strip()}}

        # =================================================
        # 7. Память (Memory) - интеграция с match_memory
        # =================================================
        mem = self.match_memory(raw_trimmed)
        if mem:
            action = mem.get("action")
            if action == "remember":
                return {"tool": "remember", "arguments": {"text": mem.get("text", "")}}
            elif action == "recall":
                return {"tool": "recall_memory", "arguments": {}}
            elif action == "forget":
                return {"tool": "forget_memory", "arguments": {"target": mem.get("target", "")}}
            elif action == "search":
                return {"tool": "recall_memory", "arguments": {"query": mem.get("query", "")}}

        # =================================================
        # 7.5 Расходы (Expenses)
        # =================================================
        exp_res = self._match_expense_tool(raw_clean)
        if exp_res:
            return exp_res

        # =================================================
        # 8. Учебно-инженерные инструменты (Study & Math)
        # =================================================
        study_res = self._match_study_tool(raw_clean)
        if study_res:
            return study_res

        # =================================================
        # 9. Управление Windows, окнами и буфером (System)
        # =================================================
        sys_res = self._match_system_tool(raw_clean)
        if sys_res:
            return sys_res

        # По умолчанию детерминированный инструмент не выбран
        return {
            "tool": None,
            "arguments": {}
        }

    def _match_system_tool(self, raw_clean: str) -> Optional[Dict[str, Any]]:
        """Распознаёт команды запуска программ, управления окнами, буфера, медиа, системы и скриншотов."""
        low = raw_clean.lower().strip(" .!?")

        if low in ("статус системы", "состояние системы", "нагрузка на систему", "загрузка процессора"):
            return {"tool": "system_status", "arguments": {}}

        if low in ("сделай скриншот", "снимок экрана", "скриншот", "сфотографируй экран", "сними экран"):
            return {"tool": "take_screenshot", "arguments": {"window": ""}}

        m_shot = re.match(r"^(?:сделай\s+скриншот|снимок|сними)\s+окн[ао]\s+(.+)$", raw_clean, re.IGNORECASE)
        if m_shot:
            return {"tool": "take_screenshot", "arguments": {"window": m_shot.group(1).strip()}}

        if low in ("включи тёмную тему", "включи темную тему", "тёмная тема windows", "темная тема windows"):
            return {"tool": "set_windows_theme", "arguments": {"theme": "dark"}}
        if low in ("включи светлую тему", "светлая тема windows"):
            return {"tool": "set_windows_theme", "arguments": {"theme": "light"}}

        m_vol = re.match(r"^(?:поставь|установи|сделай)\s+громкость(?:\s+на)?\s+(\d{1,3})\s*%?$", low)
        if m_vol:
            return {"tool": "set_volume", "arguments": {"level": int(m_vol.group(1))}}

        if low in ("сделай громче", "громче", "прибавь звук"):
            return {"tool": "control_media", "arguments": {"action": "volume_up"}}
        if low in ("сделай тише", "тише", "убавь звук"):
            return {"tool": "control_media", "arguments": {"action": "volume_down"}}
        if low in ("выключи звук", "без звука", "включи звук", "мут", "mute"):
            return {"tool": "control_media", "arguments": {"action": "mute"}}
        if low in ("пауза", "поставь на паузу", "продолжи воспроизведение", "плей пауза"):
            return {"tool": "control_media", "arguments": {"action": "play_pause"}}
        if low in ("следующий трек", "дальше трек", "переключи на следующий трек"):
            return {"tool": "control_media", "arguments": {"action": "next"}}
        if low in ("предыдущий трек", "верни прошлый трек"):
            return {"tool": "control_media", "arguments": {"action": "previous"}}

        m_set = re.match(r"^(?:открой\s+)?(?:настройки|параметры)\s+(?:windows\s+)?([a-zа-яё\-]+)$", low)
        if m_set and m_set.group(1) not in ("акакия", "программы"):
            page_cand = m_set.group(1).strip()
            if page_cand in ("wifi", "wi-fi", "вайфай", "сеть", "блютуз", "bluetooth", "звук", "экран", "монитор", "уведомления", "питание", "батарея", "приложения", "память", "приватность", "обновление", "обновления", "персонализация"):
                return {"tool": "open_windows_settings", "arguments": {"page": page_cand}}

        if low in ("заблокируй компьютер", "блокировка экрана", "заблокируй экран"):
            return {"tool": "power_control", "arguments": {"action": "lock"}}

        if low in ("включи диктофон", "запиши голос", "начни запись голоса", "запись голоса"):
            return {"tool": "start_voice_recording", "arguments": {}}
        if low in ("выключи диктофон", "останови запись", "стоп диктофон", "останови запись голоса"):
            return {"tool": "stop_voice_recording", "arguments": {}}
        if low in ("выключи компьютер", "выключение компьютера"):
            return {"tool": "power_control", "arguments": {"action": "shutdown"}}
        if low in ("перезагрузи компьютер", "перезагрузка компьютера"):
            return {"tool": "power_control", "arguments": {"action": "restart"}}
        if low in ("отмени выключение", "отмени перезагрузку", "отмена выключения"):
            return {"tool": "power_control", "arguments": {"action": "cancel"}}

        if low in ("покажи рабочий стол", "рабочий стол", "сверни все окна"):
            return {"tool": "show_desktop", "arguments": {}}

        if low in ("список окон", "покажи окна", "покажи открытые окна", "открытые окна", "какие окна открыты"):
            return {"tool": "list_windows", "arguments": {}}

        if low in ("прочитай буфер обмена", "что в буфере обмена", "покажи буфер обмена"):
            return {"tool": "read_clipboard", "arguments": {}}

        m_copy = re.match(
            r"^(?:скопируй|положи|сохрани)\s+(?:в\s+буфер(?:\s+обмена)?)\s*[:\-]?\s*(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_copy:
            return {"tool": "copy_text", "arguments": {"text": m_copy.group(1).strip()}}

        m_side = re.match(
            r"^(?:поставь|перемести|сдвинь|прижми)\s+(?:окно\s+)?(.+?)\s+(?:на|в)\s+(левую|правую)\s+(?:половину|часть)(?:\s+экрана)?$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_side:
            side = "left" if m_side.group(2).lower().startswith("лев") else "right"
            return {"tool": "control_window", "arguments": {"name": m_side.group(1).strip(), "action": side}}

        m_win = re.match(
            r"^(сверни|разверни|переключись\s+на|активируй|фокус\s+на)\s+(?:окно\s+)?(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_win:
            verb = m_win.group(1).lower()
            act = "minimize" if verb.startswith("сверн") else ("maximize" if verb.startswith("разверн") else "focus")
            return {"tool": "control_window", "arguments": {"name": m_win.group(2).strip(), "action": act}}

        m_close = re.match(
            r"^(?:закрой|закрыть)\s+(?:программу\s+|приложение\s+|окно\s+)?(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_close:
            target = m_close.group(1).strip().strip("\"'«»")
            if target and not re.search(r"\b(?:файл|документ|вкладку|акаки)\b", target, re.IGNORECASE):
                return {"tool": "close_program", "arguments": {"name": target}}

        m_open = re.match(
            r"^(?:открой|запусти)\s+(?:мне\s+)?(?:программу\s+|приложение\s+)?(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_open:
            target = m_open.group(1).strip().strip("\"'«»")
            if target and not re.search(
                r"(?:\.[a-z0-9]{1,5}$|https?://|[\\/]|файл\w*|папк\w*|директор\w*|сайт\w*|страниц\w*|список|задач\w*|заметк\w*|субагент\w*)",
                target,
                re.IGNORECASE,
            ):
                return {"tool": "open_program", "arguments": {"name": target}}

        return None


    def _match_study_tool(self, raw_clean: str) -> Optional[Dict[str, Any]]:
        """Распознаёт точные математические, графические, конвертационные и календарные команды."""
        # 1. График функции: "построй график y = x^2 - 4 [от -5 до 5]"
        m_plot = re.match(
            r"^(?:построй|нарисуй|сделай|покажи)\s+(?:мне\s+)?график(?:\s+функци[ий])?\s*[:\-]?\s*(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_plot:
            body = m_plot.group(1).strip()
            start_x, end_x = -10.0, 10.0
            m_range = re.search(
                r"\bот\s+([+-]?\d+(?:[.,]\d+)?)\s+до\s+([+-]?\d+(?:[.,]\d+)?)\s*$",
                body,
                re.IGNORECASE,
            )
            if m_range:
                start_x = float(m_range.group(1).replace(",", "."))
                end_x = float(m_range.group(2).replace(",", "."))
                body = body[:m_range.start()].strip()
            if body:
                formulas = [f.strip() for f in re.split(r"[;,]\s*(?=[yf\d(a-zA-Z]|sin|cos|tan|tg|sqrt)", body) if f.strip()]
                return {
                    "tool": "plot_functions",
                    "arguments": {
                        "formulas": formulas or [body],
                        "start": start_x,
                        "end": end_x,
                    },
                }

        # 2. Конвертер величин: "переведи 100 км/ч в м/с"
        m_conv = re.match(
            r"^(?:переведи|конвертируй|преобразуй)\s+([+-]?\d+(?:[.,]\d+)?)\s+([^\s]+(?:\s+в\s+час)?)\s+(?:в|во)\s+(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_conv:
            return {
                "tool": "convert_units",
                "arguments": {
                    "value": m_conv.group(1).strip(),
                    "source": m_conv.group(2).strip(),
                    "target": m_conv.group(3).strip().rstrip("?.!"),
                },
            }

        # 3. Решение уравнений и калькулятор: "реши уравнение ...", "посчитай ..."
        m_eq = re.match(
            r"^(?:реши(?:\s+мне)?\s+уравнение|реши)\s*[:\-]?\s*(.+=.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_eq:
            return {"tool": "calculate_math", "arguments": {"expression": m_eq.group(1).strip().rstrip("?.!")}}

        m_calc = re.match(
            r"^(?:посчитай|вычисли|сколько\s+будет)\s*[:\-]?\s*(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_calc:
            expr = m_calc.group(1).strip().rstrip("?.!")
            if re.search(r"[\d%+\-*/^=]", expr):
                return {"tool": "calculate_math", "arguments": {"expression": expr}}

        # 4. Календарное событие: "создай событие [в календаре] <название> на <время>"
        m_cal = re.match(
            r"^(?:создай|добавь)\s+(?:мне\s+)?событие(?:\s+в\s+календар[еь])?\s+(.+?)\s+(?:на|в)\s+(завтра\s+в\s+\d{1,2}[:.]\d{2}|сегодня\s+в\s+\d{1,2}[:.]\d{2}|\d{2}\.\d{2}\.\d{4}(?:\s+\d{1,2}:\d{2})?|через\s+\d+\s+\w+.*)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_cal:
            return {
                "tool": "create_calendar_event",
                "arguments": {
                    "title": m_cal.group(1).strip().strip("\"'«»"),
                    "when": m_cal.group(2).strip(),
                },
            }

        return None


    def route(self, user_input: str, last_image: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Главная точка маршрутизации для Agent.process().

        Классифицирует входной запрос на одну из категорий:
        1. {"type": "memory", "action": ..., ...}
        2. {"type": "plan", "action": ..., ...}
        3. {"type": "tool", "tool": ..., "arguments": ...}
        4. {"type": "subagent", "agent": ..., "task": ...}
        5. {"type": "image", "action": "generate" | "revise", "prompt": ..., ...}
        6. {"type": "image_feedback_clarify", "action": "clarify", ...}
        7. {"type": None, "tool": None, "arguments": {}}
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return {"type": None, "tool": None, "arguments": {}}

        cleaned = strip_call_prefixes(raw_trimmed)

        # 0. Проверяем замечания и ревизию ранее сгенерированного изображения
        feedback = self.match_image_feedback(cleaned, last_image=last_image)
        if feedback:
            if feedback.get("action") == "revise":
                return {
                    "type": "image",
                    **feedback
                }
            elif feedback.get("action") == "clarify":
                return {
                    "type": "image_feedback_clarify",
                    **feedback
                }

        # 0.1. Проверяем редактирование ранее сгенерированного изображения (Scenario C)
        edit_route = self.match_image_edit(cleaned, last_image=last_image)
        if edit_route:
            return {
                "type": "image",
                **edit_route
            }

        # 0.2 Проверяем обучение макрокомандам и поправкам ("когда я говорю...", "я имел в виду...")
        macro_route = self.match_macro_teach(cleaned)
        if macro_route:
            return {
                "type": "macro",
                **macro_route
            }

        # 1. Проверяем команды памяти
        mem = self.match_memory(cleaned)
        if mem:
            return {
                "type": "memory",
                **mem
            }

        # 2. Проверяем команды планирования
        plan = self.match_plan(cleaned)
        if plan:
            return {
                "type": "plan",
                **plan
            }

        # 3. Проверяем детерминированные инструменты (Fast-Path)
        tool_res = self.choose_tool(cleaned)
        if tool_res.get("tool"):
            return {
                "type": "tool",
                "tool": tool_res["tool"],
                "arguments": tool_res.get("arguments", {})
            }

        # 4. Проверяем явный вызов субагента (Sub-Agent Fast-Path)
        subagent_route = self.match_subagent(cleaned)
        if subagent_route:
            if subagent_route.get("agent") == "image":
                task_txt = subagent_route.get("task", "")
                img_data = self.match_image(task_txt) or self.match_image(f"нарисуй {task_txt}")
                if img_data:
                    return {
                        "type": "image",
                        **img_data
                    }
            elif subagent_route.get("agent") == "presentation":
                task_txt = subagent_route.get("task", "")
                return {
                    "type": "presentation",
                    "action": "create",
                    "prompt": task_txt,
                    "title": task_txt
                }
            elif subagent_route.get("agent") == "document":
                task_txt = subagent_route.get("task", "")
                return {
                    "type": "document",
                    "action": "create",
                    "prompt": task_txt,
                    "title": task_txt
                }
            elif subagent_route.get("agent") == "research":
                task_txt = subagent_route.get("task", "")
                return {
                    "type": "research",
                    "action": "research",
                    "prompt": task_txt,
                    "topic": task_txt
                }
            elif subagent_route.get("agent") in ("coding", "code"):
                task_txt = subagent_route.get("task", "")
                return {
                    "type": "coding",
                    "action": "coding",
                    "prompt": task_txt,
                    "task": task_txt
                }
            elif subagent_route.get("agent") in ("file", "files", "fileagent"):
                task_txt = subagent_route.get("task", "")
                return {
                    "type": "file",
                    "action": "file",
                    "prompt": task_txt,
                    "task": task_txt
                }
            elif subagent_route.get("agent") in ("web_artifact", "web", "html"):
                task_txt = subagent_route.get("task", "")
                return {
                    "type": "web_artifact",
                    "action": "create",
                    "prompt": task_txt,
                    "title": task_txt,
                }
            elif subagent_route.get("agent") in ("spreadsheet", "excel", "xlsx"):
                task_txt = subagent_route.get("task", "")
                return {
                    "type": "spreadsheet",
                    "action": "create",
                    "prompt": task_txt,
                    "title": task_txt,
                }
            return {
                "type": "subagent",
                **subagent_route
            }

        # 5. Проверяем создание презентаций (Presentation Sub-Agent Fast-Path)
        pres_route = self.match_presentation(cleaned)
        if pres_route:
            return {
                "type": "presentation",
                **pres_route
            }

        # 6. Проверяем создание документов (Document Sub-Agent Fast-Path)
        doc_route = self.match_document(cleaned)
        if doc_route:
            return {
                "type": "document",
                **doc_route
            }

        # 6.5. Проверяем создание веб-артефактов (WebArtifactAgent Fast-Path)
        web_route = self.match_web_artifact(cleaned)
        if web_route:
            return {
                "type": "web_artifact",
                **web_route
            }

        # 6.6. Проверяем создание Excel-таблиц (SpreadsheetAgent Fast-Path)
        sheet_route = self.match_spreadsheet(cleaned)
        if sheet_route:
            return {
                "type": "spreadsheet",
                **sheet_route
            }

        # 7. Проверяем проведение исследований (Research Sub-Agent Fast-Path)
        research_route = self.match_research(cleaned)
        if research_route:
            return {
                "type": "research",
                **research_route
            }

        # 8. Проверяем задачи по коду (Coding Sub-Agent Fast-Path)
        coding_route = self.match_coding(cleaned)
        if coding_route:
            return {
                "type": "coding",
                **coding_route
            }

        # 9. Проверяем файловые операции (File Sub-Agent Fast-Path)
        file_route = self.match_file(cleaned)
        if file_route:
            return {
                "type": "file",
                **file_route
            }

        # 10. Проверяем генерацию изображений (Image Sub-Agent Fast-Path)
        image_route = self.match_image(cleaned)
        if image_route:
            return {
                "type": "image",
                **image_route
            }

        # 10.5 Неполные слоты ("напомни позвонить маме" без времени, "потратил 300 рублей" без категории)
        pending = self.match_incomplete_slot(cleaned)
        if pending:
            return pending

        # 10.6 Второй эшелон: оффлайн ML-классификатор интентов (IntentClassifier)
        if self.enable_intent_model and len(cleaned.split()) <= 7:
            ml_route = self._match_via_intent_model(cleaned)
            if ml_route:
                return ml_route

        # 11. Естественный язык / сложные запросы -> Native Tool Calling
        return {
            "type": None,
            "tool": None,
            "arguments": {}
        }

    def match_incomplete_slot(self, cleaned: str) -> Optional[Dict[str, Any]]:
        """Распознаёт команды, в которых не хватает обязательного слота (время/категория)."""
        # 1. Напоминание без времени
        m_rem = re.match(
            r"^(?:напомни|создай\s+напоминание)(?:\s+мне)?\s+(.+)$",
            cleaned,
            re.IGNORECASE,
        )
        if m_rem:
            body = m_rem.group(1).strip().rstrip("?.!")
            has_time_hint = bool(re.search(
                r"(?:\b(?:через|завтра|послезавтра|сегодня|утром|вечером|дн[её]м|ночью|кажд\w*)\b|\bв\s+\d{1,2}|\d{1,2}[:.]\d{2}|\d{2}\.\d{2})",
                body,
                re.IGNORECASE,
            ))
            is_knowledge_q = bool(re.match(
                r"^(?:о\s+ч[её]м|что\s+такое|кто\s+так(?:ой|ая|ие)|формул\w*|теорем\w*|правил\w*|как\s+)",
                body,
                re.IGNORECASE,
            ))
            if body and not has_time_hint and not is_knowledge_q:
                return {
                    "type": "pending_slot",
                    "slot_kind": "reminder_time",
                    "data": {"text": body},
                    "question": f"Когда напомнить «{body}»?",
                    "suggestions": ["Через 10 минут", "Через час", "Завтра в 9:00"],
                }

        # 2. Расход без категории ("я потратил 300 рублей")
        m_exp = re.match(
            r"^(?:я\s+)?потратил[а]?\s+(\d+(?:[.,]\d+)?)\s*(?:руб(?:л[еяьй]*)?|р\.?)?$",
            cleaned,
            re.IGNORECASE,
        )
        if m_exp:
            amt = m_exp.group(1).strip()
            return {
                "type": "pending_slot",
                "slot_kind": "expense_category",
                "data": {"amount": amt},
                "question": f"На что вы потратили {amt} руб.? Укажите категорию.",
                "suggestions": ["Еда", "Транспорт", "Покупки"],
            }

        return None

    def _match_via_intent_model(self, cleaned: str) -> Optional[Dict[str, Any]]:
        """Классифицирует короткие разговорные/ошибочные фразы через локальный IntentClassifier."""
        # Не перехватываем явные вопросы знаний, приветствия или проектные команды
        if re.match(r"^(?:кто|что\s+такое|почему|зачем|объясни|расскажи|напиши\s+код|создай\s+файл|как\s+(?:твои\s+)?дела|привет|здравствуй|спасибо)\b", cleaned, re.IGNORECASE):
            return None
        try:
            clf = self._intent_classifier
            if clf is None:
                from tools.intent_classifier import get_intent_classifier
                clf = get_intent_classifier()
                self._intent_classifier = clf
            pred = clf.predict(cleaned)
            if not pred.is_confident:
                return None
            if pred.intent == "recall_memory":
                return {"type": "memory", "action": "recall", "via_intent_model": True}
            safe_tool_intents = {
                "daily_briefing", "list_tasks", "list_reminders", "list_notes",
                "system_status", "list_windows", "show_desktop", "show_expenses",
            }
            if pred.intent in safe_tool_intents:
                return {
                    "type": "tool",
                    "tool": pred.intent,
                    "arguments": {},
                    "via_intent_model": True,
                    "confidence": pred.confidence,
                }
        except Exception:
            return None
        return None

    def match_macro_teach(self, cleaned: str) -> Optional[Dict[str, Any]]:
        """Распознаёт обучение пользовательской макрокоманде и явную поправку."""
        # 1. "когда я говорю <trigger>, <actions>"
        m_when = re.match(
            r"^(?:когда\s+я\s+(?:говорю|скажу|пишу|напишу)|если\s+я\s+(?:говорю|скажу))\s+[\"«']?(.+?)[\"»']?\s*(?:,|—|-|:|то)\s+(.+)$",
            cleaned,
            re.IGNORECASE,
        )
        if m_when:
            trig = m_when.group(1).strip().strip("\"'«»")
            acts = m_when.group(2).strip()
            if trig and acts:
                return {"action": "teach", "trigger": trig, "actions": acts}

        # 2. "запомни команду <trigger>: <actions>"
        m_cmd = re.match(
            r"^(?:запомни|создай|добавь)\s+(?:мою\s+)?(?:макрокоманду|команду)\s+[\"«']?(.+?)[\"»']?\s*(?::|—|-|->|=>)\s*(.+)$",
            cleaned,
            re.IGNORECASE,
        )
        if m_cmd:
            trig = m_cmd.group(1).strip().strip("\"'«»")
            acts = m_cmd.group(2).strip()
            if trig and acts:
                return {"action": "teach", "trigger": trig, "actions": acts}

        # 3. "покажи мои команды / список макрокоманд"
        if re.match(r"^(?:покажи|список)\s+(?:мои\s+)?(?:макрокоманд\w*|своих\s+команд|пользовательских\s+команд)\s*$", cleaned, re.IGNORECASE):
            return {"action": "list"}

        # 4. "удали макрокоманду <target>"
        m_del = re.match(r"^(?:удали|забудь)\s+(?:макрокоманду|команду)\s+(.+)$", cleaned, re.IGNORECASE)
        if m_del:
            return {"action": "delete", "target": m_del.group(1).strip().strip("\"'«»")}

        # 5. "нет, я имел в виду <command>"
        m_corr = re.match(
            r"^(?:нет[,\s]+)?(?:я\s+имел[а]?\s+в\s+виду|имелось\s+в\s+виду)\s*[:,]?\s*(.+)$",
            cleaned,
            re.IGNORECASE,
        )
        if m_corr:
            cmd = m_corr.group(1).strip()
            if cmd:
                return {"action": "correct", "command": cmd}

        return None

    def _match_expense_tool(self, raw_clean: str) -> Optional[Dict[str, Any]]:
        """Распознаёт команды записи и просмотра расходов."""
        m_add = re.match(
            r"^(?:я\s+)?(?:потратил[а]?|запиши\s+расход|расход)\s+(\d+(?:[.,]\d+)?)\s*(?:руб(?:л[еяьй]*)?|р\.?)?\s+(?:на\s+)?(.+)$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_add:
            cat = m_add.group(2).strip().rstrip(".,!?")
            if cat and not re.fullmatch(r"(?:руб(?:л[еяьй]*)?|р\.?)", cat, re.IGNORECASE):
                return {
                    "tool": "add_expense",
                    "arguments": {
                        "amount": m_add.group(1).strip(),
                        "category": cat,
                    },
                }

        m_show = re.match(
            r"^(?:покажи|выведи|сколько)\s+(?:мои\s+)?расход\w*(?:\s+за\s+(сегодня|день|неделю|месяц|вс[её]\s+время))?$",
            raw_clean,
            re.IGNORECASE,
        )
        if m_show:
            raw_p = (m_show.group(1) or "месяц").lower()
            if raw_p in ("сегодня", "день"):
                p = "today"
            elif "недел" in raw_p:
                p = "week"
            elif "вс" in raw_p:
                p = "all"
            else:
                p = "month"
            return {"tool": "show_expenses", "arguments": {"period": p}}
        return None

_router_instance: Optional[CommandRouter] = None


def get_router() -> CommandRouter:
    """Возвращает глобальный экземпляр CommandRouter."""
    global _router_instance
    if _router_instance is None:
        _router_instance = CommandRouter()
    return _router_instance
