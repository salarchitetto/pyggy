"""One figure, one value: a figure shown on more than one tab is the same on each of them.

Made-up households only: the sparse first-sync household with two years of spending, and the
sample household in its three views (Together, each person). Each test names the tabs it
compares; DECISIONS.md ("Every tab, the same numbers") lists them all.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from finance_core.dates import Month
from finance_core.home import cash_to_close
from finance_core.retirement import month_to_date
from pyggy.assistant import tools
from pyggy.context import REAL, AppContext, open_demo_context
from pyggy.storage.keys import new_key
from pyggy.storage.repos import planning
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels import retirement_outlook as ro
from pyggy.viewmodels.finances import summary_text
from pyggy.viewmodels.investing import holding_counts, merge_positions
from pyggy.viewmodels.retirement_view import by_kind, invested_rows, outside_pay
from pyggy.viewmodels.snapshot import AppSnapshot, build_app_snapshot
from pyggy.viewmodels.this_month import this_month_summary
from pyggy.viewmodels.whatif import Plan
from pyggy.viewmodels.where_it_went import build_where
from tests.fixtures.sparse_household import load

ZERO = Decimal(0)
VIEWS = ("sparse", "sample, Together", "sample, person 1", "sample, person 2")


def _sparse(path: Path, **profile_changes: object) -> AppSnapshot:
    path.mkdir(parents=True, exist_ok=True)
    ctx = AppContext(REAL, path / "real.db", new_key(), MemorySecretStore(), "keychain")
    today = datetime.now(UTC).astimezone().date()
    with ctx.open_db() as db:
        load(db, today, card=True, history_done=True, two_years=True)
        if profile_changes:
            profile = dict(planning.get_setting(db, "profile", {}) or {})
            for key, value in profile_changes.items():
                if value is None:
                    profile.pop(key, None)
                else:
                    profile[key] = value
            planning.set_setting(db, "profile", profile)
        return build_app_snapshot(db, datetime.now(UTC), "real")


@pytest.fixture(scope="module")
def snaps(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, AppSnapshot]]:
    out = {"sparse": _sparse(tmp_path_factory.mktemp("sparse"))}
    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        now = datetime.now(UTC)
        for name, person in zip(VIEWS[1:], (None, 1, 2), strict=True):
            out[name] = build_app_snapshot(db, now, "demo", person)
        db.close()
        yield out
    finally:
        ctx.close()


@pytest.fixture(params=VIEWS)
def snap(request: pytest.FixtureRequest, snaps: dict[str, AppSnapshot]) -> AppSnapshot:
    return snaps[request.param]


def _ask(snap: AppSnapshot, tool: str, **args: object) -> dict[str, object]:
    run = {
        "overview": tools.overview,
        "cash_flow": tools.cash_flow,
        "retirement": tools.retirement,
        "goals": tools.goals,
        "spending": tools.spending,
    }[tool]
    return run(tools.Context(snap), args)


def _year_total(snap: AppSnapshot, year: int) -> Decimal:
    return sum(
        (sum(k.values(), ZERO) for m, k in snap.money_in.items() if m.year == year),
        ZERO,
    )


# -- net worth and cash -----------------------------------------------------------------
def test_net_worth_is_one_figure(snap: AppSnapshot) -> None:
    """Today and Finances (tiles), Net worth (tile and the chart's last point), Retirement
    (plan vs actual), Finances' accounts list and the assistant."""
    total = snap.net_worth.total
    f = snap.finances
    assert f is not None and snap.retirement is not None and snap.money is not None
    assert f.net_worth.total == total  # Today's tile reads this one too
    assert snap.retirement.actual_now == total
    assert _ask(snap, "overview")["net_worth"] == total
    accounts = sum((line.balance for line in f.accounts), ZERO)
    assert accounts == total  # Finances: the accounts list adds up to its last row
    assert f.net_worth_series[-1] == total  # the net worth chart ends today, at the tile
    points = [p for p in snap.money.history.points if p.has_bands]
    if points:
        assert points[-1].total == total  # the Net worth chart and "up ... since"


def test_people_add_up_to_together(snaps: dict[str, AppSnapshot]) -> None:
    """Two people: each person's figures and the other's make Together's."""
    together, one, two = (snaps[v] for v in VIEWS[1:])
    for figure in (
        lambda s: s.net_worth.total,
        lambda s: s.runway.liquid_cash,
        lambda s: s.retirement.invested,
        lambda s: _year_total(s, s.finances.today.year),
    ):
        assert figure(one) + figure(two) == figure(together)
    k401 = [by_kind(s.money_in, s.finances.today.year).get("401(k)", ZERO) for s in snaps.values()]
    assert k401[2] + k401[3] == k401[1]  # one person's 401(k) is never in the other's view


def test_people_add_up_with_a_joint_account() -> None:
    """A joint checking account split 60/40: net worth and cash still add up to Together,
    and each view's tabs agree among themselves."""
    from finance_core.models import Owner
    from pyggy.services import people as people_service
    from pyggy.storage.repos import accounts as acc_repo

    ctx = open_demo_context()
    try:
        db = ctx.open_db()
        acc_repo.set_owner(db, "demo-chk", Owner.JOINT.value)
        planning.set_setting(db, people_service.SHARE_SETTING, "0.6")
        now = datetime.now(UTC)
        together, one, two = (build_app_snapshot(db, now, "demo", p) for p in (None, 1, 2))
        db.close()
    finally:
        ctx.close()
    for figure in (lambda s: s.net_worth.total, lambda s: s.runway.liquid_cash):
        assert figure(one) + figure(two) == figure(together)
    for s in (together, one, two):
        assert s.home is not None and s.finances is not None and s.this_month is not None
        assert s.home.cash == s.runway.liquid_cash
        assert s.this_month.projected == s.finances.pace.projected
        assert s.money is not None and s.runway.monthly_spending == s.money.usual_spending()


def test_cash_on_hand_is_one_figure(snap: AppSnapshot) -> None:
    """Checking and savings: the runway, Buy a home (cash to close), Net worth's cash band
    and the assistant."""
    cash = snap.runway.liquid_cash
    assert snap.home is not None and snap.money is not None
    assert snap.home.cash == cash
    assert _ask(snap, "overview")["cash_available"] == cash
    points = [p for p in snap.money.history.points if p.has_bands]
    if points:
        assert points[-1].cash == cash


# -- spending ---------------------------------------------------------------------------
def test_usual_month_of_spending_is_one_figure(snap: AppSnapshot) -> None:
    """Spending in a usual month: Your profile (all spending in a normal month), the runway,
    Buy a home (emergency fund), Suggestions and the assistant."""
    assert snap.money is not None and snap.home is not None
    usual = snap.money.usual_spending()
    assert snap.runway.monthly_spending == usual
    assert snap.home.monthly_spending == usual
    assert _ask(snap, "overview")["typical_monthly_spending"] == usual
    normal = snap.money.normal_month_total()
    if normal is not None:  # Your profile shows the total once it's sure
        assert usual == normal


def test_this_months_spending_is_one_figure(snap: AppSnapshot) -> None:
    """This month so far, after paybacks: Finances, This month, Today (left to spend), Where
    it went, Recurring and owed, Your profile and the assistant."""
    f, tm, money = snap.finances, snap.this_month, snap.money
    assert f is not None and tm is not None and money is not None
    spent = f.spent
    assert tm.finances.spent == spent
    assert tm.breakdown is not None and tm.breakdown.spent == spent
    current = money.month(Month.of(f.today))
    assert current is not None and current.spending == spent
    where = build_where(
        today=f.today,
        posted=[r.txn for r in snap.transactions if not r.txn.pending],
        accounts={r.account.id: r.account for r in snap.accounts},
        review_count=len(snap.review),
        profile=money,
    )
    assert where.spent == spent
    assert snap.recurring_owed is not None and snap.recurring_owed.after == spent
    assert _ask(snap, "overview")["this_month"]["spent"] == spent  # type: ignore[index]
    assert _ask(snap, "spending")["spending"] == spent


def test_on_pace_is_one_figure(snap: AppSnapshot) -> None:
    """ "On pace": Finances (summary and chart), This month (tile, summary, how it's worked
    out) and the assistant."""
    f, tm = snap.finances, snap.this_month
    assert f is not None and tm is not None and tm.breakdown is not None
    projected = f.pace.projected
    assert tm.projected == projected
    assert tm.breakdown.projected == projected
    assert _ask(snap, "overview")["this_month"]["on_pace_for_est"] == projected  # type: ignore[index]
    if f.pace.reliable and f.budget_ready and f.budget > 0:
        gap = fmt.money(abs(f.budget - projected))
        assert gap in summary_text(f)
        assert gap in this_month_summary(tm, False)


def test_budget_is_one_figure(snap: AppSnapshot) -> None:
    """The month's budget: Finances, This month (and its category table), Today and the
    assistant."""
    f, tm = snap.finances, snap.this_month
    assert f is not None and tm is not None
    assert sum((c.budget for c in f.categories), ZERO) == f.budget
    assert tm.finances.budget == f.budget
    assert _ask(snap, "overview")["this_month"]["budget"] == f.budget  # type: ignore[index]


def test_typed_normal_is_the_budget_everywhere(snaps: dict[str, AppSnapshot]) -> None:
    """Once Pyggy is sure, a category's budget is its normal month on Your profile."""
    s = snaps["sample, Together"]
    assert s.money is not None and s.finances is not None and s.money.full_months >= 3
    for c in s.finances.categories:
        normal = s.money.normal(c.category)
        if normal is not None and c.is_estimate:
            assert c.budget == normal


# -- pay --------------------------------------------------------------------------------
def test_take_home_a_month_is_one_figure(snap: AppSnapshot) -> None:
    """Take-home pay a month: Your profile ("You bring home ..."), Suggestions (small for your
    pay), Where it went (large purchases) and setup's default."""
    assert snap.planner is not None and snap.money is not None
    pay = snap.planner.month_take_home
    known = snap.money.take_home_month()
    if known is not None:
        assert pay == known
        line = next(p.text for p in snap.money.patterns if p.id == "take_home")
        assert line == f"You bring home ${pay:,.0f} a month"
    f = snap.finances
    assert f is not None
    where = build_where(
        today=f.today,
        posted=[r.txn for r in snap.transactions if not r.txn.pending],
        accounts={r.account.id: r.account for r in snap.accounts},
        review_count=0,
        profile=snap.money,
        month_pay=pay,  # as the Where it went page passes it
    )
    assert where.month_pay == pay


def test_thin_pay_history_uses_the_setup_answer(snaps: dict[str, AppSnapshot]) -> None:
    """Under 3 full months of pay, take-home a month is what setup was told, not an average
    over months with no history."""
    s = snaps["sparse"]
    assert s.money is not None and s.planner is not None
    assert s.money.take_home_month() is None
    assert s.planner.month_take_home == Decimal("6200")


# -- rent and Buy a home ----------------------------------------------------------------
def test_rent_is_one_figure(snap: AppSnapshot) -> None:
    """Rent in a usual month: Finances and This month (the Rent budget, what you pay) and
    Buy a home (the household's rent, said so when a partner pays part)."""
    h, f, money = snap.home, snap.finances, snap.money
    assert h is not None and f is not None and money is not None
    budget = next((c for c in f.categories if c.category == "Rent"), None)
    if money.normal("Rent") is not None:
        assert h.rent == money.household_rent()
        assert budget is not None and budget.budget == money.normal("Rent")
        assert h.rent_is_household == (h.rent != money.normal("Rent"))
    elif budget is not None and not h.rent_is_household:
        assert h.rent == budget.budget
    assert h.rent_label == ("household rent" if h.rent_is_household else "rent")


def test_sample_household_rent_says_it_is_the_households(snaps: dict[str, AppSnapshot]) -> None:
    h = snaps["sample, Together"].home
    assert h is not None and h.rent_is_household and h.rent_label == "household rent"


def test_buy_a_home_starts_from_retirement(snap: AppSnapshot) -> None:
    """Buy a home: invested, investing a month and retirement spending are Retirement's, and
    "keep renting" reaches "enough" in the year Retirement and Today show."""
    h, r = snap.home, snap.retirement
    assert h is not None and r is not None
    assert h.invested == r.invested
    assert h.monthly_invest == r.monthly_default
    assert h.retirement_spending == r.spending_default
    o = r.outlook(r.growth_default, r.monthly_default, r.spending_default)  # Today's tile
    assert h.enough == o.enough
    impact = h.impact(h.inputs(Decimal(400_000), Decimal("0.2"), h.rate_default, Decimal("0.02")))
    reach = month_to_date(r.today, o.reach_mid).year if o.reach_mid is not None else None
    assert impact.rent_year == reach
    told = _ask(snap, "retirement")["today_plan"]
    assert told["enough"] == o.enough  # type: ignore[index]
    when = told["when_to_quit_est"]  # type: ignore[index]
    assert (int(str(when)[:4]) if when else None) == reach


def test_buy_a_home_keeps_the_cushion_the_household_chose(tmp_path: Path) -> None:
    """The emergency fund on Buy a home: the months chosen in setup, of a usual month."""
    s = _sparse(tmp_path, emergency_months=3)
    h = s.home
    assert h is not None and s.money is not None
    assert h.assumptions.emergency_months == 3
    assert h.emergency_fund == s.money.usual_spending() * 3
    cash = cash_to_close(
        h.inputs(Decimal(300_000), Decimal("0.1"), h.rate_default, Decimal("0.02")),
        h.cash,
        h.monthly_spending,
    )
    assert cash.emergency_fund == h.emergency_fund
    limit = h.monthly_limit()
    for listing in h.listings:
        assert listing.within == (listing.monthly is not None and listing.monthly <= limit)


def test_retirement_spending_is_a_usual_month_times_twelve(tmp_path: Path) -> None:
    """With no spending goal typed in, retirement spending is 12 usual months (as Buy a home
    and When to quit use it)."""
    s = _sparse(tmp_path, retirement_spending_goal=None)
    r, h = s.retirement, s.home
    assert r is not None and h is not None and s.money is not None
    assert r.spending_default == s.money.usual_spending() * 12
    assert h.retirement_spending == r.spending_default


# -- investing --------------------------------------------------------------------------
def test_invested_so_far_is_one_figure(snap: AppSnapshot) -> None:
    """What's invested now: Retirement, Buy a home, Investments, Today's holdings, Goals and
    the assistant."""
    r, h, holdings, today = snap.retirement, snap.home, snap.holdings, snap.today
    assert r is not None and h is not None and holdings is not None and today is not None
    counted = sum(
        (
            p.value
            for p in holdings.positions
            if p.account.tax_treatment.value != "education" and p.account.include_in_net_worth
        ),
        ZERO,
    )
    assert r.invested == counted == h.invested
    assert _ask(snap, "retirement")["invested"] == r.invested
    assert sum((row.value for row in today.holdings), ZERO) == holdings.totals.value


def test_invested_this_year_is_one_figure(snap: AppSnapshot) -> None:
    """Money in this year: Retirement (year by year), Money invested, Finances ("This year"
    and By month), savings rate, Net worth's "Invested" and the assistant."""
    f, r, money = snap.finances, snap.retirement, snap.money
    assert f is not None and r is not None and money is not None
    year = f.today.year
    total = _year_total(snap, year)
    assert r.invested_this_year == total
    rows = invested_rows(snap.money_in, money.invested.months, year)
    assert sum((row.total for row in rows), ZERO) == total  # Money invested
    assert sum(by_kind(snap.money_in, year).values(), ZERO) == total  # its "By kind" table
    for row in r.years:
        assert row.invested == _year_total(snap, row.year)
    # Net worth: invested less money taken out (none in these households)
    assert sum((m.into_investments for m in money.months if m.month.year == year), ZERO) == total
    # Finances: By month and "This year" use the same money from the bank
    bank = outside_pay(snap.money_in)
    for flow in f.year_flows:
        assert f.month_invested(flow) == bank.get(flow.month, ZERO)
        kinds = snap.money_in.get(flow.month, {})
        assert f.month_401k(flow) == kinds.get("401(k)", ZERO) + kinds.get("Employer match", ZERO)
    if f.flow_year is not None:
        shown = [fl.month for fl in f.year_flows if fl.month <= Month.of(f.today)]
        first = min(fl.month for fl in f.year_flows if fl.take_home)
        assert f.flow_year.invested == sum((bank.get(m, ZERO) for m in shown if m >= first), ZERO)
    # The assistant's months: invested and left over as Finances shows them
    for m in _ask(snap, "cash_flow", months=12)["months"]:  # type: ignore[union-attr]
        month = next(x for x in money.months if str(x.month) == m["month"])  # type: ignore[index]
        kinds = snap.money_in.get(month.month, {})
        assert m["invested_with_match"] == sum(kinds.values(), ZERO)  # type: ignore[index]
        left = month.take_home - month.spending - bank.get(month.month, ZERO)
        assert m["left_over"] == left  # type: ignore[index]


def test_biggest_month_for_investing_is_money_invested(snap: AppSnapshot) -> None:
    """Your profile's "... was your biggest month for investing" and Money invested's."""
    assert snap.money is not None and snap.finances is not None
    line = next((p for p in snap.money.patterns if p.id == "invest_month"), None)
    if line is None:
        return
    rows = invested_rows(snap.money_in, snap.money.invested.months, snap.finances.today.year)
    biggest = max(rows, key=lambda row: row.total)
    assert line.text.startswith(f"{biggest.month.first_day:%B} ")
    assert line.basis == f"${biggest.total:,.0f}, counting the match"


def test_investing_a_month_and_savings_rate_are_one_figure(snap: AppSnapshot) -> None:
    """Investing a month: Retirement, When to quit, Buy a home and the assistant. Savings
    rate: Retirement's tile and its sentence."""
    r, h = snap.retirement, snap.home
    assert r is not None and h is not None and snap.money is not None
    assert Plan.default(r).monthly == r.monthly_default == h.monthly_invest
    assert _ask(snap, "retirement")["today_plan"]["monthly"] == r.monthly_default  # type: ignore[index]
    sr = ro.savings_rate(snap.money.months, r.today, snap.money_in)
    assert (sr.rate if sr else None) == r.rate


def test_ira_column_and_limit_card_agree(snaps: dict[str, AppSnapshot]) -> None:
    """The IRA limit card (Retirement, Goals) and Retirement's IRA column count the same
    contributions this year."""
    for s in snaps.values():
        assert s.planner is not None and s.finances is not None
        tracker = next(t for t in s.planner.trackers if t.name == "IRA")
        ira = by_kind(s.money_in, s.finances.today.year).get("IRA", ZERO)
        assert tracker.used == ira


def test_holdings_count_is_the_rows_shown(snap: AppSnapshot) -> None:
    """Investments: "N holdings" on the Value tile is the number of rows in the table."""
    assert snap.holdings is not None
    count, known, missing = holding_counts(snap.holdings.positions)
    rows = merge_positions(snap.holdings.positions)
    assert count == len(rows)
    assert known <= count and missing <= count


# -- goals ------------------------------------------------------------------------------
def test_goals_saved_is_one_figure(snap: AppSnapshot) -> None:
    """Goals and the assistant read the same goals, with the 529 spread over college."""
    assert snap.planner is not None
    told = _ask(snap, "goals")["goals"]
    assert [(g["name"], g["saved"]) for g in told] == [  # type: ignore[union-attr, index]
        (g.name, g.saved) for g in snap.planner.goals
    ]
