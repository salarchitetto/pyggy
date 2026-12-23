"""The two wire shapes, against fake servers (no real model is called)."""

import json
from types import SimpleNamespace

import httpx
import pytest

from pyggy.assistant.clients import (
    AssistantError,
    ClaudeClient,
    OpenAIShapeClient,
    ToolCall,
    ToolResult,
    ToolSpec,
    Turn,
)
from pyggy.assistant.providers import provider

SPEC = ToolSpec(
    "overview",
    "Net worth",
    {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
)


def test_chat_completions_shape_and_tool_calls():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "gpt-x",
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {"name": "overview", "arguments": "{}"},
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            },
        )

    c = OpenAIShapeClient(provider("openai"), "sk-test", httpx.MockTransport(handler))
    turns = [
        Turn("user", "hi"),
        Turn("assistant", "", (ToolCall("c0", "overview", {}),)),
        Turn("tool", results=(ToolResult("c0", "overview", '{"net_worth": 1}'),)),
    ]
    reply = c.chat("gpt-x", "SYSTEM", turns, [SPEC])
    assert seen["auth"] == "Bearer sk-test"
    msgs = seen["body"]["messages"]
    assert msgs[0] == {"role": "system", "content": "SYSTEM"}
    assert msgs[2]["tool_calls"][0]["function"]["name"] == "overview"
    assert msgs[3] == {"role": "tool", "tool_call_id": "c0", "content": '{"net_worth": 1}'}
    assert seen["body"]["tools"][0]["function"]["name"] == "overview"
    assert reply.calls == (ToolCall("c1", "overview", {}),) and reply.input_tokens == 10


def test_local_needs_no_key_and_says_when_it_isnt_running():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    c = OpenAIShapeClient(provider("ollama"), None, httpx.MockTransport(down))
    with pytest.raises(AssistantError, match="isn't running on this computer"):
        c.models()


def test_cloud_without_key_or_with_a_bad_one():
    with pytest.raises(AssistantError, match="key"):
        OpenAIShapeClient(provider("gemini"), None)
    c = OpenAIShapeClient(
        provider("openrouter"), "bad", httpx.MockTransport(lambda r: httpx.Response(401))
    )
    with pytest.raises(AssistantError, match="turned the key down"):
        c.models()


class FakeBlock(SimpleNamespace):
    def model_dump(self, **_kw):
        return {k: v for k, v in vars(self).items()}


class FakeSdk:
    def __init__(self, responses):
        self.calls = []
        self.responses = list(responses)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def _resp(blocks, stop="end_turn"):
    return SimpleNamespace(
        content=blocks,
        stop_reason=stop,
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=5, output_tokens=2),
    )


def test_claude_request_uses_strict_tools_adaptive_thinking_and_fallbacks():
    thinking = FakeBlock(type="thinking", thinking="", signature="sig")
    use = FakeBlock(type="tool_use", id="t1", name="overview", input={})
    sdk = FakeSdk([_resp([thinking, use], "tool_use")])
    c = ClaudeClient(provider("anthropic"), None, sdk_client=sdk)
    reply = c.chat("claude-opus-5-5", "SYS", [Turn("user", "hi")], [SPEC])
    sent = sdk.calls[0]
    assert sent["tools"][0]["strict"] is True and sent["thinking"] == {"type": "adaptive"}
    assert sent["fallbacks"] == "default" and sent["betas"] == ["server-side-fallback-2026-07-01"]
    assert reply.calls == (ToolCall("t1", "overview", {}),)
    # The assistant turn goes back unchanged, thinking block included.
    body = c.request_body(
        "claude-opus-5-5",
        "SYS",
        [
            Turn("user", "hi"),
            Turn("assistant", "", reply.calls, raw=reply.raw),
            Turn("tool", results=(ToolResult("t1", "overview", "{}"),)),
        ],
        [SPEC],
    )
    assert body["messages"][1]["content"][0]["type"] == "thinking"
    assert body["messages"][2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "t1",
        "content": "{}",
    }


def test_claude_refusal_is_reported():
    sdk = FakeSdk([_resp([], "refusal")])
    reply = ClaudeClient(provider("anthropic"), None, sdk_client=sdk).chat(
        "m", "s", [Turn("user", "x")], []
    )
    assert reply.refused
