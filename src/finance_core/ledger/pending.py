"""Pending transactions: count each purchase once.

A card purchase first appears as *pending*. When it posts, the bank creates a new posted
transaction that points back to it (Plaid: ``pending_transaction_id``). The amount may change,
e.g. with a restaurant tip. Only the posted version counts toward spending and balances.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from finance_core.models import Transaction


@dataclass(frozen=True, slots=True)
class PendingSplit:
    posted: tuple[Transaction, ...]
    pending: tuple[Transaction, ...]  # still pending and not yet replaced by a posted one
    superseded: tuple[Transaction, ...]  # pending ones that have since posted (dropped)


def split_pending(transactions: Iterable[Transaction]) -> PendingSplit:
    txns = list(transactions)
    replaced = {
        t.pending_transaction_id for t in txns if not t.pending and t.pending_transaction_id
    }
    posted = tuple(t for t in txns if not t.pending)
    pending = tuple(t for t in txns if t.pending and t.id not in replaced)
    superseded = tuple(t for t in txns if t.pending and t.id in replaced)
    return PendingSplit(posted, pending, superseded)
