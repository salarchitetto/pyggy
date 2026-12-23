"""A first real sync, shaped like the real thing (made-up data): thin history, 401(k)s with no
activity, a setup answer for the 401(k). Everything should be worked out automatically and say
plainly what isn't known yet."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from finance_core.dates import PayFrequency
from finance_core.payguess import frequency, from_answers, paydays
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
    accounts = {a.account.id: a.account for a in snap.accounts}
    ov = build_outlook(
        r, list(snap.money.invested.months), accounts, Plan.default(r), today, limits=limits
    )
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
        per_paycheck=Decimal(950),
        match_pct=Decimal(4),
        days=days,
        year_limit=Decimal(24500),
        today=date(2026, 12, 23),
    )
    assert g.config.frequency is PayFrequency.BIWEEKLY and g.frequency_seen is seen
    assert g.config.employee_pretax == 950 and g.config.match_cap_pct == Decimal("0.04")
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
