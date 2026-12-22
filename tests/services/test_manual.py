from datetime import UTC, datetime
from decimal import Decimal

import pytest

from finance_core.models import Account, AccountType, TaxTreatment
from pyggy.services.manual import create_manual_account, record_value
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import snapshots


def test_rsu_excluded_by_default_and_history_appends(db):
    rsu = create_manual_account(db, "RSUs", AccountType.RSU, Decimal(40000))
    car = create_manual_account(db, " Car ", AccountType.VEHICLE, Decimal(18000))
    assert not rsu.include_in_net_worth and car.include_in_net_worth and car.name == "Car"
    record_value(db, car.id, Decimal(17500), datetime(2030, 1, 1, tzinfo=UTC))
    assert [b.current for b in snapshots.list_balances(db, car.id)] == [
        Decimal(18000),
        Decimal(17500),
    ]


def test_validation(db):
    with pytest.raises(ValueError):
        create_manual_account(db, "  ", AccountType.PROPERTY, Decimal(1))
    with pytest.raises(ValueError):
        create_manual_account(db, "Loan", AccountType.LOAN, Decimal(-5))
    account_repo.upsert_account(db, Account("linked", "Linked", AccountType.CHECKING))
    with pytest.raises(ValueError):
        record_value(db, "linked", Decimal(1))


def test_unlinked_401k(db):
    acct = create_manual_account(
        db,
        "Old 401(k)",
        AccountType.RETIREMENT,
        Decimal(52000),
        tax_treatment=TaxTreatment.TAX_DEFERRED,
    )
    assert account_repo.get_account(db, acct.id).tax_treatment is TaxTreatment.TAX_DEFERRED
