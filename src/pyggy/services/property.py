"""Properties the household owns, stored in the encrypted database (setting "properties").

Adding one (for real data) also creates two by-hand accounts, its value and its mortgage, so
net worth moves by the difference (canvas: value is an asset, the loan is a debt). Example
properties in the demo are never added to net worth.

RentCast gives a value, a low and a high for an address. It is checked at most once a month
per property to save free requests, and the person's own figure always wins.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from finance_core.models import AccountType
from pyggy.services import housing, manual
from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import planning
from pyggy.storage.secrets import SecretStore

KEY = "properties"
VALUE_CHECK_EVERY = timedelta(days=30)


def list_properties(db: Database) -> list[dict[str, Any]]:
    raw = planning.get_setting(db, KEY, []) or []
    return [dict(p) for p in raw if isinstance(p, dict)]


def _save(db: Database, items: list[dict[str, Any]]) -> None:
    planning.set_setting(db, KEY, items)


def add_property(db: Database, record: dict[str, Any]) -> str:
    """Save a property; unless it's an example, create its value and mortgage accounts."""
    item = dict(record)
    item.setdefault("id", f"prop-{uuid.uuid4().hex[:10]}")
    with db.transaction():
        if not item.get("example"):
            value = Decimal(str(item.get("own_value") or item.get("value") or 0))
            acct = manual.create_manual_account(
                db, item.get("name") or "Property", AccountType.PROPERTY, value
            )
            item["value_account_id"] = acct.id
            loan = item.get("loan") or {}
            if loan.get("balance"):
                debt = manual.create_manual_account(
                    db,
                    f"Mortgage, {item.get('name') or 'property'}",
                    AccountType.MORTGAGE,
                    Decimal(str(loan["balance"])),
                )
                item["loan_account_id"] = debt.id
        items = list_properties(db)
        items.append(item)
        _save(db, items)
    return str(item["id"])


def update_property(db: Database, prop_id: str, changes: dict[str, Any]) -> None:
    """Change fields; a new own figure or loan balance is also recorded on its account."""
    with db.transaction():
        items = list_properties(db)
        for item in items:
            if item.get("id") != prop_id:
                continue
            item.update(changes)
            if not item.get("example"):
                if "own_value" in changes and item.get("value_account_id") and changes["own_value"]:
                    manual.record_value(
                        db, item["value_account_id"], Decimal(str(changes["own_value"]))
                    )
                loan = changes.get("loan")
                if loan and loan.get("balance") and item.get("loan_account_id"):
                    manual.record_value(db, item["loan_account_id"], Decimal(str(loan["balance"])))
        _save(db, items)


def match_mortgage(db: Database, account_id: str, prop_id: str | None) -> None:
    """The person says a mortgage (or home equity loan) account is the loan on one of their
    homes, or on none (``prop_id`` None). The home then shows that account's balance. A
    by-hand mortgage the home had is archived (its history stays), so the loan counts once."""
    with db.transaction():
        items = list_properties(db)
        for item in items:
            had = item.get("loan_account_id")
            if item.get("id") == prop_id:
                if had and had != account_id:
                    old = account_repo.get_account(db, str(had))
                    if old is not None and old.is_manual:
                        account_repo.set_archived(db, old.id, True)
                item["loan_account_id"] = account_id
            elif had == account_id:
                item.pop("loan_account_id", None)
        _save(db, items)


def mortgage_home(db: Database, account_id: str) -> str | None:
    """Which home a mortgage account is matched to, if any."""
    return next(
        (str(p["id"]) for p in list_properties(db) if p.get("loan_account_id") == account_id),
        None,
    )


def remove_property(db: Database, prop_id: str) -> None:
    """Forget a property; its accounts are archived (their history stays)."""
    with db.transaction():
        items = list_properties(db)
        for item in items:
            if item.get("id") == prop_id:
                for key in ("value_account_id", "loan_account_id"):
                    if item.get(key):
                        account_repo.set_archived(db, item[key], True)
        _save(db, [i for i in items if i.get("id") != prop_id])


class TooSoonError(RuntimeError):
    """The value was checked less than a month ago."""


def check_value(
    db: Database,
    secrets: SecretStore,
    prop_id: str,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    items = list_properties(db)
    item = next((i for i in items if i.get("id") == prop_id), None)
    if item is None:
        raise KeyError(prop_id)
    last = (item.get("estimate") or {}).get("at")
    if last and now() - datetime.fromisoformat(last) < VALUE_CHECK_EVERY:
        nxt = datetime.fromisoformat(last) + VALUE_CHECK_EVERY
        raise TooSoonError(
            f"Checked {datetime.fromisoformat(last):%b %d}. RentCast is asked "
            f"at most once a month; next check after {nxt:%b %d}."
        )
    est = housing.estimate_value(db, secrets, str(item.get("address") or item.get("name")), now=now)
    estimate = {
        "value": str(est.price),
        "low": str(est.low) if est.low else None,
        "high": str(est.high) if est.high else None,
        "at": now().isoformat(),
    }
    update_property(db, prop_id, {"estimate": estimate})
    if not item.get("own_value") and item.get("value_account_id") and not item.get("example"):
        manual.record_value(db, item["value_account_id"], est.price)
    return estimate
