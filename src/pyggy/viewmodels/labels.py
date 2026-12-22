"""User-facing names for internal values."""

from __future__ import annotations

from finance_core.models import AccountType, KindSource, TxnKind

KIND_LABELS: dict[TxnKind, str] = {
    TxnKind.SPENDING: "Spending",
    TxnKind.REFUND: "Refund",
    TxnKind.INCOME: "Income (pay)",
    TxnKind.INTEREST: "Interest",
    TxnKind.DIVIDEND: "Dividend",
    TxnKind.INTERNAL_TRANSFER: "Transfer between my accounts",
    TxnKind.CARD_PAYMENT: "Credit card payment",
    TxnKind.INVESTMENT_CONTRIBUTION: "Investment",
    TxnKind.INVESTMENT_WITHDRAWAL: "Withdrawal from investments",
    TxnKind.LOAN_PAYMENT: "Loan / mortgage payment",
    TxnKind.FRIEND_REPAYMENT: "Friend repayment",
    TxnKind.PARTNER_RENT_SHARE: "Partner's rent share",
    TxnKind.RENT_BY_CHECK: "Rent paid by check",
    TxnKind.OTHER_INFLOW: "Other money in (not income)",
    TxnKind.UNKNOWN: "Unknown",
}

SOURCE_LABELS: dict[KindSource, str] = {
    KindSource.USER: "you",
    KindSource.RULE: "your rule",
    KindSource.MATCH: "matched transfer",
    KindSource.PROVIDER: "bank category",
    KindSource.DEFAULT: "guess",
}

ACCOUNT_TYPE_LABELS: dict[AccountType, str] = {
    AccountType.CHECKING: "Checking",
    AccountType.SAVINGS: "Savings",
    AccountType.CREDIT_CARD: "Credit card",
    AccountType.BROKERAGE: "Brokerage",
    AccountType.RETIREMENT: "Retirement",
    AccountType.HSA: "HSA",
    AccountType.LOAN: "Loan",
    AccountType.MORTGAGE: "Mortgage",
    AccountType.PROPERTY: "Property",
    AccountType.VEHICLE: "Vehicle",
    AccountType.RSU: "RSUs",
    AccountType.OTHER_ASSET: "Other asset",
    AccountType.OTHER_LIABILITY: "Other debt",
}
