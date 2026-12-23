"""Money invested by month (canvas "Invested"). Opened from Investments.

Summary: You've invested {amount} in {year}, counting your employer's match. {Month} was the
biggest month, at {amount}. The same totals feed Finances (without the 401(k)), Retirement
and Your profile.
"""

from __future__ import annotations

import calendar
from decimal import Decimal
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QHBoxLayout

from pyggy.ui.charts import BarStrip
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, SegmentedSwitch, Summary, Tile, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.retirement_view import by_kind, invested_rows, invested_years
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

ZERO = Decimal(0)


class InvestedPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.ui = UiState()
        self.years: list[int] = []
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_all = Tile("hero", "Invested", lead=True)
        self.t_you = Tile("butter", "From your pay")
        self.t_match = Tile("sky", "Employer match")
        self.t_div = Tile("mist", "Dividends put back in")
        for t, stretch in (
            (self.t_all, 13),
            (self.t_you, 10),
            (self.t_match, 10),
            (self.t_div, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        self.months = Card("Month by month")
        self.year_switch = SegmentedSwitch(["This year"])
        self.year_switch.changed.connect(lambda _i: self._render())
        self.months.add_header_widget(self.year_switch)
        self.bars = BarStrip(150)
        self.months.body.addWidget(self.bars)
        self.month_table = make_table(["Month", "From you", "Match", "Total", "Dividends back in"])
        self.months.body.addWidget(self.month_table)
        lay.addWidget(self.months)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.by_account = Card("By kind of account")
        self.acct_table = make_table(["Kind", "From you", "Match", "New money", "Share"])
        self.by_account.body.addWidget(self.acct_table)
        self.counts = Card("What counts")
        self.counts_text = label("", wrap=True)
        self.counts.body.addWidget(self.counts_text)
        row.addWidget(self.by_account, 3)
        row.addWidget(self.counts, 2)
        lay.addLayout(row)
        lay.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot, self.ui = snapshot, ui
        money = snapshot.money
        if money is None:
            return
        years = invested_years(snapshot.money_in)
        if years and years != self.years:
            self.years = years
            self.year_switch.blockSignals(True)
            self.year_switch.set_items([str(y) for y in years[:3]])
            self.year_switch.set_current(0)
            self.year_switch.blockSignals(False)
        self._render()

    def _render(self) -> None:
        snap, money = self.snapshot, self.snapshot.money if self.snapshot else None
        if snap is None or money is None or not self.years:
            self.summary.setText(
                "Money you invest appears here month by month: buys with new money, your "
                "401(k) and your employer’s match."
            )
            return
        hide = self.ui.hide_amounts
        year = self.years[min(self.year_switch.current(), len(self.years) - 1)]
        # Money in by month: the same figures as Retirement and Finances (and savings rate)
        months = invested_rows(snap.money_in, money.invested.months, year)
        total = sum((m.total for m in months), ZERO)
        you = sum((m.from_you for m in months), ZERO)
        match = sum((m.match for m in months), ZERO)
        dividends = sum((m.reinvested for m in months), ZERO)
        k401 = sum((m.k401 for m in months), ZERO)
        biggest = max(months, key=lambda m: m.total, default=None)
        counted = [m for m in months if m.total]
        when = fmt.when_short(snap.net_worth.provenance.as_of, snap.generated_at, comma=True)
        self.summary.setText(
            f"You’ve invested {fmt.money(total, hidden=hide)} in {year}, counting your "
            "employer’s match."
            + (
                f" {calendar.month_name[biggest.month.month]} was the biggest month, at "
                f"{fmt.money(biggest.total, hidden=hide)}."
                if biggest is not None and biggest.total
                else ""
            )
        )
        self.t_all.set(
            fmt.money(total, hidden=hide),
            f"{fmt.money(total / len(counted), hidden=hide)} a month on average" if counted else "",
            when,
            hidden=hide,
        )
        self.t_you.set(
            fmt.money(you, hidden=hide),
            f"including your 401(k), {fmt.money(k401, hidden=hide)}" if k401 else "from your pay",
            when,
            hidden=hide,
        )
        self.t_match.set(
            fmt.money(match, hidden=hide),
            f"{match / you:.0%} on top of yours" if you and match else "added by your employer",
            when,
            hidden=hide,
        )
        self.t_div.set(
            fmt.money(dividends, hidden=hide),
            "counted as growth, not new money",
            when,
            hidden=hide,
        )
        self.bars.set_values(
            [(float(m.total), False) for m in months],
            hide,
            [f"{calendar.month_abbr[m.month.month]} {year}" for m in months],
        )
        self.month_table.setRowCount(len(months))
        for i, m in enumerate(months):
            cells = [
                calendar.month_name[m.month.month],
                fmt.thousands(m.from_you, hidden=hide),
                fmt.thousands(m.match, hidden=hide),
                fmt.thousands(m.total, hidden=hide),
                fmt.thousands(m.reinvested, hidden=hide),
            ]
            for c, text in enumerate(cells):
                self.month_table.setItem(i, c, _item(text, c > 0))
        _fit(self.month_table, len(months))
        kinds = by_kind(snap.money_in, year)
        by: dict[str, list[Decimal]] = {}
        for kind, amount in kinds.items():
            if kind == "Employer match":
                by.setdefault("401(k)", [ZERO, ZERO])[1] += amount
            else:
                by.setdefault(kind, [ZERO, ZERO])[0] += amount
        names = {"Other": "Other accounts"}
        rows = sorted(by.items(), key=lambda kv: kv[1][0] + kv[1][1], reverse=True)
        self.acct_table.setRowCount(len(rows) + 1)
        for i, (acct, (y_, m_)) in enumerate(rows):
            cells = [
                names.get(acct, acct),
                fmt.thousands(y_, hidden=hide),
                fmt.thousands(m_, hidden=hide),
                fmt.thousands(y_ + m_, hidden=hide),
                f"{(y_ + m_) / total:.0%}" if total else "–",
            ]
            for c, text in enumerate(cells):
                self.acct_table.setItem(i, c, _item(text, c > 0))
        for c, text in enumerate(
            [
                "Total",
                fmt.thousands(you, hidden=hide),
                fmt.thousands(match, hidden=hide),
                fmt.thousands(total, hidden=hide),
                "100%",
            ]
        ):
            self.acct_table.setItem(len(rows), c, _item(text, c > 0))
        _fit(self.acct_table, len(rows) + 1)
        self.counts_text.setText(
            "<b>Your 401(k) and the match both count.</b> Finances leaves the 401(k) out "
            "because it comes out before take-home pay.<br><br>"
            f"<b>Cash waiting in a brokerage doesn’t</b> count until it buys something: "
            f"{fmt.money(money.invested.waiting, hidden=hide)} waiting.<br><br>"
            "<b>Moving between funds doesn’t:</b> selling one fund to buy another adds nothing "
            "new. RSU vests and reinvested dividends aren’t new money either."
        )
