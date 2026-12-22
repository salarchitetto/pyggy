"""Property, for people who own (canvas "Property").

Shown when first run or Settings says the household owns a home, a rental or land.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from finance_core.property import (
    add_months,
    equity_path,
    interest_to_payoff,
    months_to_payoff,
    this_month,
    typical_month,
)
from pyggy.services import property as property_service
from pyggy.ui.charts import Band, Meter, Series, TimeChart
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, SegmentedSwitch, Summary, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.property import PropertyData, PropertyItem, refinance_line, summary
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow

KINDS = (("Home", "home"), ("Rental", "rental"), ("Land", "land"))


def _clear(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is not None and item.widget() is not None:
            item.widget().deleteLater()  # type: ignore[union-attr]


def _row(left: str, right: str, *, bold: bool = False, muted: bool = False) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 2)
    a, b = label(left, muted=muted), label(right)
    b.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    lay.addWidget(a, 1)
    lay.addWidget(b)
    if bold:
        for x in (a, b):
            f = x.font()
            f.setWeight(QFont.Weight.DemiBold)
            x.setFont(f)
    return w


class PropertyDialog(QDialog):
    """Add or edit a property. Every field can be left empty."""

    FIELDS = (
        ("name", "Address or name"),
        ("value", "What it’s worth, your figure ($)"),
        ("bought_year", "Year you bought it"),
        ("bought_price", "What you paid ($)"),
        ("loan_balance", "Mortgage still owed ($)"),
        ("loan_rate", "Mortgage rate (%)"),
        ("loan_payment", "Monthly payment, principal and interest ($)"),
        ("tax_year", "Property tax a year ($)"),
        ("insurance_year", "Insurance a year ($)"),
        ("hoa_month", "HOA a month ($)"),
        ("rent_month", "Rent you receive a month ($)"),
        ("other_costs_month", "Upkeep and other costs a month ($)"),
    )

    def __init__(self, parent: QWidget, raw: dict[str, Any] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit property" if raw else "Add a property")
        form = QFormLayout(self)
        self.kind = QComboBox()
        for text, value in KINDS:
            self.kind.addItem(text, value)
        form.addRow("What it is", self.kind)
        self.edits: dict[str, QLineEdit] = {}
        raw = raw or {}
        loan = raw.get("loan") or {}
        current = {
            **raw,
            "value": raw.get("own_value") or raw.get("value"),
            "loan_balance": loan.get("balance"),
            "loan_rate": loan.get("rate"),
            "loan_payment": loan.get("payment"),
        }
        for key, title in self.FIELDS:
            edit = QLineEdit(str(current.get(key) or ""))
            self.edits[key] = edit
            form.addRow(title, edit)
        self.kind.setCurrentIndex(max(0, self.kind.findData(raw.get("kind", "home"))))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def record(self) -> dict[str, Any]:
        def num(key: str) -> str | None:
            text = self.edits[key].text().replace(",", "").replace("$", "").replace("%", "")
            try:
                return str(Decimal(text.strip())) if text.strip() else None
            except InvalidOperation:
                return None

        rec: dict[str, Any] = {
            "name": self.edits["name"].text().strip() or "Property",
            "address": self.edits["name"].text().strip(),
            "kind": self.kind.currentData(),
        }
        if num("value"):
            rec["own_value"] = num("value")
        for key in (
            "bought_price",
            "tax_year",
            "insurance_year",
            "hoa_month",
            "rent_month",
            "other_costs_month",
        ):
            if num(key):
                rec[key] = num(key)
        if num("bought_year"):
            rec["bought_year"] = int(Decimal(num("bought_year") or 0))
        if num("loan_balance"):
            rec["loan"] = {
                "balance": num("loan_balance"),
                "rate": num("loan_rate") or "0",
                "payment": num("loan_payment") or "0",
            }
        return rec


class PropertyPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.data: PropertyData | None = None
        self.selected = 0
        self.ui = UiState()
        lay = scroll_body(self)
        self.example = label("", muted=True)
        lay.addWidget(self.example)
        self.summary = Summary()
        lay.addWidget(self.summary)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.own = Card("What you own")
        self.own_when = tag("")
        self.own.add_header_widget(self.own_when)
        self.span = SegmentedSwitch(["So far", "To payoff"], 0)
        self.span.changed.connect(lambda _i: self._render_chart())
        self.own.add_header_widget(self.span)
        self.own_line = label("", muted=True)
        self.own.body.addWidget(self.own_line)
        self.chart = TimeChart(190)
        self.own.body.addWidget(self.chart)
        row1.addWidget(self.own, 3)
        self.month = Card("A typical month")
        self.month_rows = QVBoxLayout()
        self.month.body.addLayout(self.month_rows)
        row1.addWidget(self.month, 2)
        lay.addLayout(row1)

        self.list_card = Card("Your properties")
        self.list_rows = QVBoxLayout()
        self.list_card.body.addLayout(self.list_rows)
        lay.addWidget(self.list_card)

        row3 = QHBoxLayout()
        row3.setSpacing(8)
        self.mortgage = Card("Mortgage")
        self.mort_rows = QVBoxLayout()
        self.mortgage.body.addLayout(self.mort_rows)
        extra_row = QHBoxLayout()
        extra_row.addWidget(label("Pay extra each month", muted=True))
        self.extra = QSlider(Qt.Orientation.Horizontal)
        self.extra.setRange(0, 40)  # x $50
        self.extra.setAccessibleName("Pay extra each month")
        self.extra.valueChanged.connect(lambda _v: self._render_mortgage())
        extra_row.addWidget(self.extra, 1)
        self.extra_value = label("")
        extra_row.addWidget(self.extra_value)
        self.mortgage.body.addLayout(extra_row)
        self.extra_line = label("", muted=True, wrap=True)
        self.mortgage.body.addWidget(self.extra_line)
        self.refi = label("", muted=True, wrap=True)
        self.mortgage.body.addWidget(self.refi)
        row3.addWidget(self.mortgage, 1)
        self.worth = Card("What it’s worth")
        self.worth_when = tag("")
        self.worth.add_header_widget(self.worth_when)
        self.worth_rows = QVBoxLayout()
        self.worth.body.addLayout(self.worth_rows)
        own_row = QHBoxLayout()
        self.own_figure = QLineEdit()
        self.own_figure.setPlaceholderText("Your own figure, e.g. 450,000")
        own_row.addWidget(self.own_figure, 1)
        own_row.addWidget(button("Use my own figure", self._use_own))
        self.worth.body.addLayout(own_row)
        check_row = QHBoxLayout()
        self.check_btn = button("Check the value", self._check_value)
        check_row.addWidget(self.check_btn)
        check_row.addStretch()
        self.worth.body.addLayout(check_row)
        self.worth.body.addWidget(
            label(
                "From RentCast, checked once a month. An estimate, not an appraisal.",
                muted=True,
                wrap=True,
            )
        )
        row3.addWidget(self.worth, 1)
        lay.addLayout(row3)

        row4 = QHBoxLayout()
        row4.setSpacing(8)
        self.coming = Card("Coming up")
        self.coming_rows = QVBoxLayout()
        self.coming.body.addLayout(self.coming_rows)
        row4.addWidget(self.coming, 1)
        self.repairs = Card("Big repairs to plan for")
        self.repair_rows = QVBoxLayout()
        self.repairs.body.addLayout(self.repair_rows)
        self.savings_line = label("")
        self.repairs.body.addWidget(self.savings_line)
        self.savings = Meter()
        self.savings.setFixedHeight(20)
        self.repairs.body.addWidget(self.savings)
        row4.addWidget(self.repairs, 1)
        lay.addLayout(row4)
        lay.addStretch()
        self.add_btn = button("Add a property", self._add, kind="primary")

    def header_widget(self) -> QWidget | None:
        return self.add_btn

    # -- data ------------------------------------------------------------------------------
    def _item(self) -> PropertyItem | None:
        if not self.data or not self.data.items:
            return None
        self.selected = max(0, min(self.selected, len(self.data.items) - 1))
        return self.data.items[self.selected]

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot, self.ui = snapshot, ui
        self.data = snapshot.owned
        data = self.data
        hide = ui.hide_amounts
        has = bool(data and data.items)
        self.example.setVisible(bool(data and data.example))
        self.example.setText("Example household that owns (made up, not part of your net worth)")
        self.summary.setText(
            summary(data, hidden=hide)
            if data
            else summary(PropertyData(snapshot.generated_at.date(), (), None, None))
        )
        for card in (
            self.own,
            self.month,
            self.list_card,
            self.mortgage,
            self.worth,
            self.coming,
            self.repairs,
        ):
            card.setVisible(has)
        if not has:
            return
        self._render_list()
        self._render_selected()

    def _render_list(self) -> None:
        data = self.data
        if data is None:
            return
        hide = self.ui.hide_amounts
        _clear(self.list_rows)
        words = {2: "Both properties", 3: "All three", 4: "All four"}
        if len(data.items) > 1:
            self.list_rows.addWidget(
                _row(
                    words.get(len(data.items), "All properties"),
                    f"You own {fmt.money(data.equity, hidden=hide)} of "
                    f"{fmt.money(data.value, hidden=hide)}",
                    bold=True,
                )
            )
        for i, item in enumerate(data.items):
            p = item.prop
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 3, 0, 3)
            pick = QPushButton(p.name)
            pick.setCheckable(True)
            pick.setChecked(i == self.selected)
            pick.setProperty("segment", True)
            pick.clicked.connect(partial(self._select, i))
            lay.addWidget(pick)
            lay.addWidget(tag(p.kind.title()))
            lay.addStretch()
            lay.addWidget(
                label(
                    f"You own {fmt.money(p.equity, hidden=hide)} of "
                    f"{fmt.money(p.value, hidden=hide)}"
                )
            )
            meter = Meter()
            meter.setFixedSize(120, 20)
            share = float(p.equity / p.value) if p.value else 0.0
            meter.set_values(max(0.0, min(1.0, share)), -1.0, False, hide)
            lay.addWidget(meter)
            if not item.example:
                lay.addWidget(button("Edit", partial(self._edit, i)))
                lay.addWidget(button("Remove", partial(self._remove, i)))
            self.list_rows.addWidget(row)

    def _select(self, index: int) -> None:
        self.selected = index
        self.extra.setValue(0)
        self._render_list()
        self._render_selected()

    def _render_selected(self) -> None:
        item = self._item()
        if item is None:
            return
        hide = self.ui.hide_amounts
        p = item.prop
        self.own.set_title(f"What you own, {p.name}")
        est = item.estimate or {}
        when = est.get("at", "")[:10]
        self.own_when.setText(f"Values {date.fromisoformat(when):%b %d}, est." if when else "est.")
        self.own_line.setText(
            f"Worth {fmt.money(p.value, hidden=hide)}, owe {fmt.money(p.owed, hidden=hide)}"
        )
        self._render_chart()
        _clear(self.month_rows)
        tm = typical_month(p)
        for name, value in tm.lines:
            self.month_rows.addWidget(
                _row(name, fmt.signed_thousands(value, hidden=hide, cents=False))
            )
        if p.kind == "rental":
            self.month_rows.addWidget(
                _row(
                    "Leaves after its costs",
                    fmt.signed_thousands(tm.net, hidden=hide, cents=False),
                    bold=True,
                )
            )
        else:
            self.month_rows.addWidget(
                _row("All in", fmt.thousands(-tm.net, hidden=hide), bold=True)
            )
        self._render_mortgage()
        self._render_worth(item)
        self._render_coming(item)
        self._render_repairs(item)

    def _render_chart(self) -> None:
        item = self._item()
        if item is None or self.data is None:
            return
        p = item.prop
        today = self.data.today
        if self.span.current() == 0:
            back = max(6, (today.year - p.bought_year) * 12 if p.bought_year else 24)
            path = equity_path(p, today, min(back, 240), 0, list(item.history))
        else:
            n = months_to_payoff(p.loan) if p.loan else 0
            path = equity_path(p, today, 0, min(n or 12, 360))
        values = [float(v) for _d, v, _o in path]
        owed = [float(o) for _d, _v, o in path]
        step = max(1, len(path) // 6)
        labels = {i: f"{d:%b %Y}" for i, (d, _v, _o) in enumerate(path) if i % step == 0}
        labels[len(path) - 1] = "Today" if self.span.current() == 0 else (f"{path[-1][0]:%b %Y}")
        tips = [
            (
                f"{d:%b %Y}",
                [
                    ("Worth", fmt.money(v, hidden=self.ui.hide_amounts)),
                    ("Owe", fmt.money(o, hidden=self.ui.hide_amounts)),
                    ("You own", fmt.money(v - o, hidden=self.ui.hide_amounts)),
                ],
            )
            for d, v, o in path
        ]
        self.chart.set_data(
            len(path),
            [Series(values, "inv"), Series(owed, "takeline", "dashed", 1.5)],
            [Band(owed, values, "k401")],
            x_labels=labels,
            tips=tips,
            hidden=self.ui.hide_amounts,
        )

    def _render_mortgage(self) -> None:
        item = self._item()
        if item is None or self.data is None:
            return
        hide = self.ui.hide_amounts
        loan = item.prop.loan
        _clear(self.mort_rows)
        self.mortgage.setVisible(loan is not None)
        if loan is None:
            return
        split = this_month(loan)
        n = months_to_payoff(loan)
        extra = Decimal(self.extra.value() * 50)
        self.extra_value.setText(fmt.money(extra, hidden=hide))
        today = self.data.today
        self.mort_rows.addWidget(
            _row("Still owed", fmt.money(loan.balance, hidden=hide), bold=True)
        )
        self.mort_rows.addWidget(
            _row("Rate", f"{(loan.rate * 100):.3f}".rstrip("0").rstrip(".") + "% fixed")
        )
        self.mort_rows.addWidget(
            _row("This month, off the loan", fmt.money(split.principal, hidden=hide))
        )
        self.mort_rows.addWidget(
            _row("This month, interest", fmt.money(split.interest, hidden=hide))
        )
        payoff = add_months(today, n) if n is not None else None
        self.mort_rows.addWidget(
            _row("Paid off, est.", f"{payoff:%B %Y}" if payoff else "never at this payment")
        )
        if extra and n is not None:
            n2 = months_to_payoff(loan, extra) or n
            saved = (interest_to_payoff(loan) or Decimal(0)) - (
                interest_to_payoff(loan, extra) or Decimal(0)
            )
            sooner = n - n2
            self.extra_line.setText(
                f"Paid off {add_months(today, n2):%B %Y}, {sooner // 12} years and {sooner % 12} "
                f"months sooner, saving about {fmt.money(saved, hidden=hide)} in interest, est."
            )
        else:
            self.extra_line.setText("")
        self.refi.setText(refinance_line(item, self.data))

    def _render_worth(self, item: PropertyItem) -> None:
        hide = self.ui.hide_amounts
        p = item.prop
        _clear(self.worth_rows)
        est = item.estimate or {}
        when = str(est.get("at") or "")[:10]
        self.worth_when.setText(f"{date.fromisoformat(when):%b %d}, est." if when else "")
        if item.own_value:
            self.worth_rows.addWidget(
                _row("Your own figure", fmt.money(item.own_value, hidden=hide), bold=True)
            )
        if est.get("value"):
            self.worth_rows.addWidget(
                _row(
                    "RentCast estimate",
                    fmt.money(Decimal(str(est["value"])), hidden=hide),
                    bold=not item.own_value,
                )
            )
            if est.get("low") and est.get("high"):
                self.worth_rows.addWidget(
                    _row(
                        "Low to high",
                        f"{fmt.money(Decimal(str(est['low'])), hidden=hide)} to "
                        f"{fmt.money(Decimal(str(est['high'])), hidden=hide)}",
                        muted=True,
                    )
                )
        if p.bought_price and p.bought_year:
            change = (p.value - p.bought_price) / p.bought_price if p.bought_price else 0
            self.worth_rows.addWidget(
                _row(
                    f"Since you bought it in {p.bought_year}",
                    f"{'+' if change >= 0 else '−'}{abs(change):.0%}",
                )
            )
        if item.tax_assessment:
            self.worth_rows.addWidget(
                _row("Tax assessment", fmt.money(item.tax_assessment, hidden=hide))
            )
        self.check_btn.setEnabled(not item.example)
        self.own_figure.setEnabled(not item.example)

    def _render_coming(self, item: PropertyItem) -> None:
        hide = self.ui.hide_amounts
        _clear(self.coming_rows)
        if not item.upcoming:
            self.coming_rows.addWidget(label("Nothing coming up.", muted=True))
        for name, d, amount in item.upcoming:
            self.coming_rows.addWidget(
                _row(
                    f"{name}  ·  {d:%b} {d.day}",
                    fmt.thousands(amount, hidden=hide) if amount is not None else "",
                )
            )

    def _render_repairs(self, item: PropertyItem) -> None:
        hide = self.ui.hide_amounts
        _clear(self.repair_rows)
        year = self.data.today.year if self.data else date.today().year  # noqa: DTZ011
        if not item.prop.repairs:
            self.repair_rows.addWidget(
                label(
                    "Add what was installed when (roof, water heater, "
                    "heating) to see what to plan for.",
                    muted=True,
                    wrap=True,
                )
            )
        for r in sorted(item.prop.repairs, key=lambda x: x.due_from()):
            due = "any time" if r.due_from() <= year else f"from {r.due_from()}"
            self.repair_rows.addWidget(
                _row(
                    f"{r.item}, {item.prop.name}\n{r.installed}. Often lasts {r.low} to {r.high} "
                    "years",
                    due,
                )
            )
        target = item.repair_target
        self.savings.setVisible(bool(target))
        self.savings_line.setVisible(bool(target))
        if target:
            self.savings_line.setText(
                f"Repair savings: {fmt.money(item.repair_saved, hidden=hide)}"
                f" of {fmt.money(target, hidden=hide)}"
            )
            self.savings.set_values(min(1.0, float(item.repair_saved / target)), -1.0, False, hide)

    # -- actions ---------------------------------------------------------------------------
    def _add(self) -> None:
        dialog = PropertyDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        record = dialog.record()
        if self.window_ref.ctx.is_demo:
            record["example"] = True  # the demo never adds anything to net worth

        def work(db: Database) -> None:
            property_service.add_property(db, record)

        self.window_ref.write(work, f"Added {record['name']}.")

    def _edit(self, index: int) -> None:
        if self.data is None:
            return
        raw = dict(self.data.items[index].raw)
        dialog = PropertyDialog(self, raw)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        changes = dialog.record()
        pid = str(raw.get("id"))
        self.window_ref.write(
            lambda db: property_service.update_property(db, pid, changes), "Saved."
        )

    def _remove(self, index: int) -> None:
        if self.data is None:
            return
        item = self.data.items[index]
        if (
            QMessageBox.question(
                self,
                "Remove property",
                f"Remove {item.prop.name}? Its value and mortgage accounts are "
                "archived; their history stays.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        pid = item.prop.id
        self.selected = 0
        self.window_ref.write(lambda db: property_service.remove_property(db, pid), "Removed.")

    def _use_own(self) -> None:
        item = self._item()
        if item is None:
            return
        text = self.own_figure.text().replace(",", "").replace("$", "").strip()
        try:
            value = str(Decimal(text)) if text else None
        except InvalidOperation:
            self.window_ref.notify("That isn’t a number.")
            return
        pid = item.prop.id
        self.own_figure.clear()
        self.window_ref.write(
            lambda db: property_service.update_property(db, pid, {"own_value": value}),
            "Your own figure is used from now on." if value else "Back to the estimate.",
        )

    def _check_value(self) -> None:
        item = self._item()
        if item is None:
            return
        secrets, pid = self.window_ref.ctx.secrets, item.prop.id

        def work(db: Database) -> str:
            try:
                est = property_service.check_value(db, secrets, pid)
            except property_service.TooSoonError as exc:
                return str(exc)
            except Exception as exc:  # no key, quota, network: say so plainly
                return str(exc)
            return f"RentCast estimate: ${Decimal(est['value']):,.0f}."

        def done(message: str) -> None:
            self.window_ref.notify(message)
            self.window_ref.refresh(sync=False)

        self.window_ref.read(work, done)
