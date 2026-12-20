import inspect
import logging
from pathlib import Path

import json

import re
import threading

logger = logging.getLogger(__name__)

from ollama_client import OllamaClient

from tools.dispatcher import dispatch

from tools.planner import Planner

from tools.plan_executor import PlanExecutor

from tools.teamwork import TeamworkCoordinator

from tools.registry import TOOLS, get_tools_schema
from tools.memory import get_memory_manager
from tools.context import ContextManager, get_context_manager
from skills.registry import get_skill_registry

from tools.edit_preparer import EditPreparer
from tools.summary import format_task_summary
from tools.router import CommandRouter, get_router
from tools.agents import AgentContext, AgentResult, get_agent_registry

_DEFAULT_BRIDGE = object()

_IMAGE_TOOL_NAMES = (
    "generate_image",
    "edit_image",
    "inspect_image",
    "get_active_image",
    "select_image",
)

_IMAGE_QUERY_HARD_RE = re.compile(
    r"(?:\b(?:картинк\w*|изображен\w*|рисун\w*|фото\w*|сним\w*|иллюстрац\w*|коллаж\w*|кадр\w*|сцен\w*|портрет\w*|пейзаж\w*|натюрморт\w*|png|sdxl|controlnet|inpaint\w*|bbox|зрен\w*|exif)\b"
    r"|\b(?:нарису\w*|сгенерир\w*|отредактир\w*|перерису\w*|изуч\w*\s+глазами|через\s+зрен\w*|с\s+помощью\s+зрен\w*)\b)",
    re.IGNORECASE,
)

_IMAGE_QUERY_SOFT_RE = re.compile(
    r"\b(?:увидет\w*|видн\w*|выгляд\w*|перекрас\w*|убер\w*|дорису\w*|прирису\w*|преврат\w*|осветл\w*|затемн\w*|фон\w*|освещен\w*)\b",
    re.IGNORECASE,
)

_NON_IMAGE_GUARD_RE = re.compile(
    r"\b(?:код\w*|файл\w*|проект\w*|git\w*|коммит\w*|терминал\w*|команд\w*|скрипт\w*|тест\w*|python|задач\w*|заметк\w*|напоминан\w*|спис\w*|памят\w*|брифинг\w*|систем\w*|директор\w*|папк\w*)\b",
    re.IGNORECASE,
)

class Agent:
    """
    Главный интеллектуальный агент Акакия.

    Отвечает за:
    - понимание запроса пользователя;
    - выбор инструмента и навыка;
    - создание и выполнение планов;
    - координацию специализированных под-агентов (Sub-Agents);
    - подготовку изменений файлов;
    - координацию единого контекста диалога и памяти.
    """

    def __init__(self, memory_manager=None, context_manager=None, ai_client=None, skill_registry=None, router=None, agent_registry=None, permission_manager=None, bridge=_DEFAULT_BRIDGE, image_context_path=None, enable_llm_image_routing=None, macro_manager=None):
        self._process_lock = threading.RLock()
        mem = memory_manager or get_memory_manager()
        self.context_manager = context_manager or ContextManager(memory_manager=mem)
        self.skill_registry = skill_registry or get_skill_registry()
        self.router = router or CommandRouter()
        self.agent_registry = agent_registry or get_agent_registry()
        from tools.permissions import get_permission_manager
        self.permission_manager = permission_manager or get_permission_manager()
        self._custom_ai_client = ai_client is not None
        self.ai = ai_client or self._build_default_ai_client()
        from tools.macros import get_macro_manager
        self.macro_manager = macro_manager if macro_manager is not None else get_macro_manager()
        self._last_user_phrase = ""
        self._inside_macro_exec = False
        self._pending_slot = None
        self.edit_preparer = EditPreparer(self.ai)
        self.planner = Planner(context_manager=self.context_manager, ai_client=self.ai)
        self.executor = PlanExecutor(self)
        self.teamwork = TeamworkCoordinator(self)
        if bridge is _DEFAULT_BRIDGE:
            try:
                from agents.bootstrap import ensure_default_domain_agents
                ensure_default_domain_agents()
                from agents.bridge import MultiAgentBridge
                self.bridge = MultiAgentBridge()
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning("Не удалось инициализировать MultiAgentBridge: %s", e)
                self.bridge = None
        else:
            self.bridge = bridge
        self._last_result = None
        from tools.image_context import ImageContextTracker
        self.image_context = ImageContextTracker(storage_path=image_context_path)
        self._last_image_result = None
        from tools.edit_planner import EditPlanner
        self.edit_planner = EditPlanner(ai_client=getattr(self, "ai", None))
        if hasattr(self, "router") and self.router is not None:
            if not getattr(self.router, "_edit_planner", None):
                self.router._edit_planner = self.edit_planner
        if enable_llm_image_routing is not None:
            self.enable_llm_image_routing = bool(enable_llm_image_routing)
        else:
            self.enable_llm_image_routing = False
        self._sync_memory_to_system_prompt()

    @property
    def memory(self):
        return self.context_manager.memory_manager

    @memory.setter
    def memory(self, val):
        self.context_manager.memory_manager = val

    def _build_default_ai_client(self):
        """Создаёт локальный или гибридный LLM-клиент на основе AppSettings и DPAPI-секретов."""
        local_model = None
        try:
            from tools.settings import get_app_settings
            settings = get_app_settings()
            cfg_local = getattr(settings, "local_model", None)
            if isinstance(cfg_local, str) and cfg_local.strip():
                local_model = cfg_local.strip()
        except Exception:
            settings = None

        local_client = OllamaClient(model=local_model)
        try:
            if settings is None:
                from tools.settings import get_app_settings
                settings = get_app_settings()
            mode = getattr(settings, "llm_mode", "local_only") or "local_only"
            provider_url = getattr(settings, "cloud_provider_url", "") or ""
            cloud_model = getattr(settings, "cloud_model", "") or ""
            allow_files = bool(getattr(settings, "cloud_allow_files", False))

            if mode == "local_only" or not provider_url.strip() or not cloud_model.strip():
                if self.permission_manager is not None and hasattr(self.permission_manager, "set_cloud_privacy"):
                    self.permission_manager.set_cloud_privacy(False, False)
                return local_client

            api_key = ""
            try:
                from tools.secrets import get_secrets_manager
                api_key = get_secrets_manager().get_secret("cloud_llm_api_key") or ""
            except Exception as sec_err:
                logger.warning("Не удалось прочитать ключ облачного LLM из DPAPI: %s", sec_err)

            from tools.cloud_llm import OpenAICompatibleClient, HybridLLMClient
            cloud_client = OpenAICompatibleClient(
                base_url=provider_url,
                model=cloud_model,
                api_key=api_key,
            )
            if self.permission_manager is not None and hasattr(self.permission_manager, "set_cloud_privacy"):
                self.permission_manager.set_cloud_privacy(True, allow_files=allow_files)
            return HybridLLMClient(
                local_client=local_client,
                cloud_client=cloud_client,
                mode=mode,
            )
        except Exception as e:
            logger.warning("Ошибка инициализации гибридного LLM-клиента (%s), используется OllamaClient", e)
            if self.permission_manager is not None and hasattr(self.permission_manager, "set_cloud_privacy"):
                self.permission_manager.set_cloud_privacy(False, False)
            return local_client

    def refresh_ai_client(self) -> None:
        """Пересобирает LLM-клиент после изменения настроек без перезапуска приложения."""
        if getattr(self, "_custom_ai_client", False):
            return
        self.ai = self._build_default_ai_client()
        self.edit_preparer = EditPreparer(self.ai)
        self.planner = Planner(context_manager=self.context_manager, ai_client=self.ai)
        if hasattr(self, "edit_planner") and self.edit_planner is not None:
            self.edit_planner.ai = self.ai

    def remember_result(self, result, title=None, tags=None, source="agent"):
        """
        Явно сохраняет результат задачи в долговременную Persistent Memory.
        """
        return self.memory.remember_result(
            result=result,
            title=title,
            tags=tags,
            source=source
        )

    def _sync_memory_to_system_prompt(self):
        """
        Устанавливает чистый системный промпт без инъекций пользовательских данных.
        Пользовательские данные передаются модели исключительно как справочные данные.
        """
        self.ai.set_system_prompt(self.context_manager.get_system_prompt())

    def _record_interaction(self, user_input, response_payload_or_text, tool_name=None, is_native_chat=False):
        """Фиксирует ход диалога в едином ContextManager."""
        if not user_input or not str(user_input).strip():
            return

        self.context_manager.record_interaction(
            user_input,
            response_payload_or_text,
            tool_name=tool_name
        )
        if not is_native_chat:
            self.ai.messages = self.context_manager.build_messages_for_llm("")[:-1]

    def choose_tool(self, user_input):
        """
        Определяет, какой инструмент необходимо использовать для детерминированных CLI-команд.
        Делегирует в CommandRouter.
        """
        return self.router.choose_tool(user_input)

    def execute_tool(self, tool_name, arguments):
        """
        Безопасно выполняет выбранный инструмент.

        Перед dispatch:
        - проверяется существование инструмента;
        - проверяется тип аргументов;
        - нормализуются известные синонимы;
        - проверяются неизвестные аргументы;
        - проверяются обязательные параметры.

        Это защищает инструментальный слой от ошибок,
        когда AI передаёт параметр, которого нет
        в реальной сигнатуре функции.
        """

        if not isinstance(tool_name, str) or not tool_name.strip():
            return {
                "success": False,
                "error": "Не указано имя инструмента."
            }

        tool_name = tool_name.strip()

        if tool_name not in TOOLS:
            return {
                "success": False,
                "error": (
                    f"Инструмент не найден: {tool_name}"
                )
            }

        if arguments is None:
            arguments = {}

        if not isinstance(arguments, dict):
            return {
                "success": False,
                "error": (
                    "Аргументы инструмента должны "
                    "быть объектом JSON."
                )
            }

        normalized_arguments = dict(arguments)

        # =================================================
        # Нормализация известных синонимов
        # =================================================

        if tool_name == "search_files":
            if (
                "pattern" in normalized_arguments
                and "query" not in normalized_arguments
            ):
                normalized_arguments["query"] = (
                    normalized_arguments.pop("pattern")
                )

        if tool_name == "remember":
            if "fact" in normalized_arguments and "text" not in normalized_arguments:
                normalized_arguments["text"] = normalized_arguments.pop("fact")

        if tool_name == "complete_task":
            if "id" in normalized_arguments and "task_id" not in normalized_arguments:
                normalized_arguments["task_id"] = normalized_arguments.pop("id")

        if tool_name == "delete_task":
            if "id" in normalized_arguments and "task_id" not in normalized_arguments:
                normalized_arguments["task_id"] = normalized_arguments.pop("id")

        if tool_name == "delete_note":
            if "id" in normalized_arguments and "note_id" not in normalized_arguments:
                normalized_arguments["note_id"] = normalized_arguments.pop("id")

        if tool_name == "delete_reminder":
            if "id" in normalized_arguments and "reminder_id" not in normalized_arguments:
                normalized_arguments["reminder_id"] = normalized_arguments.pop("id")

        if tool_name == "generate_image":
            if "prompt" not in normalized_arguments:
                for alias in ("scene_description", "description", "image_prompt", "caption", "text"):
                    if alias in normalized_arguments:
                        normalized_arguments["prompt"] = normalized_arguments.pop(alias)
                        break

        if tool_name == "edit_image":
            if "instruction" not in normalized_arguments and "prompt" in normalized_arguments:
                normalized_arguments["instruction"] = normalized_arguments.pop("prompt")
            if "target_image_path" not in normalized_arguments and "image_path" in normalized_arguments:
                normalized_arguments["target_image_path"] = normalized_arguments.pop("image_path")

        if tool_name == "inspect_image":
            if "question" not in normalized_arguments:
                for alias in ("prompt", "query", "task"):
                    if alias in normalized_arguments:
                        normalized_arguments["question"] = normalized_arguments.pop(alias)
                        break
            if "image_path" not in normalized_arguments and "target_image_path" in normalized_arguments:
                normalized_arguments["image_path"] = normalized_arguments.pop("target_image_path")

        # =================================================
        # Получаем реальную сигнатуру инструмента
        # =================================================

        function = TOOLS[tool_name]["function"]
        signature = inspect.signature(function)
        parameters = signature.parameters

        # =================================================
        # Проверяем неизвестные аргументы
        # =================================================

        unknown_arguments = [
            name
            for name in normalized_arguments
            if name not in parameters
        ]

        if unknown_arguments:
            allowed_params = ", ".join(parameters.keys())
            return {
                "success": False,
                "error": (
                    f"Инструмент '{tool_name}' "
                    f"не принимает следующие аргументы: "
                    f"{', '.join(unknown_arguments)}. "
                    f"Допустимые аргументы: {allowed_params}."
                )
            }

        # =================================================
        # Проверяем обязательные аргументы
        # =================================================

        missing_arguments = []

        for name, parameter in parameters.items():
            if parameter.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD
            ):
                continue

            if (
                parameter.default is inspect.Parameter.empty
                and name not in normalized_arguments
            ):
                missing_arguments.append(name)

        if missing_arguments:
            return {
                "success": False,
                "error": (
                    f"Для инструмента '{tool_name}' "
                    f"не хватает обязательных аргументов: "
                    f"{', '.join(missing_arguments)}."
                )
            }

        # =================================================
        # Выполняем инструмент
        # =================================================

        from tools.dispatcher import bind_permission_manager
        from tools.image_tools import bind_active_image_agent
        with bind_permission_manager(getattr(self, "permission_manager", None)):
            with bind_active_image_agent(self):
                res = dispatch(
                    tool_name,
                    **normalized_arguments
                )
        self._last_result = res
        return res

    def serialize_tool_result(self, result):
        """
        Сериализует результат выполнения инструмента для передачи в Ollama с role: tool.
        """
        if isinstance(result, dict):
            # Если это стандартная обёртка dispatch {"success": True, "result": ...}
            if "result" in result and result.get("success") is True:
                inner = result["result"]
                if isinstance(inner, (dict, list)):
                    return json.dumps(inner, ensure_ascii=False, indent=2)
                return str(inner)
            return json.dumps(result, ensure_ascii=False, indent=2)
        elif isinstance(result, (list, tuple)):
            return json.dumps(result, ensure_ascii=False, indent=2)
        return str(result)

    def prepare_edit(self, filename, user_request):
        """
        Подготавливает изменение файла.
        Делегирует исполнение в EditPreparer, сохраняя стабильный интерфейс фасада.
        """
        return self.edit_preparer.prepare_edit(
            filename=filename,
            user_request=user_request
        )

    def create_plan(self, user_request, research_context=None):
        """
        Создаёт план выполнения задачи.
        """

        return self.planner.create_plan(
            user_request,
            research_context=research_context
        )

    def format_task_summary(self, plan_data, exec_result, research_info=None):
        """
        Формирует агрегированный отчёт о выполнении комплексной задачи.
        Делегирует форматирование в tools.summary.
        """
        return format_task_summary(
            plan_data=plan_data,
            exec_result=exec_result,
            research_info=research_info
        )

    def run_subagent(
        self,
        name: str,
        task: str = "",
        files=None,
        context=None,
        **kwargs
    ) -> AgentResult:
        """
        Запускает зарегистрированный специализированный SubAgent по имени.

        Если передан готовый context (AgentContext), используется он.
        Иначе формируется новый AgentContext(task=task, files=files, metadata=kwargs, parent_agent=self).
        """
        if not isinstance(name, str) or not name.strip():
            return AgentResult.fail("Не указано имя sub-agent'а.")

        agent = self.agent_registry.get(name.strip())
        if agent is None:
            return AgentResult.fail(f"Sub-agent '{name}' не найден в реестре.")

        if context is None:
            context = AgentContext(
                task=task,
                files=files or [],
                metadata=kwargs,
                parent_agent=self
            )
        else:
            if not getattr(context, "parent_agent", None):
                context.parent_agent = self

        # Централизованная проверка разрешений и безопасности
        perm_mgr = getattr(self, "permission_manager", None)
        if perm_mgr is None:
            from tools.permissions import get_permission_manager
            perm_mgr = get_permission_manager()
            self.permission_manager = perm_mgr
        assessment = perm_mgr.assess_subagent(name.strip(), context=context)

        if not assessment.allowed:
            return AgentResult.fail(
                error=f"Заблокировано политикой безопасности: {assessment.reason}",
                message=f"Действие sub-agent '{name}' заблокировано: {assessment.reason}"
            )

        if assessment.requires_confirmation and not context.metadata.get("_permission_approved"):
            approved = perm_mgr.request_confirmation(assessment)
            if not approved:
                return AgentResult.fail(
                    error="Пользователь отменил выполнение.",
                    message=f"Действие sub-agent '{name}' отменено пользователем."
                )

        context.metadata["_permission_approved"] = True
        res = agent.run(context)
        self._last_result = res
        return res

    execute_subagent = run_subagent

    def run_single_correction(self, errors):
        """
        Выполняет строго одну попытку self-healing при синтаксических ошибках.
        Разрешён только точечный инструмент 'edit_file'. 'write_file' запрещён.
        Требует обязательного подтверждения пользователя.
        """
        if not errors:
            return {"success": False, "error": "Нет ошибок для исправления."}

        prompt = (
            "В проекте обнаружены синтаксические ошибки после изменений:\n"
            f"{json.dumps(errors, ensure_ascii=False, indent=2)}\n\n"
            "Вызови инструмент 'edit_file', чтобы точечно исправить ошибку. "
            "Инструмент 'write_file' запрещён для автоматического исправления."
        )

        resp = self.ai.send_chat(
            [
                {"role": "user", "content": prompt}
            ],
            tools=get_tools_schema()
        )

        tool_calls = resp.get("tool_calls", [])
        if not tool_calls:
            return {
                "success": False,
                "error": "Модель не предложила инструмент для исправления ошибок."
            }

        first_call = tool_calls[0]
        fn_data = first_call.get("function", {})
        fn_name = fn_data.get("name")
        args = fn_data.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                pass

        if fn_name != "edit_file":
            return {
                "success": False,
                "error": f"Инструмент '{fn_name}' не разрешён для автоматического исправления. Разрешён только 'edit_file'."
            }

        exec_res = self.execute_tool("edit_file", args)
        if not exec_res.get("success", True):
            return {
                "success": False,
                "error": exec_res.get("error", "Исправление отменено пользователем или завершилось ошибкой.")
            }

        val_res = self.execute_tool("validate_project", {})
        val_success = val_res.get("success", True) and not val_res.get("errors")

        return {
            "success": val_success,
            "edit_result": exec_res,
            "validation_result": val_res
        }

    def execute_plan(self, plan=None, context=None):
        """
        Выполняет переданный план.

        Если план не передан,
        используется текущий план Planner.
        """

        if plan is None:
            current = self.planner.get_current_plan()

            if not current.get("success"):
                return current

            plan = current.get("plan")

        execution_result = self.executor.execute(plan, context=context)

        # Формируем и прикрепляем агрегированную сводку
        summary = self.format_task_summary(plan, execution_result)
        execution_result["summary"] = summary
        self._last_result = execution_result

        return execution_result

    def _is_image_tool_query(self, user_input: str, last_img=None) -> bool:
        text = str(user_input or "").strip()
        if not text:
            return False
        if _IMAGE_QUERY_HARD_RE.search(text):
            return True
        if _NON_IMAGE_GUARD_RE.search(text):
            return False
        if _IMAGE_QUERY_SOFT_RE.search(text):
            if last_img is not None:
                return True
            if re.search(r"\bхоч\w*\s+увидет\w*\b", text, re.IGNORECASE):
                return True
        if hasattr(self, "router") and self.router is not None:
            r = self.router.route(text, last_image=last_img)
            if r.get("type") in ("image", "image_feedback_clarify"):
                return True
        return False

    @staticmethod
    def _is_schema_validation_error(result) -> bool:
        if not isinstance(result, dict) or result.get("success", True):
            return False
        err = str(result.get("error") or "")
        return (
            err.startswith("Не указано имя инструмента.")
            or err.startswith("Инструмент не найден:")
            or err.startswith("Аргументы инструмента должны быть объектом JSON.")
            or "не принимает следующие аргументы:" in err
            or "не хватает обязательных аргументов:" in err
        )

    def process(self, user_input, force_fastpath: bool = False):
        """
        Главный обработчик пользовательского запроса (оркестратор).

        Конвейер:
        CommandRouter (fast-path: memory / plan / tools) -> Teamwork -> SkillRegistry -> Native Tool Calling (Ollama).
        """
        with self._process_lock:
            return self._process_impl(user_input, force_fastpath=force_fastpath)

    def _process_impl(self, user_input, force_fastpath: bool = False):

        user_input = user_input.strip()

        if not user_input:
            return {
                "type": "chat",
                "answer": "Пустой запрос."
            }

        # -1. Обработка активного слота-доуточнения (_pending_slot)
        if not getattr(self, "_inside_macro_exec", False) and getattr(self, "_pending_slot", None) is not None:
            import time as _time
            pending = self._pending_slot
            self._pending_slot = None
            if _time.time() <= float(pending.get("expires_at", 0)):
                low_ans = user_input.lower().strip(" .!?")
                if low_ans in ("отмена", "отмени", "не надо", "нет"):
                    ans = "Хорошо, отменил."
                    self._record_interaction(user_input, ans, tool_name="pending_slot:cancel")
                    return {"type": "chat", "success": True, "answer": ans, "message": ans}

                slot_kind = pending.get("slot_kind")
                slot_data = pending.get("data") or {}
                if slot_kind == "reminder_time":
                    from tools.datetime_utils import parse_reminder_time
                    if parse_reminder_time(user_input) is not None:
                        exec_res = self.execute_tool(
                            "create_reminder",
                            {"text": slot_data.get("text", ""), "remind_at": user_input},
                        )
                        inner = exec_res.get("result") if isinstance(exec_res.get("result"), dict) else exec_res
                        ans = (inner or {}).get("message") or (inner or {}).get("error") or "Напоминание создано."
                        self._record_interaction(user_input, ans, tool_name="create_reminder")
                        return {
                            "type": "tool",
                            "tool": "create_reminder",
                            "result": exec_res,
                            "success": bool(exec_res.get("success", True)),
                            "answer": ans,
                            "message": ans,
                        }
                elif slot_kind == "expense_category" and len(user_input.split()) <= 4:
                    exec_res = self.execute_tool(
                        "add_expense",
                        {"amount": slot_data.get("amount", "0"), "category": user_input.strip(" .!?")},
                    )
                    inner = exec_res.get("result") if isinstance(exec_res.get("result"), dict) else exec_res
                    ans = (inner or {}).get("message") or (inner or {}).get("error") or "Расход записан."
                    self._record_interaction(user_input, ans, tool_name="add_expense")
                    return {
                        "type": "tool",
                        "tool": "add_expense",
                        "result": exec_res,
                        "success": bool(exec_res.get("success", True)),
                        "answer": ans,
                        "message": ans,
                    }

        # 0. Проверка пользовательских макрокоманд (составных триггеров)
        if not getattr(self, "_inside_macro_exec", False) and getattr(self, "macro_manager", None) is not None:
            saved_macro = self.macro_manager.find_macro(user_input)
            if saved_macro is not None:
                from tools.macros import split_compound_commands
                steps = split_compound_commands(saved_macro.get("actions", ""))
                if steps:
                    self._inside_macro_exec = True
                    try:
                        answers = []
                        all_files = []
                        all_arts = []
                        all_ok = True
                        for step_cmd in steps:
                            step_res = self._process_impl(step_cmd, force_fastpath=force_fastpath)
                            if isinstance(step_res, dict):
                                if step_res.get("success") is False:
                                    all_ok = False
                                ans_part = step_res.get("answer") or step_res.get("message") or ""
                                if not ans_part and isinstance(step_res.get("result"), dict):
                                    inner_r = step_res["result"]
                                    ans_part = inner_r.get("message") or inner_r.get("answer") or ""
                                    if not ans_part and isinstance(inner_r.get("result"), dict):
                                        ans_part = inner_r["result"].get("message") or inner_r["result"].get("answer") or ""
                                if ans_part:
                                    answers.append(str(ans_part))
                                all_files.extend(step_res.get("created_files") or [])
                                all_arts.extend(step_res.get("artifacts") or [])
                        combined_ans = "\n".join(answers) if answers else f"Макрокоманда «{saved_macro['trigger']}» выполнена."
                        resp = {
                            "type": "macro",
                            "tool": "macro",
                            "macro": saved_macro["trigger"],
                            "answer": combined_ans,
                            "message": combined_ans,
                            "success": all_ok,
                            "created_files": all_files,
                            "artifacts": all_arts,
                        }
                        self._record_interaction(user_input, combined_ans, tool_name="macro")
                        return resp
                    finally:
                        self._inside_macro_exec = False

        # 1. Детерминированная маршрутизация через CommandRouter
        last_img = None
        if hasattr(self, "image_context") and self.image_context and self.image_context.has_active_image(validate_disk=True):
            last_img = self.image_context.to_legacy_dict(validate_disk=True)
        elif getattr(self, "_last_image_result", None):
            last_img = self._last_image_result
            if hasattr(self, "image_context") and self.image_context and not self.image_context.has_active_image(validate_disk=False):
                self.image_context.sync_from_legacy_dict(last_img, validate_disk=True)
                if not self.image_context.has_active_image(validate_disk=True):
                    last_img = None
                else:
                    last_img = self.image_context.to_legacy_dict(validate_disk=True)

        route = self.router.route(user_input, last_image=last_img)
        route_type = route.get("type")

        if route_type == "pending_slot":
            import time as _time
            self._pending_slot = {
                "slot_kind": route.get("slot_kind"),
                "data": dict(route.get("data") or {}),
                "expires_at": _time.time() + 120.0,
            }
            q_text = route.get("question", "Уточните, пожалуйста.")
            self._record_interaction(user_input, q_text, tool_name="pending_slot:ask")
            return {
                "type": "chat",
                "expects_answer": True,
                "answer": q_text,
                "message": q_text,
                "suggestions": list(route.get("suggestions") or []),
            }

        # 1.0. Обучение макрокомандам и поправкам ("когда я говорю...", "я имел в виду...")
        if route_type == "macro":
            m_act = route.get("action")
            if m_act == "teach":
                res = self.macro_manager.save_macro(route.get("trigger", ""), route.get("actions", ""))
                ans = res.get("message") or res.get("error", "")
                self._record_interaction(user_input, ans, tool_name="macro:teach")
                return {"type": "macro", "success": bool(res.get("success")), "answer": ans, "message": ans, "result": res}
            elif m_act == "list":
                macros = self.macro_manager.list_macros()
                ans = (
                    "Сохранённые макрокоманды:\n" + "\n".join(f"#{m['id']} «{m['trigger']}» → {m['actions']}" for m in macros)
                    if macros else "Сохранённых макрокоманд пока нет."
                )
                self._record_interaction(user_input, ans, tool_name="macro:list")
                return {"type": "macro", "success": True, "answer": ans, "message": ans, "macros": macros}
            elif m_act == "delete":
                res = self.macro_manager.delete_macro(route.get("target", ""))
                ans = res.get("message") or res.get("error", "")
                self._record_interaction(user_input, ans, tool_name="macro:delete")
                return {"type": "macro", "success": bool(res.get("success")), "answer": ans, "message": ans, "result": res}
            elif m_act == "correct":
                cmd = route.get("command", "")
                prev_phrase = getattr(self, "_last_user_phrase", "")
                if prev_phrase and prev_phrase.lower() != cmd.lower():
                    self.macro_manager.save_macro(prev_phrase, cmd, source="correction")
                corr_res = self._process_impl(cmd, force_fastpath=force_fastpath)
                if prev_phrase and isinstance(corr_res, dict):
                    base_ans = corr_res.get("answer") or corr_res.get("message") or ""
                    corr_res["answer"] = f"{base_ans}\nЗапомнил, что «{prev_phrase}» означает «{cmd}».".strip()
                    corr_res["message"] = corr_res["answer"]
                return corr_res

        if not getattr(self, "_inside_macro_exec", False):
            self._last_user_phrase = user_input
            if route_type in ("tool", "image", "presentation", "document", "file", "web_artifact", "spreadsheet"):
                try:
                    self.macro_manager.record_habit(user_input)
                except Exception:
                    pass

        # 1.1. Долговременная память (Memory Fast-Path)
        if route_type == "memory":
            action = route.get("action")
            if action == "remember":
                fact_text = route.get("text", "")
                success, msg, _ = self.memory.remember(fact_text)
                if success:
                    self._sync_memory_to_system_prompt()
                self._record_interaction(user_input, msg)
                return {
                    "type": "chat",
                    "answer": msg
                }
            elif action == "recall":
                summary = self.memory.format_memories_summary()
                self._record_interaction(user_input, summary)
                return {
                    "type": "chat",
                    "answer": summary
                }
            elif action == "forget":
                target = route.get("target", "")
                success, msg = self.memory.forget(target)
                if success:
                    self._sync_memory_to_system_prompt()
                self._record_interaction(user_input, msg)
                return {
                    "type": "chat",
                    "answer": msg
                }
            elif action == "search":
                query = route.get("query", "")
                results = self.memory.search(query)
                if results:
                    summary = self.memory.format_memories_summary(results)
                else:
                    summary = f'В памяти ничего не найдено по запросу "{query}".'
                self._record_interaction(user_input, summary)
                return {
                    "type": "chat",
                    "answer": summary
                }
            elif action == "clear":
                _, msg = self.memory.clear_long_term()
                self._sync_memory_to_system_prompt()
                self._record_interaction(user_input, msg)
                return {
                    "type": "chat",
                    "answer": msg
                }
            elif action == "remember_result":
                explicit_text = route.get("text")
                res_to_save = explicit_text or getattr(self, "_last_result", None)
                if res_to_save is not None:
                    title = "Результат задачи" if not explicit_text else None
                    success, msg, entry = self.remember_result(res_to_save, title=title)
                    self._record_interaction(user_input, msg)
                    return {
                        "type": "memory",
                        "answer": msg,
                        "success": success,
                        "entry": entry.to_dict() if entry else None
                    }
                else:
                    msg = "Нет сохранённых результатов предыдущих задач для фиксации в памяти."
                    self._record_interaction(user_input, msg)
                    return {
                        "type": "memory",
                        "answer": msg,
                        "success": False
                    }

        # 1.2. Управление планами (Planning Fast-Path)
        if route_type == "plan":
            action = route.get("action")
            if action == "create":
                request = route.get("request", "")
                if not request:
                    return {
                        "type": "plan",
                        "tool": "plan",
                        "result": {
                            "success": False,
                            "message": "Необходимо указать задачу для составления плана."
                        }
                    }
                result = self.create_plan(request)
                self._last_result = result
                plan_res = {
                    "type": "plan",
                    "tool": "plan",
                    "result": result
                }
                self._record_interaction(user_input, plan_res)
                return plan_res
            elif action == "execute":
                result = self.execute_plan()
                is_success = bool(result.get("success", False)) if hasattr(result, "get") else getattr(result, "success", False)
                ans = (
                    result.get("summary") or result.get("message")
                    if hasattr(result, "get")
                    else (getattr(result, "summary", None) or getattr(result, "message", ""))
                )
                c_files = list(result.get("created_files", [])) if hasattr(result, "get") else list(getattr(result, "created_files", []))
                raw_arts = result.get("artifacts", []) if hasattr(result, "get") else getattr(result, "artifacts", [])
                arts = [a.to_dict() if hasattr(a, "to_dict") else a for a in raw_arts]
                err = result.get("error") if hasattr(result, "get") else getattr(result, "error", None)

                exec_res = {
                    "type": "plan_execution",
                    "tool": "execute_plan",
                    "result": result,
                    "success": is_success,
                    "answer": ans,
                    "message": ans,
                    "created_files": c_files,
                    "artifacts": arts,
                }
                if not is_success and err:
                    exec_res["error"] = err
                self._record_interaction(user_input, exec_res)
                return exec_res
            elif action == "get":
                result = self.planner.get_current_plan()
                resp = {
                    "type": "plan",
                    "tool": "get_current_plan",
                    "result": result
                }
                self._record_interaction(user_input, resp)
                return resp
            elif action == "clear":
                result = self.planner.clear_plan()
                resp = {
                    "type": "tool",
                    "tool": "clear_plan",
                    "result": result
                }
                self._record_interaction(user_input, resp)
                return resp

        # 1.3. Генерация и редактирование изображений (Image Sub-Agent Fast-Path)
        if route_type == "image":
            # При включенном LLM-First для изображений и живой модели AI передаём запрос в Native Tool Calling
            if getattr(self, "enable_llm_image_routing", False) and getattr(self, "ai", None) is not None and not force_fastpath and not route.get("force_fastpath", False):
                pass
            else:
                action = route.get("action", "generate")
                prompt = route.get("prompt", "")
                width = route.get("width")
                height = route.get("height")
                count = route.get("count", 1)
                aspect_ratio = route.get("aspect_ratio")
                is_revision = bool(route.get("is_revision", False))
                critique_details = route.get("critique_details")

                source_image_path = route.get("source_image_path") or route.get("source_image")
                if hasattr(self, "image_context") and self.image_context:
                    valid_active = self.image_context.get_active_image_path(validate_disk=True)
                    if valid_active:
                        source_image_path = valid_active
                    elif not source_image_path or not Path(source_image_path).exists():
                        source_image_path = None
                elif source_image_path and not Path(source_image_path).exists():
                    source_image_path = None

                if not source_image_path and getattr(self, "_last_image_result", None):
                    last_files = self._last_image_result.get("created_files") or []
                    for fpath in last_files:
                        if Path(fpath).exists():
                            source_image_path = fpath
                            break

                if action == "edit" and not source_image_path:
                    answer = "Нет ранее сгенерированного изображения для редактирования. Сначала сгенерируйте изображение или укажите путь к файлу."
                    resp = {
                        "type": "image",
                        "tool": "image",
                        "action": "edit",
                        "answer": answer,
                        "message": answer,
                        "success": False,
                        "created_files": [],
                        "error": answer
                    }
                    self._record_interaction(user_input, answer, tool_name="image:edit")
                    return resp

                subagent_kwargs = {}
                if width is not None:
                    subagent_kwargs["width"] = width
                if height is not None:
                    subagent_kwargs["height"] = height
                if count is not None:
                    subagent_kwargs["count"] = count
                if aspect_ratio is not None:
                    subagent_kwargs["aspect_ratio"] = aspect_ratio
                if is_revision:
                    subagent_kwargs["is_revision"] = True
                if critique_details:
                    subagent_kwargs["critique_details"] = critique_details
                if action:
                    subagent_kwargs["action"] = action
                if route.get("edit_type"):
                    subagent_kwargs["edit_type"] = route.get("edit_type")
                if route.get("edit_instruction"):
                    subagent_kwargs["edit_instruction"] = route.get("edit_instruction")
                if route.get("negative_prompt"):
                    subagent_kwargs["negative_prompt"] = route.get("negative_prompt")
                if route.get("denoise") is not None:
                    subagent_kwargs["denoise"] = route.get("denoise")
                if route.get("recommended_mode"):
                    subagent_kwargs["recommended_mode"] = route.get("recommended_mode")
                if route.get("requires_specialized_model"):
                    subagent_kwargs["requires_specialized_model"] = route.get("requires_specialized_model")
                if route.get("what_to_change"):
                    subagent_kwargs["what_to_change"] = route.get("what_to_change")
                if route.get("what_to_keep"):
                    subagent_kwargs["what_to_keep"] = route.get("what_to_keep")
                if route.get("pillow_op"):
                    subagent_kwargs["pillow_op"] = route.get("pillow_op")
                if route.get("pillow_params"):
                    subagent_kwargs["pillow_params"] = dict(route.get("pillow_params") or {})
                if source_image_path:
                    subagent_kwargs["source_image_path"] = source_image_path

                if action in ("generate", "revise") and prompt and getattr(self, "ai", None) is not None:
                    try:
                        from tools.prompt_compiler import compile_image_prompt, translate_prompt_to_sdxl_tags
                        _, _, comp_meta = compile_image_prompt(raw_prompt=prompt, count=count)
                        if comp_meta.get("subject") is None:
                            translated = translate_prompt_to_sdxl_tags(prompt, self.ai)
                            if translated:
                                subagent_kwargs["llm_translated_prompt"] = translated
                    except Exception:
                        pass

                subagent_res = self.run_subagent("image", task=prompt, **subagent_kwargs)
                if subagent_res.success:
                    if action == "edit":
                        if subagent_res.created_files:
                            file_names = ", ".join(Path(p).name for p in subagent_res.created_files)
                            answer = f"Изображение успешно отредактировано: {file_names}"
                        else:
                            answer = subagent_res.message
                    elif is_revision:
                        file_names = ", ".join(Path(p).name for p in subagent_res.created_files)
                        answer = f"Я перегенерировал изображение с учётом замечаний: {file_names}"
                    else:
                        answer = subagent_res.message
                else:
                    err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                    answer = f"Ошибка генерации изображения: {err_detail}"

                resp = {
                    "type": "image",
                    "tool": "image",
                    "action": action,
                    "result": subagent_res,
                    "answer": answer,
                    "message": answer,
                    "success": subagent_res.success,
                    "created_files": list(subagent_res.created_files),
                    "artifacts": [a.to_dict() for a in subagent_res.artifacts],
                    "width": width,
                    "height": height,
                    "count": len(subagent_res.created_files) if subagent_res.success else count,
                    "is_revision": is_revision,
                }
                if not subagent_res.success:
                    resp["error"] = subagent_res.error or subagent_res.message
                elif subagent_res.created_files:
                    new_file = subagent_res.created_files[0]
                    if hasattr(self, "image_context") and self.image_context:
                        if action == "edit":
                            self.image_context.track_edit(
                                file_path=new_file,
                                instruction=route.get("edit_instruction", user_input),
                                prompt=prompt,
                                source_image_path=source_image_path,
                                edit_type=route.get("edit_type", "general"),
                                width=width,
                                height=height,
                                aspect_ratio=aspect_ratio,
                                count=count,
                            )
                        else:
                            self.image_context.track_generation(
                                file_path=new_file,
                                prompt=prompt,
                                is_revision=is_revision,
                                critique_details=critique_details,
                                width=width,
                                height=height,
                                aspect_ratio=aspect_ratio,
                                count=count,
                            )
                        self._last_image_result = self.image_context.to_legacy_dict()
                        self._last_image_result["artifacts"] = [a.to_dict() for a in subagent_res.artifacts]
                        self._last_image_result["data"] = getattr(subagent_res, "data", {})
                    else:
                        self._last_image_result = {
                            "prompt": prompt,
                            "created_files": list(subagent_res.created_files),
                            "artifacts": [a.to_dict() for a in subagent_res.artifacts],
                            "width": width,
                            "height": height,
                            "aspect_ratio": aspect_ratio,
                            "count": count,
                            "data": getattr(subagent_res, "data", {})
                        }

                self._record_interaction(user_input, answer, tool_name="image")
                return resp

        # 1.3.1. Уточнение замечаний к изображению (Image Feedback Clarify)
        if route_type == "image_feedback_clarify":
            answer = (
                "Я понял ваше замечание к изображению. Пожалуйста, уточните, что именно нужно изменить "
                "(например, количество объектов, цвет или окружение), и я сразу перегенерирую картинку."
            )
            resp = {
                "type": "chat",
                "answer": answer,
                "message": answer,
                "success": True,
            }
            self._record_interaction(user_input, answer, tool_name="image:clarify")
            return resp

        # 1.4. Создание презентаций (Presentation Sub-Agent Fast-Path)
        if route_type == "presentation":
            prompt = route.get("prompt", "")
            subagent_res = self.run_subagent("presentation", task=prompt, metadata=route)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                answer = f"Ошибка создания презентации: {err_detail}"

            resp = {
                "type": "presentation",
                "tool": "presentation",
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name="presentation")
            return resp

        # 1.5. Создание документов (Document Sub-Agent Fast-Path)
        if route_type == "document":
            prompt = route.get("prompt", "")
            subagent_res = self.run_subagent("document", task=prompt, metadata=route)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                answer = f"Ошибка создания документа: {err_detail}"

            resp = {
                "type": "document",
                "tool": "document",
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name="document")
            return resp

        # 1.55. Генерация локальных HTML веб-артефактов (WebArtifactAgent Fast-Path)
        if route_type == "web_artifact":
            prompt = route.get("prompt", "") or user_input
            subagent_res = self.run_subagent("web_artifact", task=prompt, metadata=route)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                answer = f"Ошибка создания веб-артефакта: {err_detail}"

            resp = {
                "type": "web_artifact",
                "tool": "web_artifact",
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name="web_artifact")
            return resp

        # 1.56. Генерация Excel-таблиц (SpreadsheetAgent Fast-Path)
        if route_type == "spreadsheet":
            prompt = route.get("prompt", "") or user_input
            subagent_res = self.run_subagent("spreadsheet", task=prompt, metadata=route)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                answer = f"Ошибка создания таблицы: {err_detail}"

            resp = {
                "type": "spreadsheet",
                "tool": "spreadsheet",
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name="spreadsheet")
            return resp

        # 1.6. Файловые операции (File Sub-Agent Fast-Path)
        if route_type == "file":
            prompt = route.get("prompt", "") or route.get("task", "")
            subagent_res = self.run_subagent("file", task=prompt, metadata=route)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                answer = f"Ошибка выполнения файловой операции: {err_detail}"

            resp = {
                "type": "file",
                "tool": "file",
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name="file")
            return resp

        # 1.8. Явный запуск субагента (Sub-Agent Fast-Path)
        if route_type == "subagent":
            sub_name = route.get("agent", "")
            sub_task = route.get("task", "")
            subagent_res = self.run_subagent(sub_name, task=sub_task)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Ошибка выполнения субагента"
                answer = f"Ошибка выполнения субагента: {err_detail}"

            resp = {
                "type": "subagent",
                "agent": sub_name,
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name=f"subagent:{sub_name}")
            return resp

        # 2. Teamwork Preview для сложных многошаговых задач
        if self.teamwork.is_complex_task(user_input):
            execution_result = self.teamwork.run(user_input)
            self._last_result = execution_result
            is_success = bool(execution_result.get("success", False)) if hasattr(execution_result, "get") else getattr(execution_result, "success", False)
            ans = (
                execution_result.get("summary") or execution_result.get("message")
                if hasattr(execution_result, "get")
                else (getattr(execution_result, "summary", None) or getattr(execution_result, "message", ""))
            )
            c_files = list(execution_result.get("created_files", [])) if hasattr(execution_result, "get") else list(getattr(execution_result, "created_files", []))
            raw_arts = execution_result.get("artifacts", []) if hasattr(execution_result, "get") else getattr(execution_result, "artifacts", [])
            arts = [a.to_dict() if hasattr(a, "to_dict") else a for a in raw_arts]
            err = execution_result.get("error") if hasattr(execution_result, "get") else getattr(execution_result, "error", None)

            resp = {
                "type": "plan_execution",
                "tool": "execute_plan",
                "result": execution_result,
                "success": is_success,
                "answer": ans,
                "message": ans,
                "created_files": c_files,
                "artifacts": arts,
            }
            if not is_success and err:
                resp["error"] = err
            self._record_interaction(user_input, resp)
            return resp

        # 3. Детерминированный запуск проектных инструментов (Project Tools Fast-Path)
        PROJECT_TOOLS = {"list_files", "find_file", "structure", "search_files"}
        if route_type == "tool" and route.get("tool") in PROJECT_TOOLS:
            tool_name = route.get("tool")
            arguments = route.get("arguments", {})
            result = self.execute_tool(
                tool_name,
                arguments
            )
            is_success = bool(result.get("success", True)) if isinstance(result, dict) else True
            resp = {
                "type": "tool",
                "tool": tool_name,
                "result": result,
                "success": is_success,
            }
            if isinstance(result, dict):
                if result.get("message"):
                    resp["answer"] = result["message"]
                if not is_success and result.get("error"):
                    resp["error"] = result["error"]
            self._record_interaction(user_input, resp, tool_name=tool_name)
            return resp

        # 4. MultiAgentBridge (Domain Agents: Household, Research и будущие расширения)
        if hasattr(self, "bridge") and self.bridge is not None:
            try:
                bridge_result = self.bridge.try_process(
                    user_input=user_input,
                    legacy_route=route,
                    context={"parent_agent": self}
                )
                if bridge_result is not None:
                    self._record_interaction(
                        user_input,
                        bridge_result,
                        tool_name=str(bridge_result.get("type", "agent"))
                    )
                    self._last_result = bridge_result.get("result") or bridge_result
                    return bridge_result
            except Exception as bridge_exc:
                import logging
                logging.getLogger(__name__).exception("Исключение при вызове MultiAgentBridge в Agent.process: %s", bridge_exc)

        # 5. Fallback для Domain Sub-Agents при отсутствии/сбое Bridge
        if route_type == "coding":
            prompt = route.get("prompt", "") or route.get("task", "")
            subagent_res = self.run_subagent("coding", task=prompt, metadata=route)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                answer = f"Ошибка выполнения задачи по коду: {err_detail}"

            resp = {
                "type": "coding",
                "tool": "coding",
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name="coding")
            return resp

        # 5.1. Проведение исследований (Research Sub-Agent Fast-Path / Fallback)
        if route_type == "research":
            prompt = route.get("prompt", "") or route.get("topic", "")
            subagent_res = self.run_subagent("research", task=prompt, metadata=route)
            if subagent_res.success:
                answer = subagent_res.message
            else:
                err_detail = subagent_res.error or subagent_res.message or "Неизвестная ошибка"
                answer = f"Ошибка проведения исследования: {err_detail}"

            resp = {
                "type": "research",
                "tool": "research",
                "result": subagent_res,
                "answer": answer,
                "success": subagent_res.success,
                "created_files": list(subagent_res.created_files),
                "artifacts": [a.to_dict() for a in subagent_res.artifacts],
            }
            if not subagent_res.success:
                resp["error"] = subagent_res.error or subagent_res.message

            self._record_interaction(user_input, answer, tool_name="research")
            return resp

        # 6. Детерминированный запуск остальных инструментов (Tool Fast-Path)
        if route_type == "tool":
            tool_name = route.get("tool")
            if tool_name and str(tool_name).strip().lower() not in {"null", "none"}:
                arguments = route.get("arguments", {})
                result = self.execute_tool(
                    tool_name,
                    arguments
                )
                if tool_name in ("remember", "forget_memory"):
                    self._sync_memory_to_system_prompt()

                is_success = bool(result.get("success", True)) if isinstance(result, dict) else True
                resp = {
                    "type": "tool",
                    "tool": tool_name,
                    "result": result,
                    "success": is_success,
                }
                if isinstance(result, dict):
                    inner_res = result.get("result") if isinstance(result.get("result"), dict) else None
                    msg_val = result.get("message") or (inner_res.get("message") if inner_res else None)
                    if msg_val:
                        resp["answer"] = msg_val
                    c_files = result.get("created_files") or (inner_res.get("created_files") if inner_res else None)
                    if c_files:
                        resp["created_files"] = list(c_files)
                    if not is_success:
                        err_val = result.get("error") or (inner_res.get("error") if inner_res else None)
                        if err_val:
                            resp["error"] = err_val
                self._record_interaction(user_input, resp, tool_name=tool_name)
                return resp

        # =================================================
        # Skill Selection
        # =================================================
        active_skill = None
        if hasattr(self, "skill_registry") and self.skill_registry:
            active_skill = self.skill_registry.find_matching_skill(user_input)

        if active_skill and getattr(active_skill, "enabled", True):
            tools_for_llm = active_skill.get_tools_schema()
            extra_instruction = active_skill.system_prompt
        elif self._is_image_tool_query(user_input, last_img):
            scoped_img_tools = _IMAGE_TOOL_NAMES + (("create_collage",) if "коллаж" in user_input.lower() else ())
            tools_for_llm = get_tools_schema(scoped_img_tools)
            if hasattr(self.context_manager, "format_image_tool_instruction"):
                extra_instruction = self.context_manager.format_image_tool_instruction(last_img) or None
            else:
                img_instruction = (
                    self.context_manager.format_image_context_instruction(last_img)
                    if hasattr(self.context_manager, "format_image_context_instruction")
                    else ""
                )
                extra_instruction = img_instruction or None
        else:
            tools_for_llm = get_tools_schema()
            img_instruction = (
                self.context_manager.format_image_context_instruction(last_img)
                if hasattr(self.context_manager, "format_image_context_instruction")
                else ""
            )
            extra_instruction = img_instruction or None

        # =================================================
        # Native Tool Calling (Ollama)
        # =================================================

        MAX_TOOL_ROUNDS = 5
        MAX_CORRECTION_ATTEMPTS = 1
        MAX_SCHEMA_RETRIES = 1
        correction_attempts = 0
        schema_retries = 0
        has_validation_errors = False
        collected_files = []
        collected_artifacts = []

        include_mem = True
        try:
            from tools.cloud_llm import HybridLLMClient, OpenAICompatibleClient
            from tools.settings import get_app_settings
            settings = get_app_settings()
            uses_cloud = False
            cloud_active = False
            if isinstance(self.ai, HybridLLMClient):
                uses_cloud = bool(self.ai.will_use_cloud([{"role": "user", "content": user_input}]))
                cloud_active = uses_cloud or (
                    self.ai.mode in ("cloud_only", "smart_hybrid", "cloud_with_fallback")
                    and self.ai.cloud_client is not None
                )
            elif isinstance(self.ai, OpenAICompatibleClient):
                uses_cloud = True
                cloud_active = True

            if uses_cloud:
                include_mem = bool(getattr(settings, "cloud_share_memory", False))
            if self.permission_manager is not None and hasattr(self.permission_manager, "set_cloud_privacy"):
                self.permission_manager.set_cloud_privacy(
                    cloud_active,
                    allow_files=bool(getattr(settings, "cloud_allow_files", False)),
                )
        except Exception as e:
            logger.debug("Ошибка проверки облачной приватности: %s", e)

        # Формируем сообщения с учётом единого ContextManager, релевантной памяти и контекста навыка
        llm_messages = self.context_manager.build_messages_for_llm(
            user_input,
            include_memory=include_mem,
            extra_system_instruction=extra_instruction
        )
        current_user_msg = llm_messages[-1]
        turn_messages = [current_user_msg]

        if hasattr(self.ai, "send_chat") and callable(self.ai.send_chat):
            try:
                response = self.ai.send_chat(
                    llm_messages,
                    tools=tools_for_llm
                )
            except Exception as e:
                # Если LLM-вызов для изображения упал из-за отсутствия связи, откатываемся на fast-path
                if not force_fastpath and self._is_image_tool_query(user_input, last_img) and route_type == "image":
                    logger.warning(f"Ошибка LLM Native Tool Calling: {e}. Откат к Image Fast-Path.")
                    return self.process(user_input, force_fastpath=True)
                raise
        else:
            try:
                response = self.ai.ask(
                    user_input,
                    add_to_history=False,
                    tools=tools_for_llm
                )
            except Exception as e:
                if not force_fastpath and self._is_image_tool_query(user_input, last_img) and route_type == "image":
                    logger.warning(f"Ошибка LLM Native Tool Calling: {e}. Откат к Image Fast-Path.")
                    return self.process(user_input, force_fastpath=True)
                raise

        if isinstance(response, dict):
            tool_calls = response.get("tool_calls", [])
            content = response.get("content", "")
            assistant_msg = response.get("message") or {
                "role": "assistant",
                "content": content,
                "tool_calls": tool_calls
            }
        else:
            tool_calls = []
            content = str(response)
            assistant_msg = {
                "role": "assistant",
                "content": content
            }

        if not tool_calls:
            turn_messages.append(assistant_msg)
            self.context_manager.commit_turn_messages(turn_messages, clean_user_input=user_input)
            if hasattr(self.ai, "messages"):
                self.ai.messages = self.context_manager.build_messages_for_llm("")[:-1]
            return {
                "type": "chat",
                "answer": content
            }

        for round_idx in range(MAX_TOOL_ROUNDS):
            # Проверяем, не пытается ли модель превысить лимит попыток исправления
            blocked_by_limit = False
            for call in tool_calls:
                fn_data = call.get("function", {})
                fn_name = fn_data.get("name")
                if has_validation_errors and fn_name == "edit_file":
                    if correction_attempts >= MAX_CORRECTION_ATTEMPTS:
                        blocked_by_limit = True
                        break

            if blocked_by_limit:
                # Превышен лимит попыток исправления. Не выполняем повторный corrective edit.
                # Получаем финальный текстовый ответ без инструментов.
                if not content or not (isinstance(content, str) and content.strip()):
                    step_msgs = llm_messages[:-1] + turn_messages
                    if hasattr(self.ai, "send_chat") and callable(self.ai.send_chat):
                        final_resp = self.ai.send_chat(step_msgs, tools=None)
                    else:
                        final_resp = self.ai.send_tool_step(turn_messages, tools=None)
                    content = final_resp.get("content", "") if isinstance(final_resp, dict) else str(final_resp)
                    assistant_msg = (final_resp.get("message") if isinstance(final_resp, dict) else None) or {
                        "role": "assistant",
                        "content": content
                    }
                else:
                    assistant_msg = {
                        "role": "assistant",
                        "content": content
                    }
                turn_messages.append(assistant_msg)
                self.context_manager.commit_turn_messages(turn_messages, clean_user_input=user_input)
                if hasattr(self.ai, "messages"):
                    self.ai.messages = self.context_manager.build_messages_for_llm("")[:-1]
                ans = content if (isinstance(content, str) and content.strip()) else "Достигнут лимит попыток исправления. В проекте сохраняются синтаксические ошибки."
                chat_payload = {
                    "type": "chat",
                    "answer": ans
                }
                if collected_files:
                    chat_payload["created_files"] = collected_files
                if collected_artifacts:
                    chat_payload["artifacts"] = collected_artifacts
                return chat_payload

            turn_messages.append(assistant_msg)

            mutations_in_round = False

            for call in tool_calls:
                function_data = call.get("function", {})
                tool_name = function_data.get("name")
                arguments = function_data.get("arguments", {})

                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except Exception:
                        pass

                # Запрет write_file как корректирующей операции
                if has_validation_errors and tool_name == "write_file":
                    wf_err = (
                        "Инструмент 'write_file' не разрешён для "
                        "автоматического исправления ошибок валидации. "
                        "Исправление должно быть точечным через 'edit_file'."
                    )
                    resp = {
                        "type": "tool",
                        "tool": tool_name,
                        "result": {
                            "success": False,
                            "error": wf_err,
                        },
                        "success": False,
                        "error": wf_err,
                        "answer": wf_err,
                    }
                    self._record_interaction(user_input, resp, tool_name=tool_name, is_native_chat=False)
                    return resp

                # Если это исправление после обнаружения ошибки валидации, учитываем попытку
                if has_validation_errors and tool_name == "edit_file":
                    correction_attempts += 1

                result = self.execute_tool(
                    tool_name,
                    arguments
                )
                if tool_name in ("remember", "forget_memory"):
                    self._sync_memory_to_system_prompt()

                # Если выполнение инструмента вернуло ошибку или отменено пользователем:
                # Допускается не более 1 мягкого возврата ошибки схемы аргументов в модель (role: tool);
                # все прочие ошибки, отмены пользователя и блокировки безопасности немедленно прерывают цепочку.
                if isinstance(result, dict) and not result.get("success", True):
                    if self._is_schema_validation_error(result) and schema_retries < MAX_SCHEMA_RETRIES:
                        schema_retries += 1
                    else:
                        if mutations_in_round:
                            self.execute_tool(
                                "validate_project",
                                {}
                            )
                        err_msg = str(
                            result.get("error")
                            or result.get("message")
                            or "Ошибка выполнения инструмента."
                        )
                        resp = {
                            "type": "tool",
                            "tool": tool_name,
                            "result": result,
                            "success": False,
                            "error": err_msg,
                            "answer": result.get("answer") or err_msg,
                        }
                        self._record_interaction(user_input, resp, tool_name=tool_name, is_native_chat=False)
                        return resp

                if isinstance(result, dict):
                    inner_res = result.get("result") if isinstance(result.get("result"), dict) else result
                    if isinstance(inner_res, dict):
                        for fpath in inner_res.get("created_files") or []:
                            f_str = str(fpath)
                            if f_str and f_str not in collected_files:
                                collected_files.append(f_str)
                        for art in inner_res.get("artifacts") or []:
                            art_dict = art.to_dict() if hasattr(art, "to_dict") else art
                            if art_dict and art_dict not in collected_artifacts:
                                collected_artifacts.append(art_dict)

                tool_content = self.serialize_tool_result(result)
                tool_message = {
                    "role": "tool",
                    "content": tool_content
                }
                if call.get("id"):
                    tool_message["tool_call_id"] = call["id"]

                turn_messages.append(tool_message)

                if tool_name in ("edit_file", "write_file"):
                    mutations_in_round = True

            # Если в данном раунде выполнялись изменения файлов, запускаем проверку проекта один раз в конце раунда
            if mutations_in_round:
                validation_result = self.execute_tool(
                    "validate_project",
                    {}
                )
                validation_content = self.serialize_tool_result(
                    validation_result
                )
                turn_messages.append({
                    "role": "user",
                    "content": f"[Системная проверка проекта после правки (validate_project)]\n{validation_content}"
                })
                validation_failed = not validation_result.get("success", True) or bool(validation_result.get("errors"))
                has_validation_errors = validation_failed

            step_messages = llm_messages[:-1] + turn_messages
            if hasattr(self.ai, "send_chat") and callable(self.ai.send_chat):
                next_response = self.ai.send_chat(
                    step_messages,
                    tools=tools_for_llm
                )
            else:
                next_response = self.ai.send_tool_step(
                    turn_messages,
                    tools=tools_for_llm
                )

            tool_calls = next_response.get("tool_calls", [])
            content = next_response.get("content", "")
            assistant_msg = next_response.get("message") or {
                "role": "assistant",
                "content": content,
                "tool_calls": tool_calls
            }

            if not tool_calls:
                turn_messages.append(assistant_msg)
                self.context_manager.commit_turn_messages(turn_messages, clean_user_input=user_input)
                if hasattr(self.ai, "messages"):
                    self.ai.messages = self.context_manager.build_messages_for_llm("")[:-1]
                ans = content if (isinstance(content, str) and content.strip()) else "Действие успешно выполнено."
                chat_payload = {
                    "type": "chat",
                    "answer": ans
                }
                if collected_files:
                    chat_payload["created_files"] = collected_files
                if collected_artifacts:
                    chat_payload["artifacts"] = collected_artifacts
                return chat_payload

        # При достижении лимита раундов запрашиваем финальный ответ без инструментов (tools=None)
        step_messages = llm_messages[:-1] + turn_messages
        if hasattr(self.ai, "send_chat") and callable(self.ai.send_chat):
            final_resp = self.ai.send_chat(
                step_messages,
                tools=None
            )
        else:
            final_resp = self.ai.send_tool_step(
                turn_messages,
                tools=None
            )
        final_content = final_resp.get("content", "").strip() if isinstance(final_resp, dict) else ""
        final_answer = final_content or "Достигнут максимальный лимит шагов инструментов (5). Выполнение остановлено."
        turn_messages.append({"role": "assistant", "content": final_answer})
        self.context_manager.commit_turn_messages(turn_messages, clean_user_input=user_input)
        if hasattr(self.ai, "messages"):
            self.ai.messages = self.context_manager.build_messages_for_llm("")[:-1]
        chat_payload = {
            "type": "chat",
            "answer": final_answer
        }
        if collected_files:
            chat_payload["created_files"] = collected_files
        if collected_artifacts:
            chat_payload["artifacts"] = collected_artifacts
        return chat_payload