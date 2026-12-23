"""A made-up household shaped like a first real sync (nothing here is anyone's real data).

Like real Plaid on day one:
- checking has 30 days (paychecks every two weeks, rent, groceries, Venmo in and out);
- savings has 3 months; the credit card has nothing yet (``card=True`` adds it, with
  Plaid's personal-finance categories, as if the history arrived);
- the Roth IRA and the brokerage report deposits, buys and dividends;
- three 401(k)s report holdings or only a balance, and no activity at all;
- the setup answers include a 401(k) amount per paycheck and a match.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D  # noqa: N817

from finance_core.models import (
    Account,
    AccountType,
    BalanceSnapshot,
    Holding,
    InvestmentTransaction,
    Security,
    TaxTreatment,
    Transaction,
)
from pyggy.connectors.base import AccountRecord, ConnectorResult
from pyggy.services.sync import store_result
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import planning
from pyggy.storage.repos.accounts import Connection

R, T = AccountType.RETIREMENT, TaxTreatment

ACCOUNTS = {
    "c1": [
        ("roth", "Roth IRA", R, T.ROTH),
        ("brk", "Individual Brokerage", AccountType.BROKERAGE, T.TAXABLE),
        ("sav", "High Yield Savings", AccountType.SAVINGS, T.NOT_APPLICABLE),
        ("k1", "Old Employer 401(k)", R, T.TAX_DEFERRED),
        ("k2", "Rollover 401(k)", R, T.TAX_DEFERRED),
    ],
    "c2": [("card", "Sapphire Card", AccountType.CREDIT_CARD, T.NOT_APPLICABLE)],
    "c3": [("k3", "Employer 401(k)", R, T.TAX_DEFERRED)],
    "c4": [("chk", "Everyday Checking", AccountType.CHECKING, T.NOT_APPLICABLE)],
}
BANKS = {
    "c1": "Harbor Investments",
    "c2": "Card Co",
    "c3": "Workplace Plans",
    "c4": "Main Street Bank",
}
BALANCES = {
    "roth": D("41250.10"),
    "brk": D("23880.42"),
    "sav": D("18200.00"),
    "k1": D("61400.00"),
    "k2": D("38990.55"),
    "card": D("1840.22"),
    "k3": D("88310.75"),
    "chk": D("6420.18"),
}
SECURITIES = [
    Security("s-fxaix", "FXAIX", "500 Index Fund", "mutual fund"),
    Security("s-vti", "VTI", "Total Stock Market ETF", "etf"),
    Security("s-vxus", "VXUS", "Total International ETF", "etf"),
    Security("s-spaxx", "SPAXX", "Government Money Market", "cash", True),
    Security("s-tdf", None, "Target Date 2060 Fund", "mutual fund"),
]


# key, merchant, Plaid category, amount, days before today of the latest charge, how many
# monthly charges (on the same day each month).
SUBSCRIPTIONS = [
    ("tel1", "Northside Mobile", "RENT_AND_UTILITIES_TELEPHONE", "-64.99", 9, 6),
    ("tel2", "Bluewave Wireless", "RENT_AND_UTILITIES_TELEPHONE", "-35.00", 16, 5),
    ("gym", "Ironworks Gym", "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS", "-49.00", 20, 6),
    ("mus", "Tunebox", "ENTERTAINMENT_MUSIC_AND_AUDIO", "-11.99", 13, 6),
    ("sw", "CodeShelf", "GENERAL_SERVICES_OTHER_GENERAL_SERVICES", "-9.00", 27, 6),
    ("climb", "Peak Climbing", "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS", "-72.00", 100, 4),
]


def _month_back(today: date, back: int, months: int) -> date:
    """``back`` days before today, then ``months`` calendar months earlier (same day)."""
    d = today - timedelta(days=back)
    y, m = d.year, d.month - months
    while m < 1:
        y, m = y - 1, m + 12
    return d.replace(year=y, month=m, day=min(d.day, 28))


def _t(tid, acct, day, amount, name, cat, merchant=""):
    from pyggy.connectors.plaid.mapping import category_name

    primary = cat.split("_")[0] if cat else ""
    for p in (
        "FOOD_AND_DRINK",
        "RENT_AND_UTILITIES",
        "GENERAL_MERCHANDISE",
        "LOAN_PAYMENTS",
        "TRANSFER_IN",
        "TRANSFER_OUT",
    ):
        if cat.startswith(p):
            primary = p
    category, _code = category_name({"detailed": cat, "primary": primary})
    return Transaction(
        category=category,
        id=f"plaid-{tid}",
        account_id=acct,
        posted=day,
        amount=D(amount),
        description=name,
        merchant=merchant,
        provider_category=cat,
    )


def load(db, today: date, *, card: bool = False, history_done: bool = False) -> None:
    now = min(
        datetime.combine(today, datetime.min.time(), tzinfo=UTC) + timedelta(hours=12),
        datetime.now(UTC) - timedelta(minutes=5),
    )
    for cid, bank in BANKS.items():
        acc_repo.upsert_connection(
            db, Connection(cid, "plaid", bank, environment="production", person=1)
        )
    for cid, rows in ACCOUNTS.items():
        records = tuple(
            AccountRecord(Account(aid, name, typ, tax, institution=BANKS[cid]), aid, aid[-2:])
            for aid, name, typ, tax in rows
        )
        balances = tuple(BalanceSnapshot(aid, now, BALANCES[aid]) for aid, *_ in rows)
        txns: list[Transaction] = []
        holdings: list[Holding] = []
        inv: list[InvestmentTransaction] = []
        if cid == "c4":
            for i, back in enumerate((26, 12)):
                txns.append(
                    _t(
                        f"pay{i}",
                        "chk",
                        today - timedelta(days=back),
                        "3104.55",
                        "ACME CORP PAYROLL",
                        "INCOME_WAGES",
                    )
                )
            txns += [
                _t(
                    "rent",
                    "chk",
                    today - timedelta(days=21),
                    "-2150.00",
                    "OAKWOOD APARTMENTS",
                    "RENT_AND_UTILITIES_RENT",
                ),
                _t(
                    "gro1",
                    "chk",
                    today - timedelta(days=18),
                    "-142.17",
                    "GREEN GROCER",
                    "FOOD_AND_DRINK_GROCERIES",
                    "Green Grocer",
                ),
                _t(
                    "gro2",
                    "chk",
                    today - timedelta(days=4),
                    "-96.40",
                    "GREEN GROCER",
                    "FOOD_AND_DRINK_GROCERIES",
                    "Green Grocer",
                ),
                _t(
                    "pow",
                    "chk",
                    today - timedelta(days=15),
                    "-88.31",
                    "CITY POWER",
                    "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY",
                ),
                _t(
                    "ven1",
                    "chk",
                    today - timedelta(days=10),
                    "45.00",
                    "VENMO CASHOUT",
                    "TRANSFER_IN_ACCOUNT_TRANSFER",
                    "Venmo",
                ),
                _t(
                    "ven2",
                    "chk",
                    today - timedelta(days=3),
                    "60.00",
                    "Venmo from a friend",
                    "TRANSFER_IN_DEPOSIT",
                    "Venmo",
                ),
                _t(
                    "venout",
                    "chk",
                    today - timedelta(days=8),
                    "-120.00",
                    "VENMO PAYMENT",
                    "TRANSFER_OUT_ACCOUNT_TRANSFER",
                    "Venmo",
                ),
                _t(
                    "ccpay",
                    "chk",
                    today - timedelta(days=6),
                    "-1210.44",
                    "CARD CO PAYMENT",
                    "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT",
                ),
            ]
        if cid == "c1":
            txns += [
                _t(
                    f"int{i}",
                    "sav",
                    today - timedelta(days=30 * i + 2),
                    "61.20",
                    "INTEREST",
                    "INCOME_INTEREST_EARNED",
                )
                for i in range(3)
            ]
            holdings += [
                Holding("roth", "s-fxaix", D("150.25"), D("230.10"), now, D("28000"), now),
                Holding("roth", "s-vxus", D("120"), D("68.15"), now, D("7200"), now),
                Holding("roth", "s-spaxx", D("435.62"), D("1"), now, None, now),
                Holding("brk", "s-vti", D("62.4"), D("312.40"), now, D("15400"), now),
                Holding("brk", "s-vxus", D("45"), D("68.15"), now, D("2900"), now),
                Holding("brk", "s-spaxx", D("1312.92"), D("1"), now, None, now),
                Holding("k2", "s-tdf", D("812.3"), D("48.00"), now, None, now),
            ]
            year = today.year
            # Roth: this year's full contribution in January, then invested.
            inv += [
                InvestmentTransaction(
                    "r-dep", "roth", date(year, 1, 6), "cash", D("7500"), subtype="deposit"
                ),
                InvestmentTransaction(
                    "r-buy",
                    "roth",
                    date(year, 1, 7),
                    "buy",
                    D("-7500"),
                    "s-fxaix",
                    D("33.2"),
                    D("225.9"),
                    subtype="buy",
                ),
                InvestmentTransaction(
                    "r-dep0", "roth", date(year - 1, 1, 8), "cash", D("7000"), subtype="deposit"
                ),
                InvestmentTransaction(
                    "r-buy0",
                    "roth",
                    date(year - 1, 1, 9),
                    "buy",
                    D("-7000"),
                    "s-fxaix",
                    D("35"),
                    D("200"),
                    subtype="buy",
                ),
            ]
            # Brokerage: $500 a month for the last 14 months, each invested.
            for m in range(14):
                d = (today.replace(day=1) - timedelta(days=30 * m)).replace(day=3)
                inv += [
                    InvestmentTransaction(
                        f"b-dep{m}", "brk", d, "cash", D("500"), subtype="deposit"
                    ),
                    InvestmentTransaction(
                        f"b-buy{m}",
                        "brk",
                        d + timedelta(days=1),
                        "buy",
                        D("-500"),
                        "s-vti",
                        D("1.7"),
                        D("294"),
                        subtype="buy",
                    ),
                ]
            inv.append(
                InvestmentTransaction(
                    "b-div",
                    "brk",
                    today - timedelta(days=20),
                    "cash",
                    D("48.20"),
                    "s-vti",
                    subtype="dividend",
                )
            )
        if cid == "c3":
            holdings.append(Holding("k3", "s-tdf", D("1839.8"), D("48.00"), now, None, now))
        if cid == "c2" and card:
            cats = [
                ("FOOD_AND_DRINK_RESTAURANT", "-64.20", "Corner Bistro"),
                ("ENTERTAINMENT_TV_AND_MOVIES", "-15.49", "StreamFlix"),
                ("GENERAL_MERCHANDISE_ONLINE_MARKETPLACES", "-82.10", "Shop Online"),
                ("TRANSPORTATION_GAS", "-48.75", "Fuel Stop"),
            ]
            for m in range(6):
                for j, (cat, amt, merch) in enumerate(cats):
                    d = today - timedelta(days=30 * m + 3 * j + 1)
                    txns.append(_t(f"cc{m}-{j}", "card", d, amt, merch.upper(), cat, merch))
            # Repeating charges for the recurring audit: two phone plans at once, a gym, music,
            # software, a yearly membership and a gym that stopped. All made up.
            for key, merch, cat, amt, back, months in SUBSCRIPTIONS:
                for m in range(months):
                    d = _month_back(today, back, m)
                    txns.append(_t(f"{key}{m}", "card", d, amt, merch.upper(), cat, merch))
            for i, back in enumerate((200, 565)):
                d = today - timedelta(days=back)
                txns.append(
                    _t(
                        f"club{i}",
                        "card",
                        d,
                        "-129.00",
                        "ROADSIDE CLUB",
                        "GENERAL_SERVICES_AUTOMOTIVE",
                        "Roadside Club",
                    )
                )
        store_result(
            db,
            ConnectorResult(
                Connection(cid, "plaid", BANKS[cid], environment="production", person=1),
                now,
                accounts=records,
                balances=balances,
                transactions=tuple(txns),
                securities=tuple(SECURITIES),
                holdings=tuple(holdings),
                investment_transactions=tuple(inv),
            ),
            "plaid",
        )
    planning.set_setting(db, "plaid_environment", "production")
    status = "HISTORICAL_UPDATE_COMPLETE" if history_done else "INITIAL_UPDATE_COMPLETE"
    planning.set_setting(db, "plaid_history", {cid: status for cid in BANKS})
    planning.set_setting(
        db,
        "profile",
        {
            "name": "Alex",
            "birth_year": 1994,
            "gross_income": "140000",
            "filing_status": "Single",
            "take_home_month": "6200",
            "match": {"answer": "Yes", "pct": "4", "per_paycheck": "950"},
            "retire_at_age": 55,
            "retirement_spending_goal": "80000",
            "homes": {"buy": True, "property": False},
            "household": "Just me",
            "has_kids": "No",
            "interview_done": today.isoformat(),
        },
    )
