"""This month → Recurring and owed, and Real spending (canvas notes "Recurring and owed",
"Real spending"). Plain data; the UI only draws it."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from finance_core.dates import Month
from finance_core.ledger.real_spending import MonthlySpending, payback_candidates
from finance_core.models import Account, Transaction, TxnKind
from finance_core.month_ahead import look_alikes, per_month, year_totals
from finance_core.recurring import Bill, find_bills
from pyggy.storage.repos.owed import Owed

ZERO = Decimal(0)
REAL_KINDS = (TxnKind.FRIEND_REPAYMENT, TxnKind.PARTNER_RENT_SHARE, TxnKind.OTHER_INFLOW)
LOOKBACK_DAYS = 62


@dataclass(frozen=True)
class RecurringRow:
    name: str
    how_often: str  # Every month, Every 3 months, Every year
    amount: Decimal
    last: date
    next: date | None
    status: str  # active, yearly, stopped
    account_id: str = ""  # the account it's paid from, for whose-it-is marks
    kind: str = ""  # Phone, Gym, Music, ... or its category
    year_total: Decimal = ZERO  # charged this calendar year
    year_count: int = 0
    per_month: Decimal | None = None  # yearly and quarterly spread across months; None: stopped


@dataclass(frozen=True)
class OwedRow:
    owed: Owed
    suggested: Transaction | None  # money that came in matching it: "Is this them?"


@dataclass(frozen=True)
class MoneyInRow:
    """Money in that isn't pay, a refund or a transfer between their own accounts."""

    txn: Transaction
    chosen: TxnKind | None  # what the person said (None: not answered)
    guess: TxnKind  # a suggestion only: nothing counts until they choose
    reason: str
    purchase: Transaction | None  # the purchase a payback matches


@dataclass(frozen=True)
class CheckRow:
    txn: Transaction
    is_rent: bool | None  # None: not answered


@dataclass(frozen=True)
class RecurringOwedView:
    recurring: tuple[RecurringRow, ...]
    each_month: Decimal
    owed: tuple[OwedRow, ...]
    money_in: tuple[MoneyInRow, ...]
    checks: tuple[CheckRow, ...]
    before: Decimal
    after: Decimal
    by_category: tuple[tuple[str, Decimal, Decimal, Decimal], ...]  # name, before, back, after
    ask_partner: bool  # pooled money: never ask about the partner
    look_alikes: tuple[tuple[str, tuple[str, ...], Decimal], ...] = ()  # type, names, a month
    paid_back: tuple[tuple[Month, Decimal], ...] = ()  # friends paying you back, by month

    @property
    def each_year(self) -> Decimal:
        return self.each_month * 12


HOW_OFTEN = {"monthly": "Every month", "quarterly": "Every 3 months", "yearly": "Every year"}


def build_recurring_owed(
    *,
    today: date,
    posted: Sequence[Transaction],
    accounts: Mapping[str, Account],
    answered: Mapping[str, TxnKind],  # transaction id -> the person's choice
    owed: Sequence[Owed],
    spending: MonthlySpending | None,
    pooled: bool,
    partner_name: str = "",
    history: Mapping[Month, MonthlySpending] | None = None,
) -> RecurringOwedView:
    bills: list[Bill] = [
        b
        for b in find_bills(posted, accounts, today, min_count=2)
        if not b.name.endswith("Card") and b.name != "Card payment"
    ]
    totals = year_totals(posted, accounts, today.year)
    order = {"active": 0, "yearly": 1, "stopped": 2}
    rows = tuple(
        sorted(
            (
                RecurringRow(
                    b.name,
                    HOW_OFTEN.get(b.cadence, b.cadence),
                    b.amount,
                    b.last_paid,
                    None if b.stopped else b.next_due,
                    "stopped" if b.stopped else ("yearly" if b.cadence == "yearly" else "active"),
                    b.account_id,
                    totals[b.key].kind if b.key in totals else "",
                    totals[b.key].total if b.key in totals else ZERO,
                    totals[b.key].count if b.key in totals else 0,
                    per_month(b),
                )
                for b in bills
            ),
            key=lambda r: (order[r.status], -(r.per_month or ZERO), -r.year_total),
        )
    )
    each_month = sum((r.per_month or ZERO for r in rows), ZERO)
    by_name = {r.name: r for r in rows}
    alikes = tuple(
        (kind, tuple(names), sum((by_name[n].per_month or ZERO for n in names), ZERO))
        for kind, names in look_alikes([(r.name, r.kind, r.per_month) for r in rows])
    )
    paid_back: tuple[tuple[Month, Decimal], ...] = ()
    if history:
        now = Month.of(today)
        months = [
            (m, history[m].friend_repayments if m in history else ZERO)
            for m in (now.shift(-i) for i in range(11, -1, -1))
        ]
        while len(months) > 6 and not months[0][1]:  # from the first payback, 6 months at least
            months.pop(0)
        paid_back = tuple(months)
    since = today - timedelta(days=LOOKBACK_DAYS)
    money_in = []
    for t in posted:
        account = accounts.get(t.account_id)
        if t.posted < since or t.amount <= 0 or account is None or not account.is_cash:
            continue
        if t.kind not in REAL_KINDS:
            continue
        if pooled and t.kind is TxnKind.PARTNER_RENT_SHARE and t.id not in answered:
            continue
        chosen = answered.get(t.id)
        found = payback_candidates(t, posted)
        guess, reason = TxnKind.OTHER_INFLOW, "No purchase matches this amount"
        if found:
            guess = TxnKind.FRIEND_REPAYMENT
            p = found[0]
            share = "half of" if -p.amount == t.amount * 2 else "the same as"
            what = p.merchant or p.description
            reason = f"{share.capitalize()} {what} on {p.posted:%b} {p.posted.day}"
        elif (
            not pooled
            and partner_name
            and partner_name.split()[0].lower() in (t.description or "").lower()
        ):
            guess, reason = TxnKind.PARTNER_RENT_SHARE, f"From {partner_name.split()[0]}"
        elif not pooled and t.amount >= 300 and "rent" in (t.description or "").lower():
            guess, reason = TxnKind.PARTNER_RENT_SHARE, "Mentions rent"
        money_in.append(MoneyInRow(t, chosen, guess, reason, found[0] if len(found) == 1 else None))
    checks = tuple(
        CheckRow(
            t,
            True
            if t.kind is TxnKind.RENT_BY_CHECK and t.id in answered
            else (False if t.id in answered else None),
        )
        for t in posted
        if t.posted >= since
        and t.amount < 0
        and (t.check_number or "check" in t.description.lower())
    )
    before = spending.gross if spending else ZERO
    after = spending.real if spending else ZERO
    cats = []
    if spending is not None:
        names = sorted(set(spending.by_category) | set(spending.after_by_category))
        for n in names:
            b = spending.by_category.get(n, ZERO)
            a = spending.after_by_category.get(n, b)
            cats.append((n, b, b - a, a))
    owed_rows = []
    for o in owed:
        match = None
        if o.paid_at is None:
            match = next(
                (
                    t
                    for t in posted
                    if t.amount == o.amount
                    and t.posted >= o.created_at.date()
                    and accounts.get(t.account_id) is not None
                    and accounts[t.account_id].is_cash
                ),
                None,
            )
        owed_rows.append(OwedRow(o, match))
    return RecurringOwedView(
        rows,
        each_month,
        tuple(owed_rows),
        tuple(sorted(money_in, key=lambda r: r.txn.posted, reverse=True)),
        checks,
        before,
        after,
        tuple(cats),
        not pooled,
        alikes,
        paid_back,
    )


def this_month(spending: Mapping[Month, MonthlySpending], today: date) -> MonthlySpending | None:
    return spending.get(Month.of(today))
