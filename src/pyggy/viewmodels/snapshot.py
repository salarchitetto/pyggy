"""Build everything the screens show, in one pass, from one database connection.

``build_app_snapshot`` runs on a worker thread and returns immutable data only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from finance_core.cashflow import CashRunway, MonthlyCashFlow, cash_runway, monthly_cash_flow
from finance_core.dates import Month
from finance_core.ledger.classify import classify
from finance_core.ledger.real_spending import monthly_spending, payback_matches
from finance_core.models import Account, KindSource, Owner, Provenance, Transaction, TxnKind
from finance_core.networth import (
    NetWorth,
    accounts_by_id,
    latest_snapshots,
    net_worth,
    owed_as_positive,
)
from finance_core.profile import Profile
from pyggy import reference
from pyggy.services import history as history_service
from pyggy.services import housing
from pyggy.services.housing import RentCastUsage, rentcast_usage
from pyggy.services.market_data import Rate, latest_mortgage_rate
from pyggy.storage.codec import to_ts
from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import ledger, planning, snapshots
from pyggy.storage.repos.accounts import Connection
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.account_types import RowIn, needs_lines, type_label
from pyggy.viewmodels.finances import FinancesView, build_finances
from pyggy.viewmodels.home import HomeData, build_home
from pyggy.viewmodels.investing import (
    HoldingsData,
    RetirementData,
    build_holdings,
    build_retirement,
)
from pyggy.viewmodels.labels import KIND_LABELS, SOURCE_LABELS
from pyggy.viewmodels.money_profile import build_money_profile
from pyggy.viewmodels.planner import PlannerData, build_planner
from pyggy.viewmodels.property import PropertyData, build_property
from pyggy.viewmodels.recurring_owed import RecurringOwedView, build_recurring_owed
from pyggy.viewmodels.this_month import ThisMonthView, build_this_month
from pyggy.viewmodels.today import TodayView, build_today

CASH_FLOW_MONTHS = 12


@dataclass(frozen=True, slots=True)
class AccountRow:
    account: Account
    type_label: str
    balance: Decimal | None
    balance_as_of: datetime | None
    counted_in_net_worth: bool


@dataclass(frozen=True, slots=True)
class TxnRow:
    txn: Transaction
    account_name: str
    kind_label: str
    source_label: str
    needs_review: bool
    review_reason: str = ""
    suggestions: tuple[TxnKind, ...] = ()


@dataclass(frozen=True, slots=True)
class ConnectionRow:
    connection: Connection
    account_count: int
    owners: tuple[Owner, ...] = ()  # whose each of its accounts is (not archived)
    account_names: tuple[str, ...] = ()  # "Brokerage ••1234": tells two sign-ins apart
    endings: tuple[str, ...] = ()  # the accounts' last digits ("1234"), where the bank sent them

    def bank_label(self, same_bank_twice: bool) -> str:
        """The bank's name, with its accounts' endings when another sign-in has the same name
        ("Vanguard ••1111, ••2222"), so two of them can be told apart."""
        name = self.connection.institution
        if not same_bank_twice or not self.endings:
            return name
        shown = ", ".join(f"••{e}" for e in self.endings[:3])
        more = f" +{len(self.endings) - 3}" if len(self.endings) > 3 else ""
        return f"{name} {shown}{more}"


@dataclass(frozen=True, slots=True)
class MarketStatus:
    rentcast: RentCastUsage
    mortgage_rate: Rate | None
    home_values_fetched_at: datetime | None
    home_value_towns: int
    prices_last_date: date | None


@dataclass(frozen=True, slots=True)
class AppSnapshot:
    generated_at: datetime
    mode: str  # "demo" or "real"
    accounts: tuple[AccountRow, ...]
    net_worth: NetWorth
    cash_flow: tuple[MonthlyCashFlow, ...]  # oldest first, the current month last
    runway: CashRunway
    transactions: tuple[TxnRow, ...]  # newest first, posted and pending
    review: tuple[TxnRow, ...]
    profile: dict[str, Any] = field(default_factory=dict)
    last_sync: datetime | None = None
    connections: tuple[ConnectionRow, ...] = ()
    plaid_environment: str = "sandbox"
    plaid_items_used: int = 0
    market: MarketStatus | None = None
    finances: FinancesView | None = None
    holdings: HoldingsData | None = None  # every investment account
    retirement_holdings: HoldingsData | None = None  # tax-advantaged accounts only
    retirement: RetirementData | None = None
    home: HomeData | None = None
    this_month: ThisMonthView | None = None
    owned: PropertyData | None = None  # the Property tab
    today: TodayView | None = None
    planner: PlannerData | None = None
    sync_runs: tuple[Any, ...] = ()
    last_backup: str | None = None
    assumptions: dict[str, Any] = field(default_factory=dict)
    countries: tuple[dict[str, Any], ...] = ()
    goes_back_to: dict[str, date | None] = field(default_factory=dict)  # by account id
    money: Profile | None = None  # the one profile every tab reads (finance_core.profile)
    answers_log: tuple[tuple[str, Any, str], ...] = ()  # (question, answer, changed at)
    recurring_owed: RecurringOwedView | None = None  # This month: Recurring and owed
    imports: tuple[Any, ...] = ()  # net-worth imports, newest first
    person: int | None = None  # None: Together; 1 or 2: one person's view
    links_by_person: dict[int, int] = field(default_factory=dict)  # free links used, each
    joint_pairs: tuple[Any, ...] = ()  # (a, b, answer) for accounts both people linked
    left_out: dict[str, str] = field(default_factory=dict)  # joint copies not counted
    moved: dict[str, int] = field(default_factory=dict)  # joint purchases moved to 1 or 2
    joint_share: Decimal = Decimal("0.5")  # this view's share of joint accounts
    household_two: bool = False  # setup or Household names a partner (accounts or not)
    assistant: dict[str, Any] = field(default_factory=dict)  # assistant settings (on/off, model)
    history_loading: tuple[str, ...] = ()  # banks whose history Plaid is still sending
    # money in by month and kind (401(k), Employer match, IRA, Brokerage, Other): the one
    # figure Finances, Retirement and the planner read (retirement_view.money_in_by_month)
    money_in: dict[Month, dict[str, Decimal]] = field(default_factory=dict)
    ira_from_bank: tuple[Any, ...] = ()  # bank transfers recognised as IRA contributions
    # Every account with its two answers (what it is, whose), counted or not: setup, new
    # accounts and the Accounts editor all use these. Rows to ask about have a reason.
    answer_rows: tuple[RowIn, ...] = ()
    properties: tuple[tuple[str, str], ...] = ()  # (id, name) of real homes, for mortgages
    mortgage_homes: dict[str, str] = field(default_factory=dict)  # loan account id -> home id

    @property
    def account_questions(self) -> tuple[RowIn, ...]:
        return tuple(r for r in self.answer_rows if r.reason)

    @property
    def category_names(self) -> list[str]:
        """Categories to choose from: those in use, Everything else, and Kids for households
        with children (nothing about children for anyone else)."""
        names = {r.txn.category for r in self.transactions if r.txn.category}
        names.add("Everything else")
        if (self.profile or {}).get("has_kids") == "Yes":
            names.add("Kids")
        return sorted(names)

    @property
    def two_people(self) -> bool:
        """Show whose each account is once a second person has accounts (or joint ones)."""
        return any(r.account.owner.value in ("person2", "joint") for r in self.accounts) or any(
            v in ("waiting", "joint") for v in self.left_out.values()
        )

    @property
    def has_partner(self) -> bool:
        """Offer the partner in "Whose it is" menus: a partner is named, or owns accounts."""
        return self.two_people or self.household_two

    def mark(self, account: Any) -> str:
        """An owner mark to put before an account's name ("" with one person)."""
        if not self.two_people:
            return ""
        return fmt.owner_mark(account.owner, self.profile) + "  "

    @property
    def data_as_of(self) -> Provenance:
        return self.net_worth.provenance


def build_app_snapshot(
    db: Database, now: datetime, mode: str, person: int | None = None
) -> AppSnapshot:
    """``person``: None for Together, or 1 / 2 for one person's view (their accounts plus
    their share of joint ones). Joint accounts linked by both people count once."""
    from pyggy.services import account_types, joint
    from pyggy.services import people as people_service
    from pyggy.viewmodels import people_scope

    every_account = account_repo.list_accounts(db)
    # Left out of every total: the second copy of a joint account, accounts nobody knows the
    # type of (or "I'm not sure"), and someone else's accounts they haven't turned on.
    left_out = {**account_types.not_counted(every_account), **joint.not_counted(db)}
    scope = people_scope.Scope(
        person,
        people_service.joint_share(db, person) if person else Decimal(1),
        left_out,
        people_service.moved_purchases(db),
    )
    # Classify with every account (Together), so a card payment or a transfer between the
    # two people is recognised as one; then keep and split this view's share.
    all_accounts = [a for a in every_account if a.id not in scope.left_out]
    # Money owed is positive everywhere, whatever sign the bank sent (from the type alone).
    all_balances = owed_as_positive(accounts_by_id(every_account), snapshots.list_balances(db))
    full = classify(
        _named([t for t in ledger.list_transactions(db) if t.account_id not in scope.left_out]),
        accounts_by_id(all_accounts),
        ledger.list_rules(db),
    )
    accounts, balances, scoped_posted, factors = people_scope.apply(
        scope, all_accounts, all_balances, list(full.posted)
    )
    by_id = accounts_by_id(accounts)
    latest = latest_snapshots(balances, now)
    nw = net_worth(accounts, balances, now)
    classification = people_scope.classification(full, scoped_posted, factors, scope)
    end = Month.of(now.date())
    from pyggy.viewmodels.pay import payroll_configs

    # Paycheck settings for this view: one person's view counts only their own paychecks'
    # 401(k) and match, so the two people add up to Together. The same list feeds the profile.
    payroll = [
        c
        for c in payroll_configs(db, full.posted, now.astimezone().date())
        if person is None or c.owner.value == f"person{person}"
    ]
    matches = payback_matches(
        classification.posted, planning.get_setting(db, "payback_matches", {}) or {}
    )
    flows = monthly_cash_flow(
        classification.posted,
        by_id,
        end.shift(-(CASH_FLOW_MONTHS - 1)),
        end,
        payroll,
        payback_matches=matches,
    )
    inv_scoped = people_scope.investment_txns(snapshots.list_investment_transactions(db), factors)
    money = build_money_profile(
        db,
        now,
        accounts,
        by_id,
        balances,
        classification.posted,
        matches,
        investment_txns=inv_scoped,
        property_share=scope.property_share,
        payroll=payroll,
    )
    from pyggy.viewmodels.retirement_view import money_in_by_month, outside_pay

    money_in, ira_bank = money_in_by_month(
        money,
        classification.posted,
        by_id,
        planning.get_setting(db, "profile", {}) or {},
        reference.tax_years(),
    )
    # Money in by month is the one invested figure: net worth's "Invested" and the biggest
    # month for investing on Your profile use it too.
    money = money.with_money_in(
        {m: sum(kinds.values(), Decimal(0)) for m, kinds in money_in.items()},
        _taken_out(classification.posted, by_id),
    )
    # One "usual month" of spending for every tab: the runway, Buy a home, Suggestions,
    # Retirement's spending and the assistant (Your profile shows how it's made up).
    usual = money.usual_spending()
    runway = cash_runway(accounts, balances, flows, now, usual=usual)
    year = now.astimezone().year
    year_flows = monthly_cash_flow(
        classification.posted,
        by_id,
        Month(year, 1),
        Month(year, 12),
        payroll,
        payback_matches=matches,
    )
    spending = monthly_spending(classification.posted, by_id, payback_matches=matches)
    raw_budgets = planning.get_setting(db, "budgets", {}) or {}
    connections_all = account_repo.list_connections(db)
    finances = build_finances(
        now=now,
        accounts=accounts,
        balances=balances,
        posted=classification.posted,
        spending=spending,
        year_flows=year_flows,
        runway=runway,
        user_budgets={k: Decimal(str(v)) for k, v in raw_budgets.items()},
        reauth_banks=[c.institution for c in connections_all if c.status == "needs_reauth"],
        profile=money,
        invested_outside_pay=outside_pay(money_in),
        k401_by_month={
            m: k.get("401(k)", Decimal(0)) + k.get("Employer match", Decimal(0))
            for m, k in money_in.items()
        },
    )
    holdings_now = people_scope.holdings(snapshots.latest_holdings(db, now), factors)
    holdings_all = people_scope.holdings(snapshots.list_holdings_all(db), factors)
    securities = snapshots.list_securities(db)
    inv_txns = inv_scoped
    closes = snapshots.latest_closes(db)
    entered = {
        k: Decimal(str(v)) for k, v in (planning.get_setting(db, "entered_costs", {}) or {}).items()
    }
    rsu_settings = planning.get_setting(db, "rsu", {}) or {}
    common: dict[str, Any] = {
        "holdings": holdings_now,
        "all_holdings": holdings_all,
        "securities": securities,
        "accounts": by_id,
        "inv_txns": inv_txns,
        "closes": closes,
        "entered_costs": entered,
        "today": now.astimezone().date(),
        "rsu_settings": rsu_settings,
        "balance_only": {
            a.id: (latest[a.id].current, latest[a.id].as_of)
            for a in accounts
            if a.is_investment
            and a.include_in_net_worth
            and not a.archived
            and a.id in latest
            and a.tax_treatment.value != "education"
        },
    }
    holdings_view = build_holdings(**common)
    holdings_view = _with_rsu_rate(holdings_view, db, now)
    retirement_ids = {
        a.id
        for a in accounts
        if a.is_investment and a.tax_treatment.value in ("tax_deferred", "roth", "hsa")
    }
    retirement_holdings = build_holdings(**common, account_filter=retirement_ids)
    retirement_view = build_retirement(
        now=now,
        accounts=accounts,
        balances=balances,
        flows=flows,
        year_flows=year_flows,
        profile=planning.get_setting(db, "profile", {}) or {},
        plan_points=planning.current_networth_history(db),
        peers=reference.scf_peers(),
        trailing_spending=usual * 12,
        assumptions=planning.get_setting(db, "assumptions", {}) or {},
        money=money,
    )
    props_raw = _with_linked_mortgages(
        [p for p in (planning.get_setting(db, "properties", []) or []) if isinstance(p, dict)],
        latest_snapshots(all_balances, now),
    )
    # One copy of holdings and prices: Retirement's invested money is the same rows as
    # Investments and Today (529s are for college, so they're left out here).
    import dataclasses as _dc

    retirement_view = _dc.replace(
        retirement_view,
        invested=sum(
            (
                p.value
                for p in holdings_view.positions
                if p.account.tax_treatment.value != "education" and p.account.include_in_net_worth
            ),
            Decimal(0),
        ),
    )
    retirement_view = _with_pace(
        retirement_view, money_in, planning.get_setting(db, "profile", {}) or {}, now
    )
    retirement_view = _with_money_in(retirement_view, money, money_in, now)
    retirement_view = _with_household(retirement_view, db)
    retirement_view = _with_property(
        retirement_view, props_raw, profile_raw := (planning.get_setting(db, "profile", {}) or {})
    )
    del profile_raw
    property_view = build_property(
        props_raw,
        now.astimezone().date(),
        _mortgage_points(db),
        {
            str(p.get("value_account_id")): _account_history(db, str(p.get("value_account_id")))
            for p in props_raw
            if p.get("value_account_id")
        },
    )
    home_settings = planning.get_setting(db, "home", {}) or {}
    towns_raw = planning.get_setting(db, "towns", []) or []
    town_values = {}
    listings_raw = []
    for t in towns_raw:
        name, state = str(t.get("name", "")), str(t.get("state", ""))
        value = housing.town_value(db, name, state)
        if value is not None:
            town_values[f"{name.lower()}|{state.upper()}"] = value
        listings_raw += housing.list_listings(db, name, state)
    history = [spending[m] for m in sorted(spending) if m < Month.of(now.astimezone().date())]
    # Rent in a usual month, from the same months as Finances' Rent budget; the whole rent
    # when a partner pays part (Finances shows the part you pay). Before Pyggy is sure of
    # Rent, the middle of the last 12 months.
    # Without a usual month of Rent purchases (rent paid by check isn't in Rent), the
    # housing cost given in setup comes next, then what Rent purchases there are.
    rents = sorted(m.by_category.get("Rent", Decimal(0)) for m in history[-12:])
    rent = money.household_rent()
    rent_shared = rent is not None and rent != money.normal("Rent")
    stated = _setup_housing(planning.get_setting(db, "profile", {}) or {})
    if rent is None and stated:
        rent, rent_shared = stated, False
    elif rent is None:
        rent = rents[len(rents) // 2] if rents else Decimal(0)
        rent_shared = any(m.partner_rent_share_applied for m in history[-12:])
    taxable = [
        p
        for p in holdings_view.positions
        if p.account.tax_treatment.value == "taxable" and p.cost is not None
    ]
    taxable_value = sum((p.value for p in taxable), Decimal(0))
    taxable_gain = sum((p.gain or Decimal(0) for p in taxable), Decimal(0))
    fred = latest_mortgage_rate(db)
    home_view = build_home(
        today=now.astimezone().date(),
        settings=home_settings,
        profile=planning.get_setting(db, "profile", {}) or {},
        fred_rate=(fred.percent, fred.week) if fred else None,
        rent=rent,
        cash=runway.liquid_cash,
        monthly_spending=runway.monthly_spending,
        invested=retirement_view.invested,
        monthly_invest=retirement_view.monthly_default,
        retirement_spending=retirement_view.spending_default,
        taxable_gain_share=(taxable_gain / taxable_value) if taxable_value else Decimal(0),
        tax_years=reference.tax_years(),
        towns_raw=towns_raw,
        town_values=town_values,
        listings_raw=listings_raw,
        nj_towns=reference.nj_towns(),
        counties=reference.county_rates(),
        rent_is_household=rent_shared,
        retirement=retirement_view,
    )

    reviews = {r.transaction_id: r for r in classification.review}

    def row(t: Transaction) -> TxnRow:
        item = reviews.get(t.id)
        kind = t.kind or TxnKind.UNKNOWN
        source = SOURCE_LABELS.get(t.kind_source or KindSource.DEFAULT, "")
        return TxnRow(
            txn=t,
            account_name=by_id[t.account_id].name if t.account_id in by_id else t.account_id,
            kind_label="Pending" if t.pending else KIND_LABELS[kind],
            source_label="" if t.pending else source,
            needs_review=item is not None,
            review_reason=item.reason if item else "",
            suggestions=item.suggestions if item else (),
        )

    all_txns = sorted(
        (*classification.posted, *classification.pending),
        key=lambda t: (t.posted, t.id),
        reverse=True,
    )
    rows = tuple(row(t) for t in all_txns)
    connections = account_repo.list_connections(db)
    last_sync = max((c.last_synced_at for c in connections if c.last_synced_at), default=None)
    this_month = build_this_month(
        finances=finances,
        posted=classification.posted,
        accounts=accounts,
        balances=balances,
        now_balances_at=now,
    )
    answers = _answer_rows(db, every_account, all_balances, now, scope.left_out)
    return AppSnapshot(
        generated_at=now,
        mode=mode,
        accounts=tuple(
            AccountRow(
                a,
                type_label(a),
                latest[a.id].current if a.id in latest else None,
                latest[a.id].as_of if a.id in latest else None,
                a.include_in_net_worth,
            )
            for a in accounts
        ),
        net_worth=nw,
        cash_flow=tuple(flows),
        runway=runway,
        transactions=rows,
        review=tuple(r for r in rows if r.needs_review),
        profile=planning.get_setting(db, "profile", {}) or {},
        last_sync=last_sync,
        connections=tuple(_connection_row(db, c) for c in connections if c.connector == "plaid"),
        plaid_environment=str(planning.get_setting(db, "plaid_environment", "sandbox")),
        plaid_items_used=_items_used(db),
        market=_market_status(db, now),
        finances=finances,
        holdings=holdings_view,
        retirement_holdings=retirement_holdings,
        retirement=retirement_view,
        home=home_view,
        sync_runs=tuple(planning.list_sync_runs(db)),
        last_backup=_last_backup_text(db),
        money=money,
        answers_log=tuple(planning.answer_history(db)),
        imports=tuple(history_service.list_imports(db)),
        person=person,
        left_out=dict(scope.left_out),
        moved=dict(scope.moved),
        assistant=planning.get_setting(db, "assistant", {}) or {},
        history_loading=tuple(_history_loading(db)),
        joint_share=scope.share if person else people_service.joint_share(db, 1),
        links_by_person=_links_by_person(db),
        household_two=len(people_service.people(db)) == 2,
        joint_pairs=tuple(joint.pairs(db)),
        answer_rows=answers,
        properties=tuple(
            (str(p.get("id")), str(p.get("name") or p.get("address") or "Home"))
            for p in props_raw
            if not p.get("example")
        ),
        mortgage_homes={
            str(p["loan_account_id"]): str(p.get("id"))
            for p in props_raw
            if p.get("loan_account_id") and not p.get("example")
        },
        recurring_owed=_recurring_owed(db, now, classification.posted, by_id, spending),
        goes_back_to={a: c.earliest for a, c in history_service.coverage(db).items()},
        assumptions=planning.get_setting(db, "assumptions", {}) or {},
        countries=tuple(planning.get_setting(db, "countries", []) or []),
        planner=build_planner(
            today=now.astimezone().date(),
            accounts=accounts,
            balances=balances,
            posted=classification.posted,
            year_flows=year_flows,
            flows=flows,
            spending=spending,
            payroll=payroll,
            profile=planning.get_setting(db, "profile", {}) or {},
            tax_years=reference.tax_years(),
            positions=holdings_view.positions,
            to_review=len(classification.review),
            goals_raw=_goals_with_529(db, person),
            states=planning.get_setting(db, "suggestions_state", {}) or {},
            monthly_spending=runway.monthly_spending,
            savings_apy=Decimal(str(planning.get_setting(db, "savings_apy", "0.04"))),
            now=now,
            investment_txns=inv_scoped,
            ira_from_bank=ira_bank,
            take_home_month=_take_home_month(
                money, planning.get_setting(db, "profile", {}) or {}, person
            ),
        ),
        money_in=money_in,
        ira_from_bank=tuple(ira_bank),
        this_month=this_month,
        owned=property_view,
        today=_build_today(
            db,
            now,
            finances,
            this_month,
            holdings_view,
            rows,
            connections_all,
            home_view,
            classification.posted,
            needs_lines(answers),
        ),
    )


def _linked_529(db: Database) -> Decimal | None:
    accts = [a for a in account_repo.list_accounts(db) if a.tax_treatment.value == "education"]
    if not accts:
        return None
    from pyggy.storage.db import utcnow

    latest = latest_snapshots(snapshots.list_balances(db), utcnow())
    return sum((latest[a.id].current for a in accts if a.id in latest), Decimal(0))


def review_key(row: TxnRow) -> tuple[str, str]:
    """Flagged transactions that one answer covers: the same question about the same payee.
    Card payments with no linked card are one question however they're worded: whether a card
    you pay isn't linked."""
    from pyggy.services.review import suggested_match_text

    if row.txn.kind is TxnKind.CARD_PAYMENT:
        return (row.review_reason, "")
    return (row.review_reason, suggested_match_text(row.txn).casefold())


def review_questions(rows: Sequence[TxnRow]) -> int:
    """How many questions the flagged transactions come to, one per payee and question."""
    return len({review_key(r) for r in rows if r.needs_review and not r.txn.pending})


def _with_pace(r: Any, money_in: Any, profile: Any, now: datetime) -> Any:
    """Investing a month = this year's pace by account, never past the IRS limits, so
    Retirement, When to quit and the year-by-year table all start from the same figure."""
    import dataclasses

    from pyggy.viewmodels.retirement_view import limits_for, monthly_pace

    if r is None or not money_in:
        return r
    today = now.astimezone().date()
    limits = limits_for(profile or {}, reference.tax_years(), today)
    pace = monthly_pace(money_in, today, limits)
    return dataclasses.replace(r, monthly_default=pace) if pace else r


def _with_money_in(
    r: RetirementData, money: Any, money_in: Mapping[Month, Mapping[str, Decimal]], now: datetime
) -> RetirementData:
    """This year's invested total and savings rate from money in by month, the same figures
    the Retirement tiles, Finances and Money invested show."""
    import dataclasses

    from pyggy.viewmodels.investing import YearRow
    from pyggy.viewmodels.retirement_outlook import savings_rate

    today = now.astimezone().date()
    sr = savings_rate(money.months, today, money_in)
    by_year: dict[int, Decimal] = {}
    for m, kinds in money_in.items():
        by_year[m.year] = by_year.get(m.year, Decimal(0)) + sum(kinds.values(), Decimal(0))
    # Year by year: the same money in, and growth is whatever else moved the year-end value.
    years = tuple(
        YearRow(y.year, by_year.get(y.year, Decimal(0)), y.growth + y.invested - inv, y.year_end)
        for y in r.years
        for inv in (by_year.get(y.year, Decimal(0)),)
    )
    return dataclasses.replace(
        r,
        rate=sr.rate if sr else None,
        invested_this_year=by_year.get(today.year, Decimal(0)),
        years=years,
    )


def _take_home_month(money: Any, profile: Mapping[str, Any], person: int | None) -> Decimal:
    """Take-home pay a month, one figure for Your profile ("You bring home ..."), Suggestions,
    Where it went and setup: worked out from 3 or more full months of pay; before that, what
    the household said in setup; else the average of the months pay has been seen in."""
    known = money.take_home_month()
    if known is not None:
        return Decimal(known)
    partner = profile.get("partner") if isinstance(profile.get("partner"), dict) else {}
    said = {1: profile.get("take_home_month"), 2: (partner or {}).get("take_home_month")}
    wanted = [said[p] for p in ((1, 2) if person is None else (person,)) if said.get(p)]
    try:
        if wanted:
            return sum((Decimal(str(v)) for v in wanted), Decimal(0))
    except ArithmeticError:
        pass
    current = Month.of(money.today)
    paid = [m.take_home for m in money.months if m.month < current and m.take_home > 0][-6:]
    return sum(paid, Decimal(0)) / len(paid) if paid else Decimal(0)


def _taken_out(posted: Sequence[Transaction], by_id: Mapping[str, Account]) -> dict[Month, Decimal]:
    """Money taken out of investment accounts into the bank, by month."""
    out: dict[Month, Decimal] = {}
    for t in posted:
        account = by_id.get(t.account_id)
        if (
            t.kind is TxnKind.INVESTMENT_WITHDRAWAL
            and t.amount > 0
            and not t.pending
            and account is not None
            and account.is_cash
        ):
            m = Month.of(t.posted)
            out[m] = out.get(m, Decimal(0)) + t.amount
    return out


def _expected_paydays(
    db: Database, posted: Sequence[Transaction], today: date, known: Sequence[tuple[Any, ...]]
) -> list[tuple[date, str, Decimal]]:
    """Paydays this week from the pay frequency Pyggy worked out, when the forecast didn't
    already list them. The amount is the average of recent paychecks."""
    from finance_core.dates import pay_dates
    from finance_core.payguess import frequency, paydays

    deposits = [(t.posted, t.amount) for t in posted if t.kind is TxnKind.INCOME and t.amount > 0]
    days = paydays(deposits)
    freq = frequency(days)
    if freq is None or not days:
        return []
    amounts = [a for d, a in deposits if d in set(days)][-4:]
    avg = (sum(amounts, Decimal(0)) / len(amounts)).quantize(Decimal("0.01"))
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    have = {k[0] for k in known}
    return [
        (d, "Paycheck, est.", avg)
        for d in pay_dates(freq, max(days), monday, sunday)
        if d not in have and d > max(days)
    ]


def _named(txns: Sequence[Transaction]) -> list[Transaction]:
    """Fill in a category from Plaid's stored code where none was saved (older imports, and
    transfer codes that now have names), so nothing is "Uncategorized" that Plaid named."""
    import dataclasses

    from pyggy.connectors.plaid.mapping import category_from_code

    out = []
    for t in txns:
        if not t.category and t.provider_category:
            name = category_from_code(t.provider_category)
            if name:
                t = dataclasses.replace(t, category=name)
        out.append(t)
    return out


def _history_loading(db: Database) -> list[str]:
    from pyggy.services import plaid as plaid_service

    return plaid_service.history_loading(db)


def _goals_with_529(db: Database, person: int | None = None) -> list[dict[str, Any]]:
    """Goals for the Goals tab, with the 529 spread over the college goals. One person's
    view shows their own goals and the shared ones."""
    from finance_core.household import plan_529, with_529

    profile = planning.get_setting(db, "profile", {}) or {}
    goals = planning.get_setting(db, "goals", []) or []
    if person is not None:
        goals = [g for g in goals if str(g.get("whose", "")) in ("", str(person))]
    if profile.get("has_kids") != "Yes":
        return [g for g in goals if g.get("kind") != "college"]  # nothing about children
    return with_529(goals, plan_529(profile, _linked_529(db)))


def _with_household(r: RetirementData, db: Database) -> RetirementData:
    """Childcare and college in Retirement (and so in When to quit and Today)."""
    import dataclasses

    from finance_core.household import (
        college_draws,
        freed_childcare,
        plan_529,
        spending_off_for_childcare,
    )
    from finance_core.retirement import LumpSum, month_to_date

    profile = planning.get_setting(db, "profile", {}) or {}
    partner = isinstance(profile.get("partner"), dict) and bool(profile["partner"].get("name"))
    r = dataclasses.replace(
        r, has_partner=partner or profile.get("household") == "Me and a partner"
    )
    if profile.get("has_kids") != "Yes":
        return r
    goals = planning.get_setting(db, "goals", []) or []
    plan = plan_529(profile, _linked_529(db))
    draws, missing = college_draws(goals, plan, r.today)
    base = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
    reach = month_to_date(r.today, base.reach_mid).year if base.reach_mid is not None else None
    typed = bool(profile.get("retirement_spending_goal"))
    off = spending_off_for_childcare(profile, not typed, reach)
    notes = []
    if off:
        notes.append("childcare drops out of retirement spending once it ends")
    if draws:
        notes.append(
            "college comes out of investments in the years each child is 18 to 21, after the 529"
        )
    if missing:
        notes.append(f"{', '.join(missing)} isn’t included yet: set an amount on Goals")
    return dataclasses.replace(
        r,
        spending_default=max(Decimal(0), r.spending_default - off),
        college_lumps=tuple(LumpSum(d.month, -d.amount) for d in draws),
        freed_childcare=tuple(freed_childcare(profile, r.today, True)),
        household_note=("Counts children: " + "; ".join(notes) + ".") if notes else "",
    )


def _with_property(
    r: RetirementData, props_raw: list[dict[str, Any]], profile: dict[str, Any]
) -> RetirementData:
    """Apply the user's "enough" rules for property (decisions, round 8): net rent reduces
    the spending "enough" covers; a home mortgage paid off by the "enough" year drops out,
    when retirement spending comes from actual spending (not a typed-in figure)."""
    import dataclasses

    from finance_core.property import enough_spending_adjustment
    from finance_core.retirement import month_to_date
    from pyggy.viewmodels.property import to_property

    props = [to_property(p) for p in props_raw if not p.get("example")]
    if not props:
        return r
    base = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
    reach = month_to_date(r.today, base.reach_mid).year if base.reach_mid is not None else None
    typed = bool(profile.get("retirement_spending_goal"))
    off, note = enough_spending_adjustment(props, not typed, reach, r.today)
    if off <= 0:
        return r
    spending = max(Decimal(0), r.spending_default - off)
    return dataclasses.replace(
        r, spending_default=spending, enough_note=f"Spending for “enough” leaves out {note}."
    )


def _mortgage_points(db: Database) -> list[tuple[date, Decimal]]:
    from pyggy.services.market_data import market_points

    return market_points(db, "MORTGAGE30US", 2)


def _account_history(db: Database, account_id: str) -> list[tuple[date, Decimal]]:
    return [(b.as_of.date(), b.current) for b in snapshots.list_balances(db, account_id)]


def _build_today(
    db: Database,
    now: datetime,
    finances: FinancesView,
    this_month: ThisMonthView,
    holdings: Any,
    rows: Sequence[TxnRow],
    connections_all: Sequence[Any],
    home: Any,
    posted: Sequence[Transaction],
    account_questions: Sequence[tuple[str, str]] = (),
) -> TodayView:
    """Inputs for Today: prices and dividends, market facts, and what's new since last open."""
    from pyggy.services.market_data import market_points
    from pyggy.viewmodels.greeting import household_names

    today = now.astimezone().date()
    profile = planning.get_setting(db, "profile", {}) or {}
    last_seen = planning.get_setting(db, "last_seen", None)
    closes = snapshots.recent_closes(db, today - timedelta(days=45))
    dividends = snapshots.recent_dividends(db, today - timedelta(days=10))
    market = {sid: market_points(db, sid, 30) for sid in ("SP500", "NASDAQCOM", "DGS10")}
    market["MORTGAGE30US"] = market_points(db, "MORTGAGE30US", 4)
    since = None
    if isinstance(last_seen, dict) and last_seen.get("at"):
        try:
            since = date.fromisoformat(str(last_seen["at"])[:10])
        except ValueError:
            since = None
    since = since or (today - timedelta(days=1))
    spends = [t for t in posted if t.amount < 0 and t.kind is TxnKind.SPENDING and t.posted > since]
    pending = [r for r in rows if r.txn.pending and r.txn.amount < 0]
    new_total = sum((-t.amount for t in spends), Decimal(0)) + sum(
        (-r.txn.amount for r in pending), Decimal(0)
    )
    over = (
        [(c.category, -c.left) for c in finances.categories if c.left < 0]
        if finances.budget_ready
        else []  # no budget yet: nothing can be over it
    )
    month_start = today.replace(day=1)
    biggest: dict[str, tuple[str, date, Decimal]] = {}
    for t in posted:
        if t.amount < 0 and t.posted >= month_start and t.category:
            cur = biggest.get(t.category)
            if cur is None or -t.amount > cur[2]:
                biggest[t.category] = (t.merchant or t.description, t.posted, -t.amount)
    events = list(this_month.events) if this_month else []
    money_in = [(e.day, e.item, e.amount) for e in events if e.amount > 0]
    money_in += _expected_paydays(db, posted, today, money_in)
    you_pay = [
        (e.item, e.day, -e.amount)
        for e in events
        if e.how == "you pay" and e.amount < 0 and (e.day - today).days <= 5
    ]
    last_close = max((c[-1][0] for c in closes.values() if c), default=None)
    price_time = f"{last_close:%a} 4:00 pm" if last_close else ""
    mort = market["MORTGAGE30US"]
    idx = market["SP500"]
    markets_time = ", ".join(
        x
        for x in (
            f"{idx[-1][0]:%a} close" if idx else "",
            f"mortgage {mort[-1][0]:%b} {mort[-1][0].day}" if mort else "",
        )
        if x
    )
    home_rate = getattr(home, "rate_default", None) if home is not None else None
    return build_today(
        today=today,
        names=household_names(profile),
        positions=holdings.positions,
        closes=closes,
        dividends=dividends,
        bills=finances.bills,
        money_in=money_in,
        review_count=sum(1 for r in rows if r.needs_review and not r.txn.pending),
        review_questions=review_questions(rows),
        reauth_banks=[c.institution for c in connections_all if c.status == "needs_reauth"],
        you_pay_soon=you_pay,
        over=over,
        biggest_in=biggest,
        new_purchases=(len(spends) + len(pending), new_total, len(pending)),
        last_seen=last_seen if isinstance(last_seen, dict) else None,
        market=market,
        has_fred=any(market.values()),
        home_rate=home_rate,
        price_time=price_time,
        markets_time=markets_time,
        account_questions=account_questions,
    )


def _answer_rows(
    db: Database,
    accounts: Sequence[Account],
    balances: Sequence[Any],
    now: datetime,
    left_out: Mapping[str, str],
) -> tuple[RowIn, ...]:
    """Every open account with its two answers, and why Pyggy asks about it, if it does."""
    from pyggy.services import account_types

    states = account_repo.type_states(db)
    latest = latest_snapshots(balances, now)
    out = []
    for a in accounts:
        if a.archived:
            continue
        state = states.get(a.id)
        q = account_types.question_for(a, state)
        snap = latest.get(a.id)
        out.append(
            RowIn(
                a,
                snap.current if snap else None,
                q.ask if q else account_types.ask_line(a, state),
                a.kind is None and a.is_liability,
                q.reason if q else "",
                left_out.get(a.id, "") if left_out.get(a.id) in ("waiting", "joint") else "",
            )
        )
    out.sort(key=lambda r: (r.account.institution.lower(), r.account.name.lower()))
    return tuple(out)


def _with_linked_mortgages(
    props: list[dict[str, Any]], latest: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """A home whose mortgage is a linked account shows that account's balance."""
    out = []
    for p in props:
        acct = str(p.get("loan_account_id") or "")
        snap = latest.get(acct) if acct else None
        if snap is not None:
            p = {**p, "loan": {**(p.get("loan") or {}), "balance": str(abs(snap.current))}}
        out.append(p)
    return out


def _market_status(db: Database, now: datetime) -> MarketStatus:
    row = db.execute(
        "SELECT max(fetched_at), count(DISTINCT region_name || state) FROM home_values"
    ).fetchone()
    prices = db.execute("SELECT max(date) FROM prices WHERE source = 'tiingo'").fetchone()
    return MarketStatus(
        rentcast=rentcast_usage(db, lambda: now),
        mortgage_rate=latest_mortgage_rate(db),
        home_values_fetched_at=to_ts(row[0]) if row and row[0] else None,
        home_value_towns=int(row[1] or 0) if row else 0,
        prices_last_date=date.fromisoformat(prices[0]) if prices and prices[0] else None,
    )


def _setup_housing(profile: dict[str, Any]) -> Decimal | None:
    """The monthly housing cost given in setup, if any."""
    try:
        value = Decimal(str(profile.get("housing_month") or 0))
    except ArithmeticError:
        return None
    return value if value > 0 else None


def _connection_row(db: Database, conn: Connection) -> ConnectionRow:
    rows = db.execute(
        "SELECT name, mask, owner FROM accounts WHERE connection_id = ? AND archived = 0 "
        "ORDER BY name",
        (conn.id,),
    ).fetchall()
    return ConnectionRow(
        conn,
        len(rows),
        tuple(Owner(r[2]) for r in rows),
        tuple(f"{r[0]} ••{r[1]}" if r[1] else str(r[0]) for r in rows),
        tuple(str(r[1]) for r in rows if r[1]),
    )


def _links_by_person(db: Database) -> dict[int, int]:
    from pyggy.services.plaid import PEOPLE, production_items_used

    return {p: production_items_used(db, p) for p in PEOPLE}


def _items_used(db: Database) -> int:
    from pyggy.services.plaid import production_items_used

    return production_items_used(db)


def _last_backup_text(db: Database) -> str | None:
    raw = planning.get_setting(db, "last_backup_at", None)
    if raw:
        when = datetime.fromisoformat(raw).astimezone()
        return f"{when:%b} {when.day}, {when:%I:%M %p}".replace(" 0", " ")
    old = planning.get_setting(db, "last_backup")
    return str(old) if old else None


def _recurring_owed(
    db: Database,
    now: datetime,
    posted: Any,
    by_id: Any,
    spending: Any,
) -> RecurringOwedView:
    from finance_core.models import KindSource
    from pyggy.storage.repos import owed as owed_repo

    today = now.astimezone().date()
    profile = planning.get_setting(db, "profile", {}) or {}
    partner = profile.get("partner") if isinstance(profile.get("partner"), dict) else {}
    pooled = bool((partner or {}).get("pooled")) or profile.get("split") == "We pool everything"
    return build_recurring_owed(
        today=today,
        posted=posted,
        accounts=by_id,
        answered={
            t.id: t.kind
            for t in posted
            if t.kind_source in (KindSource.USER, KindSource.RULE) and t.kind is not None
        },
        owed=owed_repo.list_owed(db),
        spending=spending.get(Month.of(today)),
        pooled=pooled,
        partner_name=str((partner or {}).get("name") or ""),
        history=spending,
    )


FILING = {
    "Single": "single",
    "Married, filing jointly": "mfj",
    "Married, filing separately": "mfs",
    "Head of household": "hoh",
}


def _with_rsu_rate(h: Any, db: Database, now: datetime) -> Any:
    """The RSU what-if's starting tax rate: the federal bracket for the person's filing status
    and pay before tax (the dated IRS table), plus Medicare, plus state tax: none in a state
    with no tax on wages (checked against each state's site), otherwise the rate the person
    entered in Settings. Pyggy never guesses a state rate. The slider can override it."""
    import dataclasses

    from finance_core.rsu import rsu_tax_rate
    from finance_core.tax import FilingStatus, choose_year
    from pyggy.reference import tax_years

    profile = planning.get_setting(db, "profile", {}) or {}
    status_raw = FILING.get(str(profile.get("filing_status") or ""), "")
    gross = profile.get("gross_income")
    if not status_raw or not gross:
        return h
    years = tax_years()
    if not years:
        return h
    choice = choose_year(years, now.astimezone().year)
    ty = choice.tax_year
    status = FilingStatus(status_raw)
    taxable = max(Decimal(0), Decimal(str(gross)) - ty.standard_deduction[status])
    rate = rsu_tax_rate(taxable, status, ty)
    basis = (
        f"Federal {ty.year} brackets for your filing status and pay (IRS, retrieved "
        f"{ty.retrieved}), plus Medicare."
    )
    state = str(profile.get("state") or "").upper()
    entered = str((planning.get_setting(db, "rsu", {}) or {}).get("state_rate") or "").strip()
    if state and state in reference.no_wage_tax_states(now.astimezone().date()):
        basis += f" {state} has no state tax on pay."
    elif entered:
        try:
            state_rate = Decimal(entered.rstrip("%")) / 100
        except ArithmeticError:
            state_rate = Decimal(0)
        if 0 < state_rate < 1:
            rate = min(Decimal(1), rate + state_rate)
            basis += f" Plus {state_rate:.2%} state tax, as entered in Settings."
    else:
        basis += (
            " State tax isn’t included: enter your state’s rate in Settings, RSU grant, or "
            "move the slider."
        )
    return dataclasses.replace(h, rsu_tax_default=rate, rsu_tax_basis=basis)
