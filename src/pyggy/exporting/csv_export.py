"""Export everything as CSV files in one folder.

These files are not encrypted; the UI says so before writing. API keys live only in the
OS keyring and are never part of an export.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import ledger, snapshots

FILES = ("accounts.csv", "transactions.csv", "balances.csv", "holdings.csv")


def _write(path: Path, header: Sequence[str], rows: Iterable[Sequence[Any]]) -> int:
    n = 0
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for row in rows:
            w.writerow(["" if v is None else str(v) for v in row])
            n += 1
    return n


def export_csv(db: Database, folder: Path) -> dict[str, int]:
    """Write the CSV files into ``folder`` (created if needed). Returns rows per file."""
    folder.mkdir(parents=True, exist_ok=True)
    accounts = account_repo.list_accounts(db, include_archived=True)
    names = {a.id: a.name for a in accounts}
    balances = snapshots.list_balances(db)
    latest: dict[str, Any] = {}
    for b in balances:
        if b.account_id not in latest or b.as_of > latest[b.account_id].as_of:
            latest[b.account_id] = b
    counts = {}
    counts["accounts.csv"] = _write(
        folder / "accounts.csv",
        [
            "account",
            "institution",
            "type",
            "balance",
            "balance_as_of",
            "counted_in_net_worth",
            "archived",
        ],
        (
            [
                a.name,
                a.institution,
                a.type.value,
                latest[a.id].current if a.id in latest else None,
                latest[a.id].as_of.isoformat() if a.id in latest else None,
                a.include_in_net_worth,
                a.archived,
            ]
            for a in accounts
        ),
    )
    counts["transactions.csv"] = _write(
        folder / "transactions.csv",
        [
            "date",
            "account",
            "description",
            "merchant",
            "category",
            "kind",
            "amount",
            "pending",
            "check_number",
        ],
        (
            [
                t.posted.isoformat(),
                names.get(t.account_id, t.account_id),
                t.description,
                t.merchant,
                t.category,
                t.kind.value if t.kind else "",
                t.amount,
                t.pending,
                t.check_number,
            ]
            for t in ledger.list_transactions(db)
        ),
    )
    counts["balances.csv"] = _write(
        folder / "balances.csv",
        ["account", "as_of", "balance", "available", "source"],
        (
            [
                names.get(b.account_id, b.account_id),
                b.as_of.isoformat(),
                b.current,
                b.available,
                b.source,
            ]
            for b in sorted(balances, key=lambda b: (b.account_id, b.as_of))
        ),
    )
    securities = snapshots.list_securities(db)
    counts["holdings.csv"] = _write(
        folder / "holdings.csv",
        ["account", "ticker", "name", "quantity", "price", "value", "cost_basis", "price_as_of"],
        (
            [
                names.get(h.account_id, h.account_id),
                securities[h.security_id].ticker if h.security_id in securities else "",
                securities[h.security_id].name if h.security_id in securities else h.security_id,
                h.quantity,
                h.price,
                h.value,
                h.cost_basis,
                h.price_as_of.isoformat() if h.price_as_of else None,
            ]
            for h in snapshots.latest_holdings(db)
        ),
    )
    (folder / "README.txt").write_text(
        "Exported from Pyggy on "
        + datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M")
        + ".\nThese files are NOT encrypted. Amounts: + money into an account, - out of it;\n"
        "debt balances are the amount owed. API keys are never exported.\n",
        encoding="utf-8",
    )
    return counts
