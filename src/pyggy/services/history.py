"""History kept in the local database: daily records, and how far back each account goes.

Rules (round 10):
- Records are added once a day when the app syncs, never overwritten. A day the app wasn't
  opened stays a gap: nothing is invented for it.
- Past figures are never worked out from today's shares or prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pyggy.storage.codec import ts
from pyggy.storage.db import Database, utcnow
from pyggy.storage.repos import planning

PROPERTY_VALUE = "property_value"
LOAN_BALANCE = "loan_balance"


def _dec(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def record_daily(db: Database, now: datetime | None = None) -> int:
    """Add today's property values and loan balances. Returns how many rows were added
    (0 when today is already recorded). Balances and holdings are added by each sync."""
    now = now or utcnow()
    today = now.date().isoformat()
    added = 0
    for raw in planning.get_setting(db, "properties", []) or []:
        if raw.get("example"):
            continue  # sample data never goes into a real history
        est = raw.get("estimate") or {}
        own = _dec(raw.get("own_value"))
        value = own or _dec(est.get("value")) or _dec(raw.get("value"))
        source = "you" if own else ("rentcast" if est.get("value") else "you")
        loan = _dec((raw.get("loan") or {}).get("balance"))
        for kind, amount, src in (
            (PROPERTY_VALUE, value, source),
            (LOAN_BALANCE, loan, "you"),
        ):
            if amount is None:
                continue
            cur = db.execute(
                "INSERT OR IGNORE INTO daily_records (kind, ref_id, date, value, source, "
                "recorded_at) VALUES (?, ?, ?, ?, ?, ?)",
                (kind, str(raw.get("id")), today, str(amount), src, ts(now)),
            )
            added += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    return added


def daily_records(db: Database, kind: str) -> dict[str, list[tuple[date, Decimal]]]:
    """Every saved value of one kind, by property id, oldest first."""
    out: dict[str, list[tuple[date, Decimal]]] = {}
    for ref, day, value in db.execute(
        "SELECT ref_id, date, value FROM daily_records WHERE kind = ? ORDER BY date, id", (kind,)
    ).fetchall():
        out.setdefault(ref, []).append((date.fromisoformat(day), Decimal(value)))
    return out


@dataclass(frozen=True)
class Coverage:
    """How far back an account's data really goes."""

    account_id: str
    transactions_from: date | None
    balances_from: date | None

    @property
    def earliest(self) -> date | None:
        known = [d for d in (self.transactions_from, self.balances_from) if d]
        return min(known) if known else None


def coverage(db: Database) -> dict[str, Coverage]:
    txn = dict(
        db.execute(
            "SELECT account_id, min(posted) FROM transactions WHERE removed = 0 GROUP BY account_id"
        ).fetchall()
    )
    bal = dict(
        db.execute(
            "SELECT account_id, min(as_of) FROM balance_snapshots GROUP BY account_id"
        ).fetchall()
    )
    ids = set(txn) | set(bal)
    return {
        a: Coverage(
            a,
            date.fromisoformat(txn[a][:10]) if txn.get(a) else None,
            date.fromisoformat(bal[a][:10]) if bal.get(a) else None,
        )
        for a in ids
    }
