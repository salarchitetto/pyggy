"""This month tab (canvas "This month")."""

from __future__ import annotations

import calendar
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QHBoxLayout, QTableWidgetItem

from pyggy.ui.charts import Series, TimeChart
from pyggy.ui.pages.common import METER_ROLE, PILL_ROLE, MeterDelegate, PillDelegate, make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot
from pyggy.viewmodels.this_month import this_month_summary

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class ThisMonthPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        outer = scroll_body(self)
        self.summary = Summary()
        outer.addWidget(self.summary)
        from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

        from pyggy.ui.real_spending import RecurringOwed
        from pyggy.ui.widgets import SegmentedSwitch

        self.views = QStackedWidget()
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
        self.t_left = Tile("hero", "Budget left", lead=True)
        self.t_spent = Tile("butter", "Spent so far")
        self.t_pace = Tile("sky", "On pace for")
        self.t_bills = Tile("mist", "Bills due, 30 days")
        for t, stretch in (
            (self.t_left, 13),
            (self.t_spent, 10),
            (self.t_pace, 10),
            (self.t_bills, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.chart_card = Card("Spending through the month")
        self.chart_time = tag("", "quiet")
        self.chart_card.add_header_widget(
            label("Spent · on pace, est. · even budget pace", muted=True)
        )
        self.chart_card.add_header_widget(self.chart_time)
        self.chart = TimeChart(200)
        self.chart_card.body.addWidget(self.chart)
        self.cats = make_table(["Category", "Used", "Spent", "Budget", "Left", "Pace, est."])
        self.cats.setItemDelegateForColumn(1, MeterDelegate(self.cats))
        self.cats.setItemDelegateForColumn(4, PillDelegate(self.cats))
        self.chart_card.body.addWidget(self.cats)
        self.chart_card.body.addWidget(
            label("Line marks the budget. After money paid back to you.", muted=True)
        )
        self.fc = Card("Checking, next 30 days")
        self.fc.add_header_widget(label("Before everyday spending", muted=True))
        self.fc_time = tag("", "quiet")
        self.fc.add_header_widget(self.fc_time)
        self.fc_table = make_table(["Date", "Item", "How", "Amount", "Balance after"])
        self.fc.body.addWidget(self.fc_table)
        row.addWidget(self.chart_card, 3)
        row.addWidget(self.fc, 2)
        lay.addLayout(row)

    def header_widget(self) -> Any:
        return self.switch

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
                self.summary.setText(
                    f"{len([r for r in v.recurring if r.status != 'stopped'])} charges repeat, "
                    f"about {fmt.money(v.each_month, hidden=ui.hide_amounts)} a month. "
                    + (
                        f"{len([o for o in v.owed if o.owed.paid_at is None])} people owe you."
                        if any(o.owed.paid_at is None for o in v.owed)
                        else "Nobody owes you anything."
                    )
                )
            return
        view = snapshot.this_month
        if view is None:
            return
        hide = ui.hide_amounts
        f = view.finances
        when = fmt.when_short(f.net_worth.provenance.as_of, snapshot.generated_at, comma=True)
        self.summary.setText(this_month_summary(view, hide))
        left = f.budget - f.spent
        per_day = view.per_day
        if f.budget_ready:
            self.t_left.set(
                fmt.money(left, hidden=hide),
                f"for the next {view.days_left} days, about {fmt.money(per_day, hidden=hide)} a day"
                if per_day is not None
                else "for the rest of the month",
                when,
                hidden=hide,
            )
        else:
            self.t_left.set(
                "–",
                "Your budget appears once Pyggy has a full month of your spending",
                when,
            )
        self.t_spent.set(
            fmt.money(f.spent, hidden=hide),
            f"of {fmt.money(f.budget, hidden=hide)} budget, after paybacks"
            if f.budget_ready
            else "after money paid back to you",
            when,
            hidden=hide,
        )
        self.t_pace.set(
            fmt.money(f.pace.projected, hidden=hide),
            f"{fmt.money(abs(f.pace.difference), hidden=hide)} "
            f"{'under' if f.pace.difference >= 0 else 'over'} budget"
            if f.budget_ready
            else "by the end of the month, at this pace",
            when,
            estimate=True,
            hidden=hide,
        )
        bills = f.bills_due
        to_pay = sum(1 for b in bills if "card" in b.name.lower())
        n_bills = f"{len(bills)} bill{'' if len(bills) == 1 else 's'}"
        if not bills and not f.bills:
            self.t_bills.set(
                "–",
                "Repeating bills show once Pyggy has seen each one paid a few times",
                when,
            )
        else:
            self.t_bills.set(
                fmt.money(sum((b.amount for b in bills), Decimal(0)), hidden=hide),
                f"{n_bills}, {to_pay} need{'s' if to_pay == 1 else ''} you to pay it"
                if to_pay
                else (f"{n_bills}, all on autopay" if len(bills) != 1 else "1 bill, on autopay"),
                when,
                estimate=True,
                hidden=hide,
            )
        self._chart(view, hide, when)
        self._categories(view, hide)
        self._forecast(view, hide, when)

    def _chart(self, view: object, hide: bool, when: str) -> None:
        v = view  # ThisMonthView
        f = v.finances  # type: ignore[attr-defined]
        today = v.today  # type: ignore[attr-defined]
        days = calendar.monthrange(today.year, today.month)[1]
        month = calendar.month_name[today.month]
        self.chart_card.title.setText(f"Spending through {month}")
        self.chart_time.setText(when)
        spent = [float(x) if i < today.day else None for i, x in enumerate(v.cumulative)]  # type: ignore[attr-defined]
        even = [float(f.budget) * (i + 1) / days for i in range(days)]
        last = float(v.cumulative[today.day - 1])  # type: ignore[attr-defined]
        rest = float(f.pace.projected) - last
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
                    ("Even budget pace", fmt.money(Decimal(str(even[i])))),
                ],
            )
            for i in range(days)
        ]
        self.chart.set_data(
            days,
            [
                Series(even, "takeline", "dashed"),
                Series(pace, "spend", "dotted"),
                Series(spent, "spend"),
            ],
            now_index=today.day - 1,
            target=(float(f.budget), "Budget"),
            x_labels={0: "1", days // 2: str(days // 2 + 1), days - 1: str(days)},
            tips=tips,
            hidden=hide,
        )

    def _categories(self, view: object, hide: bool) -> None:
        f = view.finances  # type: ignore[attr-defined]
        rows = list(f.categories)
        self.cats.setRowCount(len(rows) + 1)
        for r, c in enumerate(rows):
            pace = view.category_pace.get(c.category, c.spent)  # type: ignore[attr-defined]
            used = QTableWidgetItem()
            used.setData(METER_ROLE, (float(c.spent / c.budget) if c.budget else 0.0, hide))
            self.cats.setItem(r, 0, _item(c.category, False))
            self.cats.setItem(r, 1, used)
            self.cats.setItem(r, 2, _item(fmt.thousands(c.spent, hidden=hide)))
            self.cats.setItem(r, 3, _item(fmt.thousands(c.budget, hidden=hide)))
            if c.category == "Uncategorized" and not c.budget:
                cell = _item("to sort")
                cell.setToolTip("Sort these in Where it went to put them in a category.")
            elif c.over:
                cell = _item(f"over by {fmt.thousands(c.spent - c.budget, hidden=hide)}")
                cell.setData(PILL_ROLE, "warn")
            else:
                cell = _item(fmt.thousands(c.left, hidden=hide))
            self.cats.setItem(r, 4, cell)
            self.cats.setItem(r, 5, _item(fmt.thousands(pace, hidden=hide)))
        total = [
            _item("Total", False),
            _item(""),
            _item(fmt.thousands(f.spent, hidden=hide)),
            _item(fmt.thousands(f.budget, hidden=hide)),
            _item(fmt.thousands(f.budget - f.spent, hidden=hide)),
            _item(fmt.thousands(f.pace.projected, hidden=hide)),
        ]
        for col, item in enumerate(total):
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            self.cats.setItem(len(rows), col, item)
        _fit(self.cats, len(rows) + 1, fixed={1: 120})

    def _forecast(self, view: object, hide: bool, when: str) -> None:
        events = list(view.events)  # type: ignore[attr-defined]
        self.fc_time.setText(when)
        self.fc_table.setRowCount(len(events))
        for r, e in enumerate(events):
            cells = [
                _item(f"{calendar.month_abbr[e.day.month]} {e.day.day}", False),
                _item(e.item, False),
                _item(e.how, False, True),
                _item(fmt.signed_thousands(e.amount, hidden=hide)),
                _item(
                    ("lowest  " if e.lowest else "")
                    + fmt.thousands_cents(e.balance_after, hidden=hide)
                ),
            ]
            if e.lowest:
                cells[4].setForeground(self.window_ref.palette().brightText())
            for c, item in enumerate(cells):
                self.fc_table.setItem(r, c, item)
        _fit(self.fc_table, len(events), stretch=1)
