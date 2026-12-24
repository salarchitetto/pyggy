"""Accounts and connections."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from finance_core.models import (
    Account,
    AccountKind,
    AccountType,
    Owner,
    TaxTreatment,
    kind_for_type,
)
from pyggy.storage.codec import to_ts, ts
from pyggy.storage.db import Database, utcnow

_COLUMNS = (
    "id, name, type, tax_treatment, owner, institution, include_in_net_worth, is_manual, archived, "
    "kind"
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
        kind=AccountKind(row[9]) if row[9] else None,
    )


def upsert_account(
    db: Database,
    account: Account,
    *,
    connection_id: str | None = None,
    external_id: str | None = None,
    mask: str | None = None,
    keep_user_fields: bool = True,
    plaid_type: str | None = None,
    plaid_subtype: str | None = None,
    stated: bool | None = None,
) -> None:
    """Insert or update an account.

    With ``keep_user_fields`` (the default for syncs), an existing account keeps the name,
    owner, net-worth inclusion and archived flag the person may have changed, and once they
    have answered "What it is", its kind, type and tax treatment too: a sync never changes
    an answer. Until then a sync may refresh the prefill. Plaid's own type and subtype are
    always stored as sent.

    A new account counts as answered when its type is stated (``stated``, which defaults to
    True outside syncs: typed in, the sample household, code that names the type) and says
    exactly one kind. Otherwise Pyggy asks.
    """
    if stated is None:
        stated = not keep_user_fields
    kind = account.kind
    if kind is None and stated:
        kind = kind_for_type(account.type, account.tax_treatment)
    answered = ts(utcnow()) if stated and kind is not None else None
    if keep_user_fields:
        new = "CASE WHEN accounts.answered_at IS NULL THEN excluded.{0} ELSE accounts.{0} END"
        user_cols = "".join(f", {c}={new.format(c)}" for c in ("kind", "type", "tax_treatment"))
    else:
        user_cols = (
            ", name=excluded.name, owner=excluded.owner, tax_treatment=excluded.tax_treatment, "
            "include_in_net_worth=excluded.include_in_net_worth, archived=excluded.archived, "
            "kind=?, type=excluded.type"  # the account's own kind: never worked out again
        )
    plaid_cols = (
        ", plaid_type=excluded.plaid_type, plaid_subtype=excluded.plaid_subtype"
        if plaid_type or plaid_subtype
        else ""
    )
    db.execute(
        f"INSERT INTO accounts ({_COLUMNS}, connection_id, external_id, mask, created_at, "
        "answered_at, plaid_type, plaid_subtype) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET institution=excluded.institution, "
        "connection_id=excluded.connection_id, external_id=excluded.external_id, "
        f"mask=excluded.mask{user_cols}{plaid_cols}",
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
            kind.value if kind else None,
            connection_id,
            external_id,
            mask,
            ts(utcnow()),
            answered,
            plaid_type,
            plaid_subtype,
            *(() if keep_user_fields else (account.kind.value if account.kind else None,)),
        ),
    )


@dataclass(frozen=True, slots=True)
class TypeState:
    """What Pyggy knows about an account's two questions (canvas "What each account is")."""

    account_id: str
    answered_at: datetime | None  # None: never answered, so ask
    plaid_type: str | None  # as Plaid sent it (None for other sources)
    plaid_subtype: str | None
    answered_plaid: str | None  # what Plaid called it when they answered


def type_states(db: Database) -> dict[str, TypeState]:
    rows = db.execute(
        "SELECT id, answered_at, plaid_type, plaid_subtype, answered_plaid FROM accounts"
    ).fetchall()
    return {str(r[0]): TypeState(str(r[0]), to_ts(r[1]), r[2], r[3], r[4]) for r in rows}


def save_answer(
    db: Database,
    account_id: str,
    kind: AccountKind,
    account_type: AccountType,
    tax: TaxTreatment,
    owner: Owner,
    counted: bool,
    answered_plaid: str | None,
) -> None:
    """The person's answer to both questions. Nothing but another answer changes it."""
    db.execute(
        "UPDATE accounts SET kind = ?, type = ?, tax_treatment = ?, owner = ?, "
        "include_in_net_worth = ?, answered_at = ?, answered_plaid = ? WHERE id = ?",
        (
            kind.value,
            account_type.value,
            tax.value,
            owner.value,
            int(counted),
            ts(utcnow()),
            answered_plaid,
            account_id,
        ),
    )


def set_answered_plaid(db: Database, account_id: str, signature: str | None) -> None:
    db.execute("UPDATE accounts SET answered_plaid = ? WHERE id = ?", (signature, account_id))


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


def owners_at(db: Database, connection_id: str) -> list[tuple[str, Owner]]:
    """Each account at one bank sign-in that isn't archived: (account id, whose it is)."""
    rows = db.execute(
        "SELECT id, owner FROM accounts WHERE connection_id = ? AND archived = 0 ORDER BY id",
        (connection_id,),
    ).fetchall()
    return [(str(r[0]), Owner(r[1])) for r in rows]


def link_details(db: Database) -> dict[str, tuple[str | None, str | None]]:
    """Each account's connection and ending (mask), for joint-account matching."""
    return {
        str(r[0]): (r[1], r[2])
        for r in db.execute("SELECT id, connection_id, mask FROM accounts").fetchall()
    }
