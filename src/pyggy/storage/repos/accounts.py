"""Accounts and connections."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from finance_core.models import Account, AccountType, Owner, TaxTreatment
from pyggy.storage.codec import to_ts, ts
from pyggy.storage.db import Database, utcnow

_COLUMNS = (
    "id, name, type, tax_treatment, owner, institution, include_in_net_worth, is_manual, archived"
)


@dataclass(frozen=True, slots=True)
class Connection:
    id: str
    connector: str
    institution: str = ""
    external_id: str | None = None
    environment: str | None = None
    status: str = "ok"
    sync_cursor: str | None = None
    last_synced_at: datetime | None = None
    created_at: datetime | None = None  # set by the database on first insert
    person: int = 1  # whose Plaid keys made this sign-in: 1 or 2 (never mixed)


def _account(row: tuple[Any, ...]) -> Account:
    return Account(
        id=str(row[0]),
        name=str(row[1]),
        type=AccountType(row[2]),
        tax_treatment=TaxTreatment(row[3]),
        owner=Owner(row[4]),
        institution=str(row[5]),
        include_in_net_worth=bool(row[6]),
        is_manual=bool(row[7]),
        archived=bool(row[8]),
    )


def upsert_account(
    db: Database,
    account: Account,
    *,
    connection_id: str | None = None,
    external_id: str | None = None,
    mask: str | None = None,
    keep_user_fields: bool = True,
) -> None:
    """Insert or update an account.

    With ``keep_user_fields`` (the default for syncs), an existing account keeps the name,
    owner, tax treatment, net-worth inclusion and archived flag the user may have changed.
    """
    user_cols = (
        ""
        if keep_user_fields
        else (
            ", name=excluded.name, owner=excluded.owner, tax_treatment=excluded.tax_treatment, "
            "include_in_net_worth=excluded.include_in_net_worth, archived=excluded.archived"
        )
    )
    db.execute(
        f"INSERT INTO accounts ({_COLUMNS}, connection_id, external_id, mask, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET type=excluded.type, institution=excluded.institution, "
        "connection_id=excluded.connection_id, external_id=excluded.external_id, "
        f"mask=excluded.mask{user_cols}",
        (
            account.id,
            account.name,
            account.type.value,
            account.tax_treatment.value,
            account.owner.value,
            account.institution,
            int(account.include_in_net_worth),
            int(account.is_manual),
            int(account.archived),
            connection_id,
            external_id,
            mask,
            ts(utcnow()),
        ),
    )


def list_accounts(db: Database, *, include_archived: bool = False) -> list[Account]:
    where = "" if include_archived else " WHERE archived = 0"
    rows = db.execute(f"SELECT {_COLUMNS} FROM accounts{where} ORDER BY name").fetchall()
    return [_account(r) for r in rows]


def get_account(db: Database, account_id: str) -> Account | None:
    row = db.execute(f"SELECT {_COLUMNS} FROM accounts WHERE id = ?", (account_id,)).fetchone()
    return _account(row) if row else None


def set_archived(db: Database, account_id: str, archived: bool) -> None:
    """Accounts are archived, never deleted, so their history stays intact."""
    db.execute("UPDATE accounts SET archived = ? WHERE id = ?", (int(archived), account_id))


def upsert_connection(db: Database, conn: Connection) -> None:
    db.execute(
        "INSERT INTO connections (id, connector, institution, external_id, environment, status, "
        "sync_cursor, created_at, last_synced_at, person) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET institution=excluded.institution, "
        "external_id=excluded.external_id, environment=excluded.environment, "
        "status=excluded.status, sync_cursor=excluded.sync_cursor, "
        "last_synced_at=excluded.last_synced_at",
        (
            conn.id,
            conn.connector,
            conn.institution,
            conn.external_id,
            conn.environment,
            conn.status,
            conn.sync_cursor,
            ts(utcnow()),
            ts(conn.last_synced_at),
            conn.person,
        ),
    )


def list_connections(db: Database) -> list[Connection]:
    rows = db.execute(
        "SELECT id, connector, institution, external_id, environment, status, sync_cursor, "
        "last_synced_at, created_at, person FROM connections ORDER BY created_at"
    ).fetchall()
    return [
        Connection(
            r[0], r[1], r[2], r[3], r[4], r[5], r[6], to_ts(r[7]), to_ts(r[8]), int(r[9] or 1)
        )
        for r in rows
    ]


def get_connection(db: Database, connection_id: str) -> Connection | None:
    return next((c for c in list_connections(db) if c.id == connection_id), None)


def set_connection_status(db: Database, connection_id: str, status: str) -> None:
    db.execute("UPDATE connections SET status = ? WHERE id = ?", (status, connection_id))


def set_owner(db: Database, account_id: str, owner: str) -> None:
    db.execute("UPDATE accounts SET owner = ? WHERE id = ?", (owner, account_id))


def link_details(db: Database) -> dict[str, tuple[str | None, str | None]]:
    """Each account's connection and ending (mask), for joint-account matching."""
    return {
        str(r[0]): (r[1], r[2])
        for r in db.execute("SELECT id, connection_id, mask FROM accounts").fetchall()
    }
