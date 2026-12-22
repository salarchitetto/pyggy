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


class Owner(StrEnum):
    """Whose account it is. Always person 1 and person 2 (names come from settings)."""

    PERSON_1 = "person1"
    PERSON_2 = "person2"
    JOINT = "joint"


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
