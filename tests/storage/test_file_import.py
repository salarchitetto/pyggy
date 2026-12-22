from finance_core.models import Account, AccountType
from pyggy.importers.transactions_file import parse_csv
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import ledger

CSV = "Date,Description,Amount\n12/01/2026,GROCER,-54.20\n12/02/2026,COFFEE,-4.50\n"


def test_reimport_adds_nothing(db) -> None:
    acc_repo.upsert_account(db, Account("chk", "Checking", AccountType.CHECKING))
    ledger.upsert_transactions(db, parse_csv(CSV, "chk").transactions, source="file")
    ledger.upsert_transactions(db, parse_csv(CSV, "chk").transactions, source="file")
    assert len(ledger.list_transactions(db)) == 2
