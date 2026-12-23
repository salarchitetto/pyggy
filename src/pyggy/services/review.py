"""Answers from the review queue and transaction edits: tags, categories, remembered rules."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from finance_core.ledger.rules import Direction, Rule
from finance_core.models import Transaction, TxnKind
from pyggy.storage.db import Database
from pyggy.storage.repos import ledger


@dataclass(frozen=True, slots=True)
class Answer:
    transaction_id: str
    kind: TxnKind | None
    category: str | None = None
    remember: bool = False
    match_text: str | None = None  # "description contains ..." for the rule


def suggested_match_text(txn: Transaction) -> str:
    """A rule pattern for similar transactions: the description without numbers or ids."""
    text = re.sub(r"[#*]?\d[\d\-/.:]*", " ", txn.description)
    text = re.sub(r"\s+", " ", text).strip()
    return text or txn.description.strip()


def apply_answer(
    db: Database, answer: Answer, txn: Transaction, also: Sequence[str] = ()
) -> Rule | None:
    """Save the user's tag (always wins) and, if asked, a rule for similar transactions.
    ``also``: other transactions waiting on the same question, tagged the same way."""
    if answer.kind is None and not answer.category:
        raise ValueError("choose a type or a category")
    rule = None
    with db.transaction():
        for tid in (answer.transaction_id, *(also if answer.remember else ())):
            ledger.set_override(db, ledger.Override(tid, answer.kind, answer.category or None))
        if answer.remember:
            pattern = (answer.match_text or "").strip() or suggested_match_text(txn)
            if len(pattern) < 3:
                raise ValueError("the rule's match text is too short")
            rule = Rule(
                id=f"rule-{uuid.uuid4().hex[:12]}",
                kind=answer.kind,
                category=answer.category or None,
                description_contains=pattern,
                direction=Direction.IN if txn.amount > 0 else Direction.OUT,
            )
            ledger.save_rule(db, rule)
    return rule


def undo_answer(db: Database, transaction_id: str) -> None:
    ledger.clear_override(db, transaction_id)


def same_sender_and_amount(txn: Transaction, others: list[Transaction]) -> list[Transaction]:
    """Earlier money in from the same sender for the same amount (Real spending remembers
    each answer by sender and amount, and asks before applying it to these)."""
    key = suggested_match_text(txn).lower()
    return [
        t
        for t in others
        if t.id != txn.id
        and t.amount == txn.amount
        and t.posted < txn.posted
        and suggested_match_text(t).lower() == key
    ]


def answer_money_in(
    db: Database,
    txn: Transaction,
    kind: TxnKind,
    category: str | None = None,
    also: list[Transaction] | None = None,
) -> None:
    """Save the person's choice, remember it for the next ones from this sender and amount,
    and (when they said yes) apply it to the earlier ones too."""
    pattern = suggested_match_text(txn)
    with db.transaction():
        for t in [txn, *(also or [])]:
            ledger.set_override(db, ledger.Override(t.id, kind, category))
        if len(pattern) >= 3:
            ledger.save_rule(
                db,
                Rule(
                    id=f"rule-{uuid.uuid4().hex[:12]}",
                    kind=kind,
                    category=category,
                    description_contains=pattern,
                    direction=Direction.IN if txn.amount > 0 else Direction.OUT,
                    min_amount=abs(txn.amount),
                    max_amount=abs(txn.amount),
                    priority=10,
                ),
            )
