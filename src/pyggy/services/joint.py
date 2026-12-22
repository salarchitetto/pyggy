"""Joint accounts linked by both people (canvas "Two Plaid accounts").

When both people link the same bank, compare bank, account name, ending and balance, and
always ask: endings aren't unique. Until they answer, one copy counts and the other is marked
"waiting". After Yes, both links stay but one copy of balances and purchases counts; if one
link breaks, the other is used. After No, they're two separate accounts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from finance_core.models import Account, Owner
from finance_core.networth import latest_snapshots
from pyggy.storage.codec import ts
from pyggy.storage.db import Database, utcnow
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import snapshots


@dataclass(frozen=True)
class Pair:
    a: str  # the copy that counts (person 1's link unless it's broken)
    b: str
    answer: str | None  # None: not answered yet, "yes", "no"


def _bank(name: str) -> str:
    return re.sub(r"\(.*?\)|[^a-z0-9]", "", name.lower())


def find_pairs(db: Database) -> list[Pair]:
    """Record new candidate pairs (never changes an answer already given)."""
    conns = {c.id: c for c in account_repo.list_connections(db)}
    links = account_repo.link_details(db)
    accounts = account_repo.list_accounts(db)
    latest = latest_snapshots(snapshots.list_balances(db), utcnow())

    def person(a: Account) -> int | None:
        conn = conns.get(links.get(a.id, (None, None))[0] or "")
        return conn.person if conn else None

    ones = [a for a in accounts if person(a) == 1]
    twos = [a for a in accounts if person(a) == 2]
    for a in ones:
        for b in twos:
            mask_a, mask_b = links[a.id][1], links[b.id][1]
            if a.type is not b.type or not mask_a or mask_a != mask_b:
                continue
            if _bank(a.institution) != _bank(b.institution):
                continue
            ba, bb = latest.get(a.id), latest.get(b.id)
            if ba and bb and abs(ba.current - bb.current) > max(Decimal(1), abs(ba.current) / 100):
                continue
            db.execute(
                "INSERT OR IGNORE INTO joint_pairs (account_a, account_b, found_at) "
                "VALUES (?, ?, ?)",
                (a.id, b.id, ts(utcnow())),
            )
    return pairs(db)


def pairs(db: Database) -> list[Pair]:
    return [
        Pair(r[0], r[1], r[2])
        for r in db.execute("SELECT account_a, account_b, answer FROM joint_pairs").fetchall()
    ]


def answer(db: Database, a: str, b: str, joint: bool) -> None:
    db.execute(
        "UPDATE joint_pairs SET answer = ?, answered_at = ? WHERE account_a = ? AND account_b = ?",
        ("yes" if joint else "no", ts(utcnow()), a, b),
    )
    if joint:
        account_repo.set_owner(db, a, Owner.JOINT.value)
        account_repo.set_owner(db, b, Owner.JOINT.value)


def not_counted(db: Database) -> dict[str, str]:
    """Accounts left out so each joint account counts once: account id -> "waiting" (not
    answered yet) or "joint" (the second link of a joint account). If the counting link's
    bank sign-in is broken, the other link counts instead."""
    conns = {c.id: c for c in account_repo.list_connections(db)}
    links = account_repo.link_details(db)

    def broken(account_id: str) -> bool:
        conn = conns.get(links.get(account_id, (None, None))[0] or "")
        return conn is not None and conn.status not in ("ok",)

    out: dict[str, str] = {}
    for p in pairs(db):
        if p.answer == "no":
            continue
        keep, drop = (p.b, p.a) if broken(p.a) and not broken(p.b) else (p.a, p.b)
        out[drop] = "waiting" if p.answer is None else "joint"
        del keep
    return out
