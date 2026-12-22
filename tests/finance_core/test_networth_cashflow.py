from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from finance_core.cashflow import cash_runway, monthly_cash_flow
from finance_core.dates import Month, PayFrequency
from finance_core.investments.holdings import reconcile_account
from finance_core.ledger.classify import classify
from finance_core.models import (
    BalanceSnapshot,
    Holding,
    Owner,
    Security,
    TaxTreatment,
)
from finance_core.networth import net_worth
from finance_core.payroll import PayrollConfig, contributions

from .conftest import txn

T0 = datetime(2026, 3, 31, 12, tzinfo=UTC)


def snap(acct, amount, at=T0):
    return BalanceSnapshot(acct, at, Decimal(amount))


def test_net_worth_liabilities_rsu_and_latest(accounts):
    snaps = [
        snap("chk", "5000", T0 - timedelta(days=30)),
        snap("chk", "6000"),
        snap("chk", "9999", T0 + timedelta(days=1)),  # in the future: ignored
        snap("card", "1200"),
        snap("brk", "20000"),
        snap("401k", "50000"),
        snap("mort", "300000"),
        snap("rsu", "40000"),
    ]
    nw = net_worth(accounts.values(), snaps, T0)
    assert nw.assets == Decimal(76000)
    assert nw.liabilities == Decimal(301200)
    assert nw.total == Decimal(76000 - 301200)
    assert [ln.account.id for ln in nw.excluded] == ["rsu"]
    assert {a.id for a in nw.missing} == {"sav"}
    assert nw.by_tax_treatment[TaxTreatment.TAX_DEFERRED] == Decimal(50000)
    assert nw.provenance.as_of == T0


def test_stale_balance_noted(accounts):
    old = T0 - timedelta(days=20)
    nw = net_worth([accounts["chk"]], [snap("chk", "1", old)], T0)
    assert nw.provenance.as_of == old
    assert "Checking" in nw.provenance.notes[0]


def test_unsettled_trade_not_double_counted():
    secs = {
        "vti": Security("vti", "VTI", "Total Market ETF", "etf"),
        "cash": Security("cash", None, "Cash", "cash", is_cash_equivalent=True),
    }
    bal = snap("brk", "10000")
    # Bought $3,000 of VTI; shares show up but the cash holding still reads $5,000.
    holdings = [
        Holding("brk", "vti", Decimal(20), Decimal(250), T0),
        Holding("brk", "cash", Decimal(5000), Decimal(1), T0),
    ]
    rec = reconcile_account(bal, holdings, secs)
    assert rec.balance == Decimal(10000)  # the only number net worth uses
    assert rec.implied_cash == Decimal(5000)
    assert rec.is_reconciled
    holdings[0] = Holding("brk", "vti", Decimal(32), Decimal(250), T0)
    rec = reconcile_account(bal, holdings, secs)
    assert rec.difference == Decimal(-3000) and not rec.is_reconciled


def test_payroll_match_and_annual_limit():
    cfg = PayrollConfig(
        owner=Owner.PERSON_1,
        frequency=PayFrequency.SEMIMONTHLY,
        anchor_payday=date(2026, 1, 15),
        gross_per_paycheck=Decimal(6000),
        employee_pretax=Decimal(1500),
        match_rate=Decimal("0.5"),
        match_cap_pct=Decimal("0.06"),
        annual_employee_limit=Decimal(23500),
    )
    checks = contributions(cfg, date(2026, 1, 1), date(2026, 12, 31))
    assert len(checks) == 24
    assert checks[0].employer_match == Decimal(180)  # 50% of min(1500, 360)
    assert checks[15].employee_pretax == Decimal(1000)  # 15 x 1500 = 22500, then 1000 of room
    assert sum(c.employee_pretax for c in checks) == Decimal(23500)
    assert checks[-1].employee_pretax == 0 and checks[-1].employer_match == 0
    # Asking for just December still knows the limit was reached earlier in the year.
    dec = contributions(cfg, date(2026, 12, 1), date(2026, 12, 31))
    assert [c.employee_pretax for c in dec] == [0, 0]


def test_cash_flow_and_savings_rate(accounts):
    d = date(2026, 3, 15)
    data = [
        txn("chk", d, "8000", "PAYROLL", provider_category="INCOME_WAGES"),
        txn("chk", d, "-3000", "RENT", category="Rent"),
        txn("card", d, "-1000", category="Groceries"),
        txn("chk", d, "-1500", id="inv1"),
        txn("brk", d, "1500", id="inv2"),
        txn("chk", d, "12", provider_category="INCOME_INTEREST_EARNED"),
    ]
    cfg = PayrollConfig(
        Owner.PERSON_1,
        PayFrequency.MONTHLY,
        date(2026, 1, 31),
        Decimal(12000),
        employee_pretax=Decimal(1500),
        match_rate=Decimal(1),
        match_cap_pct=Decimal("0.04"),
    )
    result = classify(data, accounts)
    [m] = monthly_cash_flow(result.posted, accounts, Month(2026, 3), Month(2026, 3), [cfg])
    assert m.take_home == Decimal(8000)
    assert m.other_income == Decimal(12)
    assert m.real_spending == Decimal(4000)
    assert m.invested_from_checking == Decimal(1500)
    assert m.payroll_employee == Decimal(1500) and m.payroll_match == Decimal(480)
    # (8000 - 4000 + 1980) / (8000 + 1980)
    assert m.savings_rate == Decimal(5980) / Decimal(9980)


def test_cash_runway_uses_complete_months(accounts):
    data = [txn("chk", date(2026, m, 3), "-2000", category="Rent") for m in (1, 2, 3)]
    flows = monthly_cash_flow(
        classify(data, accounts).posted, accounts, Month(2026, 1), Month(2026, 3)
    )
    at = datetime(2026, 3, 20, tzinfo=UTC)
    runway = cash_runway(
        accounts.values(), [snap("chk", "8000", at), snap("sav", "4000", at)], flows, at
    )
    assert runway.monthly_spending == Decimal(2000)  # Jan + Feb only
    assert runway.months == Decimal(6)
    assert runway.provenance.is_estimate
