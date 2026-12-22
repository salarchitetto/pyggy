"""The demo household, run end to end through storage and finance_core."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from finance_core.cashflow import monthly_cash_flow
from finance_core.dates import Month
from finance_core.ledger.classify import classify
from finance_core.models import TxnKind
from finance_core.networth import accounts_by_id, net_worth
from pyggy.demo import household as hh
from pyggy.services.demo import load_demo, open_demo_database
from pyggy.services.sync import store_result
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import ledger, planning, snapshots

END = date(2026, 12, 21)


@pytest.fixture(scope="module")
def demo_db():
    db = open_demo_database(END)
    yield db
    db.close()


@pytest.fixture(scope="module")
def classified(demo_db):
    accts = accounts_by_id(account_repo.list_accounts(demo_db))
    return accts, classify(ledger.list_transactions(demo_db), accts, ledger.list_rules(demo_db))


def test_deterministic():
    a, b = hh.build_demo(END), hh.build_demo(END)
    assert a.result.transactions == b.result.transactions
    assert a.result.balances == b.result.balances


def test_loaded_counts(demo_db):
    assert len(account_repo.list_accounts(demo_db)) == 11  # 8 linked + 3 manual
    assert len(ledger.list_transactions(demo_db)) > 1000
    assert planning.list_payroll(demo_db)
    assert planning.current_networth_history(demo_db)
    assert planning.get_setting(demo_db, "profile")["demo"] is True


def test_resync_is_idempotent(demo_db):
    before = len(snapshots.list_balances(demo_db)), len(ledger.list_transactions(demo_db))
    store_result(demo_db, hh.build_demo(END).result, "demo")
    after = len(snapshots.list_balances(demo_db)), len(ledger.list_transactions(demo_db))
    assert before == after


def test_review_queue_has_only_the_intended_items(classified):
    _, result = classified
    by_id = {t.id: t for t in result.posted}
    reasons = sorted(by_id[r.transaction_id].description for r in result.review)
    assert reasons == ["CHECK 1063", "VENMO CASHOUT"]  # latest check (month 23) untagged


def test_card_payments_all_matched(classified):
    _, result = classified
    payments = [
        t
        for t in result.posted
        if "AUTOPAY" in t.description or t.description == "PAYMENT THANK YOU"
    ]
    assert payments and all(t.kind is TxnKind.CARD_PAYMENT for t in payments)


def test_rules_and_transfers(classified):
    _, result = classified
    kinds = {}
    for t in result.posted:
        kinds.setdefault(t.description, set()).add(t.kind)
    assert kinds["ZELLE FROM RILEY EXAMPLE"] == {TxnKind.PARTNER_RENT_SHARE}
    assert kinds["VENMO FROM SAM FRIEND"] == {TxnKind.FRIEND_REPAYMENT}
    assert kinds["DEMO BROKERAGE ACH CONTRIB"] == {TxnKind.INVESTMENT_CONTRIBUTION}
    assert kinds["TRANSFER TO SAVINGS"] == {TxnKind.INTERNAL_TRANSFER}
    assert len(result.pending) == 1  # the replaced pending charge is gone


def test_cash_flow_and_rent_share_rules(classified):
    accts, result = classified
    start = Month.of(END).shift(-23)
    flows = monthly_cash_flow(result.posted, accts, start, Month.of(END), [hh.PAYROLL])
    full = flows[:-1]
    assert all(f.take_home == 2 * hh.TAKE_HOME for f in full)
    rates = [f.savings_rate for f in full]
    assert all(r is not None and Decimal("0.15") < r < Decimal("0.75") for r in rates)
    prepaid, skipped = flows[9].spending, flows[10].spending
    assert prepaid.rent_spending == 2 * hh.RENT
    assert prepaid.partner_rent_share_applied == hh.PARTNER_SHARE
    assert skipped.rent_spending == 0 and skipped.partner_rent_share_applied == 0
    by_check = flows[3].spending  # idx 3: rent by check, tagged by the user
    assert by_check.rent_spending == hh.RENT


def test_net_worth(demo_db):
    accts = account_repo.list_accounts(demo_db)
    at = datetime(2026, 12, 21, 23, 30, tzinfo=UTC)
    nw = net_worth(accts, snapshots.list_balances(demo_db), at)
    assert not nw.missing
    assert [ln.account.id for ln in nw.excluded] == ["demo-rsu"]
    assert Decimal(150_000) < nw.total < Decimal(450_000)
    assert nw.provenance.is_estimate  # manual values included


def test_checking_never_overdrawn():
    demo = hh.build_demo(END)
    chk = [b.current for b in demo.result.balances if b.account_id == hh.CHK.id]
    assert min(chk) > 0, min(chk)


def test_demo_db_is_in_memory(demo_db):
    assert demo_db.path is None


def test_load_into_file_db_works(tmp_path):
    from pyggy.storage.db import connect
    from pyggy.storage.keys import new_key

    db = connect(tmp_path / "d.db", new_key())
    load_demo(db, END)
    assert account_repo.list_accounts(db)
    db.close()


def test_card_balance_is_about_one_to_two_months_of_spending():
    demo = hh.build_demo(END)
    for card in (hh.CARD1, hh.CARD2):
        owed = [b.current for b in demo.result.balances if b.account_id == card.id]
        assert max(owed) < Decimal(6000), (card.id, max(owed))
