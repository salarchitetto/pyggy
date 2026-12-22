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
