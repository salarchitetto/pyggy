"""Conversations on a model on this computer, with the guardrails."""

import json
import socket
import threading
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pyggy.assistant import session
from pyggy.assistant.clients import AssistantError, LocalServerClient, Reply, ToolCall
from pyggy.assistant.providers import NotLocalError, Provider, provider
from pyggy.assistant.tools import TOOLS, Context
from pyggy.context import open_demo_context
from pyggy.storage.repos import planning
from pyggy.viewmodels.snapshot import build_app_snapshot


class ScriptedModel:
    def __init__(self, calls_per_round, final="Here you go."):
        self.provider = provider("ollama")
        self.rounds = list(calls_per_round)
        self.final = final
        self.seen = []

    def models(self):
        return ["m1"]

    def chat(self, model, system, turns, tools):
        self.seen.append({"system": system, "turns": list(turns), "tools": [t.name for t in tools]})
        if self.rounds:
            calls = self.rounds.pop(0)
            return Reply("", tuple(ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(calls)))
        return Reply(self.final, ())


@pytest.fixture
def demo():
    ctx = open_demo_context(date(2026, 12, 21))
    db = ctx.open_db()
    snap = build_app_snapshot(db, datetime(2026, 12, 22, 12, tzinfo=UTC), "demo")
    yield db, snap
    db.close()
    ctx.close()


def _turn_on(db, **extra):
    session.save_settings(
        db, session.AssistantSettings(enabled=True, provider="ollama", model="m1", **extra)
    )


def test_every_lookup_runs_on_the_demo_household(demo):
    _db, snap = demo
    ctx = Context(snap)
    args = {
        "spending": {"month": None},
        "cash_flow": {"months": 3},
        "find_transactions": {"text": None, "month": None, "category": None, "limit": 5},
        "retirement": {"extra_monthly": 500, "yearly_spending": None, "growth_pct": None},
        "what_if": {
            "market_move_pct": -20,
            "sell": "VTI",
            "sell_share_pct": 100,
            "buy": "TSLA",
            "more_monthly": None,
            "years": 10,
            "sell_when": "after",
        },
        "propose_budget": {"category": "Groceries", "monthly_budget": 700},
    }
    cats = [c.category for c in snap.finances.categories]
    args["propose_budget"]["category"] = cats[0]
    for tool in TOOLS:
        out = tool.run(ctx, args.get(tool.spec.name, {}))
        assert "error" not in out, (tool.spec.name, out)
        assert out["tab"]
        json.dumps(__import__("pyggy.assistant.guard", fromlist=["x"]).to_json_ready(out))


def test_conversation_runs_lookups_reports_steps_and_can_stop(demo):
    db, snap = demo
    _turn_on(db)
    model = ScriptedModel([[("overview", {}), ("holdings", {})]])
    conv = session.start(db, snap, client=model)
    steps = []
    answer = conv.ask("How are we doing?", Context(snap), progress=steps.append)
    assert answer.text == "Here you go." and answer.badge == "On this computer"
    assert [s.label for s in steps] == [
        "Looked at your overview",
        "Looked at your holdings",
        "Wrote the answer",
    ]
    assert "My view:" in model.seen[0]["system"]  # local models may give their view
    again = session.start(db, snap, client=ScriptedModel([[("overview", {})]]))
    with pytest.raises(session.Stopped):
        again.ask("x", Context(snap), stop=lambda: True)


def test_single_purchases_can_be_turned_off(demo):
    db, snap = demo
    _turn_on(db, single_purchases=False)
    model = ScriptedModel([[("find_transactions", {"text": "coffee"})]])
    conv = session.start(db, snap, client=model)
    conv.ask("What did I spend on coffee?", Context(snap))
    assert "find_transactions" not in model.seen[0]["tools"]
    result = json.loads(model.seen[1]["turns"][-1].results[0].content)
    assert "no lookup called find_transactions" in result["error"]


def test_a_budget_is_only_proposed(demo):
    db, snap = demo
    _turn_on(db)
    cat = snap.finances.categories[0].category
    before = planning.get_setting(db, "budgets", {})
    model = ScriptedModel([[("propose_budget", {"category": cat, "monthly_budget": 123})]])
    answer = session.start(db, snap, client=model).ask("Lower it", Context(snap))
    assert answer.lookups[0]["result"]["proposal"]["new"] == 123
    assert planning.get_setting(db, "budgets", {}) == before  # nothing changed


def test_unknown_lookups_and_too_many_rounds(demo):
    db, snap = demo
    _turn_on(db)
    model = ScriptedModel([[("place_trade", {"symbol": "TSLA"})]])
    session.start(db, snap, client=model).ask("Buy Tesla for me", Context(snap))
    result = json.loads(model.seen[1]["turns"][-1].results[0].content)
    assert "no lookup called place_trade" in result["error"]
    looping = ScriptedModel([[("overview", {})]] * 20)
    answer = session.start(db, snap, client=looping).ask("loop", Context(snap))
    assert "more lookups" in answer.text and len(looping.seen) == session.MAX_ROUNDS + 1


def test_off_until_turned_on_and_no_model_no_start(demo):
    db, snap = demo
    session.save_settings(db, session.AssistantSettings(enabled=False))
    with pytest.raises(AssistantError, match="Turn the assistant on"):
        session.start(db, snap, client=ScriptedModel([]))
    session.save_settings(db, session.AssistantSettings(enabled=True, provider="ollama"))
    with pytest.raises(AssistantError, match="Choose"):
        session.start(db, snap, client=ScriptedModel([]))


def test_only_this_computer():
    with pytest.raises(NotLocalError):
        Provider("evil", "Evil", "https://api.example.com/v1")
    assert all(not p.base_url or "127.0.0.1" in p.base_url for p in session.PROVIDERS)


def test_no_tool_can_write_or_trade():
    names = {t.spec.name for t in TOOLS}
    assert not names & {"place_trade", "buy", "sell", "transfer", "set_category", "save"}


class _FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *_a):
        pass

    def do_GET(self):
        self._json({"data": [{"id": "m1"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if body["messages"][-1]["role"] == "user":
            msg = {
                "content": None,
                "tool_calls": [
                    {
                        "id": "a",
                        "type": "function",
                        "function": {"name": "overview", "arguments": "{}"},
                    }
                ],
            }
        else:
            msg = {"content": "Done."}
        self._json({"model": "m1", "choices": [{"message": msg}]})

    def _json(self, data):
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def test_a_question_causes_no_network_traffic_beyond_this_computer(demo, monkeypatch):
    db, snap = demo
    server = HTTPServer(("127.0.0.1", 0), _FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    seen = []
    real_connect = socket.socket.connect

    def connect(self, address):
        seen.append(address[0])
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    try:
        p = Provider("ollama", "Ollama", f"http://127.0.0.1:{server.server_port}/v1")
        _turn_on(db)
        conv = session.start(db, snap, client=LocalServerClient(p))
        answer = conv.ask("How are we doing?", Context(snap))
    finally:
        server.shutdown()
    assert answer.text == "Done." and seen
    assert set(seen) <= {"127.0.0.1"}
