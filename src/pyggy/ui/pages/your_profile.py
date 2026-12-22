"""Your profile: what Pyggy has worked out about your money (canvas "Profile").

Everything is worked out from the local database, and each line says what it's based on.
A typed figure wins over Pyggy's and every tab uses it. "Not right" stops every tab and the
assistant from using a line. With fewer than 3 full months: "Not sure yet", no range.
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QTableWidgetItem, QWidget

from pyggy.storage.db import Database
from pyggy.storage.repos import planning
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.questions import BY_ID
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class YourProfilePage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        lay = scroll_body(self)
        lay.addWidget(
            label(
                "This is what Pyggy has worked out about your money. Change anything that’s "
                "wrong, and every tab uses your version.",
                wrap=True,
            )
        )
        self.normal_card = Card("What’s normal for you")
        self.normal_card.add_header_widget(button("Use Pyggy’s figures", self._use_pyggy))
        self.normal_note = label("", muted=True, wrap=True)
        self.normal_card.body.addWidget(self.normal_note)
        self.normal_table = make_table(["Category", "Low", "High", "This month", "A normal month"])
        self.normal_table.itemChanged.connect(self._typed)
        self.normal_card.body.addWidget(self.normal_table)
        self.normal_total = label("", wrap=True)
        self.normal_card.body.addWidget(self.normal_total)
        lay.addWidget(self.normal_card)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.pattern_card = Card("Your pattern")
        self.pattern_rows = QWidget()
        from PySide6.QtWidgets import QVBoxLayout

        self.pattern_lay = QVBoxLayout(self.pattern_rows)
        self.pattern_lay.setContentsMargins(0, 0, 0, 0)
        self.pattern_card.body.addWidget(self.pattern_rows)
        self.told_card = Card("What you told Pyggy")
        self.told_card.add_header_widget(
            button("Edit in Settings", lambda: window.go_to("settings"))
        )
        self.told_table = make_table(["Answer", "", "Last changed"])
        self.told_card.body.addWidget(self.told_table)
        row.addWidget(self.pattern_card, 1)
        row.addWidget(self.told_card, 1)
        lay.addLayout(row)

        self.unsure_card = Card("Not sure yet")
        self.unsure_table = make_table(["", "", ""])
        self.unsure_card.body.addWidget(self.unsure_table)
        lay.addWidget(self.unsure_card)
        lay.addWidget(
            label(
                "Who can see this: it’s stored on this computer and isn’t sent anywhere.",
                muted=True,
                wrap=True,
            )
        )
        lay.addStretch()
        self._loading = False

    # -- rendering ----------------------------------------------------------------
    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot = snapshot
        money = snapshot.money
        if money is None:
            return
        hide = ui.hide_amounts
        self._loading = True
        normals = [n for n in money.normals if n.pyggy or n.typed or n.this_month]
        self.normal_table.setRowCount(len(normals))
        for r, n in enumerate(normals):
            cells = [
                _item(n.name, False),
                _item(fmt.thousands(n.low, hidden=hide) if n.low is not None else "–"),
                _item(fmt.thousands(n.high, hidden=hide) if n.high is not None else "–"),
                _item(fmt.thousands(n.this_month, hidden=hide)),
            ]
            normal = n.normal
            edit = QTableWidgetItem(
                "•••" if hide else (f"{normal:,.0f}" if normal is not None else "not sure yet")
            )
            edit.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            edit.setData(Qt.ItemDataRole.UserRole, n.name)
            if n.typed is not None:
                edit.setToolTip("Your figure. Every tab uses it until you change it back.")
            for c, item in enumerate(cells):
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.normal_table.setItem(r, c, item)
            if hide:
                edit.setFlags(edit.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.normal_table.setItem(r, 4, edit)
        _fit(self.normal_table, len(normals))
        changed = sum(1 for n in money.normals if n.typed is not None)
        self.normal_note.setText(
            money.basis
            + " Low and high are the lowest and highest of those months. Double-click a "
            "normal month to type your own."
        )
        total = money.normal_month_total()
        self.normal_total.setText(
            (f"All spending in a normal month: {fmt.money(total, hidden=hide)}. " if total else "")
            + (
                f"You changed {changed} figure{'s' if changed != 1 else ''}. Pyggy keeps using "
                "yours until you change it back."
                if changed
                else ""
            )
        )
        self._loading = False

        while self.pattern_lay.count():
            old = self.pattern_lay.takeAt(0)
            w = old.widget() if old is not None else None
            if w is not None:
                w.deleteLater()
        if not money.patterns:
            self.pattern_lay.addWidget(label(money.basis, muted=True, wrap=True))
        for p in money.patterns:
            line = QWidget()
            pl = QHBoxLayout(line)
            pl.setContentsMargins(0, 2, 0, 2)
            words = label(
                f"<b>{_hide_money(p.text, hide)}</b><br>"
                + (
                    "Marked wrong. No tab uses this now."
                    if p.rejected
                    else _hide_money(p.basis, hide)
                ),
                wrap=True,
            )
            words.setTextFormat(Qt.TextFormat.RichText)
            pl.addWidget(words, 1)
            pl.addWidget(button("Undo" if p.rejected else "Not right", self._rejecter(p.id)))
            self.pattern_lay.addWidget(line)

        told = _told(snapshot) or [
            ("Nothing yet", "Answer the questions in Settings → Redo the interview", "")
        ]
        self.told_table.setRowCount(len(told))
        for r, (q, v, when) in enumerate(told):
            for c, cell in enumerate([q, v, when]):
                self.told_table.setItem(r, c, _item(cell, False, c == 2))
        _fit(self.told_table, len(told), stretch=1)

        unsure = []
        for n in money.normals:
            if not n.sure and n.this_month:
                unsure.append(
                    (
                        f"What {n.name.lower()} costs you",
                        f"Only {n.months_used} month{'s' if n.months_used != 1 else ''} so far. "
                        "Pyggy waits for 3 before guessing.",
                        "waiting",
                    )
                )
        gaps = _gap_days(money)
        if gaps:
            unsure.append(
                (
                    f"Your balances on {gaps} day{'s' if gaps != 1 else ''}",
                    "Pyggy wasn’t opened, so those days are blank",
                    "left blank",
                )
            )
        self.unsure_table.setRowCount(len(unsure))
        for r, row_cells in enumerate(unsure):
            for c, cell in enumerate(row_cells):
                self.unsure_table.setItem(r, c, _item(cell, False, c == 2))
        _fit(self.unsure_table, len(unsure), stretch=1)
        self.unsure_card.setVisible(bool(unsure))

    # -- corrections --------------------------------------------------------------
    def _typed(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() != 4:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        text = item.text().replace("$", "").replace(",", "").strip()
        try:
            value = Decimal(text) if text else None
        except InvalidOperation:
            self.window_ref.notify("Type a number, like 350.")
            return

        def work(db: Database) -> None:
            typed = dict(planning.get_setting(db, "profile_typed", {}) or {})
            if value is None:
                typed.pop(name, None)
            else:
                typed[name] = str(value)
            planning.set_setting(db, "profile_typed", typed)

        self.window_ref.write(work, f"Every tab now uses your figure for {name}.")

    def _use_pyggy(self) -> None:
        self.window_ref.write(
            lambda db: planning.set_setting(db, "profile_typed", {}), "Back to Pyggy’s figures."
        )

    def _rejecter(self, pattern_id: str) -> Any:
        return lambda: self._reject(pattern_id)

    def _reject(self, pattern_id: str) -> None:
        def work(db: Database) -> None:
            rejected = set(planning.get_setting(db, "profile_rejected", []) or [])
            rejected ^= {pattern_id}
            planning.set_setting(db, "profile_rejected", sorted(rejected))

        self.window_ref.write(work, "Saved. Every tab and the assistant follow it.")


def _hide_money(text: str, hide: bool) -> str:
    import re

    return re.sub(r"\$[\d,]+", "an amount", text) if hide else text


def _told(snapshot: AppSnapshot) -> list[tuple[str, str, str]]:
    """Each answer with the date it last changed (children: ages only)."""
    last: dict[str, tuple[Any, str]] = {}
    for q, v, when in snapshot.answers_log:
        last[q] = (v, when)
    answers = (snapshot.profile or {}).get("answers") or {}
    rows = []
    for qid, value in answers.items():
        question = BY_ID.get(qid)
        if question is None or value in (None, "", []):
            continue
        when = last.get(qid, (None, ""))[1]
        shown = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        if isinstance(value, dict):
            shown = json.dumps(value)[:60]
        rows.append(
            (
                question.title,
                shown,
                f"{datetime.fromisoformat(when):%b %-d, %Y}" if when else "before history began",
            )
        )
    return rows


def _gap_days(money: Any) -> int:
    saved = [p.day for p in money.history.points if p.source == "saved"]
    if len(saved) < 2:
        return 0
    span = (saved[-1] - saved[0]).days + 1
    return max(0, span - len(saved))
