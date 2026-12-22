"""When can you quit (canvas "When can you quit").

The date is the same sum as Retirement: "enough" (25x yearly spending by default) at the
growth assumption, in today's dollars, so the two tabs always agree on the year. The
countries part needs cost-of-living and stay-rule data that must be checked before
shipping (canvas note), so it lists only countries the user adds, with their own figures.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel

from finance_core.retirement import enough_target, month_to_date, project
from pyggy.storage.repos import planning
from pyggy.ui.dialogs import ask_text
from pyggy.ui.pages.common import make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Tile, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow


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
        self.polite = QCheckBox("Say it politely")
        self.polite.setChecked(window.pref_bool("quit_polite", False))
        self.polite.toggled.connect(self._polite)
        lay.addWidget(self.polite)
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
        self.countries.add_header_widget(button("Add a country…", self._add_country))
        self.countries.add_header_widget(button("Remove", self._remove_country))
        self.table = make_table(
            ["Country", "When you could go", "Sooner by", "A month there", "Enough there"]
        )
        self.countries.body.addWidget(self.table)
        self.countries_note = label(
            "Add countries with your own figures: cost of living against the US (100 = the "
            "same), the yearly income it asks you to prove, any minimum age, and whether it "
            "needs a pension. Stay rules change; check each with the consulate.",
            muted=True,
            wrap=True,
        )
        self.countries.body.addWidget(self.countries_note)
        self.notice = Card("Before you hand in your notice")
        self.notice_text = label("", wrap=True)
        self.notice.body.addWidget(self.notice_text)
        row.addWidget(self.countries, 3)
        row.addWidget(self.notice, 2)
        lay.addLayout(row)
        lay.addStretch()

    def _polite(self, on: bool) -> None:
        self.window_ref.prefs.setValue("quit_polite", on)
        if self.snapshot is not None:
            self.show_snapshot(self.snapshot, UiState())

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot = snapshot
        r = snapshot.retirement
        if r is None:
            return
        hide = ui.hide_amounts
        o = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
        reach = month_to_date(r.today, o.reach_mid) if o.reach_mid is not None else None
        ahead = r.plan_now is None or r.actual_now >= r.plan_now
        self.big.setText(quit_line(o.progress, reach, ahead, self.polite.isChecked(), r.today))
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
        rows = self._country_rows(snapshot, r, reach)
        best = min((x for x in rows if x["date"]), key=lambda x: x["date"], default=None)
        self.t_else.set(
            best["name"] if best else "–",
            f"from {best['date']:%b %Y}" if best else "add countries to compare",
            when,
            estimate=bool(best),
        )
        now_n = sum(1 for x in rows if x["now"])
        self.t_now.set(str(now_n), "countries you could stay in", when)
        self.table.setRowCount(len(rows))
        for i, x in enumerate(rows):
            sooner = ""
            if x["date"] and reach:
                months = (reach.year - x["date"].year) * 12 + reach.month - x["date"].month
                sooner = f"{months // 12}y {months % 12}m" if months > 0 else "–"
            go = "✓ Now" if x["now"] else (f"{x['date']:%b %Y}" if x["date"] else x["note"])
            cells = [
                x["name"],
                go,
                sooner,
                fmt.money(x["month"], hidden=hide),
                fmt.money(x["enough"], hidden=hide),
            ]
            for c, text in enumerate(cells):
                self.table.setItem(i, c, _item(text, c > 1))
        _fit(self.table, len(rows))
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

    def _country_rows(
        self, snapshot: AppSnapshot, r: Any, home: date | None
    ) -> list[dict[str, Any]]:
        countries = list(snapshot.countries)
        self._countries = countries
        rows = []
        age = r.age
        for c in countries:
            index = Decimal(str(c.get("cost_index", 100))) / 100
            extra = Decimal(str(c.get("extra_year", 0)))
            yearly = r.spending_default * index + extra
            proof = Decimal(str(c.get("income_year", 0)))
            enough = max(enough_target(yearly, r.enough_multiple), proof * r.enough_multiple)
            proj = project(r.invested, r.monthly_default, r.growth_default, r.inflation, 720)
            month = proj.month_reaching(enough)
            go = month_to_date(r.today, month) if month is not None else None
            min_age = int(c.get("min_age", 0) or 0)
            pension = bool(c.get("needs_pension"))
            now = month == 0 and not pension and (age is None or age >= min_age)
            note = "Needs a pension" if pension else ("–" if go is None else "")
            rows.append(
                {
                    "name": c.get("name", "?"),
                    "date": None if pension else go,
                    "now": now,
                    "month": yearly / 12,
                    "enough": enough,
                    "note": note,
                }
            )
        return rows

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
        countries = getattr(self, "_countries", []) or []
        if not 0 <= row < len(countries):
            return
        name = countries[row].get("name")

        def work(db: Database) -> None:
            items = planning.get_setting(db, "countries", []) or []
            planning.set_setting(db, "countries", [c for c in items if c.get("name") != name])

        self.window_ref.write(work, f"Removed {name}.")
