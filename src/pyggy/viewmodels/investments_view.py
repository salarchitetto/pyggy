"""Plain figures for the Investments tab: recent buys, market moves, the money-in-vs-growth
projection, dividends, the taxable-account view, RSU scenarios and tracking over time.

Everything here is worked out from Pyggy's own records; nothing is typed in. Estimates are
labelled "est." where they are shown.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from finance_core.investments.positions import Buy, DividendRow, Position, is_dividend
from finance_core.models import Account, Holding, InvestmentTransaction
from finance_core.retirement import project
from finance_core.rsu import RsuGrant, VestYear
from pyggy.viewmodels.format import HIDDEN, money

ZERO = Decimal(0)
BUY_WINDOW_DAYS = 120  # "How each recent buy is doing" looks back about four months
TRACKING_ROWS = 30


def workplace_plan(account: Account) -> bool:
    """A 401(k)-style plan at work."""
    return (
        account.type.value == "retirement"
        and "ira" not in account.name.lower()
        and account.tax_treatment.value in ("tax_deferred", "roth")
    )


def taxable(account: Account) -> bool:
    return account.tax_treatment.value == "taxable"


def short_fund(ticker: str | None, name: str) -> str:
    return ticker or name


def month_range(first: date | None, last: date | None) -> str:
    """'Sep–Dec 2026', 'Dec 2026' or 'Nov 2025–Feb 2026'."""
    if first is None or last is None:
        return ""
    if (first.year, first.month) == (last.year, last.month):
        return f"{last:%b %Y}"
    if first.year == last.year:
        return f"{first:%b}–{last:%b %Y}"
    return f"{first:%b %Y}–{last:%b %Y}"


def short_money(value: Decimal | None, hidden: bool = False) -> str:
    """Big figures in three figures: $4.60M, $62.5M, $625M, $1.20B; smaller ones in full."""
    if value is None:
        return "—"
    if hidden:
        return HIDDEN
    v = abs(value)
    sign = "−" if value < 0 else ""
    for size, unit in ((Decimal(10) ** 9, "B"), (Decimal(10) ** 6, "M")):
        if v >= size:
            n = v / size
            places = 0 if n >= 100 else 1 if n >= 10 else 2
            return f"{sign}${n:.{places}f}{unit}"
    return money(value)


# -- recent buys ---------------------------------------------------------------------


@dataclass(frozen=True)
class BuyTotals:
    count: int
    paid: Decimal
    worth: Decimal  # buys with a price now, at that price
    gain: Decimal
    first: date | None
    last: date | None
    reinvested: int

    @property
    def gain_pct(self) -> Decimal | None:
        priced = self.worth - self.gain
        return None if priced == 0 else self.gain / priced

    @property
    def range_text(self) -> str:
        return month_range(self.first, self.last)


def buy_totals(buys: Sequence[Buy]) -> BuyTotals:
    priced = [b for b in buys if b.price_now is not None]
    worth = sum((b.shares * (b.price_now or ZERO) for b in priced), ZERO)
    gain = sum((b.gain or ZERO for b in priced), ZERO)
    days = [b.day for b in buys]
    return BuyTotals(
        len(buys),
        sum((b.paid for b in buys), ZERO),
        worth,
        gain,
        min(days, default=None),
        max(days, default=None),
        sum(1 for b in buys if b.reinvested),
    )


# -- what if the market moves ---------------------------------------------------------


@dataclass(frozen=True)
class MarketMove:
    change: Decimal
    everything: Decimal
    stock_funds: Decimal  # funds that move, outside workplace plans
    plan_funds: Decimal  # everything inside workplace plans (401(k) and similar)
    steady: Decimal  # bonds, stable value and cash outside workplace plans; they don't move
    gain: Decimal  # over what you paid, holdings with a known cost
    taxable_gain: Decimal
    price_fund: str | None  # the biggest fund that moves, to show its price
    price: Decimal | None


def market_move(positions: Sequence[Position], change: Decimal) -> MarketMove:
    """Funds that move change by ``change``; bonds, stable value and cash stay put."""
    everything = stock = plan = steady = gain = tax_gain = ZERO
    biggest: Position | None = None
    for p in positions:
        moves = not p.stable
        after = p.value * (1 + change) if moves else p.value
        everything += after
        if workplace_plan(p.account):
            plan += after
        elif moves:
            stock += after
        else:
            steady += after
        if p.cost is not None:
            gain += after - p.cost
            if taxable(p.account):
                tax_gain += after - p.cost
        is_fund = moves and p.security.type != "balance" and p.security.ticker
        if is_fund and (biggest is None or p.value > biggest.value):
            biggest = p
    return MarketMove(
        change,
        everything,
        stock,
        plan,
        steady,
        gain,
        tax_gain,
        biggest.security.ticker if biggest else None,
        biggest.price * (1 + change) if biggest else None,
    )


# -- projection: money in vs. growth --------------------------------------------------


@dataclass(frozen=True)
class ProjectionYear:
    year: int
    today: Decimal  # what you have now, kept flat
    added: Decimal  # new money put in so far
    growth: Decimal  # market growth so far, on both

    @property
    def total(self) -> Decimal:
        return self.today + self.added + self.growth


@dataclass(frozen=True)
class GrowthProjection:
    years: tuple[ProjectionYear, ...]
    rate: Decimal
    yearly: Decimal
    age_at_end: int | None

    @property
    def end(self) -> ProjectionYear:
        return self.years[-1]

    @property
    def growth_share(self) -> Decimal | None:
        total = self.end.total
        return None if total <= 0 else self.end.growth / total


def growth_projection(
    start: Decimal,
    yearly: Decimal,
    rate: Decimal,
    years: int,
    this_year: int,
    age: int | None = None,
) -> GrowthProjection:
    """Steady growth, before inflation, with the same amount put in each year (monthly)."""
    proj = project(start, yearly / 12, rate, ZERO, years * 12)
    rows = []
    for k in range(years + 1):
        m = 12 * k
        added = proj.new_money[m]
        total = proj.nominal[m]
        rows.append(ProjectionYear(this_year + k, start, added, total - start - added))
    return GrowthProjection(tuple(rows), rate, yearly, age + years if age is not None else None)


def default_yearly(monthly: Decimal | None) -> Decimal:
    """This year's investing pace a year, to the nearest $1,000."""
    if not monthly or monthly <= 0:
        return ZERO
    return (monthly * 12 / 1000).quantize(Decimal(1)) * 1000


# -- dividends and the taxable account ---------------------------------------------------


@dataclass(frozen=True)
class DividendLine:
    fund: str
    account: str
    shares: Decimal
    per_share: Decimal
    yearly: Decimal
    taxable: bool


@dataclass(frozen=True)
class DividendSummary:
    yearly: Decimal
    taxable: Decimal
    received: Decimal  # this calendar year, what Pyggy can see

    @property
    def monthly(self) -> Decimal:
        return self.yearly / 12


def dividend_lines(
    positions: Sequence[Position], rows: Sequence[DividendRow]
) -> list[DividendLine]:
    """Each fund in each account: shares × the fund's dividends a share over the past year.
    Workplace plans are left out; their dividends stay inside the plan."""
    per_share = {r.security_id: r.per_share for r in rows if r.per_share}
    lines = []
    for p in positions:
        rate = per_share.get(p.security.id)
        if rate is None or workplace_plan(p.account) or p.shares <= 0:
            continue
        lines.append(
            DividendLine(
                short_fund(p.security.ticker, p.name),
                p.account.name,
                p.shares,
                rate,
                p.shares * rate,
                taxable(p.account),
            )
        )
    return sorted(lines, key=lambda d: d.yearly, reverse=True)


def dividend_summary(rows: Sequence[DividendRow]) -> DividendSummary:
    return DividendSummary(
        sum((r.yearly for r in rows), ZERO),
        sum((r.taxable for r in rows), ZERO),
        sum((r.received_this_year for r in rows), ZERO),
    )


@dataclass(frozen=True)
class Sale:
    day: date
    fund: str
    account: str
    shares: Decimal
    amount: Decimal


@dataclass(frozen=True)
class TaxYear:
    year: int
    dividends: Decimal  # paid into taxable accounts this year
    dividend_funds: tuple[str, ...]
    sales: tuple[Sale, ...]
    since: date | None  # the oldest investment activity Pyggy has

    @property
    def sales_total(self) -> Decimal:
        return sum((s.amount for s in self.sales), ZERO)

    @property
    def partial_year(self) -> bool:
        """Pyggy's records start after January 1, so earlier activity isn't counted."""
        return self.since is None or self.since > date(self.year, 1, 1)


def tax_year(
    txns: Sequence[InvestmentTransaction],
    accounts: dict[str, Account] | Sequence[Account],
    names: dict[str, str],
    today: date,
) -> TaxYear:
    """Dividends and sales in taxable accounts this calendar year. ``names``: security id to
    a short fund name."""
    by_id = accounts if isinstance(accounts, dict) else {a.id: a for a in accounts}
    divs = ZERO
    funds: list[str] = []
    sales = []
    for t in txns:
        account = by_id.get(t.account_id)
        if account is None or not taxable(account) or t.date.year != today.year:
            continue
        fund = names.get(t.security_id or "", t.description or "a fund")
        if is_dividend(t):
            divs += abs(t.amount)
            if fund not in funds:
                funds.append(fund)
        elif t.type == "sell" and t.amount:
            sales.append(Sale(t.date, fund, account.name, abs(t.quantity), abs(t.amount)))
    sales.sort(key=lambda s: s.day, reverse=True)
    return TaxYear(
        today.year,
        divs,
        tuple(funds),
        tuple(sales),
        min((t.date for t in txns), default=None),
    )


# -- tracking over time --------------------------------------------------------------


@dataclass(frozen=True)
class TrackingRow:
    day: date
    with_cost: Decimal  # value of holdings with a known cost
    cost: Decimal
    everything: Decimal  # every holding Pyggy saved that day

    @property
    def gain(self) -> Decimal:
        return self.with_cost - self.cost

    @property
    def gain_pct(self) -> Decimal | None:
        return None if self.cost == 0 else self.gain / self.cost


def tracking(snapshots: Sequence[Holding], limit: int = TRACKING_ROWS) -> list[TrackingRow]:
    """One row per day Pyggy saved holdings, newest first; the last save of each day wins."""
    days: dict[date, dict[tuple[str, str], Holding]] = {}
    for h in snapshots:
        if h.as_of is None:
            continue
        day = h.as_of.astimezone().date()
        key = (h.account_id, h.security_id)
        kept = days.setdefault(day, {}).get(key)
        if kept is None or (kept.as_of is not None and h.as_of > kept.as_of):
            days[day][key] = h
    rows = []
    for day in sorted(days, reverse=True)[:limit]:
        items = list(days[day].values())
        known = [h for h in items if h.cost_basis is not None]
        rows.append(
            TrackingRow(
                day,
                sum((h.value for h in known), ZERO),
                sum((h.cost_basis or ZERO for h in known), ZERO),
                sum((h.value for h in items), ZERO),
            )
        )
    return rows


# -- RSU scenarios ---------------------------------------------------------------------

SCENARIOS = (
    (Decimal("0.5"), "½×"),
    (Decimal(1), "Today"),
    (Decimal(2), "2×"),
    (Decimal(3), "3×"),
    (Decimal(5), "5×"),
    (Decimal(8), "8×"),
    (Decimal(10), "10×"),
)


@dataclass(frozen=True)
class RsuScenario:
    label: str
    price: Decimal


def rsu_scenarios(price: Decimal | None) -> list[RsuScenario]:
    """Multiples of the share price saved in Settings."""
    if not price or price <= 0:
        return []
    return [RsuScenario(name, (price * f).quantize(Decimal("0.01"))) for f, name in SCENARIOS]


@dataclass(frozen=True)
class RsuVestRow:
    year: int
    units: Decimal
    vested: bool
    cumulative_units: Decimal
    cumulative_share: Decimal
    cumulative_value: Decimal
    after_tax: Decimal


@dataclass(frozen=True)
class RsuPicture:
    price: Decimal
    tax: Decimal
    total_units: Decimal
    before_tax: Decimal
    after_tax: Decimal
    vested_units: Decimal
    next_vest: VestYear | None
    company_value: Decimal | None
    months_of_investing: Decimal | None  # after tax ÷ what you invest a month
    rows: tuple[RsuVestRow, ...]


def rsu_picture(
    grant: RsuGrant, price: Decimal, tax: Decimal, monthly_investing: Decimal | None = None
) -> RsuPicture:
    rows = []
    running = ZERO
    for v in grant.schedule:
        running += v.shares
        value = running * price
        rows.append(
            RsuVestRow(
                v.year,
                v.shares,
                v.vested,
                running,
                running / grant.total_shares if grant.total_shares else ZERO,
                value,
                value * (1 - tax),
            )
        )
    before = grant.total_shares * price
    after = before * (1 - tax)
    months = after / monthly_investing if monthly_investing and monthly_investing > 0 else None
    return RsuPicture(
        price,
        tax,
        grant.total_shares,
        before,
        after,
        grant.vested_shares,
        next((v for v in grant.schedule if not v.vested), None),
        price * grant.shares_outstanding if grant.shares_outstanding else None,
        months,
        tuple(rows),
    )
