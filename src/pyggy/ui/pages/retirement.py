"""Retirement tab: Outlook plus the shared Holdings, What if, Income and history views.

The Outlook reads top to bottom: four tiles; Plan vs actual with what went in each month;
peers; the three-scenario outlook beside its sliders; tax treatment and what the money is
invested in; contribution limits; and what goes in year by year.
"""

from __future__ import annotations

from dataclasses import replace as dc_replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from finance_core.retirement import Outlook, month_to_date
from pyggy.ui.charts import Series, TimeChart
from pyggy.ui.charts_retirement import (
    BANK,
    K401,
    MATCH,
    PLAN,
    PROJECTION,
    Key,
    Legend,
    OutlineBox,
    PeerBar,
    PlanActualChart,
    ProgressBar,
    ShareBreakdown,
    compact,
)
from pyggy.ui.pages.common import make_table, plan_extras
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import HoldingsTabs
from pyggy.ui.tab_host import UiState
from pyggy.ui.widgets import Card, Tile, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels import retirement_outlook as ro
from pyggy.viewmodels.investing import HoldingsData, RetirementData
from pyggy.viewmodels.retirement_view import OUTSIDE_PAY
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

HORIZON_YEARS = 60
NARROW = 900  # below this the side-by-side cards stack

TAX_COLORS = {
    "roth": "inv",
    "tax_deferred": "a2",
    "hsa": "heroline",
    "taxable": "spend",
    "other": "takeline",
}
ASSET_COLORS = {
    "us": "inv",
    "intl": "a2",
    "mixed": "heroline",
    "single": "hero",
    "bonds": "spend",
    "cash": "takeline",
    "other": "k401",
    "unlisted": "mask",
}
SCENARIO_COLORS = ("takeline", "inv", "a2")


def plain_summary(
    r: RetirementData, o: Outlook, ov: Any, monthly: Decimal, growth: Decimal, hidden: bool
) -> str:
    """You have {invested} invested and put in about {monthly} a month. At {growth} a year
    you'd reach "enough" ({enough}) in {year}, when you're {age}, est."""
    first = (
        f"You have {fmt.money(r.invested, hidden=hidden)} invested and put in about "
        f"{fmt.money(monthly, hidden=hidden)} a month."
    )
    if o.reach_mid is None:
        second = (
            f"At {growth:.0%} a year you wouldn’t reach “enough” "
            f"({fmt.money(o.enough, hidden=hidden)}) before {r.today.year + HORIZON_YEARS}."
        )
    else:
        year = month_to_date(r.today, o.reach_mid).year
        when = f" when you’re {ov.reach_age}" if ov.reach_age else ""
        second = (
            f"At {growth:.0%} a year you’d reach “enough” ({fmt.money(o.enough, hidden=hidden)}) "
            f"in {year}{when}, est."
        )
    return f"{first} {second}"


def retirement_summary(r: RetirementData, o: Outlook, hidden: bool) -> str:
    """Retirement summary template (canvas note "sr").

    1. You have {progress} of "enough" and could reach it in {year}, est.
       Not reached in 60 years: …and would not reach it before {year} at these settings.
    2. You're investing {savings rate} of your pay and are {amount} {ahead of | behind} plan.
    """
    progress = f"{o.progress:.0%}"
    if o.reach_mid is None:
        first = (
            f"You have {progress} of “enough” and would not reach it before "
            f"{r.today.year + HORIZON_YEARS} at these settings."
        )
    else:
        year = month_to_date(r.today, o.reach_mid).year
        first = f"You have {progress} of “enough” and could reach it in {year}, est."
    second = ""
    if r.rate is not None:
        second = f"You’re investing {r.rate:.0%} of your pay"
        if r.plan_now is not None:
            diff = r.actual_now - r.plan_now
            second += (
                f" and are {fmt.money(abs(diff), hidden=hidden)} "
                f"{'ahead of' if diff >= 0 else 'behind'} plan."
            )
        else:
            second += "."
    return f"{first} {second}".strip()


def _and(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


class ResponsiveRow(QWidget):
    """Cards side by side, stacked when the tab is narrow."""

    def __init__(self, stretches: tuple[int, ...]) -> None:
        super().__init__()
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(8)
        self.stretches = stretches

    def add(self, *widgets: QWidget) -> None:
        for w, s in zip(widgets, self.stretches, strict=True):
            self.box.addWidget(w, s)

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        narrow = self.width() < NARROW
        want = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        if self.box.direction() != want:
            self.box.setDirection(want)
        super().resizeEvent(event)  # type: ignore[arg-type]


class SliderRow(QWidget):
    """A muted title, then the slider with its figure to the right."""

    def __init__(self, title: str, lo: int, hi: int, value: int, step: int) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.title = label(title, muted=True, wrap=True)
        lay.addWidget(self.title)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setValue(value)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(step)
        self.slider.setAccessibleName(title)
        self.figure = label("", "cardFigure")
        self.figure.setMinimumWidth(96)
        self.figure.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.slider, 1)
        row.addWidget(self.figure)
        lay.addLayout(row)


class RetirementPage(HoldingsTabs):
    VIEWS = ("Outlook", "Holdings", "What if", "Income and history")

    def __init__(self, window: MainWindow) -> None:
        self._loading_sliders = False
        self.assistant_whatif: tuple[str, Decimal, Decimal] | None = None
        self.match_yearly = Decimal(0)
        self.bank_yearly = self.k401_yearly = Decimal(0)  # this year's pace, exact
        self.k401_limit: Decimal | None = None
        super().__init__(window)
        self.stack.setCurrentIndex(0)

    def data(self, snapshot: AppSnapshot) -> HoldingsData | None:
        return snapshot.retirement_holdings

    # -- building ---------------------------------------------------------------------------
    def extra_views(self) -> None:
        self.outlook_view = QWidget()
        lay = QVBoxLayout(self.outlook_view)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.whatif_bar = QWidget()
        wb = QHBoxLayout(self.whatif_bar)
        wb.setContentsMargins(0, 0, 0, 0)
        self.whatif_text = label("", wrap=True)
        wb.addWidget(self.whatif_text, 1)
        wb.addWidget(button("Back to your plan", self.clear_whatif))
        self.whatif_bar.hide()
        lay.addWidget(self.whatif_bar)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_invested = Tile("hero", "Invested for the future", lead=True)
        self.t_rate = Tile("butter", "Savings rate")
        self.t_plan = Tile("sky", "Ahead of your plan")
        self.t_progress = Tile("mist", "Progress to “enough”")
        self.progress_meter = ProgressBar()
        self.t_progress.extra.addWidget(self.progress_meter)
        for t in (self.t_invested, self.t_rate, self.t_plan, self.t_progress):
            tiles.addWidget(t, 1)
        lay.addLayout(tiles)

        self.plan_card = Card("Plan vs actual")
        self.plan_card.header.insertWidget(1, tag("hover for details"))
        self.plan_card.header.setStretch(0, 0)
        self.plan_card.header.addStretch(1)
        self.plan_chart = PlanActualChart()
        self.plan_legend = Legend()
        self.plan_note = label("", muted=True, wrap=True)
        self.plan_card.body.addWidget(self.plan_chart)
        self.plan_card.body.addWidget(self.plan_legend)
        self.plan_card.body.addWidget(self.plan_note)
        lay.addWidget(self.plan_card)

        self.peers = Card("Relative to peers")
        self.peers.header.insertWidget(1, tag("hover a bar for the figure"))
        self.peers.header.setStretch(0, 0)
        self.peers.header.addStretch(1)
        self.peer_rows = QVBoxLayout()
        self.peer_rows.setSpacing(6)
        self.peers.body.addLayout(self.peer_rows)
        facts = QHBoxLayout()
        facts.setSpacing(8)
        self.fact_typical = OutlineBox()
        self.fact_milestone = OutlineBox()
        facts.addWidget(self.fact_typical, 1)
        facts.addWidget(self.fact_milestone, 1)
        self.peers.body.addLayout(facts)
        self.peer_note = label("", muted=True, wrap=True)
        self.peers.body.addWidget(self.peer_note)
        lay.addWidget(self.peers)

        outlook_row = ResponsiveRow((3, 2))
        self.outlook_card = Card("Retirement outlook")
        self.outlook_card.header.insertWidget(1, tag("today’s dollars"))
        self.outlook_card.header.setStretch(0, 0)
        self.outlook_card.header.addStretch(1)
        boxes = QHBoxLayout()
        boxes.setSpacing(8)
        self.scenario_boxes = [OutlineBox() for _ in ro.SCENARIO_RATES]
        for box in self.scenario_boxes:
            boxes.addWidget(box, 1)
        self.outlook_card.body.addLayout(boxes)
        self.scenario_chart = TimeChart(210)
        self.scenario_legend = Legend()
        self.scenario_text = label("", wrap=True)
        for w in (self.scenario_chart, self.scenario_legend, self.scenario_text):
            self.outlook_card.body.addWidget(w)

        self.controls = Card("Adjust the outlook")
        self.controls.add_header_widget(button("Reset", self._reset))
        self.s_invested = self._slider("Invested today", 0, 1000, 300, 10)
        self.s_savings = self._slider("Yearly savings to brokerage and IRA", 0, 1000, 120, 10)
        self.s_k401 = self._slider("Yearly 401(k)", 0, 245, 200, 10)
        self.s_years = self._slider("Years from now", 1, 50, 25, 5)
        self.s_spend = self._slider("Yearly spending in retirement", 20, 300, 80, 5)
        self.freed = QCheckBox("Invest what childcare frees up")
        self.freed.setToolTip("Off unless you tick it: Pyggy never assumes freed money is saved.")
        self.freed.setChecked(self.window_ref.pref_bool("invest_freed", False))
        self.freed.toggled.connect(self._freed_changed)
        self.controls.body.addWidget(self.freed)
        self.partner_row = QWidget()
        pr = QHBoxLayout(self.partner_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.addWidget(label("Partner invests a month  $"))
        self.partner_edit = QLineEdit(
            str(self.window_ref.prefs.value("partner_invests", "0") or "0")
        )
        self.partner_edit.setMaximumWidth(100)
        self.partner_edit.editingFinished.connect(self._partner_changed)
        pr.addWidget(self.partner_edit)
        pr.addStretch()
        self.controls.body.addWidget(self.partner_row)
        self.out_text = label("", muted=True, wrap=True)
        self.controls.body.addWidget(self.out_text)
        outlook_row.add(self.outlook_card, self.controls)
        lay.addWidget(outlook_row)

        mix_row = ResponsiveRow((1, 1))
        self.tax_card = Card("By tax treatment")
        self.tax_view = ShareBreakdown()
        self.tax_note = label("", muted=True, wrap=True)
        self.tax_card.body.addWidget(self.tax_view)
        self.tax_card.body.addWidget(self.tax_note)
        self.mix_card = Card("What it’s invested in")
        self.mix_view = ShareBreakdown()
        self.mix_note = label("", muted=True, wrap=True)
        self.mix_card.body.addWidget(self.mix_view)
        self.mix_card.body.addWidget(self.mix_note)
        mix_row.add(self.tax_card, self.mix_card)
        lay.addWidget(mix_row)

        self.limits = Card("Contribution limits")
        self.limits_grid = QGridLayout()
        self.limits_grid.setHorizontalSpacing(24)
        self.limits_grid.setVerticalSpacing(2)
        self.limits.body.addLayout(self.limits_grid)
        self.limits_note = label("", muted=True, wrap=True)
        self.limits.body.addWidget(self.limits_note)
        lay.addWidget(self.limits)

        self.years = Card("What you put in, year by year")
        self.years.add_header_widget(label("Future years at your current pace, est.", muted=True))
        self.years_table = make_table(["Year"])
        self.years.body.addWidget(self.years_table)
        self.years_note = label("", muted=True, wrap=True)
        self.years.body.addWidget(self.years_note)
        lay.addWidget(self.years)
        lay.addStretch()
        self.stack.addWidget(self.outlook_view)

    def _slider(self, title: str, lo: int, hi: int, value: int, step: int) -> QSlider:
        row = SliderRow(title, lo, hi, value, step)
        row.slider.valueChanged.connect(lambda _v: self._render())
        row.slider.setProperty("figure", row.figure)
        row.slider.setProperty("title", row.title)
        self.controls.body.addWidget(row)
        return row.slider

    # -- shared numbers with When to quit ---------------------------------------------------
    def _freed_changed(self, on: bool) -> None:
        self.window_ref.prefs.setValue("invest_freed", on)
        self._render()
        quit_host = self.window_ref.hosts.get("quit")
        if quit_host is not None and quit_host.page is not None and self.snapshot is not None:
            quit_host.page.show_snapshot(self.snapshot, self.ui)

    def _partner_changed(self) -> None:
        text = self.partner_edit.text().replace("$", "").replace(",", "").strip() or "0"
        self.window_ref.prefs.setValue("partner_invests", text)
        self._freed_changed(self.freed.isChecked())

    @staticmethod
    def _set(slider: QSlider, value: int) -> None:
        slider.blockSignals(True)
        slider.setMaximum(max(slider.maximum(), value))
        slider.setValue(value)
        slider.blockSignals(False)

    def apply_shared(self) -> None:
        """When to quit's "Your numbers" are shared with these sliders. Investing a month
        moves the brokerage and IRA savings; the 401(k) and match stay as they are."""
        shared = getattr(self.window_ref, "shared_plan", None) or {}
        if "monthly" in shared:
            yearly = Decimal(shared["monthly"]) * 12
            rest = yearly - self._k401() - self.match_yearly
            self._set(self.s_savings, max(0, int(rest / 100)))
        if "spending" in shared:
            self._set(self.s_spend, int(shared["spending"] / 1000))
        self._render()

    @staticmethod
    def _exact(slider: QSlider, default: Decimal, unit: int) -> Decimal:
        """The slider's amount; the exact default while it hasn't been moved from it."""
        return default if slider.value() == int(default / unit) else Decimal(slider.value() * unit)

    def _savings(self) -> Decimal:
        return self._exact(self.s_savings, self.bank_yearly, 100)

    def _k401(self) -> Decimal:
        return self._exact(self.s_k401, self.k401_yearly, 100)

    def _monthly(self) -> Decimal:
        return ((self._savings() + self._k401() + self.match_yearly) / 12).quantize(Decimal(1))

    def _values(self, r: RetirementData) -> tuple[Decimal, Decimal, Decimal, int]:
        invested = self._exact(self.s_invested, r.invested, 1000)
        monthly = self._monthly()
        spending = Decimal(self.s_spend.value() * 1000)
        years = self.s_years.value()
        if self.snapshot is not None and not self._loading_sliders:
            shared = {}
            if abs(monthly - r.monthly_default) >= 50:
                shared["monthly"] = monthly
            if self.s_spend.value() != int(r.spending_default / 1000):
                shared["spending"] = spending
            self.window_ref.shared_plan = shared  # type: ignore[attr-defined]
        hide = self.ui.hide_amounts
        for slider, value in (
            (self.s_invested, invested),
            (self.s_savings, self._savings()),
            (self.s_k401, self._k401()),
            (self.s_spend, spending),
        ):
            slider.property("figure").setText(fmt.money(value, hidden=hide))
        age = f" · age {r.age + years}" if r.age is not None else ""
        self.s_years.property("figure").setText(f"{years} yrs{age}")
        return invested, monthly, spending, years

    def _pace(self, snap: AppSnapshot) -> tuple[dict[str, Decimal], dict[str, Decimal]]:
        """This year's pace by kind (capped at the IRS limits), and those limits."""
        from pyggy import reference
        from pyggy.viewmodels.retirement_view import annual_pace, limits_for

        r = snap.retirement
        if r is None:
            return {}, {}
        limits = limits_for(snap.profile or {}, reference.tax_years(), r.today)
        return annual_pace(snap.money_in, r.today, limits), limits

    def show_whatif(self, title: str, change: Decimal, more: Decimal) -> None:
        """ "Open in Retirement" from the assistant: every input carried over. Saves nothing."""
        self.assistant_whatif = (title, change, more)
        self.whatif_text.setText(f"What-if from the assistant: {title}. Nothing is saved.")
        self.whatif_bar.show()
        self.stack.setCurrentIndex(0)
        self._render()

    def clear_whatif(self) -> None:
        self.assistant_whatif = None
        self.whatif_bar.hide()
        self._render()

    def _reset(self) -> None:
        snap = self.snapshot
        r = snap.retirement if snap else None
        if snap is None or r is None:
            return
        pace, limits = self._pace(snap)
        self.match_yearly = pace.get("Employer match", Decimal(0))
        bank = sum((pace.get(k, Decimal(0)) for k in OUTSIDE_PAY), Decimal(0))
        k401 = pace.get("401(k)", Decimal(0))
        self.bank_yearly, self.k401_yearly = bank, k401
        self.k401_limit = limits.get("401(k)")
        if self.k401_limit:
            self.s_k401.setMaximum(int(self.k401_limit / 100))
        self.s_invested.setMaximum(max(100, int(r.invested * 2 / 1000)))
        self.s_savings.setMaximum(max(1000, int(bank * 2 / 100)))
        for slider, value in (
            (self.s_invested, int(r.invested / 1000)),
            (self.s_savings, int(bank / 100)),
            (self.s_k401, int(k401 / 100)),
            (self.s_years, ro.default_years(r.age)),
            (self.s_spend, int(r.spending_default / 1000)),
        ):
            self._set(slider, value)
        self.window_ref.shared_plan = {}  # type: ignore[attr-defined]
        self._render()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        first = self.snapshot is None
        self.snapshot, self.ui = snapshot, ui
        if first:
            shared = dict(getattr(self.window_ref, "shared_plan", None) or {})
            self._reset()
            if shared:  # When to quit changed the numbers before this tab was opened
                self.window_ref.shared_plan = shared  # type: ignore[attr-defined]
                self.apply_shared()
        if self.stack.currentIndex() == 0:
            self._render()
        else:
            super().show_snapshot(snapshot, ui)

    # -- rendering --------------------------------------------------------------------------
    def _render(self) -> None:
        snap = self.snapshot
        r = snap.retirement if snap else None
        if snap is None or r is None:
            return
        hide = self.ui.hide_amounts
        self.freed.setVisible(bool(r.freed_childcare))
        self.partner_row.setVisible(r.has_partner)
        invested, monthly, spending, years = self._values(r)
        growth = r.growth_default
        actual_r = r
        r = dc_replace(r, invested=invested)
        if self.assistant_whatif is not None:  # from the assistant: shown, never saved
            _title, change, more = self.assistant_whatif
            r = dc_replace(r, invested=r.invested + change)
            monthly += more
        extras = plan_extras(self.window_ref)
        o = r.outlook(growth, monthly, spending, **extras)
        from pyggy import reference
        from pyggy.viewmodels.retirement_view import build_outlook, limits_for
        from pyggy.viewmodels.whatif import Plan

        plan = Plan(growth, monthly, spending, extras["invest_freed"], extras["partner_monthly"])
        limits = limits_for(snap.profile or {}, reference.tax_years(), r.today)
        per_month = snap.money_in
        ov = build_outlook(r, per_month, plan, r.today, limits=limits)
        self.view_outlook = ov
        self.summary.setText(plain_summary(r, o, ov, monthly, growth, hide))
        positions = ro.invested_positions(snap.holdings.positions if snap.holdings else ())
        tax_rows = ro.by_tax_treatment(positions)
        self._tiles(snap, actual_r, o, ov, spending, tax_rows, hide)

        pva = ro.plan_vs_actual(dc_replace(r, invested=actual_r.invested), per_month, o, r.today)
        self._plan_chart(pva, hide)
        self._peers(snap, actual_r, hide)
        self._scenarios(r, invested, monthly, spending, years, extras, hide)
        self._mix(positions, tax_rows, hide)
        self._limits(snap, hide)
        self._years_outlook(ov, hide)

    def _year(self, r: RetirementData, m: int | None) -> str:
        if m is None:
            return f"after {r.today.year + HORIZON_YEARS}"
        return str(month_to_date(r.today, m).year)

    def _tiles(
        self,
        snap: AppSnapshot,
        r: RetirementData,
        o: Outlook,
        ov: Any,
        spending: Decimal,
        tax_rows: list[ro.ShareRow],
        hide: bool,
    ) -> None:
        when = fmt.when_short(r.invested_as_of, snap.generated_at, comma=True)
        keys = {row.key for row in tax_rows}
        kinds = []
        if keys & {"roth", "tax_deferred"}:
            kinds.append("retirement")
        if "hsa" in keys:
            kinds.append("HSA")
        if "taxable" in keys:
            kinds.append("brokerage")
        what = _and(kinds) + " accounts" if kinds else "Your investment accounts"
        self.t_invested.set(
            fmt.money(r.invested, hidden=hide),
            what[:1].upper() + what[1:] + (f" · {when}" if when else ""),
            "",  # the time goes in the line underneath, so four tiles fit at 1100 wide
            hidden=hide,
        )

        sr = ro.savings_rate(snap.money.months, r.today, snap.money_in) if snap.money else None
        if sr is None:
            self.t_rate.title.setText("Savings rate")
            self.t_rate.set_empty(True, "Shows once Pyggy has seen pay this year")
        else:
            self.t_rate.title.setText(f"{sr.year} savings rate")
            seen = "" if sr.months >= r.today.month else f" · {sr.months} months with pay"
            self.t_rate.set(
                f"≈{sr.rate:.0%}", f"Of take-home pay + 401(k){seen}", "", estimate=True
            )

        if r.plan_now is not None:
            diff = r.actual_now - r.plan_now
            self.t_plan.title.setText("Ahead of your plan" if diff >= 0 else "Behind your plan")
            sign = "+" if diff >= 0 else "−"
            self.t_plan.set(
                f"{sign}{compact(abs(diff))}",
                f"Plan said {fmt.money(r.plan_now, hidden=hide)} by {r.today:%b %Y} "
                f"(net worth {fmt.money(r.actual_now, hidden=hide)})",
                "",
                hidden=hide,
            )
        else:
            self.t_plan.title.setText("Reach “enough”")
            age = f"at age {ov.reach_age}, " if ov.reach_age else ""
            self.t_plan.set(
                self._year(r, o.reach_mid),
                f"{age}at {r.growth_default:.0%} growth; "
                f"{self._year(r, o.reach_high)} to {self._year(r, o.reach_low)} at 9% to 5%",
                "",
                estimate=True,
            )

        self.t_progress.set(
            f"{r.invested / o.enough if o.enough else 0:.0%}",
            f"{fmt.money(r.invested, hidden=hide)} of {compact(o.enough)} "
            f"({o.enough / spending:.0f}× {compact(spending)}/yr)",
            "",
            hidden=hide,
        )
        share = float(r.invested / o.enough) if o.enough else 0.0
        self.progress_meter.set_share(share, hide)

    def _plan_chart(self, pva: ro.PlanVsActual, hide: bool) -> None:
        self.plan_chart.set_data(pva, hide)
        keys = [
            Key("inv", "Actual"),
            Key(PROJECTION, f"Projection, {pva.rate:.0%}/yr (band 5–9%)", "dotted"),
        ]
        if any(v is not None for v in pva.plan):
            keys.append(Key(PLAN, "Your original plan (net worth)", "dashed"))
        keys += [
            Key(BANK, "From the bank", "box"),
            Key(K401, "401(k), est.", "outline"),
            Key(MATCH, "Employer match, est.", "box"),
        ]
        self.plan_legend.set_keys(keys)
        thin = sum(1 for v in pva.actual if v is not None) < 3
        self.plan_note.setText(
            "Invested is the total in these accounts at each month’s end; the dot is today. "
            "The projection keeps your current pace (see Adjust the outlook) and is in dollars of "
            "each year. 401(k) and match amounts come from your pay settings, so they’re "
            "estimates."
            + (" Pyggy shows more history here as your accounts send it." if thin else "")
        )

    def _peers(self, snap: AppSnapshot, r: RetirementData, hide: bool) -> None:
        from pyggy import reference

        while self.peer_rows.count():
            item = self.peer_rows.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
        p = ro.peers(r.actual_now, r.age, reference.scf_peers())
        self.peers.setVisible(p is not None or r.age is None)
        if p is None:
            self.fact_typical.hide()
            self.fact_milestone.hide()
            self.peer_note.setText(
                "Add your birth year in Profile to compare with people your age."
            )
            return
        for i, row in enumerate(p.rows):
            block = QWidget()
            bl = QVBoxLayout(block)
            bl.setContentsMargins(0, 4 if i else 0, 0, 0)
            bl.setSpacing(2)
            head = QHBoxLayout()
            head.addWidget(label(row.title), 1)
            figure = label(compact(row.value) if not hide else "••••")
            figure.setStyleSheet("font-weight: 600;")
            head.addWidget(figure)
            head.addWidget(label(f"· {row.verdict}", muted=True))
            bl.addLayout(head)
            bar = PeerBar()
            bar.set_data(
                [(t.label, t.value) for t in row.ticks], row.value, ro.peer_scale(row), hide
            )
            bar.setToolTip(
                ""
                if hide
                else f"{fmt.money(row.value)}: {row.percentile_text}<br>"
                + "<br>".join(f"{t.label}: {fmt.money(t.value)}" for t in row.ticks)
            )
            bl.addWidget(bar)
            self.peer_rows.addWidget(block)
        self.fact_typical.show()
        self.fact_milestone.show()
        times = f"{p.times_median:.1f}×" if p.times_median is not None and not hide else "–"
        self.fact_typical.set(
            "You vs. the typical household",
            times,
            f"Median net worth for {p.band} is {fmt.money(p.median)}",
        )
        if p.at_milestone is not None:
            amount, text = p.at_milestone
            self.fact_milestone.set(
                f"At {compact(amount)} you’d be",
                text[:1].upper() + text[1:],
                f"among {p.band}",
            )
        self.peer_note.setText(
            f"U.S. households by the age of the head of the household, from the Federal Reserve’s "
            f"{p.survey_year} Survey of Consumer Finances. "
            "Your figure is the whole household’s net worth, as on Finances. Pyggy has no survey "
            "figures for 401(k) balances or savings rates, so those aren’t compared. Bars use a "
            "log scale so very different amounts fit on one line."
        )

    def _scenarios(
        self,
        r: RetirementData,
        invested: Decimal,
        monthly: Decimal,
        spending: Decimal,
        years: int,
        extras: dict[str, Any],
        hide: bool,
    ) -> None:
        sc = ro.scenarios(r, r.invested, monthly, spending, years, **extras)
        for box, s in zip(self.scenario_boxes, sc.scenarios, strict=True):
            box.set(
                f"{s.name} · {s.rate:.0%}",
                fmt.money(s.value, hidden=hide) if hide else compact(s.value),
                "" if hide else f"≈{compact(s.income)}/yr income",
            )
        n = years + 1
        series = [
            Series([float(v) for v in s.path], color, width=2.2, label=f"{s.rate:.0%}", fill=False)
            for s, color in zip(sc.scenarios, SCENARIO_COLORS, strict=True)
        ]
        step = max(1, years // 5)
        labels = {}
        for i in range(0, n, step):
            if n - 1 - i >= step / 2 or i == n - 1:
                labels[i] = str(sc.age_now + i) if sc.age_now is not None else str(r.today.year + i)
        labels[n - 1] = (
            str(sc.age_now + years) if sc.age_now is not None else str(r.today.year + years)
        )
        tips = []
        for i in range(n):
            title = f"Age {sc.age_now + i}" if sc.age_now is not None else str(r.today.year + i)
            tips.append(
                (
                    title,
                    [(f"At {s.rate:.0%}", fmt.money(s.path[i], hidden=hide)) for s in sc.scenarios],
                )
            )
        self.scenario_chart.set_data(
            n,
            series,
            target=(float(sc.enough), f"{sc.multiple:.0f}× spending, {compact(sc.enough)}"),
            x_labels=labels,
            tips=tips,
            hidden=hide,
        )
        self.scenario_legend.set_keys(
            [Key(c, f"{s.rate:.0%}") for s, c in zip(sc.scenarios, SCENARIO_COLORS, strict=True)]
            + [Key("ink", f"{sc.multiple:.0f}× spending", "dashed")]
        )
        mid = sc.scenarios[1]
        others = f"{sc.reach_text(sc.scenarios[2], r.today)} at 7%, "
        others += f"{sc.reach_text(sc.scenarios[0], r.today)} at 3%"
        enough = fmt.money(sc.enough, hidden=hide)
        if mid.reach_years is None:
            text = (
                f"At this pace you wouldn’t reach {sc.multiple:.0f}× your spending ({enough}) "
                f"within 60 years at 5% ({others})."
            )
        elif mid.reach_years == 0:
            text = f"You already have {sc.multiple:.0f}× your spending ({enough})."
        else:
            where = "around " + sc.reach_text(mid, r.today)
            text = (
                f"At this pace you’d reach {sc.multiple:.0f}× your spending ({enough}) {where} "
                f"at 5% ({others})."
            )
        self.scenario_text.setText(text)
        limit = (
            f"; this year’s 401(k) limit is {fmt.money(self.k401_limit)}" if self.k401_limit else ""
        )
        match = (
            f" Plus {fmt.money(self.match_yearly, hidden=hide)} a year of employer match, est."
            if self.match_yearly
            else ""
        )
        self.s_k401.property("title").setText(f"Yearly 401(k){limit}")
        self.out_text.setText(
            "Growth here is after inflation, so results are in today’s dollars. Income uses a 4% "
            f"yearly withdrawal, a common rule of thumb.{match}"
            + "".join(f" {n}" for n in (r.household_note, r.enough_note) if n)
        )

    def _mix(
        self,
        positions: list[Any],
        tax_rows: list[ro.ShareRow],
        hide: bool,
    ) -> None:
        self.tax_view.set_rows(
            [(TAX_COLORS.get(row.key, "takeline"), row.label, row.value) for row in tax_rows], hide
        )
        self.tax_note.setText(
            "Roth money comes out tax-free in retirement; pre-tax money is taxed when it’s taken "
            "out; a taxable brokerage can be reached at any age, with tax on gains."
        )
        rows = ro.by_asset(positions)
        self.mix_view.set_rows(
            [(ASSET_COLORS.get(row.key, "takeline"), row.label, row.value) for row in rows], hide
        )
        note = "From the holdings your accounts report, sorted by each fund’s name and type."
        if any(row.key == "mixed" for row in rows):
            note += (
                " Target-date funds hold both stocks and bonds, shifting toward bonds over time."
            )
        if any(row.key == "unlisted" for row in rows):
            note += " Accounts that only share a balance can’t be split."
        self.mix_note.setText(note)

    def _limits(self, snap: AppSnapshot, hide: bool) -> None:
        while self.limits_grid.count():
            item = self.limits_grid.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
        trackers = list(snap.planner.trackers) if snap.planner else []
        self.limits.setVisible(bool(trackers))
        year = snap.generated_at.astimezone().year
        self.limits.set_title(f"{year} contribution limits")
        for col, t in enumerate(trackers[:4]):
            used = t.used + t.planned
            self.limits_grid.addWidget(label(t.name, name="cardTitle"), 0, col)
            if t.limit:
                text = f"{fmt.money(used, hidden=hide)} of {fmt.money(t.limit)}"
                status = (
                    "Full ✓"
                    if used >= t.limit
                    else f"{used / t.limit:.0%} · {fmt.money(t.limit - used, hidden=hide)} left"
                )
            else:
                text, status = fmt.money(used, hidden=hide), ""
            self.limits_grid.addWidget(label(text), 1, col)
            meter = ProgressBar()
            meter.set_share(float(used / t.limit) if t.limit else 0.0, hide)
            self.limits_grid.addWidget(meter, 2, col)
            self.limits_grid.addWidget(label(status, muted=True), 3, col)
        self.limits_note.setText(
            "Counting paychecks still to come this year. Limits are the IRS’s for your age."
        )

    def _years_outlook(self, ov: Any, hide: bool) -> None:
        from pyggy.viewmodels.retirement_view import kinds_in

        # Past years, this year and the next five: further out, every row is the same
        future = [y for y in ov.years if y.kind == "future"][:5]
        rows = [y for y in ov.years if y.kind != "future"] + future
        kinds = kinds_in(rows)
        names = {
            "401(k)": "401(k), from pay",
            "Employer match": "Employer match",
            "IRA": "IRA, from bank",
            "Brokerage": "Brokerage, from bank",
            "Other": "Other",
        }
        headers = ["Year", "Age", *[names.get(k, k) for k in kinds], "Total", "At year end"]
        self.years_table.setColumnCount(len(headers))
        self.years_table.setHorizontalHeaderLabels(headers)
        self.years_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            tag_text = {"past": "", "now": " so far + rest of year", "future": ""}[row.kind]
            cells = [
                f"{row.year}{' (now)' if row.kind == 'now' else ''}",
                str(row.age) if row.age is not None else "–",
                *[fmt.money(row.by_kind.get(k, Decimal(0)), hidden=hide) for k in kinds],
                fmt.money(row.total, hidden=hide) + (" est." if row.kind != "past" else ""),
                fmt.money(row.year_end, hidden=hide) + " est." if row.year_end is not None else "–",
            ]
            for c, text in enumerate(cells):
                item = _item(text, c > 1)
                if row.kind == "future":
                    item.setForeground(self.palette().placeholderText())
                if tag_text and c == 0:
                    item.setToolTip(
                        "What’s gone in so far this year, plus the rest of the year at your "
                        "current pace"
                    )
                self.years_table.setItem(i, c, item)
        _fit(self.years_table, len(rows))
        self.years_note.setText(
            "Past years are what went in. The 401(k) and match come out of your pay before it "
            "reaches the bank. IRA and brokerage money comes from your bank: a transfer for "
            "exactly that year’s IRA limit counts as your IRA, and the rest of what went to "
            "brokerages counts as brokerage. When an account reports its own deposits, Pyggy "
            "uses whichever figure is larger, so nothing counts twice. Future years keep this "
            "year’s pace in today’s money, never past the IRS limits. “At year end” includes "
            "growth."
        )
