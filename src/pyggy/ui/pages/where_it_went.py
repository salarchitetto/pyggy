"""Where it went (canvas "Where it went" 1 and 2). Also home of the review queue."""

from __future__ import annotations

import calendar
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finance_core.dates import Month
from pyggy.services.review import apply_answer
from pyggy.ui.charts import BarStrip
from pyggy.ui.dialogs import AnswerDialog
from pyggy.ui.pages.common import METER_ROLE, MeterDelegate, make_table, selected_key
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import (
    Card,
    SegmentedSwitch,
    Summary,
    Tile,
    ToggleSwitch,
    button,
    label,
)
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot
from pyggy.viewmodels.where_it_went import (
    WhereView,
    build_where,
    last_year_summary,
    where_summary,
)

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class WhereItWentPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.ui = UiState()
        self.selected_cat: str | None = None
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        self.stack = QStackedWidget()
        self.switch = SegmentedSwitch(["This month", "Against last year", "Real spending"])
        self.switch.changed.connect(self._switch)
        self.stack.addWidget(self._month_view())
        self.stack.addWidget(self._year_view())
        from pyggy.ui.real_spending import RealSpendingCard

        self.real = RealSpendingCard(window)
        self.stack.addWidget(self.real)
        lay.addWidget(self.stack)
        lay.addStretch()

    def header_widget(self) -> QWidget | None:
        return self.switch

    def _switch(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self._render()

    def _month_view(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_spent = Tile("hero", "Spent", lead=True)
        self.t_against = Tile("butter", "Against last month")
        self.t_top = Tile("sky", "Top after rent")
        self.t_check = Tile("mist", "Worth checking")
        for t, stretch in (
            (self.t_spent, 13),
            (self.t_against, 10),
            (self.t_top, 10),
            (self.t_check, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.cat_card = Card("By category")
        self.cat_note = label("", muted=True)
        self.cat_card.add_header_widget(self.cat_note)
        self.cats = make_table(["Category", "This month", "Spent", "Usual", "Share"])
        self.cats.setItemDelegateForColumn(1, MeterDelegate(self.cats))
        self.cats.cellClicked.connect(self._pick_category)
        self.cat_card.body.addWidget(self.cats)
        self.trend_title = label("", name="cardTitle")
        self.cat_card.body.addWidget(self.trend_title)
        self.trend = BarStrip(110)
        self.trend.margins = (8, 4, 8, 4)
        self.cat_card.body.addWidget(self.trend)
        self.tx_card = Card("Transactions")
        self.show_all = ToggleSwitch(False, "Show transfers and income")
        self.show_all.toggled.connect(lambda _c: self._render())
        self.tx_card.add_header_widget(label("Show transfers and income", muted=True))
        self.tx_card.add_header_widget(self.show_all)
        self.whose_button = button("Whose is it…", self._whose)
        self.whose_button.setToolTip("Move a purchase from a joint account to one person")
        self.whose_button.setVisible(False)
        self.tx_card.add_header_widget(self.whose_button)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Find a merchant, category or account")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(lambda _t: self._render())
        self.tx_card.body.addWidget(self.search_box)
        self.tx = make_table(["Date ▾", "Merchant", "Category", "Account", "Status", "Amount"])
        self.tx.doubleClicked.connect(lambda _i: self._tag())
        self.tx_card.body.addWidget(self.tx)
        self.tx_card.body.addWidget(
            label(
                "Double-click to set the type or category; tick "
                "“Remember” to apply it to similar ones.",
                muted=True,
                wrap=True,
            )
        )
        row.addWidget(self.cat_card, 1)
        row.addWidget(self.tx_card, 1)
        lay.addLayout(row)
        return page

    def _year_view(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        controls = QHBoxLayout()
        controls.addWidget(label("Compare in", muted=True))
        self.measure = SegmentedSwitch(["Dollars", "Share of pay"])
        self.measure.changed.connect(lambda _i: self._render())
        controls.addWidget(self.measure)
        controls.addWidget(label("Group", muted=True))
        self.group = SegmentedSwitch(["Broad", "Detailed"])
        self.group.changed.connect(lambda _i: self._render())
        controls.addWidget(self.group)
        controls.addWidget(label("Period", muted=True))
        self.period = SegmentedSwitch(["Year so far", "3 months", "This month"])
        self.period.changed.connect(lambda _i: self._render())
        controls.addWidget(self.period)
        controls.addStretch()
        lay.addLayout(controls)
        self.cmp_card = Card("")
        self.cmp = make_table(
            [
                "Spent on",
                "Last year",
                "This year",
                "Up or down",
                "Mostly because",
                "Purchases",
                "Average each",
            ]
        )
        self.cmp_card.body.addWidget(self.cmp)
        self.pay_note = label("", muted=True, wrap=True)
        self.cmp_card.body.addWidget(self.pay_note)
        lay.addWidget(self.cmp_card)
        self.large_card = Card("Large for your pay")
        self.large_note = label("", muted=True, wrap=True)
        self.large_card.body.addWidget(self.large_note)
        self.large = make_table(["Date", "Purchase", "Cost", "Of pay"])
        self.large_card.body.addWidget(self.large)
        lay.addWidget(self.large_card)
        return page

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot, self.ui = snapshot, ui
        self.whose_button.setVisible(snapshot.two_people)
        self._render()

    def _view(self) -> WhereView | None:
        snap = self.snapshot
        if snap is None or snap.finances is None:
            return None
        posted = [r.txn for r in snap.transactions if not r.txn.pending]
        accounts = {r.account.id: r.account for r in snap.accounts}
        return build_where(
            today=snap.finances.today,
            posted=posted,
            accounts=accounts,
            review_count=len(snap.review),
            period=self.period.current(),
            by_merchant=self.group.current() == 1,
            large_share=Decimal(str((snap.assumptions or {}).get("large_share", "0.05"))),
            profile=snap.money,
        )

    def _render(self) -> None:
        v = self._view()
        if v is None or self.snapshot is None:
            return
        hide = self.ui.hide_amounts
        if self.stack.currentIndex() == 2:
            ro = self.snapshot.recurring_owed
            if ro is not None:
                back = ro.before - ro.after
                self.summary.setText(
                    f"Before paybacks you spent {fmt.money(ro.before, hidden=hide)} this month; "
                    f"after, {fmt.money(ro.after, hidden=hide)}."
                    + (f" {fmt.money(back, hidden=hide)} came back to you." if back else "")
                )
            self.real.show_view(self.snapshot, hide)
            return
        if self.stack.currentIndex() == 0:
            self.summary.setText(where_summary(v, hide))
            self._render_month(v, hide)
        else:
            self.summary.setText(last_year_summary(v, hide))
            self._render_year(v, hide)

    def _render_month(self, v: WhereView, hide: bool) -> None:
        snap = self.snapshot
        if snap is None:
            return
        when = fmt.when_short(snap.generated_at, snap.generated_at, comma=True)
        month = calendar.month_name[v.today.month]
        last = calendar.month_abbr[v.months[-2].month]
        self.t_spent.title.setText(f"Spent in {month}")
        self.t_spent.set(
            fmt.money(v.spent, hidden=hide),
            f"{v.purchases} purchases, transfers left out",
            when,
            hidden=hide,
        )
        self.t_against.title.setText(f"Against {last}")
        self.t_against.set(
            fmt.signed_money(v.spent - v.same_days_last_month, hidden=hide),
            f"compared with the first {v.today.day} days",
            when,
            hidden=hide,
        )
        top = v.top_after_rent
        self.t_top.set(
            fmt.money(top.spent, hidden=hide) if top else "–",
            f"{top.name}, {top.share:.0%} of spending" if top else "",
            when,
            hidden=hide,
        )
        self.t_check.set(str(v.worth_checking), "purchases to sort or confirm", when)
        money = self.snapshot.money if self.snapshot else None
        if money is not None and money.full_months < 3:
            self.cat_note.setText(money.basis)
        else:
            self.cat_note.setText(f"Line marks your usual month, {v.usual_label}")
        self.cats.setRowCount(len(v.categories))
        for r, c in enumerate(v.categories):
            meter = QTableWidgetItem()
            meter.setData(METER_ROLE, (float(c.spent / c.usual) if c.usual else 1.0, hide))
            cells = [
                _item(c.name, False),
                meter,
                _item(fmt.thousands(c.spent, hidden=hide)),
                _item(
                    fmt.thousands(c.usual, hidden=hide) if c.usual is not None else "not sure yet"
                ),
                _item(f"{c.share:.0%}"),
            ]
            for col, item in enumerate(cells):
                self.cats.setItem(r, col, item)
        _fit(self.cats, len(v.categories), fixed={1: 120})
        chosen = next((c for c in v.categories if c.name == self.selected_cat), None)
        series = (
            chosen.trend
            if chosen
            else tuple(sum((c.trend[i] for c in v.categories), Decimal(0)) for i in range(12))
        )
        self.trend_title.setText(
            f"{chosen.name if chosen else 'All spending'}, last 12 months (this month outlined)"
        )
        months = [Month.of(v.today).shift(i - 11) for i in range(12)]
        self.trend.set_values(
            [(float(x), i == 11) for i, x in enumerate(series)],
            hide,
            [f"{calendar.month_abbr[m.month]} {m.year}" for m in months],
        )
        self._transactions(hide)

    def _pick_category(self, row: int, _col: int) -> None:
        item = self.cats.item(row, 0)
        name = item.text() if item else None
        self.selected_cat = None if name == self.selected_cat else name
        self._render()

    def _transactions(self, hide: bool) -> None:
        snap = self.snapshot
        if snap is None:
            return
        needle = self.search_box.text().casefold().strip()
        spending = {"Spending", "Refund", "Rent paid by check", "Loan / mortgage payment"}
        rows = []
        for r in snap.transactions:
            if (
                not self.show_all.isChecked()
                and r.kind_label not in spending
                and not r.needs_review
            ):
                continue
            if self.selected_cat and (r.txn.category or "Uncategorized") != self.selected_cat:
                continue
            text = f"{r.txn.merchant} {r.txn.description} {r.txn.category} {r.account_name}"
            if needle and needle not in text.casefold():
                continue
            rows.append(r)
            if len(rows) >= 300:
                break
        rows.sort(key=lambda r: not r.needs_review)  # things to answer come first
        self.rows = {r.txn.id: r for r in rows}
        self.tx.setRowCount(len(rows))
        for i, r in enumerate(rows):
            status = (
                "check"
                if r.needs_review
                else "pending"
                if r.txn.pending
                else "checked"
                if r.source_label == "you"
                else "guessed"
            )
            cells = [
                _item(f"{calendar.month_abbr[r.txn.posted.month]} {r.txn.posted.day}", False),
                _item(r.txn.merchant or r.txn.description.title(), False),
                _item(r.txn.category or r.kind_label, False),
                _item(self._marked(r), False, True),
                _item(status, False, True),
                _item(fmt.money(r.txn.amount, hidden=hide, cents=True)),
            ]
            cells[0].setData(Qt.ItemDataRole.UserRole, r.txn.id)
            if r.needs_review:
                cells[4].setForeground(self.window_ref.palette().brightText())
            for col, item in enumerate(cells):
                self.tx.setItem(i, col, item)
        wide = 150 if snap.two_people else 110  # room for the owner marks
        _fit(self.tx, min(len(rows), 18), stretch=1, fixed={2: 120, 3: wide, 4: 70})
        self.tx.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def _tag(self) -> None:
        key = selected_key(self.tx)
        row = self.rows.get(key or "") if hasattr(self, "rows") else None
        if row is None or row.txn.pending:
            return
        categories = self.snapshot.category_names if self.snapshot else []
        dialog = AnswerDialog(
            row.txn, row.account_name, row.review_reason, row.suggestions, categories, self
        )
        if dialog.exec():
            answer = dialog.answer()
            self.window_ref.write(
                lambda db: apply_answer(db, answer, row.txn),
                "Saved. Rule remembered." if answer.remember else "Saved.",
            )

    def _render_year(self, v: WhereView, hide: bool) -> None:
        share = self.measure.current() == 1
        self.cmp_card.title.setText(f"{v.last_year} against {v.today.year}, same days")

        def show(value: Decimal, pay: Decimal) -> str:
            if share:
                return f"{value / pay:.1%}" if pay else "–"
            return fmt.money(value, hidden=hide)

        rows = list(v.compare)
        self.cmp.setRowCount(len(rows))
        for r, g in enumerate(rows):
            change = g.change
            cells = [
                g.name,
                show(g.last, v.pay_last),
                show(g.this, v.pay_this),
                "new" if change is None else f"{'▲' if change > 0 else '▼'} {abs(change):.0%}",
                g.mostly_because(),
                f"{g.count_last} → {g.count_this}",
                fmt.money(g.this / g.count_this, hidden=hide) if g.count_this else "–",
            ]
            for col, text in enumerate(cells):
                self.cmp.setItem(r, col, _item(text, col not in (0, 4)))
        _fit(self.cmp, len(rows))
        self.pay_note.setText(
            f"Take-home: {fmt.money(v.pay_last, hidden=hide)} in {v.last_year}, "
            f"{fmt.money(v.pay_this, hidden=hide)} in {v.today.year}, against the same days. "
            "Transfers, investing and card payments are never counted as spending."
        )
        self.large_note.setText(
            f"Large means at least 5% of a month’s pay, {
                fmt.money(v.month_pay * Decimal('0.05'), hidden=hide)
            } for you. Repeating bills never count."
        )
        self.large.setRowCount(len(v.large))
        for r, t in enumerate(v.large):
            cost = -t.amount
            cells = [
                f"{calendar.month_abbr[t.posted.month]} {t.posted.day}",
                t.merchant or t.description.title(),
                fmt.money(cost, hidden=hide),
                f"{cost / v.month_pay:.1%}" if v.month_pay else "–",
            ]
            for col, text in enumerate(cells):
                self.large.setItem(r, col, _item(text, col > 1))
        _fit(self.large, len(v.large), stretch=1)

    def _marked(self, row: Any) -> str:
        snap = self.snapshot
        if snap is None:
            return str(row.account_name)
        acct = next((a.account for a in snap.accounts if a.account.id == row.txn.account_id), None)
        whose = snap.moved.get(row.txn.id)
        if acct is not None and whose and acct.owner.value == "joint":
            names = fmt.first_names(snap.profile)
            return f"{fmt.person_mark(whose, names)} moved  {row.account_name}"
        return (snap.mark(acct) if acct else "") + str(row.account_name)

    def _whose(self) -> None:
        """Move a joint purchase to one person, or back to the shared split. Together never
        changes; only who it counts for in each person's view."""
        from pyggy.services import people
        from pyggy.ui.people_dialog import pick_whose

        snap = self.snapshot
        key = selected_key(self.tx)
        row = self.rows.get(key or "") if hasattr(self, "rows") else None
        if snap is None or row is None:
            self.window_ref.notify("Pick a purchase first.")
            return
        acct = next((a.account for a in snap.accounts if a.account.id == row.txn.account_id), None)
        if acct is None or acct.owner.value != "joint":
            self.window_ref.notify("Only purchases from a joint account can be moved.")
            return
        picked = pick_whose(
            self,
            fmt.first_names(snap.profile),
            "Whose purchase is it?",
            f"{row.txn.merchant or row.txn.description.title()} counts for:",
            "Both, split by the joint share",
            snap.moved.get(row.txn.id, 0),
        )
        if picked is None:
            return
        txn_id = row.txn.id
        self.window_ref.write(lambda db: people.move_purchase(db, txn_id, picked or None), "Saved.")
