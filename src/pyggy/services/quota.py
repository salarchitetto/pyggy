"""Hard limits for metered APIs, so pyggy can never run up a bill or get a key banned.

A request is recorded *before* it is sent, inside one write transaction, so two threads
can't both slip past the limit. Failed requests still count. That is deliberately
conservative.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pyggy.storage.codec import to_ts, ts
from pyggy.storage.db import Database
from pyggy.storage.repos import planning

RENTCAST = "rentcast"
TIINGO = "tiingo"
TIINGO_SYMBOLS = "tiingo-symbols"
FRED = "fred"

RENTCAST_WINDOW = timedelta(days=31)  # any billing month fits inside 31 days
RENTCAST_DEFAULT_CAP = 40  # free plan: 50/month; RentCast bills overage and has no hard cap
RENTCAST_FREE = 50  # the ceiling: Pyggy never allows more, so the free plan is never billed


@dataclass(frozen=True, slots=True)
class Limit:
    window: timedelta
    max_requests: int
    label: str


class QuotaExceededError(RuntimeError):
    def __init__(self, service: str, limit: Limit, available_at: datetime | None) -> None:
        when = (
            f"next request possible after {available_at:%b %d %H:%M} UTC"
            if available_at
            else "raise the limit to allow requests"
        )
        super().__init__(
            f"{service}: limit of {limit.max_requests} requests {limit.label} reached; {when}"
        )
        self.service = service
        self.limit = limit
        self.available_at = available_at


def rentcast_cap(db: Database) -> int:
    """Pyggy's RentCast limit per 31 days. Never above the free 50, even if a higher number
    was saved by an older version: RentCast bills every request past 50."""
    saved = int(planning.get_setting(db, "rentcast_cap", RENTCAST_DEFAULT_CAP))
    return max(0, min(saved, RENTCAST_FREE))


def set_rentcast_cap(db: Database, cap: int) -> None:
    """Only ever called from an explicit user action."""
    if cap < 0:
        raise ValueError("cap must be zero or more")
    if cap > RENTCAST_FREE:
        raise ValueError(f"cap can't go above RentCast's free {RENTCAST_FREE} a month")
    planning.set_setting(db, "rentcast_cap", cap)


def limits_for(db: Database, service: str) -> list[Limit]:
    if service == RENTCAST:
        return [Limit(RENTCAST_WINDOW, rentcast_cap(db), "in any 31 days")]
    if service == TIINGO:  # free plan: 50/hour, 1000/day; keep a margin
        return [Limit(timedelta(hours=1), 45, "per hour"), Limit(timedelta(days=1), 900, "per day")]
    if service == FRED:
        return [Limit(timedelta(minutes=1), 60, "per minute")]
    raise KeyError(service)


def _count(db: Database, service: str, since: datetime, detail: str | None = None) -> int:
    sql = "SELECT count(*) FROM api_requests WHERE service = ? AND at > ?"
    params: list[object] = [service, ts(since)]
    if detail is not None:
        sql += " AND detail = ?"
        params.append(detail)
    return int(db.execute(sql, tuple(params)).fetchone()[0])


def used(db: Database, service: str, window: timedelta, now: datetime | None = None) -> int:
    return _count(db, service, (now or datetime.now(UTC)) - window)


def next_free_at(
    db: Database, service: str, limit: Limit, now: datetime | None = None
) -> datetime | None:
    """When the oldest request in the window drops out, if the window is full."""
    now = now or datetime.now(UTC)
    if _count(db, service, now - limit.window) < limit.max_requests:
        return None
    rows = db.execute(
        "SELECT at FROM api_requests WHERE service = ? AND at > ? ORDER BY at",
        (service, ts(now - limit.window)),
    ).fetchall()
    if not rows:  # a cap of 0: nothing will free up until the user raises the cap
        return None
    index = len(rows) - limit.max_requests
    oldest = to_ts(rows[max(index, 0)][0]) or now
    return oldest + limit.window


def reserve(
    db: Database,
    service: str,
    detail: str = "",
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> None:
    """Record one request, or raise ``QuotaExceededError`` without recording anything."""
    with db.transaction():
        at = now()
        for limit in limits_for(db, service):
            if _count(db, service, at - limit.window) >= limit.max_requests:
                raise QuotaExceededError(service, limit, next_free_at(db, service, limit, at))
        db.execute(
            "INSERT INTO api_requests (service, at, detail) VALUES (?, ?, ?)",
            (service, ts(at), detail),
        )


def tiingo_symbols_this_month(db: Database, now: datetime | None = None) -> set[str]:
    now = now or datetime.now(UTC)
    rows = db.execute(
        "SELECT DISTINCT detail FROM api_requests WHERE service = ? AND at > ?",
        (TIINGO, ts(now - timedelta(days=31))),
    ).fetchall()
    return {r[0] for r in rows if r[0]}
