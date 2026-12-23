"""One conversation with the assistant, with the guardrails applied.

- Local models (Ollama, LM Studio) see the lookups as they are; nothing leaves the computer
  and nothing is logged.
- Cloud models: the first message of a conversation stops with ``ConsentNeeded`` and the exact
  request that would be sent, unless the person has said not to ask again for that provider.
  Everything sent is redacted (``guard.Redactor``) and logged word for word.
- The model answers from Pyggy's lookups (``tools``); it can't write anything, move money or
  place a trade, because no such tool exists.

Runs on a worker thread; it touches the database only through the ``log`` callback.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from pyggy.assistant import guard
from pyggy.assistant.clients import AssistantError, ChatClient, Reply, ToolResult, Turn, make_client
from pyggy.assistant.providers import PROVIDERS, Provider, get_key, provider
from pyggy.assistant.tools import BY_NAME, TOOLS, Context

SETTING = "assistant"
MAX_ROUNDS = 8  # lookups per question before the assistant must answer


@dataclass(frozen=True)
class AssistantSettings:
    enabled: bool = False
    provider: str = ""
    model: str = ""
    round_amounts: bool = False
    ask_before_cloud: bool = True
    trusted: tuple[str, ...] = ()  # providers the person said not to ask about again
    cloud_opinions: bool = False  # opinions from cloud models: off unless turned on

    @classmethod
    def from_raw(cls, raw: Mapping[str, Any] | None) -> AssistantSettings:
        r = dict(raw or {})
        return cls(
            enabled=bool(r.get("enabled", False)),
            provider=str(r.get("provider") or ""),
            model=str(r.get("model") or ""),
            round_amounts=bool(r.get("round_amounts", False)),
            ask_before_cloud=bool(r.get("ask_before_cloud", True)),
            trusted=tuple(str(x) for x in r.get("trusted") or ()),
            cloud_opinions=bool(r.get("cloud_opinions", False)),
        )

    def to_raw(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "model": self.model,
            "round_amounts": self.round_amounts,
            "ask_before_cloud": self.ask_before_cloud,
            "trusted": list(self.trusted),
            "cloud_opinions": self.cloud_opinions,
        }


def load_settings(db: Any) -> AssistantSettings:
    from pyggy.storage.repos import planning

    return AssistantSettings.from_raw(planning.get_setting(db, SETTING, {}))


def save_settings(db: Any, settings: AssistantSettings) -> None:
    from pyggy.storage.repos import planning

    planning.set_setting(db, SETTING, settings.to_raw())


class ConsentNeeded(Exception):  # noqa: N818 - it's a question to the person, not an error
    """The first cloud message of a conversation: show ``preview`` (exactly what would be
    sent), then call ``Conversation.consent()`` and ask again, or switch to a local model."""

    def __init__(self, provider: Provider, preview: str) -> None:
        super().__init__(f"Send this to {provider.company}?")
        self.provider = provider
        self.preview = preview


@dataclass(frozen=True)
class Answer:
    text: str
    looked_at: tuple[str, ...]  # "Looked at: overview, holdings"
    badge: str  # "On this computer" / "Sent to Anthropic"
    refused: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    tool_results: tuple[dict[str, Any], ...] = field(default_factory=tuple)  # for result cards


LogFn = Callable[[str, str, str, int, int], None]  # provider, model, payload, in, out


class Conversation:
    def __init__(
        self,
        provider: Provider,
        model: str,
        client: ChatClient,
        settings: AssistantSettings,
        *,
        names: Iterable[str] = (),
        redactor: guard.Redactor | None = None,
        log: LogFn | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.client = client
        self.settings = settings
        self.redactor = None if provider.local else (redactor or guard.Redactor())
        self.log = log
        self.turns: list[Turn] = []
        self.consented = (
            provider.local or not settings.ask_before_cloud or (provider.id in settings.trusted)
        )
        self.system = guard.system_prompt(provider.local, settings.cloud_opinions, names)
        self.specs = [t.spec for t in TOOLS]

    # -- consent ------------------------------------------------------------------------
    def preview(self, question: str) -> str:
        """The exact first request, as it would be sent (after redaction)."""
        turns = [*self.turns, Turn("user", self._out(question))]
        body = self.client.request_body(self.model, self.system, turns, self.specs)
        return json.dumps(body, indent=2, ensure_ascii=False)

    def consent(self, remember: bool = False) -> AssistantSettings:
        """The person said Send. With ``remember``, don't ask again for this provider; the
        returned settings are for the caller to save."""
        self.consented = True
        if remember and self.provider.id not in self.settings.trusted:
            self.settings = replace(
                self.settings, trusted=(*self.settings.trusted, self.provider.id)
            )
        return self.settings

    # -- asking -------------------------------------------------------------------------
    def _out(self, text: str) -> str:
        return self.redactor.text(text) if self.redactor else text

    def _send(self) -> Reply:
        reply = self.client.chat(self.model, self.system, self.turns, self.specs)
        if self.log is not None and not self.provider.local:
            body = self.client.request_body(self.model, self.system, self.turns, self.specs)
            self.log(
                self.provider.id,
                self.model,
                json.dumps(body, ensure_ascii=False),
                reply.input_tokens,
                reply.output_tokens,
            )
        return reply

    def ask(self, question: str, ctx: Context) -> Answer:
        if not question.strip():
            raise AssistantError("Type a question first.")
        if not self.consented:
            raise ConsentNeeded(self.provider, self.preview(question))
        self.turns.append(Turn("user", self._out(question)))
        looked: list[str] = []
        results: list[dict[str, Any]] = []
        tokens_in = tokens_out = 0
        for _ in range(MAX_ROUNDS + 1):
            reply = self._send()
            tokens_in += reply.input_tokens
            tokens_out += reply.output_tokens
            self.turns.append(Turn("assistant", reply.text, reply.calls, raw=reply.raw))
            if reply.refused:
                return Answer(
                    reply.text or "The model declined to answer that one.",
                    tuple(looked),
                    self.provider.badge,
                    True,
                    tokens_in,
                    tokens_out,
                )
            if not reply.calls:
                return Answer(
                    reply.text,
                    tuple(looked),
                    self.provider.badge,
                    False,
                    tokens_in,
                    tokens_out,
                    tuple(results),
                )
            outputs = []
            for call in reply.calls:
                tool = BY_NAME.get(call.name)
                if tool is None:
                    data: dict[str, Any] = {"error": f"There's no lookup called {call.name}."}
                else:
                    try:
                        data = tool.run(ctx, call.args)
                    except Exception as exc:  # a lookup must never crash the conversation
                        data = {"error": f"That lookup failed: {type(exc).__name__}."}
                    if tool.label not in looked:
                        looked.append(tool.label)
                    results.append({"tool": call.name, "args": call.args, "result": data})
                ready = guard.to_json_ready(data, self.redactor)
                outputs.append(
                    ToolResult(call.id, call.name, json.dumps(ready, ensure_ascii=False))
                )
            self.turns.append(Turn("tool", results=tuple(outputs)))
        return Answer(
            "That took more lookups than I'm allowed for one question. Try asking about one "
            "part of it at a time.",
            tuple(looked),
            self.provider.badge,
            False,
            tokens_in,
            tokens_out,
        )


# -- starting one ----------------------------------------------------------------------------
def names_for(profile: Mapping[str, Any]) -> tuple[list[str], dict[str, str]]:
    """(first names for the model, full name -> first name for the redactor)."""
    from pyggy.viewmodels import format as fmt

    p = profile or {}
    partner = p.get("partner") if isinstance(p.get("partner"), dict) else {}
    full = {1: str(p.get("name") or ""), 2: str((partner or {}).get("name") or "")}
    first = fmt.first_names(p)
    shown = [first[n] for n in (1, 2) if full[n]]
    return shown, {full[n]: first[n] for n in (1, 2) if full[n]}


def start(
    db: Any,
    secrets: Any,
    snapshot: Any,
    *,
    log: LogFn | None = None,
    client: ChatClient | None = None,
) -> Conversation:
    """A new conversation from the saved settings. ``client`` is for tests."""
    settings = load_settings(db)
    if not settings.enabled:
        raise AssistantError("Turn the assistant on in Settings first.")
    p = provider(settings.provider) if settings.provider else None
    if p is None:
        raise AssistantError("Choose where the assistant's model runs in Settings.")
    if client is None:
        client = make_client(p, get_key(secrets, p.id))
    model = settings.model or p.default_model
    if not model:
        raise AssistantError(f"Choose a {p.label} model in Settings.")
    shown, full = names_for(snapshot.profile)
    secret_values = [v for n in secrets.names() if (v := secrets.get(n))]
    redactor = guard.Redactor(secret_values, full, settings.round_amounts)
    return Conversation(p, model, client, settings, names=shown, redactor=redactor, log=log)


def find_local(timeout: float = 1.5) -> dict[str, list[str]]:
    """Local model programs that are running now, with their models: {"ollama": [...]}."""
    import httpx

    from pyggy.assistant.clients import OpenAIShapeClient

    found: dict[str, list[str]] = {}
    for p in PROVIDERS:
        if not p.local:
            continue
        c = OpenAIShapeClient(p, None)
        c._http.timeout = httpx.Timeout(timeout)
        try:
            found[p.id] = c.models()
        except AssistantError:
            continue
    return found


def test_key(provider_id: str, key: str, client: ChatClient | None = None) -> list[str]:
    """Check a cloud key by listing its models; raises AssistantError if it's turned down."""
    p = provider(provider_id)
    c = client or make_client(p, key.strip())
    models = c.models()
    if not models:
        raise AssistantError(f"{p.label} accepted the key but listed no models.")
    return models
