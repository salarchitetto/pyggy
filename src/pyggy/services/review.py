"""Answers from the review queue and transaction edits: tags, categories, remembered rules."""

from __future__ import annotations

import re
import uuid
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


def apply_answer(db: Database, answer: Answer, txn: Transaction) -> Rule | None:
    """Save the user's tag (always wins) and, if asked, a rule for similar transactions."""
    if answer.kind is None and not answer.category:
        raise ValueError("choose a type or a category")
    rule = None
    with db.transaction():
        ledger.set_override(
            db, ledger.Override(answer.transaction_id, answer.kind, answer.category or None)
        )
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
