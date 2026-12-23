"""Domain models shared by every calculation.

Conventions
-----------
- Money is ``Decimal`` in US dollars.
- **Transaction amounts are signed from the account's point of view:** positive means money
  came *into* the account, negative means money *left* it. (Plaid uses the opposite sign. The
  connector flips it.)
- **Balances are reported as the institution shows them:** for liabilities (credit cards,
  loans, mortgages) a positive balance is the amount owed.
- Datetimes are timezone-aware (UTC when stored). Dates without times are ``datetime.date``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class AccountType(StrEnum):
    CHECKING = "checking"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card"
    BROKERAGE = "brokerage"
    RETIREMENT = "retirement"  # 401(k), 403(b), IRA, Roth IRA ...
    HSA = "hsa"
    LOAN = "loan"
    MORTGAGE = "mortgage"
    PROPERTY = "property"
    VEHICLE = "vehicle"
    RSU = "rsu"
    OTHER_ASSET = "other_asset"
    OTHER_LIABILITY = "other_liability"


LIABILITY_TYPES = frozenset(
    {AccountType.CREDIT_CARD, AccountType.LOAN, AccountType.MORTGAGE, AccountType.OTHER_LIABILITY}
)
CASH_TYPES = frozenset({AccountType.CHECKING, AccountType.SAVINGS})
INVESTMENT_TYPES = frozenset({AccountType.BROKERAGE, AccountType.RETIREMENT, AccountType.HSA})


class TaxTreatment(StrEnum):
    TAXABLE = "taxable"
    TAX_DEFERRED = "tax_deferred"  # traditional 401(k)/IRA
    ROTH = "roth"
    HSA = "hsa"
    EDUCATION = "education"  # 529 and Coverdell: for college, never retirement
    NOT_APPLICABLE = "n/a"


class AccountKind(StrEnum):
    """What the person says an account is: the choices in the "What it is" menu.

    This is the one type every calculation uses. ``AccountType`` and ``TaxTreatment`` follow
    from it (``KIND_TYPES``). Pyggy fills it in only when the bank sends a specific subtype
    that means exactly one of these, and the person's choice always wins after that.
    """

    CHECKING = "checking"
    SAVINGS = "savings"
    HSA = "hsa"
    CREDIT_CARD = "credit_card"
    MORTGAGE = "mortgage"
    HOME_EQUITY = "home_equity"
    CAR_LOAN = "car_loan"
    STUDENT_LOAN = "student_loan"
    OTHER_LOAN = "other_loan"
    BROKERAGE = "brokerage"
    WORKPLACE = "workplace"  # 401(k) or 403(b): a retirement plan through work
    ROTH_IRA = "roth_ira"
    TRADITIONAL_IRA = "traditional_ira"
    COLLEGE_529 = "529"
    OTHER_ASSET = "other_asset"  # something else I own
    OTHER_LIABILITY = "other_liability"  # something else I owe
    UNSURE = "unsure"  # "I'm not sure": left out of every total until they choose
    # Typed in by hand only (a bank never sends these):
    PROPERTY = "property"
    VEHICLE = "vehicle"
    RSU = "rsu"


# The one table from the person's answer to how every calculation treats the account.
# "I'm not sure" has no entry: it is left out of every total instead.
KIND_TYPES: dict[AccountKind, tuple[AccountType, TaxTreatment]] = {
    AccountKind.CHECKING: (AccountType.CHECKING, TaxTreatment.NOT_APPLICABLE),
    AccountKind.SAVINGS: (AccountType.SAVINGS, TaxTreatment.NOT_APPLICABLE),
    AccountKind.HSA: (AccountType.HSA, TaxTreatment.HSA),
    AccountKind.CREDIT_CARD: (AccountType.CREDIT_CARD, TaxTreatment.NOT_APPLICABLE),
    AccountKind.MORTGAGE: (AccountType.MORTGAGE, TaxTreatment.NOT_APPLICABLE),
    AccountKind.HOME_EQUITY: (AccountType.LOAN, TaxTreatment.NOT_APPLICABLE),
    AccountKind.CAR_LOAN: (AccountType.LOAN, TaxTreatment.NOT_APPLICABLE),
    AccountKind.STUDENT_LOAN: (AccountType.LOAN, TaxTreatment.NOT_APPLICABLE),
    AccountKind.OTHER_LOAN: (AccountType.LOAN, TaxTreatment.NOT_APPLICABLE),
    AccountKind.BROKERAGE: (AccountType.BROKERAGE, TaxTreatment.TAXABLE),
    AccountKind.WORKPLACE: (AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED),
    AccountKind.ROTH_IRA: (AccountType.RETIREMENT, TaxTreatment.ROTH),
    AccountKind.TRADITIONAL_IRA: (AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED),
    AccountKind.COLLEGE_529: (AccountType.BROKERAGE, TaxTreatment.EDUCATION),
    AccountKind.OTHER_ASSET: (AccountType.OTHER_ASSET, TaxTreatment.NOT_APPLICABLE),
    AccountKind.OTHER_LIABILITY: (AccountType.OTHER_LIABILITY, TaxTreatment.NOT_APPLICABLE),
    AccountKind.PROPERTY: (AccountType.PROPERTY, TaxTreatment.NOT_APPLICABLE),
    AccountKind.VEHICLE: (AccountType.VEHICLE, TaxTreatment.NOT_APPLICABLE),
    AccountKind.RSU: (AccountType.RSU, TaxTreatment.NOT_APPLICABLE),
}
# A workplace plan can be Roth (a Roth 401(k)): the only kind with a second tax treatment.
ROTH_OK = frozenset({AccountKind.WORKPLACE})
MORTGAGE_KINDS = frozenset({AccountKind.MORTGAGE, AccountKind.HOME_EQUITY})


def types_for_kind(
    kind: AccountKind, roth: bool = False
) -> tuple[AccountType, TaxTreatment] | None:
    """How an answer is counted, or None for "I'm not sure"."""
    if kind not in KIND_TYPES:
        return None
    account_type, tax = KIND_TYPES[kind]
    if roth and kind in ROTH_OK:
        tax = TaxTreatment.ROTH
    return account_type, tax


def kind_for_type(account_type: AccountType, tax: TaxTreatment) -> AccountKind | None:
    """The answer an older type already gives, when it gives exactly one; else None (ask).

    Used for accounts saved before Pyggy asked, and for accounts code creates with a type.
    A plain "loan", or "retirement" (a 401(k) or an IRA?), doesn't say which, so it's None.
    """
    if account_type is AccountType.BROKERAGE:
        return {
            TaxTreatment.TAXABLE: AccountKind.BROKERAGE,
            TaxTreatment.EDUCATION: AccountKind.COLLEGE_529,
        }.get(tax)
    if account_type in (AccountType.LOAN, AccountType.RETIREMENT):
        return None
    if account_type is AccountType.HSA:
        return AccountKind.HSA
    return AccountKind(account_type.value)


class Owner(StrEnum):
    """Whose account it is. Always person 1 and person 2 (names come from settings)."""

    PERSON_1 = "person1"
    PERSON_2 = "person2"
    JOINT = "joint"
    SOMEONE_ELSE = "other"  # a parent's or a child's: not counted unless they turn it on


class TxnKind(StrEnum):
    """What a transaction *means*. Decides whether it is spending, income or neither."""

    SPENDING = "spending"
    REFUND = "refund"  # inflow that reduces spending
    INCOME = "income"  # take-home pay and other earned income
    INTEREST = "interest"
    DIVIDEND = "dividend"
    INTERNAL_TRANSFER = "internal_transfer"  # between the user's own cash accounts
    CARD_PAYMENT = "card_payment"  # paying a credit card from a cash account (either side)
    INVESTMENT_CONTRIBUTION = "investment_contribution"  # cash -> investment account
    INVESTMENT_WITHDRAWAL = "investment_withdrawal"  # investment account -> cash
    LOAN_PAYMENT = "loan_payment"  # paying a loan/mortgage (counted as spending by default)
    FRIEND_REPAYMENT = "friend_repayment"  # a friend paying the user back
    PARTNER_RENT_SHARE = "partner_rent_share"  # partner paying their share of rent
    RENT_BY_CHECK = "rent_by_check"  # a check that was rent: spending in "Rent"
    OTHER_INFLOW = "other_inflow"  # unexplained inflow: neither income nor spending
    UNKNOWN = "unknown"


# Kinds that never count as spending or income: they only move the user's own money.
NEUTRAL_KINDS = frozenset(
    {
        TxnKind.INTERNAL_TRANSFER,
        TxnKind.CARD_PAYMENT,
        TxnKind.INVESTMENT_CONTRIBUTION,
        TxnKind.INVESTMENT_WITHDRAWAL,
        TxnKind.OTHER_INFLOW,
    }
)


class KindSource(StrEnum):
    """Where a classification came from. Higher entries win over lower ones."""

    USER = "user"  # tagged by hand in the review queue
    RULE = "rule"  # a saved user rule
    MATCH = "match"  # paired with the other side of a transfer
    PROVIDER = "provider"  # the bank / Plaid category
    DEFAULT = "default"  # sign-based fallback


@dataclass(frozen=True, slots=True)
class Account:
    id: str
    name: str
    type: AccountType
    tax_treatment: TaxTreatment = TaxTreatment.NOT_APPLICABLE
    owner: Owner = Owner.PERSON_1
    institution: str = ""
    include_in_net_worth: bool = True
    is_manual: bool = False
    archived: bool = False
    # What the person said it is (or Pyggy's prefill from a specific bank subtype, until
    # they answer). None: nobody knows yet. ``type`` and ``tax_treatment`` follow from it.
    kind: AccountKind | None = None

    @property
    def is_workplace_plan(self) -> bool:
        """A 401(k) or 403(b): only when that's the answer, never from the account's name."""
        return self.kind is AccountKind.WORKPLACE

    @property
    def is_liability(self) -> bool:
        return self.type in LIABILITY_TYPES

    @property
    def is_cash(self) -> bool:
        return self.type in CASH_TYPES

    @property
    def is_investment(self) -> bool:
        return self.type in INVESTMENT_TYPES


@dataclass(frozen=True, slots=True)
class Transaction:
    id: str
    account_id: str
    posted: date
    amount: Decimal  # + into the account, - out of it
    description: str
    merchant: str = ""
    category: str = ""  # user-facing category, e.g. "Groceries"
    provider_category: str = ""  # raw provider hint, e.g. Plaid "TRANSFER_IN"
    pending: bool = False
    pending_transaction_id: str | None = None  # the pending txn this posted one replaces
    kind: TxnKind | None = None  # set by classification or by the user
    kind_source: KindSource | None = None
    check_number: str | None = None


@dataclass(frozen=True, slots=True)
class BalanceSnapshot:
    account_id: str
    as_of: datetime
    current: Decimal  # liabilities: positive = owed
    available: Decimal | None = None
    source: str = ""


@dataclass(frozen=True, slots=True)
class Security:
    id: str
    ticker: str | None
    name: str
    type: str = "equity"  # equity, etf, mutual_fund, cash, fixed_income, other
    is_cash_equivalent: bool = False


@dataclass(frozen=True, slots=True)
class Holding:
    account_id: str
    security_id: str
    quantity: Decimal
    price: Decimal
    price_as_of: datetime | None
    cost_basis: Decimal | None = None  # total cost of the position, if known
    as_of: datetime | None = None  # when the holding was fetched

    @property
    def value(self) -> Decimal:
        return self.quantity * self.price


@dataclass(frozen=True, slots=True)
class InvestmentTransaction:
    id: str
    account_id: str
    date: date
    type: str  # buy, sell, dividend, cash, fee, transfer, ...
    amount: Decimal  # cash effect on the account (+ in, - out)
    security_id: str | None = None
    quantity: Decimal = Decimal(0)
    price: Decimal | None = None
    description: str = ""
    # Plaid subtype: contribution, match, dividend, dividend reinvestment, fee, buy... Tells
    # new money, the employer match and reinvested dividends apart.
    subtype: str = ""


@dataclass(frozen=True, slots=True)
class Provenance:
    """Attached to every result shown to a user: when, from what, and how sure."""

    as_of: datetime
    is_estimate: bool = False
    assumptions: tuple[str, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)
