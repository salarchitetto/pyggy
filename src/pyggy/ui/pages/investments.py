"""Investments tab: Holdings, What if, Income and history (canvas Investments 1-3)."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from finance_core.investments.positions import summary_sentence
from pyggy.ui.pages.investing import HoldingsView, IncomeView, WhatIfView
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import SegmentedSwitch, Summary, button
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.investing import HoldingsData
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


def scroll_body(page: QWidget) -> QVBoxLayout:
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setObjectName("pageScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    outer.addWidget(scroll)
    from pyggy.ui.depth import ShadowSurface

    body = ShadowSurface()
    body.setObjectName("page")
    scroll.setWidget(body)
    lay = QVBoxLayout(body)
    lay.setContentsMargins(0, 0, 4, 0)
    lay.setSpacing(8)
    return lay


class HoldingsTabs(TabPage):
    """A summary sentence, a view switch in the title bar, and the shared investing views."""

    VIEWS: tuple[str, ...] = ("Holdings", "What if", "Income and history")

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.ui = UiState()
        self.tests: dict[str, Decimal] = {}
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        self.add_links(lay)
        self.switch = SegmentedSwitch(self.VIEWS)
        self.switch.changed.connect(self._switch)
        self.stack = QStackedWidget()
        self.extra_views()
        self.holdings, self.whatif, self.income = self.make_views(window)
        for view in (self.holdings, self.whatif, self.income):
            self.stack.addWidget(view)
        lay.addWidget(self.stack)
        lay.addStretch()

    def make_views(self, window: MainWindow) -> tuple[HoldingsView, Any, Any]:
        """Holdings, What if, Income and history. Investments has its own versions."""
        return HoldingsView(window, self._test), WhatIfView(), IncomeView()

    def extra_views(self) -> None:
        """Retirement adds its Outlook first."""

    def add_links(self, lay: Any) -> None:
        """Investments links to Invested by month."""

    def header_widget(self) -> QWidget | None:
        return self.switch

    def data(self, snapshot: AppSnapshot) -> HoldingsData | None:
        return snapshot.holdings

    def _switch(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if self.snapshot is not None:
            self.show_snapshot(self.snapshot, self.ui)

    def _test(self, tests: dict[str, Decimal]) -> None:
        self.tests = tests
        if self.snapshot is not None:
            self.show_snapshot(self.snapshot, self.ui)

    def holdings_summary(self, data: HoldingsData) -> str:
        _positions, totals = data.with_test_prices(self.tests)
        return summary_sentence(totals, lambda v: fmt.money(v, hidden=self.ui.hide_amounts))

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot, self.ui = snapshot, ui
        data = self.data(snapshot)
        if data is None:
            return
        offset = self.stack.count() - 3
        index = self.stack.currentIndex() - offset
        hide = ui.hide_amounts
        if index >= 0:
            self.summary.setText(
                self.holdings_summary(data)
                if data.positions
                else "No investments yet. Link a brokerage or retirement account, "
                "or add one by hand on Accounts."
            )
        if index == 0:
            self.holdings.mark = snapshot.mark
            self.holdings.show_data(data, hide, snapshot.generated_at)
        elif index == 1:
            self.whatif.show_data(data, hide)
        elif index == 2:
            self.income.show_data(data, hide, snapshot.generated_at.astimezone().year)


class InvestmentsPage(HoldingsTabs):
    def make_views(self, window: MainWindow) -> tuple[HoldingsView, Any, Any]:
        from pyggy.ui.pages.investments_views import (
            BuysHoldingsView,
            GrowthView,
            IncomeTrackingView,
        )

        return BuysHoldingsView(window, self._test), GrowthView(), IncomeTrackingView()

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._fit_stack(self.stack.currentIndex())

    def _fit_stack(self, index: int) -> None:
        """The stack's height follows the view showing (see ShortWhenHidden)."""
        for i in range(self.stack.count()):
            view = self.stack.widget(i)
            if view is not None:
                vertical = (
                    QSizePolicy.Policy.Preferred if i == index else QSizePolicy.Policy.Ignored
                )
                view.setSizePolicy(QSizePolicy.Policy.Preferred, vertical)
        self.stack.updateGeometry()

    def _switch(self, index: int) -> None:
        self._fit_stack(index)
        super()._switch(index)

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.whatif.retirement = snapshot.retirement  # investing pace and age
        super().show_snapshot(snapshot, ui)

    def add_links(self, lay: Any) -> None:
        row = QHBoxLayout()
        row.addWidget(button("Invested by month", lambda: self.window_ref.go_to("invested")))
        row.addStretch()
        lay.addLayout(row)
