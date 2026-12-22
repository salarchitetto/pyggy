from datetime import UTC, date, datetime
from decimal import Decimal

from finance_core.history import ESTIMATED, IMPORTED, SAVED, ImportedRow, build_history
from finance_core.models import Account, AccountType, BalanceSnapshot, Transaction

CHK = Account("chk", "Checking", AccountType.CHECKING)
BRK = Account("brk", "Brokerage", AccountType.BROKERAGE)


def snap(acct, d, v):
    return BalanceSnapshot(acct, datetime(d.year, d.month, d.day, 12, tzinfo=UTC), Decimal(v))


def test_gaps_stay_gaps_and_days_are_exact():
    h = build_history(
        [CHK], [snap("chk", date(2026, 3, 1), "100"), snap("chk", date(2026, 3, 5), "150")], []
    )
    assert [p.day for p in h.points] == [date(2026, 3, 1), date(2026, 3, 5)]
    assert all(p.source == SAVED for p in h.points)


def test_cash_worked_back_and_marked_est():
    txns = [Transaction("t1", "chk", date(2026, 2, 20), Decimal("-30"), "Shop")]
    h = build_history([CHK], [snap("chk", date(2026, 3, 1), "100")], txns)
    est = h.points[0]
    assert est.source == ESTIMATED and est.day == date(2026, 2, 28)
    assert est.total == Decimal("100")  # nothing moved between Feb 28 and Mar 1
    assert h.points[0].estimated_accounts == ("Checking",)
    txns.append(Transaction("t0", "chk", date(2026, 1, 10), Decimal("-20"), "Shop"))
    h = build_history([CHK], [snap("chk", date(2026, 3, 1), "100")], txns)
    jan = next(p for p in h.points if p.day == date(2026, 1, 31))
    assert jan.total == Decimal("130")  # 100 + the 30 spent on Feb 20


def test_account_added_later_is_marked_not_a_gain():
    h = build_history(
        [CHK, BRK],
        [
            snap("chk", date(2026, 3, 1), "100"),
            snap("brk", date(2026, 3, 10), "5000"),
            snap("chk", date(2026, 3, 10), "100"),
        ],
        [],
    )
    first = next(p for p in h.points if p.day == date(2026, 3, 1))
    assert first.total == Decimal("100")  # brokerage left out, never as zero-then-jump
    assert [m.name for m in h.added] == ["Brokerage"]
    assert h.added[0].amount == Decimal("5000")


def test_no_estimates_when_an_investment_starts_with_the_records():
    txns = [Transaction("t1", "chk", date(2026, 2, 1), Decimal("-30"), "Shop")]
    h = build_history(
        [CHK, BRK],
        [snap("chk", date(2026, 3, 1), "100"), snap("brk", date(2026, 3, 1), "5000")],
        txns,
    )
    assert all(p.source != ESTIMATED for p in h.points)  # a partial total would mislead


def test_saved_beats_imported_beats_estimated():
    h = build_history(
        [CHK],
        [snap("chk", date(2026, 3, 1), "100")],
        [],
        imported=[
            ImportedRow(date(2026, 3, 1), Decimal("999")),
            ImportedRow(date(2025, 6, 30), Decimal("80")),
        ],
    )
    by_day = {p.day: p for p in h.points}
    assert by_day[date(2026, 3, 1)].source == SAVED and by_day[date(2026, 3, 1)].total == 100
    assert by_day[date(2025, 6, 30)].source == IMPORTED
