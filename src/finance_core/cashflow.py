"""Monthly cash flow, savings rate and cash runway.

Savings rate (decision 13 in DECISIONS.md)::

    (take-home - real spending + payroll contributions) / (take-home + payroll contributions)

"Payroll contributions" means everything taken from pay before it reaches checking: pre-tax
and Roth 401(k), payroll HSA, and the employer match. These come from the user's paycheck
settings, so they are estimates.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from finance_core.dates import Month, month_range
from finance_core.ledger.real_spending import MonthlySpending, SpendingOptions, monthly_spending
from finance_core.models import Account, BalanceSnapshot, Provenance, Transaction, TxnKind
from finance_core.networth import latest_snapshots
from finance_core.payroll import PaycheckContribution, PayrollConfig, by_month, contributions

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class MonthlyCashFlow:
    month: Month
    take_home: Decimal
    other_income: Decimal  # interest and dividends paid into cash accounts
    spending: MonthlySpending
    invested_from_checking: Decimal  # net: contributions minus withdrawals
    payroll_employee: Decimal  # pre-tax + Roth + HSA from paychecks
    payroll_match: Decimal
    payroll_hsa: Decimal = ZERO  # the HSA part of payroll_employee

    @property
    def k401(self) -> Decimal:
        """401(k) money from pay: employee pre-tax + Roth + employer match (no HSA)."""
        return self.payroll_employee - self.payroll_hsa + self.payroll_match

    @property
    def real_spending(self) -> Decimal:
        return self.spending.real

    @property
    def payroll_total(self) -> Decimal:
        return self.payroll_employee + self.payroll_match

    @property
    def saved(self) -> Decimal:
        return self.take_home - self.real_spending + self.payroll_total

    @property
    def savings_rate(self) -> Decimal | None:
        base = self.take_home + self.payroll_total
        return None if base <= 0 else self.saved / base


def monthly_cash_flow(
    transactions: Sequence[Transaction],
    accounts: Mapping[str, Account],
    start: Month,
    end: Month,
    payroll: Iterable[PayrollConfig] = (),
    options: SpendingOptions | None = None,
    payback_matches: Mapping[str, str] | None = None,
) -> list[MonthlyCashFlow]:
    """Cash flow for every month from ``start`` to ``end``. Transactions must be classified."""
    spending = monthly_spending(transactions, accounts, options, payback_matches)
    take_home: dict[Month, Decimal] = defaultdict(lambda: ZERO)
    other: dict[Month, Decimal] = defaultdict(lambda: ZERO)
    invested: dict[Month, Decimal] = defaultdict(lambda: ZERO)

    for txn in transactions:
        account = accounts.get(txn.account_id)
        if txn.pending or account is None or not account.is_cash:
            continue
        month = Month.of(txn.posted)
        if txn.kind is TxnKind.INCOME:
            take_home[month] += txn.amount
        elif txn.kind in (TxnKind.INTEREST, TxnKind.DIVIDEND):
            other[month] += txn.amount
        elif txn.kind in (TxnKind.INVESTMENT_CONTRIBUTION, TxnKind.INVESTMENT_WITHDRAWAL):
            invested[month] -= txn.amount

    paychecks: list[PaycheckContribution] = []
    for config in payroll:
        paychecks += contributions(config, start.first_day, end.last_day)
    pay_by_month = by_month(paychecks)

    result = []
    for month in month_range(start, end):
        checks = pay_by_month.get(month, [])
        result.append(
            MonthlyCashFlow(
                month=month,
                take_home=take_home[month],
                other_income=other[month],
                spending=spending.get(month, MonthlySpending(month)),
                invested_from_checking=invested[month],
                payroll_employee=sum(
                    (c.employee_pretax + c.employee_roth + c.hsa for c in checks), ZERO
                ),
                payroll_match=sum((c.employer_match for c in checks), ZERO),
                payroll_hsa=sum((c.hsa for c in checks), ZERO),
            )
        )
    return result


@dataclass(frozen=True, slots=True)
class CashRunway:
    liquid_cash: Decimal
    monthly_spending: Decimal
    months: Decimal | None  # None when there is no spending history
    provenance: Provenance


def cash_runway(
    accounts: Iterable[Account],
    snapshots: Iterable[BalanceSnapshot],
    flows: Sequence[MonthlyCashFlow],
    at: datetime,
    lookback_months: int = 6,
    usual: Decimal | None = None,
) -> CashRunway:
    """Months the cash accounts would cover at the average real spending of recent months.

    Only complete months before ``at`` are averaged. ``usual``: spending in a usual month
    (``Profile.usual_spending``), when known: then the runway uses the same figure as every
    other tab instead of its own average.
    """
    latest = latest_snapshots(snapshots, at)
    cash_accounts = [a for a in accounts if a.is_cash and not a.archived]
    cash = sum((latest[a.id].current for a in cash_accounts if a.id in latest), ZERO)
    current = Month.of(at.date())
    recent = [f for f in flows if f.month < current][-lookback_months:]
    avg = sum((f.real_spending for f in recent), ZERO) / len(recent) if recent else ZERO
    basis = f"Average real spending over the last {len(recent)} complete months."
    if usual is not None:
        avg, basis = usual, "Spending in a usual month, as on Your profile."
    as_of = min((latest[a.id].as_of for a in cash_accounts if a.id in latest), default=at)
    return CashRunway(
        liquid_cash=cash,
        monthly_spending=avg,
        months=(cash / avg) if avg > 0 else None,
        provenance=Provenance(
            as_of=as_of,
            is_estimate=True,
            assumptions=(basis, "Counts checking and savings only, not investments."),
        ),
    )
