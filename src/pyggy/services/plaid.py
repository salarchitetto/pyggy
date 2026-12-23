"""Plaid setup, linking (Hosted Link in the system browser) and syncing.

Login slots: Plaid's free Trial plan allows 10 Production Items, counted for the plan's
lifetime. Removing an Item does not give one back (decision 3). pyggy therefore:
- counts every Production Item it creates and never decreases the count;
- re-authenticates broken logins in update mode, which reuses the same Item;
- never removes Items itself.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import httpx

from pyggy.connectors.plaid.client import Credentials, Environment, PlaidClient, PlaidError
from pyggy.connectors.plaid.connector import MissingTokenError, PlaidConnector, token_name
from pyggy.services.sync import SyncSummary, store_result
from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import planning
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import (
    PLAID_CLIENT_ID,
    PLAID_SECRET_PRODUCTION,
    PLAID_SECRET_SANDBOX,
    SecretStore,
)

TRIAL_ITEM_LIMIT = 10
ENV_SETTING = "plaid_environment"
USER_ID_SETTING = "plaid_user_id"
ITEMS_CREATED_SETTING = "plaid_production_items_created"
SECRET_NAMES = {
    Environment.SANDBOX: PLAID_SECRET_SANDBOX,
    Environment.PRODUCTION: PLAID_SECRET_PRODUCTION,
}


class PlaidNotConfiguredError(RuntimeError):
    pass


PEOPLE = (1, 2)  # two Plaid accounts at most: one for each person


def _suffix(person: int) -> str:
    """Person 1 keeps the original names (so existing keys still work); person 2's end in :2."""
    if person not in PEOPLE:
        raise ValueError("person must be 1 or 2")
    return "" if person == 1 else f":{person}"


def client_id_name(person: int = 1) -> str:
    return PLAID_CLIENT_ID + _suffix(person)


def secret_name(env: Environment, person: int = 1) -> str:
    return SECRET_NAMES[env] + _suffix(person)


# -- keys and environment -----------------------------------------------------------


def get_environment(db: Database) -> Environment:
    return Environment(planning.get_setting(db, ENV_SETTING, Environment.SANDBOX.value))


def set_environment(db: Database, env: Environment) -> None:
    planning.set_setting(db, ENV_SETTING, env.value)


def save_keys(
    secrets: SecretStore, client_id: str, secret: str, env: Environment, person: int = 1
) -> None:
    if not client_id.strip() or not secret.strip():
        raise ValueError("Enter both the client ID and the secret.")
    secrets.set(client_id_name(person), client_id.strip())
    secrets.set(secret_name(env, person), secret.strip())


def has_keys(secrets: SecretStore, env: Environment, person: int = 1) -> bool:
    return bool(secrets.get(client_id_name(person)) and secrets.get(secret_name(env, person)))


def people_with_keys(secrets: SecretStore, env: Environment) -> list[int]:
    return [p for p in PEOPLE if has_keys(secrets, env, p)]


def remove_keys(secrets: SecretStore, person: int) -> None:
    """Delete one person's Plaid keys (every environment)."""
    secrets.delete(client_id_name(person))
    for env in Environment:
        secrets.delete(secret_name(env, person))


def credentials(secrets: SecretStore, env: Environment, person: int = 1) -> Credentials:
    client_id, secret = secrets.get(client_id_name(person)), secrets.get(secret_name(env, person))
    if not client_id or not secret:
        raise PlaidNotConfiguredError(f"Add your Plaid {env.value} keys in Connections first.")
    return Credentials(client_id, secret, env)


ClientFactory = Callable[[Credentials], PlaidClient]


def default_client_factory(transport: httpx.BaseTransport | None = None) -> ClientFactory:
    return lambda creds: PlaidClient(creds, transport)


def user_id(db: Database, person: int = 1) -> str:
    """A random, stable id for Plaid's ``client_user_id``. Contains nothing personal."""
    key = USER_ID_SETTING + _suffix(person)
    existing = planning.get_setting(db, key)
    if existing:
        return str(existing)
    new = f"pyggy-{uuid.uuid4().hex}"
    planning.set_setting(db, key, new)
    return new


def test_keys(make_client: ClientFactory, creds: Credentials) -> None:
    """Creating a link token is free and fails fast on bad keys."""
    with make_client(creds) as client:
        client.create_link_token("pyggy-key-check")


KEYS_SANDBOX_ONLY = (
    "That looks like the Sandbox secret: it only works with test data. Copy the Production "
    "secret from the Keys page on Plaid’s site."
)
KEYS_REFUSED = (
    "Plaid didn’t accept these keys. Check for missing characters. The secret may be the Sandbox "
    "one: Pyggy needs the Production secret."
)


def check_production_keys(make_client: ClientFactory, client_id: str, secret: str) -> str:
    """ "Test and save" on the first-run card: the keys must work with Production. Returns ""
    when they do, otherwise what to say. A secret that only Sandbox accepts is named as such."""
    client_id, secret = client_id.strip(), secret.strip()
    if not client_id or not secret:
        return "Paste both the client ID and the Production secret."
    try:
        test_keys(make_client, Credentials(client_id, secret, Environment.PRODUCTION))
    except (PlaidError, httpx.HTTPError):
        try:
            test_keys(make_client, Credentials(client_id, secret, Environment.SANDBOX))
        except (PlaidError, httpx.HTTPError):
            return KEYS_REFUSED
        return KEYS_SANDBOX_ONLY
    return ""


def save_production_keys(
    db: Database, secrets: SecretStore, client_id: str, secret: str, person: int = 1
) -> None:
    """Keys go only in the OS password store; Pyggy then links real banks (Production)."""
    save_keys(secrets, client_id, secret, Environment.PRODUCTION, person)
    set_environment(db, Environment.PRODUCTION)


def linked_so_far(connections: list[Connection], person: int, env: Environment) -> list[Connection]:
    """ "Linked so far" for one person, from Pyggy's own records. Plaid can't list a person's
    banks from keys alone, so this is the only list there is."""
    return [
        c
        for c in connections
        if c.connector == "plaid"
        and c.person == person
        and (c.environment or "sandbox") == env.value
    ]


def relink_warning(connections: list[Connection], person: int, env: Environment) -> str:
    """Shown before linking: a bank this person already has would use another of their free
    links, and removing a bank doesn't give one back. A broken sign-in is fixed with
    Reconnect (Link's update mode, free)."""
    have = linked_so_far(connections, person, env)
    if not have:
        return ""
    names = ", ".join(sorted({c.institution for c in have}))
    used = len(have) if env is Environment.PRODUCTION else 0
    text = (
        f"Already linked: {names}. Linking one of these again uses another of the "
        f"{TRIAL_ITEM_LIMIT} free links, and removing a bank doesn’t give one back. "
        "If a sign-in stopped working, use Reconnect instead: it’s free."
    )
    if used:
        text += f" {used} of {TRIAL_ITEM_LIMIT} links used."
    return text


# -- login-slot accounting ----------------------------------------------------------


def production_items_used(db: Database, person: int = 1) -> int:
    """Each person has their own 10 free links. A removed link still counts."""
    counted = int(planning.get_setting(db, ITEMS_CREATED_SETTING + _suffix(person), 0) or 0)
    known = sum(
        1
        for c in account_repo.list_connections(db)
        if c.connector == "plaid"
        and c.environment == Environment.PRODUCTION.value
        and c.person == person
    )
    return max(counted, known)


def linked_institutions(db: Database, env: Environment) -> list[str]:
    return sorted(
        c.institution
        for c in account_repo.list_connections(db)
        if c.connector == "plaid" and c.environment == env.value
    )


# -- linking ----------------------------------------------------------------------


class LinkState(StrEnum):
    PENDING = "pending"
    SUCCESS = "success"
    EXITED = "exited"


@dataclass(frozen=True, slots=True)
class LinkStart:
    link_token: str
    url: str
    update_mode: bool
    person: int = 1  # the keys that started it: the sign-in is stored against them


@dataclass(frozen=True, slots=True)
class LinkStatus:
    state: LinkState
    public_token: str | None = None
    institution_id: str | None = None
    institution_name: str = ""
    message: str = ""


def start_link(
    db: Database,
    secrets: SecretStore,
    make_client: ClientFactory,
    reconnect: Connection | None = None,
    person: int = 1,
) -> LinkStart:
    """Start Hosted Link with ``person``'s keys. With ``reconnect``, update mode for that Item
    (no new slot), always with the keys that made it."""
    if reconnect is not None:
        person = reconnect.person
    env = (
        Environment(reconnect.environment)
        if reconnect and reconnect.environment
        else get_environment(db)
    )
    access_token = None
    if reconnect is not None:
        access_token = secrets.get(token_name(reconnect.id))
        if not access_token:
            raise MissingTokenError(
                "This bank's sign-in isn't on this computer (restored backups don't carry "
                "them). Use Link a bank… to link it again (that uses one Plaid login), then "
                "archive the old accounts on the Accounts tab."
            )
    with make_client(credentials(secrets, env, person)) as client:
        resp = client.create_link_token(user_id(db, person), access_token=access_token)
    url = resp.get("hosted_link_url")
    if not url:
        raise PlaidError(
            0,
            "API_ERROR",
            "NO_HOSTED_LINK",
            "Plaid did not return a Hosted Link URL for these keys.",
        )
    return LinkStart(resp["link_token"], url, reconnect is not None, person)


def check_link(
    db: Database,
    secrets: SecretStore,
    make_client: ClientFactory,
    start: LinkStart,
    env: Environment | None = None,
) -> LinkStatus:
    """Poll /link/token/get. A session is done when it has results, an exit or a finish time."""
    with make_client(credentials(secrets, env or get_environment(db), start.person)) as client:
        resp = client.get_link_token(start.link_token)
    return parse_link_status(resp, start.update_mode)


def parse_link_status(resp: dict[str, Any], update_mode: bool) -> LinkStatus:
    for session in resp.get("link_sessions") or []:
        results = (session.get("results") or {}).get("item_add_results") or []
        if results:
            first = results[0]
            inst = first.get("institution") or {}
            return LinkStatus(
                LinkState.SUCCESS,
                first.get("public_token"),
                inst.get("institution_id"),
                inst.get("name") or "",
            )
        success = session.get("on_success") or {}
        if success.get("public_token"):
            inst = (success.get("metadata") or {}).get("institution") or {}
            return LinkStatus(
                LinkState.SUCCESS,
                success["public_token"],
                inst.get("institution_id"),
                inst.get("name") or "",
            )
        exit_info = session.get("exit") or session.get("on_exit")
        if exit_info:
            err = exit_info.get("error") or {}
            msg = (
                err.get("display_message")
                or err.get("error_message")
                or "The bank sign-in was closed before finishing."
            )
            return LinkStatus(LinkState.EXITED, message=str(msg))
        if session.get("finished_at"):
            if update_mode:
                return LinkStatus(LinkState.SUCCESS, message="Reconnected.")
            return LinkStatus(LinkState.EXITED, message="The sign-in finished without a bank.")
    return LinkStatus(LinkState.PENDING)


def complete_new_link(
    db: Database,
    secrets: SecretStore,
    make_client: ClientFactory,
    status: LinkStatus,
    env: Environment | None = None,
    person: int = 1,
) -> Connection:
    """Exchange the public token with ``person``'s keys, keep the access token in the
    keychain, and record the slot against that person."""
    if status.state is not LinkState.SUCCESS or not status.public_token:
        raise ValueError("link did not succeed")
    env = env or get_environment(db)
    with make_client(credentials(secrets, env, person)) as client:
        resp = client.exchange_public_token(status.public_token)
    item_id = str(resp["item_id"])
    connection = Connection(
        id=f"plaid-{item_id}",
        connector="plaid",
        institution=status.institution_name or "Bank",
        external_id=item_id,
        environment=env.value,
        person=person,
    )
    secrets.set(token_name(connection.id), str(resp["access_token"]))
    with db.transaction():
        counter = ITEMS_CREATED_SETTING + _suffix(person)
        counted = int(planning.get_setting(db, counter, 0) or 0)
        is_new = account_repo.get_connection(db, connection.id) is None
        account_repo.upsert_connection(db, connection)
        if env is Environment.PRODUCTION and is_new:
            used = max(counted + 1, production_items_used(db, person))
            planning.set_setting(db, counter, used)
    return account_repo.get_connection(db, connection.id) or connection


def link_sandbox_test_bank(
    db: Database,
    secrets: SecretStore,
    make_client: ClientFactory,
    person: int = 1,
) -> Connection:
    """Sandbox only: link Plaid's fake 'First Platypus Bank' without a browser."""
    creds = credentials(secrets, Environment.SANDBOX, person)
    with make_client(creds) as client:
        public = client.sandbox_public_token()["public_token"]
    status = LinkStatus(LinkState.SUCCESS, public, "ins_109508", "First Platypus Bank (Sandbox)")
    return complete_new_link(db, secrets, make_client, status, Environment.SANDBOX, person)


def mark_reconnected(db: Database, connection_id: str) -> None:
    account_repo.set_connection_status(db, connection_id, "ok")


# -- syncing --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SyncOutcome:
    connection: Connection
    summary: SyncSummary | None = None
    error: str | None = None
    needs_reauth: bool = False


def sync_connection(
    db: Database,
    secrets: SecretStore,
    make_client: ClientFactory,
    connection: Connection,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> SyncOutcome:
    env = Environment(connection.environment or Environment.SANDBOX.value)
    run = planning.start_sync_run(db, "plaid", connection.id)
    try:
        creds = credentials(secrets, env, connection.person)  # never another person's keys
        missing_detail = db.execute(
            "SELECT 1 FROM investment_transactions t JOIN accounts a ON a.id = t.account_id "
            "WHERE a.connection_id = ? AND t.subtype = '' LIMIT 1",
            (connection.id,),
        ).fetchone()
        connector = PlaidConnector(
            lambda _env: make_client(creds),
            secrets,
            now,
            full_investment_history=missing_detail is not None,
        )
        result = connector.fetch(connection)
        summary = store_result(db, result, "plaid")
    except PlaidError as exc:
        status = "needs_reauth" if exc.needs_reauth else "error"
        account_repo.set_connection_status(db, connection.id, status)
        planning.finish_sync_run(db, run, "error", str(exc))
        return SyncOutcome(connection, error=exc.user_message, needs_reauth=exc.needs_reauth)
    except (PlaidNotConfiguredError, MissingTokenError) as exc:
        account_repo.set_connection_status(db, connection.id, "error")
        planning.finish_sync_run(db, run, "error", str(exc))
        return SyncOutcome(connection, error=str(exc))
    planning.finish_sync_run(db, run, "ok", f"{summary.transactions} transactions")
    record_history(db, connection.id, result.history)
    return SyncOutcome(connection, summary)


HISTORY_SETTING = "plaid_history"
HISTORY_DONE = "HISTORICAL_UPDATE_COMPLETE"


def record_history(db: Database, connection_id: str, status: str) -> None:
    """How far Plaid has got sending a bank's history (it arrives over minutes to hours)."""
    if not status:
        return
    seen = dict(planning.get_setting(db, HISTORY_SETTING, {}) or {})
    seen[connection_id] = status
    planning.set_setting(db, HISTORY_SETTING, seen)


def history_loading(db: Database) -> list[str]:
    """Banks whose history Plaid is still sending: Pyggy checks again every few minutes."""
    seen = planning.get_setting(db, HISTORY_SETTING, {}) or {}
    return sorted(
        {
            c.institution or "A bank"
            for c in account_repo.list_connections(db)
            if c.connector == "plaid" and seen.get(c.id) and seen[c.id] != HISTORY_DONE
        }
    )


def sync_all(
    db: Database,
    secrets: SecretStore,
    make_client: ClientFactory,
) -> list[SyncOutcome]:
    """Sync every Plaid connection, one after another. One failure doesn't stop the rest
    (so if one person's Plaid account fails, the other keeps syncing)."""
    from pyggy.services import joint

    outcomes = [
        sync_connection(db, secrets, make_client, c)
        for c in account_repo.list_connections(db)
        if c.connector == "plaid" and c.status != "disconnected"
    ]
    joint.find_pairs(db)  # both people linked the same account? ask, count one copy
    return outcomes
