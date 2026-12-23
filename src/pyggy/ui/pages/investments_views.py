"""The Investments tab's own views: Holdings with recent buys and a market stress test;
What if (money in vs. growth, RSU grant); Income and history (dividends, the taxable
account, tracking over time). Retirement keeps the shared views in ``investing.py``."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui import theme
from pyggy.ui.charts_investments import (
    AdaptiveRow,
    Layer,
    RowList,
    SliderField,
    StackedArea,
    figure_boxes,
    money_f,
)
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import HoldingsView, _fit, _item, _pct
from pyggy.ui.widgets import Card, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.investing import HoldingsData
from pyggy.viewmodels.investments_view import (
    buy_totals,
    default_yearly,
    dividend_lines,
    dividend_summary,
    growth_projection,
    market_move,
    rsu_picture,
    rsu_scenarios,
    short_fund,
    short_money,
)

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

ZERO = Decimal(0)
REINVESTED = "↻"


def _shares(value: Decimal) -> str:
    return f"{value:,.3f}".rstrip("0").rstrip(".") if value % 1 else f"{value:,.0f}"


def _gain_item(text: str, value: Decimal | None) -> QTableWidgetItem:
    item = _item(text)
    if value is not None and value < 0:
        item.setForeground(theme.manager().color("warn"))
    return item


def _bold(items: list[QTableWidgetItem]) -> None:
    for item in items:
        font = item.font()
        font.setBold(True)
        item.setFont(font)


def _note(text: str = "") -> Any:
    return label(text, "label", wrap=True)


class ShortWhenHidden:
    """A view in a stack that takes no height while another view is showing, so a short
    view isn't stretched to the height of the tallest one."""

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        if self.isHidden():  # type: ignore[attr-defined]
            return 0
        return super().heightForWidth(width)  # type: ignore[misc, no-any-return]


# -- Holdings ------------------------------------------------------------------------


class BuysHoldingsView(ShortWhenHidden, HoldingsView):
    """The shared holdings and prices, then "How each recent buy is doing" beside
    "What if the market moves?"."""

    def __init__(self, window: MainWindow, on_test: Callable[[dict[str, Decimal]], None]) -> None:
        super().__init__(window, on_test)
        self.buy_card.hide()
        lay = self.layout()
        if not isinstance(lay, QVBoxLayout):
            raise TypeError("HoldingsView lays out top to bottom")
        # Holdings and Prices side by side only when the holdings table has room.
        for i in range(lay.count()):
            item = lay.itemAt(i)
            inner = item.layout() if item is not None else None
            if inner is not None and inner.indexOf(self.hold_card) >= 0:
                inner.removeWidget(self.hold_card)
                inner.removeWidget(self.price_card)
                pair = AdaptiveRow(1500)  # nine columns need the full width below this
                pair.add(self.hold_card, 5)
                pair.add(self.price_card, 2)
                lay.insertWidget(i, pair)
                lay.removeItem(inner)
                break
        row = AdaptiveRow(1000)

        self.recent = Card("How each recent buy is doing")
        self.recent_range = tag("", "quiet")
        self.recent.add_header_widget(self.recent_range)
        self.recent_table = make_table(
            ["Date", "Account", "Bought", "Shares", "Price paid", "Price now", "Gain", "", ""]
        )
        self.recent.body.addWidget(self.recent_table)
        self.recent_note = _note()
        self.recent.body.addWidget(self.recent_note)
        row.add(self.recent, 3)

        self.market = Card("What if the market moves?")
        self.market.add_header_widget(tag("what-if", "quiet"))
        self.move_slider = SliderField(
            "Change in stock funds", -40, 40, 0, lambda v: f"{'+' if v > 0 else ''}{v}%"
        )
        self.move_slider.changed.connect(lambda _v: self._market())
        self.market.body.addWidget(self.move_slider)
        self.market_rows = RowList()
        self.market.body.addWidget(self.market_rows)
        self.market.body.addWidget(
            _note(
                "A quick stress test: how your holdings and gains would look after a move "
                "of this size. Bonds, stable value and cash stay put. Not a forecast."
            )
        )
        row.add(self.market, 2)
        lay.insertWidget(lay.indexOf(self.buy_card) + 1, row)
        self._hide = False

    def show_data(self, data: HoldingsData, hide: bool, now: object) -> None:
        self._hide = hide
        super().show_data(data, hide, now)
        self._market()

    def _buys(self, data: HoldingsData, hide: bool) -> None:
        buys = data.buy_history
        t = buy_totals(buys)
        self.recent_range.setText(t.range_text)
        self.recent_range.setVisible(bool(t.range_text))
        table = self.recent_table
        table.setRowCount(len(buys) + (1 if buys else 0))
        for r, b in enumerate(buys):
            cells = [
                _item(f"{b.day:%b} {b.day.day}", False),
                _item(b.account, False, True),
                _item(
                    short_fund(b.ticker, b.fund) + (f" {REINVESTED}" if b.reinvested else ""), False
                ),
                _item(_shares(b.shares)),
                _item(fmt.money(b.price_paid, cents=True)),
                _item(fmt.money(b.price_now, cents=True) if b.price_now else "–"),
                _gain_item(
                    fmt.signed_money(b.gain, hidden=hide) if b.gain is not None else "–", b.gain
                ),
                _gain_item(_pct(b.gain_pct), b.gain),
            ]
            for c, item in enumerate(cells):
                table.setItem(r, c, item)
        if buys:
            total = [
                _item(f"All {t.count} buy{'s' if t.count != 1 else ''}", False),
                _item(""),
                _item(""),
                _item(""),
                _item(fmt.money(t.paid, hidden=hide)),
                _item(fmt.money(t.worth, hidden=hide)),
                _gain_item(fmt.signed_money(t.gain, hidden=hide), t.gain),
                _gain_item(_pct(t.gain_pct), t.gain),
            ]
            _bold(total)
            for c, item in enumerate(total):
                table.setItem(len(buys), c, item)
        _fit(table, len(buys) + (1 if buys else 0), stretch=8)
        table.setVisible(bool(buys))
        if not buys:
            self.recent_note.setText(
                "No buys in the last four months. Buys show here once a linked brokerage or "
                "IRA reports them."
            )
            return
        marked = f" Reinvested dividends are marked {REINVESTED}." if t.reinvested else ""
        self.recent_note.setText(
            "Every buy Pyggy has from about the last four months, valued at today’s prices. "
            "Price paid and price now are per share; the totals are what you paid and "
            f"what those shares are worth now.{marked}"
        )

    def _market(self) -> None:
        if self.data is None:
            return
        hide = self._hide
        positions, _t = self.data.with_test_prices(self.tests)
        m = market_move(positions, Decimal(self.move_slider.get()) / 100)
        rows: list[tuple[str, str, str]] = [
            ("Everything invested", "", fmt.money(m.everything, hidden=hide))
        ]
        if m.stock_funds:
            rows.append(
                ("Stock funds", "Outside workplace plans", fmt.money(m.stock_funds, hidden=hide))
            )
        if m.plan_funds:
            rows.append(("401(k) funds", "Workplace plans", fmt.money(m.plan_funds, hidden=hide)))
        if m.steady:
            rows.append(
                ("Bonds, stable value and cash", "Don’t move", fmt.money(m.steady, hidden=hide))
            )
        colors: list[str | None] = [None] * len(rows)
        rows.append(("Gain over what you paid", "", fmt.signed_money(m.gain, hidden=hide)))
        colors.append("warn" if m.gain < 0 else None)
        rows.append(("Gain in taxable accounts", "", fmt.signed_money(m.taxable_gain, hidden=hide)))
        colors.append("warn" if m.taxable_gain < 0 else None)
        if m.price_fund and m.price is not None:
            rows.append((f"{m.price_fund} price", "", fmt.money(m.price, cents=True)))
            colors.append(None)
        self.market_rows.set_rows(rows, colors=colors)


# -- What if: money in vs. growth, RSU grant -------------------------------------------


class GrowthView(ShortWhenHidden, QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.data: HoldingsData | None = None
        self.retirement: Any = None
        self.hide_amounts = False
        self._yearly_set = False
        self._tax_moved = False
        self._price_key: Decimal | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.proj = Card("Projection: money in vs. growth")
        self.proj.add_header_widget(tag("est.", "est"))
        boxes, (self.b_today, self.b_end, self.b_growth) = figure_boxes(
            ["Today", "In 20 years", "Of that, market growth"]
        )
        self.proj.body.addLayout(boxes)
        self.chart = StackedArea(270)
        self.proj.body.addWidget(self.chart)
        sliders = QHBoxLayout()
        sliders.setSpacing(24)
        self.yearly = SliderField(
            "Yearly investing", 0, 120, 30, lambda v: fmt.money(Decimal(v * 1000))
        )
        self.rate = SliderField("Growth a year (before inflation)", 0, 12, 7, lambda v: f"{v}.0%")
        self.years = SliderField("Years", 1, 40, 20, lambda v: f"{v} yr{'s' if v != 1 else ''}")
        for s in (self.yearly, self.rate, self.years):
            s.changed.connect(lambda _v: self._project())
            sliders.addWidget(s, 1)
        self.proj.body.addLayout(sliders)
        self.proj_note = _note()
        self.proj.body.addWidget(self.proj_note)
        lay.addWidget(self.proj)

        self.rsu = Card("RSU grant")
        self.rsu.add_header_widget(tag("Hypothetical · not in net worth", "quiet"))
        self.rsu_body = QWidget()
        rb = QVBoxLayout(self.rsu_body)
        rb.setContentsMargins(0, 0, 0, 0)
        rb.setSpacing(8)
        self.scenario_row = QHBoxLayout()
        self.scenario_row.setSpacing(6)
        self.scenarios = QButtonGroup(self)
        self.scenarios.setExclusive(True)
        self.scenarios.idClicked.connect(self._scenario)
        rb.addLayout(self.scenario_row)
        rs = QHBoxLayout()
        rs.setSpacing(24)
        self.price = SliderField("Price per share", 1, 10000, 1000, lambda v: "")
        self.price.value.hide()
        self.tax = SliderField("Estimated tax", 10, 55, 35, lambda v: "")
        self.tax.value.hide()
        self.price.changed.connect(lambda _v: self._rsu(from_slider=True))
        self.tax.changed.connect(lambda _v: self._tax_changed())
        rs.addWidget(self.price, 1)
        rs.addWidget(self.tax, 1)
        rb.addLayout(rs)
        rboxes, (self.r_full, self.r_after, self.r_vested) = figure_boxes(
            ["Full grant, before tax", "After estimated tax", "Vested so far"]
        )
        rb.addLayout(rboxes)
        self.rsu_table = make_table(
            ["Vests", "Units", "Status", "Cumulative units", "Cumulative value", "After tax", ""]
        )
        rb.addWidget(self.rsu_table)
        self.rsu_note = _note()
        rb.addWidget(self.rsu_note)
        self.rsu.body.addWidget(self.rsu_body)
        self.rsu_empty = _note(
            "Add a grant in Settings (shares, vesting years, today’s share price) to see what "
            "it could be worth at different prices."
        )
        self.rsu.body.addWidget(self.rsu_empty)
        lay.addWidget(self.rsu)
        lay.addStretch()

    # data in

    def show_data(self, data: HoldingsData, hide: bool) -> None:
        self.data, self.hide_amounts = data, hide
        r = self.retirement
        if not self._yearly_set and r is not None:
            yearly = default_yearly(getattr(r, "monthly_default", None))
            if yearly:
                self.yearly.set_quietly(int(min(yearly / 1000, Decimal(120))))
            growth = getattr(r, "growth_default", None)
            if growth:
                self.rate.set_quietly(int((growth * 100).to_integral_value()))
            self._yearly_set = True
        self._setup_rsu(data)
        self._project()
        self._rsu()

    # projection

    def _project(self) -> None:
        data = self.data
        if data is None:
            return
        hide = self.hide_amounts
        start = data.totals.value
        yearly = Decimal(self.yearly.get() * 1000)
        rate = Decimal(self.rate.get()) / 100
        years = self.years.get()
        r = self.retirement
        age = getattr(r, "age", None) if r is not None else None
        this_year = getattr(r, "today", None)
        year0 = (
            this_year.year if this_year is not None else (data.as_of.year if data.as_of else 2026)
        )
        p = growth_projection(start, yearly, rate, years, year0, age)
        end = p.end
        self.b_today.set(fmt.money(start, hidden=hide), "All invested holdings", hidden=hide)
        when = f"In {years} year{'s' if years != 1 else ''}"
        if p.age_at_end is not None:
            when += f" (age {p.age_at_end})"
        self.b_end.set(
            short_money(end.total, hide), "Before inflation, est.", hidden=hide, title=when
        )
        share = p.growth_share
        self.b_growth.set(
            short_money(end.growth, hide),
            f"{share:.0%} of the total" if share is not None else "",
            hidden=hide,
        )
        layers = [
            Layer([float(y.today) for y in p.years], "a1", "What you have today"),
            Layer([float(y.added) for y in p.years], "a2", "New money you add"),
            Layer([float(max(ZERO, y.growth)) for y in p.years], "inv", "Market growth"),
        ]
        tips = [
            (
                str(y.year),
                [
                    ("What you have today", money_f(float(y.today))),
                    ("New money you add", money_f(float(y.added))),
                    ("Market growth", money_f(float(y.growth))),
                    ("Total", money_f(float(y.total))),
                ],
            )
            for y in p.years
        ]
        self.chart.set_data(layers, [str(y.year) for y in p.years], tips, hidden=hide)
        self.proj_note.setText(
            "Starts from everything invested today, including workplace plans; cash in "
            "checking and savings isn’t counted. The same amount goes in each year, spread "
            "over the months. Steady growth is a simplification: real returns vary a lot "
            "from year to year. Not financial advice."
        )

    # RSU

    def _setup_rsu(self, data: HoldingsData) -> None:
        grant = data.rsu
        self.rsu_body.setVisible(grant is not None)
        self.rsu_empty.setVisible(grant is None)
        if grant is None:
            return
        base = data.rsu_price or ZERO
        if base != self._price_key:
            self._price_key = base
            for b in list(self.scenarios.buttons()):
                self.scenarios.removeButton(b)
                self.scenario_row.removeWidget(b)
                b.deleteLater()
            while self.scenario_row.count():
                self.scenario_row.takeAt(0)
            self._scenario_prices = []
            for i, s in enumerate(rsu_scenarios(base)):
                b = QPushButton(f"{s.label} ({fmt.money(s.price, cents=True)})")
                b.setCheckable(True)
                self.scenarios.addButton(b, i)
                self.scenario_row.addWidget(b)
                self._scenario_prices.append(s.price)
            self.scenario_row.addStretch()
            top = max(self._scenario_prices, default=Decimal(100)) * Decimal("1.2")
            cents = int(base * 100) if base else 1000
            self.price.set_quietly(cents, 1, max(int(top * 100), 2000))
            if self.scenarios.button(1) is not None:
                self.scenarios.button(1).setChecked(True)
        if data.rsu_tax_default is not None and not self._tax_moved:
            self.tax.set_quietly(round(float(data.rsu_tax_default) * 100))
            self.tax.slider.setToolTip(data.rsu_tax_basis)

    def _scenario(self, index: int) -> None:
        prices = getattr(self, "_scenario_prices", [])
        if 0 <= index < len(prices):
            self.price.set_quietly(int(prices[index] * 100))
            self._rsu()

    def _tax_changed(self) -> None:
        self._tax_moved = True
        self._rsu()

    def _rsu(self, from_slider: bool = False) -> None:
        data = self.data
        if data is None or data.rsu is None:
            return
        hide = self.hide_amounts
        grant = data.rsu
        price = Decimal(self.price.get()) / 100
        tax = Decimal(self.tax.get()) / 100
        if from_slider:
            prices = getattr(self, "_scenario_prices", [])
            match = next((i for i, p in enumerate(prices) if p == price), -1)
            self.scenarios.setExclusive(False)
            for b in self.scenarios.buttons():
                b.setChecked(self.scenarios.id(b) == match)
            self.scenarios.setExclusive(True)
        r = self.retirement
        monthly = getattr(r, "monthly_default", None) if r is not None else None
        pic = rsu_picture(grant, price, tax, monthly)
        base = data.rsu_price
        multiple = f"{price / base:.1f}× today’s price" if base else ""
        company = (
            f"implies a ~{short_money(pic.company_value, False)} company"
            if pic.company_value
            else ""
        )
        extra = " · ".join(x for x in (multiple, company) if x)
        self.price.title.setText(
            f"Price per share: {fmt.money(price, cents=True)}" + (f" ({extra})" if extra else "")
        )
        self.tax.title.setText(f"Estimated tax when shares are delivered: {tax:.0%}")
        self.r_full.set(
            fmt.money(pic.before_tax, hidden=hide),
            f"{_shares(pic.total_units)} units × {fmt.money(price, cents=True)}",
            hidden=hide,
        )
        months = (
            f"≈ {pic.months_of_investing:.0f} months of what you invest now, est."
            if pic.months_of_investing is not None
            else "est."
        )
        self.r_after.set(fmt.money(pic.after_tax, hidden=hide), months, hidden=hide)
        nxt = (
            f"Next: {_shares(pic.next_vest.shares)} units in {pic.next_vest.year}"
            if pic.next_vest
            else "Fully vested"
        )
        self.r_vested.set(_shares(pic.vested_units), nxt)
        table = self.rsu_table
        table.setRowCount(len(pic.rows))
        for i, row in enumerate(pic.rows):
            cells = [
                _item(str(row.year), False),
                _item(_shares(row.units)),
                _item("Vested" if row.vested else "To vest", False, True),
                _item(f"{_shares(row.cumulative_units)} ({row.cumulative_share:.0%})"),
                _item(fmt.money(row.cumulative_value, hidden=hide)),
                _item(fmt.money(row.after_tax, hidden=hide)),
            ]
            for c, item in enumerate(cells):
                table.setItem(i, c, item)
        _fit(table, len(pic.rows), stretch=6)
        self.rsu_note.setText(
            f"Grant: {_shares(grant.total_shares)} units, vesting in equal parts each year as "
            "saved in Settings; check your grant agreement for the real schedule. The price "
            "is hypothetical. Shares in a private company often can’t be sold until a sale "
            "or IPO, and the value could be lower or zero. Tax is a rough combined rate on "
            "ordinary income. Not counted in net worth. Not financial advice."
        )


# -- Income and history ---------------------------------------------------------------


class IncomeTrackingView(ShortWhenHidden, QWidget):
    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        row = AdaptiveRow(900)

        self.div = Card("Dividend income")
        self.div.add_header_widget(tag("est.", "est"))
        boxes, (self.d_year, self.d_taxable, self.d_received) = figure_boxes(
            ["Per year", "Taxable accounts", "Received this year"]
        )
        self.div.body.addLayout(boxes)
        self.div_rows = RowList()
        self.div.body.addWidget(self.div_rows)
        self.div_note = _note()
        self.div.body.addWidget(self.div_note)
        row.add(self.div, 1)

        self.tax = Card("Tax view · taxable accounts")
        self.tax.add_header_widget(tag("For awareness, not advice", "quiet"))
        self.tax_rows = RowList()
        self.tax.body.addWidget(self.tax_rows)
        self.tax_note = _note()
        self.tax.body.addWidget(self.tax_note)
        row.add(self.tax, 1)
        lay.addWidget(row)

        self.track = Card("Tracking over time")
        self.track_count = tag("", "quiet")
        self.track.add_header_widget(self.track_count)
        self.track_table = make_table(
            ["Date", "Value with a cost", "You paid", "Gain", "Gain %", "All invested", ""]
        )
        self.track.body.addWidget(self.track_table)
        self.track.body.addWidget(
            _note(
                "One row for each day Pyggy saved your holdings (every sync adds today’s). "
                "Value, what you paid and gain cover holdings with a known cost; all invested "
                "is every holding saved that day."
            )
        )
        lay.addWidget(self.track)
        lay.addStretch()

    def show_data(self, data: HoldingsData, hide: bool, today_year: int) -> None:
        self._dividends(data, hide, today_year)
        self._tax(data, hide, today_year)
        self._tracking(data, hide)

    def _dividends(self, data: HoldingsData, hide: bool, year: int) -> None:
        s = dividend_summary(data.dividends)
        ty = data.tax_year
        self.d_year.set(
            fmt.money(s.yearly, hidden=hide),
            f"≈ {fmt.money(s.monthly, hidden=hide)} a month",
            hidden=hide,
        )
        self.d_taxable.set(fmt.money(s.taxable, hidden=hide), "On your tax forms", hidden=hide)
        seen = (
            f"What Pyggy has seen since {ty.since:%b} {ty.since.day}"
            if ty is not None and ty.partial_year and ty.since is not None
            else "All Pyggy has seen"
        )
        self.d_received.set(
            fmt.money(s.received, hidden=hide), seen, hidden=hide, title=f"Received in {year}"
        )
        lines = dividend_lines(data.positions, data.dividends)
        self.div_rows.set_rows(
            [
                (
                    f"{d.fund} · {d.account}",
                    f"{_shares(d.shares)} shares × {fmt.money(d.per_share, cents=True)}",
                    f"{fmt.money(d.yearly, hidden=hide)}/yr",
                )
                for d in lines
            ]
        )
        self.div_rows.setVisible(bool(lines))
        if not data.dividends:
            self.div_note.setText(
                "No dividends yet. Funds usually pay them every quarter; they show here once "
                "a linked account reports one."
            )
            return
        rates = ", ".join(
            f"{r.name} {fmt.money(r.per_share, cents=True)} a share"
            for r in data.dividends[:3]
            if r.per_share
        )
        self.div_note.setText(
            "Estimated from each fund’s dividends over the past year"
            + (f" ({rates})" if rates else "")
            + " times your shares. Workplace plans keep their dividends inside the plan, so "
            "they aren’t included."
        )

    def _tax(self, data: HoldingsData, hide: bool, year: int) -> None:
        t = data.totals
        ty = data.tax_year
        rows: list[tuple[str, str, str]] = [
            (
                "Unrealized gain",
                "Only taxed if you sell",
                fmt.signed_money(t.taxable_gain, hidden=hide),
            )
        ]
        colors: list[str | None] = ["warn" if t.taxable_gain < 0 else None]
        if ty is not None:
            partial = (
                f"; Pyggy’s records start {ty.since:%b} {ty.since.day}"
                if ty.partial_year and ty.since is not None and ty.since.year == year
                else ""
            )
            funds = ", ".join(ty.dividend_funds[:4]) if ty.dividend_funds else "None seen yet"
            rows.append(
                (
                    f"{year} dividends",
                    funds + partial,
                    fmt.money(ty.dividends, hidden=hide, cents=True),
                )
            )
            colors.append(None)
            if ty.sales:
                sold = "; ".join(
                    f"{s.fund}, {s.day:%b} {s.day.day} ({_shares(s.shares)} shares)"
                    for s in ty.sales[:3]
                )
                if len(ty.sales) > 3:
                    sold += f"; and {len(ty.sales) - 3} more"
            else:
                sold = "None that Pyggy has seen"
            rows.append((f"{year} sales", sold, fmt.money(ty.sales_total, hidden=hide, cents=True)))
            colors.append(None)
        below = [b for b in data.buy_history if b.gain is not None and b.gain < 0]
        rows.append(
            (
                "Recent buys below what you paid",
                "; ".join(
                    f"{b.day:%b} {b.day.day}, {short_fund(b.ticker, b.fund)}" for b in below[:3]
                )
                or "None right now",
                fmt.signed_money(sum((b.gain or ZERO for b in below), ZERO), hidden=hide)
                if below
                else "–",
            )
        )
        colors.append("warn" if below else None)
        self.tax_rows.set_rows(rows, colors=colors)
        self.tax_note.setText(
            "Sales show the amount received, not the gain. A tax professional can tell "
            "you what you owe."
        )

    def _tracking(self, data: HoldingsData, hide: bool) -> None:
        rows = data.tracking
        self.track_count.setText(f"{len(rows)} day{'s' if len(rows) != 1 else ''}")
        table = self.track_table
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            cells = [
                _item(f"{row.day:%b} {row.day.day}, {row.day.year}", False),
                _item(fmt.money(row.with_cost, hidden=hide)),
                _item(fmt.money(row.cost, hidden=hide)),
                _gain_item(fmt.signed_money(row.gain, hidden=hide), row.gain),
                _gain_item(_pct(row.gain_pct), row.gain),
                _item(fmt.money(row.everything, hidden=hide)),
            ]
            for c, item in enumerate(cells):
                table.setItem(r, c, item)
        _fit(table, len(rows), stretch=6)
