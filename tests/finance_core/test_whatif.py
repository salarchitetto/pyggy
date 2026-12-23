"""The what-if engine: Pyggy does the maths, so the model never has to."""

from decimal import Decimal as D  # noqa: N817

from finance_core.whatif import Holding, WhatIf, compare, grow, run, title

VTI = Holding("VTI", "Total US", D(10000), D(6000), "stock", "taxable")
VTI_IRA = Holding("VTI", "Total US", D(4000), D(3000), "stock", "ira")
VTI_401K = Holding("VTI", "Total US", D(20000), D(15000), "stock", "workplace")
BND = Holding("BND", "Bonds", D(5000), D(5000), "bond", "taxable")
CASHY = Holding("SWVXX", "Money market", D(1000), D(1000), "cash", "taxable")
CO = Holding("ACME", "Acme Corp", D(2000), D(1000), "stock", "taxable", company=True)


def test_nothing_changed_is_today():
    res = run([VTI, BND, CO], WhatIf())
    assert res.total_after == res.total_before and res.tax == 0 and res.change == 0
    assert WhatIf().changes_nothing and title(WhatIf()) == "Today’s plan"


def test_market_move_hits_stocks_not_bonds_or_cash():
    res = run([VTI, BND, CASHY], WhatIf(market_move=D("-0.2")))
    assert res.value_of("VTI") == D(8000)
    assert res.value_of("BND") == D(5000) and res.value_of("SWVXX") == D(1000)


def test_selling_after_a_fall_means_a_smaller_gain_so_less_tax():
    after = run([VTI], WhatIf(D("-0.2"), "VTI", D(1), "TSLA"))
    before = run([VTI], WhatIf(D("-0.2"), "VTI", D(1), "TSLA", sell_after_move=False))
    assert after.gain == D(2000) and after.tax == D(300)  # 8000 - 6000, at 15%
    assert before.gain == D(4000) and before.tax == D(600)
    # Bought before the fall, Tesla (a stock) falls too.
    assert before.bought == (D(10000) - D(600)) * D("0.8")


def test_only_taxable_gains_are_taxed_and_401k_is_left_out():
    res = run([VTI, VTI_IRA, VTI_401K], WhatIf(sell="VTI", sell_share=D(1), buy="TSLA"))
    assert res.sold == D(14000)  # brokerage and IRA; the 401(k) stays
    assert res.left_in_workplace == D(20000) and any("401(k)" in n for n in res.notes)
    assert res.tax == D(600)  # only the brokerage gain of 4000


def test_a_loss_owes_no_tax():
    loser = Holding("VTI", "Total US", D(5000), D(8000), "stock", "taxable")
    res = run([loser], WhatIf(sell="VTI", sell_share=D(1)))
    assert res.tax == 0 and any("loss" in n for n in res.notes)
    assert res.kept_as_cash == D(5000)


def test_one_company_and_if_it_fell_by_half():
    res = run([VTI, CO], WhatIf(sell="VTI", sell_share=D("0.5"), buy="TSLA"))
    assert res.biggest_company_before == ("ACME", D(2000) / D(12000))
    sym, share = res.biggest_company_after
    assert sym == "TSLA" and share > D("0.3")
    assert res.after_if_fell_by_half == res.total_after - res.bought / 2


def test_buying_a_held_bond_fund_isnt_a_company():
    res = run(
        [VTI, BND], WhatIf(D("-0.2"), "VTI", D(1), "BND", sell_after_move=False), buy_kind="bond"
    )
    assert res.biggest_company_after is None
    assert res.value_of("BND") == D(5000) + res.bought  # bonds don't move with stocks


def test_title_leaves_out_what_isnt_used():
    w = WhatIf(D("-0.2"), "VTI", D(1), "TSLA", more_monthly=D(500))
    assert title(w, "Tesla") == "Market down 20%, VTI to Tesla, $500 more a month"
    assert title(WhatIf(more_monthly=D(200))) == "$200 more a month"


def test_growth_and_compare():
    w = WhatIf(sell="VTI", sell_share=D(1), buy="TSLA", years=10)
    res = run([VTI, BND], w)
    keep = grow(res, D("0.07"), D("0.03"), D(0), after=False)
    same = grow(res, D("0.07"), D("0.03"), D(0))
    assert len(keep.yearly) == 11 and keep.yearly[0] == res.total_before
    assert same.end < keep.end  # the tax paid never comes back at the same growth
    c = compare([VTI, BND], w, D("0.07"), D("0.03"), D(0), D("0.07"))
    assert c.ahead < 0 and c.level_growth is not None and c.level_growth > D("0.07")
    level = compare([VTI, BND], w, D("0.07"), D("0.03"), D(0), c.level_growth)
    assert abs(level.ahead) < 10
