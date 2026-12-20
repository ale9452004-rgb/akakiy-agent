"""
Реестр агентов (AgentRegistry) multi-agent архитектуры Акакия.

Наследует общую потокобезопасную основу BaseAgentRegistry и добавляет
поиск по capability / tool и унифицированное выполнение execute().
"""

import threading
from typing import Any, Dict, List, Optional

from agents.base import BaseAgent
from agents.common import BaseAgentRegistry
from tools.agents.result import AgentResult


class AgentRegistry(BaseAgentRegistry):
    """Потокобезопасный реестр доменных агентов multi-agent архитектуры."""

    _expected_type = BaseAgent
    _case_insensitive = True

    def find_by_capability(self, capability: str, enabled_only: bool = False) -> List[BaseAgent]:
        """Находит всех агентов, обладающих указанной возможностью (capability)."""
        clean_cap = str(capability).strip().lower()
        with self._lock:
            return [
                a for a in self._agents.values()
                if a.has_capability(clean_cap) and (not enabled_only or a.enabled)
            ]

    def find_by_tool(self, tool_name: str, enabled_only: bool = False) -> List[BaseAgent]:
        """Находит всех агентов, к которым привязан указанный инструмент."""
        clean_tool = str(tool_name).strip().lower()
        with self._lock:
            return [
                a for a in self._agents.values()
                if a.has_tool(clean_tool) and (not enabled_only or a.enabled)
            ]

    def execute(
        self,
        agent_name: str,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> AgentResult:
        """Безопасно маршрутизирует выполнение задачи через агента по его имени."""
        agent = self.get(agent_name)
        if agent is None:
            return AgentResult.fail(
                error=f"Агент '{agent_name}' не найден в AgentRegistry.",
                message=f"Ошибка маршрутизации: агент '{agent_name}' отсутствует в системе.",
            )

        if not agent.enabled:
            return AgentResult.fail(
                error=f"Агент '{agent.name}' отключен.",
                message=f"Агент '{agent.name}' в данный момент неактивен.",
            )

        try:
            return agent.execute(task=task, context=context, **kwargs)
        except Exception as ex:
            return AgentResult.fail(
                error=f"Исключение при выполнении агента '{agent.name}': {ex}",
                message=f"Сбой выполнения агента '{agent.name}': {ex}",
            )


# Синглтон-хранилище (при необходимости совместного использования)
_global_registry: Optional[AgentRegistry] = None
_global_registry_lock = threading.RLock()


def get_agent_registry() -> AgentRegistry:
    """Возвращает экземпляр глобального реестра агентов без скрытых автозагрузок."""
    global _global_registry
    with _global_registry_lock:
        if _global_registry is None:
            _global_registry = AgentRegistry()
        return _global_registry


def reset_agent_registry() -> None:
    """Сбрасывает глобальный экземпляр реестра агентов и зависимый AgentService (для изоляции в тестах)."""
    global _global_registry
    with _global_registry_lock:
        if _global_registry is not None:
            _global_registry.clear()
            _global_registry = None
    try:
        from agents.service import reset_agent_service
        reset_agent_service()
    except Exception:
        pass
