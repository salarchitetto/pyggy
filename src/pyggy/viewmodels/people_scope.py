"""Together, or one person's view (canvas "Two people: Together, Wren, Idris").

Together: everything, with joint accounts counted once.
One person: their own accounts plus their share of joint ones (half unless set in Settings).
The two people's totals always add up to Together, because each joint figure is split by
shares that add up to 1. Every tab is built from these same scoped inputs, so no tab does its
own version of the split.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any

from finance_core.models import (
    Account,
    BalanceSnapshot,
    Holding,
    InvestmentTransaction,
    Owner,
    Transaction,
)

ONE = Decimal(1)


@dataclass(frozen=True)
class Scope:
    person: int | None  # None: Together
    share: Decimal  # this person's share of joint accounts (1 when Together)
    left_out: Mapping[str, str]  # account -> "waiting" / "joint": the uncounted copies
    moved: Mapping[str, int] = field(default_factory=dict)  # joint purchase -> 1 or 2

    @property
    def together(self) -> bool:
        return self.person is None

    def factor(self, account: Account) -> Decimal:
        """How much of an account this view counts: 1, the joint share, or 0."""
        if account.id in self.left_out:
            return Decimal(0)
        if self.person is None:
            return ONE
        mine = Owner.PERSON_1 if self.person == 1 else Owner.PERSON_2
        if account.owner is mine:
            return ONE
        if account.owner is Owner.JOINT:
            return self.share
        return Decimal(0)

    def txn_factor(self, txn: Transaction, account_factor: Decimal) -> Decimal:
        """A joint purchase moved to one person counts wholly for them and not at all for
        the other; anything else follows its account."""
        whose = self.moved.get(txn.id)
        if self.person is None or whose is None or account_factor in (0, ONE):
            return account_factor
        return ONE if whose == self.person else Decimal(0)

    @property
    def property_share(self) -> Decimal:
        """Homes are treated as shared: each person sees their share."""
        return ONE if self.person is None else self.share


def apply(
    scope: Scope,
    accounts: Sequence[Account],
    balances: Sequence[BalanceSnapshot],
    transactions: Sequence[Transaction],
) -> tuple[list[Account], list[BalanceSnapshot], list[Transaction], dict[str, Decimal]]:
    factors = {a.id: scope.factor(a) for a in accounts}
    kept = [a for a in accounts if factors[a.id] > 0]
    ids = {a.id: factors[a.id] for a in kept}

    def bal(b: BalanceSnapshot) -> BalanceSnapshot:
        f = ids[b.account_id]
        if f == ONE:
            return b
        return replace(
            b,
            current=b.current * f,
            available=b.available * f if b.available is not None else None,
        )

    return (
        kept,
        [bal(b) for b in balances if b.account_id in ids],
        scale_txns(scope, transactions, ids),
        ids,
    )


def scale_txns(
    scope: Scope, transactions: Sequence[Transaction], factors: Mapping[str, Decimal]
) -> list[Transaction]:
    """This view's part of each transaction; ones it doesn't count are left out."""
    out = []
    for t in transactions:
        if t.account_id not in factors:
            continue
        f = scope.txn_factor(t, factors[t.account_id])
        if f == ONE:
            out.append(t)
        elif f > 0:
            out.append(replace(t, amount=(t.amount * f).quantize(Decimal("0.01"))))
    return out


def holdings(items: Sequence[Holding], factors: Mapping[str, Decimal]) -> list[Holding]:
    out = []
    for h in items:
        f = factors.get(h.account_id)
        if not f:
            continue
        out.append(
            h
            if f == ONE
            else replace(
                h,
                quantity=h.quantity * f,
                cost_basis=h.cost_basis * f if h.cost_basis is not None else None,
            )
        )
    return out


def investment_txns(
    items: Sequence[InvestmentTransaction], factors: Mapping[str, Decimal]
) -> list[InvestmentTransaction]:
    out = []
    for t in items:
        f = factors.get(t.account_id)
        if not f:
            continue
        out.append(t if f == ONE else replace(t, amount=t.amount * f, quantity=t.quantity * f))
    return out


def classification(
    full: Any, posted: Sequence[Transaction], factors: Mapping[str, Decimal], scope: Scope
) -> Any:
    """The Together classification, cut down to this view: posted (already split), pending
    and review items for the accounts this view counts."""
    from finance_core.ledger.classify import Classification

    pending = tuple(scale_txns(scope, full.pending, factors))
    mine = {t.id for t in posted} | {t.id for t in pending}
    review = tuple(r for r in full.review if r.transaction_id in mine)
    return Classification(tuple(posted), pending, review)
