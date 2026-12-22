"""Convert between Python values and their TEXT form in the database."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal


def dec(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def to_dec(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def to_dec0(text: str) -> Decimal:
    return Decimal(text)


def ts(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("datetimes must be timezone-aware")
    return value.astimezone(UTC).isoformat()


def to_ts(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)


def day(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def to_day(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)
