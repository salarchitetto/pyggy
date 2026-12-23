"""Plain data for Investments and Retirement (Holdings, What if, Income and history, Outlook)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from finance_core.cashflow import MonthlyCashFlow
from finance_core.dates import Month
from finance_core.investments.positions import (
    Buy,
    DividendRow,
    HistoryPoint,
    Position,
    PositionTotals,
    build_positions,
    dividends,
    holdings_history,
    recent_buys,
    totals,
)
from finance_core.models import Account, BalanceSnapshot, Holding, InvestmentTransaction, Security
from finance_core.networth import latest_snapshots, net_worth
from finance_core.profile import Profile
from finance_core.reference import ScfPeers, age_band, percentile_rank
from finance_core.retirement import (
    Outlook,
    default_milestones,
    investing_rate,
    milestone_years,
    outlook,
)
from finance_core.rsu import RsuGrant, VestYear
from pyggy.viewmodels.investments_view import (
    BUY_WINDOW_DAYS,
    TaxYear,
    TrackingRow,
    tax_year,
    tracking,
)

ZERO = Decimal(0)
DEFAULT_GROWTH = Decimal("0.07")
DEFAULT_INFLATION = Decimal("0.025")  # decision 14


@dataclass(frozen=True)
class HoldingsData:
    positions: tuple[Position, ...]
    totals: PositionTotals
    buys: tuple[Buy, ...]
    dividends: tuple[DividendRow, ...]
    history: tuple[HistoryPoint, ...]
    as_of: datetime | None
    rsu: RsuGrant | None
    rsu_price: Decimal | None
    rsu_settings: Mapping[str, Any] = field(default_factory=dict)
    raw: Mapping[str, Any] = field(default_factory=dict)  # inputs, to re-price for tests
    rsu_tax_default: Decimal | None = None  # from filing status, pay before tax and state
    rsu_tax_basis: str = ""
    buy_history: tuple[Buy, ...] = ()  # every buy in about the last four months
    tax_year: TaxYear | None = None  # taxable accounts: dividends and sales this year
    tracking: tuple[TrackingRow, ...] = ()  # one row per saved day

    def with_test_prices(
        self, tests: Mapping[str, Decimal]
    ) -> tuple[list[Position], PositionTotals]:
        """Positions and totals at typed test prices (never saved)."""
        if not tests:
            return list(self.positions), self.totals
        r = self.raw
        positions = build_positions(
            r["holdings"],
            r["securities"],
            r["accounts"],
            latest_closes=r["closes"],
            entered_costs=r["entered"],
            test_prices=tests,
        )
        positions += [p for p in self.positions if p.security.id.startswith("balance:")]
        return positions, totals(positions)


def build_holdings(
    *,
    holdings: Sequence[Holding],
    all_holdings: Sequence[Holding],
    securities: Mapping[str, Security],
    accounts: Mapping[str, Account],
    inv_txns: Sequence[InvestmentTransaction],
    closes: Mapping[str, tuple[date, Decimal]],
    entered_costs: Mapping[str, Decimal],
    today: date,
    rsu_settings: Mapping[str, Any],
    account_filter: set[str] | None = None,
    test_prices: Mapping[str, Decimal] | None = None,
    balance_only: Mapping[str, tuple[Decimal, datetime]] | None = None,
) -> HoldingsData:
    """``balance_only``: investment accounts with a balance but no holdings listed (e.g. a
    401(k) typed in by hand). Each shows as one row, so Investments, Retirement and Today
    add up the same money."""
    chosen = [h for h in holdings if account_filter is None or h.account_id in account_filter]
    positions = build_positions(
        chosen,
        securities,
        accounts,
        latest_closes=closes,
        entered_costs=entered_costs,
        test_prices=test_prices,
    )
    with_rows = {h.account_id for h in chosen}
    for acct_id, (value, when) in (balance_only or {}).items():
        account = accounts.get(acct_id)
        if account is None or acct_id in with_rows:
            continue
        if account_filter is not None and acct_id not in account_filter:
            continue
        positions.append(
            Position(
                Security(
                    f"balance:{acct_id}", None, "Account balance (no holdings listed)", "balance"
                ),
                account,
                Decimal(1),
                value,
                when,
                None,
            )
        )
    txns = [t for t in inv_txns if account_filter is None or t.account_id in account_filter]
    history = holdings_history(
        [h for h in all_holdings if account_filter is None or h.account_id in account_filter]
    )
    as_of = max((p.price_as_of for p in positions if p.price_as_of), default=None)
    grant, price = _rsu(rsu_settings, today)
    raw = {
        "holdings": chosen,
        "securities": securities,
        "accounts": accounts,
        "closes": closes,
        "entered": entered_costs,
    }
    names = {p.security.id: p.security.ticker or p.name for p in positions}
    window = today - timedelta(days=BUY_WINDOW_DAYS)
    return HoldingsData(
        tuple(positions),
        totals(positions),
        tuple(recent_buys(txns, positions, accounts)),
        tuple(
            dividends(
                [
                    t
                    for t in txns
                    if t.account_id not in accounts or not _workplace_plan(accounts[t.account_id])
                ],
                [p for p in positions if not _workplace_plan(p.account)],  # no 401(k) funds
                today,
            )
        ),
        tuple(history[:15]),
        as_of,
        grant,
        price,
        dict(rsu_settings),
        raw,
        buy_history=tuple(recent_buys(txns, positions, accounts, limit=None, since=window)),
        tax_year=tax_year(txns, dict(accounts), names, today),
        tracking=tuple(
            tracking(
                [
                    h
                    for h in all_holdings
                    if account_filter is None or h.account_id in account_filter
                ]
            )
        ),
    )


def _rsu(settings: Mapping[str, Any], today: date) -> tuple[RsuGrant | None, Decimal | None]:
    if not settings or not settings.get("total_shares"):
        return None, None
    total = Decimal(str(settings["total_shares"]))
    years = int(settings.get("years", 4))
    first = int(settings.get("first_year", today.year - 1))
    vested = int(settings.get("vested_years", max(0, min(years, today.year - first))))
    each = total / years
    schedule = tuple(VestYear(first + i, each, i < vested) for i in range(years))
    outstanding = settings.get("shares_outstanding")
    grant = RsuGrant(total, schedule, Decimal(str(outstanding)) if outstanding else None)
    return grant, Decimal(str(settings.get("price", "0")))


# -- Retirement outlook ------------------------------------------------------------------


@dataclass(frozen=True)
class PeerRow:
    label: str
    value: Decimal
    rank_text: str
    p25: Decimal
    p75: Decimal
    median: Decimal
    source: str


@dataclass(frozen=True)
class YearRow:
    year: int
    invested: Decimal
    growth: Decimal
    year_end: Decimal


@dataclass(frozen=True)
class RetirementData:
    today: date
    age: int | None
    invested: Decimal
    invested_as_of: datetime | None
    monthly_default: Decimal
    spending_default: Decimal
    growth_default: Decimal
    inflation: Decimal
    rate: Decimal | None  # investing share of pay, this year
    invested_this_year: Decimal
    pay_this_year: Decimal
    plan_now: Decimal | None
    actual_now: Decimal
    plan_label: str
    plan_points: tuple[tuple[date, Decimal | None, Decimal | None], ...]
    actual_history: tuple[tuple[date, Decimal], ...]  # month-end invested
    monthly_history: tuple[tuple[Month, Decimal], ...]  # money in per month
    peers: tuple[PeerRow, ...]
    years: tuple[YearRow, ...]
    peer_note: str = ""
    enough_multiple: Decimal = Decimal(25)
    enough_note: str = ""  # what Property changed about the spending "enough" must cover
    college_lumps: tuple[Any, ...] = ()
    freed_childcare: tuple[tuple[int, Decimal], ...] = ()  # used only when ticked
    has_partner: bool = False  # LumpSum draws for college goals with an amount
    household_note: str = ""  # childcare and college: what's counted, or not yet

    def outlook(
        self,
        growth: Decimal,
        monthly: Decimal,
        spending: Decimal,
        lumps: Sequence[Any] = (),
        *,
        invest_freed: bool = False,
        partner_monthly: Decimal = ZERO,
    ) -> Outlook:
        """``invest_freed``: the "Invest what childcare frees up" tick (off unless ticked).
        ``partner_monthly``: "Partner invests a month", which starts at 0 and is never
        guessed. Retirement and When to quit pass the same values, so they agree."""
        extra: list[tuple[int, Decimal]] = list(self.freed_childcare) if invest_freed else []
        if partner_monthly:
            extra.append((1, partner_monthly))
        return outlook(
            self.invested,
            monthly,
            spending,
            growth,
            self.inflation,
            720,
            [*lumps, *self.college_lumps],  # college always counts once it has an amount
            self.enough_multiple,
            extra,
        )

    def milestones(self, view: Outlook) -> tuple[list[Decimal], list[list[int | None]]]:
        amounts = default_milestones(self.invested, view.enough)
        return amounts, milestone_years([view.low, view.mid, view.high], amounts, self.today)


def _interpolate(
    points: Sequence[tuple[date, Decimal | None, Decimal | None]], day: date, column: int
) -> Decimal | None:
    known = [(d, v[column - 1]) for d, *v in points if v[column - 1] is not None]
    if not known:
        return None
    before = [(d, v) for d, v in known if d <= day]
    after = [(d, v) for d, v in known if d >= day]
    if not before:
        return None
    if not after:
        return before[-1][1]
    (d0, v0), (d1, v1) = before[-1], after[0]
    if d1 == d0:
        return v0
    share = Decimal((day - d0).days) / Decimal((d1 - d0).days)
    return v0 + (v1 - v0) * share  # type: ignore[operator]


def build_retirement(
    *,
    now: datetime,
    accounts: Sequence[Account],
    balances: Sequence[BalanceSnapshot],
    flows: Sequence[MonthlyCashFlow],
    year_flows: Sequence[MonthlyCashFlow],
    profile: Mapping[str, Any],
    plan_points: Sequence[Any],
    peers: ScfPeers | None,
    trailing_spending: Decimal,
    assumptions: Mapping[str, Any] | None = None,
    money: Profile | None = None,
) -> RetirementData:
    """``money``: the shared profile. When given, investing a month, the yearly invested
    totals and the savings rate come from it (Invested by month), so they match everywhere."""
    today = now.astimezone().date()
    month = Month.of(today)
    invest_accounts = [
        a
        for a in accounts
        if a.is_investment and a.include_in_net_worth and a.tax_treatment.value != "education"
    ]  # 529s are for college
    latest = latest_snapshots(balances, now)
    invested = sum((latest[a.id].current for a in invest_accounts if a.id in latest), ZERO)
    as_of = min((latest[a.id].as_of for a in invest_accounts if a.id in latest), default=None)

    complete = [f for f in flows if f.month < month][-6:]
    monthly = (
        sum((f.invested_from_checking + f.k401 for f in complete), ZERO) / len(complete)
        if complete
        else ZERO
    ).quantize(Decimal(1))
    if money is not None:
        done_inv = [m for m in money.invested.months if m.month < month][-6:]
        if done_inv:
            monthly = (sum((m.total for m in done_inv), ZERO) / len(done_inv)).quantize(Decimal(1))
    goal = profile.get("retirement_spending_goal")
    spending = Decimal(str(goal)) if goal else trailing_spending.quantize(Decimal(1))

    done = [f for f in year_flows if f.month <= month]
    invested_year = sum((f.invested_from_checking + f.k401 for f in done), ZERO)
    if money is not None:
        invested_year = money.invested.year_total(today.year)
    take_home = sum((f.take_home for f in done), ZERO)
    k401 = sum((f.k401 for f in done), ZERO)
    rate = investing_rate(sum((f.invested_from_checking for f in done), ZERO), k401, take_home)
    if money is not None:
        this_year = [m for m in money.months if m.month.year == today.year and m.month <= month]
        payroll_part = sum((m.invested - m.invested_outside_payroll for m in this_year), ZERO)
        base = sum((m.take_home for m in this_year), ZERO) + payroll_part
        rate = None if base <= 0 else invested_year / base

    points = tuple((p.date, p.actual, p.projected) for p in plan_points)
    nw_now = net_worth(accounts, balances, now).total
    plan_now = _interpolate(points, today, 2)
    first_plan = min((d for d, _a, p in points if p is not None), default=None)
    label = f"your {first_plan.year} plan" if first_plan else "your plan"

    history = []
    for back in range(36, -1, -1):
        m = month.shift(-back)
        at = now if back == 0 else datetime.combine(m.last_day, datetime.max.time(), now.tzinfo)
        snap = latest_snapshots(balances, at)
        value = sum((snap[a.id].current for a in invest_accounts if a.id in snap), ZERO)
        if value:
            history.append((m.last_day if back else today, value))
    money_in = tuple((f.month, f.invested_from_checking + f.k401) for f in flows)

    birth = profile.get("birth_year")
    age = today.year - int(birth) if birth else None
    peer_rows: list[PeerRow] = []
    note = ""
    if peers is not None and age is not None:
        group = peers.groups[age_band(age)]
        _pct, text = percentile_rank(nw_now, group)
        peer_rows.append(
            PeerRow(
                "Net worth",
                nw_now,
                text.capitalize(),
                group.percentiles[25],
                group.percentiles[75],
                group.median,
                f"Fed SCF {peers.survey_year}, ages {group.label}",
            )
        )
        note = (
            f"Ages {group.label}, Federal Reserve Survey of Consumer Finances "
            f"{peers.survey_year}. Invested and savings-rate peers need Vanguard data, "
            "not included yet."
        )

    years = []
    by_year: dict[int, Decimal] = {}
    if money is not None:
        for im in money.invested.months:
            by_year[im.month.year] = by_year.get(im.month.year, ZERO) + im.total
    else:
        for f in flows:
            by_year[f.month.year] = (
                by_year.get(f.month.year, ZERO) + f.invested_from_checking + f.k401
            )
    ends = {}
    for d, v in history:
        ends[d.year] = v
    prev = None
    for y in sorted(ends):
        if prev is not None and y in by_year:
            contributed = by_year[y]
            years.append(YearRow(y, contributed, ends[y] - prev - contributed, ends[y]))
        prev = ends[y]
    a = assumptions or {}
    return RetirementData(
        today,
        age,
        invested,
        as_of,
        monthly,
        spending,
        Decimal(str(a.get("growth", DEFAULT_GROWTH))),
        Decimal(str(a.get("inflation", DEFAULT_INFLATION))),
        rate,
        invested_year,
        take_home + k401,
        plan_now,
        nw_now,
        label,
        points,
        tuple(history),
        money_in,
        tuple(peer_rows),
        tuple(years),
        note,
        Decimal(str(a.get("enough_multiple", 25))),
    )


def _workplace_plan(account: Account) -> bool:
    """A 401(k)-style plan at work (the dividend card leaves these out). Only from the
    person's answer, never from the account's name."""
    return account.is_workplace_plan


@dataclass(frozen=True)
class HoldingRow:
    """One fund, with every account that holds it added together (Investments, Holdings)."""

    positions: tuple[Any, ...]  # finance_core Position, biggest first

    @property
    def first(self) -> Any:
        return self.positions[0]

    @property
    def name(self) -> str:
        return str(self.first.name)

    @property
    def is_balance(self) -> bool:
        return bool(self.first.security.type == "balance")

    @property
    def shares(self) -> Decimal:
        return sum((p.shares for p in self.positions), Decimal(0))

    @property
    def price(self) -> Decimal:
        return Decimal(self.first.price)

    @property
    def value(self) -> Decimal:
        return sum((p.value for p in self.positions), Decimal(0))

    @property
    def cost(self) -> Decimal | None:
        """What was paid, when it's known for every account holding it."""
        if any(p.cost is None for p in self.positions):
            return None
        return sum((p.cost for p in self.positions), Decimal(0))

    @property
    def average_cost(self) -> Decimal | None:
        cost = self.cost
        return None if cost is None or self.shares == 0 else cost / self.shares

    @property
    def gain(self) -> Decimal | None:
        cost = self.cost
        return None if cost is None else self.value - cost

    @property
    def gain_pct(self) -> Decimal | None:
        cost = self.cost
        return None if not cost else (self.value - cost) / cost

    @property
    def cushion(self) -> Decimal | None:
        avg = self.average_cost
        return None if avg is None or self.price == 0 else 1 - avg / self.price

    @property
    def below_cost(self) -> Decimal | None:
        avg = self.average_cost
        return None if avg is None or avg == 0 or self.price >= avg else 1 - self.price / avg

    @property
    def missing(self) -> tuple[Any, ...]:
        """Accounts holding it with no cost yet (the "$ paid" to enter)."""
        return tuple(p for p in self.positions if p.cost is None and p.security.type != "balance")


def merge_positions(positions: Sequence[Any]) -> list[HoldingRow]:
    """The same fund in several accounts is one row, biggest value first."""
    groups: dict[str, list[Any]] = {}
    for p in positions:
        key = p.security.id if p.security.type != "balance" else f"{p.account.id}|balance"
        groups.setdefault(key, []).append(p)
    rows = [
        HoldingRow(tuple(sorted(g, key=lambda p: p.value, reverse=True))) for g in groups.values()
    ]
    return sorted(rows, key=lambda r: r.value, reverse=True)


def split_paid(paid: Decimal, missing: Sequence[Any]) -> dict[str, Decimal]:
    """What was paid for a fund held in several accounts, split by shares: the "$ paid" to save
    for each "<account id>|<security id>"."""
    shares = sum((p.shares for p in missing), Decimal(0))
    if not missing:
        return {}
    if shares == 0:
        return {f"{missing[0].account.id}|{missing[0].security.id}": paid}
    return {
        f"{p.account.id}|{p.security.id}": (paid * p.shares / shares).quantize(Decimal("0.01"))
        for p in missing
    }


def holding_counts(positions: Sequence[Any]) -> tuple[int, int, int]:
    """(holdings, with a known cost, still needing a cost) as the Holdings table shows them:
    a fund held in several accounts is one holding, so the tiles count the rows people see.
    An account shown only by its balance has no funds to enter a cost for."""
    rows = merge_positions(positions)
    known = sum(1 for r in rows if any(p.cost is not None for p in r.positions))
    missing = sum(
        1 for r in rows if any(p.cost is None and p.security.type != "balance" for p in r.positions)
    )
    return len(rows), known, missing
