from datetime import date
from decimal import Decimal

from finance_core.dates import Month
from finance_core.invested import invested_by_month
from finance_core.models import Account, AccountType, InvestmentTransaction, TaxTreatment

BRK = Account("brk", "Brokerage", AccountType.BROKERAGE, TaxTreatment.TAXABLE)
K = Account("k", "Employer 401(k)", AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED)
JAN, FEB = Month(2026, 1), Month(2026, 2)


def tx(i, d, kind, amount, sub=""):
    return InvestmentTransaction(i, "brk", d, kind, Decimal(amount), "s", subtype=sub)


def test_new_money_match_and_reinvested_are_separate():
    txns = [
        tx("1", date(2026, 1, 5), "buy", "-1000"),
        tx("2", date(2026, 1, 31), "dividend", "40", "dividend"),
        tx("3", date(2026, 2, 2), "buy", "-40", "dividend reinvestment"),
        tx("4", date(2026, 2, 10), "sell", "500"),
        tx("5", date(2026, 2, 11), "buy", "-700"),  # 500 from the sale, 200 new
    ]
    s = invested_by_month(
        months=[JAN, FEB],
        accounts={"brk": BRK, "k": K},
        investment_txns=txns,
        payroll_employee={JAN: Decimal(600), FEB: Decimal(600)},
        payroll_match={JAN: Decimal(300), FEB: Decimal(300)},
        payroll_account="k",
        moved_in_from_cash=Decimal(1500),
    )
    jan, feb = s.months
    assert (jan.from_pay, jan.match, jan.reinvested) == (1600, 300, 0)
    assert (feb.from_pay, feb.match, feb.reinvested) == (800, 300, 40)
    assert feb.outside_payroll == 200  # Finances leaves the 401(k) out
    assert s.waiting == 300  # 1,500 moved in, 1,200 bought with new money
    assert s.year_total(2026) == jan.total + feb.total == 3000
