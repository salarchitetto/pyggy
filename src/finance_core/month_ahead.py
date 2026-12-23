"""The rest of this month and the next 30 days, worked out from what's already happened.

- **Pace:** what you've spent, plus the bills still due this month, plus your everyday
  spending rate (spending that isn't rent or a repeating bill, per day so far) for the days
  left. Rent and bills are counted once, so a big rent payment early in the month doesn't
  inflate the daily rate.
- **Paychecks ahead:** from how often you're paid (the gaps between paychecks in checking),
  when there aren't yet enough paychecks for a regular series.
- **Card payments ahead:** a card paid from checking is expected a month after its last
  payment, for what's on the card now.
- **Recurring audit:** what each repeating charge cost this year, a plain type for it
  (Phone, Gym, Music) and two active charges of the same type, which may be one too many.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from finance_core.dates import pay_dates
from finance_core.models import Account, AccountType, Transaction, TxnKind
from finance_core.payguess import frequency, paydays
from finance_core.recurring import BILL_KINDS, Bill, _advance, _card_for_payment, payee_key

ZERO = Decimal(0)
CENT = Decimal("0.01")


# -- pace ------------------------------------------------------------------------------
@dataclass(frozen=True)
class PaceBreakdown:
    """How the month's projected total is worked out. Every line is shown to the person."""

    spent: Decimal  # this month so far, after money paid back to you
    rent_paid: Decimal
    bills_paid: Decimal  # repeating bills already paid this month, rent aside
    days_gone: int  # including today
    days_left: int
    bills_to_come: Decimal  # repeating bills still due before the month ends
    bills_to_come_count: int

    @property
    def everyday_spent(self) -> Decimal:
        return max(ZERO, self.spent - self.rent_paid - self.bills_paid)

    @property
    def per_day(self) -> Decimal:
        return (self.everyday_spent / max(1, self.days_gone)).quantize(CENT)

    @property
    def everyday_rest(self) -> Decimal:
        return (self.per_day * self.days_left).quantize(CENT)

    @property
    def projected(self) -> Decimal:
        return self.spent + self.bills_to_come + self.everyday_rest


def _is_rent(t: Transaction) -> bool:
    return t.kind is TxnKind.RENT_BY_CHECK or t.category == "Rent"


def pace_breakdown(
    today: date,
    spent: Decimal,
    posted: Sequence[Transaction],
    accounts: Mapping[str, Account],
    bills: Sequence[Bill],
) -> PaceBreakdown:
    days = calendar.monthrange(today.year, today.month)[1]
    month_end = date(today.year, today.month, days)
    spending_keys = {
        payee_key(t) for t in posted if t.kind in (TxnKind.SPENDING, TxnKind.RENT_BY_CHECK)
    }
    bill_keys = {b.key for b in bills if b.key in spending_keys and b.key != "RENT"}
    rent = paid = ZERO
    for t in posted:
        account = accounts.get(t.account_id)
        if t.pending or account is None or account.is_investment or t.amount >= 0:
            continue
        if t.posted.year != today.year or t.posted.month != today.month or t.posted > today:
            continue
        if t.kind not in (TxnKind.SPENDING, TxnKind.RENT_BY_CHECK):
            continue
        if _is_rent(t):
            rent += -t.amount
        elif payee_key(t) in bill_keys:
            paid += -t.amount
    to_come = [
        b
        for b in bills
        if not b.stopped and b.key in spending_keys and today < b.next_due <= month_end
    ]
    return PaceBreakdown(
        spent,
        rent,
        paid,
        today.day,
        days - today.day,
        sum((b.amount for b in to_come), ZERO),
        len(to_come),
    )


# -- the next 30 days ------------------------------------------------------------------
def paycheck_flows(
    posted: Sequence[Transaction],
    accounts: Mapping[str, Account],
    today: date,
    horizon: date,
) -> list[tuple[date, str, Decimal]]:
    """Paychecks ahead from how often you're paid. Needs two paychecks seen."""
    deposits = [
        t
        for t in posted
        if t.kind is TxnKind.INCOME
        and t.amount > 0
        and not t.pending
        and (a := accounts.get(t.account_id)) is not None
        and a.is_cash
    ]
    days = paydays([(t.posted, t.amount) for t in deposits])
    freq = frequency(days)
    if freq is None:
        return []
    seen = set(days)
    pay = sorted((t for t in deposits if t.posted in seen), key=lambda t: t.posted)[-4:]
    amount = (sum((t.amount for t in pay), ZERO) / len(pay)).quantize(CENT)
    last = max(days)
    return [
        (d, "Paycheck (est. date)", amount)
        for d in pay_dates(freq, last, today + timedelta(days=1), horizon)
        if d > last
    ]


def _paid_card(
    payment: Transaction, posted: Sequence[Transaction], accounts: Mapping[str, Account]
) -> Account | None:
    card = _card_for_payment(payment, posted, accounts)
    if card is not None:
        return card
    text = payment.description.upper()
    return next(
        (
            a
            for a in accounts.values()
            if a.type is AccountType.CREDIT_CARD and a.institution and a.institution.upper() in text
        ),
        None,
    )


def card_payment_bills(
    posted: Sequence[Transaction],
    accounts: Mapping[str, Account],
    owed: Mapping[str, Decimal],  # card account id -> balance on the card now
    bills: Sequence[Bill],
    today: date,
) -> list[Bill]:
    """The card payments to expect from checking, each for what's on the card now.

    A card already paid regularly keeps its usual date; a card paid only once or twice so far
    is expected a month after its last payment. The amount is an estimate: the statement may
    differ from today's balance."""
    out: list[Bill] = []
    covered: set[str] = set()
    for b in bills:
        if not b.key.startswith("CARD:") or b.stopped:
            continue
        card_id = b.key[5:]
        covered.add(card_id)
        card = accounts.get(card_id)
        amount = owed.get(card_id, ZERO)
        name = f"{card.name if card else 'Card'} payment (balance now, est.)"
        amount = amount if amount > 0 else b.amount
        out.append(
            Bill(name, b.next_due, amount, "monthly", b.account_id, b.last_paid, False, b.key)
        )
    latest: dict[str, Transaction] = {}
    for t in posted:
        account = accounts.get(t.account_id)
        if t.pending or t.kind is not TxnKind.CARD_PAYMENT or t.amount >= 0:
            continue
        if account is None or not account.is_cash or (today - t.posted).days > 45:
            continue
        card = _paid_card(t, posted, accounts)
        if card is None or card.id in covered:
            continue
        if card.id not in latest or t.posted > latest[card.id].posted:
            latest[card.id] = t
    for card_id, t in latest.items():
        amount = owed.get(card_id, ZERO)
        if amount <= 0:
            continue
        due = _advance(t.posted, "monthly", 30)
        while due <= today:
            due = _advance(due, "monthly", 30)
        name = f"{accounts[card_id].name} payment (balance now, est.)"
        key = f"CARD:{card_id}"
        out.append(Bill(name, due, amount, "monthly", t.account_id, t.posted, False, key))
    return out


def balance_by_day(
    start: Decimal, events: Sequence[tuple[date, Decimal]], today: date, days: int = 30
) -> list[Decimal]:
    """Checking at the end of each day from today, after the expected events."""
    by_day: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for d, amount in events:
        by_day[d] += amount
    out, balance = [], start
    for i in range(days + 1):
        balance += by_day.get(today + timedelta(days=i), ZERO)
        out.append(balance)
    return out


# -- recurring audit -------------------------------------------------------------------
KIND_LABELS = {
    "RENT_AND_UTILITIES_TELEPHONE": "Phone",
    "RENT_AND_UTILITIES_INTERNET_AND_CABLE": "Internet",
    "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY": "Electric and gas",
    "RENT_AND_UTILITIES_WATER": "Water",
    "RENT_AND_UTILITIES_RENT": "Rent",
    "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS": "Gym",
    "ENTERTAINMENT_MUSIC_AND_AUDIO": "Music",
    "ENTERTAINMENT_TV_AND_MOVIES": "Streaming",
    "ENTERTAINMENT_VIDEO_GAMES": "Games",
    "GENERAL_SERVICES_INSURANCE": "Insurance",
    "LOAN_PAYMENTS_CAR_PAYMENT": "Car loan",
    "LOAN_PAYMENTS_STUDENT_LOAN_PAYMENT": "Student loan",
    "BANK_FEES_OTHER_BANK_FEES": "Fee",
    "GENERAL_SERVICES_AUTOMOTIVE": "Car",
    "GENERAL_SERVICES_OTHER_GENERAL_SERVICES": "Services",
}
# Types where two active charges at once are worth a second look.
ONE_IS_USUAL = frozenset(
    {"Phone", "Internet", "Electric and gas", "Water", "Gym", "Music", "Streaming", "Insurance"}
)


def charge_kind(t: Transaction) -> str:
    code = t.provider_category or ""
    return KIND_LABELS.get(code) or t.category or ""


@dataclass(frozen=True)
class YearTotal:
    total: Decimal
    count: int
    kind: str  # Phone, Gym, ... or the category


def year_totals(
    posted: Sequence[Transaction], accounts: Mapping[str, Account], year: int
) -> dict[str, YearTotal]:
    """For each payee (as find_bills groups them): what it cost this year, how many times."""
    totals: dict[str, list[Transaction]] = defaultdict(list)
    for t in posted:
        account = accounts.get(t.account_id)
        if t.pending or t.amount >= 0 or account is None or t.kind not in BILL_KINDS:
            continue
        if account.is_investment or t.kind is TxnKind.CARD_PAYMENT:
            continue
        if t.posted.year == year:
            totals[payee_key(t)].append(t)
    out = {}
    for key, txns in totals.items():
        latest = max(txns, key=lambda t: t.posted)
        out[key] = YearTotal(sum((-t.amount for t in txns), ZERO), len(txns), charge_kind(latest))
    return out


def per_month(bill: Bill) -> Decimal | None:
    if bill.stopped:
        return None
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}.get(bill.cadence)
    return (bill.amount / months).quantize(CENT) if months else None


def look_alikes(rows: Sequence[tuple[str, str, Decimal | None]]) -> list[tuple[str, list[str]]]:
    """Types with two or more active charges where one is usual: (type, names).
    ``rows`` are (name, type, per month or None when stopped)."""
    by_kind: dict[str, list[str]] = defaultdict(list)
    for name, kind, monthly in rows:
        if monthly is not None and kind in ONE_IS_USUAL:
            by_kind[kind].append(name)
    return [(k, names) for k, names in by_kind.items() if len(names) >= 2]
