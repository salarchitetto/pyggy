"""Give every posted transaction a kind, and collect the ones that need the user.

Precedence (first one wins):
1. the user's own tag (``kind_source == USER``)
2. a saved user rule
3. a matched transfer between own accounts
4. the provider's category (Plaid personal-finance category)
5. a sign-based default
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from finance_core.ledger.pending import split_pending
from finance_core.ledger.rules import Rule, first_match
from finance_core.ledger.transfers import DEFAULT_WINDOW_DAYS, match_transfers
from finance_core.models import Account, AccountType, KindSource, Transaction, TxnKind


@dataclass(frozen=True, slots=True)
class ReviewItem:
    transaction_id: str
    reason: str
    suggestions: tuple[TxnKind, ...]


@dataclass(frozen=True, slots=True)
class Classification:
    posted: tuple[Transaction, ...]  # every posted transaction, with kind and kind_source set
    pending: tuple[Transaction, ...]  # still pending: excluded from spending and income
    review: tuple[ReviewItem, ...]


_INFLOW_SUGGESTIONS = (
    TxnKind.FRIEND_REPAYMENT,
    TxnKind.PARTNER_RENT_SHARE,
    TxnKind.INCOME,
    TxnKind.REFUND,
    TxnKind.INTERNAL_TRANSFER,
)
_CHECK_SUGGESTIONS = (TxnKind.RENT_BY_CHECK, TxnKind.SPENDING, TxnKind.INVESTMENT_CONTRIBUTION)


P2P = re.compile(r"venmo|zelle|cash ?app|square cash|paypal", re.IGNORECASE)
# Money sent to a brokerage or retirement provider is investing, linked or not.
BROKERS = re.compile(
    r"vanguard|fidelity|schwab|wealthfront|betterment|robinhood|e\*?trade|merrill|"
    r"ameritrade|tiaa|empower|m1 finance|acorns|stash|sofi invest|interactive brokers|ibkr|"
    r"webull|firstrade|tastytrade|ally invest|public\.com|t\.? ?rowe|edward jones|ameriprise|"
    r"morgan stanley|j\.?p\.? ?morgan self|principal financial|john hancock|voya|guideline|"
    r"raymond james|brokerage|ira contrib",
    re.IGNORECASE,
)
# A regular transfer out to the same place: at least this many different months, most of them
# for the same amount, each at least MIN_REGULAR. Read as investing (a monthly "dump" into an
# account at a broker Pyggy doesn't know by name). Checks, app payments to people and ATM cash
# never count: a monthly check is usually rent.
REGULAR_MONTHS = 3
MIN_REGULAR = Decimal(100)
NOT_REGULAR = ("TRANSFER_OUT_TRANSFER_OUT_FROM_APPS", "TRANSFER_OUT_WITHDRAWAL")


def _provider_kind(txn: Transaction, account: Account) -> TxnKind | None:
    """Map a Plaid-style category (``PRIMARY`` or ``PRIMARY_DETAILED``) to a kind."""
    cat = txn.provider_category.upper()
    if (
        txn.amount > 0
        and not account.is_investment
        and P2P.search(f"{txn.merchant} {txn.description}")
        and not cat.startswith("INCOME")
    ):
        # Money from a person through Venmo, Zelle, Cash App or PayPal: someone paying you
        # back. (Moves between your own accounts were matched as transfers before this.)
        return TxnKind.FRIEND_REPAYMENT
    if (
        txn.amount < 0
        and not account.is_investment
        and (
            cat.startswith("TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS")
            or BROKERS.search(f"{txn.merchant} {txn.description}")
        )
    ):
        return TxnKind.INVESTMENT_CONTRIBUTION  # e.g. checking to Vanguard: investing, not spending
    if not cat:
        return None
    if cat.startswith("INCOME"):
        if "DIVIDEND" in cat:
            return TxnKind.DIVIDEND
        if "INTEREST" in cat:
            return TxnKind.INTEREST
        return TxnKind.INCOME if txn.amount > 0 else None
    if cat.startswith("LOAN_PAYMENTS_CREDIT_CARD"):
        return TxnKind.CARD_PAYMENT
    if cat.startswith("LOAN_PAYMENTS") and txn.amount < 0 and not account.is_liability:
        return TxnKind.LOAN_PAYMENT
    if cat.startswith("BANK_FEES") and txn.amount > 0:
        return TxnKind.REFUND  # a bank refunding its own fee (ATM fees): takes the fee back off
    if cat.startswith("TRANSFER_IN"):
        return TxnKind.OTHER_INFLOW if txn.amount > 0 else None
    if cat.startswith("TRANSFER_OUT"):
        return None  # sending money to someone else may well be spending: ask
    if cat.startswith("RENT_AND_UTILITIES_RENT") and txn.amount < 0:
        return TxnKind.SPENDING
    return None


def _default_kind(txn: Transaction, account: Account) -> TxnKind:
    if account.is_investment:
        # Buys, sells and settlements inside an investment account move value between cash
        # and shares in the same account. They are never spending or income.
        return TxnKind.INTERNAL_TRANSFER
    if txn.amount < 0:
        return TxnKind.SPENDING
    if account.type is AccountType.CREDIT_CARD:
        return TxnKind.REFUND
    return TxnKind.OTHER_INFLOW


def _looks_like_check(txn: Transaction) -> bool:
    text = txn.description.casefold()
    return bool(txn.check_number) or text.startswith("check") or " check #" in text


def classify(
    transactions: Iterable[Transaction],
    accounts: Mapping[str, Account],
    rules: Sequence[Rule] = (),
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> Classification:
    split = split_pending(transactions)
    decided: dict[str, Transaction] = {}
    review: list[ReviewItem] = []

    # 1-2: user tags and rules
    undecided: list[Transaction] = []
    for txn in split.posted:
        if txn.kind is not None and txn.kind_source is KindSource.USER:
            decided[txn.id] = txn
            continue
        rule = first_match(rules, txn)
        if rule is not None:
            decided[txn.id] = replace(
                txn,
                kind=rule.kind or txn.kind or _fallback_for_rule(txn, accounts),
                kind_source=KindSource.RULE,
                category=rule.category or txn.category,
            )
        else:
            undecided.append(txn)

    # 3: transfers between own accounts
    for pair in match_transfers(undecided, accounts, window_days):
        decided[pair.outflow.id] = replace(
            pair.outflow, kind=pair.outflow_kind, kind_source=KindSource.MATCH
        )
        decided[pair.inflow.id] = replace(
            pair.inflow, kind=pair.inflow_kind, kind_source=KindSource.MATCH
        )

    regular = _regular_transfers_out([t for t in undecided if t.id not in decided], accounts)

    # 4-5: provider hints, then defaults, collecting review items
    for txn in undecided:
        if txn.id in decided:
            continue
        if txn.id in regular:
            decided[txn.id] = replace(
                txn, kind=TxnKind.INVESTMENT_CONTRIBUTION, kind_source=KindSource.DEFAULT
            )
            continue
        account = accounts.get(txn.account_id)
        if account is None:
            decided[txn.id] = replace(txn, kind=TxnKind.UNKNOWN, kind_source=KindSource.DEFAULT)
            review.append(ReviewItem(txn.id, "Transaction on an unknown account.", ()))
            continue
        kind = _provider_kind(txn, account)
        source = KindSource.PROVIDER
        if kind is None:
            kind, source = _default_kind(txn, account), KindSource.DEFAULT
        decided[txn.id] = replace(txn, kind=kind, kind_source=source)
        item = _review_reason(txn, account, kind)
        if item is not None:
            review.append(item)

    posted = tuple(decided[t.id] for t in split.posted)
    return Classification(posted, split.pending, tuple(review))


def _regular_transfers_out(
    txns: Sequence[Transaction], accounts: Mapping[str, Account]
) -> set[str]:
    """Ids of transfers out from cash accounts that recur: the same place, in at least
    REGULAR_MONTHS different months, with one amount in most of them."""
    groups: dict[str, list[Transaction]] = {}
    for t in txns:
        account = accounts.get(t.account_id)
        cat = t.provider_category.upper()
        if (
            account is None
            or not account.is_cash
            or t.amount > -MIN_REGULAR
            or not cat.startswith("TRANSFER_OUT")
            or cat.startswith(NOT_REGULAR)
            or _looks_like_check(t)
            or P2P.search(f"{t.merchant} {t.description}")
        ):
            continue
        key = re.sub(r"[#*]?\d[\d\-/.:]*", " ", t.description).casefold().split()
        groups.setdefault(" ".join(key) or t.description.casefold(), []).append(t)
    found: set[str] = set()
    for items in groups.values():
        months = {(t.posted.year, t.posted.month) for t in items}
        if len(months) < REGULAR_MONTHS:
            continue
        common = max(sum(1 for u in items if u.amount == t.amount) for t in items)
        if common * 2 >= len(items):
            found.update(t.id for t in items)
    return found


def _fallback_for_rule(txn: Transaction, accounts: Mapping[str, Account]) -> TxnKind:
    account = accounts.get(txn.account_id)
    return _default_kind(txn, account) if account else TxnKind.UNKNOWN


# Money out the bank already names well enough to count as spending without asking: cash from an
# ATM (Cash), and payments to people through Venmo, Zelle and the like (Sent to people). Money
# paid back through the same apps is matched to these on its own.
SETTLED_TRANSFERS_OUT = ("TRANSFER_OUT_WITHDRAWAL", "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS")


def _review_reason(txn: Transaction, account: Account, kind: TxnKind) -> ReviewItem | None:
    if account.is_investment:
        return None
    if txn.amount < 0 and _looks_like_check(txn):
        return ReviewItem(txn.id, "What was this check for? Is it rent?", _CHECK_SUGGESTIONS)
    if kind is TxnKind.OTHER_INFLOW:
        return ReviewItem(
            txn.id,
            "Money came in that isn't pay or a transfer between your accounts. "
            "Is it a friend paying you back, or a partner's rent share?",
            _INFLOW_SUGGESTIONS,
        )
    if kind is TxnKind.CARD_PAYMENT:
        return ReviewItem(
            txn.id,
            "Card payment with no matching card account. If this card isn't linked, "
            "tag the payment as spending so those purchases aren't missed.",
            (TxnKind.CARD_PAYMENT, TxnKind.SPENDING),
        )
    if (
        txn.amount < 0
        and txn.provider_category.upper().startswith("TRANSFER_OUT")
        and kind is not TxnKind.INVESTMENT_CONTRIBUTION  # the bank already said: investing
        and not txn.provider_category.upper().startswith(SETTLED_TRANSFERS_OUT)
    ):
        return ReviewItem(
            txn.id,
            "Money sent to someone outside your accounts. Spending, or an investment?",
            (TxnKind.SPENDING, TxnKind.INVESTMENT_CONTRIBUTION, TxnKind.INTERNAL_TRANSFER),
        )
    return None
