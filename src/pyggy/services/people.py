"""Two people (canvas "Two Plaid accounts", "Onboarding for two").

In code and the database they are person 1 and person 2, never husband or wife. Names live in
the profile (person 1: ``name``, person 2: ``partner.name``), so they're never asked twice.
Each person has their own Plaid keys and their own 10 free links. A removed person's keys and
bank tokens are deleted; their history is kept or deleted, as they choose.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from finance_core.models import Owner
from pyggy.connectors.plaid.connector import token_name
from pyggy.storage.db import Database, utcnow
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import planning
from pyggy.storage.secrets import SecretStore

SHARE_SETTING = "joint_share"  # person 1's share of joint accounts; person 2 has the rest


@dataclass(frozen=True)
class Person:
    number: int  # 1 or 2
    name: str  # "" when not given yet

    @property
    def owner(self) -> Owner:
        return Owner.PERSON_1 if self.number == 1 else Owner.PERSON_2

    def label(self, fallback: str = "") -> str:
        """Their name; without one, plain words (never he, she, husband or wife)."""
        return self.name or fallback or ("You" if self.number == 1 else "Partner")

    @property
    def initial(self) -> str:
        return (self.name or ("Y" if self.number == 1 else "P"))[:1].upper()


def people(db: Database) -> list[Person]:
    """Person 1, and person 2 when there is one (a name, keys or linked banks)."""
    profile = planning.get_setting(db, "profile", {}) or {}
    partner = profile.get("partner") if isinstance(profile.get("partner"), dict) else {}
    out = [Person(1, str(profile.get("name") or ""))]
    has_two = bool((partner or {}).get("name")) or any(
        c.person == 2 for c in account_repo.list_connections(db)
    )
    if has_two or profile.get("household") in ("Me and a partner", "Something else"):
        out.append(Person(2, str((partner or {}).get("name") or "")))
    return out


def set_name(db: Database, number: int, name: str) -> None:
    profile = dict(planning.get_setting(db, "profile", {}) or {})
    if number == 1:
        profile["name"] = name.strip()
    else:
        partner = dict(profile.get("partner") or {})
        partner["name"] = name.strip()
        profile["partner"] = partner
        if profile.get("household") not in ("Me and a partner", "Something else"):
            profile["household"] = "Me and a partner"  # two sets of keys means two people
    planning.set_setting(db, "profile", profile)


def joint_share(db: Database, number: int) -> Decimal:
    """Each person's share of joint accounts: half unless set in Settings. Always adds to 1."""
    raw = planning.get_setting(db, SHARE_SETTING, "0.5")
    try:
        first = min(Decimal(1), max(Decimal(0), Decimal(str(raw))))
    except Exception:
        first = Decimal("0.5")
    return first if number == 1 else 1 - first


MOVED_SETTING = "moved_purchases"


def moved_purchases(db: Database) -> dict[str, int]:
    """Joint-account purchases moved to one person: transaction id -> 1 or 2."""
    raw = planning.get_setting(db, MOVED_SETTING, {}) or {}
    return {str(k): int(v) for k, v in raw.items() if int(v) in (1, 2)}


def move_purchase(db: Database, txn_id: str, number: int | None) -> None:
    """Move a joint purchase to one person (1 or 2), or back to the shared split (None).
    Together is never changed: only who it counts for in each person's view."""
    moved = moved_purchases(db)
    if number is None:
        moved.pop(txn_id, None)
    elif number in (1, 2):
        moved[txn_id] = number
    else:
        raise ValueError("a purchase belongs to person 1 or person 2")
    planning.set_setting(db, MOVED_SETTING, moved)


def two_people_view(db: Database) -> bool:
    """The Together / person switch shows only when a second person has linked accounts or
    owns one."""
    if any(c.person == 2 for c in account_repo.list_connections(db)):
        return True
    return any(
        a.owner in (Owner.PERSON_2, Owner.JOINT) and not a.archived
        for a in account_repo.list_accounts(db)
    )


@dataclass(frozen=True)
class RemovalSummary:
    keys_deleted: int
    tokens_deleted: int
    accounts_archived: int
    removed_at: datetime


def remove_person(
    db: Database, secrets: SecretStore, number: int, keep_history: bool
) -> RemovalSummary:
    """Delete person 2's keys and bank tokens. Their accounts are archived (history kept)
    or, when they ask, their connections are marked removed and accounts archived and hidden.
    Person 1 can't be removed this way: Delete all data is for that."""
    from pyggy.services import plaid

    if number != 2:
        raise ValueError("only the second person can be removed")
    before = len(secrets.names())
    plaid.remove_keys(secrets, number)
    keys = before - len(secrets.names())
    tokens = 0
    archived = 0
    for conn in account_repo.list_connections(db):
        if conn.person != number:
            continue
        if secrets.get(token_name(conn.id)):
            secrets.delete(token_name(conn.id))
            tokens += 1
        account_repo.set_connection_status(db, conn.id, "disconnected")
    for acct in account_repo.list_accounts(db):
        if acct.owner is Owner.PERSON_2:
            account_repo.set_archived(db, acct.id, True)
            archived += 1
            if not keep_history:
                _delete_account_history(db, acct.id)
    return RemovalSummary(keys, tokens, archived, utcnow())


def _delete_account_history(db: Database, account_id: str) -> None:
    """Everything recorded for one account, when the person asked for it to be deleted.
    Balance and holding records are append-only, so the guard is lifted for this one
    request and put straight back."""
    with db.transaction():
        for table in ("balance_snapshots", "holding_snapshots"):
            db.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
            db.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
            db.execute(f"DELETE FROM {table} WHERE account_id = ?", (account_id,))  # noqa: S608
            for action in ("UPDATE", "DELETE"):
                db.execute(
                    f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
                )
        db.execute(
            "DELETE FROM transaction_overrides WHERE transaction_id IN "
            "(SELECT id FROM transactions WHERE account_id = ?)",
            (account_id,),
        )
        db.execute("DELETE FROM transactions WHERE account_id = ?", (account_id,))
        db.execute("DELETE FROM investment_transactions WHERE account_id = ?", (account_id,))


def describe(people_list: list[Person]) -> dict[str, Any]:
    return {f"person{p.number}": p.label() for p in people_list}


def merge_household_form(current: dict[str, Any], form: dict[str, Any]) -> dict[str, Any]:
    """The profile after Household's Save: the form's fields replace theirs, and everything the
    form doesn't show (setup answers: the 401(k), kids' ages, homes, take-home...) is kept.
    The partner's details merge the same way; turning the partner off clears them."""
    merged = {**current, **form}
    old_partner, new_partner = current.get("partner"), form.get("partner")
    if isinstance(old_partner, dict) and isinstance(new_partner, dict):
        merged["partner"] = {**old_partner, **new_partner}
    return merged


def save_household_form(db: Database, form: dict[str, Any]) -> None:
    current = dict(planning.get_setting(db, "profile", {}) or {})
    planning.set_setting(db, "profile", merge_household_form(current, form))
