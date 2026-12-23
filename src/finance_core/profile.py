"""The person's profile: worked out once from the stored records, read by every tab.

Canvas note "Your profile":
- Everything comes from the local database, and each line says what it's based on.
- A typed figure wins over Pyggy's and is used on every tab. "Not right" stops every tab
  and the assistant from using that line.
- Usual range: the lowest and highest of the last 6 full months. With fewer than 3 full
  months, say "Not sure yet" and show no range (and call nothing a trend).
Saved totals are only for speed: this is rebuilt from records, so a correction updates
past months everywhere.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from finance_core.cashflow import MonthlyCashFlow
from finance_core.dates import Month
from finance_core.history import History, Point
from finance_core.invested import InvestedSummary
from finance_core.ledger.real_spending import PAID_BACK_UNMATCHED

ZERO = Decimal(0)
MIN_MONTHS = 3  # under this, nothing is "normal" or a trend
RANGE_MONTHS = 6
CREEP_SHARE = Decimal("0.15")  # last 3 months this much above the 3 before: "creeping up"


@dataclass(frozen=True)
class ProfileMonth:
    month: Month
    take_home: Decimal
    spending: Decimal  # after paybacks and rent share
    spending_before: Decimal  # before them: one click away
    by_category: Mapping[str, Decimal]  # after; adds up to ``spending``
    invested: Decimal  # with the match
    invested_outside_payroll: Decimal
    match: Decimal
    into_investments: Decimal = ZERO  # money into investment accounts, less money taken out
    rent_share_back: Decimal = ZERO  # a partner's share of rent, already taken off Rent

    @property
    def saved(self) -> Decimal:
        """Take-home less spending, plus what went in through payroll (401(k) and match)."""
        return self.take_home - self.spending + (self.invested - self.invested_outside_payroll)

    @property
    def savings_rate(self) -> Decimal | None:
        base = self.take_home + (self.invested - self.invested_outside_payroll)
        return None if base <= 0 else self.saved / base


@dataclass(frozen=True)
class CategoryNormal:
    name: str
    low: Decimal | None  # None: not sure yet
    high: Decimal | None
    pyggy: Decimal | None  # Pyggy's normal month: the average of the full months used
    typed: Decimal | None  # the person's own figure, which wins
    this_month: Decimal
    months_used: int

    @property
    def sure(self) -> bool:
        return self.months_used >= MIN_MONTHS

    @property
    def normal(self) -> Decimal | None:
        return self.typed if self.typed is not None else (self.pyggy if self.sure else None)


@dataclass(frozen=True)
class Pattern:
    id: str
    text: str
    basis: str  # what it's based on
    rejected: bool = False  # "Not right": no tab uses it


@dataclass(frozen=True)
class NetWorthChange:
    start: Point
    end: Point
    saved: Decimal
    market: Decimal
    added: Decimal  # accounts seen for the first time: neither saved nor market

    @property
    def total(self) -> Decimal:
        return self.end.total - self.start.total


@dataclass(frozen=True)
class Profile:
    today: date
    months: tuple[ProfileMonth, ...]  # oldest first, the current month last
    full_months: int  # complete months with records
    normals: tuple[CategoryNormal, ...]
    patterns: tuple[Pattern, ...]
    history: History
    invested: InvestedSummary
    rejected: frozenset[str] = field(default_factory=frozenset)
    full: tuple[Month, ...] = ()  # the full months, oldest first ("usual" uses the last 6)

    @property
    def basis(self) -> str:
        n = self.full_months
        if n < MIN_MONTHS:
            return f"Only {n} full month{'s' if n != 1 else ''} so far. Pyggy waits for 3."
        return f"Based on {min(n, RANGE_MONTHS)} full months."

    def month(self, m: Month) -> ProfileMonth | None:
        return next((x for x in self.months if x.month == m), None)

    def normal(self, category: str) -> Decimal | None:
        return next((n.normal for n in self.normals if n.name == category), None)

    def normal_month_total(self) -> Decimal | None:
        values = [n.normal for n in self.normals]
        if not values or any(v is None for v in values):
            return None
        return sum((v for v in values if v is not None), ZERO)

    def usual_spending(self) -> Decimal:
        """Spending in a usual month: the one figure the runway, Buy a home, Suggestions,
        Retirement and the assistant use. The normal month (as on Your profile) once Pyggy is
        sure of every category; before that the average of the full months seen so far; with
        no full month yet, the average of the complete months that have spending in them."""
        total = self.normal_month_total()
        if total is not None:
            return total
        used = set(self.full[-RANGE_MONTHS:])
        months = [m.spending for m in self.months if m.month in used]
        if not months:
            current = Month.of(self.today)
            months = [m.spending for m in self.months if m.month < current and m.spending][
                -RANGE_MONTHS:
            ]
        return (sum(months, ZERO) / len(months)).quantize(Decimal(1)) if months else ZERO

    def household_rent(self) -> Decimal | None:
        """Rent in a usual month before a partner's share comes off: the Rent normal plus the
        share they paid back on average over the same months. None until Rent is known."""
        rent = self.normal("Rent")
        if rent is None:
            return None
        used = set(self.full[-RANGE_MONTHS:])
        shares = [m.rent_share_back for m in self.months if m.month in used]
        back = sum(shares, ZERO) / len(shares) if shares else ZERO
        return (rent + back).quantize(Decimal(1))

    def take_home_month(self) -> Decimal | None:
        """Take-home pay in a month ("You bring home ..."): this year's full months, or the
        last 12. None with under 3 full months."""
        year = _pay_year([m for m in self.months if m.month in set(self.full)], self.today)
        if not year:
            return None
        return sum((m.take_home for m in year), ZERO) / len(year)

    def with_money_in(
        self, totals: Mapping[Month, Decimal], taken_out: Mapping[Month, Decimal]
    ) -> Profile:
        """The same profile once money in by month is known (``retirement_view.
        money_in_by_month``, the figure Finances, Retirement and Money invested show): money
        into investments is that, less money taken out to the bank, so net worth's "Invested"
        and its market share agree with them, and so does the biggest month for investing."""
        import dataclasses

        months = tuple(
            dataclasses.replace(
                m, into_investments=totals.get(m.month, ZERO) - taken_out.get(m.month, ZERO)
            )
            for m in self.months
        )
        patterns = [p for p in self.patterns if p.id != "invest_month"]
        biggest = max(
            ((m, v) for m, v in sorted(totals.items()) if m.year == self.today.year),
            key=lambda mv: mv[1],
            default=None,
        )
        if self.full_months >= MIN_MONTHS and biggest is not None and biggest[1] > 0:
            patterns.append(
                Pattern(
                    "invest_month",
                    f"{biggest[0].first_day:%B} was your biggest month for investing",
                    f"${biggest[1]:,.0f}, counting the match",
                    "invest_month" in self.rejected,
                )
            )
        return dataclasses.replace(self, months=months, patterns=tuple(patterns))

    def uses(self, pattern_id: str) -> bool:
        return pattern_id not in self.rejected

    def change(self, start: date | None = None) -> NetWorthChange | None:
        return net_worth_change(self.history, self.months, start)


def build_profile(
    *,
    today: date,
    flows: Sequence[MonthlyCashFlow],
    invested: InvestedSummary,
    history: History,
    typed: Mapping[str, Decimal] | None = None,
    rejected: Sequence[str] = (),
    complete_from: Month | None = None,
) -> Profile:
    """``complete_from``: the first month every spending account has history for. Earlier months
    are shown but never used for "usual" (a month with only the card in it has no rent)."""
    current = Month.of(today)
    months: list[ProfileMonth] = []
    for f in flows:
        inv = invested.for_month(f.month)
        months.append(
            ProfileMonth(
                f.month,
                f.take_home,
                f.spending.real,
                f.spending.gross,
                dict(f.spending.after_by_category or f.spending.by_category),
                inv.total if inv else ZERO,
                inv.outside_payroll if inv else ZERO,
                inv.match if inv else ZERO,
                f.invested_from_checking + f.payroll_employee + f.payroll_match,
                f.spending.partner_rent_share_applied,
            )
        )
    full = [
        m
        for m in months
        if m.month < current
        and (m.spending or m.take_home)
        and (complete_from is None or m.month >= complete_from)
    ]
    last = full[-RANGE_MONTHS:]
    # an unmatched payback waits for its purchase: never a "normal" category
    names = sorted({c for m in months for c in m.by_category if c != PAID_BACK_UNMATCHED})
    this = next((m for m in months if m.month == current), None)
    normals = []
    for name in names:
        values = [m.by_category.get(name, ZERO) for m in last]
        n = len(values)
        sure = n >= MIN_MONTHS
        normals.append(
            CategoryNormal(
                name,
                min(values) if sure else None,
                max(values) if sure else None,
                (sum(values, ZERO) / n).quantize(Decimal(1)) if sure else None,
                (typed or {}).get(name),
                this.by_category.get(name, ZERO) if this else ZERO,
                n,
            )
        )
    rejected_set = frozenset(rejected)
    patterns = [
        Pattern(p.id, p.text, p.basis, p.id in rejected_set)
        for p in _patterns(full, invested, today)
    ]
    return Profile(
        today,
        tuple(months),
        len(full),
        tuple(normals),
        tuple(patterns),
        history,
        invested,
        rejected_set,
        tuple(m.month for m in full),
    )


def _pay_year(full: Sequence[ProfileMonth], today: date) -> list[ProfileMonth]:
    """The months take-home pay a month is worked out from: this year's full months, or the
    last 12 full months early in a year. Nothing with under 3 full months."""
    if len(full) < MIN_MONTHS:
        return []
    return [m for m in full if m.month.year == today.year] or list(full[-12:])


def _patterns(
    full: Sequence[ProfileMonth], invested: InvestedSummary, today: date
) -> list[Pattern]:
    out: list[Pattern] = []
    if len(full) < MIN_MONTHS:
        return out
    year = _pay_year(full, today)
    pay = sum((m.take_home for m in year), ZERO) / len(year)
    out.append(
        Pattern(
            "take_home",
            f"You bring home ${pay:,.0f} a month",
            f"Take-home pay, {len(year)} month{'s' if len(year) != 1 else ''} "
            f"in {year[-1].month.year}",
        )
    )
    saved = sum((m.saved for m in year), ZERO)
    base = sum((m.take_home + m.invested - m.invested_outside_payroll for m in year), ZERO)
    if base > 0:
        out.append(
            Pattern(
                "keep",
                f"You keep {saved / base:.0%} of your pay",
                "Saved and invested, with your 401(k) and match",
            )
        )
    if len(full) >= 6:
        recent, before = full[-3:], full[-6:-3]
        for name in sorted({c for m in full for c in m.by_category}):
            r = sum((m.by_category.get(name, ZERO) for m in recent), ZERO) / 3
            b = sum((m.by_category.get(name, ZERO) for m in before), ZERO) / 3
            if b > 50 and r > b * (1 + CREEP_SHARE):
                out.append(
                    Pattern(
                        f"creep:{name}",
                        f"{name} is creeping up",
                        f"${r:,.0f} a month lately, from ${b:,.0f} the 3 months before",
                    )
                )
    biggest = max(
        (m for m in invested.months if m.month.year == today.year),
        key=lambda m: m.total,
        default=None,
    )
    if biggest is not None and biggest.total > 0:
        out.append(
            Pattern(
                "invest_month",
                f"{biggest.month.first_day:%B} was your biggest month for investing",
                f"${biggest.total:,.0f}, counting the match",
            )
        )
    return out


def net_worth_change(
    history: History, months: Sequence[ProfileMonth], start: date | None = None
) -> NetWorthChange | None:
    """How much of the change was money saved, and how much the market added.

    Market = the change in investments and property values, less the money that went into
    investment accounts (transfers in, 401(k), match). Saved = everything else: cash, debt
    paid off and that money in. Accounts seen for the first time count as neither."""
    # Saved and market need the bands, so imported totals only extend the chart.
    points = [p for p in history.points if p.has_bands and (start is None or p.day >= start)]
    if len(points) < 2:
        return None
    a, b = points[0], points[-1]
    added = [m for m in history.added if a.day < m.day <= b.day]
    added_total = sum((m.amount for m in added), ZERO)
    added_inv = sum((m.amount for m in added if m.band == "investments"), ZERO)
    added_prop = sum((m.amount for m in added if m.band == "property"), ZERO)
    inflows = sum(
        (m.into_investments for m in months if Month.of(a.day) < m.month <= Month.of(b.day)),
        ZERO,
    )
    market = (b.investments - a.investments - added_inv - inflows) + (
        b.homes - a.homes - added_prop
    )
    total = b.total - a.total - added_total
    return NetWorthChange(a, b, total - market, market, added_total)
