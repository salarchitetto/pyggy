"""When can you quit (canvas "When can you quit").

The date is the same sum as Retirement: "enough" (25x yearly spending by default) at the
growth assumption, in today's dollars, so the two tabs always agree on the year. The
countries part needs cost-of-living and stay-rule data that must be checked before
shipping (canvas note), so it lists only countries the user adds, with their own figures.
"""

from __future__ import annotations

import calendar
import json
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from finance_core.abroad import CountryOutcome, CountryRule, country_outcome
from finance_core.retirement import month_to_date
from pyggy.storage.repos import planning
from pyggy.ui.dialogs import ask_text
from pyggy.ui.pages.common import make_table, plan_extras
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, SegmentedSwitch, Tile, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow


DEFAULT_EXTRA = "6000"


def _load_built_in() -> dict[str, Any]:
    from importlib import resources

    path = resources.files("pyggy.reference_data") / "retire_abroad" / "countries_2026.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


BUILT_IN = _load_built_in()


def _dec(text: Any, default: Decimal = Decimal(0)) -> Decimal:
    try:
        return Decimal(str(text).replace(",", "").replace("$", "").strip() or default)
    except ArithmeticError:
        return default


def _rule(c: dict[str, Any]) -> CountryRule:
    return CountryRule(
        name=str(c.get("name", "?")),
        cost_index=_dec(c.get("cost_index"), Decimal(100)),
        income_year=_dec(c.get("income_year")),
        deposit=_dec(c.get("deposit")),
        min_age=int(c.get("min_age") or 0),
        needs_pension=bool(c.get("needs_pension")),
        available=bool(c.get("available", True)),
        route=str(c.get("route", "your figures")),
        local=str(c.get("local", "")),
    )


def _clear(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        if item.widget() is not None:
            item.widget().deleteLater()  # type: ignore[union-attr]
        elif item.layout() is not None:
            _clear(item.layout())  # type: ignore[arg-type]


def last_friday(year: int, month: int) -> date:
    d = date(year, month, calendar.monthrange(year, month)[1])
    while d.weekday() != 4:
        d -= timedelta(days=1)
    return d


def mondays_between(start: date, end: date) -> int:
    days = (end - start).days
    if days <= 0:
        return 0
    first = start + timedelta(days=(7 - start.weekday()) % 7 or 7)
    return 0 if first > end else (end - first).days // 7 + 1


def quit_line(progress: Decimal, reach: date | None, ahead: bool, polite: bool, today: date) -> str:
    """The large line (canvas note "squ")."""
    opener = "That’s it." if polite else "Fuck it."
    if progress >= 1:
        return f"{opener} You can quit today."
    if reach is None:
        return "Not at this pace. Try investing more or spending less."
    if ahead:
        friday = last_friday(reach.year, reach.month)
        return f"{opener} On {friday:%A, %B} {friday.day}, {friday.year}, you can quit."
    return f"Not yet. At this pace, it’s {reach:%B %Y}."


class QuitPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        lay = scroll_body(self)
        self.big = QLabel()
        self.big.setObjectName("tabTitle")
        self.big.setWordWrap(True)
        lay.addWidget(self.big)
        self.why = label("", muted=True, wrap=True)
        lay.addWidget(self.why)
        self.polite = QPushButton("Say it politely")
        self.polite.setCheckable(True)
        self.polite.setChecked(window.pref_bool("quit_polite", True))  # Politely by default
        self.polite.toggled.connect(self._polite)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_when = Tile("hero", "When you can quit", lead=True)
        self.t_mondays = Tile("butter", "Mondays left")
        self.t_else = Tile("sky", "Elsewhere")
        self.t_now = Tile("mist", "Quit now")
        for t, stretch in (
            (self.t_when, 13),
            (self.t_mondays, 10),
            (self.t_else, 10),
            (self.t_now, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.countries = Card("Quit sooner somewhere else")
        self.filter = SegmentedSwitch(["All", "Quit now"], 0)
        self.filter.changed.connect(lambda _i: self._rerender())
        self.countries.add_header_widget(self.filter)
        self.countries.add_header_widget(button("Add a country…", self._add_country))
        self.countries.add_header_widget(button("Remove", self._remove_country))
        self.table = make_table(
            ["Country", "When you could go", "Sooner by", "A month there", "Enough there"]
        )
        self.countries.body.addWidget(self.table)
        self.table.itemSelectionChanged.connect(self._show_detail)
        self.countries_note = label("", muted=True, wrap=True)
        self.countries.body.addWidget(self.countries_note)
        self.notice = Card("Before you hand in your notice")
        self.notice_text = label("", wrap=True)
        self.notice.body.addWidget(self.notice_text)
        self.numbers = Card("Your numbers")
        self.numbers.add_header_widget(button("Reset", self._reset_numbers))
        self.f_spend, self.f_invest = QLineEdit(), QLineEdit()
        self.extra = QLineEdit(str(window.prefs.value("abroad_extra", DEFAULT_EXTRA)))
        for title, edit in (
            ("Yearly spending when retired", self.f_spend),
            ("Investing a month", self.f_invest),
            ("Extra a year if you move", self.extra),
        ):
            r_ = QHBoxLayout()
            r_.addWidget(label(title), 1)
            r_.addWidget(label("$"))
            edit.setMaximumWidth(110)
            edit.editingFinished.connect(self._numbers_changed)
            r_.addWidget(edit)
            self.numbers.body.addLayout(r_)
        from PySide6.QtWidgets import QCheckBox

        self.freed = QCheckBox("Invest what childcare frees up")
        self.freed.setChecked(window.pref_bool("invest_freed", False))
        self.freed.toggled.connect(self._freed_changed)
        self.numbers.body.addWidget(self.freed)
        self.partner_line = QHBoxLayout()
        self.partner_label = label("Partner invests a month")
        self.partner_edit = QLineEdit(str(window.prefs.value("partner_invests", "0") or "0"))
        self.partner_edit.setMaximumWidth(110)
        self.partner_edit.editingFinished.connect(self._partner_changed)
        self.partner_line.addWidget(self.partner_label, 1)
        self.partner_line.addWidget(self.partner_edit)
        self.numbers.body.addLayout(self.partner_line)
        self.numbers.body.addWidget(
            label(
                "Extra covers health insurance and trips home. The "
                "other two are shared with Retirement.",
                muted=True,
                wrap=True,
            )
        )
        self.detail = Card("")
        self.detail_rows = QVBoxLayout()
        self.detail.body.addLayout(self.detail_rows)
        self.detail.hide()
        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self.numbers)
        right.addWidget(self.detail)
        right.addWidget(self.notice)
        right.addStretch()
        row.addWidget(self.countries, 3)
        row.addLayout(right, 2)
        lay.addLayout(row)
        lay.addStretch()

    def header_widget(self) -> QWidget | None:
        return self.polite

    def _polite(self, on: bool) -> None:
        self.window_ref.prefs.setValue("quit_polite", on)
        self._rerender()

    def _rerender(self) -> None:
        if self.snapshot is not None:
            self.show_snapshot(self.snapshot, self.window_ref.ui_state)

    def _plan(self, r: Any) -> tuple[Decimal, Decimal]:
        """Yearly spending and monthly investing: shared with Retirement's sliders."""
        shared = getattr(self.window_ref, "shared_plan", None) or {}
        return (
            shared.get("spending", r.spending_default),
            shared.get("monthly", r.monthly_default),
        )

    def _freed_changed(self, on: bool) -> None:
        self.window_ref.prefs.setValue("invest_freed", on)
        self._rerender()

    def _partner_changed(self) -> None:
        text = self.partner_edit.text().replace("$", "").replace(",", "").strip() or "0"
        self.window_ref.prefs.setValue("partner_invests", text)
        self._rerender()

    def _numbers_changed(self) -> None:
        self.window_ref.prefs.setValue("abroad_extra", self.extra.text().strip())
        spend, invest = (
            _dec(self.f_spend.text(), Decimal(-1)),
            _dec(self.f_invest.text(), Decimal(-1)),
        )
        shared = dict(getattr(self.window_ref, "shared_plan", None) or {})
        if spend >= 0:
            shared["spending"] = spend
        if invest >= 0:
            shared["monthly"] = invest
        self.window_ref.shared_plan = shared  # type: ignore[attr-defined]
        ret = self.window_ref.hosts.get("retirement")
        if ret is not None and ret.page is not None:
            ret.page.apply_shared()  # type: ignore[attr-defined]
        self._rerender()

    def _reset_numbers(self) -> None:
        self.window_ref.shared_plan = {}  # type: ignore[attr-defined]
        self.extra.setText(DEFAULT_EXTRA)
        self.window_ref.prefs.setValue("abroad_extra", DEFAULT_EXTRA)
        ret = self.window_ref.hosts.get("retirement")
        if ret is not None and ret.page is not None:
            ret.page._reset()  # type: ignore[attr-defined]
        self._rerender()

    def _show_detail(self) -> None:
        row = self.table.currentRow()
        rows = getattr(self, "_shown_rows", [])
        if not 0 <= row < len(rows) or self.snapshot is None or self.snapshot.retirement is None:
            self.detail.hide()
            return
        x, r = rows[row], self.snapshot.retirement
        hide = self.window_ref.ui_state.hide_amounts
        spend, _inv = self._plan(r)
        _clear(self.detail_rows)
        self.detail.set_title(x.rule.name)
        go = "Now" if x.now else (f"{x.go:%B %Y}, est." if x.go else x.blocked or "Not in 60 years")
        for k, v in (
            ("You could go", go),
            ("A month there", fmt.money(x.cost_year / 12, hidden=hide)),
            ("A month at home", fmt.money(spend / 12, hidden=hide)),
            ("Enough there", fmt.money(x.enough, hidden=hide)),
            ("You have", fmt.money(r.invested, hidden=hide)),
        ):
            rr = QHBoxLayout()
            rr.addWidget(label(k, muted=True), 1)
            rr.addWidget(label(v))
            self.detail_rows.addLayout(rr)
        if x.rule.local:
            self.detail_rows.addWidget(label(f"To stay: {x.rule.route}. {x.rule.local}", wrap=True))
        self.detail.show()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot = snapshot
        r = snapshot.retirement
        if r is None:
            return
        hide = ui.hide_amounts
        self.freed.setVisible(bool(r.freed_childcare))
        self.freed.blockSignals(True)
        self.freed.setChecked(self.window_ref.pref_bool("invest_freed", False))
        self.freed.blockSignals(False)
        for w in (self.partner_label, self.partner_edit):
            w.setVisible(r.has_partner)
        if not self.partner_edit.hasFocus():
            saved = self.window_ref.prefs.value("partner_invests", "0") or "0"
            self.partner_edit.setText(str(saved))
        spend, invest = self._plan(r)
        if not self.f_spend.hasFocus():
            self.f_spend.setText(f"{spend:,.0f}")
        if not self.f_invest.hasFocus():
            self.f_invest.setText(f"{invest:,.0f}")
        o = r.outlook(r.growth_default, invest, spend, **plan_extras(self.window_ref))
        reach = month_to_date(r.today, o.reach_mid) if o.reach_mid is not None else None
        ahead = r.plan_now is None or r.actual_now >= r.plan_now
        self.big.setText(quit_line(o.progress, reach, ahead, self.polite.isChecked(), r.today))
        self.why.setText(
            f"The same sum as Retirement: “enough” is {fmt.money(o.enough, hidden=hide)}, "
            f"25 times {fmt.money(spend, hidden=hide)} a year, at {r.growth_default:.0%} growth, "
            "in today’s dollars."
        )
        show_abroad = (snapshot.profile or {}).get("show_abroad", True) is not False
        self.countries.setVisible(show_abroad)
        self.t_else.setVisible(show_abroad)
        self.t_now.setVisible(show_abroad)
        when = fmt.when_short(r.invested_as_of, snapshot.generated_at, comma=True)
        self.t_when.set(
            f"{reach:%b %Y}" if reach else "–",
            f"{o.progress:.0%} of “enough”, same as Retirement",
            when,
            estimate=True,
        )
        mondays = mondays_between(r.today, reach) if reach else None
        self.t_mondays.set(
            f"{mondays:,}" if mondays is not None else "–",
            "until you could quit",
            when,
            estimate=True,
        )
        rows = self._country_rows(snapshot, r)
        best = min((x for x in rows if x.go), key=lambda x: x.go or r.today, default=None)
        self.t_else.set(
            best.rule.name if best else "–",
            f"from {best.go:%b %Y}" if best and best.go else "nowhere yet",
            when,
            estimate=bool(best),
        )
        now_n = sum(1 for x in rows if x.now)
        self.t_now.set(f"{now_n} of {len(rows)}", "countries you could stay in", when)
        self.filter.group.button(1).setText(f"Quit now ({now_n})")
        if self.filter.current() == 1:
            rows = [x for x in rows if x.now]
        self._shown_rows = rows
        self.table.setRowCount(len(rows))
        for i, x in enumerate(rows):
            sooner = ""
            if x.go and reach:
                months = (reach.year - x.go.year) * 12 + reach.month - x.go.month
                sooner = f"{months // 12}y {months % 12}m" if months > 0 else "–"
            go = "✓ Now" if x.now else (f"{x.go:%b %Y}" if x.go else x.blocked or "Not in 60 years")
            cells = [
                x.rule.name,
                go,
                sooner,
                fmt.money(x.cost_year / 12, hidden=hide),
                fmt.money(x.enough, hidden=hide),
            ]
            for c, text in enumerate(cells):
                item = _item(text, c > 1)
                item.setToolTip(f"{x.rule.route}: {x.rule.local}" if x.rule.route else "")
                self.table.setItem(i, c, item)
        _fit(self.table, len(rows))
        checked = BUILT_IN.get("rules_checked", "")
        stale = ""
        if checked:
            y, m = (int(v) for v in checked.split("-"))
            if (r.today.year - y) * 12 + r.today.month - m >= 6:
                stale = " These rules are over 6 months old: check again."
        self.countries_note.setText(
            f"Top 10 from {BUILT_IN.get('selection_source', '')}, plus five more. Cost of "
            f"living: {BUILT_IN.get('cost_source', '')}, national averages; big cities cost "
            f"more. Stay rules checked {checked} from published summaries, not with consulates, "
            f"and can change.{stale} Hover a row for the rule. Taxes aren’t counted."
        )
        holdings = snapshot.holdings
        retirement_share = Decimal(0)
        if holdings and holdings.totals.value:
            inside = sum(
                (p.value for p in holdings.positions if p.account.tax_treatment.value != "taxable"),
                Decimal(0),
            )
            retirement_share = inside / holdings.totals.value
        self.notice_text.setText(
            f"Money you can reach: {retirement_share:.0%} of your investments are in "
            "retirement accounts. Most withdrawals before age 59½ cost 10% extra, with some "
            "exceptions.\n\nHealth cover: your job’s plan ends with the job. Many countries "
            "ask for proof of insurance before you can stay.\n\nTaxes: US citizens still file "
            "US taxes from abroad, and the new country may tax you too.\n\nA trial run: live "
            "there for a few months first. Big cities cost more than averages."
        )

    def _country_rows(self, snapshot: AppSnapshot, r: Any) -> list[CountryOutcome]:
        self._countries = list(snapshot.countries)
        extra = _dec(self.extra.text(), Decimal(DEFAULT_EXTRA))
        rules = [_rule(c) for c in BUILT_IN.get("countries", [])]
        rules += [_rule(c) for c in self._countries]
        outcomes = [
            country_outcome(
                rule,
                today=r.today,
                invested=r.invested,
                monthly=self._plan(r)[1],
                growth=r.growth_default,
                inflation=r.inflation,
                spending_year=self._plan(r)[0],
                extra_year=extra,
                multiple=r.enough_multiple,
                age=r.age,
            )
            for rule in rules
        ]
        far = date(9999, 1, 1)
        return sorted(outcomes, key=lambda o: (not o.now, o.go or far, o.rule.name))

    def _add_country(self) -> None:
        text = ask_text(
            self,
            "Add a country",
            "Name, cost of living against the US (100 = the "
            "same), yearly income it asks you to prove, minimum age, extra a year "
            "for insurance and trips. E.g. “Portugal, 62, 11000, 0, 6000”.",
        )
        if not text:
            return
        parts = [p.strip() for p in text.split(",")]
        try:
            entry = {
                "name": parts[0],
                "cost_index": str(Decimal(parts[1])),
                "income_year": str(Decimal(parts[2] or 0)) if len(parts) > 2 else "0",
                "min_age": int(parts[3]) if len(parts) > 3 and parts[3] else 0,
                "extra_year": str(Decimal(parts[4])) if len(parts) > 4 else "0",
            }
        except (IndexError, ArithmeticError, ValueError):
            self.window_ref.notify("Couldn't read that country.")
            return

        def work(db: Database) -> None:
            items = planning.get_setting(db, "countries", []) or []
            items.append(entry)
            planning.set_setting(db, "countries", items)

        self.window_ref.write(work, f"Added {parts[0]}.")

    def _remove_country(self) -> None:
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        countries = getattr(self, "_countries", []) or []
        name = item.text() if item else None
        if not any(c.get("name") == name for c in countries):
            self.window_ref.notify("Only countries you added can be removed.")
            return

        def work(db: Database) -> None:
            items = planning.get_setting(db, "countries", []) or []
            planning.set_setting(db, "countries", [c for c in items if c.get("name") != name])

        self.window_ref.write(work, f"Removed {name}.")
