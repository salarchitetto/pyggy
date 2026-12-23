"""Money invested by month (canvas note "Invested by month").

Counts: buys with new money, the person's 401(k), and the employer match (kept separate).
Doesn't count: cash waiting in a brokerage, moving between funds (a buy paid for by a sale),
RSU vests, and reinvested dividends (shown separately, as growth).

How a brokerage buy is paid for, in this order: money from a sale in the same account, then
a dividend, then new money. Without deposit records, any buy left over is new money.
401(k): from the paycheck settings when they're set; otherwise from the account's own
contribution and match records, so nothing is counted twice.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from finance_core.dates import Month
from finance_core.models import Account, AccountType, InvestmentTransaction, TaxTreatment

ZERO = Decimal(0)
MATCH_SUBTYPES = frozenset({"match", "employer contribution"})
CONTRIBUTION_SUBTYPES = frozenset({"contribution", "deposit"})
REINVEST_SUBTYPES = frozenset({"dividend reinvestment", "reinvestment"})


@dataclass(frozen=True)
class AccountMonth:
    from_you: Decimal = ZERO
    match: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return self.from_you + self.match


@dataclass(frozen=True)
class InvestedMonth:
    month: Month
    from_pay: Decimal  # new money: brokerage buys + their own 401(k)
    k401: Decimal  # the part of from_pay that came through payroll
    match: Decimal
    reinvested: Decimal  # dividends put back in: growth, not new money
    by_account: Mapping[str, AccountMonth] = field(default_factory=dict)

    @property
    def total(self) -> Decimal:
        """Invested this month, counting the employer's match."""
        return self.from_pay + self.match

    @property
    def outside_payroll(self) -> Decimal:
        """What Finances counts: the 401(k) comes out before take-home pay."""
        return self.from_pay - self.k401


@dataclass(frozen=True)
class InvestedSummary:
    months: tuple[InvestedMonth, ...]
    waiting: Decimal  # cash moved into brokerages that hasn't bought anything yet

    def year_total(self, year: int) -> Decimal:
        return sum((m.total for m in self.months if m.month.year == year), ZERO)

    def for_month(self, month: Month) -> InvestedMonth | None:
        return next((m for m in self.months if m.month == month), None)


def invested_by_month(
    *,
    months: Sequence[Month],
    accounts: Mapping[str, Account],
    investment_txns: Iterable[InvestmentTransaction],
    payroll_employee: Mapping[Month, Decimal],  # 401(k) from pay (no HSA)
    payroll_match: Mapping[Month, Decimal],
    payroll_account: str | None = None,  # the 401(k) account, when known
    moved_in_from_cash: Decimal = ZERO,  # all cash-side transfers into investments
) -> InvestedSummary:
    wanted = set(months)
    use_payroll = any(payroll_employee.values()) or any(payroll_match.values())
    you: dict[Month, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    match: dict[Month, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    k401: dict[Month, Decimal] = defaultdict(lambda: ZERO)
    reinvested: dict[Month, Decimal] = defaultdict(lambda: ZERO)
    brokerage_new = ZERO

    by_acct: dict[str, list[InvestmentTransaction]] = defaultdict(list)
    for t in investment_txns:
        if t.account_id in accounts:
            by_acct[t.account_id].append(t)
    for acct_id, txns in by_acct.items():
        account = accounts[acct_id]
        # a workplace plan: retirement account, not an IRA (IRAs aren't funded by payroll)
        payroll_kind = (
            account.type is AccountType.RETIREMENT
            and "ira" not in account.name.lower()
            and account.tax_treatment in (TaxTreatment.TAX_DEFERRED, TaxTreatment.ROTH)
        )
        sales = dividends = ZERO
        has_deposits = any(t.subtype in CONTRIBUTION_SUBTYPES for t in txns)
        deposits = ZERO
        for t in sorted(txns, key=lambda t: (t.date, t.id)):
            m = Month.of(t.date)
            kind, sub = t.type.lower(), t.subtype.lower()
            if sub in MATCH_SUBTYPES:
                if not use_payroll:
                    match[m][acct_id] += abs(t.amount)
                continue
            if sub in CONTRIBUTION_SUBTYPES:
                if payroll_kind and use_payroll:
                    continue  # counted from the paycheck settings
                if payroll_kind:
                    you[m][acct_id] += abs(t.amount)
                    k401[m] += abs(t.amount)
                else:
                    deposits += abs(t.amount)
                continue
            if kind == "sell":
                sales += abs(t.amount)
            elif kind == "dividend" or sub == "dividend":
                dividends += abs(t.amount)
            elif kind == "buy":
                cost = abs(t.amount)
                if sub in REINVEST_SUBTYPES:
                    reinvested[m] += cost
                    dividends = max(ZERO, dividends - cost)
                    continue
                from_sales = min(cost, sales)
                sales -= from_sales
                cost -= from_sales  # moving between funds: nothing new
                from_divs = min(cost, dividends)
                dividends -= from_divs
                reinvested[m] += from_divs
                cost -= from_divs
                if payroll_kind:
                    continue  # 401(k) buys are the payroll money already counted
                if has_deposits:
                    new = min(cost, deposits)
                    deposits -= new
                else:
                    new = cost
                you[m][acct_id] += new
                brokerage_new += new

    if use_payroll:
        target = payroll_account or "401(k)"
        for m in wanted:
            if payroll_employee.get(m):
                you[m][target] += payroll_employee[m]
                k401[m] += payroll_employee[m]
            if payroll_match.get(m):
                match[m][target] += payroll_match[m]

    out = []
    for m in sorted(wanted):
        accts = set(you[m]) | set(match[m])
        out.append(
            InvestedMonth(
                m,
                sum(you[m].values(), ZERO),
                k401[m],
                sum(match[m].values(), ZERO),
                reinvested[m],
                {a: AccountMonth(you[m].get(a, ZERO), match[m].get(a, ZERO)) for a in accts},
            )
        )
    waiting = max(ZERO, moved_in_from_cash - brokerage_new)
    return InvestedSummary(tuple(out), waiting)


@dataclass(frozen=True)
class IraTransfer:
    day: date
    amount: Decimal
    for_year: int  # the tax year it counts toward


def ira_from_bank(
    transfers: Iterable[tuple[date, Decimal]],
    ira_limits: Mapping[int, Iterable[Decimal]],
) -> list[IraTransfer]:
    """Bank-to-brokerage transfers that are IRA contributions.

    A bank doesn't say which account at a brokerage a transfer went into. Filling an IRA in one
    go is common, though, so a single transfer for exactly a year's IRA limit (with or without
    the catch-up) is taken as an IRA contribution for that year. Up to April 15, a transfer for
    last year's limit counts toward last year, which is when the IRS allows it.
    ``ira_limits``: the possible limits by year."""
    out = []
    for day, raw in transfers:
        amount = abs(raw)
        this = {Decimal(v) for v in ira_limits.get(day.year, ())}
        last = {Decimal(v) for v in ira_limits.get(day.year - 1, ())}
        if amount in this:
            out.append(IraTransfer(day, amount, day.year))
        elif amount in last and (day.month, day.day) <= (4, 15):
            out.append(IraTransfer(day, amount, day.year - 1))
    return out
