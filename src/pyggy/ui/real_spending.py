"""Real spending and Recurring and owed (canvas "WhereItWentReal", "ThisMonthRecurring").

Money people send you for things you paid for isn't income: it lowers what you spent. A
dashed outline is Pyggy's guess; nothing counts until the person chooses. Each answer is
remembered by sender and amount, and Pyggy asks before applying it to earlier ones.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from finance_core.ledger.real_spending import payback_candidates
from finance_core.models import Transaction, TxnKind
from pyggy.services.review import answer_money_in, same_sender_and_amount, undo_answer
from pyggy.storage.db import Database
from pyggy.storage.repos import owed as owed_repo
from pyggy.storage.repos import planning
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.widgets import Card, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.recurring_owed import RecurringOwedView
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

CHOICES = (
    (TxnKind.FRIEND_REPAYMENT, "Paying me back"),
    (TxnKind.PARTNER_RENT_SHARE, "Partner’s share of rent"),
    (TxnKind.OTHER_INFLOW, "Neither"),
)


def _clear(layout: Any) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


class RealSpendingCard(Card):
    def __init__(self, window: MainWindow) -> None:
        super().__init__("Real spending")
        self.window_ref = window
        self.snapshot: AppSnapshot | None = None
        self.add_header_widget(button("Use all suggestions", self._use_all))
        self.add_header_widget(button("Start over", self._start_over))
        self.body.addWidget(
            label(
                "Money people send you for things you paid for isn’t income. It lowers what "
                "you spent.",
                muted=True,
                wrap=True,
            )
        )
        self.before_after = label("", wrap=True)
        self.body.addWidget(self.before_after)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        self.body.addLayout(self.rows)
        self.note = label("", muted=True, wrap=True)
        self.body.addWidget(self.note)
        self.cat_title = label("<b>Before and after, by category</b>")
        self.body.addWidget(self.cat_title)
        self.cats = make_table(["Category", "Before", "Sent to you", "After"])
        self.body.addWidget(self.cats)

    def show_view(self, snapshot: AppSnapshot, hide: bool) -> None:
        self.snapshot = snapshot
        v = snapshot.recurring_owed
        if v is None:
            return
        back = v.before - v.after
        self.before_after.setText(
            f"Before {fmt.money(v.before, hidden=hide)} → After "
            f"{fmt.money(v.after, hidden=hide)}. "
            + (
                f"{fmt.money(back, hidden=hide)} came back to you this month."
                if back
                else "Tell Pyggy what these are to see the difference."
            )
        )
        _clear(self.rows)
        if not v.money_in and not v.checks:
            self.rows.addWidget(
                label("No money in or checks to ask about in the last two months.", muted=True)
            )
        for r in v.money_in:
            self.rows.addWidget(self._money_row(r, v, hide))
        for c in v.checks:
            self.rows.addWidget(self._check_row(c, hide))
        answered = sum(1 for r in v.money_in if r.chosen is not None)
        self.note.setText(
            "Pyggy remembers each answer and uses it next time."
            if answered
            else "A dashed outline is Pyggy’s guess. Nothing counts until you choose."
        )
        cats = [c for c in v.by_category if c[1] or c[3]]
        self.cats.setRowCount(len(cats) + 1)
        for i, (name, b, x, a) in enumerate(cats):
            for col, text in enumerate(
                [
                    name,
                    fmt.thousands(b, hidden=hide),
                    f"−{fmt.thousands(x, hidden=hide)}" if x else "–",
                    fmt.thousands(a, hidden=hide),
                ]
            ):
                self.cats.setItem(i, col, _item(text, col > 0))
        totals = [
            "Total",
            fmt.thousands(v.before, hidden=hide),
            f"−{fmt.thousands(back, hidden=hide)}" if back else "–",
            fmt.thousands(v.after, hidden=hide),
        ]
        for col, text in enumerate(totals):
            self.cats.setItem(len(cats), col, _item(text, col > 0))
        _fit(self.cats, len(cats) + 1)

    def _money_row(self, r: Any, v: RecurringOwedView, hide: bool) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 2, 0, 2)
        t = r.txn
        lay.addWidget(
            label(
                f"<b>{t.posted:%b} {t.posted.day}</b> · {t.merchant or t.description} · "
                f"{fmt.money(t.amount, hidden=hide)}<br><span style='color:gray'>{r.reason}</span>",
                wrap=True,
            ),
            1,
        )
        for kind, text in CHOICES:
            if kind is TxnKind.PARTNER_RENT_SHARE and not v.ask_partner:
                continue
            b = QPushButton(text)
            b.setCheckable(True)
            b.setChecked(r.chosen is kind)
            b.setProperty("guess", r.chosen is None and r.guess is kind)  # dashed outline
            b.clicked.connect(lambda _c=False, k=kind, txn=t: self._choose(txn, k))
            lay.addWidget(b)
        return row

    def _check_row(self, c: Any, hide: bool) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 2, 0, 2)
        t = c.txn
        lay.addWidget(
            label(
                f"<b>{t.posted:%b} {t.posted.day}</b> · {t.description} · "
                f"{fmt.money(t.amount, hidden=hide)}",
                wrap=True,
            ),
            1,
        )
        for is_rent, text in ((True, "Rent"), (False, "Something else")):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setChecked(c.is_rent is is_rent)
            b.clicked.connect(lambda _c=False, rent=is_rent, txn=t: self._check(txn, rent))
            lay.addWidget(b)
        return row

    # -- answers ------------------------------------------------------------------
    def _posted(self) -> list[Transaction]:
        snap = self.snapshot
        return [r.txn for r in snap.transactions if not r.txn.pending] if snap else []

    def _choose(self, txn: Transaction, kind: TxnKind) -> None:
        posted = self._posted()
        earlier = [
            t
            for t in same_sender_and_amount(txn, posted)
            if t.kind_source is None or t.kind_source.value != "user"
        ]
        also: list[Transaction] = []
        if earlier and (
            QMessageBox.question(
                self,
                "Real spending",
                f"{len(earlier)} earlier payment{'s' if len(earlier) != 1 else ''} from the "
                "same sender for the same amount. Count "
                f"{'them' if len(earlier) != 1 else 'it'} the same way?",
            )
            == QMessageBox.StandardButton.Yes
        ):
            also = earlier
        match_id: str | None = None
        if kind is TxnKind.FRIEND_REPAYMENT:
            found = payback_candidates(txn, posted)
            if len(found) > 1 or not found:
                options = [
                    f"{p.posted:%b} {p.posted.day} · {p.merchant or p.description} · "
                    f"${-p.amount:,.2f}"
                    for p in (found or [t for t in posted if t.amount < 0][:40])
                ]
                pool = found or [t for t in posted if t.amount < 0][:40]
                if options:
                    picked, ok = QInputDialog.getItem(
                        self, "Paying me back", "Which purchase is this for?", options, 0, False
                    )
                    if ok:
                        match_id = pool[options.index(picked)].id

        def work(db: Database) -> None:
            answer_money_in(db, txn, kind, also=also)
            if match_id:
                matches = dict(planning.get_setting(db, "payback_matches", {}) or {})
                matches[txn.id] = match_id
                planning.set_setting(db, "payback_matches", matches)

        self.window_ref.write(work, "Saved. Every tab uses the after figure now.")

    def _check(self, txn: Transaction, rent: bool) -> None:
        kind = TxnKind.RENT_BY_CHECK if rent else TxnKind.SPENDING
        self.window_ref.write(
            lambda db: answer_money_in(db, txn, kind, "Rent" if rent else None),
            "Saved as rent." if rent else "Saved. It keeps its own category.",
        )

    def _use_all(self) -> None:
        v = self.snapshot.recurring_owed if self.snapshot else None
        if v is None:
            return
        todo = [r for r in v.money_in if r.chosen is None]

        def work(db: Database) -> None:
            for r in todo:
                answer_money_in(db, r.txn, r.guess)

        self.window_ref.write(work, f"Used {len(todo)} suggestion(s).")

    def _start_over(self) -> None:
        v = self.snapshot.recurring_owed if self.snapshot else None
        if v is None:
            return
        ids = [r.txn.id for r in v.money_in if r.chosen is not None]
        ids += [c.txn.id for c in v.checks if c.is_rent is not None]

        def work(db: Database) -> None:
            for i in ids:
                undo_answer(db, i)

        self.window_ref.write(work, "Cleared. Nothing counts until you choose again.")


class RecurringOwed(QWidget):
    """This month → Recurring and owed."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window_ref = window
        self.snapshot: AppSnapshot | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.rec = Card("Recurring")
        self.rec_note = label("", muted=True, wrap=True)
        self.rec.body.addWidget(self.rec_note)
        self.rec_table = make_table(["Charge", "How often", "Amount", "Last", "Next", "Status"])
        self.rec.body.addWidget(self.rec_table)
        self.rec.body.addWidget(
            label(
                "“Stopped” means a charge didn’t come when expected, and the one after didn’t "
                "either.",
                muted=True,
                wrap=True,
            )
        )
        self.owe = Card("Who owes you")
        self.owe.add_header_widget(button("Add", self._add))
        self.owe_rows = QVBoxLayout()
        self.owe.body.addLayout(self.owe_rows)
        self.owe.body.addWidget(
            label("What people owe you is never added to net worth.", muted=True, wrap=True)
        )
        row.addWidget(self.rec, 3)
        row.addWidget(self.owe, 2)
        lay.addLayout(row)
        self.real = RealSpendingCard(window)
        lay.addWidget(self.real)

    def show_view(self, snapshot: AppSnapshot, hide: bool) -> None:
        self.snapshot = snapshot
        v = snapshot.recurring_owed
        if v is None:
            return
        self.rec_note.setText(
            f"Repeats each month: {fmt.money(v.each_month, hidden=hide)}. Yearly and quarterly "
            "charges are spread across months; stopped ones are left out."
        )
        self.rec_table.setRowCount(len(v.recurring))
        accounts = {a.account.id: a.account for a in snapshot.accounts}
        for i, r in enumerate(v.recurring):
            paid_from = accounts.get(r.account_id)
            cells = [
                (snapshot.mark(paid_from) if paid_from else "") + r.name,
                r.how_often,
                fmt.thousands_cents(r.amount, hidden=hide),
                f"{r.last:%b} {r.last.day}",
                f"{r.next:%b} {r.next.day}" if r.next else "–",
                r.status,
            ]
            for c, text in enumerate(cells):
                self.rec_table.setItem(i, c, _item(text, c == 2, c in (3, 4, 5)))
        _fit(self.rec_table, len(v.recurring))
        _clear(self.owe_rows)
        if not v.owed:
            self.owe_rows.addWidget(label("Nobody owes you anything right now.", muted=True))
        for o in v.owed:
            self.owe_rows.addWidget(self._owe_row(o, hide))
        self.real.show_view(snapshot, hide)

    def _owe_row(self, row: Any, hide: bool) -> QWidget:
        o = row.owed
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 2, 0, 2)
        paid = o.paid_at is not None
        lay.addWidget(
            label(
                f"<b>{o.who}</b> · {fmt.money(o.amount, hidden=hide)}"
                + ("  ✓ paid" if paid else "")
                + (f"<br><span style='color:gray'>{o.note}</span>" if o.note else ""),
                wrap=True,
            ),
            1,
        )
        if not paid and row.suggested is not None:
            t = row.suggested
            lay.addWidget(
                button(
                    f"Is {t.posted:%b} {t.posted.day} them?",
                    self._payer(o.id, t),
                )
            )
        if not paid:
            lay.addWidget(button("Mark paid", self._payer(o.id, None)))
        lay.addWidget(button("Remove", self._remover(o.id)))
        return w

    def _payer(self, owed_id: str, txn: Transaction | None) -> Any:
        return lambda: self._paid(owed_id, txn)

    def _remover(self, owed_id: str) -> Any:
        return lambda: self._remove(owed_id)

    def _add(self) -> None:
        who, ok = QInputDialog.getText(self, "Who owes you", "Who?")
        if not ok or not who.strip():
            return
        what, _ok = QInputDialog.getText(self, "Who owes you", "What for?")
        amount_text, ok = QInputDialog.getText(
            self, "Who owes you", "How much?", QLineEdit.EchoMode.Normal
        )
        if not ok:
            return
        try:
            amount = Decimal(amount_text.replace("$", "").replace(",", "").strip())
        except InvalidOperation:
            QMessageBox.warning(self, "Who owes you", "Type an amount, like 42.50.")
            return
        self.window_ref.write(
            lambda db: owed_repo.add(db, who, amount, what or ""), f"Added {who.strip()}."
        )

    def _paid(self, owed_id: str, txn: Transaction | None) -> None:
        def work(db: Database) -> None:
            owed_repo.mark_paid(db, owed_id, txn.id if txn else None)
            if txn is not None:  # and mark it "Paying me back" in Real spending
                answer_money_in(db, txn, TxnKind.FRIEND_REPAYMENT)

        self.window_ref.write(work, "Crossed off.")

    def _remove(self, owed_id: str) -> None:
        self.window_ref.write(lambda db: owed_repo.remove(db, owed_id), "Removed.")
