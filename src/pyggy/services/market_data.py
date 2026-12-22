"""Keep prices and mortgage rates current, within each provider's free limits."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx

from pyggy.connectors.http import ApiError
from pyggy.connectors.market import MORTGAGE_30Y, FredClient, TiingoClient
from pyggy.services import quota
from pyggy.storage.codec import day, dec, to_ts, ts
from pyggy.storage.db import Database
from pyggy.storage.repos import snapshots
from pyggy.storage.secrets import FRED_KEY, TIINGO_KEY, SecretStore

PRICE_HISTORY_DAYS = 730
RATE_HISTORY_DAYS = 5 * 365
TIINGO_SYMBOL_BUDGET = 450  # free plan: 500 unique symbols per month
TIINGO_SOURCE = "tiingo"
FRED_SOURCE = "fred"

Now = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class UpdateReport:
    updated: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def priced_tickers(db: Database) -> dict[str, str]:
    """security id -> ticker, for held securities that have a ticker and aren't cash."""
    securities = snapshots.list_securities(db)
    held = {h.security_id for h in snapshots.latest_holdings(db)}
    return {
        sid: sec.ticker.upper()
        for sid, sec in securities.items()
        if sid in held and sec.ticker and not sec.is_cash_equivalent
    }


def _last_price_date(db: Database, security_id: str) -> date | None:
    row = db.execute(
        "SELECT max(date) FROM prices WHERE security_id = ? AND source = ?",
        (security_id, TIINGO_SOURCE),
    ).fetchone()
    return date.fromisoformat(row[0]) if row and row[0] else None


def _last_trading_day(today: date) -> date:
    d = today - timedelta(days=1)
    while d.weekday() >= 5:  # skip weekends (holidays just return no rows)
        d -= timedelta(days=1)
    return d


def update_prices(
    db: Database,
    secrets: SecretStore,
    transport: httpx.BaseTransport | None = None,
    now: Now = _now,
) -> UpdateReport:
    report = UpdateReport()
    key = secrets.get(TIINGO_KEY)
    if not key:
        return report
    today = now().date()
    target = _last_trading_day(today)
    tickers = priced_tickers(db)
    used_symbols = quota.tiingo_symbols_this_month(db, now())
    client = TiingoClient(key, transport)
    try:
        for security_id, ticker in sorted(tickers.items(), key=lambda kv: kv[1]):
            last = _last_price_date(db, security_id)
            if last is not None and last >= target:
                report.skipped.append(ticker)
                continue
            if ticker not in used_symbols and len(used_symbols) >= TIINGO_SYMBOL_BUDGET:
                report.warnings.append(f"{ticker}: Tiingo free-plan symbol limit reached.")
                continue
            start = (
                (last + timedelta(days=1)) if last else today - timedelta(days=PRICE_HISTORY_DAYS)
            )
            try:
                quota.reserve(db, quota.TIINGO, ticker, now)
                used_symbols.add(ticker)
                rows = client.daily(ticker, start, today)
            except quota.QuotaExceededError as exc:
                report.warnings.append(str(exc))
                break
            except ApiError as exc:
                if exc.bad_key:
                    report.warnings.append("Tiingo rejected the API key.")
                    break
                report.warnings.append(f"{ticker}: {exc}")
                continue
            snapshots.record_prices(db, security_id, [(d, c) for d, c, _v in rows], TIINGO_SOURCE)
            snapshots.record_dividends(
                db, security_id, [(d, v) for d, _c, v in rows], TIINGO_SOURCE
            )
            report.updated.append(ticker)
    finally:
        client.close()
    return report


def latest_close(db: Database, security_id: str) -> tuple[date, Decimal] | None:
    row = db.execute(
        "SELECT date, close FROM prices WHERE security_id = ? ORDER BY date DESC LIMIT 1",
        (security_id,),
    ).fetchone()
    return (date.fromisoformat(row[0]), Decimal(row[1])) if row else None


# -- mortgage rates ------------------------------------------------------------------


def update_mortgage_rate(
    db: Database,
    secrets: SecretStore,
    transport: httpx.BaseTransport | None = None,
    now: Now = _now,
) -> UpdateReport:
    return _update_fred(db, secrets, [(MORTGAGE_30Y, RATE_HISTORY_DAYS)], transport, now)


# Market facts for Today (daily closes on FRED): S&P 500, Nasdaq Composite, 10-year Treasury.
MARKET_SERIES = {"SP500": "S&P 500", "NASDAQCOM": "Nasdaq", "DGS10": "10-year Treasury"}
MARKET_HISTORY_DAYS = 45


def update_market_indexes(
    db: Database,
    secrets: SecretStore,
    transport: httpx.BaseTransport | None = None,
    now: Now = _now,
) -> UpdateReport:
    series = [(sid, MARKET_HISTORY_DAYS) for sid in MARKET_SERIES]
    return _update_fred(db, secrets, series, transport, now)


def _update_fred(
    db: Database,
    secrets: SecretStore,
    series: list[tuple[str, int]],
    transport: httpx.BaseTransport | None,
    now: Now,
) -> UpdateReport:
    """Fetch each FRED series at most about once a day, with the user's own key."""
    report = UpdateReport()
    key = secrets.get(FRED_KEY)
    if not key:
        return report
    client = FredClient(key, transport)
    try:
        for series_id, history_days in series:
            row = db.execute(
                "SELECT max(date), max(fetched_at) FROM market_series WHERE series_id = ?",
                (series_id,),
            ).fetchone()
            last_date = date.fromisoformat(row[0]) if row and row[0] else None
            last_fetch = to_ts(row[1]) if row and row[1] else None
            if last_fetch and now() - last_fetch < timedelta(hours=20):
                report.skipped.append(series_id)
                continue
            start = (
                (last_date + timedelta(days=1))
                if last_date
                else (now().date() - timedelta(days=history_days))
            )
            try:
                quota.reserve(db, quota.FRED, series_id, now)
                observations = client.observations(series_id, start)
            except (quota.QuotaExceededError, ApiError) as exc:
                bad = isinstance(exc, ApiError) and exc.bad_key
                report.warnings.append("FRED rejected the API key." if bad else str(exc))
                if bad or isinstance(exc, quota.QuotaExceededError):
                    break
                continue
            fetched = ts(now())
            db.executemany(
                "INSERT OR IGNORE INTO market_series (series_id, date, value, source, fetched_at) "
                "VALUES (?, ?, ?, ?, ?)",
                [(series_id, day(d), dec(v), FRED_SOURCE, fetched) for d, v in observations],
            )
            # Remember the check even when there was nothing new, so we don't ask again today.
            if not observations and last_date:
                db.execute(
                    "UPDATE market_series SET fetched_at = ? WHERE series_id = ? AND date = ?",
                    (fetched, series_id, day(last_date)),
                )
            report.updated.append(series_id)
    finally:
        client.close()
    return report


def market_points(db: Database, series_id: str, limit: int = 30) -> list[tuple[date, Decimal]]:
    """The latest observations of a FRED series, oldest first."""
    rows = db.execute(
        "SELECT date, value FROM market_series WHERE series_id = ? ORDER BY date DESC LIMIT ?",
        (series_id, limit),
    ).fetchall()
    return [(date.fromisoformat(d), Decimal(v)) for d, v in reversed(rows)]


@dataclass(frozen=True, slots=True)
class Rate:
    week: date
    percent: Decimal
    fetched_at: datetime | None
    source: str = "Freddie Mac PMMS 30-year fixed, via FRED (MORTGAGE30US)"


def latest_mortgage_rate(db: Database) -> Rate | None:
    row = db.execute(
        "SELECT date, value, fetched_at FROM market_series WHERE series_id = ? "
        "ORDER BY date DESC LIMIT 1",
        (MORTGAGE_30Y,),
    ).fetchone()
    if not row:
        return None
    return Rate(date.fromisoformat(row[0]), Decimal(row[1]), to_ts(row[2]))
