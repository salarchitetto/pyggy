"""Transactions, the user's overrides, and rules."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from finance_core.ledger.rules import Direction, Rule
from finance_core.models import KindSource, Transaction, TxnKind
from pyggy.storage.codec import day, dec, to_dec, to_dec0, ts
from pyggy.storage.db import Database, utcnow


def upsert_transactions(db: Database, items: Iterable[Transaction], source: str) -> int:
    """Insert new transactions or apply provider updates.

    Provider fields are updated. The user's overrides live in their own table and are never
    touched here. A transaction the provider sends again after removing it is restored.
    """
    now = ts(utcnow())
    rows = [
        (
            t.id,
            t.account_id,
            day(t.posted),
            dec(t.amount),
            t.description,
            t.merchant,
            t.category,
            t.provider_category,
            int(t.pending),
            t.pending_transaction_id,
            t.check_number,
            source,
            now,
            now,
        )
        for t in items
    ]
    db.executemany(
        "INSERT INTO transactions (id, account_id, posted, amount, description, merchant, "
        "category, provider_category, pending, pending_transaction_id, check_number, source, "
        "first_seen_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET account_id=excluded.account_id, posted=excluded.posted, "
        "amount=excluded.amount, description=excluded.description, merchant=excluded.merchant, "
        "category=excluded.category, provider_category=excluded.provider_category, "
        "pending=excluded.pending, pending_transaction_id=excluded.pending_transaction_id, "
        "check_number=excluded.check_number, removed=0, updated_at=excluded.updated_at",
        rows,
    )
    return len(rows)


def mark_removed(db: Database, ids: Iterable[str]) -> None:
    """The provider deleted these: hide them, but keep the rows."""
    now = ts(utcnow())
    db.executemany(
        "UPDATE transactions SET removed = 1, updated_at = ? WHERE id = ?",
        [(now, i) for i in ids],
    )


def list_transactions(
    db: Database, start: date | None = None, end: date | None = None
) -> list[Transaction]:
    """Live transactions with the user's overrides applied."""
    sql = (
        "SELECT t.id, t.account_id, t.posted, t.amount, t.description, t.merchant, t.category, "
        "t.provider_category, t.pending, t.pending_transaction_id, t.check_number, "
        "o.kind, o.category FROM transactions t "
        "LEFT JOIN transaction_overrides o ON o.transaction_id = t.id WHERE t.removed = 0"
    )
    params: list[object] = []
    if start:
        sql += " AND t.posted >= ?"
        params.append(day(start))
    if end:
        sql += " AND t.posted <= ?"
        params.append(day(end))
    result = []
    for r in db.execute(sql + " ORDER BY t.posted, t.id", tuple(params)).fetchall():
        kind = TxnKind(r[11]) if r[11] else None
        result.append(
            Transaction(
                id=r[0],
                account_id=r[1],
                posted=date.fromisoformat(r[2]),
                amount=to_dec0(r[3]),
                description=r[4],
                merchant=r[5],
                category=r[12] or r[6],
                provider_category=r[7],
                pending=bool(r[8]),
                pending_transaction_id=r[9],
                check_number=r[10],
                kind=kind,
                kind_source=KindSource.USER if kind else None,
            )
        )
    return result


@dataclass(frozen=True, slots=True)
class Override:
    transaction_id: str
    kind: TxnKind | None = None
    category: str | None = None
    note: str = ""


def set_override(db: Database, override: Override) -> None:
    db.execute(
        "INSERT INTO transaction_overrides (transaction_id, kind, category, note, updated_at) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(transaction_id) DO UPDATE SET kind=excluded.kind, "
        "category=excluded.category, note=excluded.note, updated_at=excluded.updated_at",
        (
            override.transaction_id,
            override.kind.value if override.kind else None,
            override.category,
            override.note,
            ts(utcnow()),
        ),
    )


def clear_override(db: Database, transaction_id: str) -> None:
    db.execute("DELETE FROM transaction_overrides WHERE transaction_id = ?", (transaction_id,))


def save_rule(db: Database, rule: Rule) -> None:
    db.execute(
        "INSERT INTO rules (id, kind, category, merchant_contains, description_contains, "
        "account_id, direction, min_amount, max_amount, priority, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
        "kind=excluded.kind, category=excluded.category, "
        "merchant_contains=excluded.merchant_contains, "
        "description_contains=excluded.description_contains, account_id=excluded.account_id, "
        "direction=excluded.direction, min_amount=excluded.min_amount, "
        "max_amount=excluded.max_amount, priority=excluded.priority",
        (
            rule.id,
            rule.kind.value if rule.kind else None,
            rule.category,
            rule.merchant_contains,
            rule.description_contains,
            rule.account_id,
            rule.direction.value,
            dec(rule.min_amount),
            dec(rule.max_amount),
            rule.priority,
            ts(utcnow()),
        ),
    )


def delete_rule(db: Database, rule_id: str) -> None:
    db.execute("DELETE FROM rules WHERE id = ?", (rule_id,))


def list_rules(db: Database) -> list[Rule]:
    rows = db.execute(
        "SELECT id, kind, category, merchant_contains, description_contains, account_id, "
        "direction, min_amount, max_amount, priority FROM rules ORDER BY created_at, id"
    ).fetchall()
    return [
        Rule(
            id=r[0],
            kind=TxnKind(r[1]) if r[1] else None,
            category=r[2],
            merchant_contains=r[3],
            description_contains=r[4],
            account_id=r[5],
            direction=Direction(r[6]),
            min_amount=to_dec(r[7]),
            max_amount=to_dec(r[8]),
            priority=int(r[9]),
        )
        for r in rows
    ]
