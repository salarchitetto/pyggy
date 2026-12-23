"""The Assistant tab with a scripted model on this computer."""

from datetime import date

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QLabel

from pyggy.assistant import session
from pyggy.assistant.clients import Reply, ToolCall
from pyggy.assistant.providers import provider
from pyggy.context import open_demo_context
from pyggy.storage.repos import chats, planning
from pyggy.ui.assistant_widgets import ChangeCard, CompareWidget, ScenarioCard, ViewBlock
from pyggy.ui.main_window import MainWindow


class Scripted:
    provider = provider("ollama")

    def __init__(self, rounds, final):
        self.rounds, self.final = list(rounds), final

    def models(self):
        return ["qwen3:30b"]

    def chat(self, model, system, turns, tools):
        if self.rounds:
            return Reply(
                "", tuple(ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(self.rounds.pop(0)))
            )
        return Reply(self.final, ())


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    ctx = open_demo_context(date(2026, 12, 21))
    with ctx.open_db() as db:
        session.save_settings(db, session.AssistantSettings(True, "ollama", "qwen3:30b"))
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.show()
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    yield win
    win.background.wait()


def _ask(qtbot, win, monkeypatch, rounds, final, question):
    monkeypatch.setattr(session, "make_client", lambda p: Scripted(rounds, final))
    win.go_to("assistant")
    page = win.hosts["assistant"].page
    page.chat.ask(question)
    qtbot.waitUntil(lambda: page.chat.pending is None, timeout=20000)
    return page


def test_tab_shows_only_when_on_and_answers_with_pyggys_figures(qtbot, window, monkeypatch):
    assert "assistant" in [s.id for s in window.visible_specs()]
    whatif = {
        "market_move_pct": -20,
        "sell": "VTI",
        "sell_share_pct": 100,
        "buy": "TSLA",
        "more_monthly": None,
        "years": 10,
        "sell_when": "after",
    }
    page = _ask(
        qtbot,
        window,
        monkeypatch,
        [[("overview", {}), ("what_if", whatif)]],
        "That's the what-if. It would be $9,999,999 by 2031.\n\nMy view: keep Tesla under 5%.",
        "What if the market falls 20% and I sell VTI for Tesla?",
    )
    col = page.chat.column
    assert col.findChildren(ScenarioCard) and col.findChildren(CompareWidget)
    assert col.findChildren(ViewBlock)
    texts = " ".join(w.text() for w in col.findChildren(QLabel))
    assert "9,999,999" not in texts  # a number Pyggy didn't supply: the sentence is left out
    card = col.findChildren(ScenarioCard)[0]
    card.s_market.slider.setValue(0)
    card.s_sell.slider.setValue(0)
    assert card.card.result.change == 0  # nothing changed: today's figures
    # The chat was saved, on this computer.
    qtbot.waitUntil(lambda: page.chat.chat_id is not None, timeout=10000)
    with window.ctx.open_db() as db:
        assert chats.messages(db, page.chat.chat_id)[0].text.startswith("What if")


def test_budget_changes_only_after_change_it(qtbot, window, monkeypatch):
    cat = window.snapshot.finances.categories[0].category
    page = _ask(
        qtbot,
        window,
        monkeypatch,
        [[("propose_budget", {"category": cat, "monthly_budget": 321})]],
        "Here's a suggestion.",
        "Lower that budget",
    )
    with window.ctx.open_db() as db:
        assert planning.get_setting(db, "budgets", {}).get(cat) != "321"
    change = page.chat.column.findChildren(ChangeCard)[0]
    change.yes.click()
    qtbot.waitUntil(lambda: window.background.busy is False, timeout=10000)
    with window.ctx.open_db() as db:
        qtbot.waitUntil(
            lambda: planning.get_setting(db, "budgets", {}).get(cat) == "321", timeout=10000
        )


def test_a_problem_keeps_the_question_and_says_nothing_left(qtbot, window, monkeypatch):
    class Down(Scripted):
        def chat(self, *a):
            from pyggy.assistant.clients import AssistantError

            raise AssistantError("Ollama isn't running on this computer.")

    monkeypatch.setattr(session, "make_client", lambda p: Down([], ""))
    window.go_to("assistant")
    page = window.hosts["assistant"].page
    page.chat.ask("How are we doing?")
    qtbot.waitUntil(lambda: page.chat.pending is None, timeout=20000)
    assert page.chat.input.text() == "How are we doing?"
    words = " ".join(w.text() for w in page.chat.column.findChildren(QLabel))
    assert "Nothing left this computer." in words


def test_open_in_retirement_carries_the_whatif_and_saves_nothing(qtbot, window):
    from decimal import Decimal

    from pyggy.ui.pages.assistant import open_in_retirement

    open_in_retirement(window, "Market down 20%", Decimal(-50000), Decimal(500))
    page = window.hosts["retirement"].page
    assert page.assistant_whatif == ("Market down 20%", Decimal(-50000), Decimal(500))
    assert "Nothing is saved" in page.whatif_text.text()
    page.clear_whatif()
    assert page.assistant_whatif is None


def test_ask_about_this_starts_with_what_stands_out_and_opens_full_tab(qtbot, window, monkeypatch):
    monkeypatch.setattr(session, "make_client", lambda p: Scripted([[("overview", {})]], "Here."))
    window.go_to("finances")
    assert window.ask_button.isVisible()
    window.toggle_ask()
    panel = window.ask_panel
    assert panel.isVisible() and "Looking at Finances" in panel.looking.text()
    qtbot.waitUntil(lambda: panel.chat.pending is None and panel.chat.answered == 1, timeout=20000)
    asked = " ".join(w.text() for w in panel.chat.column.findChildren(QLabel))
    assert "?" in asked  # the starting question about what stands out
    window.go_to("investments")
    assert "Looking at Investments" in panel.looking.text()  # it follows the tab
    qtbot.waitUntil(lambda: panel.chat.chat_id is not None, timeout=10000)
    panel.open_full()
    assert not panel.isVisible() and window.current_tab_id() == "assistant"
    window.go_to("settings")
    assert not window.ask_button.isVisible()  # no money on Settings


def test_the_sample_household_shows_the_assistant_tab(qtbot, tmp_path):
    ctx = open_demo_context(date(2026, 12, 21))
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.show()
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    assert "assistant" in [s.id for s in win.visible_specs()]
    win.go_to("assistant")
    page = win.hosts["assistant"].page
    words = " ".join(w.text() for w in page.chat.column.findChildren(QLabel))
    assert "Where should the assistant run?" in words
    win.background.wait()
