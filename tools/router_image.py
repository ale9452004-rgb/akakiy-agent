"""
Выделенный модуль маршрутизации изображений, критики генераций и сценариев редактирования (ImageRoutingMixin).
"""

import re
from typing import Any, Dict, Optional

CALL_PREFIX_REGEX = re.compile(
    r"^(?:(?:акакий|пожалуйста|плиз|давай(?:те)?|а\s+давай(?:те)?|слушай(?:те)?)[,\s:]*)+",
    re.IGNORECASE
)

NON_IMAGE_TARGET_PATTERN = re.compile(
    r"^(?:файл\w*|папк\w*|директори\w*|скрипт\w*|код\w*|класс\w*|функци\w*|модул\w*|тест\w*|коммит\w*|документ\w*|таблиц\w*|презентаци\w*|слайд\w*|исследован\w*|анализ\w*|задач\w*|заметк\w*|напоминан\w*|список\w*|списк\w*|план\w*|проект\w*|текст\w*|стать\w*|стих\w*|сказк\w*|рассказ\w*|истори\w*|эссе|поэм\w*|диалог\w*|ответ\w*|сообщен\w*|html\w*|css\w*|html-?форм\w*|веб-?форм\w*|api\b|бд\b|баз\w*|описан\w*|сценари\w*|промпт\w*|prompt\w*|python\w*|питон\w*|javascript\w*|js\b|typescript\w*|ts\b|программ\w*|алгоритм\w*|словами\b|парол\w*|настройк\w*|конфиг\w*|ветк\w*|репозитори\w*|уведомлен\w*)\b",
    re.IGNORECASE
)


def strip_call_prefixes(text: str) -> str:
    """Удаляет обращения и вводные слова вежливости в начале запроса."""
    stripped = CALL_PREFIX_REGEX.sub("", text).strip()
    return stripped if stripped else text


class ImageRoutingMixin:
    """Миксин детерминированного распознавания намерений генерации и редактирования изображений."""

    def match_image(self, user_input: str) -> Optional[Dict[str, Any]]:
        """
        Проверяет, является ли запрос командой генерации изображения,
        и извлекает параметры (prompt, aspect_ratio, width, height, count).
        """
        raw_trimmed = user_input.strip()
        if not raw_trimmed:
            return None

        body = strip_call_prefixes(raw_trimmed)

        verb_pattern = re.compile(
            r"^(?:(?:давай(?:те)?|а\s+давай(?:те)?|можешь|можете|сможешь|сможете|попробуй|попробуйте)\s+)?"
            r"(?:создай|создайте|создать|создадим"
            r"|сген[еи]рируй|сген[еи]рируйте|сген[еи]рировать|сген[еи]рируем"
            r"|сделай|сделайте|сделать|сделаем"
            r"|нарисуй|нарисуйте|нарисовать|нарисуем"
            r"|изобрази|изобразите|изобразить|изобразим"
            r"|отрисуй|отрисуйте|отрисовать|отрисуем)"
            r"(?:\s+мне)?(?:[,\s]+пожалуйста)?(?:\s*:\s*|[,\s]+)",
            re.IGNORECASE
        )
        verb_match = verb_pattern.match(body)
        if not verb_match:
            return None

        is_pure_draw = bool(re.match(
            r"^(?:(?:давай(?:те)?|а\s+давай(?:те)?|можешь|можете|сможешь|сможете|попробуй|попробуйте)\s+)?"
            r"(?:нарисуй|нарисуйте|нарисовать|нарисуем"
            r"|изобрази|изобразите|изобразить|изобразим"
            r"|отрисуй|отрисуйте|отрисовать|отрисуем"
            r"|сген[еи]рируй|сген[еи]рируйте|сген[еи]рировать|сген[еи]рируем)\b",
            body,
            re.IGNORECASE
        ))

        remainder = body[verb_match.end():].strip()
        if not remainder:
            return None

        if NON_IMAGE_TARGET_PATTERN.match(remainder):
            return None

        aspect_ratio = "square"
        width = 1024
        height = 1024
        count = 1

        wxh_match = re.search(r"\b(\d{3,4})\s*[xхXХ*×]\s*(\d{3,4})\b", remainder)
        if wxh_match:
            rw, rh = int(wxh_match.group(1)), int(wxh_match.group(2))
            from tools.agents.image import safe_validate_resolution
            width, height = safe_validate_resolution(rw, rh)
            aspect_ratio = "custom"
            remainder = remainder[:wxh_match.start()] + " " + remainder[wxh_match.end():]

        img_noun = r"(?:изображен\w*|картин\w*|рисун\w*|иллюстрац\w*|арт\w*|фото\w*|постер\w*|штук\w*|шт)"

        count_noun_pattern = re.compile(
            rf"\b(\d+|одно|один|одну|два|две|три|четыре|пару|пара)\s+(?:(?:квадратн\w*|широк\w*|горизонтальн\w*|альбомн\w*|пейзажн\w*|вертикальн\w*|портретн\w*|landscape|portrait|16:9|9:16|1:1)\s+)?{img_noun}\b",
            re.IGNORECASE
        )
        count_match = count_noun_pattern.search(remainder)
        if not count_match:
            count_match = re.match(
                rf"^(\d+|одно|один|одну|два|две|три|четыре|пару|пара)\s+{img_noun}\b",
                remainder,
                re.IGNORECASE
            )

        if count_match:
            raw_c = count_match.group(1).lower()
            word_map = {
                "один": 1, "одно": 1, "одну": 1,
                "два": 2, "две": 2, "три": 3, "четыре": 4,
                "пару": 2, "пара": 2
            }
            if raw_c in word_map:
                count = word_map[raw_c]
            else:
                try:
                    count = int(raw_c)
                except ValueError:
                    count = 1
            from tools.agents.image import safe_validate_count
            count = safe_validate_count(count)
            c_start = count_match.start(1)
            c_end = count_match.end(1)
            remainder = remainder[:c_start] + " " + remainder[c_end:]

        has_aspect_preset = False
        if aspect_ratio != "custom":
            m_land = re.search(
                rf"\b(широк\w*|горизонтальн\w*|альбомн\w*|пейзажн\w*|landscape|16:9)\s+{img_noun}\b"
                rf"|\b{img_noun}\s+(широк\w*|горизонтальн\w*|альбомн\w*|пейзажн\w*)\b"
                r"|,\s*(широк\w*|горизонтальн\w*|landscape|16:9)\s*$"
                r"|\b(landscape|16:9)\b",
                remainder,
                re.IGNORECASE
            )
            if m_land:
                aspect_ratio = "landscape"
                has_aspect_preset = True
                width = 1216
                height = 832
                for g_idx in range(1, 5):
                    if m_land.group(g_idx):
                        remainder = remainder[:m_land.start(g_idx)] + " " + remainder[m_land.end(g_idx):]
                        break
            else:
                m_port = re.search(
                    rf"\b(вертикальн\w*|портретн\w*|portrait|9:16)\s+{img_noun}\b"
                    rf"|\b{img_noun}\s+(вертикальн\w*|портретн\w*)\b"
                    r"|,\s*(вертикальн\w*|портретн\w*|portrait|9:16)\s*$"
                    r"|\b(portrait|9:16)\b",
                    remainder,
                    re.IGNORECASE
                )
                if m_port:
                    aspect_ratio = "portrait"
                    has_aspect_preset = True
                    width = 832
                    height = 1216
                    for g_idx in range(1, 5):
                        if m_port.group(g_idx):
                            remainder = remainder[:m_port.start(g_idx)] + " " + remainder[m_port.end(g_idx):]
                            break
                else:
                    m_sq = re.search(
                        rf"\b(квадратн\w*|квадрат|1:1)\s+{img_noun}\b"
                        rf"|\b{img_noun}\s+(квадратн\w*|квадрат|1:1)\b"
                        r"|,\s*(квадратн\w*|квадрат|1:1)\s*$"
                        r"|\b(1:1)\b",
                        remainder,
                        re.IGNORECASE
                    )
                    if m_sq:
                        aspect_ratio = "square"
                        has_aspect_preset = True
                        width = 1024
                        height = 1024
                        for g_idx in range(1, 5):
                            if m_sq.group(g_idx):
                                remainder = remainder[:m_sq.start(g_idx)] + " " + remainder[m_sq.end(g_idx):]
                                break

        noun_pattern = re.compile(
            rf"^\s*{img_noun}(?:\s*:\s*|[,\s]+|$)",
            re.IGNORECASE
        )
        has_leading_img_noun = bool(noun_pattern.search(remainder))
        remainder = noun_pattern.sub(" ", remainder)

        clean_prompt = remainder.strip().lstrip(":").strip()
        clean_prompt = re.sub(r"^(?:мне|пожалуйста)[,\s]+", "", clean_prompt, flags=re.IGNORECASE).strip()
        clean_prompt = clean_prompt.strip(".,;:!? \"'«»“”")

        if len(clean_prompt) < 2:
            return None

        if not is_pure_draw:
            if not has_leading_img_noun and not count_match and not has_aspect_preset and aspect_ratio != "custom":
                return None

        return {
            "action": "generate",
            "prompt": clean_prompt,
            "aspect_ratio": aspect_ratio,
            "width": width,
            "height": height,
            "count": count
        }

    def match_image_feedback(
        self,
        user_input: str,
        last_image: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """Распознаёт замечания, критику и запросы на исправление ранее сгенерированного изображения."""
        raw = user_input.strip()
        cleaned = strip_call_prefixes(raw)

        if re.search(r"\b(?:отредактируй|поправь|скорректируй|доработай|модифицируй)\b", cleaned, re.IGNORECASE):
            return None
        if re.search(r"^(?:убери|удали|сотри|поменяй|измени|замени|перекрась|добавь|дорисуй|пририсуй|вставь|помести)\b", cleaned, re.IGNORECASE):
            return None

        has_gen_verb = bool(re.search(
            r"\b(?:сген[еи]рировал\w*|нарисовал\w*|создал\w*|отрисовал\w*|сделал\w*|выдал\w*|вышло|получилось)\b",
            cleaned,
            re.IGNORECASE
        ))
        has_img_noun = bool(re.search(
            r"\b(?:на\s+картинк\w*|на\s+изображен\w*|на\s+рисунк\w*|на\s+фото\w*|картинк\w*|изображен\w*|рисун\w*|арт\b)\b",
            cleaned,
            re.IGNORECASE
        ))
        has_critique_phrase = bool(re.search(
            r"\b(?:а\s+я\s+просил\w*|я\s+(?:же\s+)?просил\w*|но\s+я\s+просил\w*|вместо\s+одн\w*|не\s+тот\b|не\s+то\b|неправильн\w*|ошибк\w*|лишн\w*|не\s+подходит|не\s+нравит\w*|не\s+устроил\w*|плохо\b|ужасн\w*|почему\s+(?:тут|на\s+картинке|два))\b",
            cleaned,
            re.IGNORECASE
        ))
        has_revision_verb = bool(re.search(
            r"\b(?:переделай\w*|перерисуй\w*|переген[еи]рируй\w*|исправь\w*|сделай\s+заново|повтори\s+генерац\w*)\b",
            cleaned,
            re.IGNORECASE
        ))
        has_count_discrepancy = bool(re.search(
            r"\b(?:двух\s+кот\w*.*просил\s+одн\w*|два\s+кот\w*.*одн\w*|двух\s+.*одн\w*|два\s+вместо\s+одного|лишн\w*\s+кот\w*)\b",
            cleaned,
            re.IGNORECASE
        ))

        is_critique = (
            has_count_discrepancy
            or (has_gen_verb and has_critique_phrase)
            or (has_img_noun and has_critique_phrase)
            or (has_revision_verb and (last_image is not None or has_img_noun))
            or (has_critique_phrase and last_image is not None)
        )

        if not is_critique:
            return None

        has_specific_constraint = bool(re.search(
            r"\b(?:одн[аоуеим]|одного|рыж\w*|оранжев\w*|бел\w*|черн\w*|чёрн\w*|сер\w*|на\s+пляж\w*|у\s+мор\w*|кот\w*|собак\w*|замок\w*|машин\w*)\b",
            cleaned,
            re.IGNORECASE
        ))

        last_prompt = ""
        last_width = None
        last_height = None
        last_aspect = None
        if last_image:
            if isinstance(last_image, dict):
                last_prompt = last_image.get("prompt") or last_image.get("clean_prompt") or ""
                last_width = last_image.get("width")
                last_height = last_image.get("height")
                last_aspect = last_image.get("aspect_ratio")
            elif hasattr(last_image, "get"):
                last_prompt = last_image.get("prompt", "")
                last_width = last_image.get("width")
                last_height = last_image.get("height")
                last_aspect = last_image.get("aspect_ratio")

        is_actionable = (has_specific_constraint or has_revision_verb or has_count_discrepancy)

        if is_actionable:
            merged_prompt = f"{last_prompt}, {cleaned}".strip(" ,") if last_prompt else cleaned
            return {
                "action": "revise",
                "is_revision": True,
                "prompt": merged_prompt,
                "original_prompt": last_prompt,
                "critique_details": cleaned,
                "width": last_width,
                "height": last_height,
                "aspect_ratio": last_aspect,
                "count": 1
            }

        return {
            "action": "clarify",
            "is_revision": False,
            "user_critique": cleaned,
            "original_prompt": last_prompt
        }

    def classify_image_edit_type(self, text: str) -> str:
        """Классифицирует тип запроса на модификацию изображения через EditPlanner."""
        if not hasattr(self, "_edit_planner"):
            from tools.edit_planner import EditPlanner
            self._edit_planner = EditPlanner()
        plan = self._edit_planner.plan(text)
        return plan.action_type

    def match_image_edit(
        self,
        user_input: str,
        last_image: Optional[Any] = None
    ) -> Optional[Dict[str, Any]]:
        """Универсально распознаёт намерения редактирования ранее созданного изображения (Scenario C)."""
        raw = user_input.strip()
        cleaned = strip_call_prefixes(raw)

        if re.search(
            r"^(?:(?:давай(?:те)?|а\s+давай(?:те)?|можешь|можете|сможешь|сможете|попробуй|попробуйте)\s+)?"
            r"(?:сген[еи]рируй\w*|создай\w*|нарисуй\w*|изобрази\w*|отрисуй\w*)\b",
            cleaned,
            re.IGNORECASE
        ):
            return None

        from tools.image_pillow_ops import detect_pillow_operation
        is_pillow_cmd = detect_pillow_operation(cleaned) is not None

        if not is_pillow_cmd and re.search(
            r"^сделай\s+(?:мне\s+)?(?:картинк\w*|изображен\w*|фото\w*|рисун\w*|арт\b|иллюстрац\w*|постер\w*)\b",
            cleaned,
            re.IGNORECASE
        ):
            return None

        has_img_noun = bool(re.search(
            r"\b(?:на\s+картинк\w*|в\s+картинк\w*|на\s+изображен\w*|в\s+изображен\w*|на\s+рисунк\w*|в\s+рисунк\w*|на\s+фото\w*|в\s+фото\w*|в\s+кадре|картинк\w*|изображен\w*|рисун\w*|фото\w*)\b",
            cleaned,
            re.IGNORECASE
        ))

        has_last_image = False
        source_image_path = None
        last_prompt = ""
        last_width = None
        last_height = None
        last_aspect = None

        if last_image is None:
            if hasattr(self, "image_context") and self.image_context:
                last_image = self.image_context
            elif getattr(self, "last_image", None):
                last_image = self.last_image

        if last_image is not None:
            if hasattr(last_image, "get_active_image_path"):
                source_image_path = last_image.get_active_image_path(validate_disk=False)
                last_prompt = last_image.get_active_prompt()
                has_last_image = bool(source_image_path or last_prompt)
            elif isinstance(last_image, dict):
                last_prompt = last_image.get("prompt") or last_image.get("clean_prompt") or ""
                last_width = last_image.get("width")
                last_height = last_image.get("height")
                last_aspect = last_image.get("aspect_ratio")
                created = last_image.get("created_files") or []
                source_image_path = created[0] if created else last_image.get("source_image_path")
                has_last_image = bool(source_image_path or last_prompt)

        if not has_last_image and not has_img_noun:
            return None

        if NON_IMAGE_TARGET_PATTERN.search(cleaned):
            return None

        m_keep = bool(re.search(
            r"\bоставь\s+(?:вс[её]\s+)?как\s+есть[,\s]+(?:поменяй|измени|сделай|замени|только)\b",
            cleaned,
            re.IGNORECASE
        ))

        m_explicit_edit = bool(re.search(
            r"\b(?:отредактируй|поправь|скорректируй|доработай|модифицируй)\b",
            cleaned,
            re.IGNORECASE
        )) and (has_img_noun or has_last_image)

        m_missing_obj = bool(re.search(
            r"\b(?:нет\b|не\s+хватает|отсутствует|не\s+видно|не\s+появил\w*|где\b|забыл\w*)\b.*?\b(?:чтобы\s+(?:была|был|было|были|появил\w*)|добавь|дорисуй|пририсуй|вставь|помести|расположи|сделай|отредактируй)\b",
            cleaned,
            re.IGNORECASE
        )) and (has_img_noun or has_last_image)

        m_action_verb = re.search(
            r"^(?:поменяй|измени|замени|перекрась|сделай|добавь|дорисуй|пририсуй|вставь|помести|расположи|надень|наложи|убери|удали|сотри|стереть|увеличь|уменьши|осветли|затемни|поверни|разверни|переверни|перемести|отрази|отзеркаль|обрежь|кадрируй|размой|обесцветь|конвертируй|переведи|сохрани|экспортируй|масштабируй|повысь|прибавь|убавь|очисти)\b(?:\s+(?:мне\s+)?(.+))?$",
            cleaned,
            re.IGNORECASE
        )

        is_edit_candidate = False
        if m_keep or m_explicit_edit or m_missing_obj:
            is_edit_candidate = True
        elif m_action_verb:
            remainder = m_action_verb.group(1) or ""
            if not NON_IMAGE_TARGET_PATTERN.search(remainder):
                if not re.search(r"\b(?:задач\w*|заметк\w*|напоминан\w*|список\w*|файл\w*|коммит\w*|парол\w*|репозитор\w*|ветк\w*)\b", remainder, re.IGNORECASE):
                    is_edit_candidate = True
        elif (has_img_noun or has_last_image) and re.search(
            r"\b(?:поменяй|измени|замени|перекрась|сделай|добавь|дорисуй|пририсуй|вставь|помести|расположи|нарисуй|убери|удали|отредактируй|поправь|скорректируй|доработай)\b",
            cleaned,
            re.IGNORECASE
        ):
            if not NON_IMAGE_TARGET_PATTERN.search(cleaned):
                if not re.search(r"\b(?:задач\w*|заметк\w*|напоминан\w*|список\w*|файл\w*|коммит\w*|парол\w*|репозитор\w*|ветк\w*)\b", cleaned, re.IGNORECASE):
                    is_edit_candidate = True

        if not is_edit_candidate:
            return None

        if not has_last_image:
            has_explicit_context = bool(
                m_keep or m_explicit_edit or re.search(
                    r"\b(?:на\s+картинк\w*|в\s+картинк\w*|на\s+изображен\w*|в\s+изображен\w*|на\s+рисунк\w*|в\s+рисунк\w*|на\s+фото\w*|в\s+фото\w*|в\s+кадре)\b",
                    cleaned,
                    re.IGNORECASE
                )
            )
            if not has_explicit_context:
                return None

        if getattr(self, "_edit_planner", None) is None:
            from tools.edit_planner import EditPlanner
            self._edit_planner = EditPlanner()

        plan = self._edit_planner.plan(
            instruction=cleaned,
            base_prompt=last_prompt,
            active_image_path=source_image_path
        )

        return {
            "action": "edit",
            "edit_type": plan.action_type,
            "edit_instruction": cleaned,
            "prompt": plan.compiled_prompt,
            "negative_prompt": plan.compiled_negative,
            "original_prompt": last_prompt,
            "source_image_path": source_image_path,
            "source_image": source_image_path,
            "denoise": plan.denoise,
            "recommended_mode": plan.recommended_mode,
            "requires_specialized_model": plan.requires_specialized_model,
            "what_to_change": plan.what_to_change,
            "what_to_keep": plan.what_to_keep,
            "pillow_op": plan.pillow_op,
            "pillow_params": dict(plan.pillow_params or {}),
            "width": last_width,
            "height": last_height,
            "aspect_ratio": last_aspect,
            "count": 1
        }
