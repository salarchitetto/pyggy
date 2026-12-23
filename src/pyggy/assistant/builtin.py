"""The built-in model: runs inside Pyggy with llama.cpp, after a one-time download.

Not installed yet: until it is, choosing "Built in" says so and nothing else happens.
"""

from __future__ import annotations

from collections.abc import Sequence

from pyggy.assistant.clients import AssistantError, Reply, ToolSpec, Turn
from pyggy.assistant.providers import BUILTIN


class BuiltinClient:
    provider = BUILTIN

    def models(self) -> list[str]:
        return []

    def chat(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> Reply:
        raise AssistantError(
            "The built-in model isn't downloaded yet. Use Ollama or LM Studio for now."
        )
