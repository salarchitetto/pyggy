"""Match the two sides of a move between the user's own accounts.

Paying a credit card shows up twice: a debit in checking and a credit on the card. Moving
money to a brokerage also shows up twice. Neither is spending. The purchases on the card
already are. This module pairs those sides so each is counted once, or not at all.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from finance_core.models import Account, AccountType, Transaction, TxnKind

DEFAULT_WINDOW_DAYS = 5


@dataclass(frozen=True, slots=True)
class TransferPair:
    outflow: Transaction
    inflow: Transaction
    outflow_kind: TxnKind
    inflow_kind: TxnKind


def kinds_for_pair(source: Account, destination: Account) -> tuple[TxnKind, TxnKind]:
    """(kind for the outflow side, kind for the inflow side)."""
    if source.type is AccountType.CREDIT_CARD or destination.type is AccountType.CREDIT_CARD:
        return TxnKind.CARD_PAYMENT, TxnKind.CARD_PAYMENT
    if destination.type in (AccountType.LOAN, AccountType.MORTGAGE):
        # Cash side is a loan payment (counted as spending by default). The loan side only
        # reduces the amount owed, so it is internal.
        return TxnKind.LOAN_PAYMENT, TxnKind.INTERNAL_TRANSFER
    if destination.is_investment and not source.is_investment:
        return TxnKind.INVESTMENT_CONTRIBUTION, TxnKind.INVESTMENT_CONTRIBUTION
    if source.is_investment and not destination.is_investment:
        return TxnKind.INVESTMENT_WITHDRAWAL, TxnKind.INVESTMENT_WITHDRAWAL
    return TxnKind.INTERNAL_TRANSFER, TxnKind.INTERNAL_TRANSFER


def match_transfers(
    transactions: Iterable[Transaction],
    accounts: Mapping[str, Account],
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> list[TransferPair]:
    """Pair outflows with equal-and-opposite inflows on another own account.

    Each transaction joins at most one pair. For each outflow, oldest first, the inflow with
    the closest date wins. Ties go to the lowest id, so the result is deterministic.
    """
    candidates = [t for t in transactions if t.account_id in accounts and t.amount != 0]
    inflows_by_amount: dict[Decimal, list[Transaction]] = defaultdict(list)
    for t in candidates:
        if t.amount > 0:
            inflows_by_amount[t.amount].append(t)

    used: set[str] = set()
    pairs: list[TransferPair] = []
    outflows = sorted((t for t in candidates if t.amount < 0), key=lambda t: (t.posted, t.id))
    for out in outflows:
        best: Transaction | None = None
        best_key: tuple[int, str] | None = None
        for inc in inflows_by_amount.get(-out.amount, ()):
            if inc.id in used or inc.account_id == out.account_id:
                continue
            gap = abs((inc.posted - out.posted).days)
            if gap > window_days:
                continue
            key = (gap, inc.id)
            if best_key is None or key < best_key:
                best, best_key = inc, key
        if best is None:
            continue
        used.add(best.id)
        out_kind, in_kind = kinds_for_pair(accounts[out.account_id], accounts[best.account_id])
        pairs.append(TransferPair(out, best, out_kind, in_kind))
    return pairs
