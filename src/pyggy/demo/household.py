"""A fully fictional demo household, so anyone can run pyggy without real accounts.

Jordan Example (32) and partner Riley Example (31) rent an apartment together. Jordan's
accounts are "linked". Riley pays 40% of the rent by Zelle. All names, institutions,
merchants, amounts and prices are made up. Fund tickers are only labels. The data is
deterministic for a given end date (fixed random seed).

What it exercises on purpose:
- card payments paid from checking (must not double-count with the purchases),
- transfers to savings, a brokerage and a Roth IRA (not spending),
- the partner's rent share, including one month when rent was paid early,
- rent paid by check in some months, plus one untagged check left for the review queue,
- friend repayments by Venmo, pending card charges, a cancelled gym membership,
- yearly subscriptions, travel one-offs, payroll 401(k) with an employer match and an HSA.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

from finance_core.dates import Month, PayFrequency, month_range, pay_dates
from finance_core.ledger.rules import Direction, Rule
from finance_core.models import (
    Account,
    AccountKind,
    AccountType,
    BalanceSnapshot,
    Holding,
    InvestmentTransaction,
    Owner,
    Security,
    TaxTreatment,
    Transaction,
    TxnKind,
)
from finance_core.payroll import PayrollConfig, contributions
from pyggy.connectors.base import AccountRecord, ConnectorResult
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.repos.ledger import Override
from pyggy.storage.repos.planning import NetWorthPoint

SEED = 2026
MONTHS = 24
SOURCE = "demo"
CENT = Decimal("0.01")

CONNECTION = Connection(id="demo-conn", connector=SOURCE, institution="Demo Bank & Brokerage")

CHK = Account("demo-chk", "Everyday Checking", AccountType.CHECKING, institution="Demo Bank")
SAV = Account("demo-sav", "High-Yield Savings", AccountType.SAVINGS, institution="Demo Bank")
CARD1 = Account("demo-card1", "Rewards Card", AccountType.CREDIT_CARD, institution="Demo Card Co")
CARD2 = Account("demo-card2", "Travel Card", AccountType.CREDIT_CARD, institution="Demo Card Co")
BRK = Account(
    "demo-brk",
    "Taxable Brokerage",
    AccountType.BROKERAGE,
    TaxTreatment.TAXABLE,
    institution="Demo Brokerage",
)
K401 = Account(
    "demo-401k",
    "Employer 401(k)",
    AccountType.RETIREMENT,
    TaxTreatment.TAX_DEFERRED,
    institution="Demo Retirement Services",
    kind=AccountKind.WORKPLACE,
)
ROTH = Account(
    "demo-roth",
    "Roth IRA",
    AccountType.RETIREMENT,
    TaxTreatment.ROTH,
    institution="Demo Brokerage",
    kind=AccountKind.ROTH_IRA,
)
HSA = Account(
    "demo-hsa",
    "Health Savings Account",
    AccountType.HSA,
    TaxTreatment.HSA,
    institution="Demo Health Bank",
)
LINKED = (CHK, SAV, CARD1, CARD2, BRK, K401, ROTH, HSA)

SECURITIES = (
    Security("demo-sec-vti", "VTI", "Total US Stock Market ETF (demo)", "etf"),
    Security("demo-sec-vxus", "VXUS", "Total International Stock ETF (demo)", "etf"),
    Security("demo-sec-bnd", "BND", "Total Bond Market ETF (demo)", "etf"),
    Security("demo-sec-td2060", None, "Target Retirement 2060 Trust (demo)", "mutual_fund"),
    Security("demo-sec-mm", None, "HSA Money Market (demo)", "cash", is_cash_equivalent=True),
    Security("demo-sec-cash", None, "Brokerage cash (demo)", "cash", is_cash_equivalent=True),
)
# Fictional prices at the end date: illustrative only.
PRICES = {
    "demo-sec-vti": Decimal("312.40"),
    "demo-sec-vxus": Decimal("68.15"),
    "demo-sec-bnd": Decimal("73.90"),
    "demo-sec-td2060": Decimal("58.22"),
    "demo-sec-mm": Decimal("1"),
    "demo-sec-cash": Decimal("1"),
}
ALLOCATIONS = {
    BRK.id: {
        "demo-sec-vti": "0.60",
        "demo-sec-vxus": "0.25",
        "demo-sec-bnd": "0.13",
        "demo-sec-cash": "0.02",
    },
    K401.id: {"demo-sec-td2060": "1"},
    ROTH.id: {"demo-sec-vti": "0.70", "demo-sec-vxus": "0.30"},
    HSA.id: {"demo-sec-mm": "0.20", "demo-sec-vti": "0.80"},
}

PAYROLL = PayrollConfig(
    owner=Owner.PERSON_1,
    frequency=PayFrequency.SEMIMONTHLY,
    anchor_payday=date(2025, 1, 15),
    gross_per_paycheck=Decimal("6875.00"),  # $165,000 / year
    employee_pretax=Decimal("800.00"),
    hsa_payroll=Decimal("150.00"),
    match_rate=Decimal("0.5"),
    match_cap_pct=Decimal("0.06"),
    annual_employee_limit=Decimal("23500"),
)
TAKE_HOME = Decimal("4012.37")
RENT = Decimal("3400.00")
PARTNER_SHARE = Decimal("1360.00")  # 40%

RULES = (
    Rule(
        "demo-rule-riley",
        kind=TxnKind.PARTNER_RENT_SHARE,
        description_contains="zelle from riley example",
        direction=Direction.IN,
    ),
    Rule(
        "demo-rule-sam",
        kind=TxnKind.FRIEND_REPAYMENT,
        description_contains="venmo from sam",
        direction=Direction.IN,
    ),
)

START_BALANCES = {
    CHK.id: Decimal("6200.00"),
    SAV.id: Decimal("14800.00"),
    CARD1.id: Decimal(0),
    CARD2.id: Decimal(0),
    BRK.id: Decimal("24500.00"),
    K401.id: Decimal("61000.00"),
    ROTH.id: Decimal("29800.00"),
    HSA.id: Decimal("4900.00"),
}


# Fictional towns and listings for the Home tab (names from the design canvas).
TOWNS = [
    {
        "name": "Alder Falls",
        "state": "NJ",
        "price": "341000",
        "tax_rate": "1.62",
        "commute": 38,
        "over_asking": "2",
    },
    {
        "name": "Marsh Hollow",
        "state": "NJ",
        "price": "362000",
        "tax_rate": "1.48",
        "commute": 31,
        "over_asking": "3",
    },
    {
        "name": "Pinmere",
        "state": "NJ",
        "price": "385000",
        "tax_rate": "1.35",
        "commute": 27,
        "over_asking": "4",
    },
    {
        "name": "Tarrow Bridge",
        "state": "NJ",
        "price": "418000",
        "tax_rate": "1.21",
        "commute": 22,
        "over_asking": "5",
    },
    {
        "name": "Copsey",
        "state": "NJ",
        "price": "446000",
        "tax_rate": "1.30",
        "commute": 18,
        "over_asking": "6",
    },
]
LISTINGS = [
    ("14 Fennel Row", "Alder Falls", 318000, 3, 2, 1420, 41),
    ("208 Quarry Steps", "Alder Falls", 329500, 3, 1, 1380, 12),
    ("7 Larder Lane", "Marsh Hollow", 344000, 2, 2, 1210, 23),
    ("51 Millrace Court", "Alder Falls", 352000, 4, 2, 1760, 6),
    ("3 Orchard Tier", "Marsh Hollow", 359900, 3, 2, 1505, 9),
    ("96 Saltbox Road", "Pinmere", 372000, 3, 1, 1340, 30),
    ("22 Heron Close", "Pinmere", 385000, 3, 2, 1520, 4),
    ("118 Tollgate Walk", "Marsh Hollow", 389000, 4, 2, 1840, 17),
    ("5 Lantern Yard", "Pinmere", 396500, 3, 2, 1610, 2),
    ("40 Bobbin Street", "Tarrow Bridge", 405000, 2, 2, 1190, 55),
    ("12 Weir View", "Tarrow Bridge", 419000, 3, 2, 1470, 11),
    ("63 Chandler Rise", "Copsey", 428000, 3, 2, 1390, 8),
    ("9 Teasel Bank", "Tarrow Bridge", 441000, 4, 3, 1905, 20),
    ("27 Beacon Mews", "Copsey", 455000, 3, 2, 1555, 3),
]


@dataclass
class DemoHousehold:
    result: ConnectorResult
    manual_accounts: list[tuple[Account, list[BalanceSnapshot]]]
    payroll: dict[str, PayrollConfig]
    rules: tuple[Rule, ...]
    overrides: list[Override]
    networth_history: list[NetWorthPoint]
    profile: dict[str, object] = field(default_factory=dict)


def _q(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_EVEN)


class _Builder:
    def __init__(self, end: date) -> None:
        self.rng = random.Random(SEED)  # noqa: S311 - demo data, not security
        self.end = end
        self.end_month = Month.of(end)
        self.start_month = self.end_month.shift(-(MONTHS - 1))
        self.start = self.start_month.first_day
        self.txns: list[Transaction] = []
        self.inv_txns: list[InvestmentTransaction] = []
        self.overrides: list[Override] = []
        self._n = 0

    def add(self, account: Account, day: date, amount: Decimal, desc: str, **kw: object) -> str:
        if day > self.end or day < self.start:
            return ""
        self._n += 1
        txn_id = f"demo-t{self._n:05d}"
        self.txns.append(Transaction(txn_id, account.id, day, amount, desc, **kw))  # type: ignore[arg-type]
        return txn_id

    def money(self, lo: float, hi: float) -> Decimal:
        return _q(self.rng.uniform(lo, hi))

    def day_in(self, m: Month, lo: int = 1, hi: int = 28) -> date:
        return date(m.year, m.month, self.rng.randint(lo, min(hi, m.last_day.day)))

    # -- spending on cards --------------------------------------------------
    def card_spending(self, m: Month, idx: int) -> None:
        r = self.rng
        for week in range(4):
            d = date(m.year, m.month, min(1 + week * 7 + r.randint(0, 5), m.last_day.day))
            store = r.choice(["Green Basket Market", "Corner Fresh Grocers", "Harvest Lane Foods"])
            self.add(
                CARD1, d, -self.money(85, 185), store.upper(), merchant=store, category="Groceries"
            )
        for _ in range(r.randint(5, 9)):
            place = r.choice(
                [
                    "Luna Noodle Bar",
                    "Oak & Ember Grill",
                    "Taco Orbit",
                    "Blue Fern Cafe",
                    "Pizzeria Nove",
                ]
            )
            self.add(
                CARD2,
                self.day_in(m),
                -self.money(18, 95),
                place.upper(),
                merchant=place,
                category="Dining",
            )
        for _ in range(r.randint(6, 12)):
            self.add(
                CARD1,
                self.day_in(m),
                -self.money(3.75, 7.5),
                "BEANLINE COFFEE",
                merchant="Beanline Coffee",
                category="Coffee",
            )
        self.add(
            CARD1,
            self.day_in(m, 8, 12),
            -self.money(70, 165),
            "METRO POWER & LIGHT",
            merchant="Metro Power & Light",
            category="Utilities",
        )
        self.add(
            CARD1,
            date(m.year, m.month, 14),
            Decimal("-70.00"),
            "FASTLINE INTERNET",
            merchant="Fastline Internet",
            category="Utilities",
        )
        self.add(
            CARD1,
            date(m.year, m.month, 18),
            Decimal("-85.00"),
            "SIGNALWAVE MOBILE",
            merchant="Signalwave Mobile",
            category="Phone",
        )
        self.add(
            CARD2,
            date(m.year, m.month, 3),
            Decimal("-15.49"),
            "STREAMBOX",
            merchant="Streambox",
            category="Subscriptions",
        )
        self.add(
            CARD2,
            date(m.year, m.month, 9),
            Decimal("-10.99"),
            "TUNEPOOL MUSIC",
            merchant="Tunepool Music",
            category="Subscriptions",
        )
        if idx < 14:  # gym cancelled after 14 months: "stopped" recurring charge
            self.add(
                CARD1,
                date(m.year, m.month, 5),
                Decimal("-49.00"),
                "IRONWORKS GYM",
                merchant="Ironworks Gym",
                category="Fitness",
            )
        if m.month == 4:  # yearly subscription
            self.add(
                CARD2,
                date(m.year, 4, 22),
                Decimal("-99.00"),
                "NOTEFORGE ANNUAL PLAN",
                merchant="Noteforge",
                category="Subscriptions",
            )
        for _ in range(r.randint(2, 6)):
            self.add(
                CARD1,
                self.day_in(m),
                -self.money(12, 140),
                "TRANSITCARD RELOAD",
                merchant="Metro Transit",
                category="Transportation",
            )
        for _ in range(r.randint(1, 4)):
            shop = r.choice(["Parcel Planet", "Hearth & Home Goods", "Threadline Apparel"])
            self.add(
                CARD2,
                self.day_in(m),
                -self.money(20, 220),
                shop.upper(),
                merchant=shop,
                category="Shopping",
            )
        if m.month in (6, 11):  # travel one-offs
            self.add(
                CARD2,
                self.day_in(m, 2, 10),
                -self.money(480, 720),
                "SKYHOP AIRLINES",
                merchant="SkyHop Airlines",
                category="Travel",
            )
            self.add(
                CARD2,
                self.day_in(m, 15, 25),
                -self.money(350, 900),
                "HARBORVIEW INN",
                merchant="Harborview Inn",
                category="Travel",
            )
        if m.month == 12:
            for _ in range(3):
                self.add(
                    CARD2,
                    self.day_in(m, 1, 20),
                    -self.money(40, 260),
                    "PARCEL PLANET",
                    merchant="Parcel Planet",
                    category="Gifts",
                )
        if r.random() < 0.35:  # refund
            self.add(
                CARD2,
                self.day_in(m),
                self.money(15, 60),
                "PARCEL PLANET REFUND",
                merchant="Parcel Planet",
                category="Shopping",
            )

    # -- checking -------------------------------------------------------------
    def checking(self, m: Month, idx: int) -> None:
        for payday in pay_dates(
            PayFrequency.SEMIMONTHLY, PAYROLL.anchor_payday, m.first_day, m.last_day
        ):
            self.add(
                CHK,
                payday,
                TAKE_HOME,
                "EXAMPLE CORP PAYROLL DIRECT DEP",
                merchant="Example Corp",
                provider_category="INCOME_WAGES",
            )

        prepaid_next = idx == 9  # rent for month 11 paid early, in month 10
        skipped = idx == 10
        by_check = idx % 5 == 3
        if not skipped:
            self._rent(m, idx, by_check)
            if prepaid_next:
                self._rent(m, idx, by_check=False, day=24, note=" (NEXT MONTH)")
        # Riley's 40% share arrives every month, including the month rent was prepaid.
        self.add(
            CHK,
            date(m.year, m.month, 2),
            PARTNER_SHARE,
            "ZELLE FROM RILEY EXAMPLE",
            provider_category="TRANSFER_IN",
        )

        # Savings, brokerage and Roth IRA transfers (each has a matching inflow)
        self._move(CHK, SAV, date(m.year, m.month, 3), Decimal("500.00"), "TRANSFER TO SAVINGS")
        self._move(
            CHK, BRK, date(m.year, m.month, 16), Decimal("1000.00"), "DEMO BROKERAGE ACH CONTRIB"
        )
        self._move(
            CHK, ROTH, date(m.year, m.month, 17), Decimal("583.00"), "DEMO BROKERAGE ROTH CONTRIB"
        )
        rate = Decimal("0.0035")
        self.add(
            SAV,
            m.last_day,
            _q(Decimal(15000 + idx * 600) * rate),
            "INTEREST PAYMENT",
            provider_category="INCOME_INTEREST_EARNED",
        )

        if self.rng.random() < 0.45:  # a friend pays back their half of dinner
            self.add(
                CHK,
                self.day_in(m),
                self.money(25, 80),
                "VENMO FROM SAM FRIEND",
                provider_category="TRANSFER_IN",
            )
        if idx == MONTHS - 2:  # unexplained inflow left for the review queue
            self.add(
                CHK,
                self.day_in(m, 5, 20),
                Decimal("240.00"),
                "VENMO CASHOUT",
                provider_category="TRANSFER_IN",
            )
        if m.month == 3:
            self.add(
                CHK,
                date(m.year, 3, 12),
                Decimal("-430.00"),
                "CITY WATER & SEWER",
                merchant="City Water",
                category="Utilities",
            )

    def _rent(self, m: Month, idx: int, by_check: bool, day: int = 1, note: str = "") -> None:
        d = date(m.year, m.month, day)
        if by_check:
            number = str(1040 + idx)
            txn_id = self.add(CHK, d, -RENT, f"CHECK {number}", check_number=number)
            # The user tagged all but the latest check. That one stays in the review queue.
            if txn_id and idx < MONTHS - 3:
                self.overrides.append(Override(txn_id, TxnKind.RENT_BY_CHECK, "Rent"))
        else:
            self.add(
                CHK,
                d,
                -RENT,
                f"MAPLE COURT APTS ACH RENT{note}",
                merchant="Maple Court Apartments",
                category="Rent",
                provider_category="RENT_AND_UTILITIES_RENT",
            )

    def _move(self, src: Account, dst: Account, d: date, amount: Decimal, desc: str) -> None:
        self.add(src, d, -amount, desc, provider_category="TRANSFER_OUT")
        self.add(dst, d + timedelta(days=1), amount, desc, provider_category="TRANSFER_IN")

    def card_payments(self) -> None:
        """Pay each card's previous-month total on the 20th, from checking."""
        for card in (CARD1, CARD2):
            for m in month_range(self.start_month, self.end_month):
                prev = m.shift(-1)
                total = -sum(
                    (
                        t.amount
                        for t in self.txns
                        if t.account_id == card.id
                        and t.posted in prev
                        and t.description != "PAYMENT THANK YOU"  # purchases and refunds only
                    ),
                    Decimal(0),
                )
                if total <= 0:
                    continue
                d = date(m.year, m.month, 20)
                self.add(
                    CHK,
                    d,
                    -total,
                    f"{card.institution.upper()} AUTOPAY",
                    provider_category="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT",
                )
                self.add(
                    card,
                    d + timedelta(days=1),
                    total,
                    "PAYMENT THANK YOU",
                    provider_category="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT",
                )

    def pending(self) -> None:
        """Two pending charges in the last days; one already posted at a different amount."""
        p1 = self.add(
            CARD2,
            self.end - timedelta(days=2),
            Decimal("-42.10"),
            "OAK & EMBER GRILL",
            merchant="Oak & Ember Grill",
            category="Dining",
            pending=True,
        )
        self.add(
            CARD2,
            self.end - timedelta(days=1),
            Decimal("-50.52"),
            "OAK & EMBER GRILL",
            merchant="Oak & Ember Grill",
            category="Dining",
            pending_transaction_id=p1,
        )
        self.add(
            CARD1,
            self.end,
            Decimal("-63.18"),
            "GREEN BASKET MARKET",
            merchant="Green Basket Market",
            category="Groceries",
            pending=True,
        )


def _end_of_day(d: date) -> datetime:
    return datetime.combine(d, time(23, 0), UTC)


def build_demo(end: date | None = None) -> DemoHousehold:
    end = end or datetime.now(UTC).date()
    b = _Builder(end)
    months = list(month_range(b.start_month, b.end_month))
    for idx, m in enumerate(months):
        b.card_spending(m, idx)
        b.checking(m, idx)
    b.card_payments()
    b.pending()

    # Balances: month-end snapshots for cash and cards, built from the transactions.
    balances: list[BalanceSnapshot] = []
    fetched_at = _end_of_day(end)
    snapshot_days = [m.last_day for m in months[:-1]] + [end]
    posted = [t for t in b.txns if not t.pending]
    for acct in (CHK, SAV, CARD1, CARD2):
        for d in snapshot_days:
            flow = sum(
                (t.amount for t in posted if t.account_id == acct.id and t.posted <= d), Decimal(0)
            )
            value = START_BALANCES[acct.id] + flow
            current = -value if acct.is_liability else value  # cards: amount owed
            balances.append(BalanceSnapshot(acct.id, _end_of_day(d), current, None, SOURCE))

    # Investment accounts: contributions plus a made-up monthly market return.
    paychecks = contributions(PAYROLL, b.start, end)
    inv_value = {a.id: START_BALANCES[a.id] for a in (BRK, K401, ROTH, HSA)}
    for idx, m in enumerate(months):
        market = Decimal(str(round(b.rng.gauss(0.006, 0.03), 4)))
        for acct_id in inv_value:
            inv_value[acct_id] *= 1 + (market * (Decimal("0.4") if acct_id == HSA.id else 1))
        inv_value[BRK.id] += 1000
        inv_value[ROTH.id] += 583
        for c in paychecks:
            if c.payday in m:
                inv_value[K401.id] += c.employee_pretax + c.employee_roth + c.employer_match
                inv_value[HSA.id] += c.hsa
        d = snapshot_days[idx]
        for acct_id, v in inv_value.items():
            balances.append(BalanceSnapshot(acct_id, _end_of_day(d), _q(v), None, SOURCE))
        # monthly buy and quarterly dividend in the brokerage
        buy_day = date(m.year, m.month, min(18, m.last_day.day))
        if buy_day <= end:
            # Fictional past price: lower further back, with some wobble.
            months_back = len(months) - 1 - idx
            wobble = Decimal(str(round(b.rng.uniform(-0.03, 0.03), 4)))
            past_price = _q(PRICES["demo-sec-vti"] * (1 - Decimal("0.011") * months_back + wobble))
            qty = (Decimal(1000) / past_price).quantize(Decimal("0.0001"))
            b.inv_txns.append(
                InvestmentTransaction(
                    f"demo-inv-buy-{idx}",
                    BRK.id,
                    buy_day,
                    "buy",
                    -_q(qty * past_price),
                    "demo-sec-vti",
                    qty,
                    past_price,
                    "BUY VTI",
                )
            )
        if m.month in (3, 6, 9, 12) and m.last_day <= end:
            b.inv_txns.append(
                InvestmentTransaction(
                    f"demo-inv-div-{idx}",
                    BRK.id,
                    m.last_day,
                    "dividend",
                    _q(inv_value[BRK.id] * Decimal("0.0042")),
                    "demo-sec-vti",
                    Decimal(0),
                    None,
                    "DIVIDEND VTI",
                )
            )

    holdings: list[Holding] = []
    for acct_id, alloc in ALLOCATIONS.items():
        total = _q(inv_value[acct_id])
        for sec_id, share in alloc.items():
            price = PRICES[sec_id]
            qty = (total * Decimal(share) / price).quantize(Decimal("0.0001"))
            # Fictional cost basis; the 401(k) fund has none, to show "$ paid" entry.
            share_paid = {BRK.id: "0.82", ROTH.id: "0.78", HSA.id: "0.88"}.get(acct_id)
            if sec_id in ("demo-sec-mm", "demo-sec-cash"):
                share_paid = None  # cash is worth what was put in
            basis = _q(qty * price * Decimal(share_paid)) if share_paid else None
            holdings.append(Holding(acct_id, sec_id, qty, price, fetched_at, basis, fetched_at))

    result = ConnectorResult(
        connection=CONNECTION,
        fetched_at=fetched_at,
        accounts=tuple(
            AccountRecord(a, external_id=a.id, mask=a.id[-4:], stated=True) for a in LINKED
        ),
        balances=tuple(balances),
        transactions=tuple(b.txns),
        securities=SECURITIES,
        holdings=tuple(holdings),
        investment_transactions=tuple(b.inv_txns),
    )

    # Manual accounts (valued by hand)
    def manual(
        acct: Account, start_value: str, monthly: str
    ) -> tuple[Account, list[BalanceSnapshot]]:
        snaps = []
        v = Decimal(start_value)
        for d in [*snapshot_days[::3], end]:
            snaps.append(BalanceSnapshot(acct.id, _end_of_day(d), _q(v), None, "manual"))
            v += Decimal(monthly) * 3
        return acct, snaps

    car = Account(
        "demo-car", "2021 Hatchback", AccountType.VEHICLE, institution="Manual", is_manual=True
    )
    rsu = Account(
        "demo-rsu",
        "Example Corp RSUs (unvested)",
        AccountType.RSU,
        institution="Manual",
        include_in_net_worth=False,
        is_manual=True,
    )
    riley401k = Account(
        "demo-riley-401k",
        "Riley's 401(k) (not linked)",
        AccountType.RETIREMENT,
        TaxTreatment.TAX_DEFERRED,
        Owner.PERSON_2,
        institution="Manual",
        is_manual=True,
        kind=AccountKind.WORKPLACE,
    )
    manual_accounts = [
        manual(car, "21000", "-180"),
        manual(rsu, "36000", "350"),
        manual(riley401k, "38000", "900"),
    ]

    # Historical net-worth spreadsheet: older yearly points plus a plan line.
    history: list[NetWorthPoint] = []
    plan = Decimal("52000")
    for year in range(end.year - 7, end.year - 1):
        actual = plan * Decimal(str(round(b.rng.uniform(0.9, 1.08), 3)))
        history.append(NetWorthPoint(date(year, 12, 31), _q(actual), _q(plan)))
        plan = plan * Decimal("1.18") + Decimal(9000)
    for m in months[::3]:
        history.append(NetWorthPoint(m.last_day, None, _q(plan)))
        plan = plan * Decimal("1.02") + Decimal(4500)

    return DemoHousehold(
        result=result,
        manual_accounts=manual_accounts,
        payroll={"demo-job": PAYROLL},
        rules=RULES,
        overrides=b.overrides,
        networth_history=history,
        profile={
            "demo": True,
            "name": "Jordan Example",
            "birth_year": end.year - 32,
            "partner": {
                "name": "Riley Example",
                "birth_year": end.year - 31,
                "gross_income": "95000",
                "rent_share_pct": "40",
            },
            "gross_income": "165000",
            "state": "NJ",
            "retirement_spending_goal": "80000",
            "retire_at_age": 55,
            "homes": {"buy": True, "property": False},  # renters, thinking of buying
        },
    )


def demo_price_history(
    end: date,
) -> tuple[dict[str, list[tuple[date, Decimal]]], dict[str, list[tuple[date, Decimal]]]]:
    """Fictional daily closes for the demo funds over the last ~6 weeks, ending at PRICES on
    the last trading day, and one fictional dividend (illustrative only, never real data)."""
    from finance_core.market_calendar import is_trading_day, last_trading_day

    rng = random.Random(f"prices-{end.isoformat()}")  # noqa: S311 - fictional demo prices
    last = last_trading_day(end)
    days: list[date] = []
    d = last
    while len(days) < 30:
        if is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
    days.reverse()
    closes: dict[str, list[tuple[date, Decimal]]] = {}
    for sec_id, final in PRICES.items():
        if sec_id in ("demo-sec-mm", "demo-sec-cash"):
            continue
        vol = {"demo-sec-bnd": 0.002}.get(sec_id, 0.009)
        values = [float(final)]
        for _ in days[:-1]:
            values.append(values[-1] / (1 + rng.gauss(0.0006, vol)))
        values.reverse()
        if sec_id == "demo-sec-vti":
            values[-2] = values[-1] / 1.0143  # a good last day for the biggest fund
        closes[sec_id] = [(day, Decimal(f"{v:.2f}")) for day, v in zip(days, values, strict=True)]
    # VXUS "pays" a dividend on the last day: its price drops by about the payout.
    vx = closes["demo-sec-vxus"]
    prev = vx[-2][1]
    vx[-1] = (vx[-1][0], (prev * Decimal("0.9795")).quantize(Decimal("0.01")))
    dividend = (prev * Decimal("0.0195")).quantize(Decimal("0.0001"))
    return closes, {"demo-sec-vxus": [(last, dividend)]}


def example_properties(end: date) -> list[dict[str, object]]:
    """A made-up owner household's properties for the demo's Property tab (the demo couple
    rents). Invented addresses and numbers, marked as an example, never in net worth."""
    y = end.year
    return [
        {
            "id": "demo-home",
            "example": True,
            "name": "12 Birch Court",
            "kind": "home",
            "address": "12 Birch Court",
            "value": "455000",
            "bought_year": 2016,
            "bought_price": "352000",
            "tax_assessment": "418000",
            "tax_year": "8400",
            "insurance_year": "1800",
            "loan": {
                "balance": "241800",
                "rate": "4.125",
                "payment": "1520",
                "lender": "Example Mortgage Co",
            },
            "estimate": {
                "value": "455000",
                "low": "431000",
                "high": "478000",
                "at": f"{end:%Y-%m}-01T12:00:00+00:00",
            },
            "upcoming": [
                {
                    "label": "Property tax, 12 Birch Court",
                    "date": f"{y + 1}-02-01",
                    "amount": "2100",
                },
                {
                    "label": "Insurance renews, 12 Birch Court",
                    "date": f"{y + 1}-04-15",
                    "amount": "1800",
                },
            ],
            "repairs": [
                {"item": "Roof", "installed": 2009},
                {"item": "Water heater", "installed": 2017},
            ],
            "repair_savings": {"saved": "5000", "target": "10000"},
        },
        {
            "id": "demo-rental",
            "example": True,
            "name": "7 Quarry Lane, Unit B",
            "kind": "rental",
            "address": "7 Quarry Lane, Unit B",
            "value": "248000",
            "bought_year": 2020,
            "bought_price": "205000",
            "tax_year": "3900",
            "insurance_year": "1150",
            "rent_month": "2400",
            "other_costs_month": "280",
            "loan": {
                "balance": "133900",
                "rate": "6.25",
                "payment": "960",
                "lender": "Example Bank",
            },
            "estimate": {
                "value": "248000",
                "low": "232000",
                "high": "263000",
                "at": f"{end:%Y-%m}-01T12:00:00+00:00",
            },
            "upcoming": [{"label": "Lease ends, 7 Quarry Lane", "date": f"{y + 1}-06-30"}],
            "repairs": [{"item": "Heating", "installed": 2018}],
            "repair_savings": {"saved": "0", "target": "0"},
        },
    ]
