from datetime import date, timedelta
from decimal import Decimal

from finance_core.budget import category_budgets, group_small, month_pace, typical_by_category
from finance_core.dates import Month
from finance_core.ledger.real_spending import MonthlySpending
from finance_core.models import Account, AccountType, Transaction, TxnKind
from finance_core.recurring import due_within, find_bills

CHK = Account("chk", "Checking", AccountType.CHECKING)
CARD = Account("card", "Blue Card", AccountType.CREDIT_CARD, institution="Blue Bank")
ACCTS = {a.id: a for a in (CHK, CARD)}


def ms(month, **cats):
    by = {k: Decimal(v) for k, v in cats.items()}
    return MonthlySpending(month, by, sum(by.values(), Decimal(0)))


def test_typical_month_is_the_median():
    hist = [
        ms(Month(2026, m), Groceries=v)
        for m, v in zip(range(1, 6), [100, 900, 120, 110, 130], strict=True)
    ]
    assert typical_by_category(hist)["Groceries"] == Decimal(120)


def test_category_budgets_user_overrides_and_grouping():
    hist = [ms(Month(2026, m), Rent=2000, Dining=300, Gifts=50) for m in range(1, 13)]
    now = ms(Month(2027, 1), Rent=2000, Dining=350)
    rows = category_budgets(now, hist, {"Dining": Decimal(250)})
    by = {r.category: r for r in rows}
    assert by["Dining"].budget == 250 and not by["Dining"].is_estimate and by["Dining"].over
    assert by["Rent"].is_estimate and by["Rent"].left == 0
    assert rows[0].category == "Rent"
    many = [r for r in rows] * 5
    grouped = group_small(many, keep=3)
    assert len(grouped) == 4 and grouped[-1].category == "Everything else"


def _t(i, day, amount, desc, account="chk", kind=TxnKind.SPENDING, **kw):
    return Transaction(f"t{i}", account, day, Decimal(amount), desc, kind=kind, **kw)


def test_pace_uses_typical_rest_of_month():
    txns = []
    for m in range(6, 12):  # Jun-Nov: rent on the 1st, 600 spent after the 20th
        txns.append(_t(m * 10, date(2026, m, 1), "-2000", "RENT", category="Rent"))
        txns.append(_t(m * 10 + 1, date(2026, m, 25), "-600", "SHOP"))
    pace = month_pace(date(2026, 12, 21), Decimal(3000), Decimal(4000), txns)
    assert pace.projected == Decimal("3600.00") and pace.difference == Decimal("400.00")
    assert pace.reliable and pace.days_left == 10
    assert not month_pace(date(2026, 12, 3), Decimal(1), Decimal(1), txns).reliable


def test_bills_rent_by_check_or_ach_card_payment_and_stopped():
    txns = []
    i = 0
    for m in range(6, 12):
        i += 1
        if m % 2:
            txns.append(_t(i, date(2026, m, 1), "-2000", "MAPLE APTS ACH RENT", category="Rent"))
        else:
            txns.append(_t(i, date(2026, m, 1), "-2000", "CHECK 10", kind=TxnKind.RENT_BY_CHECK))
        i += 1
        amt = str(-(300 + m * 10))
        txns.append(_t(i, date(2026, m, 20), amt, "BLUE BANK AUTOPAY", kind=TxnKind.CARD_PAYMENT))
        i += 1
        txns.append(
            _t(
                i,
                date(2026, m, 21),
                amt[1:],
                "PAYMENT THANK YOU",
                account="card",
                kind=TxnKind.CARD_PAYMENT,
            )
        )
        i += 1
        txns.append(_t(i, date(2026, m, 9), str(-(90 + m * 7)), "CITY ELECTRIC"))
    for m in (1, 2, 3):  # a gym last paid in March: stopped
        i += 1
        txns.append(_t(i, date(2026, m, 5), "-49", "IRONWORKS GYM"))
    today = date(2026, 12, 15)
    bills = {b.name: b for b in find_bills(txns, ACCTS, today)}
    assert bills["Rent"].next_due == date(2027, 1, 1)
    assert bills["Blue Card"].amount == Decimal(410)  # the latest statement payment
    assert "City Electric" in bills and bills["City Electric"].amount == Decimal(160)
    assert bills["Ironworks Gym"].stopped
    due = {b.name for b in due_within(list(bills.values()), today)}
    assert due == {"Rent", "Blue Card", "City Electric"}


def test_weekly_groceries_are_not_bills():
    txns = [
        _t(i, date(2026, 1, 1) + timedelta(days=7 * i), "-120", "GREEN GROCER") for i in range(20)
    ]
    assert find_bills(txns, ACCTS, date(2026, 6, 1)) == []
