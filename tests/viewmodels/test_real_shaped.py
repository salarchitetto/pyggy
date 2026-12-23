"""A first real sync, shaped like the real thing (made-up data): thin history, 401(k)s with no
activity, a setup answer for the 401(k). Everything should be worked out automatically and say
plainly what isn't known yet."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from finance_core.dates import PayFrequency
from finance_core.payguess import frequency, from_answers, paydays
from finance_core.payroll import contributions
from pyggy.context import REAL, AppContext
from pyggy.storage.keys import new_key
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels.retirement_view import build_outlook, limits_for
from pyggy.viewmodels.snapshot import build_app_snapshot
from pyggy.viewmodels.whatif import Plan
from tests.fixtures.sparse_household import load


def _snap(tmp_path, **kw):
    tmp_path.mkdir(parents=True, exist_ok=True)
    ctx = AppContext(REAL, tmp_path / "real.db", new_key(), MemorySecretStore(), "keychain")
    today = datetime.now(UTC).astimezone().date()
    with ctx.open_db() as db:
        load(db, today, **kw)
        snap = build_app_snapshot(db, datetime.now(UTC), "real")
    return snap, today


def test_history_still_arriving_is_said_plainly(tmp_path):
    snap, _ = _snap(tmp_path)
    assert set(snap.history_loading) == {
        "Card Co",
        "Harbor Investments",
        "Main Street Bank",
        "Workplace Plans",
    }
    done, _ = _snap(tmp_path / "b", card=True, history_done=True)
    assert done.history_loading == ()


def test_401k_counts_from_the_setup_answer_and_limits_are_reached(tmp_path):
    snap, _today = _snap(tmp_path)
    trackers = {t.name: t for t in snap.planner.trackers}
    k401, ira = trackers["401(k)"], trackers["IRA"]
    assert k401.used + k401.planned >= k401.limit  # 950 every two weeks passes the limit
    assert ira.used >= ira.limit  # the Roth deposit Plaid reported
    assert snap.retirement.monthly_default > 2000  # 401(k), match, IRA and brokerage


def test_retirement_years_keep_the_401k_at_its_limit(tmp_path):
    snap, today = _snap(tmp_path)
    r = snap.retirement
    limits = limits_for(
        snap.profile, __import__("pyggy.reference", fromlist=["x"]).tax_years(), today
    )
    ov = build_outlook(r, snap.money_in, Plan.default(r), today, limits=limits)
    future = [y for y in ov.years if y.kind == "future"]
    assert future and all(y.by_kind.get("401(k)") == limits["401(k)"] for y in future)
    assert all(y.by_kind.get("IRA", Decimal(0)) <= limits["IRA"] for y in ov.years)
    assert ov.reach_year is not None and ov.reach_age is not None
    assert ov.path_mid[0] > 0 and len(ov.path_years) == len(ov.path_low)


def test_no_budget_until_a_full_month_and_nothing_is_over(tmp_path):
    snap, _ = _snap(tmp_path)
    f = snap.finances
    assert not f.budget_ready
    assert not f.over_categories  # no "$0 budget" categories to be over


def test_paybacks_through_venmo_lower_spending(tmp_path):
    snap, _ = _snap(tmp_path)
    m = snap.money.months[-1]
    assert m.spending < m.spending_before  # Venmo money in counted as a payback


def test_pay_frequency_from_paychecks():
    d0 = date(2026, 1, 2)
    biweekly = [d0 + timedelta(days=14 * i) for i in range(4)]
    assert frequency(biweekly) is PayFrequency.BIWEEKLY
    assert (
        frequency([date(2026, 1, 15), date(2026, 1, 31), date(2026, 2, 15)])
        is PayFrequency.SEMIMONTHLY
    )
    assert frequency([date(2026, 1, 31), date(2026, 2, 28)]) is PayFrequency.MONTHLY
    assert frequency([d0]) is None
    deposits = [
        (d0, Decimal(3100)),
        (d0 + timedelta(days=3), Decimal(45)),
        (d0 + timedelta(days=14), Decimal(3100)),
    ]
    assert paydays(deposits) == [d0, d0 + timedelta(days=14)]


@pytest.mark.parametrize("seen", [True, False])
def test_paycheck_settings_from_the_answer(seen):
    days = [date(2026, 11, 27), date(2026, 12, 11)] if seen else []
    g = from_answers(
        gross_income=Decimal(140000),
        per_paycheck=Decimal(900),
        match_pct=Decimal(4),
        days=days,
        year_limit=Decimal(24500),
        today=date(2026, 12, 23),
    )
    assert g.config.frequency is PayFrequency.BIWEEKLY and g.frequency_seen is seen
    assert g.config.employee_pretax == 900 and g.config.match_cap_pct == Decimal("0.04")
    assert ("assumed" in g.note) is (not seen)
    assert (
        from_answers(
            gross_income=None,
            per_paycheck=None,
            match_pct=None,
            days=[],
            year_limit=None,
            today=date(2026, 1, 1),
        )
        is None
    )


def _biweekly(year, amount_before, amount_after, stop):
    d, out = date(year, 1, 9), []
    while d.year == year:
        out.append((d, amount_before if d <= stop else amount_after))
        d += timedelta(days=14)
    return out


def test_a_share_of_pay_becomes_dollars_per_paycheck():
    """Setup asks "10% of each paycheck": with $130k a year paid every two weeks, $500."""
    g = from_answers(
        gross_income=Decimal(130000),
        per_paycheck=None,
        pct_of_pay=Decimal(10),
        match_pct=Decimal(4),
        days=[date(2026, 11, 27), date(2026, 12, 11)],
        year_limit=Decimal(24500),
        today=date(2026, 12, 23),
    )
    assert g is not None and g.config.employee_pretax == 500


@pytest.mark.parametrize("rose", [False, True])
def test_an_answer_past_the_limit_is_spread_unless_take_home_rose(rose):
    """1,200 a paycheck reaches 24,500 on the 21st paycheck (Oct 9). Take-home that stays flat
    means the plan spreads the limit over the year; a clear rise means it really stopped."""
    stop = date(2025, 10, 9)
    deposits = _biweekly(2025, Decimal(4000), Decimal(4800) if rose else Decimal(4000), stop)
    g = from_answers(
        gross_income=Decimal(150000),
        per_paycheck=Decimal(1200),
        match_pct=Decimal(4),
        days=[d for d, _a in deposits],
        year_limit=Decimal(24500),
        today=date(2026, 12, 23),
        deposits=deposits,
    )
    assert g is not None
    paid = contributions(g.config, date(2026, 1, 1), date(2026, 12, 31))
    late = [p for p in paid if p.payday.month >= 11]
    assert sum(p.employee_pretax for p in paid) == pytest.approx(Decimal(24500), abs=1)
    if rose:
        assert g.config.employee_pretax == 1200 and all(p.employee_pretax == 0 for p in late)
    else:
        assert g.config.employee_pretax == Decimal("942.31") and "spread" in g.note
        assert late and all(p.employee_pretax > 0 and p.employer_match > 0 for p in late)


def test_each_year_decides_for_itself_whether_the_401k_stopped_early():
    """Take-home rose after October 2025 (stopped early) but not in 2026 (spread)."""
    deposits = _biweekly(2025, Decimal(4000), Decimal(4800), date(2025, 10, 9)) + _biweekly(
        2026, Decimal(4000), Decimal(4000), date(2026, 10, 9)
    )
    g = from_answers(
        gross_income=Decimal(150000),
        per_paycheck=Decimal(1200),
        match_pct=Decimal(4),
        days=[d for d, _a in deposits],
        year_limit=Decimal(24500),
        limits_by_year={2025: Decimal(23500), 2026: Decimal(24500)},
        today=date(2026, 12, 23),
        deposits=deposits,
    )
    assert g is not None
    by_year = {c.start.year: c for c in g.configs if c.start}
    assert by_year[2025].employee_pretax == 1200 and by_year[2025].annual_employee_limit == 23500
    assert by_year[2026].employee_pretax == Decimal("942.31") and by_year[2026].end is None
    paid = [p for c in g.configs for p in contributions(c, date(2025, 1, 1), date(2026, 12, 31))]
    december_2025 = [p for p in paid if p.payday.year == 2025 and p.payday.month == 12]
    assert december_2025 and not any(p.employee_pretax for p in december_2025)
    assert all(p.employee_pretax for p in paid if p.payday.year == 2026)
    assert sum(p.employee_pretax for p in paid if p.payday.year == 2025) == 23500


def test_this_month_pace_cash_flow_and_recurring_audit(tmp_path):
    snap, today = _snap(tmp_path, card=True, history_done=True)
    tm = snap.this_month
    b = tm.breakdown
    rent_day = today - timedelta(days=21)
    assert b.spent == tm.finances.spent
    assert b.rent_paid == (Decimal(2150) if rent_day.month == today.month else 0)
    assert tm.projected == b.spent + b.bills_to_come + b.everyday_rest
    assert b.everyday_rest == b.per_day * b.days_left
    # Two paychecks seen: the next ones come from how often they're paid.
    pay = [e for e in tm.events if e.how == "income"]
    assert pay and all(e.item == "Paycheck (est. date)" for e in pay)
    assert (pay[0].day - today).days <= 14
    # The card paid from checking once is expected again, for what's on it now.
    card = [e for e in tm.events if e.how == "you pay"]
    assert len(card) == 1 and card[0].amount == Decimal("-1840.22")
    assert len(tm.balances) == 31 and tm.balances[0] == tm.checking_balance
    _day, low = tm.lowest
    assert low == min([tm.checking_balance, *(e.balance_after for e in tm.events)])
    v = snap.recurring_owed
    by = {r.name: r for r in v.recurring}
    assert by["Northside Mobile"].kind == "Phone" and by["Northside Mobile"].per_month
    assert by["Peak Climbing"].status == "stopped" and by["Peak Climbing"].per_month is None
    assert by["Roadside Club"].status == "yearly"
    assert by["Roadside Club"].per_month == Decimal("10.75")
    kinds = {k: set(names) for k, names, _m in v.look_alikes}
    assert kinds == {"Phone": {"Northside Mobile", "Bluewave Wireless"}}
    assert v.each_month == sum((r.per_month or 0 for r in v.recurring), Decimal(0))
    assert any(amount > 0 for _m, amount in v.paid_back[-2:])  # the Venmo paybacks
