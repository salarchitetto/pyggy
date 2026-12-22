"""Suggestions tab (canvas "Suggestions"): facts and trade-offs, never advice."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from finance_core.suggestions import CHILDREN_TAG, Suggestion, is_small, summary
from pyggy.storage.repos import planning
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow


class SuggestionsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.shown_math: set[str] = set()
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_worth = Tile("hero", "Worth a year", lead=True)
        self.t_open = Tile("butter", "Open")
        self.t_soon = Tile("sky", "Do soon")
        self.t_done = Tile("mist", "Done this year")
        for t, stretch in (
            (self.t_worth, 13),
            (self.t_open, 10),
            (self.t_soon, 10),
            (self.t_done, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        self.groups = QVBoxLayout()
        self.groups.setSpacing(8)
        lay.addLayout(self.groups)
        lay.addWidget(
            label(
                "Suggestions come from fixed rules applied to your own figures on "
                "this computer. They’re prompts to look into, not financial advice.",
                muted=True,
                wrap=True,
            )
        )
        lay.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot, self.ui = snapshot, ui
        p = snapshot.planner
        if p is None:
            return
        hide = ui.hide_amounts
        states = p.states
        open_items = [s for s in p.suggestions if s.id not in states]
        done = [s for s in p.suggestions if s.id in states]
        take = p.month_take_home
        big = [s for s in open_items if not is_small(s, take) and s.value_year > 0]
        total = sum((s.value_year for s in big), Decimal(0))
        when = fmt.when_short(snapshot.generated_at, snapshot.generated_at, comma=True)
        self.summary.setText(summary(open_items, take, lambda v: fmt.money(v, hidden=hide)))
        small_n = sum(1 for s in open_items if is_small(s, take))
        self.t_worth.set(
            fmt.money(total, hidden=hide),
            f"{small_n} small one{'s' if small_n != 1 else ''} left out"
            if small_n
            else "a year, est.",
            when,
            estimate=True,
            hidden=hide,
        )
        self.t_open.set(str(len(open_items)), "to look at", when)
        soon = [s for s in open_items if s.deadline and (s.deadline - p.today).days <= 45]
        self.t_soon.set(
            str(len(soon)),
            f"next deadline {soon[0].deadline:%b} {soon[0].deadline.day}"
            if soon and soon[0].deadline
            else "nothing has a deadline",
            when,
        )
        year_done = [
            s
            for s in done
            if str(states[s.id].get("date", ""))[:4] == str(p.today.year)
            and states[s.id].get("state") == "done"
        ]
        self.t_done.set(
            str(len(year_done)),
            f"worth {fmt.money(sum((s.value_year for s in year_done), Decimal(0)), hidden=hide)} a year, est.",  # noqa: E501
            when,
        )
        while self.groups.count():
            item = self.groups.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
        kids = [s for s in open_items if s.tag == CHILDREN_TAG]
        open_items = [s for s in open_items if s.tag != CHILDREN_TAG]
        groups = [
            ("Largest first", [s for s in open_items if not is_small(s, take)]),
            ("For your children: no yearly worth, because it depends on tax and growth", kids),
            (
                f"Small for your pay: under {fmt.money(take * Decimal('0.05'), hidden=hide)} "
                "a year, 5% of a month’s take-home, so left out of the total",
                [s for s in open_items if is_small(s, take)],
            ),
            ("Done and dismissed", done),
        ]
        for title, items in groups:
            if not items:
                continue
            card = Card(title)
            for s in items:
                card.body.addWidget(self._card(s, states.get(s.id), hide))
            self.groups.addWidget(card)

    def _card(self, s: Suggestion, state: Any, hide: bool) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 6, 0, 6)
        top = QHBoxLayout()
        kind = "Done" if state and state.get("state") == "done" else s.tag
        top.addWidget(tag(kind, "warn" if s.tag == "Time-sensitive" and not state else "quiet"))
        top.addWidget(label(s.title, name="cardTitle"), 1)
        if s.value_year:
            top.addWidget(
                label(f"worth {fmt.money(s.value_year, hidden=hide)} a year, est.", muted=True)
            )
        if s.deadline:
            top.addWidget(tag(f"by {s.deadline:%b} {s.deadline.day}, {s.deadline.year}", "quiet"))
        lay.addLayout(top)
        lay.addWidget(label(s.detail, wrap=True))
        math = label(s.math, muted=True, wrap=True)
        math.setVisible(s.id in self.shown_math)
        lay.addWidget(math)
        actions = QHBoxLayout()
        toggle = button(
            "Hide the math" if s.id in self.shown_math else "Show the math",
            lambda: self._toggle_math(s.id),
        )
        actions.addWidget(toggle)
        actions.addStretch()
        if state:
            actions.addWidget(button("Put back", lambda: self._set(s.id, None)))
        else:
            actions.addWidget(button("Done", lambda: self._set(s.id, "done"), kind="primary"))
            actions.addWidget(button("Dismiss", lambda: self._set(s.id, "dismissed")))
        lay.addLayout(actions)
        return box

    def _toggle_math(self, sid: str) -> None:
        self.shown_math ^= {sid}
        if self.snapshot is not None:
            self.show_snapshot(self.snapshot, self.ui)

    def _set(self, sid: str, state: str | None) -> None:
        def work(db: Database) -> None:
            states = planning.get_setting(db, "suggestions_state", {}) or {}
            if state is None:
                states.pop(sid, None)
            else:
                states[sid] = {
                    "state": state,
                    "date": self.snapshot.planner.today.isoformat()
                    if self.snapshot and self.snapshot.planner
                    else "",
                }
            planning.set_setting(db, "suggestions_state", states)

        self.window_ref.write(work, "Moved back to open." if state is None else f"Marked {state}.")
