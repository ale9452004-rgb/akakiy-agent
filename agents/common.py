"""
Унифицированный базовый слой реестров и контекста агентов Акакия.

Устраняет дублирование между multi-agent реестром (agents.registry)
и реестром специализированных sub-agent'ов (tools.agents.registry).
"""

import logging
import threading
from typing import Any, Dict, List, Optional, Type

from tools.agents.context import AgentContext

logger = logging.getLogger(__name__)


def build_subagent_context(
    task: str,
    context: Optional[Any] = None,
    **kwargs: Any,
) -> AgentContext:
    """
    Нормализует произвольный входной контекст (dict / AgentContext / object)
    в канонический AgentContext для SubAgent.run().
    """
    merged_meta: Dict[str, Any] = {}
    if isinstance(context, dict):
        merged_meta.update(context)
    elif hasattr(context, "metadata") and isinstance(context.metadata, dict):
        merged_meta.update(context.metadata)
    elif hasattr(context, "to_dict") and callable(context.to_dict):
        try:
            merged_meta.update(context.to_dict().get("metadata", {}))
        except Exception as exc:
            logger.debug(f"build_subagent_context: не удалось прочитать metadata из context.to_dict(): {exc}")
    merged_meta.update(kwargs)

    files: List[str] = []
    if "files" in kwargs and isinstance(kwargs["files"], list):
        files = [str(f) for f in kwargs["files"]]
    elif context and hasattr(context, "get") and isinstance(context.get("files"), list):
        files = [str(f) for f in context.get("files")]
    elif hasattr(context, "files") and isinstance(context.files, list):
        files = [str(f) for f in context.files]

    progress_cb = getattr(context, "progress_callback", None)

    agent_ctx = AgentContext(
        task=task,
        metadata=merged_meta,
        files=files,
        progress_callback=progress_cb,
    )
    if isinstance(context, dict) and "parent_agent" in context:
        setattr(agent_ctx, "parent_agent", context["parent_agent"])
    return agent_ctx


class BaseAgentRegistry:
    """
    Потокобезопасный базовый реестр агентов (общая реализация для BaseAgent и SubAgent).
    """

    _expected_type: Type[Any] = object
    _type_label: str = "агента"
    _case_insensitive: bool = True

    def __init__(self) -> None:
        self._agents: Dict[str, Any] = {}
        self._lock = threading.RLock()

    def _normalize_name(self, name: str) -> str:
        clean = str(name).strip()
        return clean.lower() if self._case_insensitive else clean

    def register(self, agent: Any, override: bool = True) -> None:
        """Регистрирует агента в реестре с проверкой базового типа и непустого имени."""
        if not isinstance(agent, self._expected_type):
            raise TypeError(
                f"Ожидается экземпляр {self._expected_type.__name__}, получен {type(agent).__name__}"
            )

        name = getattr(agent, "name", "")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{self._expected_type.__name__} обязан иметь непустое строковое имя (name).")

        key = self._normalize_name(name)
        with self._lock:
            if not override and key in self._agents:
                raise ValueError(f"Агент с именем '{name}' уже зарегистрирован в реестре.")
            self._agents[key] = agent

    def unregister(self, name: str) -> Optional[Any]:
        """Удаляет агента из реестра по имени."""
        key = self._normalize_name(name)
        with self._lock:
            return self._agents.pop(key, None)

    def get(self, name: str) -> Optional[Any]:
        """Возвращает зарегистрированного агента по имени или None."""
        key = self._normalize_name(name)
        with self._lock:
            return self._agents.get(key)

    def has(self, name: str) -> bool:
        """Проверяет наличие агента в реестре."""
        key = self._normalize_name(name)
        with self._lock:
            return key in self._agents

    def enable(self, name: str) -> bool:
        """Включает агента по имени."""
        with self._lock:
            agent = self.get(name)
            if agent is not None:
                agent.enabled = True
                return True
            return False

    def disable(self, name: str) -> bool:
        """Отключает агента по имени."""
        with self._lock:
            agent = self.get(name)
            if agent is not None:
                agent.enabled = False
                return True
            return False

    def list_agents(self, enabled_only: bool = False) -> List[Any]:
        """Возвращает список зарегистрированных агентов."""
        with self._lock:
            if enabled_only:
                return [a for a in self._agents.values() if getattr(a, "enabled", True)]
            return list(self._agents.values())

    def clear(self) -> None:
        """Полностью очищает реестр."""
        with self._lock:
            self._agents.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._agents)

    def __contains__(self, name: str) -> bool:
        return self.has(name)

    def __repr__(self) -> str:
        with self._lock:
            names = list(self._agents.keys())
            return f"<{type(self).__name__} count={len(names)} agents={names}>"
