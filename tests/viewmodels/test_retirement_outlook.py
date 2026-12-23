"""Retirement tab figures: plan vs actual, savings rate, scenarios, tax treatment, holdings mix
and peers. Made-up households only (the sample household and the sparse real-shaped one)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from finance_core.dates import Month
from pyggy import reference
from pyggy.context import REAL, AppContext, open_demo_context
from pyggy.storage.keys import new_key
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels import retirement_outlook as ro
from pyggy.viewmodels.snapshot import build_app_snapshot
from tests.fixtures.sparse_household import load


@pytest.fixture(scope="module")
def demo():
    ctx = open_demo_context(date(2026, 12, 21))
    with ctx.open_db() as db:
        snap = build_app_snapshot(db, datetime.now(UTC), "demo")
    ctx.close()
    return snap


@pytest.fixture(scope="module")
def sparse(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("sparse")
    ctx = AppContext(REAL, tmp / "real.db", new_key(), MemorySecretStore(), "keychain")
    with ctx.open_db() as db:
        load(db, datetime.now(UTC).astimezone().date(), card=True, history_done=True)
        snap = build_app_snapshot(db, datetime.now(UTC), "real")
    return snap


def _pva(snap):
    r = snap.retirement
    per_month = snap.money_in
    o = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
    return ro.plan_vs_actual(r, per_month, o, r.today), per_month, o


@pytest.mark.parametrize("which", ["demo", "sparse"])
def test_plan_vs_actual_joins_history_today_and_the_projection(which, request):
    snap = request.getfixturevalue(which)
    r = snap.retirement
    pva, per_month, o = _pva(snap)
    t = pva.today_index
    assert pva.months[t] == Month.of(r.today)
    assert pva.actual[t] == r.invested  # today's dot is the accounts' own figure
    assert pva.mid[t] == r.invested  # the projection starts there
    assert all(v is None for v in pva.actual[t + 1 :])
    assert all(v is None for v in pva.mid[:t])
    assert len(pva.months) - t - 1 == 60  # five years ahead
    assert pva.milestone > r.invested
    assert pva.yearly_in == (o.mid.monthly[1] * 12).quantize(Decimal(1))
    for yr in pva.years:  # each year's label is the sum of its bars
        bars = [m.total for m in pva.money_in[yr.first : yr.last + 1] if m]
        assert yr.total == sum(bars, Decimal(0))
        assert yr.so_far == (yr.year == r.today.year)
        expected = sum(
            (sum(k.values(), Decimal(0)) for m, k in per_month.items() if m.year == yr.year),
            Decimal(0),
        )
        assert yr.total == expected


def test_plan_line_only_where_a_plan_exists(demo, sparse):
    pva, _pm, _o = _pva(demo)
    assert any(v is not None for v in pva.plan)
    pva, _pm, _o = _pva(sparse)
    assert all(v is None for v in pva.plan)


def test_milestone_is_the_next_round_amount():
    assert ro.milestone_above(Decimal(255_000)) == Decimal(500_000)
    assert ro.milestone_above(Decimal(500_000)) == Decimal(1_000_000)
    assert ro.milestone_above(Decimal(40_000)) == Decimal(100_000)


def test_savings_rate_counts_only_months_with_pay(sparse, demo):
    sr = ro.savings_rate(sparse.money.months, sparse.retirement.today)
    assert sr is not None and 0 < sr.rate < 1  # months before pay was seen don't inflate it
    assert sr.months < sparse.retirement.today.month
    d = ro.savings_rate(demo.money.months, demo.retirement.today)
    assert d is not None and d.months == demo.retirement.today.month
    assert ro.savings_rate([], date(2026, 6, 1)) is None


def test_scenarios_are_ordered_and_income_is_four_percent(demo):
    r = demo.retirement
    sc = ro.scenarios(r, r.invested, r.monthly_default, r.spending_default, 20)
    values = [s.value for s in sc.scenarios]
    assert values == sorted(values) and values[0] > r.invested
    for s in sc.scenarios:
        assert s.income == (s.value * Decimal("0.04")).quantize(Decimal(1))
        assert len(s.path) == 21 and s.path[0] == r.invested
    reach = [s.reach_years for s in sc.scenarios]
    assert reach[0] >= reach[1] >= reach[2]  # stronger growth gets there sooner
    assert sc.enough == r.spending_default * 25
    assert sc.reach_text(sc.scenarios[1], r.today) == f"age {r.age + reach[1]}"


def test_scenarios_are_in_todays_dollars(demo):
    """3% after inflation with nothing added grows by exactly 3% a year."""
    r = demo.retirement
    sc = ro.scenarios(r, Decimal(100_000), Decimal(0), Decimal(40_000), 1)
    assert sc.scenarios[0].value == pytest.approx(Decimal(103_000), abs=Decimal(1))


@pytest.mark.parametrize("which", ["demo", "sparse"])
def test_tax_treatment_adds_up_to_invested(which, request):
    snap = request.getfixturevalue(which)
    rows = ro.by_tax_treatment(ro.invested_positions(snap.holdings.positions))
    total = sum((row.value for row in rows), Decimal(0))
    assert abs(total - snap.retirement.invested) < 1
    assert {row.key for row in rows} >= {"roth", "tax_deferred", "taxable"}


def test_holdings_mix_is_honest_about_what_it_cannot_tell(sparse):
    positions = ro.invested_positions(sparse.holdings.positions)
    rows = {row.key: row for row in ro.by_asset(positions)}
    assert {"us", "intl", "mixed", "cash", "unlisted"} <= set(rows)
    total = sum((row.value for row in rows.values()), Decimal(0))
    assert abs(total - sparse.retirement.invested) < 1
    no_holdings = sum(
        (p.value for p in sparse.holdings.positions if p.security.type == "balance"), Decimal(0)
    )
    assert rows["unlisted"].value == no_holdings  # an account with only a balance


@pytest.mark.parametrize(
    ("name", "kind", "expected"),
    [
        ("Total US Stock Market ETF", "etf", "us"),
        ("500 Index Fund", "mutual fund", "us"),
        ("Total International ETF", "etf", "intl"),
        ("Emerging Markets Index", "etf", "intl"),
        ("Total Bond Market ETF", "etf", "bonds"),
        ("Government Money Market", "cash", "cash"),
        ("Target Date 2060 Fund", "mutual fund", "mixed"),
        ("Example Corp", "equity", "single"),
        ("Something Fund", "mutual_fund", "other"),
        ("Account balance (no holdings listed)", "balance", "unlisted"),
    ],
)
def test_asset_class_from_name_and_type(name, kind, expected):
    sec = SimpleNamespace(name=name, type=kind, is_cash_equivalent=False)
    assert ro.asset_class(sec) == expected


def test_peers_compare_net_worth_with_two_age_groups(demo):
    r = demo.retirement
    p = ro.peers(r.actual_now, r.age, reference.scf_peers())
    assert p is not None and len(p.rows) == 2
    first, older = p.rows
    assert "under 35" in first.title and "a decade older" in older.title
    assert [t.label for t in first.ticks] == [
        "25th percentile",
        "Median",
        "75th percentile",
        "Top 10%",
    ]
    assert first.value == r.actual_now
    assert p.times_median == r.actual_now / p.median
    assert ro.peers(r.actual_now, None, reference.scf_peers()) is None


def test_peer_verdicts():
    pct = {10: Decimal(0), 25: Decimal(10), 50: Decimal(50), 75: Decimal(100), 90: Decimal(200)}
    assert ro._verdict(Decimal(250), pct) == "In the top 10%"
    assert ro._verdict(Decimal(120), pct) == "Above the 75th percentile"
    assert ro._verdict(Decimal(60), pct) == "Above the median"
    assert ro._verdict(Decimal(5), pct) == "Below the 25th percentile"


def test_log_position():
    lo, hi = Decimal(1000), Decimal(1_000_000)
    assert ro.log_position(Decimal(-5000), lo, hi) == 0.0
    assert ro.log_position(Decimal(1_000_000), lo, hi) == pytest.approx(1.0)
    assert ro.log_position(Decimal(31_623), lo, hi) == pytest.approx(0.5, abs=0.01)
    assert ro.log_position(Decimal(10**9), lo, hi) == 1.0


def test_default_years():
    assert ro.default_years(32) == 28
    assert ro.default_years(58) == 10
    assert ro.default_years(None) == 25


def test_bank_money_splits_into_ira_and_brokerage_and_the_ira_never_passes_its_limit():
    from types import SimpleNamespace

    from finance_core.invested import IraTransfer
    from finance_core.models import Account, AccountType, TaxTreatment
    from pyggy.viewmodels.retirement_view import by_month_and_kind

    roth = Account("roth", "Roth IRA", AccountType.RETIREMENT, TaxTreatment.ROTH)
    brk = Account("brk", "Brokerage", AccountType.BROKERAGE, TaxTreatment.TAXABLE)
    accounts = {"roth": roth, "brk": brk}
    mar, oct_ = Month(2026, 3), Month(2026, 10)
    # October: the Roth reports a buy with cash that was already there since March
    reported = [
        SimpleNamespace(
            month=oct_, by_account={"roth": SimpleNamespace(from_you=Decimal(900), match=0)}
        )
    ]
    from_bank = {mar: Decimal(9500), oct_: Decimal(2000)}
    ira = [IraTransfer(date(2026, 3, 5), Decimal(7500), 2026)]
    out = by_month_and_kind(reported, accounts, from_bank, ira, {2026: Decimal(7500)})
    assert out[mar] == {"IRA": Decimal(7500), "Brokerage": Decimal(2000)}
    assert sum((v.get("IRA", Decimal(0)) for v in out.values()), Decimal(0)) == 7500
    assert out[oct_]["Brokerage"] == 1100  # the rest of what left the bank that month


def test_finances_this_year_invests_the_same_as_by_month(sparse):
    f = sparse.finances
    paid = min(x.month for x in f.year_flows if x.take_home)  # "Since {month}" starts there
    year = [v for m, v in f.invested_by_month.items() if m.year == f.today.year and m >= paid]
    assert f.flow_year is not None
    assert f.flow_year.invested == sum(year, Decimal(0))
