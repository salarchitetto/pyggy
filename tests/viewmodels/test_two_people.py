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


def test_moving_a_joint_purchase_changes_only_the_person_views():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        acc_repo.set_owner(db, "demo-chk", Owner.JOINT.value)
        together, _one, _ = _snaps(db)
        txn = next(
            r.txn
            for r in together.transactions
            if r.txn.account_id == "demo-chk" and r.txn.amount < 0 and not r.txn.pending
        )
        people_service.move_purchase(db, txn.id, 2)
        t2, p1, p2 = _snaps(db)
        assert t2.money.months[-1].spending == together.money.months[-1].spending
        assert txn.id not in {r.txn.id for r in p1.transactions}
        moved = next(r.txn for r in p2.transactions if r.txn.id == txn.id)
        assert moved.amount == txn.amount  # wholly theirs, not half
        assert p2.moved == {txn.id: 2}
        for a, b, c in zip(t2.money.months, p1.money.months, p2.money.months, strict=True):
            assert abs(b.spending + c.spending - a.spending) <= Decimal("0.05")
        people_service.move_purchase(db, txn.id, None)
        assert people_service.moved_purchases(db) == {}
        db.close()
    finally:
        ctx.close()


def test_goals_can_belong_to_one_person():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        acc_repo.set_owner(db, "demo-chk", Owner.JOINT.value)
        planning.set_setting(
            db,
            "goals",
            [
                {"id": "a", "name": "Shared trip", "saved": "0", "target": "100", "monthly": "1"},
                {
                    "id": "b",
                    "name": "Their laptop",
                    "saved": "0",
                    "target": "100",
                    "monthly": "1",
                    "whose": "2",
                },
            ],
        )
        together, one, two = _snaps(db)
        names = lambda s: {g.name for g in s.planner.goals}  # noqa: E731
        assert names(together) == {"Shared trip", "Their laptop"}
        assert names(one) == {"Shared trip"}
        assert names(two) == {"Shared trip", "Their laptop"}
        assert next(g for g in two.planner.goals if g.id == "b").whose == 2
        db.close()
    finally:
        ctx.close()


def test_people_summary_follows_the_template():
    from pyggy.viewmodels.finances import people_summary

    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        acc_repo.set_owner(db, "demo-chk", Owner.JOINT.value)
        together, one, _ = _snaps(db)
        names = {1: "Wren", 2: "Idris"}
        text = people_summary(together.finances, None, names, Decimal("0.5"))
        assert text.startswith("Together you’re worth $")
        assert text.endswith("Joint accounts are counted once.")
        mine = people_summary(one.finances, 1, names, one.joint_share)
        assert mine.startswith("Wren is worth $") and "counting 50% of the joint accounts" in mine
        assert "husband" not in mine and "wife" not in mine
        db.close()
    finally:
        ctx.close()


def test_rsu_rate_adds_no_state_tax_in_a_no_wage_tax_state_and_the_entered_rate_elsewhere():
    from pyggy.reference import no_wage_tax_states

    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        now = datetime.now(UTC)
        profile = planning.get_setting(db, "profile", {}) or {}
        profile.update(filing_status="Single", gross_income="150000", state="TX")
        planning.set_setting(db, "profile", profile)
        base = build_app_snapshot(db, now, "demo").holdings
        assert base.rsu_tax_default is not None
        assert "TX has no state tax on pay" in base.rsu_tax_basis
        profile["state"] = "NJ"
        planning.set_setting(db, "profile", profile)
        rsu = planning.get_setting(db, "rsu", {}) or {}
        planning.set_setting(db, "rsu", {**rsu, "state_rate": "5"})
        nj = build_app_snapshot(db, now, "demo").holdings
        assert nj.rsu_tax_default == base.rsu_tax_default + Decimal("0.05")
        assert "5.00% state tax" in nj.rsu_tax_basis
        db.close()
    finally:
        ctx.close()
    assert "WA" not in no_wage_tax_states(datetime(2028, 1, 1, tzinfo=UTC).date())
    assert "WA" in no_wage_tax_states(datetime(2027, 6, 1, tzinfo=UTC).date())
