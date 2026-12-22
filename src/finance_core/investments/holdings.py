"""Investment-account reconciliation: count the shares or the cash, never both.

After a buy, the new shares can appear in holdings before the cash leaves the account. The
trade has not settled. Adding holdings to the reported cash would then count the same money
twice. The account's reported balance is the single figure used for net worth. Holdings
explain where that money sits, and any gap is shown as "unsettled / unexplained".
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from finance_core.models import BalanceSnapshot, Holding, Security

ZERO = Decimal(0)
TOLERANCE = Decimal("1.00")


@dataclass(frozen=True, slots=True)
class AccountReconciliation:
    account_id: str
    balance: Decimal  # the figure net worth uses
    invested_value: Decimal  # non-cash holdings at their prices
    reported_cash: Decimal  # cash-equivalent holdings the institution listed
    implied_cash: Decimal  # balance - invested value
    difference: Decimal  # implied - reported: unsettled trades or stale prices

    @property
    def is_reconciled(self) -> bool:
        return abs(self.difference) <= TOLERANCE


def reconcile_account(
    balance: BalanceSnapshot,
    holdings: Iterable[Holding],
    securities: Mapping[str, Security],
) -> AccountReconciliation:
    invested = ZERO
    reported_cash = ZERO
    for h in holdings:
        if h.account_id != balance.account_id:
            continue
        sec = securities.get(h.security_id)
        if sec is not None and sec.is_cash_equivalent:
            reported_cash += h.value
        else:
            invested += h.value
    implied = balance.current - invested
    return AccountReconciliation(
        account_id=balance.account_id,
        balance=balance.current,
        invested_value=invested,
        reported_cash=reported_cash,
        implied_cash=implied,
        difference=implied - reported_cash,
    )
