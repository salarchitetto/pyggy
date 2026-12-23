"""The built-in model: runs inside Pyggy with llama.cpp, after the one-time download.

The model file is Qwen 3 (4 billion, Apache 2.0). It's loaded once and kept in memory while
Pyggy runs. The chat template inside the file formats the conversation and the lookups; Qwen
answers a lookup request as ``<tool_call>{"name": ..., "arguments": {...}}</tool_call>``, which
is read back into the same ``Reply`` the other models give. Nothing goes over the network.

llama.cpp comes from the optional ``builtin`` extra (``llama-cpp-python``), which the
downloadable apps include. Without it, choosing Built in says so.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pyggy.assistant.clients import (
    AssistantError,
    Reply,
    ToolCall,
    ToolSpec,
    Turn,
    messages_for,
    tools_for,
)
from pyggy.assistant.download import BUILTIN_MODEL, is_ready, model_path
from pyggy.assistant.providers import BUILTIN

TOOL_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
CONTEXT = 16384
MAX_TOKENS = 1024

_lock = threading.Lock()
_loaded: dict[str, Any] = {}


def available() -> bool:
    """llama.cpp is part of this build."""
    try:
        import llama_cpp  # noqa: F401
    except ImportError:
        return False
    return True


def parse(text: str) -> Reply:
    """Qwen's output: lookup requests in <tool_call> tags, thinking in <think> (dropped)."""
    text = THINK.sub("", text)
    calls = []
    for i, m in enumerate(TOOL_CALL.finditer(text)):
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        args = data.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        calls.append(ToolCall(f"call_{i}", str(data.get("name") or ""), dict(args)))
    words = TOOL_CALL.sub("", text).strip()
    return Reply(words, tuple(calls), BUILTIN_MODEL.name)


class BuiltinClient:
    provider = BUILTIN

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or model_path()

    def models(self) -> list[str]:
        return [BUILTIN_MODEL.name] if is_ready() or (self.path.exists()) else []

    def _model(self) -> Any:
        if not available():
            raise AssistantError(
                "This copy of Pyggy doesn’t include the built-in model. Use Ollama or LM Studio."
            )
        if not self.path.exists():
            raise AssistantError(
                "The built-in model isn’t downloaded yet. Download it in Settings."
            )
        key = str(self.path)
        with _lock:
            if key not in _loaded:
                from llama_cpp import Llama

                _loaded[key] = Llama(
                    model_path=key,
                    # The template inside the file: it lists the lookups for the model. The
                    # generic "chatml" guess would drop them.
                    chat_format="chat_template.default",
                    n_ctx=CONTEXT,
                    n_threads=max(1, (os.cpu_count() or 2) - 1),
                    verbose=False,
                )
            return _loaded[key]

    def chat(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> Reply:
        llm = self._model()
        messages = messages_for(system + "\n/no_think", turns)
        try:
            out = llm.create_chat_completion(
                messages=messages,
                tools=tools_for(tools) or None,
                max_tokens=MAX_TOKENS,
                temperature=0.3,
            )
        except (ValueError, RuntimeError) as exc:
            raise AssistantError(f"The built-in model couldn’t answer: {exc}") from exc
        message = out["choices"][0]["message"]
        if message.get("tool_calls"):  # a chat format that already parsed them
            from pyggy.assistant.clients import parse_message

            return parse_message(message, BUILTIN_MODEL.name)
        return parse(str(message.get("content") or ""))
