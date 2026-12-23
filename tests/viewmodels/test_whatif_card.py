"""CHECK: a what-if with nothing changed gives today's numbers and the same dates as
Retirement and When to quit; every row comes from Pyggy."""

from datetime import UTC, date, datetime
from decimal import Decimal

from finance_core.retirement import month_to_date
from finance_core.whatif import WhatIf
from pyggy.context import open_demo_context
from pyggy.viewmodels.snapshot import build_app_snapshot
from pyggy.viewmodels.whatif import Plan, build_card, build_compare, holdings_for


def _snap():
    ctx = open_demo_context(date(2026, 12, 21))  # the demo's holdings are priced on this day
    db = ctx.open_db()
    snap = build_app_snapshot(db, datetime(2026, 12, 22, 12, tzinfo=UTC), "demo")
    db.close()
    ctx.close()
    return snap


def test_nothing_changed_matches_retirement_and_when_to_quit():
    snap = _snap()
    r = snap.retirement
    for plan in (
        Plan.default(r),
        Plan(r.growth_default, Decimal(900), Decimal(70000), True, Decimal(250)),
    ):
        card = build_card(snap, WhatIf(), plan)
        # The same call Retirement and When to quit make.
        o = r.outlook(
            plan.growth,
            plan.monthly,
            plan.spending,
            invest_freed=plan.invest_freed,
            partner_monthly=plan.partner_monthly,
        )
        expected = month_to_date(r.today, o.reach_mid) if o.reach_mid is not None else None
        assert card.quit_now == card.quit_after == expected
        rows = {row.label: row for row in card.rows}
        assert (
            rows["Investments"].now
            == rows["Investments"].after
            == r.invested.quantize(Decimal("0.01"))
        )
        assert rows["Net worth"].now == rows["Net worth"].after == snap.net_worth.total
        assert rows["“Enough”"].now == o.enough


def test_investments_row_is_retirements_invested():
    snap = _snap()
    assert (
        sum((h.value for h in holdings_for(snap)), Decimal(0)) == snap.retirement.invested
    )  # exact


def test_selling_vti_for_tesla_after_a_fall():
    snap = _snap()
    w = WhatIf(Decimal("-0.2"), "VTI", Decimal(1), "TSLA", years=10)
    card = build_card(snap, w)
    labels = [r.label for r in card.rows]
    assert labels[:4] == ["Investments", "VTI", "TSLA", "Tax on the sale"]
    assert "When to quit" in labels and card.title.startswith("Market down 20%, VTI to TSLA")
    assert card.quit_if_fell_by_half is not None
    assert card.quit_after is None or card.quit_if_fell_by_half >= card.quit_after
    assert "never guesses one company" in card.footer
    comp = build_compare(snap, w)
    assert comp is not None and comp.comparison.keep.yearly[0] > 0
