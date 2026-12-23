"""What each account is, and whose (canvas "First run and states"). Made-up Sandbox-style
data only: one bank with a checking account, a card and a mortgage; missing, general and
unknown subtypes; a joint account linked by both people; "I'm not sure"; a choice that
survives a sync; accounts saved before Pyggy asked."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from finance_core.ledger.transfers import kinds_for_pair
from finance_core.models import (
    Account,
    AccountKind,
    AccountType,
    Owner,
    TaxTreatment,
    TxnKind,
    kind_for_type,
)
from pyggy.connectors.plaid import mapping
from pyggy.connectors.plaid.client import Environment
from pyggy.context import REAL, AppContext
from pyggy.services import account_types, joint
from pyggy.services import people as people_service
from pyggy.services import plaid as svc
from pyggy.services import property as property_service
from pyggy.storage import migrations
from pyggy.storage.db import connect
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels import account_types as vm
from pyggy.viewmodels.refresh import run_refresh
from pyggy.viewmodels.snapshot import build_app_snapshot

from .fake_plaid import FakePlaid

SANDBOX = Environment.SANDBOX
NOW = datetime(2026, 12, 21, 18, tzinfo=UTC)
K = AccountKind


def acct(aid, name, ptype, sub, current, mask="0000"):
    return {
        "account_id": aid,
        "name": name,
        "mask": mask,
        "type": ptype,
        "subtype": sub,
        "balances": {"current": current, "iso_currency_code": "USD"},
    }


# One made-up bank: checking, a card (sent with a negative balance, as some banks do) and a
# mortgage, plus accounts whose subtype is missing, general or unknown.
BANK = [
    acct("chk", "Everyday Checking", "depository", "checking", 4200.0),
    acct("card", "Rewards Card", "credit", "credit card", -1250.0, "1111"),
    acct("mort", "Home Loan", "loan", "mortgage", 310000.0, "2222"),
    acct("nosub", "Mortgage Account", "depository", None, 900.0, "3333"),  # name isn't enough
    acct("gen", "Loan", "loan", "loan", 5000.0, "4444"),  # general: which kind?
    acct("odd", "Money Pot", "other", "fancy pot", 700.0, "5555"),  # unknown
]


class OneBank(FakePlaid):
    def __init__(self, accounts):
        super().__init__()
        self.accounts = accounts

    def r_accounts_get(self, body):
        return {"accounts": copy.deepcopy(self.accounts), "item": {"item_id": "item123"}}

    def r_transactions_sync(self, body):
        return {
            "added": [],
            "modified": [],
            "removed": [],
            "next_cursor": "c1",
            "has_more": False,
            "transactions_update_status": "HISTORICAL_UPDATE_COMPLETE",
        }

    def r_investments_holdings_get(self, body):
        return {"holdings": [], "securities": []}

    def r_investments_transactions_get(self, body):
        return {"investment_transactions": [], "total_investment_transactions": 0, "securities": []}


@pytest.fixture
def ctx(tmp_path):
    store = MemorySecretStore()
    svc.save_keys(store, "cid-1", "secret-1", SANDBOX)
    return AppContext(REAL, tmp_path / "real.db", new_key(), store, "keychain")


def linked(ctx, fake):
    make = svc.default_client_factory(fake.transport())
    with ctx.open_db() as db:
        svc.link_sandbox_test_bank(db, ctx.secrets, make)
    return make


def rows(snap):
    return {r.account.id.removeprefix("plaid-"): r for r in snap.answer_rows}


# -- the one table --------------------------------------------------------------------------
def test_specific_subtypes_fill_in_one_choice():
    s = mapping.suggest_kind
    assert s("depository", "checking") is K.CHECKING
    assert s("depository", "money market") is K.SAVINGS
    assert s("credit", "credit card") is K.CREDIT_CARD
    assert s("loan", "mortgage") is K.MORTGAGE
    assert s("loan", "home equity") is K.HOME_EQUITY
    assert s("loan", "auto") is K.CAR_LOAN
    assert s("loan", "student") is K.STUDENT_LOAN
    assert s("investment", "401k") is K.WORKPLACE
    assert s("investment", "roth") is K.ROTH_IRA
    assert s("investment", "ira") is K.TRADITIONAL_IRA
    assert s("investment", "529") is K.COLLEGE_529
    assert s("Investment", " Roth  401K ") is K.WORKPLACE  # Plaid's spelling may vary
    assert mapping.map_account_type("investment", "roth 401k")[2] is TaxTreatment.ROTH


@pytest.mark.parametrize(
    ("ptype", "sub"),
    [
        ("depository", None),  # missing
        ("depository", ""),
        ("loan", "loan"),  # general
        ("loan", None),
        ("loan", "other"),
        ("credit", None),
        ("investment", "other"),
        ("investment", "retirement"),  # which kind of retirement account?
        ("depository", "cash management"),  # not one choice
        ("other", "fancy pot"),  # unknown
        (None, None),
    ],
)
def test_missing_general_and_unknown_subtypes_ask(ptype, sub):
    assert mapping.suggest_kind(ptype, sub) is None


def test_every_mapped_choice_is_on_the_menu():
    menu = {k for _g, items in vm.TYPE_GROUPS for k, _n, _d in items}
    assert set(mapping.PLAID_KINDS.values()) <= menu
    assert {k for _g, items in vm.TYPE_GROUPS for k, *_ in items} | {
        K.PROPERTY,
        K.VEHICLE,
        K.RSU,
    } == set(AccountKind)


def test_the_names_and_balance_never_decide():
    records, _b, _w = mapping.map_accounts(
        [
            acct("a", "Mortgage", "depository", None, -310000.0),
            acct("b", "My 401(k)", "investment", None, 9.0),
        ],
        "Big Bank",
        NOW,
    )
    assert [r.account.kind for r in records] == [None, None]
    assert all(r.account.type is AccountType.OTHER_ASSET for r in records)


# -- one bank: checking, card, mortgage, and the ones Pyggy can't fill in -------------------
def test_one_bank_prefills_what_it_can_and_asks_the_rest(ctx):
    fake = OneBank(BANK)
    make = linked(ctx, fake)
    snap = run_refresh(ctx, sync=True, make_client=make).snapshot
    r = rows(snap)
    assert r["chk"].account.kind is K.CHECKING
    assert r["card"].account.kind is K.CREDIT_CARD
    assert r["mort"].account.kind is K.MORTGAGE
    assert r["nosub"].account.kind is None and r["gen"].account.kind is None
    assert r["odd"].account.kind is None
    assert r["gen"].ask == "What kind of loan is it?"
    assert "didn’t say" in r["nosub"].ask
    assert "calls it “fancy pot”" in r["odd"].ask
    # every account is new, so every one is asked about
    assert {x.reason for x in snap.answer_rows} == {"new"}
    # Plaid's type and subtype are kept exactly as sent
    with ctx.open_db() as db:
        states = acc_repo.type_states(db)
    assert (states["plaid-card"].plaid_type, states["plaid-card"].plaid_subtype) == (
        "credit",
        "credit card",
    )
    # Not counted until known: the unknown ones. The general loan counts as owed meanwhile.
    assert snap.left_out == {"plaid-nosub": "type", "plaid-odd": "type"}
    # The card came with a minus sign: owed money is subtracted once, whatever the sign.
    assert snap.net_worth.liabilities == Decimal("1250") + Decimal("310000") + Decimal("5000")
    assert snap.net_worth.total == Decimal("4200") - snap.net_worth.liabilities
    lines = dict(vm.needs_lines(snap.answer_rows))
    assert "Check 6 new accounts" in lines and "2 aren’t counted" in lines["Check 6 new accounts"]


def test_setup_cant_finish_until_every_account_has_an_answer(ctx):
    fake = OneBank(BANK)
    snap = run_refresh(ctx, sync=True, make_client=linked(ctx, fake)).snapshot
    choices = {r.account.id: r.choice for r in snap.answer_rows}
    view = vm.build_check(snap.answer_rows, choices, snap.profile, two=False)
    assert view.left == 3 and view.button == "Choose 3 more" and not view.ok
    assert [v.needs for v in view.rows[:3]] == [True, True, True]  # the ones to choose first
    # "I'm not sure" is an answer: it can finish, and the account isn't counted
    choices["plaid-nosub"] = vm.Choice(K.UNSURE, Owner.PERSON_1, True)
    choices["plaid-gen"] = vm.Choice(K.CAR_LOAN, Owner.PERSON_1, True)
    choices["plaid-odd"] = vm.Choice(K.OTHER_ASSET, Owner.PERSON_1, True)
    view = vm.build_check(snap.answer_rows, choices, snap.profile, two=False)
    assert view.ok and view.button == "Looks right"
    unsure = next(v for v in view.rows if v.account_id == "plaid-nosub")
    assert not unsure.counted and not unsure.count_enabled
    assert view.total == Decimal(4200 + 700 - 1250 - 310000 - 5000)
    assert "Mortgage Account ••3333 isn’t counted" in view.foot


def test_not_sure_is_left_out_of_every_total_and_listed_in_needs_you(ctx):
    fake = OneBank([BANK[0], acct("x", "Pot", "depository", None, 900.0, "9")])
    snap = run_refresh(ctx, sync=True, make_client=linked(ctx, fake)).snapshot
    with ctx.open_db() as db:
        account_types.answer(db, "plaid-chk", K.CHECKING, Owner.PERSON_1)
        account_types.answer(db, "plaid-x", K.UNSURE, Owner.PERSON_1)
        snap = build_app_snapshot(db, datetime.now(UTC), "real")
    assert snap.left_out == {"plaid-x": "type"}
    assert snap.net_worth.total == Decimal("4200")
    assert all(r.account.id != "plaid-x" for r in snap.accounts)
    assert [r.reason for r in snap.account_questions] == ["unsure"]
    titles = [n.title for n in snap.today.needs]
    assert "Say what Pot ••9 is" in titles


def test_a_choice_survives_a_sync_and_a_changed_type_is_asked_not_applied(ctx):
    fake = OneBank(BANK[:1])
    make = linked(ctx, fake)
    run_refresh(ctx, sync=True, make_client=make)
    with ctx.open_db() as db:
        account_types.answer(db, "plaid-chk", K.SAVINGS, Owner.JOINT)  # the person knows best
    run_refresh(ctx, sync=True, make_client=make)  # the bank still says checking
    with ctx.open_db() as db:
        a = acc_repo.get_account(db, "plaid-chk")
        assert (a.kind, a.type, a.owner) == (K.SAVINGS, AccountType.SAVINGS, Owner.JOINT)
        assert account_types.questions(db) == []
    fake.accounts[0]["subtype"] = "money market"  # later, Plaid calls it something else
    snap = run_refresh(ctx, sync=True, make_client=make).snapshot
    with ctx.open_db() as db:
        a = acc_repo.get_account(db, "plaid-chk")
        assert a.kind is K.SAVINGS  # never changed by a sync
        [q] = account_types.questions(db)
    assert q.reason == "changed" and "money market" in q.ask
    assert [r.reason for r in snap.account_questions] == ["changed"]
    assert snap.net_worth.total == Decimal("4200")  # still counted with their choice


def test_a_new_account_at_a_bank_already_linked_is_asked_about(ctx):
    fake = OneBank(BANK[:1])
    make = linked(ctx, fake)
    run_refresh(ctx, sync=True, make_client=make)
    with ctx.open_db() as db:
        account_types.answer(db, "plaid-chk", K.CHECKING, Owner.PERSON_1)
    fake.accounts.append(acct("sav", "Rainy Day", "depository", "savings", 1000.0, "7"))
    snap = run_refresh(ctx, sync=True, make_client=make).snapshot
    assert [(r.account.id, r.reason) for r in snap.account_questions] == [("plaid-sav", "new")]
    assert ("Check a new account: Rainy Day ••7", "Say what it is, and whose.") in [
        (n.title, n.detail) for n in snap.today.needs
    ]


def test_someone_elses_account_isnt_counted_unless_turned_on(ctx):
    fake = OneBank([BANK[0], acct("kid", "Teen Checking", "depository", "checking", 300.0)])
    make = linked(ctx, fake)
    run_refresh(ctx, sync=True, make_client=make)
    with ctx.open_db() as db:
        account_types.answer(db, "plaid-chk", K.CHECKING, Owner.PERSON_1)
        account_types.answer(db, "plaid-kid", K.CHECKING, Owner.SOMEONE_ELSE)
        snap = build_app_snapshot(db, datetime.now(UTC), "real")
        assert snap.left_out == {"plaid-kid": "someone_else"} and not snap.two_people
        assert snap.net_worth.total == Decimal("4200")
        account_types.answer(db, "plaid-kid", K.CHECKING, Owner.SOMEONE_ELSE, counted=True)
        assert build_app_snapshot(db, datetime.now(UTC), "real").net_worth.total == Decimal("4500")


def test_card_payments_and_loan_payments_follow_the_confirmed_type():
    chk = Account("c", "Checking", AccountType.CHECKING, kind=K.CHECKING)
    card = Account("k", "Card", AccountType.CREDIT_CARD, kind=K.CREDIT_CARD)
    owed = Account("o", "Something I owe", AccountType.OTHER_LIABILITY, kind=K.OTHER_LIABILITY)
    sav = Account("s", "Savings", AccountType.SAVINGS, kind=K.SAVINGS)
    assert kinds_for_pair(chk, card) == (TxnKind.CARD_PAYMENT, TxnKind.CARD_PAYMENT)
    assert kinds_for_pair(chk, sav) == (TxnKind.INTERNAL_TRANSFER, TxnKind.INTERNAL_TRANSFER)
    assert kinds_for_pair(chk, owed)[0] is TxnKind.LOAN_PAYMENT


def test_workplace_plan_comes_from_the_answer_not_the_name():
    named = Account("a", "My 401(k)", AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED)
    told = Account("b", "Plan", AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED, kind=K.WORKPLACE)
    assert not named.is_workplace_plan and told.is_workplace_plan


def test_a_roth_401k_stays_roth_when_they_keep_the_choice(ctx):
    fake = OneBank([acct("r", "Plan", "investment", "roth 401k", 100.0)])
    make = linked(ctx, fake)
    run_refresh(ctx, sync=True, make_client=make)
    with ctx.open_db() as db:
        a = account_types.answer(db, "plaid-r", K.WORKPLACE, Owner.PERSON_1)
        assert a.tax_treatment is TaxTreatment.ROTH
        a = account_types.answer(db, "plaid-r", K.TRADITIONAL_IRA, Owner.PERSON_1)
        assert a.tax_treatment is TaxTreatment.TAX_DEFERRED


def test_a_mortgage_is_matched_to_a_home(ctx):
    fake = OneBank(BANK[:3])
    make = linked(ctx, fake)
    run_refresh(ctx, sync=True, make_client=make)
    with ctx.open_db() as db:
        home = property_service.add_property(
            db, {"name": "Maple St", "own_value": "450000", "loan": {"balance": "300000"}}
        )
        by_hand = property_service.list_properties(db)[0]["loan_account_id"]
        property_service.match_mortgage(db, "plaid-mort", home)
        assert property_service.mortgage_home(db, "plaid-mort") == home
        assert acc_repo.get_account(db, by_hand).archived  # the loan counts once
        snap = build_app_snapshot(db, datetime.now(UTC), "real")
    item = snap.owned.items[0]
    assert item.prop.loan.balance == Decimal("310000")
    assert snap.mortgage_homes == {"plaid-mort": home}


# -- a joint account linked by both people ---------------------------------------------------
class TwoPeople(OneBank):
    def r_item_public_token_exchange(self, body):
        self.items = getattr(self, "items", 0) + 1
        return {
            "access_token": f"access-sandbox-{self.items}",
            "item_id": f"item{self.items}",
        }  # pyggy: allow-secret-scan

    def r_accounts_get(self, body):
        n = str(body.get("access_token", "")).rsplit("-", 1)[-1]
        accounts = copy.deepcopy(self.accounts)
        for a in accounts:
            a["account_id"] = f"{a['account_id']}-{n}"
        return {"accounts": accounts, "item": {"item_id": f"item{n}"}}


def test_a_joint_account_linked_by_both_people_counts_once(tmp_path):
    store = MemorySecretStore()
    svc.save_keys(store, "cid-1", "secret-1", SANDBOX)
    svc.save_keys(store, "cid-2", "secret-2", SANDBOX, person=2)
    ctx = AppContext(REAL, tmp_path / "real.db", new_key(), store, "keychain")
    fake = TwoPeople([acct("joint", "Shared Checking", "depository", "checking", 2000.0)])
    make = svc.default_client_factory(fake.transport())
    with ctx.open_db() as db:
        people_service.set_name(db, 2, "Sam")
        svc.link_sandbox_test_bank(db, ctx.secrets, make, person=1)
        svc.link_sandbox_test_bank(db, ctx.secrets, make, person=2)
    snap = run_refresh(ctx, sync=True, make_client=make).snapshot
    owners = {r.account.id: r.account.owner for r in snap.answer_rows}
    # the owner starts as the person whose keys linked it
    assert owners == {"plaid-joint-1": Owner.PERSON_1, "plaid-joint-2": Owner.PERSON_2}
    assert snap.net_worth.total == Decimal("2000")  # one copy counts while waiting
    choices = {r.account.id: r.choice for r in snap.answer_rows}
    check = vm.build_check(snap.answer_rows, choices, snap.profile, two=True)
    assert check.total == Decimal("2000")  # setup's "Together so far" too
    waiting = next(v for v in check.rows if v.account_id == "plaid-joint-2")
    assert not waiting.counted and "joint" in waiting.ask
    with ctx.open_db() as db:
        [pair] = [p for p in joint.pairs(db) if p.answer is None]
        joint.answer(db, pair.a, pair.b, True)
        for aid in ("plaid-joint-1", "plaid-joint-2"):
            account_types.answer(db, aid, K.CHECKING, Owner.JOINT)
    after = run_refresh(ctx, sync=True, make_client=make)
    assert after.snapshot.net_worth.total == Decimal("2000")  # Together: once
    one, two = after.by_person[1], after.by_person[2]
    assert one.net_worth.total + two.net_worth.total == Decimal("2000")


# -- accounts saved before Pyggy asked -------------------------------------------------------
def _v6(path, key, rows_sql):
    real = migrations.MIGRATIONS
    import pyggy.storage.db as dbmod

    migrations.MIGRATIONS = tuple(m for m in real if m.version <= 6)
    migrations.LATEST_VERSION = dbmod.LATEST_VERSION = 6
    try:
        db = connect(path, key)
        db.execute(
            "INSERT INTO connections (id, connector, institution, created_at) "
            "VALUES ('plaid-item', 'plaid', 'Made-up Bank', '2026-01-01T00:00:00+00:00')"
        )
        for row in rows_sql:
            db.execute(
                "INSERT INTO accounts (id, name, type, tax_treatment, owner, is_manual, "
                "connection_id, created_at) VALUES (?, ?, ?, ?, 'person1', ?, ?, "
                "'2026-01-01T00:00:00+00:00')",
                row,
            )
        db.close()
    finally:
        migrations.MIGRATIONS = real
        migrations.LATEST_VERSION = dbmod.LATEST_VERSION = real[-1].version


def test_existing_accounts_keep_a_specific_type_and_ask_about_the_rest(tmp_path):
    path, key = tmp_path / "old.db", new_key()
    _v6(
        path,
        key,
        [
            ("plaid-chk", "Checking", "checking", "n/a", 0, "plaid-item"),
            ("plaid-k", "Plan", "retirement", "tax_deferred", 0, "plaid-item"),
            ("plaid-l", "Loan", "loan", "n/a", 0, "plaid-item"),
            ("plaid-o", "Thing", "other_asset", "n/a", 0, "plaid-item"),
            ("plaid-b", "Brokerage", "brokerage", "taxable", 0, "plaid-item"),
            ("manual-h", "Home", "property", "n/a", 1, None),
            ("manual-o", "Art", "other_asset", "n/a", 1, None),
        ],
    )
    db = connect(path, key)
    try:
        assert list(tmp_path.glob("old.db.before-v*"))  # backed up first
        kinds = {a.id: a.kind for a in acc_repo.list_accounts(db)}
        assert kinds == {
            "plaid-chk": K.CHECKING,
            "plaid-k": None,  # a 401(k) or an IRA? ask
            "plaid-l": None,  # which kind of loan? ask
            "plaid-o": None,  # Pyggy's old guess for an unknown bank type: ask
            "plaid-b": K.BROKERAGE,
            "manual-h": K.PROPERTY,
            "manual-o": K.OTHER_ASSET,  # typed in by the person
        }
        asked = {q.account.id for q in account_types.questions(db)}
        assert asked == {"plaid-k", "plaid-l", "plaid-o"}
        # still counted while they choose, when it's known which side it's on
        assert account_types.not_counted(acc_repo.list_accounts(db)) == {"plaid-o": "type"}
        # the first sync after: a kept type that Plaid agrees with needs nothing
        db.execute(
            "UPDATE accounts SET plaid_type = 'depository', plaid_subtype = 'checking' "
            "WHERE id = 'plaid-chk'"
        )
        db.execute(
            "UPDATE accounts SET plaid_type = 'investment', plaid_subtype = 'other' "
            "WHERE id = 'plaid-b'"
        )  # Plaid never said brokerage: the old type was a guess, so check it
        account_types.check_after_sync(db, ["plaid-chk", "plaid-b"])
        reasons = {q.account.id: q.reason for q in account_types.questions(db)}
        assert "plaid-chk" not in reasons and reasons["plaid-b"] == "changed"
    finally:
        db.close()


@pytest.mark.parametrize("account_type", list(AccountType))
@pytest.mark.parametrize("tax", list(TaxTreatment))
def test_the_migration_keeps_exactly_what_kind_for_type_keeps(tmp_path, account_type, tax):
    path, key = tmp_path / "m.db", new_key()
    _v6(path, key, [("manual-x", "X", account_type.value, tax.value, 1, None)])
    db = connect(path, key)
    try:
        [a] = acc_repo.list_accounts(db)
        assert a.kind == kind_for_type(account_type, tax)
    finally:
        db.close()
