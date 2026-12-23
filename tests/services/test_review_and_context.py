from datetime import date
from decimal import Decimal

import pytest

from finance_core.ledger.classify import classify
from finance_core.models import Account, AccountType, Transaction, TxnKind
from finance_core.networth import accounts_by_id
from pyggy import context
from pyggy.services.review import Answer, apply_answer, suggested_match_text, undo_answer
from pyggy.storage.db import WrongKeyError
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import ledger

CHK = Account("chk", "Checking", AccountType.CHECKING)


def _txn(i, desc, amount):
    return Transaction(f"t{i}", "chk", date(2026, 3, i), Decimal(amount), desc)


def test_suggested_match_text():
    assert suggested_match_text(_txn(1, "VENMO FROM SAM #48213 03/02", "20")) == "VENMO FROM SAM"
    assert suggested_match_text(_txn(1, "12345", "20")) == "12345"


def test_answer_with_rule_applies_to_similar(db):
    account_repo.upsert_account(db, CHK)
    a, b = _txn(1, "ZELLE FROM PAT 0301", "60"), _txn(2, "ZELLE FROM PAT 0315", "45")
    ledger.upsert_transactions(db, [a, b], "test")
    rule = apply_answer(db, Answer("t1", TxnKind.FRIEND_REPAYMENT, None, True, None), a)
    assert rule is not None and rule.description_contains == "ZELLE FROM PAT"
    result = classify(ledger.list_transactions(db), accounts_by_id([CHK]), ledger.list_rules(db))
    assert {t.id: t.kind for t in result.posted} == {
        "t1": TxnKind.FRIEND_REPAYMENT,
        "t2": TxnKind.FRIEND_REPAYMENT,
    }
    undo_answer(db, "t1")
    assert ledger.list_transactions(db)[0].kind is None  # rule still applies on classify


def test_one_answer_tags_the_others_waiting_on_the_same_question(db):
    """Unmatched card payments are worded differently each time; one answer tags them all."""
    account_repo.upsert_account(db, CHK)
    a, b = _txn(1, "EPAYMENT QX7781", "-300"), _txn(2, "AUTOPAY RT22K", "-410")
    ledger.upsert_transactions(db, [a, b], "test")
    apply_answer(db, Answer("t1", TxnKind.SPENDING, "Card", True, None), a, ["t2"])
    result = classify(ledger.list_transactions(db), accounts_by_id([CHK]), ledger.list_rules(db))
    assert {t.id: t.kind for t in result.posted} == {"t1": TxnKind.SPENDING, "t2": TxnKind.SPENDING}


def test_answer_validation(db):
    with pytest.raises(ValueError):
        apply_answer(db, Answer("t1", None, None), _txn(1, "X", "1"))


def test_real_context_with_passphrase_when_no_keychain(tmp_path, monkeypatch):
    monkeypatch.setenv("PYGGY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(context.KeyringSecretStore, "available", staticmethod(lambda: False))
    asked = []

    def ask(creating):
        asked.append(creating)
        return "correct horse battery"

    ctx = context.open_real_context(ask)
    assert ctx is not None and ctx.key_source == "passphrase" and asked == [True]
    with ctx.open_db() as db:
        account_repo.upsert_account(db, CHK)
    # next launch: salt exists, so the passphrase is asked again (not creating)
    ctx2 = context.open_real_context(ask)
    assert asked == [True, False]
    with ctx2.open_db() as db:
        assert account_repo.list_accounts(db)
    with pytest.raises(WrongKeyError):
        context.open_real_context(lambda creating: "wrong passphrase!")
    assert context.open_real_context(lambda creating: None) is None


def test_household_save_keeps_the_setup_answers_it_doesnt_show(db):
    """Saving Household once wiped the 401(k) answer, kids' ages and homes from setup."""
    from pyggy.services.people import save_household_form
    from pyggy.storage.repos import planning

    planning.set_setting(
        db,
        "profile",
        {
            "name": "Sam",
            "match": {"answer": "Yes", "per_paycheck": "900", "pct": "4"},
            "kids": [{"age": 3}],
            "homes": {"buy": True},
            "interview_done": "2026-12-01",
            "partner": {"name": "Alex", "gross_income": "90000", "pay_steady": True},
        },
    )
    save_household_form(
        db,
        {"name": "Sam", "state": "NJ", "partner": {"name": "Alex", "gross_income": "95000"}},
    )
    p = planning.get_setting(db, "profile", {})
    assert p["match"]["per_paycheck"] == "900" and p["kids"] == [{"age": 3}]
    assert p["homes"] == {"buy": True} and p["interview_done"] == "2026-12-01"
    assert p["state"] == "NJ" and p["partner"]["gross_income"] == "95000"
    assert p["partner"]["pay_steady"] is True
    save_household_form(db, {"partner": None})
    assert planning.get_setting(db, "profile", {})["partner"] is None
