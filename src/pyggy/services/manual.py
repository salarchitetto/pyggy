"""Manual accounts: home, car, RSUs, an unlinked 401(k)... valued by the user."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from finance_core.models import Account, AccountType, BalanceSnapshot, Owner, TaxTreatment
from pyggy.storage.db import Database, utcnow
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import snapshots

MANUAL_SOURCE = "manual"


def create_manual_account(
    db: Database,
    name: str,
    type: AccountType,
    value: Decimal,
    *,
    tax_treatment: TaxTreatment = TaxTreatment.NOT_APPLICABLE,
    owner: Owner = Owner.PERSON_1,
    include_in_net_worth: bool | None = None,
    as_of: datetime | None = None,
    account_id: str | None = None,
) -> Account:
    """Create the account and record its first value.

    RSUs default to *excluded* from net worth (decision 27). Everything else is included.
    """
    if not name.strip():
        raise ValueError("name is required")
    include = (
        (type is not AccountType.RSU) if include_in_net_worth is None else include_in_net_worth
    )
    account = Account(
        id=account_id or f"manual-{uuid.uuid4().hex[:12]}",
        name=name.strip(),
        type=type,
        tax_treatment=tax_treatment,
        owner=owner,
        institution="Manual",
        include_in_net_worth=include,
        is_manual=True,
    )
    with db.transaction():
        account_repo.upsert_account(db, account, keep_user_fields=False)
        _append(db, account.id, value, as_of)
    return account


def record_value(
    db: Database, account_id: str, value: Decimal, as_of: datetime | None = None
) -> None:
    """Append a new value. Earlier values stay in the history."""
    account = account_repo.get_account(db, account_id)
    if account is None or not account.is_manual:
        raise ValueError("only manual accounts can be valued by hand")
    _append(db, account_id, value, as_of)


def _append(db: Database, account_id: str, value: Decimal, as_of: datetime | None) -> None:
    if value < 0:
        raise ValueError("enter the value as a positive number (amount owed for debts)")
    snapshots.append_balances(
        db, [BalanceSnapshot(account_id, as_of or utcnow(), value, None, MANUAL_SOURCE)]
    )
