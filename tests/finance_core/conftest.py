"""Shared builders for finance_core tests (fictional data only)."""

from datetime import date
from decimal import Decimal
from itertools import count

import pytest

from finance_core.models import Account, AccountKind, AccountType, TaxTreatment, Transaction

_ids = count()


def txn(account: str, day: date, amount: str, desc: str = "", **kw) -> Transaction:
    return Transaction(
        id=kw.pop("id", f"t{next(_ids)}"),
        account_id=account,
        posted=day,
        amount=Decimal(amount),
        description=desc,
        **kw,
    )


@pytest.fixture
def accounts() -> dict[str, Account]:
    items = [
        Account("chk", "Checking", AccountType.CHECKING),
        Account("sav", "Savings", AccountType.SAVINGS),
        Account("card", "Card", AccountType.CREDIT_CARD),
        Account("brk", "Brokerage", AccountType.BROKERAGE, TaxTreatment.TAXABLE),
        Account(
            "401k",
            "401(k)",
            AccountType.RETIREMENT,
            TaxTreatment.TAX_DEFERRED,
            kind=AccountKind.WORKPLACE,
        ),
        Account("mort", "Mortgage", AccountType.MORTGAGE),
        Account("rsu", "RSUs", AccountType.RSU, include_in_net_worth=False, is_manual=True),
    ]
    return {a.id: a for a in items}
