"""Finances (canvas "FinancesNext"): net worth, left to spend, where your pay went, and three
cards you can put in any order (to review, checking for the next 30 days, accounts)."""

from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QResizeEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finance_core.dates import Month
from pyggy.services.review import Answer, apply_answer
from pyggy.storage.repos import ledger
from pyggy.ui.charts import FlowChart, FlowData, HeroChart, Series, TimeChart, tooltip_html
from pyggy.ui.pages.common import RIGHT
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, MoneyLabel, SegmentedSwitch, Summary, Tile, button, label, tag
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.finances import (
    FinancesView,
    FlowBreakdown,
    people_summary,
    summary_text,
)
from pyggy.viewmodels.snapshot import AppSnapshot, TxnRow

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow

ROWS = ("Take-home", "Real spending", "Invested", "401(k)", "Left over")
CARDS = ("review", "checking", "accounts")  # the bottom row; the order is saved
REVIEW_ROWS = 4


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


def _shrinkable(w: QWidget) -> None:
    """Let a label give up width in a narrow window instead of widening the page."""
    w.setMinimumWidth(24)
    policy = w.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
    w.setSizePolicy(policy)


def _row(left: str, right: str = "", *, bold: bool = False, muted_mid: str = "") -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 2)
    a = label(left)
    _shrinkable(a)
    lay.addWidget(a, 1)
    if muted_mid:
        mid = label(muted_mid, muted=True)
        lay.addWidget(mid)
    b = label(right)
    b.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    b.setMinimumWidth(70)
    lay.addWidget(b)
    if bold:
        for x in (a, b):
            f = x.font()
            f.setWeight(QFont.Weight.DemiBold)
            x.setFont(f)
    return w


class MoveButtons(QWidget):
    """◀ ▶ on a card while arranging."""

    def __init__(self, on_move: Callable[[int], None]) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        for text, step in (("◀", -1), ("▶", 1)):
            b = QPushButton(text)
            b.setFixedWidth(30)
            b.setAccessibleName("Move left" if step < 0 else "Move right")
            b.clicked.connect(lambda _c=False, s=step: on_move(s))
            lay.addWidget(b)
        self.hide()


class FinancesPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.view: FinancesView | None = None
        self.ui = UiState()
        self.accepted: list[str] = []
        self.arranging = False
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)

        # -- row 1: net worth and left to spend --------------------------------------------
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.t_nw = Tile("hero", "Net worth", lead=True)
        self.range = SegmentedSwitch(["3 months", "6 months", "This year"], 1)
        self.range.setProperty("onHero", True)
        self.range.changed.connect(lambda _i: self._render_net_worth())
        self.t_nw.add_header_widget(self.range)
        self.chart_nw = HeroChart(110)
        self.t_nw.extra.addWidget(self.chart_nw)
        all_years = button("All years \u203a", lambda: window.go_to("net-worth"))
        all_years.setObjectName("heroLink")
        all_years.setFlat(True)
        self.t_nw.extra.addWidget(all_years, 0, Qt.AlignmentFlag.AlignLeft)
        row1.addWidget(self.t_nw, 13)
        self.left = Card("Left to spend")
        self.left_when = tag("")
        self.left.add_header_widget(self.left_when)
        self.left_fig = MoneyLabel(style="lead_figure")
        self.left_of = label("", muted=True)
        fig_row = QHBoxLayout()
        fig_row.addWidget(self.left_fig)
        fig_row.addWidget(self.left_of, 0, Qt.AlignmentFlag.AlignBottom)
        fig_row.addStretch()
        self.left.body.addLayout(fig_row)
        self.left_day = label("", muted=True)
        self.left.body.addWidget(self.left_day)
        self.pace_chart = TimeChart(130)
        self.pace_chart.margins = (8, 8, 8, 20)
        self.left.body.addWidget(self.pace_chart)
        legend = QHBoxLayout()
        for text in ("Spent (solid)", "On pace, est. (dotted)", "Even budget pace (dashed)"):
            legend.addWidget(label(text, "label"))
        legend.addStretch()
        self.left.body.addLayout(legend)
        row1.addWidget(self.left, 10)
        lay.addLayout(row1)

        # -- where your pay went -----------------------------------------------------------
        self.pay = Card("Where your pay went")
        self.pay_sub = label("", muted=True)
        self.pay.add_header_widget(self.pay_sub)
        self.view_switch = SegmentedSwitch(["This year", "Last month", "By month"], 0)
        self.view_switch.changed.connect(lambda _i: self._render_pay())
        self.pay.add_header_widget(self.view_switch)
        self.flow = FlowChart(330)
        self.flow.money = lambda v: fmt.money(v)
        self.flow.category_clicked.connect(self._show_category)
        self.flow.setToolTip("Click a category to see its purchases")
        self.pay.body.addWidget(self.flow)
        self.figs = FigsTable(len(ROWS), 14, self._fit_columns)
        self.figs.verticalHeader().hide()
        self.figs.setShowGrid(False)
        self.figs.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.figs.setFixedHeight(32 * (len(ROWS) + 1) + 4)
        self.pay.body.addWidget(self.figs)
        self.pay_empty = label("", muted=True, wrap=True)
        self.pay.body.addWidget(self.pay_empty)
        lay.addWidget(self.pay)

        # -- the three cards you can arrange ------------------------------------------------
        self.row3 = QHBoxLayout()
        self.row3.setSpacing(8)
        self.cards: dict[str, Card] = {}
        self.movers: dict[str, MoveButtons] = {}
        self.review = Card("To review")
        self.review_left = tag("")
        self.review.add_header_widget(self.review_left)
        self.review_rows = QVBoxLayout()
        self.review.body.addLayout(self.review_rows)
        self.done = QWidget()
        dl = QVBoxLayout(self.done)
        from pyggy.ui.monty import Monty

        self.done_monty = Monty(110, coils=2)
        dl.addWidget(self.done_monty, 0, Qt.AlignmentFlag.AlignHCenter)
        done_text = label("All caught up")
        done_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dl.addWidget(done_text)
        self.undo = button("Undo", self._undo)
        dl.addWidget(self.undo, 0, Qt.AlignmentFlag.AlignHCenter)
        self.review.body.addWidget(self.done)
        self.checking = Card("Checking, next 30 days")
        self.checking.add_header_widget(tag("est.", "est"))
        self.check_chart = TimeChart(120)
        self.check_chart.margins = (54, 8, 8, 20)
        self.check_chart.zero_based = False
        self.checking.body.addWidget(self.check_chart)
        self.check_rows = QVBoxLayout()
        self.checking.body.addLayout(self.check_rows)
        self.accounts = Card("Accounts")
        self.account_rows = QVBoxLayout()
        self.accounts.body.addLayout(self.account_rows)
        for key, card in (
            ("review", self.review),
            ("checking", self.checking),
            ("accounts", self.accounts),
        ):
            mover = MoveButtons(partial(self._move, key))
            card.add_header_widget(mover)
            self.cards[key], self.movers[key] = card, mover
        self.order = self._saved_order()
        self._place_cards()
        lay.addLayout(self.row3)
        lay.addStretch()
        self.arrange_btn = button("Arrange", self._toggle_arrange)
        self.arrange_btn.setToolTip("Put the bottom three cards in the order you like")

    def header_widget(self) -> QWidget | None:
        return self.arrange_btn

    # -- arranging -------------------------------------------------------------------------
    def _saved_order(self) -> list[str]:
        saved = self.window_ref.prefs.value("finances_order")
        items = saved if isinstance(saved, list) else (str(saved).split(",") if saved else [])
        order = [k for k in items if k in CARDS]
        return order + [k for k in CARDS if k not in order]

    def _place_cards(self) -> None:
        for key in CARDS:
            self.row3.removeWidget(self.cards[key])
        for key in self.order:
            self.row3.addWidget(self.cards[key], 1)

    def _toggle_arrange(self) -> None:
        self.arranging = not self.arranging
        self.arrange_btn.setText("Done" if self.arranging else "Arrange")
        for mover in self.movers.values():
            mover.setVisible(self.arranging)
        if not self.arranging:
            self.window_ref.prefs.setValue("finances_order", ",".join(self.order))

    def _move(self, key: str, step: int) -> None:
        i = self.order.index(key)
        j = max(0, min(len(self.order) - 1, i + step))
        self.order[i], self.order[j] = self.order[j], self.order[i]
        self._place_cards()
        self.window_ref.prefs.setValue("finances_order", ",".join(self.order))

    # -- rendering -------------------------------------------------------------------------
    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        view = snapshot.finances
        self.snapshot, self.ui = snapshot, ui
        if view is None:
            return
        self.view = view
        hide = ui.hide_amounts
        if snapshot.two_people:
            self.summary.setText(
                people_summary(
                    view,
                    snapshot.person,
                    fmt.first_names(snapshot.profile),
                    snapshot.joint_share,
                    hidden=hide,
                )
            )
        else:
            self.summary.setText(summary_text(view, hidden=hide))
        self._render_net_worth()
        self._render_left(snapshot, hide)
        self._render_pay()
        self._render_review(snapshot, hide)
        self._render_checking(snapshot, hide)
        self._render_accounts(view, hide, snapshot)

    def _render_net_worth(self) -> None:
        view, snap = self.view, self.snapshot
        if view is None or snap is None:
            return
        hide = self.ui.hide_amounts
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
            fmt.date_range_text(nw.provenance.as_of, newest, snap.generated_at),
            estimate=nw.provenance.is_estimate,
            hidden=hide,
            tooltip=tooltip_html(
                "", [("Own", nw.assets), ("Owe", -nw.liabilities), ("Net worth", nw.total)]
            ),
        )
        values, dates = list(view.net_worth_series), list(view.net_worth_dates)
        if len(dates) == len(values):
            today = view.today
            start = {
                0: today - timedelta(days=92),
                1: today - timedelta(days=183),
                2: date(today.year - 1, 12, 31),
            }[self.range.current()]
            keep = [i for i, d in enumerate(dates) if d >= start]
            values, dates = [values[i] for i in keep], [dates[i] for i in keep]
        self.chart_nw.set_points(values, dates, hide)

    def _render_left(self, snap: AppSnapshot, hide: bool) -> None:
        view = self.view
        if view is None:
            return
        tm = snap.this_month
        budget, spent = view.budget, view.spent
        left = budget - spent
        month = calendar.month_name[view.today.month]
        if not getattr(view, "budget_ready", True):
            self.left_fig.set_text("–", hidden=False)
            self.left_of.setText(
                f"Spent {fmt.money(spent, hidden=hide)} so far. Your budget appears once Pyggy "
                "has a full month of your spending."
            )
        else:
            self.left_fig.set_text(fmt.money(left, hidden=hide), hidden=hide)
            self.left_of.setText(f"of {fmt.money(budget, hidden=hide)} for {month}")
        days = view.pace.days_left
        per_day = left / days if days > 0 and getattr(view, "budget_ready", True) else None
        self.left_day.setText(
            f"About {fmt.money(per_day, hidden=hide)} a day for the next {days} days"
            if per_day is not None and per_day > 0
            else ("Over budget for the month" if left < 0 else "")
        )
        self.left_when.setText(
            fmt.when_short(snap.last_sync or snap.generated_at, snap.generated_at, comma=True)
        )
        n = calendar.monthrange(view.today.year, view.today.month)[1]
        today_i = view.today.day - 1
        cumulative = [float(v) for v in (tm.cumulative if tm else ())]
        spent_line: list[float | None] = [
            cumulative[i] if i < len(cumulative) and i <= today_i else None for i in range(n)
        ]
        pace: list[float | None] = [None] * n
        if view.pace.reliable and cumulative:
            now_v = cumulative[min(today_i, len(cumulative) - 1)]
            end_v = float(view.pace.projected)
            for i in range(today_i, n):
                pace[i] = now_v + (end_v - now_v) * (i - today_i) / max(1, n - 1 - today_i)
        even = [float(budget) * (i + 1) / n for i in range(n)]
        tips = []
        for i in range(n):
            rows: list[tuple[str, str]] = []
            if spent_line[i] is not None:
                rows.append(("Spent", fmt.money(Decimal(str(spent_line[i])), hidden=hide)))
            elif pace[i] is not None:
                rows.append(("On pace for, est.", fmt.money(Decimal(str(pace[i])), hidden=hide)))
            rows.append(("Even pace", fmt.money(Decimal(str(even[i])), hidden=hide)))
            tips.append((f"{month} {i + 1}", rows))
        self.pace_chart.set_data(
            n,
            [
                Series(spent_line, "spend"),
                Series(pace, "spend", "dotted"),
                Series(even, "takeline", "dashed", 1.5),
            ],
            now_index=today_i,
            x_labels={0: f"{month[:3]} 1", today_i: "Today", n - 1: f"{month[:3]} {n}"},
            tips=tips,
            hidden=hide,
        )

    def _breakdown(self) -> FlowBreakdown | None:
        view = self.view
        if view is None:
            return None
        return view.flow_year if self.view_switch.current() == 0 else view.flow_month

    def _render_pay(self) -> None:
        view = self.view
        if view is None:
            return
        hide = self.ui.hide_amounts
        last = view.flow_month.period if view.flow_month else "Last month"
        self.view_switch.group.button(1).setText(last)
        by_month = self.view_switch.current() == 2
        fb = None if by_month else self._breakdown()
        self.flow.setVisible(fb is not None)
        self.figs.setVisible(by_month)
        self.pay_empty.setVisible(not by_month and fb is None)
        if by_month:
            paychecks = view.paychecks_this_month
            month = calendar.month_name[view.today.month]
            so_far = "one paycheck" if paychecks == 1 else "no paychecks"
            self.pay_sub.setText(
                f"In dollars. {month} has {so_far} so far." if paychecks < 2 else "In dollars."
            )
            self._fill_table(view, hide)
        elif fb is None:
            self.pay_sub.setText("")
            self.pay_empty.setText("Where your pay went appears once a paycheck comes in.")
        else:
            self.pay_sub.setText(fb.label)
            self.flow.set_data(
                FlowData(
                    fb.take_home,
                    tuple(n for n, _v in fb.categories),
                    tuple(v for _n, v in fb.categories),
                    fb.invested,
                    fb.left_over,
                ),
                hide,
            )

    def _show_category(self, name: str) -> None:
        """Where it went, this month's purchases in that category."""
        self.window_ref.go_to("where-it-went")
        page = self.window_ref.page_for("where-it-went")
        show = getattr(page, "show_category", None)
        if show is not None:
            show(name)

    def _fill_table(self, view: FinancesView, hide: bool) -> None:
        today_month = Month.of(view.today)
        self.figs.setHorizontalHeaderLabels(
            [
                "In dollars",
                *[calendar.month_abbr[f.month.month] for f in view.year_flows],
                "Year so far",
            ][:14]
        )
        values = {
            "Take-home": [f.take_home for f in view.year_flows],
            "Real spending": [f.real_spending for f in view.year_flows],
            "Invested": [
                view.invested_by_month.get(f.month, f.invested_from_checking)
                if view.invested_by_month
                else f.invested_from_checking
                for f in view.year_flows
            ],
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
            self.figs.setItem(r, 0, QTableWidgetItem(name))
            for i, v in enumerate(values[name]):
                future = view.year_flows[i].month > today_month
                item = QTableWidgetItem("" if future else fmt.thousands(v, hidden=hide))
                item.setTextAlignment(RIGHT)
                self.figs.setItem(r, i + 1, item)
            total = QTableWidgetItem(fmt.thousands(sum(values[name], Decimal(0)), hidden=hide))
            total.setTextAlignment(RIGHT)
            total.setFont(bold)
            self.figs.setItem(r, 13, total)
            if name == "Left over":
                for col in range(14):
                    cell = self.figs.item(r, col)
                    if cell is not None:
                        cell.setFont(bold)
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

    # -- to review -------------------------------------------------------------------------
    def _render_review(self, snap: AppSnapshot, hide: bool) -> None:
        while self.review_rows.count():
            item = self.review_rows.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        items = [r for r in snap.review if not r.txn.pending][:REVIEW_ROWS]
        left = len([r for r in snap.review if not r.txn.pending])
        self.review_left.setText(f"{left} left" if left else "done")
        cats = snap.category_names
        for row in items:
            self.review_rows.addWidget(self._review_row(row, cats, hide))
        self.done.setVisible(not items)
        self.undo.setVisible(bool(self.accepted))
        if not items and self.accepted:
            self.done_monty.celebrate()

    def _review_row(self, row: TxnRow, cats: list[str], hide: bool) -> QWidget:
        t = row.txn
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 2, 0, 2)
        words = QVBoxLayout()
        words.setSpacing(0)
        name = label(t.merchant or t.description)
        f = name.font()
        f.setWeight(QFont.Weight.DemiBold)
        name.setFont(f)
        words.addWidget(name)
        when = label(f"{t.posted:%b} {t.posted.day} · {row.account_name}", "label")
        for x in (name, when):
            _shrinkable(x)
        words.addWidget(when)
        lay.addLayout(words, 1)
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(9)
        combo.addItems(cats)
        combo.setCurrentText(t.category or "Everything else")
        combo.setAccessibleName(f"Category for {t.merchant or t.description}")
        lay.addWidget(combo)
        shown = fmt.thousands_cents(abs(t.amount), hidden=hide)
        amount = MoneyLabel()
        amount.set_text(shown if t.amount < 0 else f"+{shown}", hidden=hide)
        lay.addWidget(amount)
        ok = QPushButton("✓")
        ok.setFixedWidth(34)
        ok.setAccessibleName(f"Accept {combo.currentText()} for {t.merchant or t.description}")
        ok.clicked.connect(lambda _c=False: self._accept(row, combo.currentText()))
        lay.addWidget(ok)
        return w

    def _accept(self, row: TxnRow, category: str) -> None:
        """Ticking one accepts its category (canvas note)."""
        kind = row.txn.kind or (row.suggestions[0] if row.suggestions else None)
        answer = Answer(row.txn.id, kind, category)
        self.accepted.append(row.txn.id)
        self.window_ref.write(
            lambda db: apply_answer(db, answer, row.txn),
            f"{row.txn.merchant or row.txn.description}: {category}.",
        )

    def _undo(self) -> None:
        ids, self.accepted = list(self.accepted), []

        def work(db: Database) -> None:
            for tid in ids:
                ledger.clear_override(db, tid)

        self.window_ref.write(work, "Put back for review.")

    # -- checking, next 30 days ------------------------------------------------------------
    def _render_checking(self, snap: AppSnapshot, hide: bool) -> None:
        while self.check_rows.count():
            item = self.check_rows.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        tm = snap.this_month
        if tm is None:
            return
        today = tm.today
        n = 31
        balance = float(tm.checking_balance)
        daily: list[float | None] = []
        events = sorted(tm.events, key=lambda e: e.day)
        for i in range(n):
            day = today + timedelta(days=i)
            for e in events:
                if e.day == day:
                    balance = float(e.balance_after)
            daily.append(balance)
        tips = []
        for i in range(n):
            day = today + timedelta(days=i)
            rows: list[tuple[str, str]] = [
                (e.item, fmt.money(e.amount, hidden=hide)) for e in events if e.day == day
            ]
            rows.append(("Balance, est.", fmt.money(Decimal(str(daily[i] or 0)), hidden=hide)))
            tips.append(("Today" if i == 0 else f"{day:%b} {day.day}", rows))
        end = today + timedelta(days=n - 1)
        self.check_chart.set_data(
            n,
            [Series(daily, "inv")],
            x_labels={0: "Today", n - 1: f"{end:%b} {end.day}"},
            tips=tips,
            hidden=hide,
        )
        bills = [e for e in events if e.amount < 0 and e.how in ("autopay", "you pay")]
        if bills:
            nxt = bills[0]
            self.check_rows.addWidget(
                _row(
                    f"Next: {nxt.item}, {nxt.day:%b} {nxt.day.day}",
                    fmt.thousands(-nxt.amount, hidden=hide),
                )
            )
        you_pay = next((e for e in bills if e.how == "you pay"), None)
        if you_pay is not None:
            self.check_rows.addWidget(
                _row(
                    f"You pay: {you_pay.item}, {you_pay.day:%b} {you_pay.day.day}",
                    fmt.thousands(-you_pay.amount, hidden=hide),
                )
            )
        if bills:
            last = bills[-1].day
            total = sum((-e.amount for e in bills), Decimal(0))
            self.check_rows.addWidget(
                _row(
                    f"All {len(bills)} bills by {last:%b} {last.day}",
                    fmt.thousands(total, hidden=hide),
                    bold=True,
                )
            )
        else:
            self.check_rows.addWidget(label("No known bills in the next 30 days.", muted=True))

    # -- accounts --------------------------------------------------------------------------
    def _render_accounts(self, view: FinancesView, hide: bool, snap: AppSnapshot) -> None:
        while self.account_rows.count():
            item = self.account_rows.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        for line in view.accounts:
            self.account_rows.addWidget(
                _row(
                    snap.mark(line.account) + line.account.name,
                    fmt.thousands(line.balance, hidden=hide),
                    muted_mid=fmt.when_short(line.as_of, snap.generated_at) if line.as_of else "",
                )
            )
        self.account_rows.addWidget(
            _row("Net worth", fmt.thousands(view.net_worth.total, hidden=hide), bold=True)
        )

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._fit_columns()
