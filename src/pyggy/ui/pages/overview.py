"""Temporary overview: proves the data and maths work, until the Finances tab (M7)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QGroupBox, QLabel, QVBoxLayout

from pyggy.ui import theme
from pyggy.ui.pages.common import fill_table, make_table
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class OverviewPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        self.net_worth = theme.headline(QLabel())
        self.net_worth.setAccessibleName("Net worth")
        self.net_worth_meta = theme.caption(QLabel())
        self.runway = QLabel()
        self.runway_meta = theme.caption(QLabel())
        layout.addWidget(QLabel("Net worth"))
        layout.addWidget(self.net_worth)
        layout.addWidget(self.net_worth_meta)
        layout.addWidget(self.runway)
        layout.addWidget(self.runway_meta)

        box = QGroupBox("Monthly cash flow (last 12 months; current month is partial)")
        box_layout = QVBoxLayout(box)
        self.flows = make_table(
            [
                "Month",
                "Take-home",
                "Real spending",
                "Before repayments",
                "Invested from checking",
                "401(k)/HSA from pay (est.)",
                "Savings rate (est.)",
            ]
        )
        box_layout.addWidget(self.flows)
        layout.addWidget(box, 1)

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        hide = ui.hide_amounts
        nw = snapshot.net_worth
        self.net_worth.setText(fmt.money(nw.total, hidden=hide))
        parts = [
            fmt.as_of(nw.provenance.as_of, snapshot.generated_at),
            f"assets {fmt.money(nw.assets, hidden=hide)}, "
            f"owed {fmt.money(nw.liabilities, hidden=hide)}",
        ]
        if nw.excluded:
            parts.append(
                "not counted: "
                + ", ".join(
                    f"{ln.account.name} {fmt.money(ln.snapshot.current, hidden=hide)}"
                    for ln in nw.excluded
                )
            )
        if nw.provenance.is_estimate:
            parts.append("est. — includes values you entered by hand")
        self.net_worth_meta.setText(" · ".join(parts + list(nw.provenance.notes)))

        rw = snapshot.runway
        months = "—" if rw.months is None else f"{rw.months:.1f} months"
        self.runway.setText(
            f"Cash runway: {months} (cash {fmt.money(rw.liquid_cash, hidden=hide)} ÷ "
            f"{fmt.money(rw.monthly_spending, hidden=hide)}/month real spending)"
        )
        self.runway_meta.setText(
            "est. · "
            + fmt.as_of(rw.provenance.as_of, snapshot.generated_at)
            + " · "
            + " ".join(rw.provenance.assumptions)
        )

        rows = [
            [
                str(f.month),
                fmt.money(f.take_home, hidden=hide),
                fmt.money(f.real_spending, hidden=hide),
                fmt.money(f.spending.gross, hidden=hide),
                fmt.money(f.invested_from_checking, hidden=hide),
                fmt.money(f.payroll_total, hidden=hide),
                fmt.pct(f.savings_rate),
            ]
            for f in reversed(snapshot.cash_flow)
        ]
        fill_table(self.flows, rows, right_align=range(1, 7))
