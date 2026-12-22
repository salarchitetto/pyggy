"""Money helpers. All amounts are ``Decimal`` in US dollars."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

CENT = Decimal("0.01")

__all__ = ["CENT", "round_cents", "to_money"]


def to_money(value: str | int | Decimal) -> Decimal:
    """Convert a string, int or Decimal to a ``Decimal`` amount.

    ``float`` is rejected on purpose: binary floats cannot represent cents exactly.
    """
    if isinstance(value, bool) or not isinstance(value, str | int | Decimal):
        raise TypeError(f"money must be str, int or Decimal, not {type(value).__name__}")
    try:
        result = (
            Decimal(value.strip().replace(",", "").replace("$", ""))
            if isinstance(value, str)
            else Decimal(value)
        )
    except InvalidOperation as exc:
        raise ValueError(f"not a money amount: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"money must be finite: {value!r}")
    return result


def round_cents(amount: Decimal) -> Decimal:
    """Round to whole cents using banker's rounding."""
    return amount.quantize(CENT, rounding=ROUND_HALF_EVEN)
