"""Property the household owns (canvas "Property, for people who own").

Counting it: value is an asset and the loan is a debt, so net worth changes by the
difference. The monthly cost is an outgoing, like rent. Rent received is income. "Enough"
leaves out the home they live in; a rental counts by the rent it leaves after costs.
After today, value is kept flat: future growth is never drawn as if it were known.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

ZERO = Decimal(0)
TWELVE = Decimal(12)

# General "often lasts" ranges for big repairs, in years (typical published guidance; an
# estimate, shown as such). Keys are what the user picks.
LIFESPANS: dict[str, tuple[int, int]] = {
    "Roof": (20, 25),
    "Water heater": (8, 12),
    "Heating": (15, 20),
    "Air conditioning": (10, 15),
    "Windows": (20, 30),
    "Siding": (20, 40),
    "Kitchen appliances": (10, 15),
    "Deck": (15, 25),
}


@dataclass(frozen=True)
class Loan:
    balance: Decimal
    rate: Decimal  # yearly, e.g. Decimal("0.0425")
    payment: Decimal  # principal and interest, a month
    lender: str = ""

    @property
    def monthly_rate(self) -> Decimal:
        return self.rate / TWELVE


@dataclass(frozen=True)
class Repair:
    item: str
    installed: int  # year
    low: int  # often lasts, years
    high: int

    def due_from(self) -> int:
        return self.installed + self.low


@dataclass(frozen=True)
class Property:
    id: str
    name: str  # address or a nickname
    kind: str  # "home", "rental" or "land"
    value: Decimal  # the figure used: the person's own, else the estimate
    loan: Loan | None = None
    tax_year: Decimal = ZERO
    insurance_year: Decimal = ZERO
    hoa_month: Decimal = ZERO
    rent_month: Decimal = ZERO  # rental income
    other_costs_month: Decimal = ZERO  # management, upkeep set aside, vacancy
    bought_year: int | None = None
    bought_price: Decimal | None = None
    repairs: tuple[Repair, ...] = field(default_factory=tuple)

    @property
    def owed(self) -> Decimal:
        return self.loan.balance if self.loan else ZERO

    @property
    def equity(self) -> Decimal:
        return self.value - self.owed


@dataclass(frozen=True)
class MonthSplit:
    interest: Decimal
    principal: Decimal


def this_month(loan: Loan) -> MonthSplit:
    interest = (loan.balance * loan.monthly_rate).quantize(Decimal("0.01"))
    principal = min(loan.balance, max(ZERO, loan.payment - interest))
    return MonthSplit(interest, principal)


def months_to_payoff(loan: Loan, extra: Decimal = ZERO) -> int | None:
    """Months until the balance is gone; None if the payment never covers the interest."""
    pay = loan.payment + extra
    r = float(loan.monthly_rate)
    bal = float(loan.balance)
    if bal <= 0:
        return 0
    if r == 0:
        return math.ceil(bal / float(pay)) if pay > 0 else None
    if float(pay) <= bal * r:
        return None
    return math.ceil(-math.log(1 - bal * r / float(pay)) / math.log(1 + r))


def interest_to_payoff(loan: Loan, extra: Decimal = ZERO) -> Decimal | None:
    n = months_to_payoff(loan, extra)
    if n is None:
        return None
    bal = loan.balance
    total = ZERO
    for _ in range(n):
        i = bal * loan.monthly_rate
        total += i
        bal = max(ZERO, bal + i - loan.payment - extra)
    return total.quantize(Decimal("1"))


def add_months(start: date, months: int) -> date:
    y, m = divmod(start.month - 1 + months, 12)
    return date(start.year + y, m + 1, 1)


@dataclass(frozen=True)
class TypicalMonth:
    lines: tuple[tuple[str, Decimal], ...]  # negative = money out, positive = money in
    net: Decimal  # for a rental: what it leaves after costs; otherwise minus the total cost


def typical_month(p: Property) -> TypicalMonth:
    lines: list[tuple[str, Decimal]] = []
    if p.kind == "rental" and p.rent_month:
        lines.append(("Rent received", p.rent_month))
    if p.loan:
        split = this_month(p.loan)
        lines.append(("Mortgage, interest", -split.interest))
        lines.append(("Mortgage, off the loan", -split.principal))
    if p.tax_year:
        lines.append(("Property tax", -(p.tax_year / TWELVE)))
    if p.insurance_year:
        lines.append(("Insurance", -(p.insurance_year / TWELVE)))
    if p.hoa_month:
        lines.append(("HOA", -p.hoa_month))
    if p.other_costs_month:
        lines.append(("Upkeep and other costs", -p.other_costs_month))
    q = [(n, v.quantize(Decimal("1"))) for n, v in lines]
    return TypicalMonth(tuple(q), sum((v for _n, v in q), ZERO))


def rental_net_month(p: Property) -> Decimal:
    """What a rental leaves a month after its costs (counting the whole loan payment)."""
    return typical_month(p).net if p.kind == "rental" else ZERO


def equity_path(
    p: Property,
    today: date,
    months_back: int,
    months_ahead: int,
    history: list[tuple[date, Decimal]] | None = None,
) -> list[tuple[date, Decimal, Decimal]]:
    """(month, value, owed) from ``months_back`` ago to ``months_ahead`` ahead. The past uses
    recorded values where there are any; the future keeps today's value flat and pays the
    loan down on schedule."""
    rows: list[tuple[date, Decimal, Decimal]] = []
    hist = sorted(history or [])
    start = add_months(today.replace(day=1), -months_back)
    loan = p.loan
    # Rebuild the past balance by running the schedule backwards (approximation).
    owed_then = p.owed
    if loan:
        for _ in range(months_back):
            r = loan.monthly_rate
            owed_then = (owed_then + loan.payment) / (1 + r) if r else owed_then + loan.payment
    for k in range(months_back + months_ahead + 1):
        d = add_months(start, k)
        if d <= today:
            recorded = [v for hd, v in hist if hd <= d]
            value = recorded[-1] if recorded else p.value
        else:
            value = p.value
        rows.append((d, value, max(ZERO, owed_then)))
        if loan:
            i = owed_then * loan.monthly_rate
            owed_then = max(ZERO, owed_then + i - loan.payment)
    return rows


def enough_spending_adjustment(
    properties: list[Property], spending_from_actuals: bool, reach_year: int | None, today: date
) -> tuple[Decimal, str]:
    """How much to take off the yearly spending that "enough" must cover (user's rules):
    net rent from rentals always; a mortgage paid off by the year "enough" is reached drops
    out (principal and interest only), but only when spending comes from actual spending,
    which includes the payment. Returns (yearly amount, plain note)."""
    off = ZERO
    notes = []
    rent = sum((rental_net_month(p) for p in properties), ZERO) * TWELVE
    if rent > 0:
        off += rent
        notes.append("rental income after costs")
    if spending_from_actuals and reach_year is not None:
        for p in properties:
            if p.kind != "home" or not p.loan:
                continue
            n = months_to_payoff(p.loan)
            if n is not None and add_months(today, n).year <= reach_year:
                off += p.loan.payment * TWELVE
                notes.append(f"the {p.name} mortgage, paid off by then")
    return off, ", ".join(notes)
