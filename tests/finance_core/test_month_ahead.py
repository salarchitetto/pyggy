"""The rest of the month and the next 30 days (made-up data)."""

from datetime import date, timedelta
from decimal import Decimal

from finance_core.models import Account, AccountType, Transaction, TxnKind
from finance_core.month_ahead import (
    balance_by_day,
    card_payment_bills,
    charge_kind,
    look_alikes,
    pace_breakdown,
    paycheck_flows,
    per_month,
    year_totals,
)
from finance_core.recurring import find_bills

CHK = Account("chk", "Checking", AccountType.CHECKING)
CARD = Account("card", "Blue Card", AccountType.CREDIT_CARD, institution="Blue Bank")
ACCTS = {a.id: a for a in (CHK, CARD)}
TODAY = date(2026, 12, 20)


def _t(i, day, amount, desc, account="chk", kind=TxnKind.SPENDING, **kw):
    return Transaction(f"t{i}", account, day, Decimal(amount), desc, kind=kind, **kw)


def _monthly(prefix, desc, amount, day, months, account="card", **kw):
    out = []
    for m in range(months):
        month = 12 - m
        out.append(_t(f"{prefix}{m}", date(2026, month, day), amount, desc, account, **kw))
    return out


def test_rent_and_bills_are_counted_once_in_the_pace():
    posted = [
        _t("rent", date(2026, 12, 1), "-2000", "OAK APTS", category="Rent"),
        *_monthly("gym", "IRON GYM", "-50", 5, 4),  # paid Dec 5: already paid
        *_monthly("tel", "CITY MOBILE", "-40", 28, 4)[1:],  # due Dec 28: still to come
        _t("g1", date(2026, 12, 3), "-100", "GROCER", "card"),
        _t("g2", date(2026, 12, 15), "-100", "GROCER", "card"),
    ]
    bills = find_bills(posted, ACCTS, TODAY)
    spent = Decimal(2250)  # rent + gym + groceries this month
    b = pace_breakdown(TODAY, spent, posted, ACCTS, bills)
    assert b.rent_paid == 2000 and b.bills_paid == 50
    assert b.everyday_spent == 200 and b.days_gone == 20 and b.days_left == 11
    assert b.per_day == 10 and b.everyday_rest == 110
    assert b.bills_to_come == 40 and b.bills_to_come_count == 1
    assert b.projected == spent + 40 + 110


def test_paychecks_from_how_often_youre_paid():
    posted = [
        _t("p1", TODAY - timedelta(days=22), "3000", "ACME PAYROLL", kind=TxnKind.INCOME),
        _t("p2", TODAY - timedelta(days=8), "3000", "ACME PAYROLL", kind=TxnKind.INCOME),
        _t("v", TODAY - timedelta(days=5), "40", "VENMO", kind=TxnKind.INCOME),
    ]
    flows = paycheck_flows(posted, ACCTS, TODAY, TODAY + timedelta(days=30))
    assert [d for d, _n, _a in flows] == [TODAY + timedelta(days=6), TODAY + timedelta(days=20)]
    assert all(a == 3000 and "est." in n for _d, n, a in flows)
    assert paycheck_flows(posted[1:], ACCTS, TODAY, TODAY + timedelta(days=30)) == []


def test_card_payment_expected_a_month_on_for_whats_on_the_card():
    pay = _t("cp", date(2026, 12, 10), "-900", "BLUE BANK PAYMENT", kind=TxnKind.CARD_PAYMENT)
    out = card_payment_bills([pay], ACCTS, {"card": Decimal("1234.56")}, [], TODAY)
    assert len(out) == 1
    assert out[0].next_due == date(2027, 1, 10) and out[0].amount == Decimal("1234.56")
    assert out[0].key == "CARD:card" and "Blue Card" in out[0].name
    assert card_payment_bills([pay], ACCTS, {"card": Decimal(0)}, [], TODAY) == []


def test_balance_by_day_and_audit_helpers():
    days = balance_by_day(Decimal(100), [(TODAY + timedelta(days=2), Decimal(-30))], TODAY, days=3)
    assert days == [100, 100, 70, 70]
    phone = "RENT_AND_UTILITIES_TELEPHONE"
    posted = [
        *_monthly("a", "CITY MOBILE", "-40", 3, 3, provider_category=phone),
        *_monthly("b", "HILL WIRELESS", "-25", 9, 3, provider_category=phone),
        *_monthly("c", "TUNES", "-10", 12, 3, category="Subscriptions"),
    ]
    totals = year_totals(posted, ACCTS, 2026)
    assert totals["CITY MOBILE"].total == 120 and totals["CITY MOBILE"].count == 3
    assert charge_kind(posted[0]) == "Phone" and charge_kind(posted[-1]) == "Subscriptions"
    bills = find_bills(posted, ACCTS, TODAY)
    assert {per_month(b) for b in bills} == {Decimal(40), Decimal(25), Decimal(10)}
    rows = [(b.name, totals[b.key].kind, per_month(b)) for b in bills]
    alike = [(k, sorted(names)) for k, names in look_alikes(rows)]
    assert alike == [("Phone", ["City Mobile", "Hill Wireless"])]
    stopped = [(n, k, None) for n, k, _m in rows]
    assert look_alikes(stopped) == []  # stopped charges are never doubled up
