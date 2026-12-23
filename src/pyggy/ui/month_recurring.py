"""This month → Recurring and owed (canvas "ThisMonthRecurring").

- Recurring charges audit: every repeating charge, its type, whether it's still going, what
  it cost this year and what it comes to a month, with a note when two active charges look
  like the same kind of thing (two phone plans).
- Friend IOU tracker: who owes you, for what and how much, kept in Pyggy (never part of net
  worth). Money that comes in for the same amount is offered as "Is this them?".
- Paid back by friends: paybacks by month.
- Real spending (shared with Where it went).
"""

from __future__ import annotations

import calendar
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from finance_core.models import Transaction, TxnKind
from pyggy.services.review import answer_money_in
from pyggy.storage.db import Database
from pyggy.storage.repos import owed as owed_repo
from pyggy.ui.charts_month import (
    KIND_ROLE,
    STATUS_ROLE,
    ChargeDelegate,
    MonthBars,
    StatusDelegate,
)
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.real_spending import RealSpendingCard, _clear
from pyggy.ui.widgets import Card, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

WORDS = {2: "Two", 3: "Three", 4: "Four", 5: "Five"}


def _day(d: Any) -> str:
    return f"{calendar.month_abbr[d.month]} {d.day}"


class AuditCard(Card):
    def __init__(self) -> None:
        super().__init__("Recurring charges audit")
        self.badge = tag("", "quiet")
        self.add_header_widget(self.badge)
        self.table = make_table(
            ["Charge", "Status", "Last charge", "Next (est.)", "This year", "≈ a month"]
        )
        self.table.setItemDelegateForColumn(0, ChargeDelegate(self.table))
        self.table.setItemDelegateForColumn(1, StatusDelegate(self.table))
        self.body.addWidget(self.table)
        self.alikes = QVBoxLayout()
        self.alikes.setSpacing(2)
        self.body.addLayout(self.alikes)
        self.note = label("", muted=True, wrap=True)
        self.body.addWidget(self.note)

    def show_view(self, snapshot: AppSnapshot, hide: bool) -> None:
        v = snapshot.recurring_owed
        if v is None:
            return
        year = snapshot.generated_at.astimezone().year
        self.badge.setText(
            f"≈{fmt.money(v.each_month, hidden=hide)}/mo active · "
            f"{fmt.money(v.each_year, hidden=hide)}/yr"
        )
        self.badge.setVisible(bool(v.recurring))
        self.table.horizontalHeaderItem(4).setText(f"{year} total")  # type: ignore[union-attr]
        rows = v.recurring
        self.table.setRowCount(len(rows))
        accounts = {a.account.id: a.account for a in snapshot.accounts}
        for i, r in enumerate(rows):
            paid_from = accounts.get(r.account_id)
            name = _item((snapshot.mark(paid_from) if paid_from else "") + r.name, False)
            name.setData(KIND_ROLE, r.kind)
            name.setToolTip(f"{r.how_often}, {fmt.money(r.amount, hidden=hide, cents=True)}")
            status = _item("", False)
            status.setData(STATUS_ROLE, r.status)
            if r.next is None:
                nxt = "–"
            elif r.status == "yearly" and r.next.year != r.last.year + 1:
                nxt = f"~{r.next:%b %Y}"
            else:
                nxt = f"~{_day(r.next)}"
            total = (
                f"{fmt.money(r.year_total, hidden=hide, cents=True)} ×{r.year_count}"
                if r.year_count
                else "–"
            )
            cells = [
                name,
                status,
                _item(_day(r.last), False),
                _item(nxt, False, r.next is None),
                _item(total),
                _item(
                    fmt.money(r.per_month, hidden=hide, cents=True) if r.per_month else "–",
                    True,
                    r.per_month is None,
                ),
            ]
            for c, item in enumerate(cells):
                self.table.setItem(i, c, item)
        _fit(self.table, len(rows), stretch=1)
        _clear(self.alikes)
        for kind, names, monthly in v.look_alikes:
            word = WORDS.get(len(names), str(len(names)))
            listed = ", ".join(names[:-1]) + f" and {names[-1]}"
            self.alikes.addWidget(
                label(
                    f"<b>{word} active {kind.lower()} charges:</b> {listed}, about "
                    f"{fmt.money(monthly, hidden=hide, cents=True)} a month together. Worth "
                    f"checking you still need {'both' if len(names) == 2 else 'all of them'}.",
                    wrap=True,
                )
            )
        if not rows:
            self.note.setText(
                "Repeating charges show here once Pyggy has seen each one at least twice."
            )
        else:
            self.note.setText(
                f"Every charge Pyggy has seen repeat on your linked accounts, with what it cost "
                f"in {year}. Yearly charges are spread across 12 months. “Stopped” means it "
                "missed its usual date twice, so it’s left out of the monthly total."
            )


class IouCard(Card):
    def __init__(self, window: MainWindow) -> None:
        super().__init__("Friend IOU tracker")
        self.window_ref = window
        form = QHBoxLayout()
        form.setSpacing(6)
        self.who = QLineEdit()
        self.who.setPlaceholderText("Who")
        self.what = QLineEdit()
        self.what.setPlaceholderText("For what")
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("$")
        self.amount.setMaximumWidth(90)
        add = QPushButton("Add")
        add.clicked.connect(self._add)
        self.amount.returnPressed.connect(self._add)
        form.addWidget(self.who, 2)
        form.addWidget(self.what, 3)
        form.addWidget(self.amount, 1)
        form.addWidget(add)
        self.body.addLayout(form)
        self.error = label("", wrap=True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(2)
        self.body.addLayout(self.rows)
        self.body.addWidget(
            label(
                "Saved in Pyggy on this computer. What people owe you is never added to net worth.",
                muted=True,
                wrap=True,
            )
        )
        self.body.addStretch()

    def show_view(self, snapshot: AppSnapshot, hide: bool) -> None:
        v = snapshot.recurring_owed
        if v is None:
            return
        _clear(self.rows)
        if not v.owed:
            self.rows.addWidget(
                label("Nothing tracked yet. Add who owes you, what for and how much.", muted=True)
            )
        for o in v.owed:
            self.rows.addWidget(self._row(o, hide))

    def _row(self, row: Any, hide: bool) -> QWidget:
        o = row.owed
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 2, 0, 2)
        paid = o.paid_at is not None
        lay.addWidget(
            label(
                f"<b>{o.who}</b> · {fmt.money(o.amount, hidden=hide, cents=True)}"
                + ("  ✓ paid back" if paid else "")
                + (f"<br><span style='color:gray'>{o.note}</span>" if o.note else ""),
                wrap=True,
            ),
            1,
        )
        if not paid and row.suggested is not None:
            t = row.suggested
            lay.addWidget(button(f"Is {_day(t.posted)} them?", self._payer(o.id, t)))
        if not paid:
            lay.addWidget(button("Paid back", self._payer(o.id, None)))
        lay.addWidget(button("Remove", self._remover(o.id)))
        return w

    def _payer(self, owed_id: str, txn: Transaction | None) -> Any:
        return lambda: self._paid(owed_id, txn)

    def _remover(self, owed_id: str) -> Any:
        return lambda: self._remove(owed_id)

    def _add(self) -> None:
        who, what = self.who.text().strip(), self.what.text().strip()
        if not who:
            self._say("Type who owes you.")
            return
        try:
            amount = Decimal(self.amount.text().replace("$", "").replace(",", "").strip())
        except InvalidOperation:
            self._say("Type an amount, like 42.50.")
            return
        if amount <= 0:
            self._say("Type an amount above zero.")
            return
        self.error.hide()
        for field in (self.who, self.what, self.amount):
            field.clear()
        self.window_ref.write(lambda db: owed_repo.add(db, who, amount, what), f"Added {who}.")

    def _say(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _paid(self, owed_id: str, txn: Transaction | None) -> None:
        def work(db: Database) -> None:
            owed_repo.mark_paid(db, owed_id, txn.id if txn else None)
            if txn is not None:  # and mark it "Paying me back" in Real spending
                answer_money_in(db, txn, TxnKind.FRIEND_REPAYMENT)

        self.window_ref.write(work, "Crossed off.")

    def _remove(self, owed_id: str) -> None:
        self.window_ref.write(lambda db: owed_repo.remove(db, owed_id), "Removed.")


class PaidBackCard(Card):
    def __init__(self) -> None:
        super().__init__("Paid back by friends")
        self.bars = MonthBars(170)
        self.body.addWidget(self.bars)
        self.note = label("", muted=True, wrap=True)
        self.body.addWidget(self.note)
        self.body.addStretch()

    def show_view(self, snapshot: AppSnapshot, hide: bool) -> None:
        v = snapshot.recurring_owed
        if v is None:
            return
        months = v.paid_back
        self.bars.set_values(
            [amount for _m, amount in months],
            [calendar.month_abbr[m.month][:1] for m, _a in months],
            hide,
            [f"{calendar.month_name[m.month]} {m.year}" for m, _a in months],
        )
        total = sum((a for _m, a in months), Decimal(0))
        if not months or not total:
            self.note.setText(
                "Money friends send back for things you paid for shows here by month."
            )
            return
        self.note.setText(
            f"{fmt.money(total, hidden=hide)} in the last {len(months)} months. Paybacks lower "
            "your spending in every tab."
        )


class RecurringOwed(QWidget):
    """This month → Recurring and owed."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.audit = AuditCard()
        lay.addWidget(self.audit)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.iou = IouCard(window)
        self.paid_back = PaidBackCard()
        row.addWidget(self.iou, 1)
        row.addWidget(self.paid_back, 1)
        lay.addLayout(row)
        self.real = RealSpendingCard(window)
        lay.addWidget(self.real)

    def show_view(self, snapshot: AppSnapshot, hide: bool) -> None:
        self.audit.show_view(snapshot, hide)
        self.iou.show_view(snapshot, hide)
        self.paid_back.show_view(snapshot, hide)
        self.real.show_view(snapshot, hide)
