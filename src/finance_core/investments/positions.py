"""Holdings with cost basis, gain and break-even cushion; market what-if; dividends; history.

Cushion: how far the price can fall before the holding is worth less than you paid.
A 25% cushion means a 25% drop takes you back to even: cushion = 1 - average cost / price.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from finance_core.models import Account, Holding, InvestmentTransaction, Security

ZERO = Decimal(0)


@dataclass(frozen=True)
class Position:
    security: Security
    account: Account
    shares: Decimal
    price: Decimal
    price_as_of: datetime | None
    cost: Decimal | None  # total paid; None when unknown
    test_price: bool = False

    @property
    def name(self) -> str:
        return self.security.name

    @property
    def value(self) -> Decimal:
        return self.shares * self.price

    @property
    def average_cost(self) -> Decimal | None:
        if self.cost is None or self.shares == 0:
            return None
        return self.cost / self.shares

    @property
    def gain(self) -> Decimal | None:
        return None if self.cost is None else self.value - self.cost

    @property
    def gain_pct(self) -> Decimal | None:
        if self.cost is None or self.cost == 0:
            return None
        return self.value / self.cost - 1

    @property
    def cushion(self) -> Decimal | None:
        """Positive: room before break-even. Negative: already below cost (see below_cost)."""
        avg = self.average_cost
        if avg is None or self.price == 0:
            return None
        return 1 - avg / self.price

    @property
    def below_cost(self) -> Decimal | None:
        """How far below cost, as a share of cost (e.g. 0.142 = 14.2% below)."""
        avg = self.average_cost
        if avg is None or avg == 0 or self.price >= avg:
            return None
        return 1 - self.price / avg

    @property
    def break_even_price(self) -> Decimal | None:
        return self.average_cost

    @property
    def stable(self) -> bool:
        """Doesn't move in the market what-if: cash, money market, stable value, bonds."""
        s = self.security
        text = f"{s.type} {s.name}".lower()
        return s.is_cash_equivalent or any(
            w in text
            for w in ("bond", "fixed_income", "stable value", "money market", "treasury", "cash")
        )


def build_positions(
    holdings: Sequence[Holding],
    securities: Mapping[str, Security],
    accounts: Mapping[str, Account],
    *,
    latest_closes: Mapping[str, tuple[date, Decimal]] | None = None,
    entered_costs: Mapping[str, Decimal] | None = None,
    test_prices: Mapping[str, Decimal] | None = None,
) -> list[Position]:
    """One row per holding, biggest value first.

    Price: a test price if the user typed one, else the fresher of the bank's price and the
    latest daily close. Cost: the bank's cost basis, else what the user entered ("$ paid",
    keyed by "<account id>|<security id>").
    """
    closes = latest_closes or {}
    entered = entered_costs or {}
    tests = test_prices or {}
    result = []
    for h in holdings:
        security = securities.get(h.security_id) or Security(h.security_id, None, h.security_id)
        account = accounts.get(h.account_id)
        if account is None:
            continue
        price, as_of = h.price, h.price_as_of
        close = closes.get(h.security_id)
        if close is not None and (as_of is None or close[0] > as_of.date()):
            price, as_of = (
                close[1],
                datetime.combine(close[0], datetime.min.time(), as_of.tzinfo if as_of else None),
            )
        is_test = h.security_id in tests
        if is_test:
            price = tests[h.security_id]
        cost = h.cost_basis
        key = f"{h.account_id}|{h.security_id}"
        if cost is None and key in entered:
            cost = entered[key]
        if security.is_cash_equivalent and cost is None:
            cost = h.quantity * h.price  # cash is worth what you put in
        result.append(Position(security, account, h.quantity, price, as_of, cost, is_test))
    return sorted(result, key=lambda p: p.value, reverse=True)


@dataclass(frozen=True)
class PositionTotals:
    value: Decimal
    cost: Decimal  # of positions with a known cost
    gain: Decimal
    count: int
    below_cost: int
    missing_cost: int
    taxable_gain: Decimal

    @property
    def gain_pct(self) -> Decimal | None:
        return None if self.cost == 0 else self.gain / self.cost

    @property
    def cushion(self) -> Decimal | None:
        known = self.value - (self.gain if self.cost else ZERO)
        return None if self.value == 0 or not self.cost else 1 - known / self.value


def totals(positions: Sequence[Position]) -> PositionTotals:
    known = [p for p in positions if p.cost is not None]
    cost = sum((p.cost or ZERO for p in known), ZERO)
    gain = sum((p.gain or ZERO for p in known), ZERO)
    taxable = sum(
        (p.gain or ZERO for p in known if p.account.tax_treatment.value == "taxable"), ZERO
    )
    return PositionTotals(
        value=sum((p.value for p in positions), ZERO),
        cost=cost,
        gain=gain,
        count=len(positions),
        below_cost=sum(1 for p in known if (p.gain or ZERO) < 0),
        # an account shown only by its balance has no funds to enter a cost for
        missing_cost=sum(1 for p in positions if p.cost is None and p.security.type != "balance"),
        taxable_gain=taxable,
    )


def summary_sentence(t: PositionTotals, money: Callable[[Decimal], str]) -> str:
    """Investments summary template (also Retirement views 2-4).

    1. Your investments are worth {value}.
    2. That's {gain} {more | less} than you paid, and {count} of {total} holdings
       {is | are} worth less than you paid. / …and every holding is worth more than you paid.
       Missing costs: add "leaving out {count} fund(s) with no cost entered".
    """
    fmt_money = money
    first = f"Your investments are worth {fmt_money(t.value)}."
    if t.count == 0:
        return first
    direction = "more" if t.gain >= 0 else "less"
    second = f"That’s {fmt_money(abs(t.gain))} {direction} than you paid"
    if t.missing_cost:
        n = t.missing_cost
        second += f", leaving out {n} fund{'s' if n != 1 else ''} with no cost entered"
    if t.below_cost:
        known = t.count - t.missing_cost
        verb = "is" if t.below_cost == 1 else "are"
        second += f", and {t.below_cost} of {known} holdings {verb} worth less than you paid."
    else:
        second += ", and every holding is worth more than you paid."
    return f"{first} {second}"


# -- market what-if ----------------------------------------------------------------------


@dataclass(frozen=True)
class WhatIfRow:
    group: str
    today: Decimal
    after: Decimal

    @property
    def change(self) -> Decimal:
        return self.after - self.today


def market_what_if(positions: Sequence[Position], change: Decimal) -> list[WhatIfRow]:
    """Main funds (outside the 401(k)) and 401(k) move by ``change``; stable money doesn't."""
    groups: dict[str, list[Decimal]] = {
        "Main funds": [ZERO, ZERO],
        "401(k)": [ZERO, ZERO],
        "Bonds, stable value and cash": [ZERO, ZERO],
    }
    for p in positions:
        if p.stable:
            key = "Bonds, stable value and cash"
            after = p.value
        else:
            key = "401(k)" if p.account.is_workplace_plan else "Main funds"
            after = p.value * (1 + change)
        groups[key][0] += p.value
        groups[key][1] += after
    rows = [WhatIfRow(k, v[0], v[1]) for k, v in groups.items() if v[0]]
    total = WhatIfRow(
        "Total", sum((r.today for r in rows), ZERO), sum((r.after for r in rows), ZERO)
    )
    return [*rows, total]


# -- dividends, buys, history ---------------------------------------------------------


def is_dividend(t: InvestmentTransaction) -> bool:
    """Cash paid out by a fund. Plaid sends some as type "cash", subtype "dividend"."""
    return t.type == "dividend" or (t.type != "buy" and t.subtype == "dividend")


def is_reinvested(t: InvestmentTransaction) -> bool:
    """A buy made with a fund's own dividend."""
    return "reinvest" in t.subtype.lower() or "reinvest" in t.description.lower()


@dataclass(frozen=True)
class DividendRow:
    security_id: str
    name: str
    per_share: Decimal | None
    yearly: Decimal  # trailing 12 months
    taxable: Decimal
    received_this_year: Decimal


def dividends(
    txns: Sequence[InvestmentTransaction],
    positions: Sequence[Position],
    today: date,
) -> list[DividendRow]:
    by_sec: dict[str, list[InvestmentTransaction]] = defaultdict(list)
    for t in txns:
        if is_dividend(t) and t.security_id:
            by_sec[t.security_id].append(t)
    shares: dict[str, Decimal] = defaultdict(lambda: ZERO)
    taxable_shares: dict[str, Decimal] = defaultdict(lambda: ZERO)
    names = {}
    for p in positions:
        shares[p.security.id] += p.shares
        names[p.security.id] = p.name
        if p.account.tax_treatment.value == "taxable":
            taxable_shares[p.security.id] += p.shares
    year_ago = date(today.year - 1, today.month, min(today.day, 28))
    rows = []
    for sec_id, items in by_sec.items():
        yearly = sum((t.amount for t in items if t.date > year_ago), ZERO)
        received = sum((t.amount for t in items if t.date.year == today.year), ZERO)
        total_shares = shares.get(sec_id, ZERO)
        share_taxable = (taxable_shares[sec_id] / total_shares) if total_shares else Decimal(1)
        rows.append(
            DividendRow(
                sec_id,
                names.get(sec_id, sec_id),
                yearly / total_shares if total_shares else None,
                yearly,
                yearly * share_taxable,
                received,
            )
        )
    return sorted(rows, key=lambda r: r.yearly, reverse=True)


@dataclass(frozen=True)
class Buy:
    day: date
    account: str
    fund: str
    shares: Decimal
    paid: Decimal
    price_paid: Decimal
    price_now: Decimal | None
    reinvested: bool
    ticker: str | None = None

    @property
    def gain(self) -> Decimal | None:
        return None if self.price_now is None else self.shares * self.price_now - self.paid

    @property
    def gain_pct(self) -> Decimal | None:
        return (
            None
            if self.price_now is None or self.paid == 0
            else (self.shares * self.price_now / self.paid - 1)
        )


def recent_buys(
    txns: Sequence[InvestmentTransaction],
    positions: Sequence[Position],
    accounts: Mapping[str, Account],
    limit: int | None = 8,
    since: date | None = None,
) -> list[Buy]:
    """Newest first. ``since``: only buys on or after that day."""
    prices = {p.security.id: p.price for p in positions}
    names = {p.security.id: p.name for p in positions}
    tickers = {p.security.id: p.security.ticker for p in positions}
    buys = [
        t
        for t in txns
        if t.type == "buy"
        and t.security_id
        and t.quantity > 0
        and (since is None or t.date >= since)
    ]
    buys.sort(key=lambda t: t.date, reverse=True)
    result = []
    for t in buys[:limit]:
        paid = -t.amount if t.amount < 0 else t.amount
        price_paid = t.price if t.price is not None else (paid / t.quantity)
        account = accounts.get(t.account_id)
        result.append(
            Buy(
                t.date,
                account.name if account else t.account_id,
                names.get(t.security_id or "", t.description),
                t.quantity,
                paid,
                price_paid,
                prices.get(t.security_id or ""),
                is_reinvested(t),
                tickers.get(t.security_id or ""),
            )
        )
    return result


@dataclass(frozen=True)
class HistoryPoint:
    as_of: datetime
    value: Decimal
    paid: Decimal
    total_invested: Decimal | None

    @property
    def gain(self) -> Decimal:
        return self.value - self.paid


def holdings_history(snapshots: Sequence[Holding]) -> list[HistoryPoint]:
    by_time: dict[datetime, list[Holding]] = defaultdict(list)
    for h in snapshots:
        if h.as_of is not None:
            by_time[h.as_of].append(h)
    points = []
    for when, items in by_time.items():
        value = sum((h.value for h in items), ZERO)
        paid = sum((h.cost_basis if h.cost_basis is not None else h.value for h in items), ZERO)
        points.append(HistoryPoint(when, value, paid, None))
    return sorted(points, key=lambda p: p.as_of, reverse=True)
