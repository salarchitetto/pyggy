"""This month tab (canvas "This month").

Budget: spending so far, where the month is heading and the lowest checking balance ahead;
the cash-flow calendar for the next 30 days; how the pace is worked out; spending through
the month and by category. Recurring and owed: see ``month_recurring``.
"""

from __future__ import annotations

import calendar
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QHBoxLayout,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui.charts import Meter, Series, TimeChart
from pyggy.ui.charts_month import CashFlowSteps, FlowDot, Row, RowList
from pyggy.ui.month_recurring import RecurringOwed
from pyggy.ui.pages.common import METER_ROLE, PILL_ROLE, MeterDelegate, PillDelegate, make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, FitStack, SegmentedSwitch, Summary, Tile, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot
from pyggy.viewmodels.this_month import ThisMonthView, this_month_summary

if TYPE_CHECKING:
    from datetime import date

    from pyggy.ui.main_window import MainWindow


def _day(d: date) -> str:
    return f"{calendar.month_abbr[d.month]} {d.day}"


class ThisMonthPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        outer = scroll_body(self)
        self.summary = Summary()
        outer.addWidget(self.summary)
        self.views = FitStack()
        budget_page = QWidget()
        lay = QVBoxLayout(budget_page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.views.addWidget(budget_page)
        self.recurring = RecurringOwed(window)
        self.views.addWidget(self.recurring)
        outer.addWidget(self.views)
        outer.addStretch()
        self.switch = SegmentedSwitch(["Budget", "Recurring and owed"])
        self.switch.changed.connect(self._switch)
        self._last: tuple[AppSnapshot, UiState] | None = None

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_spent = Tile("hero", "Spending so far", lead=True)
        self.t_pace = Tile("butter", "On pace to finish at")
        self.pace_meter = Meter()
        self.pace_meter.setFixedHeight(16)
        self.t_pace.extra.addWidget(self.pace_meter)
        self.t_low = Tile("sky", "Lowest checking balance ahead")
        for t in (self.t_spent, self.t_pace, self.t_low):
            t.when.hide()  # the header says when Pyggy last synced; the titles need the room
            t.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            tiles.addWidget(t, 1)
        lay.addLayout(tiles)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.flow = Card("Cash-flow calendar · next 30 days")
        self.flow_account = tag("", "quiet")
        self.flow.add_header_widget(self.flow_account)
        self.steps = CashFlowSteps(200)
        self.flow.body.addWidget(self.steps)
        self.flow_rows = RowList(42)
        self.flow.body.addWidget(self.flow_rows)
        self.flow_note = label("", muted=True, wrap=True)
        self.flow.body.addWidget(self.flow_note)
        self.how = Card("How the pace is worked out")
        self.how_rows = RowList(42)
        self.how.body.addWidget(self.how_rows)
        self.how_note = label("", muted=True, wrap=True)
        self.how.body.addWidget(self.how_note)
        self.how.body.addStretch()
        row.addWidget(self.flow, 2)
        row.addWidget(self.how, 1)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.chart_card = Card("Spending through the month")
        self.chart_time = tag("", "quiet")
        self.chart_card.add_header_widget(self.chart_time)
        self.chart = TimeChart(200)
        self.chart_card.body.addWidget(self.chart)
        self.chart_card.body.addWidget(
            label("Spent · on pace, est. · even budget pace", muted=True)
        )
        self.chart_card.body.addStretch()
        self.cat_card = Card("By category")
        self.cats = make_table(["Category", "Used", "Spent", "Budget", "Left"])
        self.cats.setItemDelegateForColumn(1, MeterDelegate(self.cats))
        self.cats.setItemDelegateForColumn(4, PillDelegate(self.cats))
        self.cats.cellClicked.connect(self._show_category)
        self.cats.setToolTip("Click a category to see its purchases")
        self.cat_card.body.addWidget(self.cats)
        self.cat_card.body.addWidget(label("After money paid back to you.", muted=True, wrap=True))
        self.cat_card.body.addStretch()
        row2.addWidget(self.chart_card, 1)
        row2.addWidget(self.cat_card, 1)
        lay.addLayout(row2)

    def header_widget(self) -> Any:
        return self.switch

    def _show_category(self, row: int, _col: int) -> None:
        item = self.cats.item(row, 0)
        if item is None:
            return
        self.window_ref.go_to("where-it-went")
        page = self.window_ref.page_for("where-it-went")
        show = getattr(page, "show_category", None)
        if show is not None:
            show(item.text())

    def _switch(self, index: int) -> None:
        self.views.setCurrentIndex(index)
        if self._last is not None:
            self.show_snapshot(*self._last)

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self._last = (snapshot, ui)
        if self.views.currentIndex() == 1:
            self.recurring.show_view(snapshot, ui.hide_amounts)
            v = snapshot.recurring_owed
            if v is not None:
                active = [r for r in v.recurring if r.status != "stopped"]
                owing = [o for o in v.owed if o.owed.paid_at is None]
                self.summary.setText(
                    f"{len(active)} charge{'' if len(active) == 1 else 's'} repeat, about "
                    f"{fmt.money(v.each_month, hidden=ui.hide_amounts)} a month. "
                    + (
                        f"{len(owing)} {'person owes' if len(owing) == 1 else 'people owe'} you."
                        if owing
                        else "Nobody owes you anything."
                    )
                )
            return
        view = snapshot.this_month
        if view is None:
            return
        hide = ui.hide_amounts
        when = fmt.when_short(
            view.finances.net_worth.provenance.as_of, snapshot.generated_at, comma=True
        )
        self.summary.setText(this_month_summary(view, hide))
        self._tiles(view, hide, when)
        self._flow(view, hide)
        self._how(view, hide)
        self._chart(view, hide, when)
        self._categories(view, hide)

    # -- tiles ---------------------------------------------------------------------
    def _tiles(self, view: ThisMonthView, hide: bool, when: str) -> None:
        f = view.finances
        month = calendar.month_name[view.today.month]
        self.t_spent.title.setText(f"{month} spending so far")
        self.t_pace.title.setText(f"On pace to finish {month} at")
        through = f"Through {_day(view.today)}"
        left = f.budget - f.spent
        if f.budget_ready:
            budget = fmt.money(f.budget, hidden=hide)
            detail = (
                f"{through} · {fmt.money(left, hidden=hide)} left of {budget}"
                if left >= 0
                else f"{through} · {fmt.money(-left, hidden=hide)} over {budget}"
            )
        else:
            detail = f"{through} · your budget appears after a full month"
        self.t_spent.set(fmt.money(f.spent, hidden=hide), detail, when, hidden=hide)

        over = view.over_by
        if f.budget_ready:
            pace_detail = f"{fmt.money(abs(over), hidden=hide)} {'over' if over > 0 else 'under'} "
            pace_detail += "budget"
            share = float(view.projected / f.budget) if f.budget else 0.0
            self.pace_meter.set_values(share, -1, over > 0, hide)
            self.pace_meter.show()
        else:
            pace_detail = "Spent so far, bills to come and your daily rate"
            self.pace_meter.hide()
        self.t_pace.set(
            fmt.money(view.projected, hidden=hide), pace_detail, when, estimate=True, hidden=hide
        )

        day, low = view.lowest
        if not view.events:
            low_detail = "Today · no bills or pay expected in 30 days"
        elif day == view.today:
            low_detail = "Today · nothing expected takes it lower"
        else:
            low_detail = f"Around {_day(day)} · before everyday spending"
        self.t_low.set(fmt.money(low, hidden=hide), low_detail, when, estimate=True, hidden=hide)

    # -- cash flow -----------------------------------------------------------------
    def _flow(self, view: ThisMonthView, hide: bool) -> None:
        names = view.checking_names
        self.flow_account.setText(names[0] if len(names) == 1 else "All checking")
        self.flow_account.setVisible(bool(names))
        low_day, low = view.lowest
        dots = [
            FlowDot((e.day - view.today).days, e.amount, e.item)
            for e in view.events
            if 0 <= (e.day - view.today).days < len(view.balances)
        ]
        self.steps.set_data(view.today, view.balances, dots, hide)
        rows = [
            Row(
                e.item,
                fmt.signed_thousands(e.amount, hidden=hide)
                if e.amount < 0
                else "+" + fmt.thousands_cents(e.amount, hidden=hide),
                _day(e.day)
                + (" · lowest point" if e.day == low_day and e.balance_after == low else ""),
                "in" if e.amount > 0 else "",
            )
            for e in view.events
        ]
        if not rows:
            rows = [Row("No bills, paychecks or transfers expected", "", "in the next 30 days")]
        self.flow_rows.set_rows(rows)
        paychecks = any(e.how == "income" for e in view.events)
        cards = any(e.how == "you pay" for e in view.events)
        parts = [f"Starts from checking today, {fmt.money(view.checking_balance, hidden=hide)}."]
        if paychecks:
            parts.append("Paycheck dates follow how often you’re paid, so they’re estimates.")
        if cards:
            parts.append("A card payment is what’s on the card now; the statement may differ.")
        parts.append("Everyday spending straight from checking isn’t included.")
        self.flow_note.setText(" ".join(parts))

    # -- how the pace is worked out ------------------------------------------------
    def _how(self, view: ThisMonthView, hide: bool) -> None:
        b = view.breakdown
        month = calendar.month_name[view.today.month]
        if b is None:
            self.how_rows.set_rows([])
            return

        def m(v: Decimal) -> str:
            return fmt.money(v, hidden=hide, cents=True)

        last = calendar.monthrange(view.today.year, view.today.month)[1]
        month_end = view.today.replace(day=last)
        rows = [Row("Spent so far", m(b.spent))]
        if b.rent_paid:
            rows.append(Row("Rent (already paid)", m(b.rent_paid)))
        if b.bills_paid:
            rows.append(Row("Bills already paid", m(b.bills_paid)))
        rows += [
            Row(
                "Everyday spending rate",
                f"{m(b.per_day)}/day" if not hide else m(b.per_day),
                f"over {b.days_gone} day{'' if b.days_gone == 1 else 's'}",
            ),
            Row(
                "Bills still to come",
                m(b.bills_to_come),
                f"{b.bills_to_come_count} due by {_day(month_end)}"
                if b.bills_to_come_count
                else "",
            ),
            Row(
                "Everyday spending, rest of month",
                m(b.everyday_rest),
                f"{b.days_left} day{'' if b.days_left == 1 else 's'} left",
            ),
            Row(f"Projected {month} total", m(b.projected), strong=True),
        ]
        self.how_rows.set_rows(rows)
        counted = "Rent and bills are" if b.rent_paid else "Bills are"
        note = (
            f"{counted} counted once; everyday spending is projected from your {month} rate "
            "so far. Spending is after money paid back to you."
        )
        if not view.finances.pace.reliable:
            note += " Early in the month the rate moves a lot, so take it as a rough guide."
        self.how_note.setText(note)

    # -- spending through the month ------------------------------------------------
    def _chart(self, view: ThisMonthView, hide: bool, when: str) -> None:
        f = view.finances
        today = view.today
        days = calendar.monthrange(today.year, today.month)[1]
        month = calendar.month_name[today.month]
        self.chart_card.title.setText(f"Spending through {month}")
        self.chart_time.setText(when)
        spent = [float(x) if i < today.day else None for i, x in enumerate(view.cumulative)]
        even = [float(f.budget) * (i + 1) / days for i in range(days)]
        last = float(view.cumulative[today.day - 1])
        rest = float(view.projected) - float(f.spent)
        remaining = days - today.day
        pace = [None] * (today.day - 1) + [
            last + rest * (i / max(1, remaining)) for i in range(remaining + 1)
        ]
        tips = [
            (
                f"{calendar.month_abbr[today.month]} {i + 1}",
                [
                    ("Spent", fmt.money(Decimal(str(spent[i]))))
                    if spent[i] is not None
                    else ("On pace, est.", fmt.money(Decimal(str(pace[i] or 0)))),
                ]
                + (
                    [("Even budget pace", fmt.money(Decimal(str(even[i]))))]
                    if f.budget_ready
                    else []
                ),
            )
            for i in range(days)
        ]
        series = [Series(pace, "spend", "dotted"), Series(spent, "spend")]
        if f.budget_ready:
            series.insert(0, Series(even, "takeline", "dashed"))
        self.chart.set_data(
            days,
            series,
            now_index=today.day - 1,
            target=(float(f.budget), "Budget") if f.budget_ready else None,
            x_labels={0: "1", days // 2: str(days // 2 + 1), days - 1: str(days)},
            tips=tips,
            hidden=hide,
        )

    def _categories(self, view: ThisMonthView, hide: bool) -> None:
        f = view.finances
        rows = list(f.categories)
        self.cats.setRowCount(len(rows) + 1)
        biggest = max((c.spent for c in rows), default=Decimal(0))
        for r, c in enumerate(rows):
            used = QTableWidgetItem()
            if f.budget_ready and c.budget:  # against the budget: the line marks it
                used.setData(METER_ROLE, (float(c.spent / c.budget), hide))
            elif c.spent > 0 and biggest > 0:  # no budget yet: against the biggest category
                used.setData(METER_ROLE, (float(c.spent / biggest), hide, False))
            self.cats.setItem(r, 0, _item(c.category, False))
            self.cats.setItem(r, 1, used)
            self.cats.setItem(r, 2, _item(fmt.thousands(c.spent, hidden=hide)))
            self.cats.setItem(
                r, 3, _item(fmt.thousands(c.budget, hidden=hide) if f.budget_ready else "–")
            )
            if c.category == "Uncategorized" and not c.budget:
                cell = _item("to sort")
                cell.setToolTip("Sort these in Where it went to put them in a category.")
            elif c.over and f.budget_ready:
                cell = _item(f"over by {fmt.thousands(c.spent - c.budget, hidden=hide)}")
                cell.setData(PILL_ROLE, "warn")
            else:
                cell = _item(fmt.thousands(c.left, hidden=hide) if f.budget_ready else "–")
            self.cats.setItem(r, 4, cell)
        total = [
            _item("Total", False),
            _item(""),
            _item(fmt.thousands(f.spent, hidden=hide)),
            _item(fmt.thousands(f.budget, hidden=hide) if f.budget_ready else "–"),
            _item(fmt.thousands(f.budget - f.spent, hidden=hide) if f.budget_ready else "–"),
        ]
        for col, item in enumerate(total):
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            self.cats.setItem(len(rows), col, item)
        _fit(self.cats, len(rows) + 1, fixed={1: 100})
