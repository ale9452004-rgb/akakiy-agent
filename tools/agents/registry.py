"""
Реестр специализированных Sub-Agent'ов (AgentRegistry) Акакия.

Наследует общую потокобезопасную основу BaseAgentRegistry и предзагружает
встроенных воркеров (Echo, Image, Presentation, Document, Research, Coding, File).
"""

import threading
from typing import List, Optional

from agents.common import BaseAgentRegistry
from tools.agents.base import SubAgent


class AgentRegistry(BaseAgentRegistry):
    """Потокобезопасный реестр Sub-Agent'ов."""

    _expected_type = SubAgent
    _case_insensitive = False

    def list_agents(self, enabled_only: bool = True) -> List[SubAgent]:
        """Возвращает список зарегистрированных SubAgent (по умолчанию только включённых)."""
        return super().list_agents(enabled_only=enabled_only)

    def get_all(self, enabled_only: bool = True) -> List[SubAgent]:
        """Алиас для list_agents (единообразие с SkillRegistry)."""
        return self.list_agents(enabled_only=enabled_only)


SubAgentRegistry = AgentRegistry

_registry_instance: Optional[AgentRegistry] = None
_registry_lock = threading.RLock()


def _init_default_registry() -> AgentRegistry:
    """Создаёт реестр и регистрирует стандартных агентов."""
    from tools.agents.echo import EchoAgent
    from tools.agents.image import ImageAgent
    from tools.agents.presentation import PresentationAgent
    from tools.agents.document import DocumentAgent
    from tools.agents.research import ResearchAgent
    from tools.agents.coding import CodingAgent
    from tools.agents.file import FileAgent
    from tools.agents.web_artifact import WebArtifactAgent
    from tools.agents.spreadsheet import SpreadsheetAgent
    from tools.agents.video import VideoAgent

    reg = AgentRegistry()
    reg.register(EchoAgent())
    reg.register(ImageAgent())
    reg.register(PresentationAgent())
    reg.register(DocumentAgent())
    reg.register(ResearchAgent())
    reg.register(CodingAgent())
    reg.register(FileAgent())
    reg.register(WebArtifactAgent())
    reg.register(SpreadsheetAgent())
    reg.register(VideoAgent())
    return reg


def get_agent_registry() -> AgentRegistry:
    """Возвращает глобальный синглтон AgentRegistry с инициализированными встроенными агентами."""
    global _registry_instance
    with _registry_lock:
        if _registry_instance is None:
            _registry_instance = _init_default_registry()
        return _registry_instance


def reset_agent_registry() -> None:
    """Сбрасывает синглтон реестра агентов (используется для изоляции в тестах)."""
    global _registry_instance
    with _registry_lock:
        _registry_instance = None
