"""Menus that hold an enum give the enum back (Qt stores it as plain text)."""

from datetime import date
from decimal import Decimal

from PySide6.QtWidgets import QComboBox

from finance_core.dates import PayFrequency
from finance_core.models import Owner, Transaction, TxnKind
from pyggy.ui.combo import enum_data
from pyggy.ui.dialogs import AnswerDialog


def test_enum_data_turns_qt_text_back_into_the_enum(qtbot):
    combo = QComboBox()
    qtbot.addWidget(combo)
    combo.addItem("Mixed", None)
    combo.addItem("Sky", Owner.PERSON_2)
    combo.addItem("Every two weeks", PayFrequency.BIWEEKLY)
    assert enum_data(combo, Owner) is None  # "Mixed"
    combo.setCurrentIndex(1)
    assert isinstance(combo.currentData(), str)  # what Qt hands back
    assert enum_data(combo, Owner) is Owner.PERSON_2
    combo.setCurrentIndex(2)
    assert enum_data(combo, Owner) is None  # not an owner
    assert enum_data(combo, PayFrequency) is PayFrequency.BIWEEKLY


def test_the_review_answer_keeps_the_type_chosen(qtbot):
    txn = Transaction("t1", "acct", date(2026, 3, 2), Decimal("-40"), "Made-up shop")
    kinds = [TxnKind.SPENDING, TxnKind.INTERNAL_TRANSFER]
    dialog = AnswerDialog(txn, "Everyday", "Unclear", kinds, ["Groceries"])
    qtbot.addWidget(dialog)
    dialog.kind.setCurrentIndex(dialog.kind.findData(TxnKind.INTERNAL_TRANSFER))
    assert dialog.answer().kind is TxnKind.INTERNAL_TRANSFER
