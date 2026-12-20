"""
Совместимый фасад legacy-компонента AkakiyCloud поверх единого AkakiyCore.

Сохраняет обратную совместимость конструктора (`size`, `width`, `height`)
и состояний (включая legacy-состояние 'waiting' -> 'thinking') без дублирования
движка рендеринга Canvas.
"""

from typing import Any, Optional

from ui.akakiy_core import AkakiyCore


class AkakiyCloud(AkakiyCore):
    """Фасад обратной совместимости для legacy AkakiyCloud поверх AkakiyCore."""

    _LEGACY_STATE_MAP = {
        "waiting": "thinking",
    }

    def __init__(
        self,
        parent: Any,
        size: int = 130,
        width: Optional[int] = None,
        height: Optional[int] = None,
        **kwargs: Any,
    ) -> None:
        effective_w = width if width is not None else size
        effective_h = height if height is not None else size
        bg = kwargs.pop("bg", "#161b22")
        super().__init__(parent, width=effective_w, height=effective_h, bg=bg, **kwargs)
        self.size = min(effective_w, effective_h)

    def set_state(self, state: str) -> None:
        mapped = self._LEGACY_STATE_MAP.get(state, state)
        super().set_state(mapped)
