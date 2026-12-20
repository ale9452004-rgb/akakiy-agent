"""
Адаптер SubAgentAdapter для подключения любого SubAgent (tools/agents)
в единый контракт доменного BaseAgent (agents).
"""

from typing import Any, Dict, List, Optional

from agents.base import BaseAgent
from agents.common import build_subagent_context
from tools.agents.base import SubAgent
from tools.agents.result import AgentResult


class SubAgentAdapter(BaseAgent):
    """
    Адаптер, оборачивающий специализированного SubAgent (tools/agents)
    в канонический интерфейс BaseAgent (agents).
    """

    def __init__(
        self,
        sub_agent: SubAgent,
        display_name: Optional[str] = None,
        tools: Optional[List[str]] = None,
    ) -> None:
        if not isinstance(sub_agent, SubAgent):
            raise TypeError(f"Ожидается экземпляр SubAgent, получен {type(sub_agent).__name__}")
        self.sub_agent = sub_agent
        super().__init__(
            name=sub_agent.name,
            description=sub_agent.description,
            capabilities=list(sub_agent.capabilities),
            tools=list(tools or []),
            enabled=sub_agent.enabled,
            display_name=display_name or sub_agent.name.capitalize(),
        )

    def execute(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> AgentResult:
        """Делегирует выполнение обёрнутому SubAgent через нормализованный AgentContext."""
        if not self.enabled or not self.sub_agent.enabled:
            return AgentResult.fail(
                error=f"Агент '{self.name}' отключен.",
                message=f"Агент '{self.name}' в данный момент неактивен.",
            )
        task_str = task.strip() if isinstance(task, str) else ""
        if not task_str:
            return AgentResult.fail(
                error=f"Не указана задача для агента '{self.name}'.",
                message="Запрос не может быть пустым.",
            )
        agent_ctx = build_subagent_context(task_str, context=context, **kwargs)
        result = self.sub_agent.run(agent_ctx)
        result.data.setdefault("agent", self.name)
        result.data.setdefault("display_name", self.display_name)
        return result
