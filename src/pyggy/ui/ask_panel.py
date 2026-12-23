""" "Ask about this" (canvas note on the Assistant page).

- One button beside Hide amounts, on every tab with money on it, only when the assistant is on.
- The panel takes 384 and the tab beside it gets narrower (its own small layout), so nothing is
  covered. Under 1250 wide it opens over the tab instead.
- It starts with one question about whatever stands out on that tab, such as a category over
  budget or a negative Left to spend. It isn't asked until the panel is opened.
- "Looking at {tab}, {as-of time}". Changing tabs keeps it open and changes what it's looking
  at. "Open full tab" carries the chat over to the Assistant tab.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

from pyggy.ui.pages.assistant import ChatView
from pyggy.ui.widgets import button, label
from pyggy.viewmodels import format as fmt

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

WIDTH = 384
OVERLAY_BELOW = 1250
MONEY_TABS = frozenset(
    {
        "today",
        "finances",
        "this-month",
        "where-it-went",
        "retirement",
        "quit",
        "investments",
        "goals",
        "home",
        "property",
        "accounts",
        "net-worth",
        "invested",
    }
)


def starter(tab_id: str, snapshot: Any) -> str:
    """One question about whatever stands out on the tab."""
    f = snapshot.finances
    if tab_id in ("finances", "today", "this-month") and f is not None and f.budget > 0:
        if f.budget - f.spent < 0:
            return "Why is Left to spend negative?"
        over = f.over_categories
        if over:
            return f"Why is {over[0].category} over budget?"
    if tab_id == "where-it-went" and snapshot.money and len(snapshot.money.months) >= 2:
        return "What changed most in my spending this month?"
    if tab_id in ("retirement", "quit", "invested"):
        return "What would get me to “enough” sooner?"
    if tab_id == "investments":
        return "How concentrated are my investments?"
    if tab_id == "goals" and snapshot.planner is not None:
        behind = [
            g
            for g in snapshot.planner.goals
            if not g.done and not g.on_track(snapshot.planner.today)
        ]
        if behind:
            return f"How do I get {behind[0].name} back on track?"
    if tab_id == "home":
        return "How much home can we afford without delaying when I could quit?"
    return "What stands out here?"


class AskPanel(QFrame):
    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window_ref = window
        self.setObjectName("askPanel")
        self.setProperty("card", True)
        self.setFixedWidth(WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        head = QHBoxLayout()
        head.addWidget(label("Ask about this", name="cardTitle"), 1)
        head.addWidget(button("Open full tab", self.open_full, kind="link"))
        head.addWidget(button("Close", self.close_panel))
        lay.addLayout(head)
        self.looking = label("", muted=True, wrap=True)
        lay.addWidget(self.looking)
        self.chat = ChatView(window, "finances", compact=True)
        lay.addWidget(self.chat, 1)
        self.asked_for: set[str] = set()
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """A solid card, so it reads clearly when it opens over the tab."""
        from pyggy.ui import theme
        from pyggy.ui.design import tokens

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = theme.manager()
        p.setPen(m.color("rule"))
        p.setBrush(m.color("card"))
        r = tokens.radius("card")
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), r, r)
        p.end()

    def look_at(self, tab_id: str) -> None:
        snap = self.window_ref.snapshot
        if snap is None:
            return
        spec = next((s for s in (*self.window_ref.specs, *_subs()) if s.id == tab_id), None)
        self.chat.tab_id = tab_id
        when = fmt.when_short(snap.generated_at, snap.generated_at)
        self.looking.setText(f"Looking at {spec.title if spec else tab_id}, {when}")

    def open_for(self, tab_id: str) -> None:
        snap = self.window_ref.snapshot
        if snap is None:
            return
        self.look_at(tab_id)
        self.chat.show_snapshot(
            self.window_ref.snapshot_for(tab_id), self.window_ref.ui_state.hide_amounts
        )
        self.show()
        self.raise_()
        if tab_id not in self.asked_for and self.chat.settings().model:
            self.asked_for.add(tab_id)
            self.chat.ask(starter(tab_id, self.window_ref.snapshot_for(tab_id)))

    def close_panel(self) -> None:
        self.hide()
        self.window_ref.place_ask_panel()

    def open_full(self) -> None:
        """Carry the chat over to the Assistant tab."""
        win = self.window_ref
        conv, chat_id = self.chat.conv, self.chat.chat_id
        self.close_panel()
        win.go_to("assistant")
        host = win.hosts.get("assistant")
        page = host.page if host is not None else None
        if page is None:
            return
        full = page.chat  # type: ignore[attr-defined]
        if chat_id:
            full.open_chat(chat_id, conv)  # keeps the conversation's context too


def _subs() -> tuple[Any, ...]:
    from pyggy.ui.registry import SUB_SPECS

    return SUB_SPECS
