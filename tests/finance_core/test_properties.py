"""Property tests: moving your own money never changes spending."""

from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from finance_core.ledger.classify import classify
from finance_core.ledger.real_spending import monthly_spending
from finance_core.models import Account, AccountType, Transaction

ACCTS = {
    a.id: a
    for a in [
        Account("chk", "Checking", AccountType.CHECKING),
        Account("sav", "Savings", AccountType.SAVINGS),
        Account("card", "Card", AccountType.CREDIT_CARD),
    ]
}
cents = st.integers(min_value=1, max_value=10_000_000).map(lambda c: Decimal(c) / 100)
days = st.integers(min_value=0, max_value=27).map(lambda d: date(2026, 2, 1) + timedelta(days=d))


@settings(max_examples=200)
@given(
    purchases=st.lists(st.tuples(cents, days), max_size=15),
    moves=st.lists(
        st.tuples(cents, days, st.sampled_from(["sav", "card"]), st.integers(0, 3)), max_size=8
    ),
)
def test_own_account_moves_do_not_change_spending(purchases, moves):
    base = [
        Transaction(f"p{i}", "card", d, -a, "shop", category="Shopping")
        for i, (a, d) in enumerate(purchases)
    ]
    extra = []
    for i, (amount, day, dest, lag) in enumerate(moves):
        # make each move's amount unique so it can't pair with a purchase or another move
        amount = amount + Decimal(f"0.00{i}") / 10 + Decimal("100000")
        extra.append(Transaction(f"o{i}", "chk", day, -amount, "move out"))
        extra.append(Transaction(f"i{i}", dest, day + timedelta(days=lag), amount, "move in"))

    def gross(txns):
        result = monthly_spending(classify(txns, ACCTS).posted, ACCTS)
        return sum((m.gross for m in result.values()), Decimal(0))

    assert gross(base + extra) == gross(base) == sum((a for a, _ in purchases), Decimal(0))
