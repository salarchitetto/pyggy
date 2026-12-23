"""Real spending: what the household actually spent, month by month.

Starting from "spending before repayments" (by category):
- subtract money friends paid back;
- subtract a partner's rent share, but **only in months when rent counts as spending**
  (rent was paid from the user's own accounts that month), and never more than that rent;
- rent paid by check is already included, under the rent category, once the user tags it.

Pending transactions are never included. Run ``classify`` first: this module reads the kinds.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from finance_core.dates import Month
from finance_core.models import Account, KindSource, Transaction, TxnKind

RENT_CATEGORY = "Rent"
UNCATEGORIZED = "Uncategorized"
PAID_BACK_UNMATCHED = "Paid back, purchase not picked"
ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class SpendingOptions:
    rent_category: str = RENT_CATEGORY
    count_loan_payments: bool = True  # loan/mortgage payments count as spending


@dataclass(frozen=True, slots=True)
class MonthlySpending:
    month: Month
    by_category: Mapping[str, Decimal] = field(default_factory=dict)  # before repayments
    gross: Decimal = ZERO  # spending before repayments
    friend_repayments: Decimal = ZERO
    partner_rent_share_received: Decimal = ZERO
    partner_rent_share_applied: Decimal = ZERO  # 0 with no rent that month; never above rent
    rent_spending: Decimal = ZERO
    # After: paybacks lower the category of the purchase they match, a partner's rent share
    # lowers Rent. Adds up to ``real`` (an unmatched payback has its own line).
    after_by_category: Mapping[str, Decimal] = field(default_factory=dict)

    @property
    def real(self) -> Decimal:
        return self.gross - self.friend_repayments - self.partner_rent_share_applied


def _spending_amount(txn: Transaction, account: Account, options: SpendingOptions) -> Decimal:
    """How much this transaction adds to spending (negative for refunds)."""
    kind = txn.kind
    if kind is TxnKind.SPENDING or kind is TxnKind.REFUND or kind is TxnKind.RENT_BY_CHECK:
        return -txn.amount
    if kind is TxnKind.LOAN_PAYMENT and options.count_loan_payments and not account.is_liability:
        return -txn.amount
    return ZERO


def monthly_spending(
    transactions: Iterable[Transaction],
    accounts: Mapping[str, Account],
    options: SpendingOptions | None = None,
    payback_matches: Mapping[str, str] | None = None,
) -> dict[Month, MonthlySpending]:
    """``payback_matches``: payback transaction id -> the purchase it pays back."""
    opts = options or SpendingOptions()
    transactions = list(transactions)
    by_id = {t.id: t for t in transactions}
    lowered: dict[Month, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    cats: dict[Month, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    friends: dict[Month, Decimal] = defaultdict(lambda: ZERO)
    partner: dict[Month, Decimal] = defaultdict(lambda: ZERO)

    for txn in transactions:
        if txn.pending:
            continue
        account = accounts.get(txn.account_id)
        if account is None:
            continue
        month = Month.of(txn.posted)
        if (
            txn.kind is TxnKind.PARTNER_RENT_SHARE
            and txn.kind_source is not None
            and txn.kind_source not in (KindSource.USER, KindSource.RULE)
        ):
            continue  # a partner's rent share counts once the person says so
        # Paybacks (Venmo, Zelle and the like) count straight away, guessed or chosen: they
        # lower spending without anyone having to confirm each one.
        if txn.kind is TxnKind.FRIEND_REPAYMENT:
            friends[month] += txn.amount
            purchase = by_id.get((payback_matches or {}).get(txn.id, ""))
            if purchase is not None:
                cat = (
                    opts.rent_category
                    if purchase.kind is TxnKind.RENT_BY_CHECK
                    else (purchase.category or UNCATEGORIZED)
                )
            else:
                cat = PAID_BACK_UNMATCHED
            lowered[month][cat] += txn.amount
            continue
        if txn.kind is TxnKind.PARTNER_RENT_SHARE:
            partner[month] += txn.amount
            continue
        amount = _spending_amount(txn, account, opts)
        if amount == ZERO:
            continue
        if txn.kind is TxnKind.RENT_BY_CHECK:
            category = opts.rent_category
        else:
            category = txn.category or UNCATEGORIZED
        cats[month][category] += amount

    result: dict[Month, MonthlySpending] = {}
    for month in sorted(set(cats) | set(friends) | set(partner) | set(lowered)):
        by_cat = dict(sorted(cats[month].items()))
        rent = by_cat.get(opts.rent_category, ZERO)
        received = partner[month]
        applied = min(received, rent) if rent > ZERO else ZERO
        after = dict(by_cat)
        for cat, amount in lowered[month].items():
            after[cat] = after.get(cat, ZERO) - amount
        if applied:
            after[opts.rent_category] = after.get(opts.rent_category, ZERO) - applied
        result[month] = MonthlySpending(
            month=month,
            by_category=by_cat,
            gross=sum(by_cat.values(), ZERO),
            friend_repayments=friends[month],
            partner_rent_share_received=received,
            partner_rent_share_applied=applied,
            rent_spending=rent,
            after_by_category=dict(sorted(after.items())),
        )
    return result


MATCH_WINDOW_DAYS = 60


def payback_candidates(
    payback: Transaction, transactions: Iterable[Transaction]
) -> list[Transaction]:
    """Purchases a payback could be for: spending in the 60 days before it, for the same
    amount or exactly twice it (they paid their half)."""
    out = []
    for t in transactions:
        if t.pending or t.kind not in (TxnKind.SPENDING, TxnKind.RENT_BY_CHECK):
            continue
        days = (payback.posted - t.posted).days
        if not 0 <= days <= MATCH_WINDOW_DAYS:
            continue
        cost = -t.amount
        if cost in (payback.amount, payback.amount * 2):
            out.append(t)
    return out


def payback_matches(
    transactions: Iterable[Transaction], chosen: Mapping[str, str]
) -> dict[str, str]:
    """The person's own picks, plus a match where exactly one purchase fits. Otherwise the
    payback stays unmatched until they pick (canvas: ask which purchase)."""
    transactions = list(transactions)
    out: dict[str, str] = {}
    for t in transactions:
        if t.kind is not TxnKind.FRIEND_REPAYMENT:
            continue
        if t.id in chosen:
            out[t.id] = chosen[t.id]
            continue
        found = payback_candidates(t, transactions)
        if len(found) == 1:
            out[t.id] = found[0].id
    return out
