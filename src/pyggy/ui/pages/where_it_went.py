"""Where it went. Also home of the review queue.

Views: This year (where the money went, fun facts, a card per category), Against last year
(paired bars per category and three totals), Real spending, and This month (by category and
every transaction, with search and the review flow)."""

from __future__ import annotations

import calendar
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QScrollArea,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finance_core.dates import Month
from pyggy.services.review import apply_answer
from pyggy.ui.charts import BarStrip
from pyggy.ui.charts_spending import (
    CategoryCard,
    FactBox,
    MerchantRow,
    PairedBars,
    PairRow,
    Segment,
    StackedBar,
)
from pyggy.ui.dialogs import AnswerDialog
from pyggy.ui.pages.common import METER_ROLE, MeterDelegate, make_table, selected_key
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import (
    Card,
    FitStack,
    SegmentedSwitch,
    Summary,
    Tile,
    ToggleSwitch,
    button,
    label,
    tag,
)
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot, review_key
from pyggy.viewmodels.spending_year import (
    YearView,
    basis_note,
    build_year,
    compare_summary,
    short_money,
    signed_share,
    spending_months,
    year_summary,
)
from pyggy.viewmodels.where_it_went import WhereView, build_where, where_summary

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
        self.stack = FitStack()
        self.switch = SegmentedSwitch(
            ["This year", "Against last year", "Real spending", "This month"]
        )
        self.switch.changed.connect(self._switch)
        self.cards: dict[str, CategoryCard] = {}
        self._cards_key: object = None
        self.stack.addWidget(self._this_year_view())
        self.stack.addWidget(self._year_view())
        from pyggy.ui.real_spending import RealSpendingCard

        self.real = RealSpendingCard(window)
        self.stack.addWidget(self.real)
        self.stack.addWidget(self._month_view())
        lay.addWidget(self.stack)
        lay.addStretch()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        """This month's two cards sit side by side when there's room, else one above the
        other, so the transaction list keeps all its columns."""
        super().resizeEvent(event)
        wide = self.width() >= 1100
        self.month_row.setDirection(
            QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        )

    def header_widget(self) -> QWidget | None:
        return self.switch

    def _switch(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self._render()

    def _this_year_view(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.mix_card = Card("Where your money went")
        self.mix_total = tag("")
        self.mix_card.header.insertWidget(1, self.mix_total)
        # The year so far, or any month this year or last, in the same layout.
        self.period: Month | None = None
        self.period_box = QComboBox()
        self.period_box.setToolTip("Show the year so far, or one month")
        self.period_box.currentIndexChanged.connect(self._pick_period)
        self.mix_card.add_header_widget(label("Showing", muted=True))
        self.mix_card.add_header_widget(self.period_box)
        self.mix_card.header.setStretch(0, 0)
        self.mix_card.header.addStretch(1)
        self.mix_bar = StackedBar()
        self.mix_bar.picked.connect(self._jump_to)
        self.mix_card.body.addWidget(self.mix_bar)
        self.mix_note = label("", "label", wrap=True)
        self.mix_card.body.addWidget(self.mix_note)
        lay.addWidget(self.mix_card)
        self.facts_card = Card("Fun facts from your spending")
        grid = QGridLayout()
        grid.setSpacing(8)
        self.fact_boxes = [FactBox() for _ in range(6)]
        for i, box in enumerate(self.fact_boxes):
            grid.addWidget(box, i // 3, i % 3)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        self.facts_card.body.addLayout(grid)
        lay.addWidget(self.facts_card)
        self.cards_host = QWidget()
        self.cards_grid = QGridLayout(self.cards_host)
        self.cards_grid.setContentsMargins(0, 0, 0, 0)
        self.cards_grid.setSpacing(8)
        self.cards_grid.setColumnStretch(0, 1)
        self.cards_grid.setColumnStretch(1, 1)
        lay.addWidget(self.cards_host)
        return page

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
        row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.month_row = row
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
        self.trend = BarStrip(150)
        self.trend.margins = (52, 8, 8, 4)
        self.trend.axis = True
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
        self.cat_filter = button("", self._clear_category)
        self.cat_filter.setToolTip("Show every category again")
        self.cat_filter.setVisible(False)
        self.tx_card.add_header_widget(self.cat_filter)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Find a merchant, category or account")
        self.search_box.setClearButtonEnabled(True)
        # Search after a short pause, and redraw only the list: the tab's charts and cards
        # don't change while typing
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(lambda: self._transactions(self.ui.hide_amounts))
        self.search_box.textChanged.connect(lambda _t: self._search_timer.start())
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
        self.cmp_card = Card("Against last year")
        self.cmp_period = tag("")
        self.cmp_card.header.insertWidget(1, self.cmp_period)
        self.cmp_card.header.setStretch(0, 0)
        self.cmp_card.header.addStretch(1)
        self.pairs = PairedBars()
        self.cmp_card.body.addWidget(self.pairs)
        boxes = QHBoxLayout()
        boxes.setSpacing(8)
        self.box_before, self.box_after, self.box_everyday = FactBox(), FactBox(), FactBox()
        for box in (self.box_before, self.box_after, self.box_everyday):
            boxes.addWidget(box, 1)
        self.cmp_card.body.addLayout(boxes)
        self.pay_note = label("", "label", wrap=True)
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
        if snapshot is not getattr(self, "snapshot", None) or ui.hide_amounts != getattr(
            getattr(self, "ui", None), "hide_amounts", None
        ):
            self._cache: dict[str, Any] = {}  # views and search text, worked out once a sync
        self.snapshot, self.ui = snapshot, ui
        self.whose_button.setVisible(snapshot.two_people)
        self._render()

    def _cached(self, key: str, make: Any) -> Any:
        cache = getattr(self, "_cache", None)
        if cache is None:
            cache = self._cache = {}
        if key not in cache:
            cache[key] = make()
        return cache[key]

    def _view(self) -> WhereView | None:
        return self._cached("where", self._build_view)  # type: ignore[no-any-return]

    def _build_view(self) -> WhereView | None:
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
            large_share=Decimal(str((snap.assumptions or {}).get("large_share", "0.05"))),
            profile=snap.money,
            month_pay=snap.planner.month_take_home if snap.planner else None,
        )

    def _year(self) -> YearView | None:
        return self._cached("year", self._build_year)  # type: ignore[no-any-return]

    def _build_year(self) -> YearView | None:
        snap = self.snapshot
        if snap is None or snap.finances is None:
            return None
        return build_year(
            today=snap.finances.today,
            posted=[r.txn for r in snap.transactions],
            accounts={r.account.id: r.account for r in snap.accounts},
            hidden=self.ui.hide_amounts,
        )

    def _shown(self) -> YearView | None:
        """The year so far, or the month picked beside it."""
        month = self.period
        if month is None:
            return self._year()
        snap = self.snapshot
        if snap is None or snap.finances is None:
            return None
        today = snap.finances.today
        return self._cached(  # type: ignore[no-any-return]
            f"month:{month}",
            lambda: build_year(
                today=today,
                posted=[r.txn for r in snap.transactions],
                accounts={r.account.id: r.account for r in snap.accounts},
                hidden=self.ui.hide_amounts,
                month=month,
            ),
        )

    def _fill_periods(self) -> None:
        snap = self.snapshot
        if snap is None or snap.finances is None:
            return
        today = snap.finances.today
        months = self._cached(
            "months",
            lambda: spending_months(
                [r.txn for r in snap.transactions],
                {r.account.id: r.account for r in snap.accounts},
                today,
            ),
        )
        choices: list[tuple[str, Month | None]] = [(f"{today.year} so far", None)]
        for m in months:
            name = calendar.month_name[m.month]
            if m == Month.of(today):
                name += " so far"
            elif m.year != today.year:
                name += f" {m.year}"
            choices.append((name, m))
        if [self.period_box.itemData(i) for i in range(self.period_box.count())] == [
            c[1] for c in choices
        ]:
            return
        self.period_box.blockSignals(True)
        self.period_box.clear()
        for text, value in choices:
            self.period_box.addItem(text, value)
        keep = next((i for i, (_t, v) in enumerate(choices) if v == self.period), 0)
        self.period = choices[keep][1]
        self.period_box.setCurrentIndex(keep)
        self.period_box.blockSignals(False)

    def _pick_period(self, index: int) -> None:
        value = self.period_box.itemData(index)
        self.period = value if isinstance(value, Month) else None
        self._render()

    def _render(self) -> None:
        v = self._view()
        if v is None or self.snapshot is None:
            return
        hide = self.ui.hide_amounts
        index = self.stack.currentIndex()
        if index == 2:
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
        if index == 3:
            self.summary.setText(where_summary(v, hide))
            self._render_month(v, hide)
            return
        y = self._year()
        if y is None:
            return
        if index == 0:
            self._fill_periods()
            shown = self._shown() or y
            self.summary.setText(year_summary(shown, hide))
            self._render_this_year(shown, hide)
        else:
            self.summary.setText(compare_summary(y, hide))
            self._render_compare(y, hide)
            self._render_large(v, hide)

    def _render_this_year(self, y: YearView, hide: bool) -> None:
        self.mix_card.title.setText(f"Where your money went, {y.name}")
        self.mix_total.setText(fmt.money(y.total, hidden=hide, cents=True))
        self.mix_bar.set_segments(
            [Segment(g.name, g.total, i) for i, g in enumerate(y.groups)], hide
        )
        self.mix_note.setText(basis_note(y, hide))
        facts = list(y.facts)
        for i, box in enumerate(self.fact_boxes):
            box.setVisible(i < len(facts))
            if i < len(facts):
                box.set(facts[i].title, facts[i].figure, facts[i].detail)
        self.facts_card.setVisible(bool(facts))
        key = (y.groups, y.month, hide)
        if key == self._cards_key:
            return
        self._cards_key = key
        for card in self.cards.values():
            self.cards_grid.removeWidget(card)
            card.hide()  # gone at once, not when Qt gets round to deleting it
            card.setParent(None)
            card.deleteLater()
        self.cards = {}
        today = self.snapshot.finances.today if self.snapshot and self.snapshot.finances else y.end
        # Months to show: to this one in the current year, all twelve in a past year.
        current = today.month - 1 if y.year == today.year else 11
        focus = y.month.month - 1 if y.month else None
        for i, g in enumerate(y.groups):
            card = CategoryCard(g.name, i)
            card.picked.connect(self._show_merchant)
            rows = [MerchantRow(m.name, m.count, m.spent) for m in g.merchants]
            if g.rest:
                rows.append(MerchantRow("Everything else", g.rest_count, g.rest, rest=True))
            pace = (
                f" · ≈{fmt.money(g.per_month, hidden=hide)}/month"
                if g.per_month is not None
                else ""
            )
            card.set_data(
                fmt.money(g.total, hidden=hide),
                f"{g.share:.1%} of spending · {g.purchases} purchase"
                f"{'s' if g.purchases != 1 else ''}{pace}",
                g.months,
                current,
                y.year,
                g.insight,
                rows,
                hide,
                focus,
            )
            self.cards[g.name] = card
            self.cards_grid.addWidget(card, i // 2, i % 2)

    def _jump_to(self, name: str) -> None:
        card = self.cards.get(name)
        scroll = self.findChild(QScrollArea, "pageScroll")
        body = scroll.widget() if scroll is not None else None
        if card is None or scroll is None or body is None:
            return
        y = card.mapTo(body, QPoint(0, 0)).y()
        scroll.verticalScrollBar().setValue(max(0, y - 8))

    def _show_merchant(self, merchant: str) -> None:
        """Open This month's transaction list, searching for that place."""
        self.selected_cat = None
        self.search_box.setText(merchant)
        self.switch.set_current(3)
        self._switch(3)

    def _render_compare(self, y: YearView, hide: bool) -> None:
        c = y.compare
        has = c is not None and bool(c.lines)
        self.pairs.setVisible(has)
        for box in (self.box_before, self.box_after, self.box_everyday):
            box.setVisible(has)
        if c is None or not has:
            self.cmp_card.title.setText(f"{y.year} against {y.year - 1}")
            self.cmp_period.setVisible(False)
            self.pay_note.setText(y.compare_note or "Nothing to compare yet.")
            return
        self.cmp_card.title.setText(f"{c.year} vs {c.last_year} by category")
        self.cmp_period.setVisible(True)
        self.cmp_period.setText(f"{c.period}, before repayments")
        rows = []
        for line in c.lines:
            share = line.change_share
            rows.append(
                PairRow(
                    line.name,
                    line.last,
                    line.this,
                    short_money(line.change, hide, signed=True),
                    "new" if share is None else signed_share(share),
                    line.change > 0,
                )
            )
        self.pairs.set_rows(rows, (str(c.last_year), str(c.year)), hide)

        def pair(a: Decimal, b: Decimal) -> str:
            if hide:
                return fmt.HIDDEN
            change = f" ({signed_share(b / a - 1)})" if a > 0 else ""
            return f"{fmt.money(a)} → {fmt.money(b)}{change}"

        def delta(a: Decimal, b: Decimal) -> tuple[str, str]:
            d = b - a
            if a > 0 and abs(d / a) < Decimal("0.03"):
                return "≈ flat", ""
            return short_money(d, hide, signed=True), "warn" if d > 0 else ""

        fig, role = delta(c.before_last, c.before_this)
        self.box_before.set(
            "Total, before repayments", fig, pair(c.before_last, c.before_this), role
        )
        fig, role = delta(c.after_last, c.after_this)
        back = (
            f"; paid back {fmt.money(c.paid_back_last, hidden=hide)} → "
            f"{fmt.money(c.paid_back_this, hidden=hide)}"
        )
        self.box_after.set(
            "After friends paid you back", fig, pair(c.after_last, c.after_this) + back, role
        )
        fig, role = delta(c.everyday_last, c.everyday_this)
        self.box_everyday.set(
            "Everyday spending (no travel or one-offs)",
            fig,
            pair(c.everyday_last, c.everyday_this),
            role,
        )
        self.box_everyday.setToolTip(
            "Leaves out travel and one-off purchases: $500 or more at a place you paid only "
            "once in that stretch."
        )
        self.pay_note.setText(
            f"The same days in both years: {c.period}, {c.last_year} and {c.year}. Purchases and "
            "bills after merchant refunds. Transfers, investing and card payments are never "
            "counted as spending."
        )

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
        biggest = max((c.spent for c in v.categories), default=Decimal(0))
        for r, c in enumerate(v.categories):
            meter = QTableWidgetItem()
            if c.usual:  # against the usual month: the line marks it
                meter.setData(METER_ROLE, (float(c.spent / c.usual), hide))
            elif c.spent > 0 and biggest > 0:  # no usual month yet: against the biggest
                meter.setData(METER_ROLE, (float(c.spent / biggest), hide, False))
            cells = [
                _item(c.name, False),
                meter,
                _item(fmt.thousands(c.spent, hidden=hide)),
                _item(
                    fmt.thousands(c.usual, hidden=hide) if c.usual is not None else "not sure yet"
                ),
                _item(f"{c.share:.0%}" if c.spent > 0 else "–"),
            ]
            for col, item in enumerate(cells):
                self.cats.setItem(r, col, item)
            if c.name == self.selected_cat:
                self.cats.selectRow(r)
        if self.selected_cat is None:
            self.cats.clearSelection()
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

    def _clear_category(self) -> None:
        self.selected_cat = None
        self._render()

    def show_category(self, name: str) -> None:
        """From another tab: this month's purchases in one category."""
        self.selected_cat = name
        self.search_box.clear()
        self.switch.set_current(3)
        self.stack.setCurrentIndex(3)
        self._render()

    def show_review(self) -> None:
        """From Today: everything waiting for an answer, at the top of the list."""
        self.selected_cat = None
        self.search_box.clear()
        self.switch.set_current(3)
        self.stack.setCurrentIndex(3)
        self._render()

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
        texts: dict[str, str] = self._cached(
            "search",
            lambda: {
                r.txn.id: f"{r.txn.merchant} {r.txn.description} {r.txn.category} "
                f"{r.account_name}".casefold()
                for r in snap.transactions
            },
        )
        rows = []
        # Things to answer first, so none fall past the 300-row cut.
        ordered = sorted(snap.transactions, key=lambda r: not r.needs_review)
        for r in ordered:
            if (
                not self.show_all.isChecked()
                and r.kind_label not in spending
                and not r.needs_review
            ):
                continue
            if self.selected_cat and (r.txn.category or "Uncategorized") != self.selected_cat:
                continue
            if needle and needle not in texts.get(r.txn.id, ""):
                continue
            rows.append(r)
            if len(rows) >= 300:
                break
        self.rows = {r.txn.id: r for r in rows}
        self.tx.setUpdatesEnabled(False)  # one repaint for the whole list, not one per cell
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
        self.tx.setUpdatesEnabled(True)

    def _tag(self) -> None:
        key = selected_key(self.tx)
        row = self.rows.get(key or "") if hasattr(self, "rows") else None
        if row is None or row.txn.pending:
            return
        categories = self.snapshot.category_names if self.snapshot else []
        others: list[str] = []
        if row.needs_review and self.snapshot:
            same = review_key(row)
            others = [
                r.txn.id
                for r in self.snapshot.transactions
                if r.needs_review
                and not r.txn.pending
                and r.txn.id != row.txn.id
                and review_key(r) == same
            ]
        dialog = AnswerDialog(
            row.txn,
            row.account_name,
            row.review_reason,
            row.suggestions,
            categories,
            self,
            similar=len(others),
        )
        if dialog.exec():
            answer = dialog.answer()
            self.window_ref.write(
                lambda db: apply_answer(db, answer, row.txn, others),
                (
                    f"Saved, with the {len(others)} others like it."
                    if answer.remember and others
                    else "Saved. Rule remembered."
                    if answer.remember
                    else "Saved."
                ),
            )

    def _render_large(self, v: WhereView, hide: bool) -> None:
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
