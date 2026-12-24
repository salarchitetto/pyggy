"""Buy a home tab: Calculator and By town (canvas Home 1 and 2)."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QMessageBox,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from finance_core.home import (
    affordability,
    cash_to_close,
    close_gap,
    monthly_cost,
)
from finance_core.home_search import HomeSearch
from pyggy.storage.repos import planning
from pyggy.ui.charts import Series, TimeChart
from pyggy.ui.completers import town_completer
from pyggy.ui.dialogs import ask_text
from pyggy.ui.home_search_card import SearchCard
from pyggy.ui.pages.common import make_table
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
)
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.home import HomeData, home_summary, town_summary
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow


class Slider(QWidget):
    """A labelled slider with its value shown as a card figure."""

    def __init__(self, title: str, lo: int, hi: int, step: int, fmt_value: Any) -> None:
        super().__init__()
        self.fmt_value = fmt_value
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.addWidget(label(title, muted=True))
        head.addStretch()
        self.figure = label("", "cardFigure")
        head.addWidget(self.figure)
        lay.addLayout(head)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setSingleStep(step)
        self.slider.setPageStep(step * 5)
        self.slider.setAccessibleName(title)
        lay.addWidget(self.slider)

    def value(self) -> int:
        return self.slider.value()

    def set(self, value: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)


class HomePage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.ui = UiState()
        self.loaded = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save)
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        self.switch = SegmentedSwitch(["Calculator", "By town"])
        self.switch.changed.connect(self._switch)
        self.stack = FitStack()
        self.stack.addWidget(self._calculator())
        self.stack.addWidget(self._by_town())
        lay.addWidget(self.stack)
        lay.addStretch()

    def header_widget(self) -> QWidget | None:
        return self.switch

    # -- building ----------------------------------------------------------------
    def _calculator(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_cost = Tile("hero", "Monthly cost", lead=True)
        self.t_rent = Tile("butter", "Change from rent")
        self.t_cash = Tile("sky", "Cash to close")
        self.t_ret = Tile("mist", "Retirement")
        for t, stretch in (
            (self.t_cost, 13),
            (self.t_rent, 10),
            (self.t_cash, 10),
            (self.t_ret, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.calc = Card("Calculator")
        self.calc.add_header_widget(button("Reset", self._reset))
        self.s_price = Slider("Price", 100, 1500, 5, lambda v: fmt.money(Decimal(v * 1000)))
        self.s_down = Slider("Down payment", 3, 50, 1, lambda v: f"{v}%")
        self.s_rate = Slider("Mortgage rate, 30 years", 300, 900, 5, lambda v: f"{v / 100:.2f}%")
        self.s_tax = Slider("Property tax a year", 30, 400, 1, lambda v: f"{v / 100:.2f}%")
        for s in (self.s_price, self.s_down, self.s_rate, self.s_tax):
            s.slider.valueChanged.connect(self._changed)
            self.calc.body.addWidget(s)
        self.afford = label("", muted=True, wrap=True)
        self.calc.body.addWidget(self.afford)
        self.cost_card = Card("Monthly cost")
        self.cost_table = make_table(["", "A month"])
        self.cost_card.body.addWidget(self.cost_table)
        self.equity_note = label("", muted=True, wrap=True)
        self.cost_card.body.addWidget(self.equity_note)
        self.impact = Card("Retirement impact")
        self.impact_chart = TimeChart(230)
        self.impact.body.addWidget(self.impact_chart)
        self.impact.body.addWidget(
            label(
                "In today’s dollars at 7% growth. Dotted line is buying without the equity.",
                muted=True,
                wrap=True,
            )
        )
        self.assume = Card("What this assumes")
        self.assume_text = label("", wrap=True)
        self.assume.body.addWidget(self.assume_text)
        self.assume.body.addWidget(button("Change my monthly limit…", self._edit_limit))
        middle = QVBoxLayout()
        middle.setSpacing(8)
        middle.addWidget(self.cost_card)
        middle.addWidget(self.assume)
        row.addWidget(self.calc, 1)
        row.addLayout(middle, 1)
        row.addWidget(self.impact, 2)
        lay.addLayout(row)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.towns_card = Card("Towns")
        self.towns_src = label("", "label")
        self.towns_card.add_header_widget(self.towns_src)
        self.towns_small = make_table(["Town", "Typical price", "Tax", "Month, est.", "Commute"])
        self.towns_small.cellDoubleClicked.connect(self._load_town_row)
        self.towns_card.body.addWidget(self.towns_small)
        self.saved = Card("Saved listings")
        self.saved.body.addWidget(
            label("Pick an address to load it into the calculator", muted=True)
        )
        self.saved_table = make_table(
            [
                "Address",
                "Town",
                "Price ▴",
                "Bed",
                "Bath",
                "Sq ft",
                "Days",
                "Month, est.",
                "Your limit",
            ]
        )
        self.saved_table.cellClicked.connect(self._load_listing)
        self.saved.body.addWidget(self.saved_table)
        bottom.addWidget(self.towns_card, 3)
        bottom.addWidget(self.saved, 5)
        lay.addLayout(bottom)
        lay.addStretch(1)
        return page

    def _by_town(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_within = Tile("hero", "Within your limit", lead=True)
        self.t_choice = Tile("butter", "Most choice")
        self.t_low = Tile("sky", "Lowest cost")
        self.t_trip = Tile("mist", "Shortest trip")
        for t, stretch in (
            (self.t_within, 13),
            (self.t_choice, 10),
            (self.t_low, 10),
            (self.t_trip, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        self.compare = Card("Compare towns")
        self.compare_src = label("", "label")
        self.compare.add_header_widget(self.compare_src)
        self.compare.add_header_widget(button("Add a town…", self._add_town))
        self.compare.add_header_widget(button("% over asking…", self._set_over))
        self.compare.add_header_widget(button("Remove", self._remove_town))
        self.compare.body.addWidget(
            label(
                "Click a town to show only its homes. Double-click to try it in the calculator.",
                muted=True,
            )
        )
        self.compare_table = make_table(
            [
                "Town",
                "Typical price",
                "1 year",
                "Tax",
                "Month, est.",
                "Your limit",
                "Trip",
                "In limit",
            ]
        )
        self.compare_table.cellClicked.connect(lambda r, _c: self._pick_town(r))
        self.compare_table.cellDoubleClicked.connect(self._load_town_row)
        self.compare.body.addWidget(self.compare_table)
        self.compare_note = label("", muted=True, wrap=True)
        self.compare.body.addWidget(self.compare_note)
        lay.addWidget(self.compare)
        self.looking = SearchCard()
        self.looking.changed.connect(self._save_search)
        lay.addWidget(self.looking)
        self.homes = Card("Homes for sale")
        self.only_limit = ToggleSwitch(True, "Only within my limit")
        self.only_limit.toggled.connect(lambda _c: self._render())
        self.limit_button = button("Monthly limit…", self._edit_limit)
        self.limit_button.setToolTip("The most you want to pay for housing a month")
        self.homes.add_header_widget(self.limit_button)
        self.homes.add_header_widget(label("Only within my limit", muted=True))
        self.homes.add_header_widget(self.only_limit)
        self.homes.add_header_widget(button("Search all towns…", self._search, kind="primary"))
        self.homes.add_header_widget(button("Add a listing…", self._add_listing))
        self.homes.add_header_widget(button("Import a file…", self._import_listings))
        self.homes_table = make_table(
            [
                "Address",
                "Town",
                "Price",
                "Against typical",
                "Bed",
                "Bath",
                "Sq ft",
                "Days",
                "Month, est.",
                "Your limit",
            ]
        )
        self.homes_table.cellDoubleClicked.connect(self._load_listing_from_homes)
        self.homes.body.addWidget(self.homes_table)
        self.homes_note = label("", muted=True, wrap=True)
        self.homes.body.addWidget(self.homes_note)
        lay.addWidget(self.homes)
        lay.addStretch(1)
        self.picked_town: str | None = None
        return page

    # -- state ---------------------------------------------------------------------
    def _switch(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self._render()

    def _load_settings(self, h: HomeData) -> None:
        st = h.settings
        price = int(
            Decimal(
                str(
                    st.get(
                        "price",
                        h.towns[0].typical_price
                        if h.towns and h.towns[0].typical_price
                        else 400000,
                    )
                )
            )
            / 1000
        )
        self.s_price.set(price)
        self.s_down.set(int(Decimal(str(st.get("down_pct", "0.10"))) * 100))
        self.s_rate.set(int(Decimal(str(st.get("rate", h.rate_default))) * 10000))
        tax = st.get("tax_rate")
        if tax is None and h.towns:
            tax = h.towns[0].tax_rate
        self.s_tax.set(int(Decimal(str(tax or "0.02")) * 10000))

    def _values(self) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        price = Decimal(self.s_price.value() * 1000)
        down = Decimal(self.s_down.value()) / 100
        rate = Decimal(self.s_rate.value()) / 10000
        tax = Decimal(self.s_tax.value()) / 10000
        for s in (self.s_price, self.s_down, self.s_rate, self.s_tax):
            s.figure.setText(s.fmt_value(s.value()))
        return price, down, rate, tax

    def _changed(self) -> None:
        self._render()
        self._save_timer.start(800)

    def _save(self) -> None:
        price, down, rate, tax = self._values()
        h = self.snapshot.home if self.snapshot else None
        if h is None:
            return
        settings = dict(h.settings)
        settings.update(
            {"price": str(price), "down_pct": str(down), "rate": str(rate), "tax_rate": str(tax)}
        )

        def work(db: Database) -> None:
            planning.set_setting(db, "home", settings)

        self.window_ref.read(work, lambda _r: None)  # saved quietly; sliders stay where they are

    def _save_search(self, search: HomeSearch) -> None:
        h = self.snapshot.home if self.snapshot else None
        if h is None:
            return
        value = search.to_setting()

        def work(db: Database) -> None:
            current = planning.get_setting(db, "home", {}) or {}
            current["search"] = value
            planning.set_setting(db, "home", current)

        self.window_ref.write(work, "Search saved.")

    def _reset(self) -> None:
        h = self.snapshot.home if self.snapshot else None
        if h is None:
            return
        self.s_rate.set(int(h.rate_default * 10000))
        if h.towns:
            self.s_tax.set(int(h.towns[0].tax_rate * 10000))
        self._changed()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot, self.ui = snapshot, ui
        if snapshot.home is not None and not self.loaded:
            self._load_settings(snapshot.home)
            self.loaded = True
        self._render()

    # -- rendering -----------------------------------------------------------------
    def _render(self) -> None:
        snap = self.snapshot
        h = snap.home if snap else None
        if snap is None or h is None:
            return
        if self.stack.currentIndex() == 0:
            self._render_calculator(h)
        else:
            self._render_towns(h)

    def _render_calculator(self, h: HomeData) -> None:
        hide = self.ui.hide_amounts
        price, down, rate, tax = self._values()
        inputs = h.inputs(price, down, rate, tax)
        cost = monthly_cost(inputs)
        when = h.rate_source if len(h.rate_source) < 16 else "Typical rate"
        from pyggy.ui.pages.common import plan_extras

        # Retirement's "enough", growth, inflation and ticks: renting reaches it when
        # Retirement and Today say.
        enough = h.enough
        impact = h.impact(inputs, **plan_extras(self.window_ref))
        years = (impact.buy_year, impact.buy_year_without_equity, impact.rent_year)

        def money(value: Decimal) -> str:
            return fmt.money(value, hidden=hide)

        self.summary.setText(home_summary(price, cost.total, h.rent, years, money))
        share_note = f", your share {money(cost.total * h.user_share)}" if h.user_share != 1 else ""
        self.t_cost.set(
            money(cost.total),
            f"Loan {money(cost.loan_payment)} + everything else "
            f"{money(cost.everything_else)}{share_note}",
            when,
            estimate=True,
            hidden=hide,
        )
        diff = cost.total - h.rent
        self.t_rent.set(
            fmt.signed_money(diff, hidden=hide),
            f"a month, over {money(h.rent)} {h.rent_label} now",
            when,
            estimate=True,
            hidden=hide,
        )
        cash = cash_to_close(inputs, h.cash, h.monthly_spending)
        gap = close_gap(
            cash.gap, max(Decimal(0), h.monthly_invest), h.taxable_gain_share, h.ltcg_rate
        )
        gap_text = "covered by cash above your emergency fund"
        tip = ""
        if cash.gap > 0:
            months = gap.months_saving
            save = (
                "under a month"
                if months is not None and months < 1
                else f"{months:.0f} months"
                if months is not None
                else "–"
            )
            gap_text = f"short {money(cash.gap)}"
            tip = (
                f"Short {money(cash.gap)}. Save it in {save}, or sell "
                f"{money(gap.sell_amount)} of investments, including about "
                f"{money(gap.tax_on_gains)} tax on gains, est."
            )
        self.t_cash.set(
            money(cash.needed),
            f"Down {money(cash.down)} + closing, {gap_text}",
            "Today",
            estimate=True,
            hidden=hide,
            tooltip=tip,
        )
        ry = (impact.rent_year, impact.buy_year)
        delay = (ry[1] - ry[0]) if all(ry) else None  # type: ignore[operator]
        if delay is None:
            when_text = "reach “enough” buying"
        elif delay == 0:
            when_text = "reach “enough” buying, same year as renting"
        else:
            n = abs(delay)
            when_text = (
                f"reach “enough” buying, {n} year{'s' if n != 1 else ''} "
                f"{'later' if delay > 0 else 'sooner'} than renting"
            )
        self.t_ret.set(str(impact.buy_year or "after 2056"), when_text, "Today", estimate=True)
        af = affordability(inputs, h.gross_household)
        tiers = ", ".join(f"{int(t * 100)}%: {money(p)}" for t, p in af.tiers)
        self.afford.setText(
            f"Housing would be {af.share_of_gross:.0%} of your gross income. "
            f"Most you could pay at {tiers}."
        )
        rows = [
            ("Loan interest", cost.interest),
            ("Loan principal", cost.principal),
            ("Property tax", cost.tax),
            ("Home insurance", cost.insurance),
            ("Mortgage insurance", cost.pmi),
            ("Upkeep", cost.upkeep),
            ("Total", cost.total),
            (h.rent_label.capitalize() + " now", h.rent),
        ]
        self.cost_table.setRowCount(len(rows))
        for r, (name, value) in enumerate(rows):
            self.cost_table.setItem(r, 0, _item(name, False))
            self.cost_table.setItem(r, 1, _item(money(value)))
        _fit(self.cost_table, len(rows))
        self.equity_note.setText(
            f"Adds a {money(price)} asset and a {money(inputs.loan)} debt, "
            f"so {money(inputs.down)} of equity on day one."
        )
        self._impact(impact, enough, hide)
        self._towns_small(h, hide)
        self._saved(h, hide)
        limit = h.monthly_limit()
        a = h.assumptions
        self.assume_text.setText(
            f"Most you want to pay a month: {money(limit)}\n"
            f"Cash kept back for emergencies: {money(h.emergency_fund)}, "
            f"{a.emergency_months} months of a usual month’s spending\n"
            f"Rent, home price and running costs rise: {a.growth_rate:.0%} a year\n"
            f"Home insurance: {a.insurance_rate:.2%} of price a year\n"
            f"Mortgage insurance, under 20% down: {a.pmi_rate:.2%} of loan a year\n"
            f"Upkeep: {a.upkeep_rate:.0%} of price a year\n"
            f"Closing costs: {a.closing_rate:.0%} of price"
        )

    def _impact(self, impact: Any, enough: Decimal, hide: bool) -> None:
        years = range(0, 31)
        rent = [float(impact.rent.real[y * 12]) for y in years]
        buy_inv = [float(impact.buy.real[y * 12]) for y in years]
        buy = [b + float(impact.equity_real[y * 12]) for b, y in zip(buy_inv, years, strict=True)]
        start = self.snapshot.home.today.year if self.snapshot and self.snapshot.home else 2026
        tips = [
            (
                str(start + y),
                [
                    ("Keep renting", fmt.money(Decimal(str(rent[y])))),
                    ("Buy", fmt.money(Decimal(str(buy[y])))),
                    ("of that, home equity", fmt.money(impact.equity_real[y * 12])),
                    ("Buy, investments only", fmt.money(Decimal(str(buy_inv[y])))),
                ],
            )
            for y in years
        ]
        self.impact_chart.set_data(
            31,
            [
                Series(rent, "takeline", label="Keep renting"),
                Series(buy, "inv", label="Buy"),
                Series(buy_inv, "inv", "dotted", label="Buy, investments only"),
            ],
            target=(float(enough), f"Enough, {fmt.money(enough)}"),
            x_labels={i: str(start + i) for i in range(0, 31, 5)},
            tips=tips,
            hidden=hide,
        )

    def _towns_small(self, h: HomeData, hide: bool) -> None:
        self.towns_src.setText(f"Zillow, {h.zillow_month}" if h.zillow_month else "Your towns")
        self.towns_small.setRowCount(len(h.towns))
        for r, t in enumerate(h.towns):
            cells = [
                t.name,
                fmt.thousands(t.typical_price, hidden=hide) if t.typical_price else "–",
                f"{t.tax_rate:.2%}",
                fmt.thousands(t.monthly, hidden=hide) if t.monthly else "–",
                f"{t.commute} min" if t.commute else "–",
            ]
            for c, text in enumerate(cells):
                self.towns_small.setItem(r, c, _item(text, c > 0))
        _fit(self.towns_small, len(h.towns))

    def _saved(self, h: HomeData, hide: bool) -> None:
        rows = sorted(h.listings, key=lambda ln: ln.price or Decimal(0))
        self.saved_rows = rows
        self.saved_table.setRowCount(len(rows))
        for r, ln in enumerate(rows):
            cells = [
                ln.address,
                ln.town,
                fmt.thousands(ln.price, hidden=hide),
                f"{ln.beds:g}" if ln.beds is not None else "–",
                f"{ln.baths:g}" if ln.baths is not None else "–",
                f"{ln.square_feet:,}" if ln.square_feet else "–",
                str(ln.days) if ln.days is not None else "–",
                fmt.thousands(ln.monthly, hidden=hide) if ln.monthly else "–",
                "within" if ln.within else "over",
            ]
            for c, text in enumerate(cells):
                item = _item(text, c > 1)
                if c == 2 and ln.likely and ln.price and ln.likely != ln.price:
                    item.setToolTip(_offer_tip(ln.likely, hide))
                if c == 8 and not ln.within:
                    item.setForeground(self.window_ref.palette().brightText())
                self.saved_table.setItem(r, c, item)
        _fit(self.saved_table, len(rows))

    def _render_towns(self, h: HomeData) -> None:
        hide = self.ui.hide_amounts
        self.summary.setText(town_summary(h))
        limit = h.monthly_limit()
        mine = bool(h.settings.get("monthly_limit"))
        self.limit_button.setText(
            f"{'Your' if mine else 'Suggested'} limit: {fmt.money(limit, hidden=hide)} a month…"
        )
        fit = [ln for ln in h.listings if ln.within]
        when = "Today"
        self.t_within.set(
            str(len(fit)),
            f"homes for sale, at up to {fmt.money(limit)} a month, est.",
            when,
            hidden=False,
        )
        most = max(h.towns, key=lambda t: t.in_limit, default=None)
        low = min((t for t in h.towns if t.monthly), key=lambda t: t.monthly or 0, default=None)
        trip = min((t for t in h.towns if t.commute), key=lambda t: t.commute or 0, default=None)
        self.t_choice.set(
            most.name if most and most.in_limit else "–",
            f"{most.in_limit} homes within your limit" if most else "",
            when,
        )
        self.t_low.set(
            low.name if low else "–",
            f"{fmt.money(low.monthly, hidden=hide)} a month, typical home, est." if low else "",
            h.zillow_month or when,
            hidden=False,
        )
        self.t_trip.set(
            trip.name if trip else "–",
            f"{trip.commute} minutes" if trip else "Add commute times to your towns",
            when,
        )
        self.compare_src.setText(
            f"Prices from Zillow, {h.zillow_month}" if h.zillow_month else "Prices you entered"
        )
        self.compare_table.setRowCount(len(h.towns))
        for r, t in enumerate(h.towns):
            cells = [
                t.name,
                fmt.thousands(t.typical_price, hidden=hide) if t.typical_price else "–",
                f"{t.one_year:+.1%}" if t.one_year is not None else "–",
                f"{t.tax_rate:.2%}",
                fmt.thousands(t.monthly, hidden=hide) if t.monthly else "–",
                fmt.thousands(t.limit_price, hidden=hide) if t.limit_price else "–",
                f"{t.commute} min" if t.commute else "–",
                f"{t.in_limit} of {t.listings}",
            ]
            for c, text in enumerate(cells):
                self.compare_table.setItem(r, c, _item(text, c > 0))
        _fit(self.compare_table, len(h.towns))
        _price, down, rate, _tax = self._values()
        self.compare_note.setText(
            f"Monthly costs use your calculator: {down:.0%} down at {rate:.2%}, with each town’s "
            "tax rate and typical % over asking. Tax rates: NJ Division of Taxation (town) or "
            "Census (county) unless you entered one."
        )
        picked = next((t for t in h.towns if t.name == self.picked_town), None)
        self.looking.set_value(
            h.search,
            f" (in {picked.name}, {fmt.money(picked.limit_price, hidden=hide)})"
            if picked and picked.limit_price
            else "",
        )
        town = self.picked_town
        rows = [
            ln
            for ln in h.listings
            if (town is None or ln.town == town) and (ln.within or not self.only_limit.isChecked())
        ]
        self.homes_rows = rows
        self.homes.title.setText(f"Homes for sale{', ' + town if town else ''}")
        self.homes_table.setRowCount(len(rows))
        self.homes_table.setColumnHidden(1, town is not None)  # every town: say which
        for r, ln in enumerate(rows):
            cells = [
                ln.address,
                ln.town,
                fmt.thousands(ln.price, hidden=hide),
                f"{ln.against_typical:+.0%}" if ln.against_typical is not None else "–",
                f"{ln.beds:g}" if ln.beds is not None else "–",
                f"{ln.baths:g}" if ln.baths is not None else "–",
                f"{ln.square_feet:,}" if ln.square_feet else "–",
                str(ln.days) if ln.days is not None else "–",
                fmt.thousands(ln.monthly, hidden=hide) if ln.monthly else "–",
                "within" if ln.within else "over",
            ]
            for c, text in enumerate(cells):
                item = _item(text, c > 1)
                if c == 2 and ln.likely and ln.price and ln.likely != ln.price:
                    item.setToolTip(_offer_tip(ln.likely, hide))
                self.homes_table.setItem(r, c, item)
        _fit(self.homes_table, len(rows))
        hidden_note = (
            f" {h.filtered_out} saved home{'s' if h.filtered_out != 1 else ''} hidden by what "
            "you’re looking for."
            if h.filtered_out
            else ""
        )
        self.homes_note.setText(
            (
                "No homes here fit your limit. Change the limit (the button above), raise the "
                "down payment in the Calculator, or pick another town."
                if not rows
                else "Double-click an address to load it into the calculator. Search all towns "
                "uses your RentCast key: one request per town, and towns searched recently "
                "with the same settings don’t use one."
            )
            + hidden_note
        )

    # -- actions -------------------------------------------------------------------
    def _pick_town(self, row: int) -> None:
        h = self.snapshot.home if self.snapshot else None
        if h and 0 <= row < len(h.towns):
            name = h.towns[row].name
            self.picked_town = None if self.picked_town == name else name
            self._render()

    def _load_town_row(self, row: int, _col: int = 0) -> None:
        h = self.snapshot.home if self.snapshot else None
        if not h or not 0 <= row < len(h.towns):
            return
        t = h.towns[row]
        if t.typical_price:
            self.s_price.set(int(t.typical_price * (1 + t.over_asking) / 1000))
        self.s_tax.set(int(t.tax_rate * 10000))
        self.switch.set_current(0)
        self._switch(0)
        self._changed()

    def _load_listing(self, row: int, _col: int = 0) -> None:
        rows = getattr(self, "saved_rows", [])
        if 0 <= row < len(rows) and rows[row].likely:
            self._load_price(rows[row])

    def _load_listing_from_homes(self, row: int, _col: int = 0) -> None:
        rows = getattr(self, "homes_rows", [])
        if 0 <= row < len(rows) and rows[row].likely:
            self._load_price(rows[row])
            self.switch.set_current(0)
            self._switch(0)

    def _load_price(self, listing: Any) -> None:
        self.s_price.set(int(listing.likely / 1000))
        h = self.snapshot.home if self.snapshot else None
        town = next((t for t in (h.towns if h else ()) if t.name == listing.town), None)
        if town:
            self.s_tax.set(int(town.tax_rate * 10000))
        self._changed()

    def _edit_limit(self) -> None:
        h = self.snapshot.home if self.snapshot else None
        now = h.monthly_limit() if h else Decimal(0)
        text = ask_text(
            self,
            "Monthly limit",
            "Most you want to pay for housing a month (mortgage, tax, insurance and HOA). "
            "Leave it empty to go back to Pyggy’s suggestion.",
            initial=f"{now:.0f}" if now and h and h.settings.get("monthly_limit") else "",
        )
        if text is None:
            return
        cleaned = text.replace("$", "").replace(",", "").strip()
        if not cleaned:  # back to the suggestion (1.4 x rent, or 28% of gross)
            self._update_settings({"monthly_limit": None}, "Monthly limit: Pyggy’s suggestion.")
            return
        try:
            value = Decimal(cleaned)
        except ArithmeticError:
            return
        if value <= 0:
            return
        self._update_settings({"monthly_limit": str(value)}, "Monthly limit saved.")

    def _update_settings(self, changes: dict[str, Any], message: str) -> None:
        def work(db: Database) -> None:
            current = planning.get_setting(db, "home", {}) or {}
            current.update(changes)
            planning.set_setting(db, "home", current)

        self.window_ref.write(work, message)

    def _add_town(self) -> None:
        text = ask_text(
            self,
            "Add a town",
            "Start typing a town and pick it, e.g. “Montclair, NJ”. Optional: add “, 35 min” "
            "for the trip to work.",
            completer=town_completer,
        )
        if not text:
            return
        parts = [p.strip() for p in text.split(",")]
        if len(parts) < 2 or len(parts[1]) != 2:
            QMessageBox.warning(
                self, "Add a town", "Write the town, then a comma and the two-letter state."
            )
            return
        town: dict[str, Any] = {"name": parts[0], "state": parts[1].upper()}
        if len(parts) > 2 and parts[2].split()[0].isdigit():
            town["commute"] = int(parts[2].split()[0])

        def work(db: Database) -> None:
            towns = planning.get_setting(db, "towns", []) or []
            towns.append(town)
            planning.set_setting(db, "towns", towns)

        self.window_ref.write(work, f"Added {parts[0]}.")

    def _set_over(self) -> None:
        """Typical % over asking for the picked town: 0 until they type one."""
        row = self.compare_table.currentRow()
        h = self.snapshot.home if self.snapshot else None
        if h is None or not 0 <= row < len(h.towns):
            self.window_ref.notify("Pick a town first.")
            return
        t = h.towns[row]
        text = ask_text(
            self,
            "% over asking",
            f"How far over the asking price do homes in {t.name} usually sell? Monthly costs and "
            "limit checks use the raised price; listings still show the published price.",
        )
        if text is None:
            return
        try:
            pct = Decimal(text.replace("%", "").strip() or "0")
        except Exception:
            self.window_ref.notify("Type a percent, like 3.")
            return

        def work(db: Database) -> None:
            towns = planning.get_setting(db, "towns", []) or []
            for town in towns:
                if (
                    str(town.get("name", "")).lower() == t.name.lower()
                    and str(town.get("state", "")).upper() == t.state
                ):
                    town["over_asking"] = str(pct)
            planning.set_setting(db, "towns", towns)

        self.window_ref.write(work, f"{t.name}: {pct}% over asking.")

    def _remove_town(self) -> None:
        row = self.compare_table.currentRow()
        h = self.snapshot.home if self.snapshot else None
        if h is None or not 0 <= row < len(h.towns):
            self.window_ref.notify("Pick a town first.")
            return
        name = h.towns[row].name

        def work(db: Database) -> None:
            towns = planning.get_setting(db, "towns", []) or []
            planning.set_setting(db, "towns", [t for t in towns if t.get("name") != name])

        self.window_ref.write(work, f"Removed {name}.")

    def _town_queries(self, h: HomeData) -> list[Any]:
        """One search per watched town, each with its own price range (what you can afford
        there, after its typical % over asking)."""
        from pyggy.services import housing

        return [
            housing.TownQuery(t.name, t.state, h.search.search_params(t.limit_price, t.over_asking))
            for t in h.towns
        ]

    def _search(self) -> None:
        """Search every watched town in one go. Towns searched recently with the same
        filters are kept as they are, so only the rest use RentCast requests."""
        h = self.snapshot.home if self.snapshot else None
        if h is None or not h.towns:
            self.window_ref.notify("Add a town first.")
            return
        from pyggy.services import housing

        queries = self._town_queries(h)

        def preview(db: Database) -> tuple[list[bool], housing.RentCastUsage]:
            return [housing.is_fresh(db, q) for q in queries], housing.rentcast_usage(db)

        self.window_ref.read(preview, lambda r: self._confirm_search(queries, *r))

    def _confirm_search(self, queries: list[Any], fresh: list[bool], usage: Any) -> None:
        from pyggy.services import housing

        need = [q for q, f in zip(queries, fresh, strict=True) if not f]
        kept = len(queries) - len(need)
        left = max(0, usage.cap - usage.used)
        if not need:
            self.window_ref.notify(
                "Every town was searched recently with these settings. Nothing to send."
            )
            return
        towns = ", ".join(q.city for q in need)
        lines = [
            f"Search homes for sale in {towns}: {sent_text(dict(need[0].filters))}, with each "
            "town’s own top price.",
            f"This uses {len(need)} RentCast request{'s' if len(need) != 1 else ''} "
            f"({usage.used} of {usage.cap} used in the last 31 days). Each brings back up to "
            "500 homes, kept for 7 days.",
        ]
        if kept:
            lines.append(
                f"{kept} town{'s were' if kept != 1 else ' was'} searched recently with the "
                "same settings and stay as they are."
            )
        if len(need) > left:
            lines.append(
                f"Only {left} request{'s are' if left != 1 else ' is'} left this month, so "
                f"{len(need) - left} town{'s' if len(need) - left != 1 else ''} will wait."
            )
        if (
            QMessageBox.question(self, "Search all towns", "\n\n".join(lines))
            != QMessageBox.StandardButton.Yes
        ):
            return
        ctx = self.window_ref.ctx

        def work(db: Database) -> housing.AllTowns:
            return housing.search_towns(db, ctx.secrets, queries)

        def done(result: housing.AllTowns) -> None:
            self.window_ref.notify(search_result_text(result))
            if result.failed:
                QMessageBox.warning(
                    self,
                    "Some towns weren’t searched",
                    "\n".join(f"{town}: {why}" for town, why in result.failed),
                )
            QTimer.singleShot(0, lambda: self.window_ref.refresh(sync=False))

        self.window_ref.read(work, done, error_title="RentCast didn’t search")

    def _add_listing(self) -> None:
        text = ask_text(
            self,
            "Add a listing",
            "Address, town, price, beds, baths, e.g. "
            "“22 Heron Close, Pinmere, 385000, 3, 2”. A pasted listing link "
            "can go after a last comma.",
        )
        if not text:
            return
        parts = [p.strip() for p in text.split(",")]
        try:
            address, town, price = parts[0], parts[1], Decimal(parts[2].replace("$", ""))
        except (IndexError, ArithmeticError):
            QMessageBox.warning(
                self,
                "Add a listing",
                "Give at least the address, town and price, separated by commas.",
            )
            return
        beds = Decimal(parts[3]) if len(parts) > 3 and parts[3] else None
        baths = Decimal(parts[4]) if len(parts) > 4 and parts[4] else None
        url = parts[5] if len(parts) > 5 else ""
        self._store_listings([(address, town, price, beds, baths, url)], "manual")

    def _import_listings(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Import listings", "", "CSV (*.csv)")
        if not name:
            return
        import csv

        rows = []
        with open(name, newline="", encoding="utf-8-sig") as fh:
            for rec in csv.DictReader(fh):
                low = {k.lower().strip(): (v or "").strip() for k, v in rec.items() if k}
                try:
                    price = Decimal(low.get("price", "").replace("$", "").replace(",", ""))
                except ArithmeticError:
                    continue
                rows.append(
                    (
                        low.get("address", ""),
                        low.get("town") or low.get("city", ""),
                        price,
                        Decimal(low["beds"]) if low.get("beds") else None,
                        Decimal(low["baths"]) if low.get("baths") else None,
                        low.get("link") or low.get("url", ""),
                    )
                )
        self._store_listings(rows, "csv")

    def _store_listings(self, rows: list[tuple[Any, ...]], source: str) -> None:
        from datetime import UTC, datetime

        from pyggy.connectors.housing import ListingRecord
        from pyggy.services import housing

        h = self.snapshot.home if self.snapshot else None
        states = {t.name.lower(): t.state for t in (h.towns if h else ())}

        def stable_id(address: str, town: str) -> str:
            import hashlib

            return hashlib.sha1(
                f"{address}|{town}".lower().encode(), usedforsecurity=False
            ).hexdigest()[:16]

        records = [
            ListingRecord(
                stable_id(r[0], r[1]),
                r[0],
                r[1],
                states.get(r[1].lower(), ""),
                "",
                r[2],
                r[3],
                r[4],
                None,
                None,
                None,
                "",
                None,
                "Active",
                None,
                None,
            )
            for r in rows
            if r[0] and r[1]
        ]

        def work(db: Database) -> None:
            housing.upsert_listings(db, records, source, datetime.now(UTC))

        self.window_ref.write(work, f"Saved {len(records)} listing(s).")


def _offer_tip(likely: Decimal, hide: bool) -> str:
    return (
        f"Likely offer {fmt.money(likely, hidden=hide)}, with the town’s typical % over "
        "asking. Monthly cost and your limit use it."
    )


def search_result_text(result: Any) -> str:
    """One line for the title bar after "Search all towns"."""
    parts = []
    if result.searched:
        parts.append(f"Searched {', '.join(result.searched)}")
    if result.fresh:
        parts.append(f"kept recent results for {', '.join(result.fresh)}")
    if result.skipped:
        parts.append(f"out of requests this month for {', '.join(result.skipped)}")
    if result.failed:
        parts.append(f"{len(result.failed)} couldn’t be searched")
    text = "; ".join(parts) or "Nothing was searched"
    return text[:1].upper() + text[1:] + "."


def sent_text(filters: dict[str, str]) -> str:
    """'every home', or 'Single Family or Condo, $300,000 to $650,000, 3+ bedrooms'."""
    parts = []
    if "propertyType" in filters:
        parts.append(" or ".join(filters["propertyType"].split("|")))
    if "price" in filters:
        lo, hi = filters["price"].split(":")

        def money(v: str) -> str:
            return fmt.money(Decimal(v))

        if lo != "*" and hi != "*":
            parts.append(f"{money(lo)} to {money(hi)}")
        elif hi != "*":
            parts.append(f"up to {money(hi)}")
        elif lo != "*":
            parts.append(f"from {money(lo)}")
    if "bedrooms" in filters:
        parts.append(f"{filters['bedrooms'].split(':')[0]}+ bedrooms")
    return ", ".join(parts) if parts else "every home"
