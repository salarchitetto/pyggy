"""The next 30 days in checking: bills, paychecks and investing, before everyday spending."""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from finance_core.models import Account, Transaction, TxnKind
from finance_core.recurring import Bill, payee_key

ZERO = Decimal(0)


@dataclass(frozen=True)
class Event:
    day: date
    item: str
    how: str  # "autopay", "you pay", "income", "investing"
    amount: Decimal  # + money in, - money out
    balance_after: Decimal = ZERO
    lowest: bool = False


def _series_next(txns: Sequence[Transaction], today: date, horizon: date) -> list[date]:
    """Future dates of a regular series (weekly to monthly) up to ``horizon``."""
    if len(txns) < 3:
        return []
    days = sorted(t.posted for t in txns)
    gaps = [(b - a).days for a, b in itertools.pairwise(days)]
    typical = median(gaps[-6:])
    if not 6 <= typical <= 35:
        return []
    if 13 <= typical <= 17:  # twice a month, e.g. the 15th and the last day
        from calendar import monthrange

        anchors = sorted({31 if d.day >= 28 else d.day for d in days[-4:]})
        out = []
        cursor = today + timedelta(days=1)
        while cursor <= horizon:
            last = monthrange(cursor.year, cursor.month)[1]
            if any(min(a, last) == cursor.day for a in anchors):
                out.append(cursor)
            cursor += timedelta(days=1)
        return out
    from finance_core.recurring import _advance

    cadence = "monthly" if typical >= 25 else "every"
    nxt, out = days[-1], []
    while nxt <= horizon:
        nxt = _advance(nxt, cadence, round(typical))
        if today < nxt <= horizon:
            out.append(nxt)
    return out


def recurring_flows(
    transactions: Sequence[Transaction],
    accounts: Mapping[str, Account],
    kind: TxnKind,
    today: date,
    horizon: date,
) -> list[tuple[date, str, Decimal]]:
    """Upcoming paychecks (INCOME) or investing transfers, from their history."""
    groups: dict[str, list[Transaction]] = defaultdict(list)
    for t in transactions:
        account = accounts.get(t.account_id)
        if t.pending or t.kind is not kind or account is None or not account.is_cash:
            continue
        if t.posted < today - timedelta(days=120):
            continue
        groups[payee_key(t)].append(t)
    out = []
    for series in groups.values():
        series.sort(key=lambda t: t.posted)
        amount = series[-1].amount
        name = (
            "Paycheck"
            if kind is TxnKind.INCOME
            else ("To " + (series[-1].merchant or series[-1].description.title())[:28])
        )
        for day in _series_next(series, today, horizon):
            out.append((day, name, amount))
    return out


def checking_forecast(
    start_balance: Decimal,
    bills: Sequence[Bill],
    income: Sequence[tuple[date, str, Decimal]],
    investing: Sequence[tuple[date, str, Decimal]],
    accounts: Mapping[str, Account],
    today: date,
    days: int = 30,
) -> list[Event]:
    """Events in date order with the balance after each; the lowest point is marked."""
    end = today + timedelta(days=days)
    events: list[Event] = []
    for b in bills:
        account = accounts.get(b.account_id)
        if b.stopped or not today < b.next_due <= end or account is None or not account.is_cash:
            continue
        card = b.card_payment or b.key.startswith("CARD:")  # from the kind, never the name
        how = "you pay" if card else "autopay"
        events.append(Event(b.next_due, b.name, how, -b.amount))
    events += [Event(d, n, "income", a) for d, n, a in income]
    events += [Event(d, n, "investing", a) for d, n, a in investing]
    order = {"income": 0, "autopay": 1, "investing": 2, "you pay": 3}
    events.sort(key=lambda e: (e.day, order.get(e.how, 9)))
    balance = start_balance
    with_balance = []
    for e in events:
        balance += e.amount
        with_balance.append(Event(e.day, e.item, e.how, e.amount, balance))
    if with_balance:
        low = min(range(len(with_balance)), key=lambda i: with_balance[i].balance_after)
        e = with_balance[low]
        with_balance[low] = Event(e.day, e.item, e.how, e.amount, e.balance_after, True)
    return with_balance


def daily_spending(
    transactions: Sequence[Transaction],
    accounts: Mapping[str, Account],
    year: int,
    month: int,
) -> list[Decimal]:
    """Cumulative spending (before repayments) by day of the month."""
    from calendar import monthrange

    from finance_core.budget import SPENDING_KINDS

    days = monthrange(year, month)[1]
    per_day = [ZERO] * days
    for t in transactions:
        account = accounts.get(t.account_id)
        if (
            t.pending
            or account is None
            or t.kind not in SPENDING_KINDS
            or t.posted.year != year
            or t.posted.month != month
        ):
            continue
        if t.kind is TxnKind.LOAN_PAYMENT and account.is_liability:
            continue
        per_day[t.posted.day - 1] += -t.amount
    out, total = [], ZERO
    for v in per_day:
        total += v
        out.append(total)
    return out
