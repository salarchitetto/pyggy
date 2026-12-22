"""Net worth over time, from what was recorded (round 10 history rules).

Three sources, always labeled, and the better one wins on a day:
1. "saved": a day Pyggy recorded balances itself (or the person typed one in). Exact.
2. "imported": a row from the person's own spreadsheet.
3. "est": bank and card balances worked back from transactions, before the first record.

Never: a value for a day nothing was recorded (gaps stay gaps), today's shares or prices used
for the past, or an account with no data counted as zero. A day where an account has no data
and can't be worked back gets no estimated point at all.
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from finance_core.models import (
    Account,
    AccountType,
    BalanceSnapshot,
    Transaction,
)

ZERO = Decimal(0)
SAVED, IMPORTED, ESTIMATED = "saved", "imported", "est"
_RANK = {SAVED: 3, IMPORTED: 2, ESTIMATED: 1}
WORKED_BACK = frozenset({AccountType.CHECKING, AccountType.SAVINGS, AccountType.CREDIT_CARD})


@dataclass(frozen=True)
class Point:
    day: date
    cash: Decimal
    investments: Decimal
    homes: Decimal  # property: homes, land, vehicles and other things owned
    debts: Decimal  # positive: what's owed
    source: str  # saved, imported, est
    estimated_accounts: tuple[str, ...] = ()  # names worked back on this day
    only_total: Decimal | None = None  # an imported row with no bands: the total alone

    @property
    def total(self) -> Decimal:
        if self.only_total is not None:
            return self.only_total
        return self.cash + self.investments + self.homes - self.debts

    @property
    def has_bands(self) -> bool:
        return self.only_total is None


@dataclass(frozen=True)
class ImportedRow:
    day: date
    total: Decimal
    cash: Decimal | None = None
    investments: Decimal | None = None
    homes: Decimal | None = None
    debts: Decimal | None = None


@dataclass(frozen=True)
class AddedMark:
    """An account that already existed, seen for the first time: not a gain."""

    day: date
    name: str
    amount: Decimal  # its signed first balance
    band: str = "cash"  # cash, investments, property, debts


@dataclass(frozen=True)
class History:
    points: tuple[Point, ...]
    added: tuple[AddedMark, ...]
    no_data_before: Mapping[str, date]  # account -> its first record, when nothing earlier

    def first(self, source: str | None = None) -> Point | None:
        return next((p for p in self.points if source is None or p.source == source), None)


def _band(account: Account) -> str:
    if account.is_liability:
        return "debts"
    if account.is_cash:
        return "cash"
    if account.is_investment:
        return "investments"
    return "property"


def build_history(
    accounts: Sequence[Account],
    snapshots: Sequence[BalanceSnapshot],
    transactions: Sequence[Transaction],
    property_values: Mapping[str, Sequence[tuple[date, Decimal]]] | None = None,
    loan_balances: Mapping[str, Sequence[tuple[date, Decimal]]] | None = None,
    imported: Sequence[ImportedRow] = (),
) -> History:
    counted = [a for a in accounts if not a.archived and a.include_in_net_worth]
    by_id = {a.id: a for a in counted}
    per_acct: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    for s in sorted(snapshots, key=lambda s: s.as_of):
        if s.account_id in by_id:
            per_acct[s.account_id].append((s.as_of.date(), s.current))
    # one value per account per day: the last recorded that day
    daily: dict[str, tuple[list[date], list[Decimal]]] = {}
    for acct, rows in per_acct.items():
        days: list[date] = []
        values: list[Decimal] = []
        for d, v in rows:
            if days and days[-1] == d:
                values[-1] = v
            else:
                days.append(d)
                values.append(v)
        daily[acct] = (days, values)
    txns: dict[str, list[Transaction]] = defaultdict(list)
    for t in transactions:
        if t.account_id in by_id and not t.pending:
            txns[t.account_id].append(t)

    def recorded(series: Mapping[str, Sequence[tuple[date, Decimal]]] | None, d: date) -> Decimal:
        total = ZERO
        for rows in (series or {}).values():
            days = [r[0] for r in rows]
            i = bisect.bisect_right(days, d) - 1
            if i >= 0:
                total += rows[i][1]
        return total

    def worked_back(acct: Account, d: date) -> Decimal | None:
        if acct.type not in WORKED_BACK or acct.id not in daily:
            return None
        first_day, first_value = daily[acct.id][0][0], daily[acct.id][1][0]
        moved = sum((t.amount for t in txns[acct.id] if d < t.posted <= first_day), ZERO)
        # an asset had `moved` added since d; a card's balance owed went down by it
        return first_value - moved if not acct.is_liability else first_value + moved

    def point(d: date, source: str, allow_estimates: bool) -> Point | None:
        bands = {"cash": ZERO, "investments": ZERO, "property": ZERO, "debts": ZERO}
        estimated: list[str] = []
        for acct in counted:
            days, values = daily.get(acct.id, ([], []))
            i = bisect.bisect_right(days, d) - 1
            if i >= 0:
                value = values[i]
            elif allow_estimates and (est := worked_back(acct, d)) is not None:
                value = est
                estimated.append(acct.name)
            else:
                # Not recorded yet on this day: left out (never a zero) and its first record
                # is marked on the chart as an account added, not a gain.
                continue
            bands[_band(acct)] += value
        bands["property"] += recorded(property_values, d)
        bands["debts"] += recorded(loan_balances, d)
        return Point(
            d,
            bands["cash"],
            bands["investments"],
            bands["property"],
            bands["debts"],
            ESTIMATED if estimated else source,
            tuple(estimated),
        )

    saved_days = sorted({d for days, _v in daily.values() for d in days})
    best: dict[date, Point] = {}
    for d in saved_days:
        p = point(d, SAVED, allow_estimates=True)
        if p is not None:
            best[d] = p
    for row in imported:
        banded = row.cash is not None or row.investments is not None
        p = Point(
            row.day,
            row.cash or ZERO,
            row.investments or ZERO,
            row.homes or ZERO,
            row.debts or ZERO,
            IMPORTED,
            only_total=None if banded else row.total,
        )
        if row.day not in best or _RANK[best[row.day].source] < _RANK[IMPORTED]:
            best[row.day] = p
    # worked back: month ends before the first saved day, as far as transactions go. Only
    # when every account recorded from the start can be worked back (banks and cards);
    # otherwise a partial total would look like a drop, so there are no points instead.
    starters = [a for a, (days, _v) in daily.items() if saved_days and days[0] == saved_days[0]]
    if saved_days and all(by_id[a].type in WORKED_BACK for a in starters):
        earliest_txn = min((t.posted for ts in txns.values() for t in ts), default=None)
        d = _month_end_before(saved_days[0])
        while earliest_txn is not None and d >= earliest_txn:
            if d not in best and (p := point(d, ESTIMATED, allow_estimates=True)) is not None:
                best[d] = p
            d = _month_end_before(d)
    points = tuple(best[d] for d in sorted(best))
    # Added accounts are judged from Pyggy's own first record: an imported total already
    # includes accounts that existed then.
    own = [p for p in points if p.source != IMPORTED]
    start = own[0].day if own else None
    added = tuple(
        AddedMark(
            days[0],
            by_id[acct].name,
            -values[0] if by_id[acct].is_liability else values[0],
            _band(by_id[acct]),
        )
        for acct, (days, values) in daily.items()
        if start is not None and days[0] > start and by_id[acct].type not in WORKED_BACK
    )
    # no_data_before: accounts whose records start after the chart does
    no_data = {
        by_id[acct].name: days[0]
        for acct, (days, _v) in daily.items()
        if start is not None and days[0] > start and by_id[acct].type not in WORKED_BACK
    }
    return History(points, added, no_data)


def _month_end_before(d: date) -> date:
    return d.replace(day=1) - timedelta(days=1)
