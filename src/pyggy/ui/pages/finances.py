"""Finances tab, built to the "Hearth" design (canvas page Hearth, board Finances)."""

from __future__ import annotations

import calendar
from collections.abc import Callable
from decimal import Decimal
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finance_core.dates import Month
from pyggy.ui import theme
from pyggy.ui.charts import CashFlowChart, FlowColumn, Meter, SegmentBar, Sparkline, tooltip_html
from pyggy.ui.pages.common import LEFT, PILL_ROLE, RIGHT, PillDelegate, make_table
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.finances import FinancesView, cash_flow_note, runway_detail, summary_text
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

ROWS = ("Take-home", "Real spending", "Invested", "401(k)", "Left over")
KEY_COLORS = {
    "Take-home": ("take", "takeline"),
    "Real spending": ("spend", None),
    "Invested": ("inv", None),
    "401(k)": ("k401", "inv"),
}


class Banner(QFrame):
    """Sign-in-again banner: what's wrong, what it affects, and one button."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.setProperty("banner", "alert")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 7, 8, 7)
        self.icon = label("▲")
        self.text = label(wrap=True)
        self.later = button("Later", self.hide)
        self.action = button("Sign in", lambda: window.go_to("connections"), kind="primary")
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.later)
        lay.addWidget(self.action)
        self.setAccessibleName("Alert")

    def show_banks(self, banks: tuple[str, ...], since: str = "the last sync") -> None:
        if not banks:
            self.hide()
            return
        bank = banks[0]
        more = f" and {len(banks) - 1} more" if len(banks) > 1 else ""
        self.text.setText(
            f"<b>{bank}{more} needs you to sign in again.</b> Its balances and transactions "
            f"are from {since}, so net worth, runway, budget and bills may be out of date."
        )
        self.action.setText(f"Sign in to {bank}")
        self.show()


class FigsTable(QTableWidget):
    """The month table under the chart; keeps its columns lined up with the chart's."""

    def __init__(self, rows: int, cols: int, on_resize: Callable[[], None]) -> None:
        super().__init__(rows, cols)
        self._on_resize = on_resize

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._on_resize()


class FinancesPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.view: FinancesView | None = None
        self.ui = UiState()
        self.selected = -1
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("page")
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(8)

        self.banner = Banner(window)
        self.banner.hide()
        lay.addWidget(self.banner)
        self.summary = Summary()
        lay.addWidget(self.summary)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_nw = Tile("hero", "Net worth", lead=True)
        self.spark = Sparkline()
        self.t_nw.extra.addWidget(self.spark)
        self.t_run = Tile("butter", "Cash runway")
        self.seg = SegmentBar()
        self.seg_labels = QHBoxLayout()
        self.seg_from, self.seg_to = label("", "label"), label("", "label")
        self.seg_labels.addWidget(self.seg_from)
        self.seg_labels.addStretch()
        self.seg_labels.addWidget(self.seg_to)
        self.t_run.extra.addWidget(self.seg)
        self.t_run.extra.addLayout(self.seg_labels)
        self.t_bud = Tile("sky", "Budget left")
        self.meter = Meter()
        bl = QHBoxLayout()
        self.bud_share, self.bud_note = label("", "label"), label("line is today", "label")
        bl.addWidget(self.bud_share)
        bl.addStretch()
        bl.addWidget(self.bud_note)
        self.t_bud.extra.addWidget(self.meter)
        self.t_bud.extra.addLayout(bl)
        self.t_bills = Tile("mist", "Bills due, 30 days")
        self.bill_rows = QGridLayout()
        self.bill_rows.setVerticalSpacing(0)
        self.t_bills.extra.addLayout(self.bill_rows)
        for tile, stretch in (
            (self.t_nw, 13),
            (self.t_run, 10),
            (self.t_bud, 10),
            (self.t_bills, 10),
        ):
            tiles.addWidget(tile, stretch)
        lay.addLayout(tiles)

        # Monthly cash flow
        self.flow = Card("Monthly cash flow")
        self.flow_note = label("", muted=True)
        self.flow_time = tag("", "quiet")
        self.flow.add_header_widget(self.flow_note)
        self.flow.add_header_widget(self.flow_time)
        self.chart = CashFlowChart()
        self.chart.picked.connect(self._pick)
        self.flow.body.addWidget(self.chart)
        self.figs = FigsTable(len(ROWS), 14, self._fit_columns)
        self._style_figs()
        self.flow.body.addWidget(self.figs)
        lay.addWidget(self.flow)

        two = QHBoxLayout()
        two.setSpacing(8)
        self.acc_card = Card("Accounts")
        self.acc_time = tag("", "quiet")
        self.acc_card.add_header_widget(self.acc_time)
        self.acc = make_table(["Account", "As of", "Since", "Balance"])
        self._quiet_table(self.acc)
        self.acc_card.body.addWidget(self.acc)
        self.cat_card = Card("Spending by category")
        self.cat_note = label("before repayments", muted=True)
        self.cat_time = tag("", "quiet")
        self.cat_card.add_header_widget(self.cat_note)
        self.cat_card.add_header_widget(self.cat_time)
        self.cat = make_table(["Category", "Spent", "Budget", "Left"])
        self.cat.setItemDelegateForColumn(3, PillDelegate(self.cat))
        self._quiet_table(self.cat)
        _left_first_header(self.cat)
        self.cat_card.body.addWidget(self.cat)
        two.addWidget(self.acc_card, 112)
        two.addWidget(self.cat_card, 100)
        lay.addLayout(two)

        self.empty = Card()
        empty_lay = self.empty.body
        empty_lay.addWidget(
            label("Start with the account your pay goes into", name="cardTitle"),
            0,
            Qt.AlignmentFlag.AlignHCenter,
        )
        empty_lay.addWidget(
            label(
                "That one account is enough for cash flow, bills and a first "
                "budget. Add the rest whenever you like.",
                muted=True,
                wrap=True,
            ),
            0,
            Qt.AlignmentFlag.AlignHCenter,
        )
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(
            button("Link an account", lambda: window.go_to("connections"), kind="primary")
        )
        row.addWidget(button("Import a file", lambda: window.go_to("accounts")))
        row.addStretch()
        empty_lay.addLayout(row)
        self.empty.setMinimumHeight(330)
        lay.addWidget(self.empty)
        lay.addStretch()
        theme.manager().changed.connect(self._style_figs)

    # -- tables ----------------------------------------------------------------------
    def _style_figs(self) -> None:
        t = self.figs
        t.horizontalHeader().setVisible(True)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(False)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        t.verticalHeader().setDefaultSectionSize(24)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        t.setFixedHeight(24 * (len(ROWS) + 1) + 4)
        t.setHorizontalHeaderLabels(["In dollars", *calendar.month_abbr[1:13], "Year so far"])
        header = t.horizontalHeader()
        for col in range(14):
            item = t.horizontalHeaderItem(col)
            if item is not None:
                item.setTextAlignment(RIGHT if col else LEFT)
        header.setMinimumSectionSize(20)

    @staticmethod
    def _quiet_table(table: QTableWidget) -> None:
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.horizontalHeader().setDefaultAlignment(RIGHT)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, table.columnCount()):
            table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents
            )

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._fit_columns()

    def _fit_columns(self) -> None:
        if not hasattr(self, "figs"):
            return
        width = self.figs.viewport().width()
        first, last = int(width * 0.11), int(width * 0.098)
        month = (width - first - last) / 12
        self.figs.setColumnWidth(0, first)
        for col in range(1, 13):
            self.figs.setColumnWidth(col, int(month))
        self.figs.setColumnWidth(13, width - first - int(month) * 12)

    # -- rendering -------------------------------------------------------------------
    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        view = snapshot.finances
        self.ui = ui
        if view is None:
            return
        self.view = view
        if self.selected < 0:
            self.selected = view.today.month - 1
        hide = ui.hide_amounts
        now = snapshot.generated_at
        self.banner.hide()  # the window shows the sign-in banner on every tab
        self.summary.setText(summary_text(view, hide))
        has = view.has_data
        for widget in (self.flow, self.acc_card, self.cat_card):
            widget.setVisible(has)
        self.empty.setVisible(not has)
        if not has:
            self.t_nw.set_empty(True, "Everything you own, less what you owe")
            self.t_run.set_empty(True, "How long your cash would last")
            self.t_bud.set_empty(True, "What’s left to spend this month")
            self.t_bills.set_empty(True, "What’s coming, and when")
            return
        when = fmt.when_short(view.net_worth.provenance.as_of, now, comma=True)
        self._tiles(view, snapshot, hide, when)
        self._flow(view, hide, when)
        self._accounts(view, hide, now)
        self._categories(view, hide, when)

    def _tiles(self, view: FinancesView, snapshot: AppSnapshot, hide: bool, when: str) -> None:
        nw = view.net_worth
        newest = max((ln.snapshot.as_of for ln in nw.lines), default=None)
        change = view.net_worth_change
        detail = ""
        if change is not None:
            detail = (
                f"{'Up' if change >= 0 else 'Down'} {fmt.money(abs(change), hidden=hide)}"
                f" since {view.last_month_end:%b} {view.last_month_end.day}"
            )
        self.t_nw.set(
            fmt.money(nw.total, hidden=hide),
            detail,
            fmt.date_range_text(nw.provenance.as_of, newest, snapshot.generated_at),
            estimate=nw.provenance.is_estimate,
            hidden=hide,
            tooltip=tooltip_html(
                "", [("Own", nw.assets), ("Owe", -nw.liabilities), ("Net worth", nw.total)]
            ),
        )
        self.spark.set_values(view.net_worth_series, hide)

        rw = view.runway
        months = "–" if rw.months is None else f"{rw.months:.1f} months"
        self.t_run.set(
            months,
            runway_detail(view),
            when,
            estimate=True,
            hidden=False,
            tooltip=""
            if hide
            else tooltip_html(
                "",
                [
                    ("Cash", rw.liquid_cash),
                    (f"Average month, {view.runway_months_label}", rw.monthly_spending),
                ],
            ),
        )
        self.seg.set_cells([(s.filled, s.align_right) for s in view.runway_segments], hide)
        if view.runway_segments:
            self.seg_from.setText(view.runway_segments[0].label)
            self.seg_to.setText(view.runway_segments[-1].label)

        pace = view.pace
        left = view.budget - view.spent
        share = float(view.spent / view.budget) if view.budget else 0.0
        days = pace.days_left
        self.t_bud.set(
            fmt.money(left, hidden=hide),
            f"of {fmt.money(view.budget, hidden=hide)}, with {days} day"
            f"{'s' if days != 1 else ''} to go",
            when,
            hidden=hide,
            tooltip=tooltip_html(
                "", [("Budget", view.budget), ("Spent", view.spent), ("Left", left)]
            ),
        )
        self.meter.set_values(share, pace.day_fraction, share > 1, hide)
        self.bud_share.setText(f"{share:.0%} spent")

        bills = view.bills_due
        total = sum((b.amount for b in bills), Decimal(0))
        self.t_bills.set(
            fmt.money(total, hidden=hide),
            "" if bills else "No repeating bills found in the next 30 days",
            when,
            estimate=bool(bills),
            hidden=hide,
            tooltip=tooltip_html(
                "", [(f"{b.name}, {b.next_due:%b} {b.next_due.day}", b.amount) for b in bills]
            ),
        )
        while self.bill_rows.count():
            item = self.bill_rows.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)  # remove now, not at the next event loop turn
                widget.deleteLater()
        biggest = sorted(bills, key=lambda b: b.amount, reverse=True)[:2]
        biggest.sort(key=lambda b: b.next_due)
        rows = [
            (f"{_short_name(b.name)}, {b.next_due:%b} {b.next_due.day}", b.amount) for b in biggest
        ]
        rest = [b for b in bills if b not in biggest]
        if rest:
            last = max(b.next_due for b in rest)
            rows.append(
                (
                    f"{len(rest)} other{'s' if len(rest) != 1 else ''} by {last:%b} {last.day}",
                    sum((b.amount for b in rest), Decimal(0)),
                )
            )
        for r, (text, amount) in enumerate(rows):
            self.bill_rows.addWidget(label(text), r, 0)
            value = label(fmt.thousands(amount, hidden=hide))
            value.setAlignment(Qt.AlignmentFlag.AlignRight)
            self.bill_rows.addWidget(value, r, 1)

    def _flow(self, view: FinancesView, hide: bool, when: str) -> None:
        self.flow.title.setText(f"Monthly cash flow, {view.year}")
        self.flow_note.setText(cash_flow_note(view))
        self.flow_time.setText(when)
        today_month = Month.of(view.today)
        columns = []
        for f in view.year_flows:
            future = f.month > today_month
            name = calendar.month_name[f.month.month]
            columns.append(
                FlowColumn(
                    name + (" so far" if f.month == today_month else ""),
                    f.take_home,
                    f.real_spending,
                    f.invested_from_checking,
                    f.k401,
                    future,
                )
            )
        self.chart.set_data(columns, self.selected, hide)
        values = {
            "Take-home": [f.take_home for f in view.year_flows],
            "Real spending": [f.real_spending for f in view.year_flows],
            "Invested": [f.invested_from_checking for f in view.year_flows],
            "401(k)": [f.k401 for f in view.year_flows],
        }
        values["Left over"] = [
            a - b - c
            for a, b, c in zip(
                values["Take-home"], values["Real spending"], values["Invested"], strict=True
            )
        ]
        bold = QFont(self.figs.font())
        bold.setWeight(QFont.Weight.DemiBold)
        for r, name in enumerate(ROWS):
            head = QTableWidgetItem(name)
            self.figs.setItem(r, 0, head)
            row_vals = values[name]
            for i, v in enumerate(row_vals):
                future = view.year_flows[i].month > today_month
                item = QTableWidgetItem("" if future else fmt.thousands(v, hidden=hide))
                item.setTextAlignment(RIGHT)
                if i == self.selected:
                    item.setBackground(theme.manager().color("sel"))
                self.figs.setItem(r, i + 1, item)
            total = QTableWidgetItem(fmt.thousands(sum(row_vals, Decimal(0)), hidden=hide))
            total.setTextAlignment(RIGHT)
            total.setFont(bold)
            self.figs.setItem(r, 13, total)
            if name == "Left over":
                for col in range(14):
                    cell = self.figs.item(r, col)
                    if cell is not None:
                        cell.setFont(bold)
        self._fit_columns()

    def _accounts(self, view: FinancesView, hide: bool, now: object) -> None:
        month_end = f"{view.last_month_end:%b} {view.last_month_end.day}"
        self.acc.setHorizontalHeaderLabels(["Account", "As of", f"Since {month_end}", "Balance"])
        _left_first_header(self.acc)
        self.acc_time.setText(
            fmt.when_short(
                view.net_worth.provenance.as_of,
                now,  # type: ignore[arg-type]
                comma=True,
            )
        )
        rows = list(view.accounts)
        self.acc.setRowCount(len(rows) + 1)
        for r, line in enumerate(rows):
            cells = [
                line.account.name,
                fmt.when_short(line.as_of, now),  # type: ignore[arg-type]
                fmt.signed_thousands(line.change, hidden=hide),
                fmt.thousands_cents(line.balance, hidden=hide),
            ]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c:
                    item.setTextAlignment(RIGHT)
                if c == 1:
                    item.setForeground(theme.manager().color("muted"))
                self.acc.setItem(r, c, item)
        bold = QFont(self.acc.font())
        bold.setWeight(QFont.Weight.DemiBold)
        total_change = view.net_worth_change
        footer = [
            "Net worth",
            "",
            fmt.signed_thousands(total_change, hidden=hide),
            fmt.thousands_cents(view.net_worth.total, hidden=hide),
        ]
        for c, text in enumerate(footer):
            item = QTableWidgetItem(text)
            item.setFont(bold)
            if c:
                item.setTextAlignment(RIGHT)
            self.acc.setItem(len(rows), c, item)
        self.acc.setFixedHeight(24 * (len(rows) + 2) + 6)

    def _categories(self, view: FinancesView, hide: bool, when: str) -> None:
        month = calendar.month_name[view.today.month]
        self.cat_card.title.setText(f"{month} spending by category")
        self.cat_time.setText(when)
        rows = list(view.categories)
        self.cat.setRowCount(len(rows))
        for r, c in enumerate(rows):
            self.cat.setItem(r, 0, QTableWidgetItem(c.category))
            for col, value in ((1, c.spent), (2, c.budget)):
                item = QTableWidgetItem(fmt.thousands(value, hidden=hide))
                item.setTextAlignment(RIGHT)
                self.cat.setItem(r, col, item)
            if c.over:
                item = QTableWidgetItem(f"over by {fmt.thousands(c.spent - c.budget, hidden=hide)}")
                item.setData(PILL_ROLE, "warn")
            else:
                item = QTableWidgetItem(fmt.thousands(c.left, hidden=hide))
            item.setTextAlignment(RIGHT)
            self.cat.setItem(r, 3, item)
        self.cat.setFixedHeight(24 * (len(rows) + 1) + 6)
        estimated = any(c.is_estimate for c in rows)
        self.cat_note.setText(
            "before repayments" + (" · budgets are your typical month, est." if estimated else "")
        )

    def _pick(self, index: int) -> None:
        self.selected = index
        if self.view is not None:
            self._flow(self.view, self.ui.hide_amounts, self.flow_time.text())


def _left_first_header(table: QTableWidget) -> None:
    item = table.horizontalHeaderItem(0)
    if item is not None:
        item.setTextAlignment(LEFT)


def _short_name(name: str) -> str:
    return "Card" if name.lower().endswith("card") else name


def money_label(text: str) -> QLabel:
    return label(text)
