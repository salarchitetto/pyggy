"""Human-readable formatting of money, percentages and as-of times."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

HIDDEN = "•••••"


def money(value: Decimal | None, *, hidden: bool = False, cents: bool = False) -> str:
    if value is None:
        return "—"
    if hidden:
        return HIDDEN
    q = Decimal("0.01") if cents else Decimal(1)
    rounded = value.quantize(q, rounding=ROUND_HALF_UP)
    text = f"{abs(rounded):,.2f}" if cents else f"{abs(rounded):,.0f}"
    return f"−${text}" if rounded < 0 else f"${text}"


def signed_money(value: Decimal | None, *, hidden: bool = False) -> str:
    if value is None or hidden or value <= 0:
        return money(value, hidden=hidden)
    return "+" + money(value)


def pct(value: Decimal | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.{digits}f}%"


def relative_age(then: datetime, now: datetime) -> str:
    seconds = int((now - then).total_seconds())
    if seconds < 0:
        return "in the future"
    if seconds < 90:
        return "just now"
    minutes = seconds // 60
    if minutes < 90:
        return f"{minutes} min ago"
    hours = minutes // 60
    if hours < 36:
        return f"{hours} h ago"
    days = hours // 24
    return f"{days} days ago"


def as_of(then: datetime | None, now: datetime) -> str:
    """'as of Dec 21, 2026 6:00 PM (2 h ago)' in the computer's local time zone."""
    if then is None:
        return "no data yet"
    local = then.astimezone()
    stamp = local.strftime("%b %d, %Y %I:%M %p").replace(" 0", " ")
    return f"as of {stamp} ({relative_age(then, now)})"
