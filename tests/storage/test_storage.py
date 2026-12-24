from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import sqlcipher3

from finance_core.dates import PayFrequency
from finance_core.ledger.rules import Direction, Rule
from finance_core.models import (
    Account,
    AccountType,
    BalanceSnapshot,
    Holding,
    KindSource,
    Owner,
    Security,
    TaxTreatment,
    Transaction,
    TxnKind,
)
from finance_core.payroll import PayrollConfig
from pyggy.storage import keys
from pyggy.storage.db import WrongKeyError, connect
from pyggy.storage.migrations import LATEST_VERSION, current_version
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import ledger, planning, snapshots
from pyggy.storage.secrets import DB_KEY, MemorySecretStore

T = datetime(2026, 3, 1, 12, tzinfo=UTC)
CHK = Account("chk", "Checking", AccountType.CHECKING, institution="Demo Bank")


def test_file_is_encrypted_and_wrong_key_rejected(tmp_path, key):
    path = tmp_path / "x.db"
    connect(path, key).close()
    assert b"SQLite format 3" not in path.read_bytes()[:16]
    with pytest.raises(WrongKeyError):
        connect(path, keys.new_key())
    connect(path, key).close()  # right key still works


def test_migrations_idempotent(db, tmp_path, key):
    assert current_version(db.conn) == LATEST_VERSION
    db.close()
    again = connect(tmp_path / "test.db", key)
    assert current_version(again.conn) == LATEST_VERSION
    again.close()


def test_bad_key_format():
    with pytest.raises(ValueError):
        connect(":memory:", "not-hex")


def test_keychain_key_created_once():
    store = MemorySecretStore()
    k1, created = keys.get_or_create_keychain_key(store)
    k2, created2 = keys.get_or_create_keychain_key(store)
    assert created and not created2 and k1 == k2 == store.get(DB_KEY)


def test_passphrase_key_is_stable_and_salted(tmp_path):
    salt = tmp_path / "s.salt"
    a = keys.derive_passphrase_key("correct horse", salt)
    assert a == keys.derive_passphrase_key("correct horse", salt)
    assert a != keys.derive_passphrase_key("wrong horse", salt)
    assert len(a) == 64


def test_accounts_roundtrip_and_user_fields_kept(db):
    acc_repo.upsert_account(db, CHK)
    renamed = Account("chk", "My Checking", AccountType.CHECKING, owner=Owner.JOINT)
    acc_repo.upsert_account(db, renamed, keep_user_fields=False)
    # a later sync sends the bank's name again; the user's name stays
    acc_repo.upsert_account(db, CHK)
    got = acc_repo.get_account(db, "chk")
    assert got is not None and got.name == "My Checking" and got.owner is Owner.JOINT
    acc_repo.set_archived(db, "chk", True)
    assert acc_repo.list_accounts(db) == []
    assert len(acc_repo.list_accounts(db, include_archived=True)) == 1


def test_balance_snapshots_append_only(db):
    acc_repo.upsert_account(db, CHK)
    s = BalanceSnapshot("chk", T, Decimal("1234.56"), Decimal("1200.00"), "demo")
    assert snapshots.append_balances(db, [s]) == 1
    assert snapshots.append_balances(db, [s]) == 0  # same snapshot again: ignored
    snapshots.append_balances(
        db, [BalanceSnapshot("chk", T + timedelta(days=1), Decimal(1), None, "demo")]
    )
    assert [b.current for b in snapshots.list_balances(db)] == [Decimal("1234.56"), Decimal(1)]
    with pytest.raises(sqlcipher3.IntegrityError, match="append-only"):
        db.execute("UPDATE balance_snapshots SET current = '0'")
    with pytest.raises(sqlcipher3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM balance_snapshots")


def test_transactions_overrides_survive_resync(db):
    acc_repo.upsert_account(db, CHK)
    t = Transaction(
        "t1", "chk", date(2026, 3, 2), Decimal("-3200"), "CHECK 1043", check_number="1043"
    )
    ledger.upsert_transactions(db, [t], "demo")
    ledger.set_override(db, ledger.Override("t1", TxnKind.RENT_BY_CHECK, "Rent"))
    # provider re-sends it with a new description
    ledger.upsert_transactions(
        db, [Transaction("t1", "chk", date(2026, 3, 2), Decimal("-3200"), "CHECK #1043")], "demo"
    )
    [got] = ledger.list_transactions(db)
    assert got.kind is TxnKind.RENT_BY_CHECK and got.kind_source is KindSource.USER
    assert got.category == "Rent" and got.description == "CHECK #1043"
    ledger.mark_removed(db, ["t1"])
    assert ledger.list_transactions(db) == []
    ledger.upsert_transactions(db, [t], "demo")  # sent again: restored
    assert len(ledger.list_transactions(db)) == 1


def test_rules_roundtrip(db):
    rule = Rule(
        "r1",
        kind=TxnKind.PARTNER_RENT_SHARE,
        description_contains="zelle from riley",
        direction=Direction.IN,
        min_amount=Decimal(1000),
        priority=2,
    )
    ledger.save_rule(db, rule)
    assert ledger.list_rules(db) == [rule]
    ledger.delete_rule(db, "r1")
    assert ledger.list_rules(db) == []


def test_holdings_latest_snapshot_only(db):
    brk = Account("brk", "Brokerage", AccountType.BROKERAGE, TaxTreatment.TAXABLE)
    acc_repo.upsert_account(db, brk)
    snapshots.upsert_securities(db, [Security("vti", "VTI", "Total Market ETF", "etf")])
    old = Holding("brk", "vti", Decimal(10), Decimal(200), T, Decimal(1500), T)
    new = Holding(
        "brk",
        "vti",
        Decimal(12),
        Decimal(210),
        T + timedelta(days=1),
        Decimal(1900),
        T + timedelta(days=1),
    )
    snapshots.append_holdings(db, [old], "demo")
    snapshots.append_holdings(db, [new], "demo")
    assert snapshots.latest_holdings(db) == [new]
    assert snapshots.latest_holdings(db, at=T) == [old]
    assert snapshots.record_prices(db, "vti", [(date(2026, 3, 2), Decimal("210.5"))], "tiingo") == 1
    assert snapshots.record_prices(db, "vti", [(date(2026, 3, 2), Decimal("999"))], "tiingo") == 0
    assert snapshots.price_history(db, "vti") == [(date(2026, 3, 2), Decimal("210.5"), "tiingo")]


def test_settings_payroll_and_networth_history(db):
    planning.set_setting(db, "profile", {"age": 32, "tabs": ["finances"]})
    assert planning.get_setting(db, "profile")["age"] == 32
    assert planning.get_setting(db, "missing", 7) == 7

    cfg = PayrollConfig(
        Owner.PERSON_1,
        PayFrequency.BIWEEKLY,
        date(2026, 1, 2),
        Decimal(5000),
        employee_pretax=Decimal(600),
        match_rate=Decimal("0.5"),
        match_cap_pct=Decimal("0.06"),
        annual_employee_limit=Decimal(23500),
    )
    planning.save_payroll(db, "job1", cfg, "Main job")
    assert planning.list_payroll(db) == {"job1": cfg}

    pts = [
        planning.NetWorthPoint(date(2025, 1, 1), Decimal(100000), Decimal(95000)),
        planning.NetWorthPoint(date(2025, 2, 1), None, Decimal(98000)),
    ]
    planning.save_networth_import(db, "old.csv", pts[:1])
    planning.save_networth_import(db, "new.csv", pts)
    assert planning.current_networth_history(db) == pts


def test_listing_history_starts_with_the_homes_already_saved(tmp_path, key):
    """Migration 8 on a database from 0.6.0: each saved home gets its first history row."""
    from pyggy.storage import migrations as m

    path = tmp_path / "old.db"
    old = connect(path, key)
    old.conn.execute("DROP TABLE listing_history")
    old.conn.execute("DELETE FROM schema_version WHERE version >= 8")
    old.conn.execute(
        "INSERT INTO listings (id, source, address, price, status, first_seen_at, last_seen_at) "
        "VALUES ('rentcast-1', 'rentcast', '1 Example Rd', '500000', 'Active', "
        "'2026-12-20T00:00:00+00:00', '2026-12-24T00:00:00+00:00')"
    )
    old.close()
    again = connect(path, key)
    assert current_version(again.conn) == m.LATEST_VERSION
    rows = again.conn.execute("SELECT listing_id, price, seen_at FROM listing_history").fetchall()
    assert rows == [("rentcast-1", "500000", "2026-12-24T00:00:00+00:00")]
    again.close()
