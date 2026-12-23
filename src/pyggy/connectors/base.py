"""The one interface every data source implements."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from finance_core.models import (
    Account,
    BalanceSnapshot,
    Holding,
    InvestmentTransaction,
    Security,
    Transaction,
)
from pyggy.storage.repos.accounts import Connection


@dataclass(frozen=True, slots=True)
class AccountRecord:
    account: Account
    external_id: str | None = None
    mask: str | None = None  # last digits shown by the institution
    # Plaid's type and subtype exactly as sent (None from other sources). Only the sync step
    # reads these: everything else uses the account's kind, the person's answer.
    plaid_type: str | None = None
    plaid_subtype: str | None = None
    # True when the source states the type itself (the sample household): nothing to ask.
    # False: a new account Pyggy asks about, its kind only a prefill until the person answers.
    stated: bool = False


@dataclass(frozen=True, slots=True)
class ConnectorResult:
    connection: Connection
    fetched_at: datetime
    accounts: tuple[AccountRecord, ...] = ()
    balances: tuple[BalanceSnapshot, ...] = ()
    transactions: tuple[Transaction, ...] = ()
    removed_transaction_ids: tuple[str, ...] = ()
    securities: tuple[Security, ...] = ()
    holdings: tuple[Holding, ...] = ()
    investment_transactions: tuple[InvestmentTransaction, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)
    history: str = ""  # Plaid's transactions_update_status: "" when the source doesn't say


class Connector(Protocol):
    """A data source. ``fetch`` may be slow and runs off the UI thread."""

    name: str  # short id stored as the data source, e.g. "plaid", "demo"

    def fetch(self, connection: Connection) -> ConnectorResult: ...
