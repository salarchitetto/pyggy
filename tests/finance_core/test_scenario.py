"""Scenarios: Pyggy does the maths, so the assistant never has to."""

from decimal import Decimal as D  # noqa: N817

from finance_core.scenario import Holding, Trade, run_scenario

VTI = Holding("VTI", "Total market", D(10000), D(6000), taxable=True, account="Brokerage")
K401 = Holding("VTI", "Total market", D(20000), D(15000), taxable=False, account="401(k)")
BND = Holding("BND", "Bonds", D(5000), D(5000), taxable=True)


def test_sell_all_in_brokerage_pays_flat_tax_then_buys():
    res = run_scenario(
        [VTI, BND],
        [Trade("sell", "VTI", fraction=D(1)), Trade("buy", "TSLA", amount=D(9000))],
    )
    assert res.sold == D(10000) and res.gain_realised == D(4000)
    assert res.tax == D(600)  # 15% of the gain, est.
    assert res.bought == D(9000) and res.cash_left == D(400)
    assert res.after_total == res.before_total - res.tax
    assert res.largest_after.symbol == "TSLA"


def test_sale_inside_a_retirement_account_owes_nothing_now():
    res = run_scenario([K401], [Trade("sell", "VTI", amount=D(5000))])
    assert res.tax == 0 and res.sold == D(5000) and res.cash_left == D(5000)


def test_market_and_single_holding_moves_apply_after_trades():
    res = run_scenario(
        [VTI, BND],
        [Trade("sell", "VTI", fraction=D(1)), Trade("buy", "TSLA", amount=D(9400))],
        market_move=D("-0.2"),
        moves={"tsla": D("-0.5")},
    )
    tsla = next(x for x in res.after if x.symbol == "TSLA")
    bnd = next(x for x in res.after if x.symbol == "BND")
    assert tsla.value == D(4700) and bnd.value == D(4000)


def test_buys_are_paid_from_sales_only_and_say_so():
    res = run_scenario([BND], [Trade("buy", "TSLA", amount=D(1000))])
    assert res.bought == 0 and any("paid from sales" in n for n in res.notes)


def test_gains_tax_function_is_used_when_income_is_known():
    res = run_scenario([VTI], [Trade("sell", "VTI", fraction=D(1))], gains_tax=lambda g: g / 5)
    assert res.tax == D(800) and "other income" in res.tax_basis


def test_selling_what_isnt_held_changes_nothing():
    res = run_scenario([BND], [Trade("sell", "AAPL", fraction=D(1))])
    assert res.after_total == res.before_total and res.notes
