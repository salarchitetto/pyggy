"""Today, the welcome tab that opens first (canvas "Today")."""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from finance_core.retirement import month_to_date
from pyggy.ui.charts import Series, TimeChart
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.pages.quit import mondays_between
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Tile, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot
from pyggy.viewmodels.today import TodayView, describe, greeting_text, sentence, today_date_line

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

ICONS = {"rose": "▲", "fell": "▼", "dividend": "◆", "over": "!", "purchases": "+"}


def _clear(layout: QVBoxLayout | QGridLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is not None and item.widget() is not None:
            item.widget().deleteLater()  # type: ignore[union-attr]


def _bold(widget: QLabel) -> QLabel:
    f = widget.font()
    f.setWeight(QFont.Weight.DemiBold)
    widget.setFont(f)
    return widget


class TodayPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        lay = scroll_body(self)
        top = QHBoxLayout()
        words = QVBoxLayout()
        self.date = label("", muted=True)
        self.hello = QLabel("")
        self.hello.setObjectName("startName")
        self.hello.setWordWrap(True)
        self.line = label("", wrap=True)
        self.line.setObjectName("todayLine")
        words.addWidget(self.date)
        words.addWidget(self.hello)
        words.addWidget(self.line)
        words.addStretch()
        top.addLayout(words, 1)
        from pyggy.ui.monty import Monty

        self.monty = Monty(150)
        top.addWidget(self.monty, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)

        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_nw = Tile("hero", "Net worth", lead=True)
        self.t_left = Tile("butter", "Left to spend")
        self.t_mon = Tile("sky", "Mondays until you can quit")
        for t, stretch in ((self.t_nw, 13), (self.t_left, 10), (self.t_mon, 10)):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)

        cols = QHBoxLayout()
        cols.setSpacing(8)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(8)
        right.setSpacing(8)
        self.changed = Card("What changed")
        self.change_rows = QVBoxLayout()
        self.changed.body.addLayout(self.change_rows)
        left.addWidget(self.changed)
        self.holdings = Card("Your holdings")
        self.hold_time = tag("")
        self.holdings.add_header_widget(self.hold_time)
        self.hold_table = make_table(["Fund", "Shares", "Price", "Last day", "In dollars", "Value"])
        self.holdings.body.addWidget(self.hold_table)
        self.chart_title = label("", "label")
        self.holdings.body.addWidget(self.chart_title)
        self.chart = TimeChart(110)
        self.chart.margins = (54, 8, 8, 20)
        self.chart.zero_based = False
        self.holdings.body.addWidget(self.chart)
        left.addWidget(self.holdings)
        left.addStretch()

        self.markets = Card("Markets")
        self.market_time = tag("")
        self.markets.add_header_widget(self.market_time)
        self.market_rows = QVBoxLayout()
        self.markets.body.addLayout(self.market_rows)
        right.addWidget(self.markets)
        self.week = Card("This week")
        self.week_grid = QGridLayout()
        self.week_grid.setHorizontalSpacing(10)
        self.week.body.addLayout(self.week_grid)
        self.week_next = label("", muted=True, wrap=True)
        self.week.body.addWidget(self.week_next)
        right.addWidget(self.week)
        self.needs = Card("Needs you")
        self.need_rows = QVBoxLayout()
        self.needs.body.addLayout(self.need_rows)
        open_fin = QHBoxLayout()
        open_fin.addStretch()
        open_fin.addWidget(
            button("Open Finances", lambda: window.go_to("finances"), kind="primary")
        )
        self.needs.body.addLayout(open_fin)
        right.addWidget(self.needs)
        right.addStretch()
        cols.addLayout(left, 3)
        cols.addLayout(right, 2)
        lay.addLayout(cols)
        lay.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        v = snapshot.today
        if v is None:
            return
        hide = ui.hide_amounts
        now = datetime.now().astimezone()
        self.date.setText(today_date_line(v))
        self.hello.setText(greeting_text(v, now.hour))
        self.line.setText(sentence(v, hidden=hide))
        self._tiles(snapshot, v, hide)
        self._changes(v, hide)
        self._holdings(v, hide)
        self._markets(v)
        self._week(v, hide)
        self._coming_up(snapshot, v.today, hide)
        self._needs(v)

    def _tiles(self, snap: AppSnapshot, v: TodayView, hide: bool) -> None:
        f = snap.finances
        when = fmt.when_short(snap.last_sync or snap.generated_at, snap.generated_at, comma=True)
        if f is not None:
            self.t_nw.set(
                fmt.money(f.net_worth.total, hidden=hide),
                "what you own, less what you owe",
                when,
                hidden=hide,
                estimate=f.net_worth.provenance.is_estimate,
            )
            month = f"{v.today:%B}"
            if f.budget_ready:
                self.t_left.set(
                    fmt.money(f.budget - f.spent, hidden=hide),
                    f"of {fmt.money(f.budget, hidden=hide)} for {month}",
                    when,
                    hidden=hide,
                )
            else:
                self.t_left.set(
                    "–",
                    f"Spent {fmt.money(f.spent, hidden=hide)} in {month} so far. "
                    "Your budget appears once Pyggy has a full month of your spending.",
                    when,
                    hidden=hide,
                )
        r = snap.retirement
        if r is not None:
            from pyggy.ui.pages.common import plan_extras

            o = r.outlook(
                r.growth_default,
                r.monthly_default,
                r.spending_default,
                **plan_extras(self.window_ref),
            )
            reach = month_to_date(r.today, o.reach_mid) if o.reach_mid is not None else None
            if o.progress >= 1:
                self.t_mon.set("0", "you could quit today", when, estimate=True)
            elif reach is None:
                self.t_mon.set("–", "not at this pace", when, estimate=True)
            else:
                mondays = mondays_between(r.today, reach)
                self.t_mon.set(f"{mondays:,}", f"until {reach:%B %Y}", when, estimate=True)

    def _changes(self, v: TodayView, hide: bool) -> None:
        _clear(self.change_rows)
        self.changed.set_title(f"What changed {v.since}")
        if not v.changes:
            self.change_rows.addWidget(label("Nothing new since you last looked.", muted=True))
            return
        for c in v.changes:
            head, detail = describe(c, hidden=hide)
            row = QHBoxLayout()
            icon = label(ICONS.get(c.kind, "•"))
            icon.setFixedWidth(22)
            if c.kind in ("fell", "over"):
                icon.setProperty("tone", "warn")
            row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(0)
            text.addWidget(_bold(label(head, wrap=True)))
            if detail:
                text.addWidget(label(detail, muted=True, wrap=True))
            row.addLayout(text, 1)
            holder = QWidget()
            holder.setLayout(row)
            self.change_rows.addWidget(holder)

    def _holdings(self, v: TodayView, hide: bool) -> None:
        self.hold_time.setText(v.price_time or "no prices yet")
        rows = list(v.holdings)
        self.hold_table.setRowCount(len(rows))
        for r, h in enumerate(rows):
            day = (
                "no change"
                if h.cash_like
                else (
                    f"{'▲' if (h.change_pct or 0) >= 0 else '▼'} {abs(h.change_pct):.2f}%"
                    if h.change_pct is not None
                    else "–"
                )
            )
            dollars = "" if h.change is None else fmt.signed_thousands(h.change, hidden=hide)
            cells = [
                f"{h.key}  {h.name}" if h.key != h.name else h.name,
                f"{h.shares:,.3f}".rstrip("0").rstrip(".") if h.shares else "",
                fmt.money(h.price, cents=True) if h.price is not None else "",
                day,
                dollars,
                fmt.thousands(h.value, hidden=hide),
            ]
            for c, text in enumerate(cells):
                self.hold_table.setItem(r, c, _item(text, c > 0))
        _fit(self.hold_table, len(rows))
        pts = list(v.chart)
        self.chart.setVisible(len(pts) > 1)
        self.chart_title.setVisible(len(pts) > 1)
        if len(pts) > 1:
            self.chart_title.setText(f"{v.chart_key}, last month · daily close")
            tips = [(f"{d:%b} {d.day}", [("Close", fmt.money(c, cents=True))]) for d, c in pts]
            first, last = pts[0][0], pts[-1][0]
            self.chart.set_data(
                len(pts),
                [Series([float(c) for _d, c in pts], "inv")],
                x_labels={0: f"{first:%b} {first.day}", len(pts) - 1: f"{last:%b} {last.day}"},
                tips=tips,
                hidden=False,
            )
            self.chart.y_format = lambda x: f"${x:,.0f}"

    def _markets(self, v: TodayView) -> None:
        _clear(self.market_rows)
        self.market_time.setText(v.markets_time)
        self.market_time.setVisible(bool(v.markets_time))
        if not v.markets:
            self.market_rows.addWidget(
                label(
                    "Hook up FRED (a free key you get yourself) on Connections to see the S&P 500, "
                    "Nasdaq, Treasury yields and mortgage rates here.",
                    muted=True,
                    wrap=True,
                )
            )
            row = QHBoxLayout()
            row.addWidget(button("Open Connections", lambda: self.window_ref.go_to("connections")))
            row.addStretch()
            holder = QWidget()
            holder.setLayout(row)
            self.market_rows.addWidget(holder)
            return
        for m in v.markets:
            grid = QGridLayout()
            grid.setContentsMargins(0, 2, 0, 2)
            grid.addWidget(_bold(label(m.name)), 0, 0)
            value = _bold(label(m.value))
            value.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(value, 0, 1)
            change = label(m.change)
            change.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(change, 0, 2)
            if m.note:
                grid.addWidget(label(m.note, muted=True), 1, 0, 1, 3)
            grid.setColumnStretch(0, 1)
            holder = QWidget()
            holder.setLayout(grid)
            self.market_rows.addWidget(holder)

    def _coming_up(self, snap: AppSnapshot, today: Any, hide: bool) -> None:
        """After this week: the next few bills and subscriptions, whenever they fall."""
        bills = sorted(
            (b for b in (snap.finances.bills if snap.finances else ()) if not b.stopped),
            key=lambda b: b.next_due,
        )
        sunday = today + timedelta(days=6 - today.weekday())
        later = [b for b in bills if b.next_due > sunday][:4]
        if later:
            self.week_next.setText(
                "Coming up next: "
                + " · ".join(
                    f"{b.name}, {b.next_due:%b} {b.next_due.day}, "
                    f"{fmt.money(b.amount, hidden=hide)}"
                    for b in later
                )
            )
        elif not bills:
            self.week_next.setText(
                "Bills and subscriptions show here once Pyggy has seen each one paid a few times."
            )
        else:
            self.week_next.setText("")

    def _week(self, v: TodayView, hide: bool) -> None:
        _clear(self.week_grid)
        for r, title in enumerate(("Bills", "Money in", "Markets"), start=1):
            self.week_grid.addWidget(label(title, "label"), r, 0, Qt.AlignmentFlag.AlignTop)
        for c, d in enumerate(v.week, start=1):
            head = label(f"{d.day:%a}\n{d.day.day}")
            head.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if d.day == v.today:
                _bold(head)
            self.week_grid.addWidget(head, 0, c)
            bills = "\n".join(f"{n}, {fmt.money(a, hidden=hide)}" for n, a in d.bills)
            money = "\n".join(f"{n}, {fmt.money(a, hidden=hide)}" for n, a in d.money_in)
            for r, text in enumerate((bills, money, d.market), start=1):
                cell = label(text, "label", wrap=True)
                cell.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
                self.week_grid.addWidget(cell, r, c)
            self.week_grid.setColumnStretch(c, 1)

    def _needs(self, v: TodayView) -> None:
        _clear(self.need_rows)
        if not v.needs:
            self.need_rows.addWidget(label("✓ Nothing needs you right now.", muted=True))
            return
        for n in v.needs:
            row = QHBoxLayout()
            words = QVBoxLayout()
            words.setSpacing(0)
            words.addWidget(_bold(label(n.title)))
            words.addWidget(label(n.detail, muted=True))
            row.addLayout(words, 1)
            row.addWidget(button("Open", partial(self.window_ref.go_to, n.tab)))
            holder = QWidget()
            holder.setLayout(row)
            self.need_rows.addWidget(holder)
