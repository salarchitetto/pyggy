"""Holdings, What if, and Income and history views, shared by Investments and Retirement."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSlider,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finance_core.investments.positions import Position, PositionTotals, market_what_if
from finance_core.retirement import project
from finance_core.rsu import value_grant
from pyggy.storage.repos import planning
from pyggy.ui import theme
from pyggy.ui.charts import Band, Series, TimeChart
from pyggy.ui.pages.common import LEFT, RIGHT, make_table
from pyggy.ui.widgets import Card, Tile, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.investing import HoldingsData

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow

CUSHION_ROLE = int(Qt.ItemDataRole.UserRole) + 2


class CushionDelegate(QStyledItemDelegate):
    """Cushion as a figure and a short bar; below cost in warning style with stripes."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        data = index.data(CUSHION_ROLE)
        if data is None:
            super().paint(painter, option, index)
            return
        value, below, hidden = data
        c = theme.manager().colors
        rect = option.rect.adjusted(4, 0, -6, 0)
        painter.save()
        painter.setFont(option.font)  # same font and baseline as the other cells
        text = f"▼ {below:.1%} below cost" if below is not None else f"{value:.1%}"
        painter.setPen(QColor(c["warn"] if below is not None else c["ink"]))
        text_w = option.fontMetrics.horizontalAdvance(text)
        painter.drawText(
            QRectF(rect.right() - text_w, rect.top(), text_w, rect.height()),
            Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        bar = QRectF(rect.left(), rect.center().y() - 4, max(0, rect.width() - text_w - 10), 8)
        painter.fillRect(bar, QColor(c["soft"]))
        if not hidden and below is None:
            painter.fillRect(
                QRectF(bar.left(), bar.top(), bar.width() * min(1.0, value * 2), bar.height()),
                QColor(c["inv"]),
            )
        elif not hidden:
            painter.fillRect(
                QRectF(bar.left(), bar.top(), bar.width() * min(1.0, below * 2), bar.height()),
                QBrush(QColor(c["spend"]), Qt.BrushStyle.BDiagPattern),
            )
        painter.restore()


def _item(text: str, right: bool = True, muted: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(RIGHT if right else LEFT)
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if muted:
        item.setForeground(theme.manager().color("muted"))
    return item


def _pct(value: Decimal | None) -> str:
    if value is None:
        return "–"
    return f"{'+' if value >= 0 else '−'}{abs(value) * 100:.1f}%"


def _fit(
    table: QTableWidget, rows: int, stretch: int = 0, fixed: dict[int, int] | None = None
) -> None:
    """Show every row without an inner scrollbar; the page itself scrolls."""
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    for col, width in (fixed or {}).items():
        header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(col, width)
    table.setFixedHeight(24 * (rows + 1) + 6)


class HoldingsView(QWidget):
    """Value, cost, gain; live prices you can test; holdings with cushion; recent buys."""

    def __init__(self, window: MainWindow, on_test: Callable[[dict[str, Decimal]], None]) -> None:
        super().__init__()
        self.mark: Any = lambda _account: ""  # owner marks, set when two people
        self.window_ref = window
        self.on_test = on_test
        self.tests: dict[str, Decimal] = {}
        self.data: HoldingsData | None = None
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_value = Tile("hero", "Value", lead=True)
        self.t_paid = Tile("butter", "You paid")
        self.t_gain = Tile("sky", "Unrealized gain")
        self.t_tax = Tile("mist", "Gain in taxable account")
        for t, s in ((self.t_value, 13), (self.t_paid, 10), (self.t_gain, 10), (self.t_tax, 10)):
            tiles.addWidget(t, s)
        lay.addLayout(tiles)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.hold_card = Card("Holdings")
        self.hold_note = label("", muted=True, wrap=True)
        self.hold_card.body.addWidget(self.hold_note)
        self.hold = make_table(
            [
                "Holding",
                "Account",
                "Shares",
                "Average cost",
                "Price",
                "Value ▾",
                "Gain",
                "Gain %",
                "Cushion",
            ]
        )
        self.hold.setItemDelegateForColumn(8, CushionDelegate(self.hold))
        self.hold.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed
        )
        self.hold.itemChanged.connect(self._cost_entered)
        self.hold.setToolTip(
            "Cushion: how far the price can fall before the holding is worth "
            "less than you paid. A 25% cushion means a 25% drop takes you "
            "back to even."
        )
        self.hold_card.body.addWidget(self.hold)
        self.price_card = Card("Prices")
        self.price_card.body.addWidget(
            label("Updates automatically. Type a price to test it.", muted=True, wrap=True)
        )
        self.prices = make_table(["Fund", "Price now", "Last close", "Quoted"])
        self.prices.setEditTriggers(QTableWidget.EditTrigger.AllEditTriggers)
        self.prices.itemChanged.connect(self._price_entered)
        self.price_card.body.addWidget(self.prices)
        self.reset = button("Reset to live prices", self._reset)
        self.price_card.body.addWidget(self.reset)
        row.addWidget(self.hold_card, 5)
        row.addWidget(self.price_card, 2)
        lay.addLayout(row)
        self.buy_card = Card("Recent buys")
        self.buys = make_table(
            [
                "Date",
                "Account",
                "Fund",
                "Shares",
                "Paid",
                "Price paid",
                "Price now",
                "Gain",
                "Gain %",
            ]
        )
        self.buy_card.body.addWidget(self.buys)
        lay.addWidget(self.buy_card)
        lay.addStretch(1)

    def show_data(self, data: HoldingsData, hide: bool, now: object) -> None:
        self.data = data
        positions, t = data.with_test_prices(self.tests)
        when = fmt.when_short(data.as_of, now, comma=True)  # type: ignore[arg-type]
        testing = bool(self.tests)
        when = "Test prices" if testing else when
        from pyggy.viewmodels.investing import holding_counts

        count, known, missing = holding_counts(positions)  # the rows the Holdings table shows
        self.t_value.set(fmt.money(t.value, hidden=hide), f"{count} holdings", when, hidden=hide)
        self.t_paid.set(
            fmt.money(t.cost, hidden=hide),
            f"{missing} without a cost" if missing else "Every holding has a cost",
            when,
            hidden=hide,
        )
        self.t_gain.set(
            fmt.signed_money(t.gain, hidden=hide),
            f"{_pct(t.gain_pct)} on what you paid ({known} holdings)",
            when,
            hidden=hide,
        )
        self.t_tax.set(
            fmt.signed_money(t.taxable_gain, hidden=hide),
            "Only taxed if you sell",
            when,
            hidden=hide,
        )
        self._holdings(positions, t, hide)
        self._prices(positions, hide)
        self._buys(data, hide)

    def _holdings(self, positions: list[Position], t: PositionTotals, hide: bool) -> None:
        self._loading = True
        from pyggy.viewmodels.investing import holding_counts

        missing = holding_counts(positions)[2]  # rows, as the table and the tile count them
        self.hold_note.setText(
            f"Enter what you paid for {missing} holding{'s' if missing != 1 else ''} "
            "(double-click “$ paid”) to see its gain. It saves to Retirement and Investments."
            if missing
            else ""
        )
        self.hold_note.setVisible(bool(missing))
        from pyggy.viewmodels.investing import merge_positions

        rows = merge_positions(positions)
        self.hold.setRowCount(len(rows) + 1)
        for r, h in enumerate(rows):
            accounts = h.positions
            joined = " + ".join(p.account.name for p in accounts)
            where = (
                self.mark(accounts[0].account) + accounts[0].account.name
                if len(accounts) == 1
                else joined
                if len(joined) <= 22
                else f"{len(accounts)} accounts"  # each one is in the hover
            )
            ticker = (h.first.security.ticker or "").upper()
            cells = [
                _item(f"{ticker}  {h.name}" if ticker and ticker not in h.name else h.name, False),
                _item(where, False, True),
                _item("–" if h.is_balance else f"{h.shares:,.3f}"),
                _item(
                    "–"
                    if h.is_balance
                    else (
                        "$ paid"
                        if h.average_cost is None
                        else fmt.money(h.average_cost, hidden=hide, cents=True)
                    )
                ),
                _item(fmt.money(h.price, cents=True)),
                _item(fmt.money(h.value, hidden=hide)),
                _item(fmt.signed_money(h.gain, hidden=hide) if h.gain is not None else "–"),
                _item(_pct(h.gain_pct)),
                _item(""),
            ]
            if len(accounts) > 1:
                cells[1].setToolTip(
                    "<br>".join(
                        f"{p.account.name}: {p.shares:,.3f} shares, "
                        f"{fmt.money(p.value, hidden=hide)}"
                        for p in accounts
                    )
                )
            unpriced = h.missing
            if h.cost is None and unpriced:
                cells[3].setFlags(cells[3].flags() | Qt.ItemFlag.ItemIsEditable)
                cells[3].setForeground(theme.manager().color("inv"))
                cells[3].setData(
                    Qt.ItemDataRole.UserRole,
                    ";".join(f"{p.account.id}|{p.security.id}" for p in unpriced),
                )
                if len(unpriced) > 1:
                    cells[3].setToolTip(
                        "Type the total you paid across "
                        + ", ".join(p.account.name for p in unpriced)
                        + ". Pyggy splits it by shares."
                    )
            if h.cushion is not None:
                cells[8].setData(
                    CUSHION_ROLE,
                    (
                        float(h.cushion),
                        float(h.below_cost) if h.below_cost is not None else None,
                        hide,
                    ),
                )
            for c, item in enumerate(cells):
                self.hold.setItem(r, c, item)
        footer = [
            _item("Total", False),
            _item(""),
            _item(""),
            _item(fmt.money(t.cost, hidden=hide) + " paid"),
            _item(""),
            _item(fmt.money(t.value, hidden=hide)),
            _item(fmt.signed_money(t.gain, hidden=hide)),
            _item(_pct(t.gain_pct)),
            _item(""),
        ]
        for c, item in enumerate(footer):
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            self.hold.setItem(len(rows), c, item)
        # The fund's name takes the room left; its full name is in the hover.
        _fit(self.hold, len(rows) + 1, fixed={8: 110})
        for r, h in enumerate(rows):
            cell = self.hold.item(r, 0)
            if cell is not None:
                cell.setToolTip(h.name)
        self._loading = False

    def _prices(self, positions: list[Position], hide: bool) -> None:
        self._loading = True
        seen: dict[str, Position] = {}
        for p in positions:
            if not p.security.is_cash_equivalent and p.security.type != "balance":
                seen.setdefault(p.security.id, p)
        self.prices.setRowCount(len(seen))
        for r, (sid, p) in enumerate(seen.items()):
            name = p.security.ticker or p.name
            first = _item(name, False)
            first.setData(Qt.ItemDataRole.UserRole, sid)
            now = QTableWidgetItem(f"${p.price:,.2f}")
            now.setTextAlignment(RIGHT)
            if p.test_price:
                now.setBackground(theme.manager().color("sel"))
            self.prices.setItem(r, 0, first)
            self.prices.setItem(r, 1, now)
            self.prices.setItem(r, 2, _item(f"${p.price:,.2f}", muted=True))
            when = p.price_as_of.strftime("%b %d").replace(" 0", " ") if p.price_as_of else "–"
            self.prices.setItem(r, 3, _item(when, muted=True))
        _fit(self.prices, len(seen))
        self.reset.setEnabled(bool(self.tests))
        self._loading = False

    def _buys(self, data: HoldingsData, hide: bool) -> None:
        self.buys.setRowCount(len(data.buys))
        for r, b in enumerate(data.buys):
            cells = [
                _item(f"{b.day:%b} {b.day.day}", False),
                _item(b.account, False, True),
                _item(b.fund + (" (reinvested)" if b.reinvested else ""), False),
                _item(f"{b.shares:,.3f}"),
                _item(fmt.money(b.paid, hidden=hide, cents=True)),
                _item(fmt.money(b.price_paid, cents=True)),
                _item(fmt.money(b.price_now, cents=True) if b.price_now else "–"),
                _item(fmt.signed_money(b.gain, hidden=hide) if b.gain is not None else "–"),
                _item(_pct(b.gain_pct)),
            ]
            for c, item in enumerate(cells):
                self.buys.setItem(r, c, item)
        _fit(self.buys, len(data.buys))
        self.buy_card.setVisible(bool(data.buys))

    def _price_entered(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() != 1:
            return
        first = self.prices.item(item.row(), 0)
        sid = first.data(Qt.ItemDataRole.UserRole) if first is not None else None
        if sid is None:
            return
        try:
            price = Decimal(item.text().replace("$", "").replace(",", ""))
        except InvalidOperation:
            return
        if price > 0:
            self.tests[str(sid)] = price  # test prices are never saved
            self.on_test(dict(self.tests))

    def _reset(self) -> None:
        self.tests.clear()
        self.on_test({})

    def _cost_entered(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() != 3:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            return
        try:
            paid = Decimal(item.text().replace("$", "").replace(",", ""))
        except InvalidOperation:
            return

        keys = str(key).split(";")
        if len(keys) == 1:
            split = {keys[0]: paid}
        else:  # one fund in several accounts: the total, split by shares
            from pyggy.viewmodels.investing import split_paid

            positions = self.data.positions if self.data is not None else ()
            missing = [p for p in positions if f"{p.account.id}|{p.security.id}" in keys]
            split = split_paid(paid, missing)

        def save(db: Database) -> None:
            costs = planning.get_setting(db, "entered_costs", {}) or {}
            for k, v in split.items():
                costs[k] = str(v)
            planning.set_setting(db, "entered_costs", costs)

        self.window_ref.write(save, "Saved what you paid. It's used on Retirement and Investments.")


class WhatIfView(QWidget):
    """Market slider, money in and growth, RSU what-if."""

    def __init__(self) -> None:
        super().__init__()
        self.data: HoldingsData | None = None
        self.amounts_hidden = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.mkt = Card("What if the market moves?")
        self.mkt.add_header_widget(tag("what-if", "quiet"))
        self.mkt_label = label("", "cardFigure")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(-40, 40)
        self.slider.setValue(0)  # today's market: move it to try a drop or a rise
        self.slider.setAccessibleName("Market changes by")
        self.slider.valueChanged.connect(self._render)
        self.mkt.body.addWidget(label("Market changes by", muted=True))
        self.mkt.body.addWidget(self.mkt_label)
        self.mkt.body.addWidget(self.slider)
        ends = QHBoxLayout()
        ends.addWidget(label("−40%", "label"))
        ends.addStretch()
        ends.addWidget(label("+40%", "label"))
        self.mkt.body.addLayout(ends)
        self.mkt_table = make_table(["", "Today", "After", "Change"])
        self.mkt.body.addWidget(self.mkt_table)
        self.mkt.body.addWidget(
            label(
                "Bond funds, stable value and cash don’t move. Main funds "
                "are everything outside the 401(k).",
                muted=True,
                wrap=True,
            )
        )
        self.grow = Card("Money in and growth")
        self.grow.add_header_widget(tag("est.", "est"))
        self.grow_chart = TimeChart(210)
        self.grow.body.addWidget(self.grow_chart)
        controls = QHBoxLayout()
        self.inv_year = self._slider(controls, "Investing a year", 0, 100, 30, "k")
        self.grow_rate = self._slider(controls, "Growth a year", 3, 10, 7, "%")
        self.years = self._slider(controls, "Years", 5, 40, 20, "")
        self.grow.body.addLayout(controls)
        self.grow_note = label("", muted=True, wrap=True)
        self.grow.body.addWidget(self.grow_note)
        top.addWidget(self.mkt, 1)
        top.addWidget(self.grow, 2)
        lay.addLayout(top)

        self.rsu = Card("RSU what-if")
        self.rsu.add_header_widget(tag("Hypothetical, not in net worth", "quiet"))
        self.rsu_text = label("", wrap=True)
        self.rsu_price = self._slider_row(self.rsu.body, "Share price", 1, 500, 50)
        self.rsu_tax = self._slider_row(self.rsu.body, "Tax rate", 10, 55, 35)
        self.rsu_tax.sliderMoved.connect(lambda _v: setattr(self, "_tax_moved", True))
        self.rsu.body.addWidget(self.rsu_text)
        self.rsu_table = make_table(["Year", "Shares", "Status", "Before tax", "After tax"])
        self.rsu.body.addWidget(self.rsu_table)
        self.rsu_empty = label(
            "Add a grant in Settings (shares, vesting years) to see what it "
            "could be worth at different prices.",
            muted=True,
            wrap=True,
        )
        self.rsu.body.addWidget(self.rsu_empty)
        lay.addWidget(self.rsu)
        lay.addStretch()

    def _slider(
        self, row: QHBoxLayout, title: str, lo: int, hi: int, value: int, unit: str
    ) -> QSlider:
        box = QVBoxLayout()
        head = label(f"{title}", muted=True)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        slider.setValue(value)
        slider.setAccessibleName(title)
        figure = label("", "cardFigure")
        slider.valueChanged.connect(
            lambda v: figure.setText(f"{v}{unit}" if unit != "k" else f"${v}k")
        )
        slider.valueChanged.connect(self._render)
        figure.setText(f"{value}{unit}" if unit != "k" else f"${value}k")
        box.addWidget(head)
        box.addWidget(figure)
        box.addWidget(slider)
        row.addLayout(box)
        return slider

    def _slider_row(self, parent: QVBoxLayout, title: str, lo: int, hi: int, value: int) -> QSlider:
        row = QHBoxLayout()
        row.addWidget(label(title, muted=True))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(lo, hi)
        slider.setValue(value)
        slider.setAccessibleName(title)
        slider.valueChanged.connect(self._render)
        row.addWidget(slider, 1)
        parent.addLayout(row)
        return slider

    def show_data(self, data: HoldingsData, hide: bool) -> None:
        self.data, self.amounts_hidden = data, hide
        if data.rsu_price:
            self.rsu_price.blockSignals(True)
            self.rsu_price.setValue(int(data.rsu_price))
            self.rsu_price.blockSignals(False)
        if data.rsu_tax_default is not None and not getattr(self, "_tax_moved", False):
            self.rsu_tax.blockSignals(True)
            self.rsu_tax.setValue(round(float(data.rsu_tax_default) * 100))
            self.rsu_tax.blockSignals(False)
            self.rsu_tax.setToolTip(data.rsu_tax_basis)
        self._render()

    def _render(self) -> None:
        data = self.data
        if data is None:
            return
        hide = self.amounts_hidden
        change = Decimal(self.slider.value()) / 100
        self.mkt_label.setText(f"{'+' if change >= 0 else '−'}{abs(change):.0%}")
        rows = market_what_if(list(data.positions), change)
        self.mkt_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(
                [
                    row.group,
                    fmt.money(row.today, hidden=hide),
                    fmt.money(row.after, hidden=hide),
                    fmt.signed_money(row.change, hidden=hide),
                ]
            ):
                self.mkt_table.setItem(r, c, _item(text, c > 0))
        _fit(self.mkt_table, len(rows))

        start = data.totals.value
        yearly = Decimal(self.inv_year.value() * 1000)
        rate = Decimal(self.grow_rate.value()) / 100
        years = self.years.value()
        proj = project(start, yearly / 12, rate, Decimal("0.025"), years * 12)
        pts = list(range(0, years * 12 + 1, 12))
        base = [float(start)] * len(pts)
        new = [float(start + proj.new_money[m] / ((Decimal("1.025")) ** (m // 12))) for m in pts]
        total = [float(proj.real[m]) for m in pts]
        self.grow_chart.set_data(
            len(pts),
            [Series(total, "a3", label="Total")],
            [Band([0.0] * len(pts), base, "a1"), Band(base, new, "a2"), Band(new, total, "k401")],
            x_labels={0: "Today", len(pts) - 1: f"In {years} years"},
            tips=[
                (
                    ("Today" if i == 0 else f"Year {i}"),
                    [
                        ("Today’s money", fmt.money(Decimal(str(base[i])))),
                        ("New money", fmt.money(Decimal(str(new[i] - base[i])))),
                        ("Market growth", fmt.money(Decimal(str(total[i] - new[i])))),
                        ("Total", fmt.money(Decimal(str(total[i])))),
                    ],
                )
                for i in range(len(pts))
            ],
            hidden=hide,
        )
        share = (total[-1] - new[-1]) / total[-1] if total[-1] else 0
        self.grow_note.setText(
            f"In today’s dollars, with 2.5% inflation. New money rises with inflation each year."
            f" Growth’s share at the end: {share:.0%}."
        )

        grant = data.rsu
        self.rsu_table.setVisible(grant is not None)
        self.rsu_text.setVisible(grant is not None)
        for slider in (self.rsu_price, self.rsu_tax):
            slider.parentWidget()  # the rows live in the card body
            slider.setVisible(grant is not None)
        for lbl in self.rsu.findChildren(QLabel):
            if lbl.text() in ("Share price", "Tax rate"):
                lbl.setVisible(grant is not None)
        self.rsu_empty.setVisible(grant is None)
        if grant is None:
            return
        price = Decimal(self.rsu_price.value())
        tax = Decimal(self.rsu_tax.value()) / 100
        v = value_grant(grant, price, tax)
        company = (
            f" Company would be worth {fmt.money(v.company_value)}." if v.company_value else ""
        )
        self.rsu_text.setText(
            f"At {fmt.money(price, cents=True)} a share and a {tax:.0%} tax rate: still to vest, "
            f"before tax {fmt.money(v.unvested_before_tax, hidden=hide)}, after tax, est. "
            f"{fmt.money(v.unvested_after_tax, hidden=hide)}.{company} Vested so far "
            f"{grant.vested_shares:,.0f} of {grant.total_shares:,.0f}."
        )
        self.rsu_table.setRowCount(len(v.rows))
        for r, (year, before, after) in enumerate(v.rows):
            for c, text in enumerate(
                [
                    str(year.year),
                    f"{year.shares:,.0f}",
                    "Vested" if year.vested else "To vest",
                    fmt.money(before, hidden=hide),
                    fmt.money(after, hidden=hide),
                ]
            ):
                self.rsu_table.setItem(r, c, _item(text, c not in (0, 2)))
        _fit(self.rsu_table, len(v.rows))


class IncomeView(QWidget):
    """Dividend income, taxable account, history."""

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.div = Card("Dividend income")
        self.div_time = tag("", "est")
        self.div.add_header_widget(self.div_time)
        self.div_figs = label("", wrap=True)
        self.div.body.addWidget(self.div_figs)
        self.div_table = make_table(["Holding", "Per share", "A year", "Taxable", "Received"])
        self.div.body.addWidget(self.div_table)
        self.div.body.addWidget(
            label(
                "401(k) funds keep their dividends inside the fund, so they aren’t listed.",
                muted=True,
                wrap=True,
            )
        )
        self.tax = Card("Taxable account")
        self.tax.add_header_widget(tag("For awareness, not advice", "quiet"))
        self.tax_text = label("", wrap=True)
        self.tax.body.addWidget(self.tax_text)
        row.addWidget(self.div, 3)
        row.addWidget(self.tax, 2)
        lay.addLayout(row)
        self.hist = Card("History")
        self.hist_count = tag("", "quiet")
        self.hist.add_header_widget(self.hist_count)
        self.hist_table = make_table(["Date ▾", "Value", "You paid", "Gain"])
        self.hist.body.addWidget(self.hist_table)
        lay.addWidget(self.hist)
        lay.addStretch()

    def show_data(self, data: HoldingsData, hide: bool, today_year: int) -> None:
        divs = data.dividends
        yearly = sum((d.yearly for d in divs), Decimal(0))
        taxable = sum((d.taxable for d in divs), Decimal(0))
        received = sum((d.received_this_year for d in divs), Decimal(0))
        self.div_time.setText("est.")
        self.div_figs.setText(
            f"A year {fmt.money(yearly, hidden=hide)} · a month "
            f"{fmt.money(yearly / 12, hidden=hide)} · taxable part "
            f"{fmt.money(taxable, hidden=hide)} · received in {today_year} "
            f"{fmt.money(received, hidden=hide)}"
        )
        self.div_table.setRowCount(len(divs))
        for r, d in enumerate(divs):
            for c, text in enumerate(
                [
                    d.name,
                    fmt.money(d.per_share, cents=True) if d.per_share else "–",
                    fmt.money(d.yearly, hidden=hide),
                    fmt.money(d.taxable, hidden=hide),
                    fmt.money(d.received_this_year, hidden=hide),
                ]
            ):
                self.div_table.setItem(r, c, _item(text, c > 0))
        _fit(self.div_table, len(divs))
        t = data.totals
        below = [b for b in data.buys if b.gain is not None and b.gain < 0]
        lines = [
            f"Unrealized gain: {fmt.signed_money(t.taxable_gain, hidden=hide)} (only taxed "
            "if you sell).",
            f"Dividends in {today_year}: {fmt.money(taxable, hidden=hide)} taxable, est.",
        ]
        if below:
            lines.append(
                "Recent buys below what you paid: "
                + "; ".join(
                    f"{b.day:%b} {b.day.day}, {b.fund} {fmt.signed_money(b.gain, hidden=hide)}"
                    for b in below[:3]
                )
                + "."
            )
        else:
            lines.append("Recent buys below what you paid: none right now.")
        self.tax_text.setText("\n".join(lines))
        hist = data.history
        self.hist_count.setText(f"{len(hist)} snapshot{'s' if len(hist) != 1 else ''}")
        self.hist_table.setRowCount(len(hist))
        for r, h in enumerate(hist):
            for c, text in enumerate(
                [
                    h.as_of.strftime("%b %d, %Y").replace(" 0", " "),
                    fmt.thousands(h.value, hidden=hide),
                    fmt.thousands(h.paid, hidden=hide),
                    fmt.signed_thousands(h.gain, hidden=hide, cents=False),
                ]
            ):
                self.hist_table.setItem(r, c, _item(text, c > 0))
        _fit(self.hist_table, len(hist))
