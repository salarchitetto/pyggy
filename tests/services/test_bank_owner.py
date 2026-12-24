"""Connections' "Whose": one bank's accounts belong to one person, and new ones follow.
Made-up banks and accounts only."""

from datetime import UTC, datetime, timedelta

import pytest

from finance_core.models import Owner
from pyggy.connectors.base import ConnectorResult
from pyggy.connectors.plaid import mapping
from pyggy.services import account_types
from pyggy.services.sync import store_result
from pyggy.storage.db import connect
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos.accounts import Connection


def _acct(aid, name, sub="checking"):
    return {
        "account_id": aid,
        "name": name,
        "mask": aid[-2:],
        "type": "depository",
        "subtype": sub,
        "balances": {"current": 100.0, "iso_currency_code": "USD"},
    }


def _sync(db, conn_id, accounts, person=1):
    now = datetime.now(UTC) - timedelta(minutes=5)
    conn = Connection(conn_id, "plaid", "Made-up Bank", environment="production", person=person)
    acc_repo.upsert_connection(db, conn)
    records, balances, _w = mapping.map_accounts(accounts, "Made-up Bank", now)
    store_result(db, ConnectorResult(conn, now, tuple(records), tuple(balances)), "plaid")


@pytest.fixture
def db(tmp_path):
    with connect(tmp_path / "t.db", new_key()) as d:
        yield d


def _owners(db, conn_id):
    return dict(acc_repo.owners_at(db, conn_id))


def test_bank_owner_is_the_one_owner_its_accounts_share():
    assert account_types.bank_owner([Owner.PERSON_2, Owner.PERSON_2]) is Owner.PERSON_2
    assert account_types.bank_owner([Owner.PERSON_1, Owner.SOMEONE_ELSE]) is Owner.PERSON_1
    assert account_types.bank_owner([Owner.PERSON_1, Owner.JOINT]) is None  # mixed
    assert account_types.bank_owner([]) is None


def test_setting_a_bank_changes_its_accounts_but_not_someone_elses(db):
    _sync(db, "b1", [_acct("a01", "Checking"), _acct("a02", "Savings", "savings")])
    _sync(db, "b2", [_acct("c03", "Other bank checking")])
    acc_repo.set_owner(db, "plaid-a02", Owner.SOMEONE_ELSE.value)
    changed = account_types.set_bank_owner(db, "b1", Owner.PERSON_2)
    assert changed == 1
    assert _owners(db, "b1") == {"plaid-a01": Owner.PERSON_2, "plaid-a02": Owner.SOMEONE_ELSE}
    assert _owners(db, "b2") == {"plaid-c03": Owner.PERSON_1}  # other banks untouched
    assert account_types.set_bank_owner(db, "b1", Owner.PERSON_2) == 0  # nothing left to do


def test_a_bank_is_never_someone_elses_as_a_whole(db):
    _sync(db, "b1", [_acct("a01", "Checking")])
    with pytest.raises(ValueError):
        account_types.set_bank_owner(db, "b1", Owner.SOMEONE_ELSE)


def test_new_accounts_follow_the_bank_and_a_sync_keeps_the_choice(db):
    _sync(db, "b1", [_acct("a01", "Checking")])  # linked with person 1's keys
    account_types.set_bank_owner(db, "b1", Owner.PERSON_2)
    _sync(db, "b1", [_acct("a01", "Checking"), _acct("a04", "New savings", "savings")])
    assert _owners(db, "b1") == {"plaid-a01": Owner.PERSON_2, "plaid-a04": Owner.PERSON_2}


def test_joint_banks_get_joint_new_accounts(db):
    _sync(db, "b1", [_acct("a01", "Checking")])
    account_types.set_bank_owner(db, "b1", Owner.JOINT)
    _sync(db, "b1", [_acct("a01", "Checking"), _acct("a05", "Bills", "savings")])
    assert set(_owners(db, "b1").values()) == {Owner.JOINT}


def test_without_a_choice_new_accounts_are_whose_keys_linked_them(db):
    _sync(db, "b9", [_acct("z01", "Their checking")], person=2)
    assert _owners(db, "b9") == {"plaid-z01": Owner.PERSON_2}
    _sync(db, "b1", [_acct("a01", "Checking")])
    acc_repo.set_owner(db, "plaid-a01", Owner.JOINT.value)
    _sync(db, "b1", [_acct("a01", "Checking"), _acct("a06", "New", "savings")])
    # one joint account so far: the bank counts as joint, so the new one is joint too
    assert _owners(db, "b1")["plaid-a06"] is Owner.JOINT
