"""The Finances summary follows the canvas template word for word."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from finance_core.budget import CategoryBudget, Pace
from pyggy.context import open_demo_context
from pyggy.viewmodels.finances import cash_flow_note, runway_detail, summary_text
from pyggy.viewmodels.snapshot import build_app_snapshot

NOW = datetime(2026, 12, 21, 23, 30, tzinfo=UTC)


@pytest.fixture(scope="module")
def view():
    ctx = open_demo_context(date(2026, 12, 21))
    try:
        with ctx.open_db() as db:
            yield build_app_snapshot(db, NOW, "demo").finances
    finally:
        ctx.close()


def cat(name, budget, spent):
    return CategoryBudget(name, Decimal(budget), Decimal(spent), True)


def test_first_sentence_with_pace(view):
    v = replace(
        view,
        net_worth_change=Decimal(2946),
        today=date(2026, 12, 21),
        pace=Pace(Decimal(4386), Decimal(6200), Decimal(5960), 10, 0.68, True),
        categories=(cat("Eating out", 300, 341), cat("Rent", 2350, 2350)),
    )
    assert summary_text(v) == (
        "Net worth is up $2,946 since Nov 30, and December is on pace to finish $240 under "
        "budget, est. Eating out is the only category over, by $41."
    )


def test_before_day_5_drops_the_pace_clause(view):
    v = replace(
        view,
        net_worth_change=Decimal(-120),
        today=date(2026, 12, 3),
        pace=replace(view.pace, reliable=False),
        categories=(cat("Rent", 100, 50),),
    )
    assert (
        summary_text(v) == "Net worth is down $120 since Nov 30. Every category is within budget."
    )


def test_two_or_more_over(view):
    v = replace(view, categories=(cat("Groceries", 500, 560), cat("Travel", 100, 400)))
    assert summary_text(v).endswith("2 categories are over, led by Travel at $300.")


def test_hidden_amounts_are_masked(view):
    assert "$" not in summary_text(view, hidden=True)


def test_notes(view):
    assert cash_flow_note(view) == (
        "401(k) comes out before take-home. December has one paycheck so far."
    )
    assert runway_detail(view).startswith("Cash lasts into ")
    assert view.bills_due and view.bills_due[0].name == "Rent"


def test_empty_state(view):
    v = replace(view, has_data=False)
    assert summary_text(v).startswith("Nothing here yet.")


def test_flow_breakdown_adds_up_to_real_spending() -> None:
    from decimal import Decimal as Dec

    from finance_core.cashflow import MonthlyCashFlow
    from finance_core.dates import Month
    from finance_core.ledger.real_spending import MonthlySpending
    from pyggy.viewmodels.finances import flow_breakdown

    m = Month(2026, 11)
    cats = {f"C{i}": Dec(100 - i) for i in range(10)} | {"Rent": Dec(2000)}
    sp = MonthlySpending(
        m,
        by_category=cats,
        gross=sum(cats.values()),
        partner_rent_share_applied=Dec(800),
        friend_repayments=Dec(50),
    )
    real = sp.gross - Dec(800) - Dec(50)
    flow = MonthlyCashFlow(
        month=m,
        take_home=Dec(5000),
        other_income=Dec(0),
        spending=sp,
        invested_from_checking=Dec(700),
        payroll_employee=Dec(0),
        payroll_match=Dec(0),
    )
    assert flow.real_spending == real
    fb = flow_breakdown([flow], "The last full month", "November")
    assert abs(fb.spent - real) < Dec("0.01")  # categories add up to real spending
    assert fb.categories[0][0] == "Rent"
    assert len(fb.categories) == 9 and fb.categories[-1][0] == "Everything else"
    assert fb.left_over == Dec(5000) - real - Dec(700)
