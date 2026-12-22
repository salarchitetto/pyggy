"""Two people: their totals always add up to Together; joint accounts count once."""

from datetime import UTC, datetime
from decimal import Decimal

from finance_core.models import Account, AccountType, BalanceSnapshot, Owner
from pyggy.context import open_demo_context
from pyggy.services import joint
from pyggy.services import people as people_service
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import planning, snapshots
from pyggy.storage.repos.accounts import Connection
from pyggy.viewmodels.snapshot import build_app_snapshot


def _snaps(db):
    now = datetime.now(UTC)
    return [build_app_snapshot(db, now, "demo", p) for p in (None, 1, 2)]


def test_people_add_up_to_together_with_a_joint_account():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        acc_repo.set_owner(db, "demo-chk", Owner.JOINT.value)  # make checking joint
        planning.set_setting(db, people_service.SHARE_SETTING, "0.6")
        together, one, two = _snaps(db)
        assert one.net_worth.total + two.net_worth.total == together.net_worth.total
        m0, m1, m2 = (s.money.months[-1] for s in (together, one, two))
        assert abs(m1.spending + m2.spending - m0.spending) <= Decimal("0.05")
        assert people_service.two_people_view(db)
        db.close()
    finally:
        ctx.close()


def test_joint_account_linked_twice_counts_once_until_answered_and_after_yes():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        acc_repo.upsert_connection(db, Connection("c1", "plaid", "Shared Bank", person=1))
        acc_repo.upsert_connection(db, Connection("c2", "plaid", "Shared Bank", person=2))
        for acct_id, conn in (("j1", "c1"), ("j2", "c2")):
            acc_repo.upsert_account(
                db,
                Account(acct_id, "Joint Checking", AccountType.CHECKING, institution="Shared Bank"),
                connection_id=conn,
                mask="4321",
            )
        now = datetime.now(UTC)
        snapshots.append_balances(
            db,
            [BalanceSnapshot("j1", now, Decimal(1000)), BalanceSnapshot("j2", now, Decimal(1000))],
        )
        before = build_app_snapshot(db, now, "demo").net_worth.total
        found = joint.find_pairs(db)
        assert [(p.a, p.b, p.answer) for p in found] == [("j1", "j2", None)]
        waiting = build_app_snapshot(db, now, "demo")
        assert waiting.left_out == {"j2": "waiting"}
        assert waiting.net_worth.total == before - 1000  # one copy counts, not two
        joint.answer(db, "j1", "j2", True)
        after = build_app_snapshot(db, now, "demo")
        assert (
            after.left_out == {"j2": "joint"} and after.net_worth.total == waiting.net_worth.total
        )
        assert acc_repo.get_account(db, "j1").owner is Owner.JOINT
        db.close()
    finally:
        ctx.close()
