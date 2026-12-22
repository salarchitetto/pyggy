"""Who owes you. Never part of net worth."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from pyggy.storage.codec import ts
from pyggy.storage.db import Database, utcnow


@dataclass(frozen=True)
class Owed:
    id: str
    who: str
    amount: Decimal
    note: str
    created_at: datetime
    from_transaction_id: str | None = None
    paid_transaction_id: str | None = None
    paid_at: datetime | None = None


def add(
    db: Database, who: str, amount: Decimal, note: str = "", from_txn: str | None = None
) -> str:
    oid = f"owed-{uuid.uuid4().hex[:10]}"
    db.execute(
        "INSERT INTO owed (id, who, amount, note, from_transaction_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (oid, who.strip(), str(amount), note.strip(), from_txn, ts(utcnow())),
    )
    return oid


def mark_paid(db: Database, owed_id: str, transaction_id: str | None = None) -> None:
    db.execute(
        "UPDATE owed SET paid_at = ?, paid_transaction_id = ? WHERE id = ?",
        (ts(utcnow()), transaction_id, owed_id),
    )


def remove(db: Database, owed_id: str) -> None:
    db.execute("DELETE FROM owed WHERE id = ?", (owed_id,))


def list_owed(db: Database) -> list[Owed]:
    rows = db.execute(
        "SELECT id, who, amount, note, created_at, from_transaction_id, paid_transaction_id, "
        "paid_at FROM owed ORDER BY paid_at IS NOT NULL, created_at DESC"
    ).fetchall()
    return [
        Owed(
            r[0],
            r[1],
            Decimal(r[2]),
            r[3],
            datetime.fromisoformat(r[4]),
            r[5],
            r[6],
            datetime.fromisoformat(r[7]) if r[7] else None,
        )
        for r in rows
    ]
