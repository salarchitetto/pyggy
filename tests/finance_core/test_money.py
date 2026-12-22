from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from finance_core.money import round_cents, to_money


def test_parses_strings_with_symbols():
    assert to_money("$1,234.50") == Decimal("1234.50")


def test_rejects_float():
    with pytest.raises(TypeError):
        to_money(0.1)  # type: ignore[arg-type]


def test_rejects_bool_and_nan():
    with pytest.raises(TypeError):
        to_money(True)
    with pytest.raises(ValueError):
        to_money("NaN")


def test_bankers_rounding():
    assert round_cents(Decimal("0.125")) == Decimal("0.12")
    assert round_cents(Decimal("0.135")) == Decimal("0.14")


@given(st.integers(min_value=-(10**12), max_value=10**12))
def test_cents_roundtrip(cents: int):
    amount = Decimal(cents) / 100
    assert round_cents(to_money(str(amount))) == amount
