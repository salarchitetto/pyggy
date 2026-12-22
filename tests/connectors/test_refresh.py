from pyggy.connectors.plaid.client import Environment
from pyggy.context import REAL, AppContext
from pyggy.services import plaid as svc
from pyggy.storage.keys import new_key
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels.refresh import run_refresh

from .fake_plaid import FakePlaid


def _ctx(tmp_path):
    store = MemorySecretStore()
    svc.save_keys(store, "cid", "secret", Environment.SANDBOX)
    return AppContext(REAL, tmp_path / "real.db", new_key(), store, "keychain")


def test_refresh_without_banks_never_calls_plaid(tmp_path):
    fake = FakePlaid()
    result = run_refresh(
        _ctx(tmp_path), sync=True, make_client=svc.default_client_factory(fake.transport())
    )
    assert not result.synced and not fake.calls


def test_refresh_syncs_then_builds_snapshot(tmp_path):
    fake = FakePlaid()
    ctx = _ctx(tmp_path)
    make = svc.default_client_factory(fake.transport())
    with ctx.open_db() as db:
        svc.link_sandbox_test_bank(db, ctx.secrets, make)
    result = run_refresh(ctx, sync=True, make_client=make)
    assert result.synced and result.summary() == "Synced 1 of 1 bank(s)."
    snap = result.snapshot
    assert len(snap.accounts) == 3 and snap.connections[0].account_count == 3
    assert snap.last_sync is not None
    assert snap.connections[0].connection.status == "ok"


def test_refresh_reports_reauth(tmp_path):
    fake = FakePlaid()
    ctx = _ctx(tmp_path)
    make = svc.default_client_factory(fake.transport())
    with ctx.open_db() as db:
        svc.link_sandbox_test_bank(db, ctx.secrets, make)
    fake.errors["/accounts/get"].append(
        {"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED", "error_message": "x"}
    )
    result = run_refresh(ctx, sync=True, make_client=make)
    assert "needs reconnecting: First Platypus Bank (Sandbox)" in result.summary()


def test_refresh_updates_market_data_but_never_calls_rentcast(tmp_path):
    from decimal import Decimal

    import httpx

    from finance_core.models import Account, AccountType, Holding, Security
    from pyggy.storage.repos import accounts as account_repo
    from pyggy.storage.repos import snapshots
    from pyggy.storage.secrets import FRED_KEY, RENTCAST_KEY, TIINGO_KEY

    ctx = _ctx(tmp_path)
    for key in (TIINGO_KEY, FRED_KEY, RENTCAST_KEY):
        ctx.secrets.set(key, "k")
    with ctx.open_db() as db:
        account_repo.upsert_account(db, Account("b", "B", AccountType.BROKERAGE))
        snapshots.upsert_securities(db, [Security("s", "VTI", "VTI", "etf")])
        from datetime import UTC, datetime

        t = datetime(2026, 12, 1, tzinfo=UTC)
        snapshots.append_holdings(db, [Holding("b", "s", Decimal(1), Decimal(1), t, None, t)], "x")
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        if "tiingo" in request.url.host:
            return httpx.Response(200, json=[{"date": "2026-12-18", "close": 300}])
        return httpx.Response(200, json={"observations": [{"date": "2026-12-18", "value": "6.2"}]})

    result = run_refresh(ctx, sync=True, market_transport=httpx.MockTransport(handler))
    assert sorted(set(hosts)) == ["api.stlouisfed.org", "api.tiingo.com"]
    assert result.snapshot.market.mortgage_rate.percent == Decimal("6.2")
    assert result.snapshot.market.rentcast.used == 0
