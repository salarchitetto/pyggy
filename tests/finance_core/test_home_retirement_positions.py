from decimal import Decimal

from finance_core.home import (
    HomeInputs,
    cash_to_close,
    close_gap,
    likely_price,
    max_price,
    monthly_cost,
    monthly_payment,
    retirement_impact,
)
from finance_core.investments.positions import (
    Position,
    market_what_if,
    summary_sentence,
    totals,
)
from finance_core.models import Account, AccountKind, AccountType, Security, TaxTreatment
from finance_core.retirement import (
    LumpSum,
    default_milestones,
    investing_rate,
    outlook,
    project,
)
from finance_core.rsu import even_schedule, value_grant

D = Decimal


def test_mortgage_payment_textbook_value():
    assert round(monthly_payment(D(300000), D("0.06")), 2) == D("1798.65")
    assert monthly_payment(D(0), D("0.06")) == 0
    assert monthly_payment(D(3600), D(0), 30) == D(10)


def test_monthly_cost_pmi_only_under_20_percent():
    low = monthly_cost(HomeInputs(D(400000), D("0.10"), D("0.065"), D("0.02")))
    high = monthly_cost(HomeInputs(D(400000), D("0.20"), D("0.065"), D("0.02")))
    assert low.pmi == D(360000) * D("0.005") / 12 and high.pmi == 0
    assert low.tax == D(400000) * D("0.02") / 12
    assert low.total == low.loan_payment + low.everything_else


def test_max_price_round_trip():
    price = max_price(D(3000), D("0.20"), D("0.065"), D("0.015"))
    assert price % 1000 == 0
    cost = monthly_cost(HomeInputs(price, D("0.20"), D("0.065"), D("0.015"))).total
    assert D(2950) < cost <= D(3010)


def test_cash_to_close_and_gap():
    i = HomeInputs(D(400000), D("0.10"), D("0.065"), D("0.02"))
    c = cash_to_close(i, cash=D(60000), monthly_spending=D(5000))
    assert c.needed == D(52000) and c.available == D(30000) and c.gap == D(22000)
    g = close_gap(D(22000), D(2000), gain_share=D("0.5"), tax_rate=D("0.15"))
    assert g.months_saving == D(11)
    assert round(g.sell_amount - g.tax_on_gains, 2) == D(22000)
    assert likely_price(D(400000), D("0.05")) == D(420000)


def test_retirement_impact_buying_costs_upfront_money():
    i = HomeInputs(D(400000), D("0.20"), D("0.065"), D("0.02"))
    r = retirement_impact(
        i,
        invested=D(300000),
        monthly_invest=D(3000),
        rent=D(2000),
        growth=D("0.07"),
        inflation=D("0.025"),
        enough=D(2000000),
        start_year=2027,
    )
    assert r.buy.real[24] < r.rent.real[24]  # less invested after buying
    assert r.equity_real[1] > 0
    assert r.rent_year is not None and r.buy_year_without_equity >= r.rent_year


def test_projection_linear_without_growth_or_inflation():
    p = project(D(1000), D(100), D(0), D(0), 24)
    assert p.nominal[12] == D(2200) and p.real[24] == D(3400) and p.new_money[24] == D(2400)
    lump = project(D(1000), D(0), D(0), D(0), 3, [LumpSum(2, D(-500))])
    assert lump.nominal[3] == D(500)


def test_outlook_and_milestones():
    o = outlook(D(250000), D(3000), D(80000), D("0.07"), D("0.025"))
    assert o.enough == D(2000000) and o.progress == D("0.125")
    assert o.reach_high <= o.reach_mid <= o.reach_low
    assert default_milestones(D(250000), D(2000000))[-1] == D(2000000)
    assert investing_rate(D(2000), D(1000), D(7000)) == D("0.375")


def _pos(name, value, cost, account="Brokerage", sec_type="etf", cash=False, kind=None):
    if kind is AccountKind.WORKPLACE:
        acct = Account(
            account, account, AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED, kind=kind
        )
    else:
        acct = Account(account, account, AccountType.BROKERAGE, TaxTreatment.TAXABLE)
    return Position(
        Security(name, name, name, sec_type, cash),
        acct,
        D(10),
        D(value) / 10,
        None,
        D(cost) if cost is not None else None,
    )


def test_cushion_and_below_cost():
    up = _pos("UP", 100, 75)
    assert up.cushion == D("0.25") and up.below_cost is None
    down = _pos("DN", 86, 100)
    assert round(down.below_cost, 3) == D("0.14")


def test_summary_sentence_variants():
    money = lambda v: f"${v:,.0f}"  # noqa: E731
    t = totals([_pos("A", 100, 80), _pos("B", 50, 60), _pos("C", 30, None)])
    assert summary_sentence(t, money) == (
        "Your investments are worth $180. That’s $10 more than you paid, leaving out 1 fund "
        "with no cost entered, and 1 of 2 holdings is worth less than you paid."
    )
    t2 = totals([_pos("A", 100, 80)])
    assert summary_sentence(t2, money).endswith("and every holding is worth more than you paid.")


def test_market_what_if_keeps_stable_money():
    rows = market_what_if(
        [
            _pos("EQ", 1000, None),
            _pos("BND", 500, None, sec_type="bond fund"),
            _pos("K", 1000, None, account="Plan at work", kind=AccountKind.WORKPLACE),
            _pos("N", 1000, None, account="Old 401(k) at a brokerage"),  # the name isn't enough
        ],
        D("-0.2"),
    )
    by = {r.group: r for r in rows}
    assert by["Main funds"].after == D(1600) and by["401(k)"].after == D(800)
    assert by["Bonds, stable value and cash"].change == 0
    assert by["Total"].change == D(-600)


def test_rsu_value():
    grant = even_schedule(D(360), 2025, 4, 2)
    v = value_grant(grant, D(50), D("0.4"))
    assert grant.vested_shares == D(180)
    assert v.unvested_before_tax == D(9000) and v.unvested_after_tax == D(5400)
