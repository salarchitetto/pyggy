from datetime import date
from decimal import Decimal as Dec

from finance_core.property import (
    Loan,
    Property,
    enough_spending_adjustment,
    equity_path,
    interest_to_payoff,
    months_to_payoff,
    rental_net_month,
    this_month,
    typical_month,
)

LOAN = Loan(Dec("232304"), Dec("0.0425"), Dec("1500"))


def test_this_month_split() -> None:
    split = this_month(LOAN)
    assert split.interest == Dec("822.74")  # 232,304 x 4.25% / 12
    assert split.principal == Dec("677.26")


def test_payoff_and_paying_extra() -> None:
    base = months_to_payoff(LOAN)
    faster = months_to_payoff(LOAN, Dec(300))
    assert base is not None and faster is not None and faster < base
    assert 200 < base < 260
    saved = (interest_to_payoff(LOAN) or 0) - (interest_to_payoff(LOAN, Dec(300)) or 0)
    assert saved > 0
    assert months_to_payoff(Loan(Dec(100000), Dec("0.06"), Dec(400))) is None  # never pays off


def test_rental_net_and_typical_month() -> None:
    rental = Property(
        "r",
        "4 Mill Row",
        "rental",
        Dec(262000),
        Loan(Dec(141171), Dec("0.065"), Dec(1100)),
        tax_year=Dec(4200),
        insurance_year=Dec(1200),
        rent_month=Dec(2650),
        other_costs_month=Dec(390),
    )
    tm = typical_month(rental)
    assert tm.lines[0] == ("Rent received", Dec(2650))
    assert rental_net_month(rental) == tm.net
    assert tm.net == Dec(2650) - Dec(1100) - Dec(350) - Dec(100) - Dec(390)


def test_value_stays_flat_after_today() -> None:
    home = Property("h", "18 Alder Lane", "home", Dec(468000), LOAN)
    path = equity_path(home, date(2026, 12, 22), 6, 12)
    future = [v for d, v, _o in path if d > date(2026, 12, 22)]
    assert set(future) == {Dec(468000)}
    owed = [o for _d, _v, o in path]
    assert owed == sorted(owed, reverse=True)  # the loan only goes down


def test_enough_adjustment_rules() -> None:
    home = Property("h", "home", "home", Dec(400000), Loan(Dec(20000), Dec("0.04"), Dec(1500)))
    rental = Property(
        "r", "flat", "rental", Dec(200000), rent_month=Dec(1500), other_costs_month=Dec(500)
    )
    off, note = enough_spending_adjustment([home, rental], True, 2040, date(2026, 12, 22))
    assert off == Dec(1000) * 12 + Dec(1500) * 12 and "paid off" in note
    typed, _n = enough_spending_adjustment([home, rental], False, 2040, date(2026, 12, 22))
    assert typed == Dec(1000) * 12  # a typed-in retirement figure keeps the mortgage
