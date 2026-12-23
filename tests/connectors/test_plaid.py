from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from finance_core.models import AccountType, TaxTreatment
from pyggy.connectors.plaid import mapping
from pyggy.connectors.plaid.client import Environment, PlaidError
from pyggy.services import plaid as svc
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import ledger, planning, snapshots
from pyggy.storage.secrets import TOKEN_PREFIX, MemorySecretStore

from .fake_plaid import FakePlaid

NOW = datetime(2026, 12, 21, 18, tzinfo=UTC)


@pytest.fixture
def fake():
    return FakePlaid()


@pytest.fixture
def secrets():
    store = MemorySecretStore()
    svc.save_keys(store, "client-id-x", "sandbox-secret-x", Environment.SANDBOX)
    return store


@pytest.fixture
def make_client(fake):
    return svc.default_client_factory(fake.transport())


def test_client_sends_auth_and_version_and_parses_errors(fake, make_client, secrets):
    creds = svc.credentials(secrets, Environment.SANDBOX)
    fake.errors["/accounts/get"].append(
        {
            "error_type": "ITEM_ERROR",
            "error_code": "ITEM_LOGIN_REQUIRED",
            "error_message": "login required",
            "display_message": "Please sign in again.",
            "request_id": "r1",
        }
    )
    with make_client(creds) as client, pytest.raises(PlaidError) as info:
        client.get_accounts("access-x")
    err = info.value
    assert err.needs_reauth and err.user_message == "Please sign in again." and err.status == 400
    body = fake.bodies["/accounts/get"][0]
    assert body["client_id"] == "client-id-x" and body["secret"] == "sandbox-secret-x"


def test_link_token_requests_24_months_and_hosted_link(fake, make_client, secrets, db):
    start = svc.start_link(db, secrets, make_client)
    assert start.url.startswith("https://") and not start.update_mode
    body = fake.bodies["/link/token/create"][0]
    assert body["transactions"]["days_requested"] == 730
    assert body["products"] == ["transactions"]
    assert body["required_if_supported_products"] == ["investments", "liabilities"]
    assert "hosted_link" in body
    assert body["user"]["client_user_id"].startswith("pyggy-")  # random, nothing personal


def test_update_mode_has_no_products(fake, make_client, secrets, db):
    conn = svc.link_sandbox_test_bank(db, secrets, make_client)
    start = svc.start_link(db, secrets, make_client, reconnect=conn)
    body = fake.bodies["/link/token/create"][-1]
    assert (
        start.update_mode and body["access_token"] == "access-sandbox-fake"
    )  # pyggy: allow-secret-scan
    assert "products" not in body and "transactions" not in body


@pytest.mark.parametrize(
    ("sessions", "update", "state"),
    [
        ([], False, svc.LinkState.PENDING),
        ([{"started_at": "x"}], False, svc.LinkState.PENDING),
        (
            [
                {
                    "results": {
                        "item_add_results": [
                            {
                                "public_token": "p",
                                "institution": {"name": "Bank A", "institution_id": "ins_1"},
                            }
                        ]
                    }
                }
            ],
            False,
            svc.LinkState.SUCCESS,
        ),
        (
            [{"exit": {"error": None, "metadata": {"status": "requires_credentials"}}}],
            False,
            svc.LinkState.EXITED,
        ),
        ([{"finished_at": "2026-12-21T10:00:00Z"}], True, svc.LinkState.SUCCESS),
        ([{"finished_at": "2026-12-21T10:00:00Z"}], False, svc.LinkState.EXITED),
    ],
)
def test_parse_link_status(sessions, update, state):
    status = svc.parse_link_status({"link_sessions": sessions}, update)
    assert status.state is state
    if state is svc.LinkState.SUCCESS and not update:
        assert status.public_token == "p" and status.institution_name == "Bank A"


def test_complete_link_stores_token_in_keychain_and_counts_production(fake, make_client, db):
    store = MemorySecretStore()
    svc.save_keys(store, "cid", "prod-secret", Environment.PRODUCTION)
    svc.set_environment(db, Environment.PRODUCTION)
    status = svc.LinkStatus(svc.LinkState.SUCCESS, "public-x", "ins_1", "Bank A")
    conn = svc.complete_new_link(db, store, make_client, status)
    assert store.get(TOKEN_PREFIX + conn.id) == "access-sandbox-fake"  # pyggy: allow-secret-scan
    assert conn.environment == "production"
    assert svc.production_items_used(db) == 1
    # the token is never written to the database
    dump = "\n".join(str(r) for r in db.execute("SELECT * FROM connections").fetchall())
    assert "access-" not in dump
    # linking the same item again doesn't count twice
    svc.complete_new_link(db, store, make_client, status)
    assert svc.production_items_used(db) == 1
    assert planning.get_setting(db, svc.ITEMS_CREATED_SETTING) == 1


def test_sandbox_items_dont_count(fake, make_client, secrets, db):
    svc.link_sandbox_test_bank(db, secrets, make_client)
    assert svc.production_items_used(db) == 0


def test_full_sync(fake, make_client, secrets, db):
    conn = svc.link_sandbox_test_bank(db, secrets, make_client)
    [outcome] = svc.sync_all(db, secrets, make_client)
    assert outcome.error is None, outcome.error
    accounts = {a.id: a for a in account_repo.list_accounts(db)}
    assert accounts["plaid-ira1"].type is AccountType.RETIREMENT
    assert accounts["plaid-ira1"].tax_treatment is TaxTreatment.ROTH
    assert accounts["plaid-chk1"].name == "Plaid Checking ••0000"
    txns = {t.id: t for t in ledger.list_transactions(db)}
    assert txns["plaid-t1"].amount == Decimal("-4.5")  # sign flipped: money out
    assert txns["plaid-t1"].category == "Coffee"
    assert (
        txns["plaid-t2"].amount == Decimal("2500")
        and txns["plaid-t2"].provider_category == "INCOME_WAGES"
    )
    assert txns["plaid-t3"].pending
    bal = {b.account_id: b.current for b in snapshots.list_balances(db)}
    assert bal["plaid-cc1"] == Decimal("410.25")  # owed, positive
    [holding] = snapshots.latest_holdings(db)
    assert holding.quantity == Decimal("50.5") and holding.cost_basis == Decimal("12000.0")
    assert holding.price_as_of.date() == date(2026, 12, 18)
    inv = snapshots.list_investment_transactions(db)
    assert len(inv) == 3 and inv[0].amount == Decimal("-300.0")  # paged, sign flipped
    saved = account_repo.get_connection(db, conn.id)
    assert saved.sync_cursor == "c2" and saved.status == "ok" and saved.last_synced_at
    assert fake.calls["/accounts/balance/get"] == 0  # never the paid endpoint


def test_second_sync_continues_from_cursor(fake, make_client, secrets, db):
    svc.link_sandbox_test_bank(db, secrets, make_client)
    svc.sync_all(db, secrets, make_client)
    svc.sync_all(db, secrets, make_client)
    assert fake.bodies["/transactions/sync"][-1]["cursor"] == "c2"


def test_mutation_during_pagination_restarts(fake, make_client, secrets, db):
    svc.link_sandbox_test_bank(db, secrets, make_client)
    fake.errors["/transactions/sync"].append(
        {
            "error_type": "TRANSACTIONS_ERROR",
            "error_code": "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
            "error_message": "x",
        }
    )
    [outcome] = svc.sync_all(db, secrets, make_client)
    assert outcome.error is None
    assert len(ledger.list_transactions(db)) == 3


def test_investments_not_ready_is_a_warning(fake, make_client, secrets, db):
    svc.link_sandbox_test_bank(db, secrets, make_client)
    fake.errors["/investments/holdings/get"].append(
        {"error_type": "ITEM_ERROR", "error_code": "PRODUCT_NOT_READY", "error_message": "x"}
    )
    [outcome] = svc.sync_all(db, secrets, make_client)
    assert outcome.error is None
    assert any("still loading" in w for w in outcome.summary.warnings)


def test_login_required_marks_reauth_and_keeps_others(fake, make_client, secrets, db):
    conn = svc.link_sandbox_test_bank(db, secrets, make_client)
    fake.errors["/accounts/get"].append(
        {"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED", "error_message": "x"}
    )
    [outcome] = svc.sync_all(db, secrets, make_client)
    assert outcome.needs_reauth
    assert account_repo.get_connection(db, conn.id).status == "needs_reauth"
    svc.mark_reconnected(db, conn.id)
    assert account_repo.get_connection(db, conn.id).status == "ok"


def test_missing_keys_and_token(make_client, db):
    with pytest.raises(svc.PlaidNotConfiguredError):
        svc.start_link(db, MemorySecretStore(), make_client)


def test_account_type_mapping():
    m = mapping.map_account_type
    assert m("depository", "savings")[1:] == (AccountType.SAVINGS, TaxTreatment.NOT_APPLICABLE)
    assert m("depository", "hsa")[1:] == (AccountType.HSA, TaxTreatment.HSA)
    assert m("investment", "401k")[1:] == (AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED)
    assert m("investment", "brokerage")[1:] == (AccountType.BROKERAGE, TaxTreatment.TAXABLE)
    assert m("loan", "mortgage")[1] is AccountType.MORTGAGE
    assert m("loan", "student")[1] is AccountType.LOAN


def test_non_usd_balance_skipped():
    acct = dict(
        mapping_acct := {
            "account_id": "x",
            "name": "Euro",
            "type": "depository",
            "subtype": "checking",
            "balances": {"current": 5, "iso_currency_code": "EUR"},
        }
    )
    records, balances, warnings = mapping.map_accounts([acct], "Bank", NOW)
    assert records and not balances and "EUR" in warnings[0]
    assert mapping_acct


def test_investment_backfill_window(fake, make_client, secrets, db):
    from dataclasses import replace

    from pyggy.connectors.plaid.connector import PlaidConnector

    conn = svc.link_sandbox_test_bank(db, secrets, make_client)
    creds = svc.credentials(secrets, Environment.SANDBOX)
    old = replace(conn, created_at=NOW - timedelta(days=30), last_synced_at=NOW - timedelta(days=1))
    PlaidConnector(lambda _e: make_client(creds), secrets, lambda: NOW).fetch(old)
    assert fake.bodies["/investments/transactions/get"][-1]["start_date"] == "2026-11-06"
    fresh = replace(conn, created_at=NOW - timedelta(days=2), last_synced_at=NOW)
    PlaidConnector(lambda _e: make_client(creds), secrets, lambda: NOW).fetch(fresh)
    assert fake.bodies["/investments/transactions/get"][-1]["start_date"] == "2024-12-21"
