"""Set up with one person, with two, and with a second person added later. All end with the
right owners and totals; closing partway keeps both people's keys and links."""

import copy

from finance_core.models import Owner
from pyggy.connectors.plaid.client import Environment
from pyggy.context import REAL, AppContext
from pyggy.services import joint
from pyggy.services import people as people_service
from pyggy.services import plaid as svc
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels.refresh import run_refresh

from .fake_plaid import ACCOUNTS, FakePlaid

SANDBOX = Environment.SANDBOX


class TwoItemPlaid(FakePlaid):
    """Each sign-in is its own Item with its own account ids, like real Plaid. Person 2's
    keys link a bank with a joint checking account (same ending and balance)."""

    def __init__(self) -> None:
        super().__init__()
        self.items = 0
        self.keys_used: list[str] = []

    def handler(self, request):  # remember whose keys made each call
        import json

        body = json.loads(request.content or b"{}")
        self.keys_used.append(str(body.get("client_id", "")))
        return super().handler(request)

    def r_item_public_token_exchange(self, body):
        self.items += 1
        n = self.items
        return {
            "access_token": f"access-sandbox-{n}",
            "item_id": f"item{n}",
        }  # pyggy: allow-secret-scan

    def _n(self, body) -> str:
        return str(body.get("access_token", "")).rsplit("-", 1)[-1]

    def r_accounts_get(self, body):
        n = self._n(body)
        accounts = copy.deepcopy(ACCOUNTS if n == "1" else ACCOUNTS[:1])  # person 2: checking
        for a in accounts:
            a["account_id"] = f"{a['account_id']}-{n}"
        return {"accounts": accounts, "item": {"item_id": f"item{n}"}}

    def r_transactions_sync(self, body):
        page = copy.deepcopy(super().r_transactions_sync(body))
        n = self._n(body)
        for t in page["added"]:
            t["account_id"] = f"{t['account_id']}-{n}"
            t["transaction_id"] = f"{t['transaction_id']}-{n}"
        if n != "1":
            page["added"] = [t for t in page["added"] if t["account_id"].startswith("chk1")]
        return page

    def r_investments_holdings_get(self, body):
        return {"holdings": [], "securities": []}

    def r_investments_transactions_get(self, body):
        return {"investment_transactions": [], "total_investment_transactions": 0, "securities": []}


def _ctx(tmp_path, store):
    return AppContext(REAL, tmp_path / "real.db", new_key(), store, "keychain")


def test_one_person(tmp_path):
    store = MemorySecretStore()
    svc.save_keys(store, "cid-1", "secret-1", SANDBOX)
    ctx, fake = _ctx(tmp_path, store), TwoItemPlaid()
    make = svc.default_client_factory(fake.transport())
    with ctx.open_db() as db:
        svc.link_sandbox_test_bank(db, ctx.secrets, make)
    result = run_refresh(ctx, sync=True, make_client=make)
    owners = {r.account.owner for r in result.snapshot.accounts}
    assert owners == {Owner.PERSON_1} and not result.by_person
    assert set(fake.keys_used) == {"cid-1"}


def test_two_people_and_closing_partway_keeps_keys_and_links(tmp_path):
    store = MemorySecretStore()
    svc.save_keys(store, "cid-1", "secret-1", SANDBOX)
    svc.save_keys(store, "cid-2", "secret-2", SANDBOX, person=2)
    ctx, fake = _ctx(tmp_path, store), TwoItemPlaid()
    make = svc.default_client_factory(fake.transport())
    with ctx.open_db() as db:
        people_service.set_name(db, 2, "Sam")
        svc.link_sandbox_test_bank(db, ctx.secrets, make, person=1)
        svc.link_sandbox_test_bank(db, ctx.secrets, make, person=2)
    # "closing Pyggy partway": a fresh context on the same file and the same keychain
    ctx2 = AppContext(REAL, ctx.db_path, ctx.key, store, "keychain")
    assert svc.has_keys(store, SANDBOX, 1) and svc.has_keys(store, SANDBOX, 2)
    with ctx2.open_db() as db:
        conns = acc_repo.list_connections(db)
        assert sorted(c.person for c in conns) == [1, 2]
    result = run_refresh(ctx2, sync=True, make_client=make)
    snap = result.snapshot
    with ctx2.open_db() as db:
        owners = {a.owner for a in acc_repo.list_accounts(db)}
    assert Owner.PERSON_2 in owners  # person 2's sign-in made person 2's accounts
    assert list(snap.left_out.values()) == ["waiting"]  # their joint copy waits, not counted
    assert snap.links_by_person == {1: 0, 2: 0}  # sandbox links don't use free slots
    # every call for person 2's Item used person 2's keys
    assert "cid-2" in fake.keys_used and "cid-1" in fake.keys_used
    # the joint checking: asked, one copy counts until answered
    with ctx2.open_db() as db:
        pending = [p for p in joint.pairs(db) if p.answer is None]
        assert len(pending) == 1
        joint.answer(db, pending[0].a, pending[0].b, True)
    after = run_refresh(ctx2, sync=False, make_client=make)
    one, two = after.by_person[1], after.by_person[2]
    assert one.net_worth.total + two.net_worth.total == after.snapshot.net_worth.total


def test_second_person_added_later(tmp_path):
    store = MemorySecretStore()
    svc.save_keys(store, "cid-1", "secret-1", SANDBOX)
    ctx, fake = _ctx(tmp_path, store), TwoItemPlaid()
    make = svc.default_client_factory(fake.transport())
    with ctx.open_db() as db:
        svc.link_sandbox_test_bank(db, ctx.secrets, make)
    first = run_refresh(ctx, sync=True, make_client=make)
    mine_before = {r.account.id for r in first.snapshot.accounts}
    # later, from Connections: keys, link, check (nothing else starts over)
    svc.save_keys(store, "cid-2", "secret-2", SANDBOX, person=2)
    with ctx.open_db() as db:
        people_service.set_name(db, 2, "Sam")
        svc.link_sandbox_test_bank(db, ctx.secrets, make, person=2)
    later = run_refresh(ctx, sync=True, make_client=make)
    owners = {r.account.id: r.account.owner for r in later.snapshot.accounts}
    assert all(owners[i] is Owner.PERSON_1 for i in mine_before if i in owners)
    assert later.by_person and set(later.names) == {1, 2}
    total = later.snapshot.net_worth.total
    assert later.by_person[1].net_worth.total + later.by_person[2].net_worth.total == total
