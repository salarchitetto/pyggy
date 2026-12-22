"""User rules: "remember my answer" from the review queue."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from finance_core.models import Transaction, TxnKind


class Direction(StrEnum):
    ANY = "any"
    IN = "in"
    OUT = "out"


@dataclass(frozen=True, slots=True)
class Rule:
    """Every condition that is set must match. Text matching ignores case.

    Amount bounds apply to the absolute amount, both ends inclusive.
    """

    id: str
    kind: TxnKind | None = None
    category: str | None = None
    merchant_contains: str | None = None
    description_contains: str | None = None
    account_id: str | None = None
    direction: Direction = Direction.ANY
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    priority: int = 0  # higher runs first

    def __post_init__(self) -> None:
        if self.kind is None and self.category is None:
            raise ValueError("a rule must set a kind, a category, or both")
        if not (self.merchant_contains or self.description_contains or self.account_id):
            raise ValueError("a rule needs a merchant, description or account condition")

    def matches(self, txn: Transaction) -> bool:
        if self.account_id and txn.account_id != self.account_id:
            return False
        if self.direction is Direction.IN and txn.amount <= 0:
            return False
        if self.direction is Direction.OUT and txn.amount >= 0:
            return False
        size = abs(txn.amount)
        if self.min_amount is not None and size < self.min_amount:
            return False
        if self.max_amount is not None and size > self.max_amount:
            return False
        if (
            self.merchant_contains
            and self.merchant_contains.casefold() not in txn.merchant.casefold()
        ):
            return False
        return not (
            self.description_contains
            and self.description_contains.casefold() not in txn.description.casefold()
        )


def first_match(rules: Iterable[Rule], txn: Transaction) -> Rule | None:
    """The highest-priority matching rule. Ties go to the earlier rule."""
    ordered = sorted(enumerate(rules), key=lambda pair: (-pair[1].priority, pair[0]))
    for _, rule in ordered:
        if rule.matches(txn):
            return rule
    return None
