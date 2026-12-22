import csv
from datetime import UTC, datetime
from decimal import Decimal

from finance_core.models import Account, AccountType, BalanceSnapshot
from pyggy.exporting.csv_export import FILES, export_csv
from pyggy.importers.transactions_file import parse_csv
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import ledger, snapshots


def test_export_writes_every_file(db, tmp_path) -> None:
    acc_repo.upsert_account(db, Account("chk", "Checking", AccountType.CHECKING))
    snapshots.append_balances(
        db, [BalanceSnapshot("chk", datetime(2026, 12, 1, tzinfo=UTC), Decimal("100.00"))]
    )
    csv_text = "Date,Description,Amount\n12/01/2026,GROCER,-54.20\n"
    ledger.upsert_transactions(db, parse_csv(csv_text, "chk").transactions, source="file")
    counts = export_csv(db, tmp_path / "out")
    assert set(counts) == set(FILES)
    assert counts["transactions.csv"] == 1
    rows = list(csv.DictReader((tmp_path / "out" / "accounts.csv").open()))
    assert rows[0]["account"] == "Checking"
    assert rows[0]["balance"] == "100.00"
    tx = list(csv.DictReader((tmp_path / "out" / "transactions.csv").open()))
    assert tx[0]["amount"] == "-54.20"
