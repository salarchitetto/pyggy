"""Retirement tab: Outlook plus the shared Holdings, What if, Income and history views."""

from __future__ import annotations

from dataclasses import replace as dc_replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QSlider, QVBoxLayout, QWidget

from finance_core.dates import Month
from finance_core.retirement import Outlook, month_to_date
from pyggy.ui.charts import Band, BarStrip, Series, TimeChart
from pyggy.ui.pages.common import make_table, plan_extras
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import HoldingsTabs
from pyggy.ui.tab_host import UiState
from pyggy.ui.widgets import Card, SegmentedSwitch, Tile, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.investing import HoldingsData, RetirementData
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

HORIZON_YEARS = 60


def _gross(profile: Any) -> Decimal | None:
    try:
        g = Decimal(str((profile or {}).get("gross_income") or ""))
    except ArithmeticError:
        return None
    return g if g > 0 else None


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


class RetirementPage(HoldingsTabs):
    VIEWS = ("Outlook", "Holdings", "What if", "Income and history")

    def __init__(self, window: MainWindow) -> None:
        self.growth = self.monthly = self.spending = None
        self._loading_sliders = False
        self.assistant_whatif: tuple[str, Decimal, Decimal] | None = None
        super().__init__(window)
        self.stack.setCurrentIndex(0)

    def data(self, snapshot: AppSnapshot) -> HoldingsData | None:
        return snapshot.retirement_holdings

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
        self.t_reach = Tile("hero", "Reach “enough”", lead=True)
        self.t_prog = Tile("butter", "Invested")
        self.t_rate = Tile("sky", "Each month")
        self.t_plan = Tile("mist", "Limits this year")
        for t, s in ((self.t_reach, 13), (self.t_prog, 10), (self.t_rate, 10), (self.t_plan, 10)):
            tiles.addWidget(t, s)
        lay.addLayout(tiles)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.chart_card = Card("Where you’re heading")
        self.horizon = SegmentedSwitch(["To 2028", "To 2056"])  # kept for older code paths
        self.horizon.hide()
        self.chart_card.add_header_widget(label("Invested, in today’s money, est.", muted=True))
        self.chart = TimeChart(250)
        self.bars = BarStrip(70)
        self.bars.value_label = "Put in"
        self.chart_card.body.addWidget(self.chart)
        self.chart_card.body.addWidget(label("What you put in each year", name="cardTitle"))
        self.chart_card.body.addWidget(self.bars)
        self.chart_note = label("", muted=True, wrap=True)
        self.chart_card.body.addWidget(self.chart_note)

        self.controls = Card("Outlook")
        self.controls.add_header_widget(button("Reset", self._reset))
        self.s_growth = self._slider("Growth a year", 50, 90, 70)
        self.s_monthly = self._slider("Investing a month", 0, 200, 30)
        self.s_spend = self._slider("Yearly spending when retired", 20, 300, 80)
        self.home = QCheckBox("Include buying a home (from the Buy a home tab)")
        self.home.setEnabled(False)
        self.home.setToolTip("Set up a home on the Buy a home tab first.")
        self.controls.body.addWidget(self.home)
        self.freed = QCheckBox("Invest what childcare frees up")
        self.freed.setToolTip("Off unless you tick it: Pyggy never assumes freed money is saved.")
        self.freed.setChecked(self.window_ref.pref_bool("invest_freed", False))
        self.freed.toggled.connect(self._freed_changed)
        self.controls.body.addWidget(self.freed)
        from PySide6.QtWidgets import QLineEdit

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
        self.out_text = label("", wrap=True)
        self.controls.body.addWidget(self.out_text)
        row.addWidget(self.chart_card, 2)
        row.addWidget(self.controls, 1)
        lay.addLayout(row)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.peers = Card("Compared with peers")
        self.peer_grid = QGridLayout()
        self.peers.body.addLayout(self.peer_grid)
        self.peer_note = label("", muted=True, wrap=True)
        self.peers.body.addWidget(self.peer_note)
        self.miles = Card("Milestones")
        self.miles_table = make_table(["Invested", "At 5%", "Your rate", "At 9%"])
        self.miles.body.addWidget(self.miles_table)
        self.miles.body.addWidget(
            label("Year you’d pass each amount, in today’s dollars.", muted=True, wrap=True)
        )
        self.years = Card("What you put in, year by year")
        self.years.add_header_widget(label("Future years at your current pace, est.", muted=True))
        self.years_table = make_table(["Year"])
        self.years.body.addWidget(self.years_table)
        self.years_note = label("", muted=True, wrap=True)
        self.years.body.addWidget(self.years_note)
        lay.addWidget(self.years)
        for w in (self.peers, self.miles):
            bottom.addWidget(w, 1)
        lay.addLayout(bottom)
        lay.addStretch()
        self.stack.addWidget(self.outlook_view)

    def _slider(self, title: str, lo: int, hi: int, value: int) -> QSlider:
        row = QVBoxLayout()
        head = QHBoxLayout()
        head.addWidget(label(title, muted=True))
        figure = label("", "cardFigure")
        head.addStretch()
        head.addWidget(figure)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        slider.setValue(value)
        slider.setAccessibleName(title)
        slider.valueChanged.connect(lambda _v: self._render())
        slider.setProperty("figure", figure)
        row.addLayout(head)
        row.addWidget(slider)
        self.controls.body.addLayout(row)
        return slider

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

    def apply_shared(self) -> None:
        """When to quit's "Your numbers" are shared with these sliders."""
        shared = getattr(self.window_ref, "shared_plan", None) or {}
        if "monthly" in shared:
            self.s_monthly.setValue(int(shared["monthly"] / 100))
        if "spending" in shared:
            self.s_spend.setValue(int(shared["spending"] / 1000))

    def _values(self, r: RetirementData) -> tuple[Decimal, Decimal, Decimal]:
        growth = Decimal(self.s_growth.value()) / 1000
        monthly = Decimal(self.s_monthly.value() * 100)
        spending = Decimal(self.s_spend.value() * 1000)
        if self.snapshot is not None and not self._loading_sliders:
            shared = {}
            if self.s_monthly.value() != int(r.monthly_default / 100):
                shared["monthly"] = monthly
            if self.s_spend.value() != int(r.spending_default / 1000):
                shared["spending"] = spending
            self.window_ref.shared_plan = shared  # type: ignore[attr-defined]
        self.s_growth.property("figure").setText(f"{growth:.1%}")
        self.s_monthly.property("figure").setText(fmt.money(monthly, hidden=self.ui.hide_amounts))
        self.s_spend.property("figure").setText(fmt.money(spending, hidden=self.ui.hide_amounts))
        return growth, monthly, spending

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
        r = self.snapshot.retirement if self.snapshot else None
        if r is None:
            return
        for slider, value in (
            (self.s_growth, int(r.growth_default * 1000)),
            (self.s_monthly, int(r.monthly_default / 100)),
            (self.s_spend, int(r.spending_default / 1000)),
        ):
            slider.blockSignals(True)
            slider.setMaximum(max(slider.maximum(), value))
            slider.setValue(value)
            slider.blockSignals(False)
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

    def _render(self) -> None:
        snap = self.snapshot
        r = snap.retirement if snap else None
        if snap is None or r is None:
            return
        hide = self.ui.hide_amounts
        self.freed.setVisible(bool(r.freed_childcare))
        self.partner_row.setVisible(r.has_partner)
        growth, monthly, spending = self._values(r)
        if self.assistant_whatif is not None:  # from the assistant: shown, never saved
            _title, change, more = self.assistant_whatif
            r = dc_replace(r, invested=r.invested + change)
            monthly += more
        extras = plan_extras(self.window_ref)
        o = r.outlook(growth, monthly, spending, **extras)
        from pyggy.viewmodels.retirement_view import build_outlook
        from pyggy.viewmodels.whatif import Plan

        plan = Plan(growth, monthly, spending, extras["invest_freed"], extras["partner_monthly"])
        accounts = {a.account.id: a.account for a in snap.accounts}
        months = list(snap.money.invested.months) if snap.money else []
        from pyggy import reference
        from pyggy.viewmodels.retirement_view import checking_to_investments, limits_for

        limits = limits_for(snap.profile or {}, reference.tax_years(), r.today)
        self.view_outlook = ov = build_outlook(
            r,
            months,
            accounts,
            plan,
            r.today,
            limits=limits,
            from_checking=checking_to_investments(snap.money),
        )
        self.summary.setText(plain_summary(r, o, ov, monthly, growth, hide))
        when = fmt.when_short(r.invested_as_of, snap.generated_at, comma=True)

        def year(m: int | None) -> str:
            return (
                "after " + str(r.today.year + HORIZON_YEARS)
                if m is None
                else str(month_to_date(r.today, m).year)
            )

        self.t_reach.set(
            year(o.reach_mid),
            (f"at age {ov.reach_age} · " if ov.reach_age else "")
            + f"{year(o.reach_high)} to {year(o.reach_low)} at 9% to 5% growth",
            when,
            estimate=True,
        )
        self.t_prog.set(
            fmt.money(r.invested, hidden=hide),
            f"{o.progress:.0%} of “enough”, {fmt.money(o.enough, hidden=hide)}",
            when,
            hidden=hide,
        )
        ordered = [k for k, v in sorted(ov.pace.by_kind.items(), key=lambda kv: -kv[1]) if v]
        names = (
            ", ".join(ordered[:-1])
            + (" and " if len(ordered) > 1 else "")
            + (ordered[-1] if ordered else "")
        )
        gross = _gross(snap.profile)
        line = (
            f"{monthly * 12 / gross:.0%} of your pay before tax"
            if gross
            else f"into {len(ordered)} kinds of account"
        )
        self.t_rate.set(
            fmt.money(monthly, hidden=hide),
            line if ordered else "Nothing seen going in yet",
            when,
            estimate=True,
            hidden=hide,
            tooltip=""
            if hide
            else f"Into {names}:<br>"
            + "<br>".join(f"{k}: {fmt.money(v)} a month" for k, v in ov.pace.by_kind.items() if v),
        )
        trackers = list(snap.planner.trackers) if snap.planner else []
        if trackers:
            parts = []
            for t in trackers[:2]:
                used = t.used + t.planned
                if t.limit and used >= t.limit:
                    status = "reached ✓"
                elif t.limit:
                    status = f"{used / t.limit:.0%}"
                else:
                    status = "–"
                parts.append(f"{t.name} {status}")
            done = sum(1 for t in trackers[:2] if t.limit and t.used + t.planned >= t.limit)
            self.t_plan.set(
                f"{done} of {len(parts)} full",
                " · ".join(parts) + " (counting paychecks still to come)",
                when,
            )
        else:
            self.t_plan.set_empty(True, "Limits show once Pyggy knows your age and pay")
        self._chart_outlook(ov, hide)
        reach = o.reach_mid
        self.out_text.setText(
            f"“Enough” is 25 times that: {fmt.money(o.enough, hidden=hide)}.\n"
            f"You would reach it in {year(reach)}.\n"
            f"In today’s dollars, with {r.inflation:.1%} inflation."
            + "".join(f"\n{n}" for n in (r.household_note, r.enough_note) if n)
        )
        self._peers(r, hide)
        self._milestones(r, o, hide)
        self._years_outlook(ov, hide)

    def _chart_outlook(self, ov: Any, hide: bool) -> None:
        """Where you're heading: invested at the start of each year, today's money, with the
        5% to 9% range and the "enough" line; under it, what goes in each year."""
        ys = ov.path_years
        n = len(ys)
        mid = [float(v) for v in ov.path_mid]
        labels: dict[int, str] = {}
        step = max(1, n // 6)
        for i, y in enumerate(ys):
            if i % step == 0 and (n - 1 - i >= step // 2 or i == n - 1):
                age = ov.years[0].age if ov.years else None
                a = (age + (y - ys[0])) if age is not None else None
                labels[i] = f"{y}" + (f" ({a})" if a is not None else "")
        tips = []
        for i, y in enumerate(ys):
            tips.append(
                (
                    str(y),
                    [
                        ("Invested, est.", fmt.money(ov.path_mid[i], hidden=hide)),
                        (
                            "At 5% to 9%",
                            f"{fmt.money(ov.path_low[i], hidden=hide)} to "
                            f"{fmt.money(ov.path_high[i], hidden=hide)}",
                        ),
                    ],
                )
            )
        self.chart.set_data(
            n,
            [Series(mid, "inv", width=2.5, label="Invested, est.", fill=False)],
            [Band([float(v) for v in ov.path_low], [float(v) for v in ov.path_high], "sky")],
            now_index=0,
            target=(float(ov.enough), f"“Enough”, {fmt.money(ov.enough, hidden=hide)}"),
            x_labels=labels,
            tips=tips,
            hidden=hide,
        )
        rows = list(ov.years)
        self.bars.set_values(
            [(float(r.total), r.kind == "future") for r in rows],
            hide,
            [f"’{str(r.year)[2:]}" for r in rows],
        )
        self.chart_note.setText(
            "The line is what you’d have at each age if you keep investing at today’s pace, "
            "growing at your chosen rate; the pale band is 5% to 9% growth. Bars: what you put "
            "in each year. Solid bars happened, outlined bars are your current pace. "
            + " ".join(ov.notes)
        )

    def _years_outlook(self, ov: Any, hide: bool) -> None:
        from pyggy.viewmodels.retirement_view import kinds_in

        rows = list(ov.years)
        kinds = kinds_in(rows)
        headers = ["Year", "Age", *kinds, "Total put in", "Invested at year end"]
        self.years_table.setColumnCount(len(headers))
        self.years_table.setHorizontalHeaderLabels(headers)
        self.years_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            tag = {"past": "", "now": " so far + rest of year", "future": ""}[row.kind]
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
                if tag and c == 0:
                    item.setToolTip(
                        "What’s gone in so far this year, plus the rest of the year at your "
                        "current pace"
                    )
                self.years_table.setItem(i, c, item)
        _fit(self.years_table, len(rows))
        self.years_note.setText(
            "Past years are what actually went in: deposits and buys Plaid reports, and 401(k) "
            "money from your pay. Future years keep today’s pace, split across accounts the same "
            "way, in today’s money. “Invested at year end” includes growth."
        )

    def _chart(self, r: RetirementData, o: Outlook, hide: bool) -> None:
        far = self.horizon.current() == 1
        history = list(r.actual_history)
        if far:
            past_years = sorted({d.year for d, _v in history})
            past = [next(v for d, v in reversed(history) if d.year == y) for y in past_years]
            n_future = 2056 - r.today.year
            n = len(past) + n_future
            actual = [float(v) for v in past] + [None] * n_future
            mid = [None] * (len(past) - 1) + [
                float(o.mid.real[min(y * 12, 720)]) for y in range(n_future + 1)
            ]
            low = [None] * (len(past) - 1) + [
                float(o.low.real[min(y * 12, 720)]) for y in range(n_future + 1)
            ]
            high = [None] * (len(past) - 1) + [
                float(o.high.real[min(y * 12, 720)]) for y in range(n_future + 1)
            ]
            labels = {i: str(past_years[0] + i) for i in range(0, n, 5)} if past_years else {}
            now = len(past) - 1
            bars = [(float(v), False) for _m, v in r.monthly_history[-len(past) :]][: len(past)]
            bars += [(float(o.mid.monthly[min(y * 12, 720)]), True) for y in range(1, n_future + 1)]
            tips: list[tuple[str, list[tuple[str, str]]]] = [
                (str(past_years[0] + i) if past_years else "", []) for i in range(n)
            ]
        else:
            n_future = 24
            n = len(history) + n_future
            actual = [float(v) for _d, v in history] + [None] * n_future
            pad = [None] * (len(history) - 1)
            mid = pad + [float(o.mid.nominal[m]) for m in range(n_future + 1)]
            low = pad + [float(o.low.nominal[m]) for m in range(n_future + 1)]
            high = pad + [float(o.high.nominal[m]) for m in range(n_future + 1)]
            start = Month.of(history[0][0]) if history else Month.of(r.today)
            labels = {i: f"{start.shift(i).first_day:%b %Y}" for i in range(0, n, 6)}
            now = len(history) - 1
            bars = [(float(v), False) for _m, v in r.monthly_history] + [
                (float(o.mid.monthly[m]), True) for m in range(1, n_future + 1)
            ]
            tips = []
            for i in range(n):
                rows = []
                if i < len(history):
                    rows.append(("Actual", fmt.money(history[i][1], cents=True)))
                if mid[i] is not None:
                    rows += [
                        ("At 5%", fmt.money(Decimal(str(low[i])))),
                        (f"At {o.mid.rate:.1%}", fmt.money(Decimal(str(mid[i])))),
                        ("At 9%", fmt.money(Decimal(str(high[i])))),
                    ]
                tips.append((f"{start.shift(i).first_day:%b %Y}", rows))
        plan = self._plan_series(r, far, n)
        series = [Series(actual, "inv", label="Actual"), Series(mid, "inv", "dotted")]
        if plan:
            series.insert(0, Series(plan, "takeline", "dashed", label="Plan"))
        self.chart.set_data(
            n,
            series,
            [Band(low, high, "k401")],
            now_index=now,
            target=(float(o.enough), f"Enough, {fmt.money(o.enough)}") if far else None,
            x_labels=labels,
            tips=tips,
            hidden=hide,
        )
        self.bars.value_label = "Money in"
        self.bars.set_values(
            bars[:n], hide, [f"{start.shift(i).first_day:%b %Y}" for i in range(n)]
        )
        self.chart_note.setText(
            "Solid is real, dashed is your plan, dotted is an estimate; the pale band is 5% to "
            f"9% growth. {'In today’s dollars.' if far else 'In dollars of each month.'} "
            "Outlined bars are planned."
        )

    def _plan_series(self, r: RetirementData, far: bool, n: int) -> list[float | None]:
        points = [(d, p) for d, _a, p in r.plan_points if p is not None]
        if not points or far:
            return []
        start = Month.of(r.actual_history[0][0]) if r.actual_history else Month.of(r.today)
        values: list[float | None] = []
        for i in range(n):
            day = start.shift(i).last_day
            before = [(d, p) for d, p in points if d <= day]
            after = [(d, p) for d, p in points if d >= day]
            if before and after:
                (d0, p0), (d1, p1) = before[-1], after[0]
                share = (day - d0).days / ((d1 - d0).days or 1)
                values.append(float(p0 + (p1 - p0) * Decimal(str(share))))
            else:
                values.append(None)
        return values

    def _peers(self, r: RetirementData, hide: bool) -> None:
        while self.peer_grid.count():
            item = self.peer_grid.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
        for i, p in enumerate(r.peers):
            self.peer_grid.addWidget(label(p.label, name="cardTitle"), i * 2, 0)
            self.peer_grid.addWidget(label(fmt.money(p.value, hidden=hide), "cardFigure"), i * 2, 1)
            self.peer_grid.addWidget(label(p.rank_text), i * 2, 2)
            self.peer_grid.addWidget(
                label(
                    f"Middle half {fmt.money(p.p25)} to {fmt.money(p.p75)} · median "
                    f"{fmt.money(p.median)}",
                    muted=True,
                ),
                i * 2 + 1,
                0,
                1,
                3,
            )
        self.peer_note.setText(
            r.peer_note or "Add your birth year in Profile to compare with people your age."
        )

    def _milestones(self, r: RetirementData, o: Outlook, hide: bool) -> None:
        amounts, rows = r.milestones(o)
        self.miles_table.setHorizontalHeaderLabels(
            ["Invested", "At 5%", f"At {o.mid.rate:.1%}", "At 9%"]
        )
        self.miles_table.setRowCount(len(amounts))
        for i, (amount, years) in enumerate(zip(amounts, rows, strict=True)):
            name = fmt.money(amount, hidden=hide) + (", enough" if i == len(amounts) - 1 else "")
            cells = [name] + [str(y) if y else "–" for y in years]
            for c, text in enumerate(cells):
                self.miles_table.setItem(i, c, _item(text, c > 0))
        _fit(self.miles_table, len(amounts))

    def _years(self, r: RetirementData, hide: bool) -> None:
        rows = r.years
        self.years_table.setRowCount(len(rows))
        for i, y in enumerate(rows):
            for c, text in enumerate(
                [
                    str(y.year),
                    fmt.thousands(y.invested, hidden=hide),
                    fmt.signed_thousands(y.growth, hidden=hide, cents=False),
                    fmt.thousands(y.year_end, hidden=hide),
                ]
            ):
                self.years_table.setItem(i, c, _item(text, c > 0))
        _fit(self.years_table, len(rows))
