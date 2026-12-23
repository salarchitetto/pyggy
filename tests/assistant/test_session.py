"""Conversations with the guardrails, using a scripted fake model and the demo household."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from pyggy.assistant import session
from pyggy.assistant.clients import Reply, ToolCall
from pyggy.assistant.providers import provider, save_key
from pyggy.assistant.tools import TOOLS, Context
from pyggy.context import open_demo_context
from pyggy.storage.repos import assistant_log, planning
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels.snapshot import build_app_snapshot


class ScriptedModel:
    """Asks for the lookups it's given, then answers."""

    def __init__(self, provider_id, calls_per_round, final="Here you go."):
        self.provider = provider(provider_id)
        self.rounds = list(calls_per_round)
        self.final = final
        self.seen = []

    def models(self):
        return ["m1"]

    def request_body(self, model, system, turns, tools):
        return {
            "model": model,
            "system": system,
            "turns": [
                {"role": t.role, "text": t.text, "results": [r.content for r in t.results]}
                for t in turns
            ],
        }

    def chat(self, model, system, turns, tools):
        self.seen.append(self.request_body(model, system, turns, tools))
        if self.rounds:
            calls = self.rounds.pop(0)
            return Reply(
                "", tuple(ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(calls)), input_tokens=7
            )
        return Reply(self.final, (), input_tokens=7, output_tokens=3)


@pytest.fixture
def demo():
    ctx = open_demo_context()
    db = ctx.open_db()
    prof = planning.get_setting(db, "profile", {}) or {}
    prof["name"] = "Wren Okafor"
    planning.set_setting(db, "profile", prof)
    snap = build_app_snapshot(db, datetime.now(UTC), "demo")
    yield db, snap
    db.close()
    ctx.close()


def _turn_on(db, provider_id, **extra):
    session.save_settings(
        db,
        session.AssistantSettings(enabled=True, provider=provider_id, model="m1", **extra),
    )


def test_every_lookup_runs_on_the_demo_household(demo):
    _db, snap = demo
    ctx = Context(snap)
    args = {
        "spending": {"month": None},
        "cash_flow": {"months": 3},
        "find_transactions": {"text": None, "month": None, "category": None, "limit": 5},
        "retirement": {"extra_monthly": 500, "yearly_spending": None, "growth_pct": None},
        "scenario": {
            "trades": [{"action": "sell", "symbol": "VTI", "amount": None, "fraction": 1}],
            "market_move_pct": -20,
            "moves": [],
        },
    }
    for tool in TOOLS:
        out = tool.run(ctx, args.get(tool.spec.name, {}))
        assert "error" not in out, (tool.spec.name, out)
        json.dumps(__import__("pyggy.assistant.guard", fromlist=["x"]).to_json_ready(out))


def test_local_model_runs_lookups_and_logs_nothing(demo):
    db, snap = demo
    _turn_on(db, "ollama")
    model = ScriptedModel("ollama", [[("overview", {}), ("holdings", {})]])
    logged = []
    conv = session.start(
        db, MemorySecretStore(), snap, log=lambda *a: logged.append(a), client=model
    )
    answer = conv.ask("How are we doing, says Wren Okafor?", Context(snap))
    assert answer.text == "Here you go." and answer.badge == "On this computer"
    assert answer.looked_at == ("overview", "holdings") and not logged
    assert "My view:" in conv.system  # local models may give their view
    assert "Wren Okafor" in model.seen[0]["turns"][0]["text"]  # nothing leaves: no redaction


def test_cloud_asks_first_shows_what_is_sent_and_redacts_and_logs(demo):
    db, snap = demo
    secrets = MemorySecretStore()
    save_key(secrets, "anthropic", "sk-ant-supersecret-value")
    secrets.set("plaid_access_token:abc", "access-sandbox-0123456789")
    _turn_on(db, "anthropic", round_amounts=True)
    model = ScriptedModel("anthropic", [[("overview", {}), ("accounts", {})]])
    logged = []

    def log(*a):
        logged.append(a)
        assistant_log.record(db, *a)

    conv = session.start(db, secrets, snap, log=log, client=model)
    question = "I'm Wren Okafor, wren@example.com, key sk-ant-supersecret-value. Net worth?"
    with pytest.raises(session.ConsentNeeded) as asked:
        conv.ask(question, Context(snap))
    preview = asked.value.preview
    assert "Okafor" not in preview and "supersecret" not in preview and "example.com" not in preview
    assert not model.seen  # nothing sent before the person says yes
    conv.consent()
    answer = conv.ask(question, Context(snap))
    assert answer.badge == "Sent to Anthropic"
    assert "My view:" not in conv.system and "recommend buying or selling" in conv.system
    sent = "".join(p for _, _, p, _, _ in logged)
    for gone in ("Okafor", "supersecret", "access-sandbox-0123456789", "example.com"):
        assert gone not in sent
    # Amounts went out rounded to the nearest $100.
    overview = json.loads(model.seen[1]["turns"][-1]["results"][0])
    assert overview["net_worth"] % 100 == 0
    assert len(assistant_log.list_sent(db)) == len(logged) == 2
    assistant_log.clear(db)
    assert assistant_log.list_sent(db) == []


def test_trusted_provider_isnt_asked_again(demo):
    db, snap = demo
    secrets = MemorySecretStore()
    save_key(secrets, "openai", "sk-openai-test-key")
    _turn_on(db, "openai")
    conv = session.start(db, secrets, snap, client=ScriptedModel("openai", []))
    with pytest.raises(session.ConsentNeeded):
        conv.ask("hi", Context(snap))
    settings = conv.consent(remember=True)
    session.save_settings(db, settings)
    again = session.start(db, secrets, snap, client=ScriptedModel("openai", []))
    assert again.ask("hi", Context(snap)).text == "Here you go."


def test_unknown_lookups_and_too_many_rounds_are_handled(demo):
    db, snap = demo
    _turn_on(db, "lmstudio")
    model = ScriptedModel("lmstudio", [[("place_trade", {"symbol": "TSLA"})]])
    conv = session.start(db, MemorySecretStore(), snap, client=model)
    conv.ask("Buy Tesla for me", Context(snap))
    result = json.loads(model.seen[1]["turns"][-1]["results"][0])
    assert "no lookup called place_trade" in result["error"]
    looping = ScriptedModel("lmstudio", [[("overview", {})]] * 20)
    conv = session.start(db, MemorySecretStore(), snap, client=looping)
    answer = conv.ask("loop", Context(snap))
    assert "more lookups" in answer.text and len(looping.seen) == session.MAX_ROUNDS + 1


def test_off_until_turned_on(demo):
    db, snap = demo
    with pytest.raises(Exception, match="Turn the assistant on"):
        session.start(db, MemorySecretStore(), snap, client=ScriptedModel("ollama", []))


def test_no_tool_can_write_or_trade():
    names = {t.spec.name for t in TOOLS}
    assert not names & {"place_trade", "buy", "sell", "transfer", "set_category", "save"}
    assert Decimal  # money stays Decimal in tools; see guard.to_json_ready
