"""Find repeating bills (rent, utilities, subscriptions, loan and card payments).

A series is the same payee (normalised description or merchant) paid from the user's
accounts at least three times, at a regular interval (about monthly or yearly), with
similar amounts. The next due date is the last date plus the typical interval. Amounts
are the latest payment, so upcoming bills are estimates.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from finance_core.models import Account, AccountType, Transaction, TxnKind

BILL_KINDS = frozenset(
    {TxnKind.SPENDING, TxnKind.LOAN_PAYMENT, TxnKind.RENT_BY_CHECK, TxnKind.CARD_PAYMENT}
)
MONTHLY = (25, 35)
YEARLY = (350, 380)
QUARTERLY = (80, 100)


def payee_key(txn: Transaction) -> str:
    text = (txn.merchant or txn.description).upper()
    if txn.kind is TxnKind.RENT_BY_CHECK or txn.category == "Rent":
        return "RENT"
    text = re.sub(r"[#*]?\d[\d\-/.:]*", " ", text)
    text = re.sub(r"\b(ACH|AUTOPAY|PAYMENT|DEBIT|POS|ONLINE|PMT|RECURRING)\b", " ", text)
    return re.sub(r"\s+", " ", text).strip() or "UNKNOWN"


@dataclass(frozen=True, slots=True)
class Bill:
    name: str
    next_due: date
    amount: Decimal  # latest payment (positive)
    cadence: str  # "monthly", "quarterly" or "yearly"
    account_id: str
    last_paid: date
    stopped: bool  # a regular bill that has missed its usual date by a wide margin
    key: str = ""  # the payee it was grouped by (payee_key, or CARD:{id} for a card payment)
    card_payment: bool = False  # paying a credit card (from the payment's kind, not its name)


def _display_name(txn: Transaction, accounts: Mapping[str, Account]) -> str:
    if txn.kind is TxnKind.CARD_PAYMENT:
        card = next(
            (
                a
                for a in accounts.values()
                if a.type is AccountType.CREDIT_CARD
                and a.institution
                and a.institution.upper() in txn.description.upper()
            ),
            None,
        )
        return card.name if card else "Card payment"
    if txn.kind is TxnKind.RENT_BY_CHECK or txn.category == "Rent":
        return "Rent"
    return (txn.merchant or txn.description.title()).strip()


def _card_for_payment(
    payment: Transaction,
    transactions: Sequence[Transaction],
    accounts: Mapping[str, Account],
) -> Account | None:
    """The card a payment from checking went to: the equal inflow on a card within 5 days."""
    for t in transactions:
        account = accounts.get(t.account_id)
        if (
            account is not None
            and account.is_liability
            and t.amount == -payment.amount
            and abs((t.posted - payment.posted).days) <= 5
        ):
            return account
    return None


def _advance(day: date, cadence: str, typical_days: int) -> date:
    """Monthly bills repeat on the same day of the month (clamped to its end)."""
    if cadence != "monthly":
        return day + timedelta(days=typical_days)
    import calendar

    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def find_bills(
    transactions: Sequence[Transaction],
    accounts: Mapping[str, Account],
    today: date,
    min_count: int = 3,
) -> list[Bill]:
    groups: dict[str, list[Transaction]] = defaultdict(list)
    names: dict[str, str] = {}
    for t in transactions:
        account = accounts.get(t.account_id)
        if t.pending or t.amount >= 0 or account is None or t.kind not in BILL_KINDS:
            continue
        if account.is_investment or (t.kind is TxnKind.CARD_PAYMENT and account.is_liability):
            continue  # a card payment is counted once, from the paying account
        key = payee_key(t)
        if t.kind is TxnKind.CARD_PAYMENT:
            card = _card_for_payment(t, transactions, accounts)
            key = f"CARD:{card.id}" if card else key
            names[key] = card.name if card else "Card payment"
        groups[key].append(t)

    bills = []
    for key, series in groups.items():
        series.sort(key=lambda t: t.posted)
        if len(series) < min_count:
            continue
        gaps = [(b.posted - a.posted).days for a, b in itertools.pairwise(series)]
        typical = median(gaps)
        if MONTHLY[0] <= typical <= MONTHLY[1]:
            cadence = "monthly"
        elif QUARTERLY[0] <= typical <= QUARTERLY[1]:
            cadence = "quarterly"
        elif YEARLY[0] <= typical <= YEARLY[1]:
            cadence = "yearly"
        else:
            continue
        regular = sum(1 for g in gaps if abs(g - typical) <= max(8, typical * 0.25))
        if regular < len(gaps) * 0.7:
            continue  # irregular timing: everyday spending, not a bill
        last = series[-1]
        recent = [-t.amount for t in series[-3:]]
        # Card payments follow the statement; other bills use the typical recent amount.
        amount = (
            -last.amount
            if last.kind is TxnKind.CARD_PAYMENT
            else Decimal(str(median(recent))).quantize(Decimal("0.01"))
        )
        stopped = (today - last.posted).days > typical * 2.2  # two missed cycles
        next_due = _advance(last.posted, cadence, round(typical))
        while next_due <= today and not stopped:  # late or paid another way: roll forward
            next_due = _advance(next_due, cadence, round(typical))
        name = names.get(key) or _display_name(last, accounts)
        bills.append(
            Bill(
                name,
                next_due,
                amount,
                cadence,
                last.account_id,
                last.posted,
                stopped,
                key,
                card_payment=last.kind is TxnKind.CARD_PAYMENT,
            )
        )
    return sorted(bills, key=lambda b: b.next_due)


def due_within(bills: Sequence[Bill], today: date, days: int = 30) -> list[Bill]:
    end = today + timedelta(days=days)
    return [b for b in bills if not b.stopped and today < b.next_due <= end]


def monthly_equivalent(bills: Sequence[Bill]) -> Decimal:
    """ "Repeats each month": yearly and quarterly charges spread across months; stopped
    ones left out."""
    per = {"monthly": Decimal(1), "quarterly": Decimal(3), "yearly": Decimal(12)}
    return sum(
        (b.amount / per[b.cadence] for b in bills if not b.stopped and b.cadence in per),
        Decimal(0),
    ).quantize(Decimal("0.01"))
