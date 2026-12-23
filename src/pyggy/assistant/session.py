"""One conversation with the assistant, on a model running on this computer.

The model answers from Pyggy's lookups (``tools``). It can't write anything, move money or
place a trade, because no such tool exists; a proposed budget change comes back as a proposal
the person accepts or not. Nothing leaves the computer.

Runs on a worker thread. ``progress`` is called as each step really finishes, and ``stop`` is
checked between steps, so the window can show real progress and a working Stop button.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pyggy.assistant import guard
from pyggy.assistant.clients import AssistantError, ChatClient, ToolResult, Turn
from pyggy.assistant.providers import PROVIDERS, Provider, provider
from pyggy.assistant.tools import BY_NAME, Context, tools_for_settings

SETTING = "assistant"
MAX_ROUNDS = 8  # lookups per question before the assistant must answer
KEEP = ("forever", "30 days", "until quit")


@dataclass(frozen=True)
class AssistantSettings:
    enabled: bool = False
    provider: str = "builtin"
    model: str = ""
    single_purchases: bool = True  # may the model look at single purchases
    keep_chats: str = "forever"

    @classmethod
    def from_raw(cls, raw: Mapping[str, Any] | None) -> AssistantSettings:
        r = dict(raw or {})
        keep = str(r.get("keep_chats") or "forever")
        return cls(
            enabled=bool(r.get("enabled", False)),
            provider=str(r.get("provider") or "builtin"),
            model=str(r.get("model") or ""),
            single_purchases=bool(r.get("single_purchases", True)),
            keep_chats=keep if keep in KEEP else "forever",
        )

    def to_raw(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "model": self.model,
            "single_purchases": self.single_purchases,
            "keep_chats": self.keep_chats,
        }


def load_settings(db: Any) -> AssistantSettings:
    from pyggy.storage.repos import planning

    return AssistantSettings.from_raw(planning.get_setting(db, SETTING, {}))


def save_settings(db: Any, settings: AssistantSettings) -> None:
    from pyggy.storage.repos import planning

    planning.set_setting(db, SETTING, settings.to_raw())


class Stopped(Exception):  # noqa: N818 - the person pressed Stop
    pass


@dataclass(frozen=True)
class Step:
    label: str  # "Looked at holdings"
    seconds: float
    lookup: dict[str, Any] | None = None  # the lookup that just finished, for the figures


@dataclass(frozen=True)
class Answer:
    text: str  # the model's words, before checks (see answers.py)
    steps: tuple[Step, ...]
    lookups: tuple[dict[str, Any], ...]  # {"tool", "args", "result"} for the result cards
    seconds: float
    model: str
    badge: str = "On this computer"


ProgressFn = Callable[[Step], None]


class Conversation:
    def __init__(
        self,
        provider: Provider,
        model: str,
        client: ChatClient,
        settings: AssistantSettings,
        *,
        names: Iterable[str] = (),
    ) -> None:
        self.provider = provider
        self.model = model
        self.client = client
        self.settings = settings
        self.names = tuple(names)
        self.turns: list[Turn] = []
        self.specs = [t.spec for t in tools_for_settings(settings.single_purchases)]
        self.allowed = {s.name for s in self.specs}

    def ask(
        self,
        question: str,
        ctx: Context,
        progress: ProgressFn | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> Answer:
        if not question.strip():
            raise AssistantError("Type a question first.")
        start = time.monotonic()
        system = guard.system_prompt(self.names, ctx.view)
        self.turns.append(Turn("user", question))
        steps: list[Step] = []
        lookups: list[dict[str, Any]] = []

        def done(label: str, lookup: dict[str, Any] | None = None) -> None:
            step = Step(label, time.monotonic() - start, lookup)
            steps.append(step)
            if progress is not None:
                progress(step)

        for _ in range(MAX_ROUNDS + 1):
            if stop is not None and stop():
                raise Stopped
            reply = self.client.chat(self.model, system, self.turns, self.specs)
            self.turns.append(Turn("assistant", reply.text, reply.calls))
            if not reply.calls:
                done("Wrote the answer")
                return Answer(
                    reply.text, tuple(steps), tuple(lookups), time.monotonic() - start, self.model
                )
            outputs = []
            for call in reply.calls:
                tool = BY_NAME.get(call.name) if call.name in self.allowed else None
                if tool is None:
                    data: dict[str, Any] = {"error": f"There's no lookup called {call.name}."}
                else:
                    try:
                        data = tool.run(ctx, call.args)
                    except Exception as exc:  # a lookup must never crash the conversation
                        data = {"error": f"That lookup failed: {type(exc).__name__}."}
                    entry = {"tool": call.name, "args": call.args, "result": data}
                    lookups.append(entry)
                    done(f"Looked at {tool.label}", entry)
                text = json.dumps(guard.to_json_ready(data), ensure_ascii=False)
                outputs.append(ToolResult(call.id, call.name, text))
            self.turns.append(Turn("tool", results=tuple(outputs)))
        return Answer(
            "That took more lookups than I'm allowed for one question. Try asking about one part "
            "of it at a time.",
            tuple(steps),
            tuple(lookups),
            time.monotonic() - start,
            self.model,
        )


def names_for(profile: Mapping[str, Any]) -> list[str]:
    from pyggy.viewmodels import format as fmt

    p = profile or {}
    partner = p.get("partner") if isinstance(p.get("partner"), dict) else {}
    first = fmt.first_names(p)
    have = {1: bool(p.get("name")), 2: bool((partner or {}).get("name"))}
    return [first[n] for n in (1, 2) if have[n]]


def make_client(p: Provider) -> ChatClient:
    if p.id == "builtin":
        from pyggy.assistant.builtin import BuiltinClient

        return BuiltinClient()
    from pyggy.assistant.clients import LocalServerClient

    return LocalServerClient(p)


def start(db: Any, snapshot: Any, *, client: ChatClient | None = None) -> Conversation:
    """A new conversation from the saved settings. ``client`` is for tests."""
    settings = load_settings(db)
    if not settings.enabled:
        raise AssistantError("Turn the assistant on in Settings first.")
    p = provider(settings.provider)
    client = client or make_client(p)
    model = settings.model
    if not model:
        raise AssistantError(f"Choose a {p.label} model in Settings, Assistant.")
    return Conversation(p, model, client, settings, names=names_for(snapshot.profile))


def find_local(timeout: float = 1.5) -> dict[str, list[str]]:
    """Ollama and LM Studio, if they're open now, with their models: {"ollama": [...]}."""
    import httpx

    from pyggy.assistant.clients import LocalServerClient

    found: dict[str, list[str]] = {}
    for p in PROVIDERS:
        if not p.base_url:
            continue
        c = LocalServerClient(p)
        c._http.timeout = httpx.Timeout(timeout)
        try:
            found[p.id] = c.models()
        except AssistantError:
            continue
    return found


@dataclass
class Timings:
    """How long answers take on this computer, by model: for "usually 1 to 2 minutes"."""

    seconds: dict[str, list[float]] = field(default_factory=dict)

    def add(self, model: str, s: float) -> None:
        self.seconds.setdefault(model, []).append(round(s, 1))
        self.seconds[model] = self.seconds[model][-20:]

    def usual(self, model: str) -> tuple[float, float] | None:
        xs = sorted(self.seconds.get(model, []))
        if len(xs) < 3:
            return None
        return xs[len(xs) // 4], xs[(3 * len(xs)) // 4]
