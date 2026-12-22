from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from pyggy.context import open_demo_context
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import build_app_snapshot

NOW = datetime(2026, 12, 21, 23, 30, tzinfo=UTC)


def test_money_formatting():
    assert fmt.money(Decimal("1234.5")) == "$1,235"
    assert fmt.money(Decimal("-1234.5"), cents=True) == "−$1,234.50"
    assert fmt.money(Decimal(5), hidden=True) == fmt.HIDDEN
    assert fmt.money(None) == "—"
    assert fmt.signed_money(Decimal(3)) == "+$3"
    assert fmt.pct(Decimal("0.4567")) == "45.7%"


def test_as_of_and_age():
    assert fmt.relative_age(NOW - timedelta(seconds=30), NOW) == "just now"
    assert fmt.relative_age(NOW - timedelta(hours=3), NOW) == "3 h ago"
    assert fmt.relative_age(NOW - timedelta(days=4), NOW) == "4 days ago"
    assert fmt.as_of(None, NOW) == "no data yet"
    assert fmt.as_of(NOW - timedelta(hours=2), NOW).startswith("as of ")


@pytest.fixture(scope="module")
def demo_snapshot():
    ctx = open_demo_context(date(2026, 12, 21))
    try:
        with ctx.open_db() as db:
            yield build_app_snapshot(db, NOW, ctx.mode)
    finally:
        ctx.close()


def test_snapshot_contents(demo_snapshot):
    s = demo_snapshot
    assert s.mode == "demo"
    assert len(s.accounts) == 11
    assert all(r.balance_as_of is not None for r in s.accounts)
    assert len(s.cash_flow) == 12 and str(s.cash_flow[-1].month) == "2026-12"
    assert len(s.review) == 2 and all(r.needs_review for r in s.review)
    assert s.transactions[0].txn.posted >= s.transactions[-1].txn.posted  # newest first
    assert any(r.kind_label == "Pending" for r in s.transactions)
    assert s.profile["demo"] is True and s.last_sync is not None


def test_demo_context_cleans_up():
    ctx = open_demo_context(date(2026, 12, 21))
    folder = ctx.db_path.parent
    assert folder.exists() and b"Checking" not in ctx.db_path.read_bytes()
    ctx.close()
    assert not folder.exists()
