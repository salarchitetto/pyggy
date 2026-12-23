"""Round 10 checks: one profile, the same figures on every tab."""

from datetime import UTC, datetime
from decimal import Decimal

from pyggy.context import open_demo_context
from pyggy.storage.repos import planning
from pyggy.viewmodels.snapshot import build_app_snapshot


def _snap(db):
    return build_app_snapshot(db, datetime.now(UTC), "demo")


def test_each_month_categories_add_up_to_its_total():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        money = _snap(db).money
        for m in money.months:
            assert sum(m.by_category.values(), Decimal(0)) == m.spending
        db.close()
    finally:
        ctx.close()


def test_invested_by_month_matches_retirement_years_and_saved_plus_market():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        s = _snap(db)
        money, r = s.money, s.retirement
        year = money.today.year

        def money_in(
            y,
        ):  # money in by month: the figure Retirement, Finances and Money invested use
            return sum(
                (sum(k.values(), Decimal(0)) for m, k in s.money_in.items() if m.year == y),
                Decimal(0),
            )

        assert r.invested_this_year == money_in(year)
        for row in r.years:
            assert row.invested == money_in(row.year)
        c = money.change()
        assert c is not None and c.saved + c.market + c.added == c.total
        db.close()
    finally:
        ctx.close()


def test_typed_normal_wins_on_every_tab():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        planning.set_setting(db, "profile_typed", {"Dining": "999"})
        s = _snap(db)
        assert s.money.normal("Dining") == Decimal("999")
        budgets = {c.category: c.budget for c in s.finances.categories}
        assert budgets.get("Dining") == Decimal("999")  # This month and Finances use it
        db.close()
    finally:
        ctx.close()


def test_marking_a_payback_changes_the_same_total_everywhere():
    from finance_core.models import TxnKind
    from pyggy.services.review import answer_money_in
    from pyggy.viewmodels.where_it_went import build_where

    ctx = open_demo_context()
    try:
        from pyggy.services.review import undo_answer

        db = ctx.open_db()
        first = _snap(db)
        row = next(r for r in first.recurring_owed.money_in if "SAM" in r.txn.description)
        from pyggy.storage.repos import ledger

        undo_answer(db, row.txn.id)  # the sample household answered it already...
        for rule in ledger.list_rules(db):  # ...and remembered it
            if rule.kind is TxnKind.FRIEND_REPAYMENT:
                ledger.delete_rule(db, rule.id)
        before = _snap(db)
        row = next(r for r in before.recurring_owed.money_in if "SAM" in r.txn.description)
        assert row.chosen is None  # only a guess so far, but a payback counts straight away
        # Saying it wasn't a payback puts the amount back into spending, on every tab.
        answer_money_in(db, row.txn, TxnKind.INCOME)
        after = _snap(db)
        drop = -row.txn.amount
        m0, m1 = before.money.months[-1], after.money.months[-1]
        assert m0.spending - m1.spending == drop
        assert before.finances.spent - after.finances.spent == drop
        assert before.recurring_owed.after - after.recurring_owed.after == drop

        def where(s):
            accounts = {r.account.id: r.account for r in s.accounts}
            return build_where(
                today=s.finances.today,
                posted=[r.txn for r in s.transactions if not r.txn.pending],
                accounts=accounts,
                review_count=0,
                profile=s.money,
            ).spent

        assert where(before) - where(after) == drop
        db.close()
    finally:
        ctx.close()


def test_investments_retirement_and_today_show_the_same_total():
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        s = _snap(db)
        holdings_total = s.holdings.totals.value
        rows_total = sum((p.value for p in s.holdings.positions), Decimal(0))
        assert holdings_total == rows_total  # Today lists these same rows
        counted = sum(
            (
                p.value
                for p in s.holdings.positions
                if p.account.include_in_net_worth and p.account.tax_treatment.value != "education"
            ),
            Decimal(0),
        )
        assert s.retirement.invested == counted
        db.close()
    finally:
        ctx.close()
