"""Calendar helpers: months and pay schedules."""

from __future__ import annotations

import calendar
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum


@dataclass(frozen=True, slots=True, order=True)
class Month:
    year: int
    month: int

    def __post_init__(self) -> None:
        if not 1 <= self.month <= 12:
            raise ValueError(f"month out of range: {self.month}")

    @classmethod
    def of(cls, d: date) -> Month:
        return cls(d.year, d.month)

    @property
    def first_day(self) -> date:
        return date(self.year, self.month, 1)

    @property
    def last_day(self) -> date:
        return date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])

    def __contains__(self, d: object) -> bool:
        return isinstance(d, date) and d.year == self.year and d.month == self.month

    def shift(self, months: int) -> Month:
        index = self.year * 12 + (self.month - 1) + months
        return Month(index // 12, index % 12 + 1)

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


def month_range(start: Month, end: Month) -> Iterator[Month]:
    """Months from ``start`` to ``end`` inclusive."""
    current = start
    while current <= end:
        yield current
        current = current.shift(1)


class PayFrequency(StrEnum):
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"  # 15th and last day of month
    MONTHLY = "monthly"  # last day of month


def pay_dates(frequency: PayFrequency, anchor: date, start: date, end: date) -> list[date]:
    """Paydays between ``start`` and ``end`` inclusive.

    ``anchor`` is any known payday. It matters for weekly and biweekly schedules.
    """
    if end < start:
        return []
    if frequency in (PayFrequency.WEEKLY, PayFrequency.BIWEEKLY):
        step = timedelta(days=7 if frequency is PayFrequency.WEEKLY else 14)
        offset = (start - anchor).days % step.days
        first = start if offset == 0 else start + timedelta(days=step.days - offset)
        result = []
        current = first
        while current <= end:
            result.append(current)
            current += step
        return result
    result = []
    for m in month_range(Month.of(start), Month.of(end)):
        candidates = [m.last_day]
        if frequency is PayFrequency.SEMIMONTHLY:
            candidates.insert(0, date(m.year, m.month, 15))
        result += [d for d in candidates if start <= d <= end]
    return result
