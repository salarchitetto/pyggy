"""Investments tab figures (made-up holdings): recent buys, market moves, money in vs.
growth, dividends, the taxable account, tracking over time and RSU scenarios."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from finance_core.investments.positions import (
    Buy,
    DividendRow,
    Position,
    is_dividend,
    is_reinvested,
    recent_buys,
)
from finance_core.models import (
    Account,
    AccountKind,
    AccountType,
    Holding,
    InvestmentTransaction,
    Security,
    TaxTreatment,
)
from finance_core.rsu import even_schedule
from pyggy.context import REAL, AppContext
from pyggy.storage.keys import new_key
from pyggy.storage.secrets import MemorySecretStore
from pyggy.viewmodels.investments_view import (
    buy_totals,
    default_yearly,
    dividend_lines,
    dividend_summary,
    growth_projection,
    market_move,
    month_range,
    rsu_picture,
    rsu_scenarios,
    short_money,
    tax_year,
    tracking,
)
from pyggy.viewmodels.snapshot import build_app_snapshot
from tests.fixtures.sparse_household import load

D = Decimal

BRK = Account("brk", "Brokerage", AccountType.BROKERAGE, TaxTreatment.TAXABLE)
ROTH = Account("roth", "Roth IRA", AccountType.RETIREMENT, TaxTreatment.ROTH)
PLAN = Account(
    "k",
    "Work 401(k)",
    AccountType.RETIREMENT,
    TaxTreatment.TAX_DEFERRED,
    kind=AccountKind.WORKPLACE,
)
STOCK = Security("s1", "AAA", "Stock Fund A", "etf")
INTL = Security("s2", "BBB", "Stock Fund B", "etf")
BOND = Security("s3", "CCC", "Bond Fund", "fixed_income")
TDF = Security("s4", None, "Target Date Fund", "mutual_fund")


def _pos(sec, acct, shares, price, cost=None):
    return Position(sec, acct, D(shares), D(price), None, D(cost) if cost else None)


POSITIONS = [
    _pos(STOCK, BRK, "10", "100", "800"),  # 1,000, +200
    _pos(INTL, ROTH, "20", "50", "1100"),  # 1,000, -100
    _pos(BOND, BRK, "10", "50", "500"),  # 500, doesn't move
    _pos(TDF, PLAN, "100", "30"),  # 3,000, no cost
]


def test_month_range():
    assert month_range(date(2026, 9, 21), date(2026, 12, 16)) == "Sep–Dec 2026"
    assert month_range(date(2026, 12, 1), date(2026, 12, 16)) == "Dec 2026"
    assert month_range(date(2025, 11, 3), date(2026, 2, 1)) == "Nov 2025–Feb 2026"
    assert month_range(None, None) == ""


def test_buy_totals_and_reinvested_buys():
    buys = [
        Buy(date(2026, 12, 1), "Brokerage", "Fund", D(2), D(200), D(100), D(110), False, "AAA"),
        Buy(date(2026, 10, 1), "Roth IRA", "Fund", D(1), D(120), D(120), D(110), True, "AAA"),
        Buy(date(2026, 9, 1), "Roth IRA", "Gone", D(1), D(50), D(50), None, False),
    ]
    t = buy_totals(buys)
    assert (t.count, t.paid, t.worth, t.gain, t.reinvested) == (3, D(370), D(330), D(10), 1)
    assert t.gain_pct == D(10) / D(320)
    assert t.range_text == "Sep–Dec 2026"
    assert buy_totals([]).gain_pct is None


def test_recent_buys_since_a_day_with_tickers_and_reinvestments():
    txns = [
        InvestmentTransaction(
            "a", "brk", date(2026, 12, 1), "buy", D("-200"), "s1", D(2), D(100), subtype="buy"
        ),
        InvestmentTransaction(
            "b",
            "brk",
            date(2026, 11, 1),
            "buy",
            D("-50"),
            "s1",
            D("0.5"),
            D(100),
            subtype="dividend reinvestment",
        ),
        InvestmentTransaction(
            "c", "brk", date(2026, 1, 1), "buy", D("-90"), "s1", D(1), D(90), subtype="buy"
        ),
    ]
    buys = recent_buys(txns, POSITIONS, {"brk": BRK}, limit=None, since=date(2026, 9, 1))
    assert [b.day.month for b in buys] == [12, 11]
    assert [b.reinvested for b in buys] == [False, True]
    assert buys[0].ticker == "AAA"
    assert buys[0].gain == D(0)


def test_dividends_reported_as_cash_count():
    cash_div = InvestmentTransaction(
        "d", "brk", date(2026, 3, 1), "cash", D("12"), "s1", subtype="dividend"
    )
    reinvest = InvestmentTransaction(
        "r", "brk", date(2026, 3, 1), "buy", D("-12"), "s1", D("0.1"), subtype="dividend"
    )
    assert is_dividend(cash_div) and not is_dividend(reinvest)
    assert is_reinvested(
        InvestmentTransaction("x", "brk", date(2026, 3, 1), "buy", D(0), description="REINVEST")
    )


def test_market_move_groups_and_gains():
    flat = market_move(POSITIONS, D(0))
    assert flat.everything == D(5500)
    assert (flat.stock_funds, flat.plan_funds, flat.steady) == (D(2000), D(3000), D(500))
    assert flat.gain == D(100)  # +200 - 100 + 0; the 401(k) fund has no cost
    assert flat.taxable_gain == D(200)
    assert (flat.price_fund, flat.price) == ("AAA", D(100))

    down = market_move(POSITIONS, D("-0.2"))
    assert down.stock_funds == D(1600)
    assert down.plan_funds == D(2400)
    assert down.steady == D(500)  # bonds stay put
    assert down.everything == D(4500)
    assert down.gain == D(800 - 800 + 800 - 1100)
    assert down.taxable_gain == D(0)
    assert down.price == D(80)


def test_growth_projection_splits_money_in_and_growth():
    p = growth_projection(D(100_000), D(12_000), D("0.07"), 20, 2026, age=32)
    assert len(p.years) == 21
    assert p.years[0].year == 2026 and p.years[0].total == D(100_000)
    assert p.years[0].added == 0 and p.years[0].growth == 0
    assert p.end.year == 2046 and p.age_at_end == 52
    assert p.end.added == D(240_000)
    assert p.end.today == D(100_000)
    # 100k at 7% for 20 years alone is about 387k; contributions add more on top
    assert p.end.total > D(100_000) * D("1.07") ** 20 + D(240_000)
    assert p.growth_share is not None and D("0.4") < p.growth_share < D("0.7")
    no_growth = growth_projection(D(1000), D(1200), D(0), 2, 2026)
    assert no_growth.end.total == D(3400) and no_growth.end.growth == 0
    assert no_growth.age_at_end is None


def test_default_yearly_rounds_this_years_pace():
    assert default_yearly(D("3896")) == D(47000)
    assert default_yearly(None) == 0
    assert default_yearly(D(0)) == 0


def test_dividend_lines_leave_out_workplace_plans():
    rows = [
        DividendRow("s1", "Stock Fund A", D(2), D(20), D(20), D(10)),
        DividendRow("s4", "Target Date Fund", D(1), D(100), D(0), D(0)),
    ]
    lines = dividend_lines(POSITIONS, rows)
    assert [(d.fund, d.account, d.yearly, d.taxable) for d in lines] == [
        ("AAA", "Brokerage", D(20), True)
    ]
    s = dividend_summary(rows)
    assert (s.yearly, s.taxable, s.received, s.monthly) == (D(120), D(20), D(10), D(10))


def test_tax_year_counts_taxable_dividends_and_sales_this_year():
    txns = [
        InvestmentTransaction(
            "d1", "brk", date(2026, 3, 1), "cash", D("12.50"), "s1", subtype="dividend"
        ),
        InvestmentTransaction("d2", "brk", date(2026, 6, 1), "dividend", D("7.50"), "s3"),
        InvestmentTransaction("d3", "roth", date(2026, 6, 1), "dividend", D("99"), "s2"),
        InvestmentTransaction("d4", "brk", date(2025, 12, 1), "dividend", D("99"), "s1"),
        InvestmentTransaction(
            "s", "brk", date(2026, 11, 27), "sell", D("700"), "s3", D("-10"), D(70)
        ),
    ]
    names = {"s1": "AAA", "s3": "CCC"}
    ty = tax_year(txns, {"brk": BRK, "roth": ROTH}, names, date(2026, 12, 21))
    assert ty.dividends == D(20)
    assert ty.dividend_funds == ("AAA", "CCC")
    assert [(s.fund, s.shares, s.amount) for s in ty.sales] == [("CCC", D(10), D(700))]
    assert ty.sales_total == D(700)
    assert ty.since == date(2025, 12, 1) and not ty.partial_year
    later = tax_year(txns[:1], [BRK], names, date(2026, 12, 21))
    assert later.partial_year


def test_tracking_keeps_one_row_per_day_newest_first():
    def at(day, hour):
        return datetime(2026, 12, day, hour, tzinfo=UTC).astimezone()

    snaps = [
        Holding("brk", "s1", D(10), D(100), None, D(800), at(10, 12)),
        Holding("brk", "s1", D(10), D(110), None, D(800), at(10, 18)),  # later that day wins
        Holding("brk", "s5", D(5), D(1), None, None, at(10, 18)),  # cash, no cost
        Holding("brk", "s1", D(12), D(100), None, D(1000), at(14, 12)),
    ]
    rows = tracking(snaps)
    assert [r.day.day for r in rows] == [14, 10]
    old = rows[1]
    assert (old.with_cost, old.cost, old.gain, old.everything) == (D(1100), D(800), D(300), D(1105))
    assert old.gain_pct == D(300) / D(800)
    assert len(tracking(snaps, limit=1)) == 1


def test_rsu_scenarios_and_picture():
    assert rsu_scenarios(None) == [] and rsu_scenarios(D(0)) == []
    s = rsu_scenarios(D("4.10"))
    assert [x.label for x in s] == ["½×", "Today", "2×", "3×", "5×", "8×", "10×"]
    assert [x.price for x in s][:3] == [D("2.05"), D("4.10"), D("8.20")]
    grant = even_schedule(D(4000), 2026, 4, 1)
    pic = rsu_picture(grant, D(10), D("0.4"), monthly_investing=D(2000))
    assert (pic.before_tax, pic.after_tax, pic.vested_units) == (D(40000), D(24000), D(1000))
    assert pic.months_of_investing == D(12)
    assert pic.next_vest is not None and pic.next_vest.year == 2027
    assert pic.company_value is None
    last = pic.rows[-1]
    assert (last.cumulative_units, last.cumulative_share, last.cumulative_value) == (
        D(4000),
        D(1),
        D(40000),
    )
    assert pic.rows[0].after_tax == D(6000)
    assert rsu_picture(grant, D(10), D("0.4")).months_of_investing is None


def test_short_money():
    assert short_money(D("4600000")) == "$4.60M"
    assert short_money(D("62500000")) == "$62.5M"
    assert short_money(D("625000000")) == "$625M"
    assert short_money(D("1200000000")) == "$1.20B"
    assert short_money(D("9450")) == "$9,450"
    assert short_money(D("-2000000")) == "−$2.00M"
    assert short_money(D(5), hidden=True) == "•••••"
    assert short_money(None) == "—"


def test_sparse_household_fills_the_investments_figures(tmp_path):
    ctx = AppContext(REAL, tmp_path / "real.db", new_key(), MemorySecretStore(), "keychain")
    today = datetime.now(UTC).astimezone().date()
    with ctx.open_db() as db:
        load(db, today, card=True, history_done=True)
        snap = build_app_snapshot(db, datetime.now(UTC), "real")
    h = snap.holdings
    assert h is not None
    assert h.buy_history, "monthly brokerage buys in the last four months"
    assert all(b.day >= today - timedelta(days=120) for b in h.buy_history)
    assert len(h.buy_history) >= len([b for b in h.buys if b.day >= today - timedelta(days=120)])
    assert h.tax_year is not None
    assert h.tracking and h.tracking[0].everything > 0
    # the brokerage dividend arrives as type "cash", subtype "dividend"
    assert h.dividends and h.dividends[0].yearly > 0
    move = market_move(list(h.positions), D(0))
    assert move.everything == h.totals.value
