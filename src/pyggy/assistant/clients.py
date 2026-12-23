"""Talking to a model on this computer.

Ollama and LM Studio both speak the chat-completions shape on 127.0.0.1, so one client covers
them. The built-in model plugs into the same ``ChatClient`` interface. Every request goes to
a loopback address; anything else is refused before a connection is made.

Messages are kept in a neutral form (``Turn``) so the conversation code doesn't depend on any
one program's wire format.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from pyggy.assistant.providers import Provider, check_local

TIMEOUT = httpx.Timeout(300.0, connect=2.0)  # a big model on a laptop can take minutes


class AssistantError(RuntimeError):
    """The model couldn't answer; the message is shown as is. Nothing left the computer."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    id: str
    name: str
    content: str  # JSON text


@dataclass(frozen=True)
class Turn:
    role: str  # "user", "assistant" or "tool"
    text: str = ""
    calls: tuple[ToolCall, ...] = ()
    results: tuple[ToolResult, ...] = ()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    text: str
    calls: tuple[ToolCall, ...]
    model: str = ""


class ChatClient(Protocol):
    provider: Provider

    def models(self) -> list[str]: ...

    def chat(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> Reply: ...


def messages_for(system: str, turns: Sequence[Turn]) -> list[dict[str, Any]]:
    """The chat-completions message list (also what the built-in model is given)."""
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for t in turns:
        if t.role == "user":
            messages.append({"role": "user", "content": t.text})
        elif t.role == "assistant":
            # "" not None: some chat templates (Qwen 3) can't handle an empty content.
            m: dict[str, Any] = {"role": "assistant", "content": t.text or ""}
            if t.calls:
                m["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.args)},
                    }
                    for c in t.calls
                ]
            messages.append(m)
        else:
            messages.extend(
                {"role": "tool", "tool_call_id": r.id, "content": r.content} for r in t.results
            )
    return messages


def tools_for(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {"name": s.name, "description": s.description, "parameters": s.schema},
        }
        for s in tools
    ]


def parse_message(message: dict[str, Any], model: str) -> Reply:
    calls = []
    for i, c in enumerate(message.get("tool_calls") or []):
        fn = c.get("function") or {}
        raw = fn.get("arguments") or "{}"
        try:
            args = raw if isinstance(raw, dict) else json.loads(raw)
        except json.JSONDecodeError:
            args = {"_unreadable": raw}
        calls.append(ToolCall(str(c.get("id") or f"call_{i}"), str(fn.get("name")), args))
    return Reply(str(message.get("content") or ""), tuple(calls), model)


class LocalServerClient:
    """Ollama or LM Studio, on 127.0.0.1."""

    def __init__(self, provider: Provider, transport: httpx.BaseTransport | None = None) -> None:
        self.provider = provider
        self._http = httpx.Client(
            base_url=check_local(provider.base_url), timeout=TIMEOUT, transport=transport
        )

    def _send(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        try:
            r = self._http.request(method, path, json=body)
        except httpx.ConnectError as exc:
            raise AssistantError(
                f"{self.provider.label} isn't running on this computer. Open it, then try again."
            ) from exc
        except httpx.TimeoutException as exc:
            raise AssistantError(f"{self.provider.label} took too long to answer.") from exc
        except httpx.HTTPError as exc:
            raise AssistantError(f"{self.provider.label} didn't answer: {exc}") from exc
        if r.status_code >= 400:
            raise AssistantError(f"{self.provider.label} answered with an error ({r.status_code}).")
        return r.json()

    def models(self) -> list[str]:
        data = self._send("GET", "/models")
        return sorted(str(m["id"]) for m in data.get("data", []) if m.get("id"))

    def chat(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> Reply:
        body: dict[str, Any] = {"model": model, "messages": messages_for(system, turns)}
        if tools:
            body["tools"] = tools_for(tools)
        data = self._send("POST", "/chat/completions", body)
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AssistantError(f"{self.provider.label} sent back something unexpected.") from exc
        return parse_message(message, str(data.get("model") or model))
