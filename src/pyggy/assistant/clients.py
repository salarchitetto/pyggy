"""Talking to a model: one small interface, two wire shapes.

- Claude goes through the official ``anthropic`` SDK (Messages API, adaptive thinking,
  server-side refusal fallbacks).
- Ollama, LM Studio, OpenAI, Gemini and OpenRouter all speak the chat-completions shape, so one
  client covers them over plain HTTPS (or plain HTTP to 127.0.0.1 for the local ones).

Messages are kept in a neutral form (``Turn``). An assistant turn from Claude also keeps the
SDK's own content blocks (``raw``) so they go back unchanged, as the API requires.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from pyggy.assistant.providers import Provider

LOCAL_TIMEOUT = httpx.Timeout(300.0, connect=2.0)  # a big local model can take minutes
CLOUD_TIMEOUT = httpx.Timeout(120.0, connect=10.0)
CLAUDE_MAX_TOKENS = 16000
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AssistantError(RuntimeError):
    """A model couldn't be reached or refused the request; the message is shown as is."""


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
    raw: Any = None  # Claude: the content blocks, echoed back unchanged


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    text: str
    calls: tuple[ToolCall, ...]
    raw: Any = None
    input_tokens: int = 0
    output_tokens: int = 0
    refused: bool = False
    model: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class ChatClient(Protocol):
    provider: Provider

    def models(self) -> list[str]: ...

    def chat(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> Reply: ...

    def request_body(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> dict[str, Any]: ...


# -- chat-completions (Ollama, LM Studio, OpenAI, Gemini, OpenRouter) ------------------------
class OpenAIShapeClient:
    def __init__(
        self, provider: Provider, key: str | None, transport: httpx.BaseTransport | None = None
    ) -> None:
        if not provider.local and not key:
            raise AssistantError(f"Add your {provider.label} key in Settings first.")
        self.provider = provider
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._http = httpx.Client(
            base_url=provider.base_url,
            headers=headers,
            timeout=LOCAL_TIMEOUT if provider.local else CLOUD_TIMEOUT,
            transport=transport,
        )

    def _send(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        try:
            r = self._http.request(method, path, json=body)
        except httpx.ConnectError as exc:
            if self.provider.local:
                raise AssistantError(
                    f"{self.provider.label} isn't running on this computer. Start it, then try "
                    "again."
                ) from exc
            raise AssistantError(f"Couldn't reach {self.provider.label}.") from exc
        except httpx.HTTPError as exc:
            raise AssistantError(f"{self.provider.label} didn't answer: {exc}") from exc
        if r.status_code in (401, 403):
            raise AssistantError(f"{self.provider.label} turned the key down.")
        if r.status_code >= 400:
            raise AssistantError(f"{self.provider.label} answered with an error ({r.status_code}).")
        return r.json()

    def models(self) -> list[str]:
        data = self._send("GET", "/models")
        return sorted(str(m["id"]) for m in data.get("data", []) if m.get("id"))

    def request_body(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> dict[str, Any]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for t in turns:
            if t.role == "user":
                messages.append({"role": "user", "content": t.text})
            elif t.role == "assistant":
                m: dict[str, Any] = {"role": "assistant", "content": t.text or None}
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
        body: dict[str, Any] = {"model": model, "messages": messages}
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": s.name,
                        "description": s.description,
                        "parameters": s.schema,
                    },
                }
                for s in tools
            ]
        return body

    def chat(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> Reply:
        data = self._send(
            "POST", "/chat/completions", self.request_body(model, system, turns, tools)
        )
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AssistantError(f"{self.provider.label} sent back something unexpected.") from exc
        calls = []
        for i, c in enumerate(message.get("tool_calls") or []):
            fn = c.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_unreadable": fn.get("arguments")}
            calls.append(ToolCall(str(c.get("id") or f"call_{i}"), str(fn.get("name")), args))
        usage = data.get("usage") or {}
        return Reply(
            text=str(message.get("content") or ""),
            calls=tuple(calls),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            refused=data["choices"][0].get("finish_reason") == "content_filter",
            model=str(data.get("model") or model),
        )


# -- Claude (official SDK) -------------------------------------------------------------------
class ClaudeClient:
    def __init__(self, provider: Provider, key: str | None, sdk_client: Any = None) -> None:
        if not key and sdk_client is None:
            raise AssistantError("Add your Claude key in Settings first.")
        self.provider = provider
        if sdk_client is None:
            import anthropic

            sdk_client = anthropic.Anthropic(api_key=key, timeout=CLOUD_TIMEOUT.read)
        self._sdk = sdk_client

    def models(self) -> list[str]:
        import anthropic

        try:
            return sorted(m.id for m in self._sdk.models.list())
        except anthropic.AuthenticationError as exc:
            raise AssistantError("Claude turned the key down.") from exc
        except anthropic.APIConnectionError as exc:
            raise AssistantError("Couldn't reach Claude.") from exc
        except anthropic.APIStatusError as exc:
            raise AssistantError(f"Claude answered with an error ({exc.status_code}).") from exc

    def request_body(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> dict[str, Any]:
        messages: list[dict[str, Any]] = []
        for t in turns:
            if t.role == "user":
                messages.append({"role": "user", "content": t.text})
            elif t.role == "assistant":
                if t.raw is not None:
                    content = t.raw  # unchanged, thinking blocks and all
                else:
                    content = ([{"type": "text", "text": t.text}] if t.text else []) + [
                        {"type": "tool_use", "id": c.id, "name": c.name, "input": c.args}
                        for c in t.calls
                    ]
                messages.append({"role": "assistant", "content": content})
            else:
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "tool_result", "tool_use_id": r.id, "content": r.content}
                            for r in t.results
                        ],
                    }
                )
        return {
            "model": model,
            "max_tokens": CLAUDE_MAX_TOKENS,
            "system": system,
            "messages": messages,
            "tools": [
                {
                    "name": s.name,
                    "description": s.description,
                    "input_schema": s.schema,
                    "strict": True,
                }
                for s in tools
            ],
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": "medium"},
        }

    def chat(
        self, model: str, system: str, turns: Sequence[Turn], tools: Sequence[ToolSpec]
    ) -> Reply:
        import anthropic

        body = self.request_body(model, system, turns, tools)
        try:
            # If a safety check declines, the API re-runs the request on a fallback model.
            response = self._sdk.beta.messages.create(
                **body, betas=[FALLBACK_BETA], fallbacks="default"
            )
        except anthropic.AuthenticationError as exc:
            raise AssistantError("Claude turned the key down.") from exc
        except anthropic.RateLimitError as exc:
            raise AssistantError("Claude is busy for this key right now. Try again soon.") from exc
        except anthropic.APIConnectionError as exc:
            raise AssistantError("Couldn't reach Claude.") from exc
        except anthropic.APIStatusError as exc:
            raise AssistantError(f"Claude answered with an error ({exc.status_code}).") from exc
        text = "".join(b.text for b in response.content if b.type == "text")
        calls = tuple(
            ToolCall(b.id, b.name, dict(b.input)) for b in response.content if b.type == "tool_use"
        )
        raw = [b.model_dump(mode="json", exclude_none=True) for b in response.content]
        return Reply(
            text=text,
            calls=calls,
            raw=raw,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            refused=response.stop_reason == "refusal",
            model=response.model,
        )


def make_client(provider: Provider, key: str | None) -> ChatClient:
    if provider.api == "anthropic":
        return ClaudeClient(provider, key)
    return OpenAIShapeClient(provider, key)
