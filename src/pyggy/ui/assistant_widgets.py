"""The assistant's answer pieces (canvas "Assistant"): the scenario card with its six live
inputs, Compare, the model's view block, a proposed change, and the thinking state.

Every figure on these comes from Pyggy (``viewmodels.whatif``); moving a slider recomputes the
card on the spot. Nothing here saves anything, except "Change it" on a proposed budget.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from finance_core.whatif import WhatIf
from pyggy.ui import theme
from pyggy.ui.charts import Series, TimeChart
from pyggy.ui.widgets import Card, SegmentedSwitch, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.whatif import Card as WhatIfCard
from pyggy.viewmodels.whatif import Plan, build_card, build_compare

if TYPE_CHECKING:
    from pyggy.viewmodels.snapshot import AppSnapshot

ZERO = Decimal(0)


def _money(v: Any, hide: bool) -> str:
    return fmt.money(v, hidden=hide) if isinstance(v, Decimal) else "–"


def _cell(kind: str, v: Any, hide: bool) -> str:
    if v is None:
        return "–"
    if kind == "share":
        return f"{v[0]} {v[1]:.0%}"
    if kind == "date":
        return f"{v:%b %Y}" if isinstance(v, date) else str(v)
    return _money(v, hide)


def _change(kind: str, a: Any, b: Any, hide: bool) -> str:
    if kind == "money" and isinstance(a, Decimal) and isinstance(b, Decimal):
        d = b - a
        if d == 0:
            return "–"
        return ("+" if d > 0 else "−") + fmt.money(abs(d), hidden=hide)
    if kind == "date" and isinstance(a, date) and isinstance(b, date):
        months = (b.year - a.year) * 12 + b.month - a.month
        if months == 0:
            return "same"
        return f"{abs(months) // 12}y {abs(months) % 12}m {'later' if months > 0 else 'sooner'}"
    if kind == "share" and a and b:
        return f"{(b[1] - a[1]) * 100:+.0f} pts" if a[0] == b[0] else f"now {b[0]}"
    return ""


class _LiveSlider(QWidget):
    changed = Signal()

    def __init__(
        self, title: str, lo: int, hi: int, value: int, show: Callable[[int], str]
    ) -> None:
        super().__init__()
        self.show_value = show
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.addWidget(label(title, muted=True))
        self.figure = label("", "cardFigure")
        head.addStretch()
        head.addWidget(self.figure)
        lay.addLayout(head)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setValue(value)
        self.slider.valueChanged.connect(self._moved)
        lay.addWidget(self.slider)
        self._moved(value)

    def _moved(self, v: int) -> None:
        self.figure.setText(self.show_value(v))
        self.changed.emit()

    def value(self) -> int:
        return int(self.slider.value())

    def set_value(self, v: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.slider.blockSignals(False)
        self.figure.setText(self.show_value(v))


class ScenarioCard(Card):
    """Title, six live inputs, the Now / After / Change rows, the years chart, "Open in
    Retirement". ``open_in_retirement(title, invested_change, more_a_month)``."""

    def __init__(
        self,
        snapshot: AppSnapshot,
        whatif: WhatIf,
        *,
        plan: Plan | None,
        gains_tax: Callable[[Decimal], Decimal] | None,
        hide: bool,
        open_in_retirement: Callable[[str, Decimal, Decimal], None] | None = None,
        compact: bool = False,
    ) -> None:
        super().__init__("")
        self.snapshot, self.start, self.plan, self.gains_tax = snapshot, whatif, plan, gains_tax
        self.amounts_hidden = hide
        self.open_cb = open_in_retirement
        self.card: WhatIfCard | None = None
        self.title_label = self.title  # the card's own title, kept in step with the sliders
        self.title_label.setWordWrap(True)
        self.add_header_widget(label("what-if, est.", muted=True))
        self.add_header_widget(button("Reset", self.reset))

        held = sorted({h for h in self._held()})
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        self.s_market = _LiveSlider(
            "Market moves", -50, 50, int(whatif.market_move * 100), lambda v: f"{v:+d}%"
        )
        sell = whatif.sell or (held[0] if held else "")
        self.sell_symbol = sell
        self.s_sell = _LiveSlider(
            f"Sell this much {sell}", 0, 100, int(whatif.sell_share * 100), lambda v: f"{v}%"
        )
        self.buy = QComboBox()
        choices = [c for c in dict.fromkeys([whatif.buy, *held]) if c and c != sell]
        for c in choices:
            self.buy.addItem(c, c)
        self.buy.addItem("Keep it as cash", "")
        self.buy.setCurrentIndex(0 if whatif.buy else self.buy.count() - 1)
        self.buy.currentIndexChanged.connect(lambda _i: self._update())
        self.s_more = _LiveSlider(
            "Invest more a month",
            0,
            60,
            int(whatif.more_monthly / 50),
            lambda v: fmt.money(Decimal(v * 50), hidden=False),
        )
        self.s_years = _LiveSlider("Over", 1, 40, whatif.years, lambda v: f"{v} years")
        self.when = SegmentedSwitch(["Before the move", "After"])
        self.when.set_current(1 if whatif.sell_after_move else 0)
        self.when.changed.connect(lambda _i: self._update())
        buy_box = QVBoxLayout()
        buy_box.addWidget(label("Buy with it", muted=True))
        buy_box.addWidget(self.buy)
        when_box = QVBoxLayout()
        when_box.addWidget(label("When you sell", muted=True))
        when_box.addWidget(self.when)
        cols = 2 if compact else 3
        items: list[QWidget | QVBoxLayout] = [
            self.s_market,
            self.s_sell,
            buy_box,
            self.s_more,
            self.s_years,
            when_box,
        ]
        for i, item in enumerate(items):
            gr, gc = divmod(i, cols)
            if isinstance(item, QWidget):
                grid.addWidget(item, gr, gc)
            else:
                grid.addLayout(item, gr, gc)
        for s in (self.s_market, self.s_sell, self.s_more, self.s_years):
            s.changed.connect(self._update)
        self.body.addLayout(grid)

        self.rows = QGridLayout()
        self.rows.setHorizontalSpacing(18)
        self.body.addLayout(self.rows)
        self.chart = TimeChart(150 if compact else 180)
        self.body.addWidget(self.chart)
        self.half = label("", muted=True, wrap=True)
        self.body.addWidget(self.half)
        self.notes = label("", muted=True, wrap=True)
        self.body.addWidget(self.notes)
        self.footer = label("", muted=True, wrap=True)
        self.body.addWidget(self.footer)
        if open_in_retirement is not None:
            row = QHBoxLayout()
            row.addStretch()
            row.addWidget(button("Open in Retirement \u203a", self._open, kind="link"))
            self.body.addLayout(row)
        self._update()

    def _held(self) -> list[str]:
        from pyggy.viewmodels.whatif import holdings_for

        return [
            h.symbol
            for h in holdings_for(self.snapshot)
            if h.account != "workplace" and not h.symbol.startswith("BALANCE:")
        ]

    def current(self) -> WhatIf:
        return WhatIf(
            market_move=Decimal(self.s_market.value()) / 100,
            sell=self.sell_symbol,
            sell_share=Decimal(self.s_sell.value()) / 100,
            buy=str(self.buy.currentData() or ""),
            more_monthly=Decimal(self.s_more.value() * 50),
            years=self.s_years.value(),
            sell_after_move=self.when.current() == 1,
        )

    def reset(self) -> None:
        w = self.start
        self.s_market.set_value(int(w.market_move * 100))
        self.s_sell.set_value(int(w.sell_share * 100))
        self.s_more.set_value(int(w.more_monthly / 50))
        self.s_years.set_value(w.years)
        self.when.set_current(1 if w.sell_after_move else 0)
        idx = self.buy.findData(w.buy)
        self.buy.setCurrentIndex(idx if idx >= 0 else self.buy.count() - 1)
        self._update()

    def _update(self) -> None:
        card = build_card(self.snapshot, self.current(), self.plan, self.gains_tax)
        self.card = card
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        if card is None:
            self.title_label.setText("There are no investments to run a what-if on.")
            return
        self.title_label.setText(card.title)
        hide = self.amounts_hidden
        for c, text in enumerate(("", "Now", "After", "Change")):
            self.rows.addWidget(label(text, muted=True), 0, c)
        for i, row in enumerate(card.rows, start=1):
            self.rows.addWidget(label(row.label), i, 0)
            self.rows.addWidget(label(_cell(row.kind, row.now, hide)), i, 1)
            self.rows.addWidget(label(_cell(row.kind, row.after, hide)), i, 2)
            self.rows.addWidget(
                label(_change(row.kind, row.now, row.after, hide), muted=True), i, 3
            )
        n = len(card.keep_path.yearly)
        self.chart.set_data(
            n,
            [
                Series([float(v) for v in card.keep_path.yearly], "muted", "dashed", label="Now"),
                Series([float(v) for v in card.after_path.yearly], "inv", label="After"),
            ],
            x_labels={0: "Now", n - 1: f"{card.whatif.years} yrs"},
            hidden=hide,
        )
        res = card.result
        if res.bought and card.quit_if_fell_by_half:
            self.half.setText(
                f"If {res.whatif.buy} fell by half: investments "
                f"{fmt.money(res.after_if_fell_by_half, hidden=hide)}, When to quit "
                f"{card.quit_if_fell_by_half:%b %Y}."
            )
        else:
            self.half.setText("")
        self.notes.setText(" ".join(card.notes))
        self.footer.setText(
            "Net worth chart in today’s money. "
            + card.footer
            + (f" {res.tax_basis}" if res.tax else "")
        )

    def _open(self) -> None:
        if self.card is not None and self.open_cb is not None:
            self.open_cb(self.card.title, self.card.result.change, self.card.whatif.more_monthly)


class CompareWidget(Card):
    """Keep against switch, both after the same market move, with one slider for how the new
    holding grows; shows the amount ahead and the growth where they're level."""

    def __init__(
        self,
        snapshot: AppSnapshot,
        whatif: WhatIf,
        *,
        plan: Plan | None,
        gains_tax: Callable[[Decimal], Decimal] | None,
        hide: bool,
    ) -> None:
        super().__init__("")
        self.snapshot, self.whatif, self.plan, self.gains_tax, self.amounts_hidden = (
            snapshot,
            whatif,
            plan,
            gains_tax,
            hide,
        )
        self.title_label = self.title
        self.add_header_widget(label("what-if, est.", muted=True))
        r = snapshot.retirement
        base = int((plan.growth if plan else (r.growth_default if r else Decimal("0.07"))) * 100)
        self.s_growth = _LiveSlider(
            f"How {whatif.buy or 'it'} grows a year", -20, 30, base, lambda v: f"{v}%"
        )
        self.s_growth.changed.connect(self._update)
        self.body.addWidget(self.s_growth)
        self.cols = QGridLayout()
        self.body.addLayout(self.cols)
        self.result = label("", wrap=True)
        self.body.addWidget(self.result)
        self.body.addWidget(
            label(
                f"Both start after a {whatif.market_move:+.0%} market move. Everything else grows "
                f"{base}% a year, from Settings.",
                muted=True,
                wrap=True,
            )
        )
        self._update()

    def _update(self) -> None:
        g = Decimal(self.s_growth.value()) / 100
        c = build_compare(self.snapshot, self.whatif, g, self.plan, self.gains_tax)
        while self.cols.count():
            item = self.cols.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        if c is None:
            self.title_label.setText("Nothing to compare")
            return
        self.title_label.setText(c.title)
        comp, hide = c.comparison, self.amounts_hidden
        for col, (name, path) in enumerate(((c.keep_label, comp.keep), (c.buy_name, comp.switch))):
            self.cols.addWidget(label(name, muted=True), 0, col)
            self.cols.addWidget(label(fmt.money(path.end, hidden=hide), "cardFigure"), 1, col)
        ahead = comp.ahead
        text = (
            f"After {c.years} years, switching is "
            f"{fmt.money(abs(ahead), hidden=hide)} {'ahead' if ahead >= 0 else 'behind'}, in "
            "today’s money."
        )
        if comp.level_growth is not None:
            text += f" They come out level if {c.buy_name} grows {comp.level_growth:.1%} a year."
        self.result.setText(text)


class ViewBlock(QFrame):
    """The model's view: dashed outline, tinted, square top-left corner, its initial, its name
    and "opinion". Pyggy's pieces have no outline; shape and words carry the difference."""

    def __init__(self, model: str, text: str, try_it: Callable[[], None] | None = None) -> None:
        super().__init__()
        name = model_name(model)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        head = QHBoxLayout()
        badge = QLabel(name[:1].upper())
        badge.setFixedSize(22, 22)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet("border: 1px dashed palette(mid); border-radius: 11px;")
        head.addWidget(badge)
        head.addWidget(label(f"{name}’s view", name="cardTitle"))
        head.addWidget(label("opinion", muted=True))
        head.addStretch()
        lay.addLayout(head)
        lay.addWidget(label(text, wrap=True))
        if try_it is not None:
            lay.addWidget(button("Try it as a what-if", try_it, kind="link"))
        lay.addWidget(label("The model wrote this. It isn’t one of Pyggy’s figures.", muted=True))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = theme.manager()
        tint = m.color("soft")
        p.setBrush(tint)
        pen = QPen(m.color("muted"), 1.2, Qt.PenStyle.DashLine)
        p.setPen(pen)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = 14.0
        path = QPainterPath()
        path.moveTo(r.left(), r.top())  # the square corner
        path.lineTo(r.right() - rad, r.top())
        path.quadTo(r.right(), r.top(), r.right(), r.top() + rad)
        path.lineTo(r.right(), r.bottom() - rad)
        path.quadTo(r.right(), r.bottom(), r.right() - rad, r.bottom())
        path.lineTo(r.left() + rad, r.bottom())
        path.quadTo(r.left(), r.bottom(), r.left(), r.bottom() - rad)
        path.closeSubpath()
        p.drawPath(path)
        p.end()


def model_name(model: str) -> str:
    """'qwen3:30b' -> 'Qwen'."""
    base = model.split("/")[-1].split(":")[0].split("-")[0]
    return (base[:1].upper() + base[1:]) if base else "The model"


class ChangeCard(Card):
    """A proposed change, such as a budget: old and new, "Change it" and "Not now"."""

    def __init__(
        self, proposal: dict[str, Any], hide: bool, apply: Callable[[dict[str, Any]], None]
    ) -> None:
        super().__init__(f"Change the {proposal.get('category')} budget?")
        row = QHBoxLayout()
        old, new = Decimal(str(proposal.get("old"))), Decimal(str(proposal.get("new")))
        row.addWidget(label(f"{fmt.money(old, hidden=hide)} a month", muted=True))
        row.addWidget(label("→"))
        row.addWidget(label(f"{fmt.money(new, hidden=hide)} a month", "cardFigure"))
        row.addStretch()
        self.body.addLayout(row)
        buttons = QHBoxLayout()
        self.yes = button("Change it", lambda: self._decide(True), kind="primary")
        self.no = button("Not now", lambda: self._decide(False))
        buttons.addWidget(self.yes)
        buttons.addWidget(self.no)
        buttons.addStretch()
        self.body.addLayout(buttons)
        self.note = label("Nothing changes until you say so.", muted=True)
        self.body.addWidget(self.note)
        self.proposal, self.apply = proposal, apply

    def _decide(self, yes: bool) -> None:
        self.yes.setEnabled(False)
        self.no.setEnabled(False)
        if yes:
            self.apply(self.proposal)
            self.note.setText("Changed.")
        else:
            self.note.setText("Left as it was.")


class ThinkingWidget(QFrame):
    """Under 3 seconds: Monty thinking and "Thinking". Over that: the steps, ticked off as they
    really finish, the time so far, and the usual time measured on this computer."""

    def __init__(
        self,
        question: str,
        usual: tuple[float, float] | None,
        stop: Callable[[], None],
        figures_only: Callable[[], None],
    ) -> None:
        super().__init__()
        from pyggy.ui.monty import Monty

        lay = QHBoxLayout(self)
        self.monty = Monty(64)
        self.monty.set_mood("thinking")
        lay.addWidget(self.monty, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.title = label("Thinking", name="cardTitle")
        col.addWidget(self.title)
        self.steps = QVBoxLayout()
        col.addLayout(self.steps)
        self.time = label("", muted=True)
        col.addWidget(self.time)
        row = QHBoxLayout()
        row.addWidget(button("Stop", stop))
        row.addWidget(button("Show just the figures", figures_only, kind="link"))
        row.addStretch()
        col.addLayout(row)
        lay.addLayout(col, 1)
        self.usual = usual
        self.seconds = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)

    def add_step(self, text: str) -> None:
        self.steps.addWidget(label(f"✓ {text}"))

    def _tick(self) -> None:
        self.seconds += 1
        if self.seconds < 3:
            return
        self.title.setText("Working on it")
        m, s = divmod(self.seconds, 60)
        so_far = f"{m} min {s} s so far." if m else f"{s} s so far."
        if self.usual:
            lo, hi = self.usual
            so_far += f" Answers like this usually take {_span(lo, hi)} on this computer."
        self.time.setText(so_far)

    def stop(self) -> None:
        self.timer.stop()


def _span(lo: float, hi: float) -> str:
    if hi < 60:
        return f"{int(lo)} to {int(hi) or 1} seconds"
    return f"{max(1, round(lo / 60))} to {max(1, round(hi / 60))} minutes"


def proposals_in(lookups: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        lk["result"]["proposal"]
        for lk in lookups
        if isinstance(lk.get("result"), dict) and "proposal" in lk["result"]
    ]


def whatif_args(lookups: Sequence[dict[str, Any]]) -> list[WhatIf]:
    from pyggy.assistant.tools import whatif_from

    return [whatif_from(lk.get("args") or {}) for lk in lookups if lk.get("tool") == "what_if"]


def with_years(w: WhatIf, years: int) -> WhatIf:
    return replace(w, years=years)
