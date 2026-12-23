"""Where it went, this year and against last: every figure from made-up transactions."""

from datetime import date, timedelta
from decimal import Decimal as D  # noqa: N817

from finance_core.dates import Month
from finance_core.models import Account, AccountType, Transaction, TxnKind
from pyggy.viewmodels.spending_year import (
    basis_note,
    build_year,
    compare_summary,
    group_of,
    short_money,
    signed_share,
    spending_months,
    year_summary,
)

TODAY = date(2026, 12, 21)
CARD = Account("card", "Everyday Card", AccountType.CREDIT_CARD)
CHK = Account("chk", "Main Checking", AccountType.CHECKING)
ACCOUNTS = {"card": CARD, "chk": CHK}
_n = 0


def txn(day, amount, category, merchant, kind=TxnKind.SPENDING, acct="card", code=""):
    global _n
    _n += 1
    return Transaction(
        f"t{_n}",
        acct,
        day,
        D(amount),
        merchant.upper(),
        merchant,
        category,
        provider_category=code,
        kind=kind,
    )


def household(start=date(2025, 1, 1)):
    rows = []
    day = start
    while day <= TODAY:
        if day.weekday() == 5:
            rows.append(txn(day, "-80", "Groceries", "Fresh Market"))
        if day.weekday() in (2, 4):
            rows.append(txn(day, "-5", "Coffee", "Bean Cafe"))
        if day.weekday() == 3:
            rows.append(txn(day, "-40", "Dining", "Noodle House"))
        if day.day == 1:
            rows.append(txn(day, "-2000", "Rent", "Oak Apartments", acct="chk"))
            rows.append(txn(day, "-30", "Shopping", "Parcel Hub"))
        if day.day == 15 and day.year == 2026:
            rows.append(txn(day, "-25", "Shopping", "Parcel Hub"))
        day += timedelta(days=1)
    rows += [
        txn(
            date(2026, 3, 3),
            "-25",
            "Transportation",
            "City Transit",
            code="TRANSPORTATION_PUBLIC_TRANSIT",
        ),
        txn(date(2026, 9, 14), "-1800", "Home", "Oakline Furniture"),
        txn(date(2026, 9, 20), "40", "Shopping", "Parcel Hub", kind=TxnKind.REFUND),
        txn(date(2026, 6, 10), "-900", "Travel", "Skyway Air"),
        txn(date(2025, 6, 10), "-600", "Travel", "Skyway Air"),
        txn(date(2026, 5, 2), "60", "", "Venmo", kind=TxnKind.FRIEND_REPAYMENT, acct="chk"),
        # never spending
        txn(date(2026, 4, 2), "-500", "", "Card Payment", kind=TxnKind.CARD_PAYMENT, acct="chk"),
        txn(date(2026, 4, 3), "3000", "", "Payroll", kind=TxnKind.INCOME, acct="chk"),
    ]
    return [t for t in rows if t.posted >= start]


def test_year_totals_shares_and_groups():
    rows = household()
    v = build_year(today=TODAY, posted=rows, accounts=ACCOUNTS)
    this_year = [t for t in rows if t.posted.year == 2026]
    spent = -sum(
        (t.amount for t in this_year if t.kind in (TxnKind.SPENDING, TxnKind.REFUND)), D(0)
    )
    assert v.total == spent
    assert sum((g.total for g in v.groups), D(0)) == v.total
    assert v.groups[0].name == "Rent & utilities"
    food = v.group("Food & drink")
    assert food is not None
    assert food.purchases == sum(
        1 for t in this_year if t.category in ("Groceries", "Coffee", "Dining")
    )
    assert food.months[11] > 0 and food.months[0] > 0
    assert "Groceries" in food.insight and "trips" in food.insight
    shopping = v.group("Shopping")
    assert shopping is not None and shopping.refunds == 40
    assert v.paid_back == 60
    assert v.accounts[0] == "Main Checking"


def test_insight_names_the_biggest_item_and_merchants_have_counts():
    v = build_year(today=TODAY, posted=household(), accounts=ACCOUNTS)
    parcel = v.group("Shopping").merchants[0]
    assert parcel.name == "Parcel Hub" and parcel.count == 24
    home = v.group("Home")
    assert home.purchases == 1 and home.per_month is not None


def test_fun_facts_only_when_the_data_holds_them():
    v = build_year(today=TODAY, posted=household(), accounts=ACCOUNTS)
    titles = [f.title for f in v.facts]
    assert "Bean Cafe visits" in titles  # the most-visited place
    assert "Parcel Hub orders" in titles
    assert "Biggest purchase" in titles
    assert "Coffee runs" not in titles  # all at one place, already said
    assert "Rides and transit" not in titles  # one ride isn't a fact
    assert "Fitness" not in titles


def test_against_last_year_uses_the_same_days_and_before_repayments():
    rows = household()
    v = build_year(today=TODAY, posted=rows, accounts=ACCOUNTS)
    c = v.compare
    assert c is not None and c.start == date(2026, 1, 1)
    last = -sum(
        (
            t.amount
            for t in rows
            if date(2025, 1, 1) <= t.posted <= date(2025, 12, 21) and t.kind is TxnKind.SPENDING
        ),
        D(0),
    )
    assert c.before_last == last
    assert c.after_this == c.before_this - 60
    travel = next(line for line in c.lines if line.name == "Travel")
    assert (travel.last, travel.this) == (600, 900)
    home = next(line for line in c.lines if line.name == "Home")
    assert home.change_share is None  # new
    # travel and the one-off furniture are left out of everyday spending
    assert c.everyday_this == c.before_this - 900 - 1800
    assert "more" in compare_summary(v, False)


def test_short_history_compares_only_complete_stretches():
    rows = household(start=date(2025, 6, 20))
    v = build_year(today=TODAY, posted=rows, accounts=ACCOUNTS)
    assert v.compare is not None and v.compare.start == date(2026, 7, 1)
    v = build_year(today=TODAY, posted=household(start=date(2026, 3, 5)), accounts=ACCOUNTS)
    assert v.compare is None and "records start Mar 5" in v.compare_note
    assert v.records_start == date(2026, 3, 5)
    assert "records start Mar 5" in basis_note(v, False)


def test_hidden_amounts_never_show_figures():
    v = build_year(today=TODAY, posted=household(), accounts=ACCOUNTS, hidden=True)
    text = " ".join(
        [year_summary(v, True), basis_note(v, True)]
        + [g.insight for g in v.groups]
        + [f.detail for f in v.facts]
    )
    assert "$" not in text


def test_one_month_in_the_same_layout_with_its_year_beside_it():
    rows = household()
    year = build_year(today=TODAY, posted=rows, accounts=ACCOUNTS)
    sept = build_year(today=TODAY, posted=rows, accounts=ACCOUNTS, month=Month(2026, 9))
    assert (sept.start, sept.end) == (date(2026, 9, 1), date(2026, 9, 30)) and not sept.so_far
    assert sept.name == "September 2026" and sept.compare is None
    home = sept.group("Home")
    assert home is not None and home.total == 1800 and home.per_month is None
    # The card's twelve months are the whole year's, so the month sits in context.
    groceries = sept.group("Food & drink")
    whole = year.group("Food & drink")
    assert groceries is not None and whole is not None and groceries.months == whole.months
    assert groceries.total == groceries.months[8]
    assert sum(g.total for g in sept.groups) == sept.total
    assert year_summary(sept, False).startswith("You spent $") and "September 2026" in (
        year_summary(sept, False)
    )
    dec = build_year(today=TODAY, posted=rows, accounts=ACCOUNTS, month=Month(2026, 12))
    assert dec.so_far and dec.end == TODAY and "so far" in year_summary(dec, False)
    last_june = build_year(today=TODAY, posted=rows, accounts=ACCOUNTS, month=Month(2025, 6))
    travel = last_june.group("Travel")
    assert travel is not None and travel.total == 600 and last_june.year == 2025


def test_months_to_pick_are_this_year_and_last_newest_first():
    months = spending_months(household(), ACCOUNTS, TODAY)
    assert months[0] == Month(2026, 12) and months[-1] == Month(2025, 1) and len(months) == 24


def test_nothing_spent_yet():
    v = build_year(today=TODAY, posted=[], accounts=ACCOUNTS)
    assert v.groups == () and v.compare is None
    assert "No spending" in year_summary(v, False)


def test_formatting_helpers():
    assert group_of("Coffee") == "Food & drink"
    assert group_of("Board games") == "Board games"
    assert short_money(D("8123"), False, signed=True) == "+$8.1k"
    assert short_money(D("-12500"), False, signed=True) == "−$12k"
    assert short_money(D("247"), False, signed=True) == "+$247"
    assert signed_share(D("0.86")) == "+86%"
    assert signed_share(D("-0.004")) == "0%"
