"""Translate Plaid JSON into finance_core models.

- Plaid transaction amounts are positive when money **leaves** the account. pyggy is the
  opposite, so the sign is flipped here, in one place.
- Investment transaction amounts: Plaid is positive when cash is debited (a buy). Flipped too.
- Credit and loan balances: Plaid's ``current`` is the amount owed, which matches pyggy.
- All ids are prefixed, so Plaid ids can never collide with other sources.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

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
from pyggy.connectors.base import AccountRecord

SOURCE = "plaid"

ROTH_SUBTYPES = {"roth", "roth 401k", "roth 403b"}
PRETAX_SUBTYPES = {
    "401k",
    "403b",
    "457b",
    "401a",
    "ira",
    "sep ira",
    "simple ira",
    "sarsep",
    "keogh",
    "pension",
    "profit sharing plan",
    "retirement",
    "rollover",
    "lif",
    "lira",
    "rrsp",
    "thrift savings plan",
    "non-taxable brokerage account",
}
SAVINGS_SUBTYPES = {"savings", "money market", "cd", "cash management", "prepaid"}

# Plaid personal-finance categories → user-facing categories (anything else: title-cased).
CATEGORY_NAMES = {
    "FOOD_AND_DRINK_GROCERIES": "Groceries",
    "FOOD_AND_DRINK_RESTAURANT": "Dining",
    "FOOD_AND_DRINK_FAST_FOOD": "Dining",
    "FOOD_AND_DRINK_COFFEE": "Coffee",
    "FOOD_AND_DRINK_BEER_WINE_AND_LIQUOR": "Alcohol",
    "RENT_AND_UTILITIES_RENT": "Rent",
    "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY": "Utilities",
    "RENT_AND_UTILITIES_WATER": "Utilities",
    "RENT_AND_UTILITIES_INTERNET_AND_CABLE": "Utilities",
    "RENT_AND_UTILITIES_TELEPHONE": "Phone",
    "TRANSPORTATION_GAS": "Gas",
    "TRANSPORTATION_PUBLIC_TRANSIT": "Transportation",
    "TRANSPORTATION_TAXIS_AND_RIDE_SHARES": "Transportation",
    "TRANSPORTATION_PARKING": "Transportation",
    "TRAVEL_FLIGHTS": "Travel",
    "TRAVEL_LODGING": "Travel",
    "TRAVEL_RENTAL_CARS": "Travel",
    "ENTERTAINMENT_TV_AND_MOVIES": "Subscriptions",
    "ENTERTAINMENT_MUSIC_AND_AUDIO": "Subscriptions",
    "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS": "Fitness",
    "MEDICAL_PHARMACIES_AND_SUPPLEMENTS": "Health",
    "GENERAL_MERCHANDISE_ONLINE_MARKETPLACES": "Shopping",
    "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES": "Shopping",
    "GENERAL_MERCHANDISE_GIFTS_AND_NOVELTIES": "Gifts",
    # Money out that Plaid calls a transfer but is usually spending, named so it isn't left
    # "Uncategorized". Moves between your own accounts and investing are kinds, not these.
    "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS": "Sent to people",
    "TRANSFER_OUT_WITHDRAWAL": "Cash",
    "TRANSFER_OUT_TRANSFER_OUT_WITHDRAWAL": "Cash",
    "TRANSFER_OUT_OTHER_TRANSFER_OUT": "Other money out",
    "TRANSFER_OUT_TRANSFER_OUT_OTHER_TRANSFER_OUT": "Other money out",
    "TRANSFER_OUT_WIRE": "Other money out",
    "TRANSFER_OUT_TRANSFER_OUT_WIRE": "Other money out",
}
PRIMARIES = (
    "FOOD_AND_DRINK",
    "GENERAL_MERCHANDISE",
    "HOME_IMPROVEMENT",
    "MEDICAL",
    "PERSONAL_CARE",
    "GENERAL_SERVICES",
    "GOVERNMENT_AND_NON_PROFIT",
    "TRANSPORTATION",
    "TRAVEL",
    "RENT_AND_UTILITIES",
    "ENTERTAINMENT",
    "BANK_FEES",
    "LOAN_PAYMENTS",
    "TRANSFER_IN",
    "TRANSFER_OUT",
    "INCOME",
)


def category_from_code(code: str) -> str:
    """A category name from a stored Plaid code (for transactions saved before a name
    existed). "" when it's a kind (income, transfers between accounts), not a category."""
    if not code:
        return ""
    primary = next((p for p in PRIMARIES if code.startswith(p)), "")
    name, _ = category_name({"detailed": code, "primary": primary})
    return name


PRIMARY_NAMES = {
    "FOOD_AND_DRINK": "Dining",
    "GENERAL_MERCHANDISE": "Shopping",
    "HOME_IMPROVEMENT": "Home",
    "MEDICAL": "Health",
    "PERSONAL_CARE": "Personal care",
    "GENERAL_SERVICES": "Services",
    "GOVERNMENT_AND_NON_PROFIT": "Taxes & donations",
    "TRANSPORTATION": "Transportation",
    "TRAVEL": "Travel",
    "RENT_AND_UTILITIES": "Utilities",
    "ENTERTAINMENT": "Entertainment",
    "BANK_FEES": "Fees",
    "LOAN_PAYMENTS": "Loan payments",
}


def account_id(plaid_id: str) -> str:
    return f"plaid-{plaid_id}"


def security_id(plaid_id: str) -> str:
    return f"plaid-sec-{plaid_id}"


def map_account_type(kind: str, subtype: str | None) -> tuple[AccountType, TaxTreatment]:
    sub = (subtype or "").lower()
    if kind == "depository":
        if sub == "hsa":
            return AccountType.HSA, TaxTreatment.HSA
        if sub in SAVINGS_SUBTYPES:
            return AccountType.SAVINGS, TaxTreatment.NOT_APPLICABLE
        return AccountType.CHECKING, TaxTreatment.NOT_APPLICABLE
    if kind == "credit":
        return AccountType.CREDIT_CARD, TaxTreatment.NOT_APPLICABLE
    if kind == "loan":
        if sub in {"mortgage", "home equity"}:
            return AccountType.MORTGAGE, TaxTreatment.NOT_APPLICABLE
        return AccountType.LOAN, TaxTreatment.NOT_APPLICABLE
    if kind == "investment":
        if sub in {"hsa", "health reimbursement arrangement"}:
            return AccountType.HSA, TaxTreatment.HSA
        if sub in {"529", "education savings account"}:
            return AccountType.BROKERAGE, TaxTreatment.EDUCATION
        if sub in ROTH_SUBTYPES:
            return AccountType.RETIREMENT, TaxTreatment.ROTH
        if sub in PRETAX_SUBTYPES:
            return AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED
        return AccountType.BROKERAGE, TaxTreatment.TAXABLE
    return AccountType.OTHER_ASSET, TaxTreatment.NOT_APPLICABLE


def _dec(value: Any) -> Decimal | None:
    # Plaid sends JSON numbers. str() first avoids binary-float artefacts in the Decimal.
    return None if value is None else Decimal(str(value))


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    if len(value) == 10:  # a date only
        return datetime.combine(date.fromisoformat(value), time(21, 0), UTC)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def map_accounts(
    accounts: list[dict[str, Any]],
    institution: str,
    fetched_at: datetime,
) -> tuple[list[AccountRecord], list[BalanceSnapshot], list[str]]:
    records: list[AccountRecord] = []
    balances: list[BalanceSnapshot] = []
    warnings: list[str] = []
    for acct in accounts:
        kind, tax = map_account_type(acct.get("type", ""), acct.get("subtype"))
        name = acct.get("name") or acct.get("official_name") or "Account"
        mask = acct.get("mask")
        account = Account(
            id=account_id(acct["account_id"]),
            name=f"{name} ••{mask}" if mask else name,
            type=kind,
            tax_treatment=tax,
            institution=institution,
        )
        records.append(AccountRecord(account, acct["account_id"], mask))
        bal = acct.get("balances") or {}
        currency = bal.get("iso_currency_code") or "USD"
        if currency != "USD":
            warnings.append(f"{name}: balances in {currency} are not supported yet (skipped).")
            continue
        current = _dec(bal.get("current"))
        if current is None:
            continue
        as_of = _when(bal.get("last_updated_datetime")) or fetched_at
        balances.append(
            BalanceSnapshot(account.id, as_of, current, _dec(bal.get("available")), SOURCE)
        )
    return records, balances, warnings


def category_name(pfc: dict[str, Any] | None) -> tuple[str, str]:
    """(user-facing category, provider category code)."""
    if not pfc:
        return "", ""
    detailed = str(pfc.get("detailed") or "")
    primary = str(pfc.get("primary") or "")
    code = detailed or primary
    if detailed in CATEGORY_NAMES:
        return CATEGORY_NAMES[detailed], code
    if detailed.startswith("TRANSFER_OUT_INVESTMENT"):
        return "", code  # investing: a kind, not a spending category
    if primary in {"INCOME", "TRANSFER_IN", "TRANSFER_OUT"}:
        return "", code  # these are kinds, not spending categories
    if primary in PRIMARY_NAMES:
        return PRIMARY_NAMES[primary], code
    return primary.replace("_", " ").title(), code


def map_transaction(t: dict[str, Any]) -> Transaction:
    category, provider_category = category_name(t.get("personal_finance_category"))
    amount = _dec(t.get("amount")) or Decimal(0)
    pending_id = t.get("pending_transaction_id")
    return Transaction(
        id=f"plaid-{t['transaction_id']}",
        account_id=account_id(t["account_id"]),
        posted=date.fromisoformat(t["date"]),
        amount=-amount,  # Plaid: + is money out
        description=t.get("name") or t.get("merchant_name") or "",
        merchant=t.get("merchant_name") or "",
        category=category,
        provider_category=provider_category,
        pending=bool(t.get("pending")),
        pending_transaction_id=f"plaid-{pending_id}" if pending_id else None,
        check_number=t.get("check_number"),
    )


def map_securities(securities: list[dict[str, Any]]) -> list[Security]:
    return [
        Security(
            id=security_id(s["security_id"]),
            ticker=s.get("ticker_symbol"),
            name=s.get("name") or s.get("ticker_symbol") or "Security",
            type=s.get("type") or "other",
            is_cash_equivalent=bool(s.get("is_cash_equivalent")),
        )
        for s in securities
    ]


def map_holdings(holdings: list[dict[str, Any]], fetched_at: datetime) -> list[Holding]:
    result = []
    for h in holdings:
        price = _dec(h.get("institution_price")) or Decimal(0)
        price_as_of = _when(h.get("institution_price_datetime")) or _when(
            h.get("institution_price_as_of")
        )
        result.append(
            Holding(
                account_id=account_id(h["account_id"]),
                security_id=security_id(h["security_id"]),
                quantity=_dec(h.get("quantity")) or Decimal(0),
                price=price,
                price_as_of=price_as_of,
                cost_basis=_dec(h.get("cost_basis")),
                as_of=fetched_at,
            )
        )
    return result


def map_investment_transactions(items: list[dict[str, Any]]) -> list[InvestmentTransaction]:
    return [
        InvestmentTransaction(
            id=f"plaid-inv-{t['investment_transaction_id']}",
            account_id=account_id(t["account_id"]),
            date=date.fromisoformat(t["date"]),
            type=str(t.get("type") or "other"),
            amount=-(_dec(t.get("amount")) or Decimal(0)),  # Plaid: + is cash debited
            security_id=security_id(t["security_id"]) if t.get("security_id") else None,
            quantity=_dec(t.get("quantity")) or Decimal(0),
            price=_dec(t.get("price")),
            description=t.get("name") or "",
            subtype=str(t.get("subtype") or "other"),
        )
        for t in items
    ]
