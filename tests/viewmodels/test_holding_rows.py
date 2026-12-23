from datetime import UTC, datetime
from decimal import Decimal

from finance_core.investments.positions import Position
from finance_core.models import Account, AccountType, Security, TaxTreatment
from pyggy.viewmodels.investing import merge_positions, split_paid

FUND = Security("s-fund", "TDF", "Target Date Fund")
A = Account("a", "Workplace 401(k)", AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED)
B = Account("b", "Rollover 401(k)", AccountType.RETIREMENT, TaxTreatment.TAX_DEFERRED)
NOW = datetime(2026, 12, 21, tzinfo=UTC)


def test_the_same_fund_in_two_accounts_is_one_row():
    rows = merge_positions(
        [
            Position(FUND, A, Decimal(100), Decimal(50), NOW, Decimal(4000)),
            Position(FUND, B, Decimal(50), Decimal(50), NOW, Decimal(2000)),
        ]
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.shares == 150 and row.value == 7500 and row.cost == 6000
    assert row.gain == 1500 and row.average_cost == 40


def test_cost_is_unknown_until_every_account_has_one_and_a_total_splits_by_shares():
    a = Position(FUND, A, Decimal(100), Decimal(50), NOW, None)
    b = Position(FUND, B, Decimal(50), Decimal(50), NOW, None)
    row = merge_positions([a, b])[0]
    assert row.cost is None and len(row.missing) == 2
    assert split_paid(Decimal(6000), row.missing) == {
        "a|s-fund": Decimal(4000),
        "b|s-fund": Decimal(2000),
    }


def test_fit_stack_is_as_tall_as_the_view_showing(qtbot):
    from PySide6.QtWidgets import QWidget

    from pyggy.ui.widgets import FitStack

    stack = FitStack()
    qtbot.addWidget(stack)
    short, tall = QWidget(), QWidget()
    short.setFixedHeight(100)
    tall.setMinimumHeight(900)
    stack.addWidget(short)
    stack.addWidget(tall)
    stack.setCurrentIndex(0)
    assert stack.sizeHint().height() < 900
