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


def clock(then: datetime) -> str:
    """'8:04 am' in local time."""
    local = then.astimezone()
    return local.strftime("%I:%M %p").lstrip("0").lower()


def synced_text(then: datetime, now: datetime) -> str:
    """'Synced today, 8:04 am' / 'Synced yesterday, 6:10 pm' / 'Synced Dec 18, 9:00 am'."""
    local, today = then.astimezone(), now.astimezone().date()
    if local.date() == today:
        day = "today"
    elif (today - local.date()).days == 1:
        day = "yesterday"
    else:
        day = local.strftime("%b %d").replace(" 0", " ")
    return f"Synced {day}, {clock(then)}"


def when_short(then: datetime | None, now: datetime, *, comma: bool = False) -> str:
    """'Today 8:04 am' / 'Fri 4:00 pm' (this week) / 'Dec 15' (older)."""
    if then is None:
        return "–"
    local, today = then.astimezone(), now.astimezone().date()
    sep = ", " if comma else " "
    if local.date() == today:
        return f"Today{sep}{clock(then)}"
    if 0 < (today - local.date()).days < 7:
        return f"{local.strftime('%a')}{sep}{clock(then)}"
    return local.strftime("%b %d").replace(" 0", " ")


def date_range_text(oldest: datetime | None, newest: datetime | None, now: datetime) -> str:
    """'Dec 15 to today' when balances span days, else 'Today, 8:04 am'."""
    if oldest is None:
        return "–"
    if oldest.astimezone().date() == now.astimezone().date():
        return when_short(newest or oldest, now, comma=True)
    start = oldest.astimezone().strftime("%b %d").replace(" 0", " ")
    return f"{start} to today"


def thousands(value: Decimal | None, *, hidden: bool = False) -> str:
    """Table figure without a dollar sign: 8,940 / −816."""
    if value is None:
        return ""
    if hidden:
        return HIDDEN
    rounded = value.quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return f"−{abs(rounded):,}" if rounded < 0 else f"{rounded:,}"


def signed_thousands(value: Decimal | None, *, hidden: bool = False, cents: bool = True) -> str:
    """'+612.40' / '−816.10'."""
    if value is None:
        return "–"
    if hidden:
        return HIDDEN
    q = Decimal("0.01") if cents else Decimal(1)
    rounded = value.quantize(q, rounding=ROUND_HALF_UP)
    body = f"{abs(rounded):,.2f}" if cents else f"{abs(rounded):,}"
    return ("+" if rounded >= 0 else "−") + body


def thousands_cents(value: Decimal | None, *, hidden: bool = False) -> str:
    """Table balance with cents and no dollar sign: 8,412.36 / −2,184.73."""
    if value is None:
        return ""
    if hidden:
        return HIDDEN
    rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"−{abs(rounded):,.2f}" if rounded < 0 else f"{rounded:,.2f}"
