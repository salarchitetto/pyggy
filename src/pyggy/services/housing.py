"""Town listings (RentCast, capped and cached) and typical home values (Zillow Research)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx

from pyggy.connectors import housing as conn
from pyggy.connectors.http import ApiError
from pyggy.redact import redact
from pyggy.services import quota
from pyggy.storage.codec import day, dec, to_ts, ts
from pyggy.storage.db import Database
from pyggy.storage.repos import planning
from pyggy.storage.secrets import RENTCAST_KEY, SecretStore

CACHE_DAYS = 7
ZHVI_SOURCE = "zillow_research_zhvi"
ZHVI_URL_SETTING = "zhvi_city_url"
ZHVI_SINCE = "2015-01-01"

Now = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


class RentCastKeyError(RuntimeError):
    """RentCast turned the key away (HTTP 401 or 403), in plain words. Every request would
    fail the same way, so a search of several towns stops at the first."""

    plain = True  # shown as written, without the error's type


INACTIVE = "subscription-inactive"


def _plain(exc: ApiError) -> ApiError | RentCastKeyError:
    """RentCast's key refusals, said plainly; any other error as it was."""
    if not exc.bad_key:
        return exc
    if INACTIVE in str(exc):
        return RentCastKeyError(
            "RentCast says your key isn’t on an active plan yet, so it won’t answer. In your "
            "RentCast dashboard (app.rentcast.io), open API and turn on a plan for the key. "
            "The free plan is enough: Pyggy stays at or under 40 requests a month. Your key "
            "stays the same, so there’s nothing to change in Pyggy."
        )
    return RentCastKeyError(
        "RentCast didn’t accept your key. Check it in Connections → RentCast, and use "
        "Replace to paste it again if it changed."
    )


class RentCastNotConfiguredError(RuntimeError):
    plain = True  # shown as written, without the error's type


# -- listings -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StoredListing:
    id: str
    source: str
    record: conn.ListingRecord
    last_seen_at: datetime | None


@dataclass(frozen=True, slots=True)
class TownSearch:
    city: str
    state: str
    listings: list[StoredListing]
    fetched_at: datetime | None
    from_cache: bool
    total: int | None


def _key(city: str, state: str) -> str:
    return f"{city.strip().lower()}|{state.strip().upper()}"


def _last_search(db: Database, key: str) -> tuple[datetime, int | None] | None:
    row = db.execute(
        "SELECT fetched_at, total_count FROM listing_searches WHERE provider = 'rentcast' "
        "AND query_key = ? ORDER BY fetched_at DESC LIMIT 1",
        (key,),
    ).fetchone()
    if not row:
        return None
    fetched = to_ts(row[0])
    return (fetched, row[1]) if fetched else None


def upsert_listings(
    db: Database, records: Iterable[conn.ListingRecord], source: str, seen_at: datetime
) -> None:
    """Store homes from a search: ``listings`` holds each one as last seen, and
    ``listing_history`` gains a row per home, so price changes are never lost."""
    now = ts(seen_at)
    rows = list(records)
    db.executemany(
        "INSERT INTO listings (id, source, address, city, state, zip, price, bedrooms, "
        "bathrooms, square_feet, lot_size, year_built, property_type, hoa_monthly, status, "
        "listed_date, days_on_market, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET price=excluded.price, status=excluded.status, "
        "days_on_market=excluded.days_on_market, hoa_monthly=excluded.hoa_monthly, "
        "last_seen_at=excluded.last_seen_at",
        [
            (
                f"{source}-{r.provider_id}",
                source,
                r.address,
                r.city,
                r.state,
                r.zip,
                dec(r.price),
                dec(r.bedrooms),
                dec(r.bathrooms),
                r.square_feet,
                r.lot_size,
                r.year_built,
                r.property_type,
                dec(r.hoa_monthly),
                r.status,
                day(r.listed_date),
                r.days_on_market,
                now,
                now,
            )
            for r in rows
        ],
    )
    # the history: one row per home per sighting, never changed afterwards
    db.executemany(
        "INSERT INTO listing_history (listing_id, seen_at, price, status, days_on_market, "
        "hoa_monthly) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                f"{source}-{r.provider_id}",
                now,
                dec(r.price),
                r.status,
                r.days_on_market,
                dec(r.hoa_monthly),
            )
            for r in rows
        ],
    )


def list_listings(db: Database, city: str, state: str) -> list[StoredListing]:
    rows = db.execute(
        "SELECT id, source, address, city, state, zip, price, bedrooms, bathrooms, "
        "square_feet, lot_size, year_built, property_type, hoa_monthly, status, listed_date, "
        "days_on_market, last_seen_at FROM listings WHERE lower(city) = ? AND upper(state) = ? "
        "AND hidden = 0 ORDER BY CAST(price AS REAL)",
        (city.strip().lower(), state.strip().upper()),
    ).fetchall()

    def d(v: str | None) -> Decimal | None:
        return Decimal(v) if v is not None else None

    result = []
    for r in rows:
        from datetime import date as _date

        record = conn.ListingRecord(
            r[0].split("-", 1)[1] if "-" in r[0] else r[0],
            r[2],
            r[3],
            r[4],
            r[5],
            d(r[6]),
            d(r[7]),
            d(r[8]),
            r[9],
            r[10],
            r[11],
            r[12],
            d(r[13]),
            r[14],
            _date.fromisoformat(r[15]) if r[15] else None,
            r[16],
        )
        result.append(StoredListing(r[0], r[1], record, to_ts(r[17])))
    return result


def refresh_days(towns: int, cap: int) -> int:
    """Days between checks of each town: weekly, or slower when weekly checks of every town
    would pass the monthly cap (31 days), so RentCast never goes over."""
    if towns <= 0 or cap <= 0:
        return CACHE_DAYS
    return max(CACHE_DAYS, -(-31 * towns // cap))


def query_key(city: str, state: str, filters: Mapping[str, str] | None = None) -> str:
    """What a search is cached under: the town, plus the filters sent with it."""
    key = _key(city, state)
    if filters:
        key += "|" + ";".join(f"{k}={v}" for k, v in sorted(filters.items()))
    return key


def _wait_days(db: Database) -> int:
    towns = planning.get_setting(db, "towns", []) or []
    return refresh_days(len(towns), quota.rentcast_cap(db))


@dataclass(frozen=True, slots=True)
class TownQuery:
    city: str
    state: str
    filters: Mapping[str, str]


def is_fresh(db: Database, query: TownQuery, now: Now = _now) -> bool:
    """Whether a search would come from the cache (no request): same town and filters,
    searched recently enough."""
    last = _last_search(db, query_key(query.city, query.state, query.filters))
    return last is not None and now() - last[0] < timedelta(days=_wait_days(db))


@dataclass(frozen=True)
class AllTowns:
    """What "Search all towns" did, town by town."""

    searched: tuple[str, ...]  # a RentCast request each
    fresh: tuple[str, ...]  # kept results, no request
    skipped: tuple[str, ...]  # the monthly limit was reached first
    failed: tuple[tuple[str, str], ...]  # (town, why)

    @property
    def requests(self) -> int:
        return len(self.searched)


def search_towns(
    db: Database,
    secrets: SecretStore,
    queries: Iterable[TownQuery],
    *,
    transport: httpx.BaseTransport | None = None,
    now: Now = _now,
) -> AllTowns:
    """Every watched town in one go: fresh results are kept, the rest cost one request each,
    in order, until the monthly limit. One town failing doesn't stop the others."""
    if not secrets.get(RENTCAST_KEY):
        raise RentCastNotConfiguredError("Add your RentCast API key in Connections first.")
    searched: list[str] = []
    fresh: list[str] = []
    skipped: list[str] = []
    failed: list[tuple[str, str]] = []
    for q in queries:
        name = q.city
        if skipped:  # out of requests: the rest wait too
            skipped.append(name)
            continue
        try:
            result = search_town(
                db, secrets, q.city, q.state, filters=q.filters, transport=transport, now=now
            )
        except quota.QuotaExceededError:
            skipped.append(name)
            continue
        except (ApiError, httpx.HTTPError) as exc:  # RentCastKeyError isn't caught: it stops
            failed.append((name, redact(str(exc)) or type(exc).__name__))
            continue
        (fresh if result.from_cache else searched).append(name)
    return AllTowns(tuple(searched), tuple(fresh), tuple(skipped), tuple(failed))


def search_town(
    db: Database,
    secrets: SecretStore,
    city: str,
    state: str,
    *,
    force: bool = False,
    filters: Mapping[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
    now: Now = _now,
) -> TownSearch:
    """Listings for a town: from the 7-day cache, or one RentCast request (quota-checked).
    ``filters`` go with the request; a search with other filters isn't served from the cache."""
    key = query_key(city, state, filters)
    last = _last_search(db, key)
    if last is not None and not force and now() - last[0] < timedelta(days=_wait_days(db)):
        return TownSearch(city, state, list_listings(db, city, state), last[0], True, last[1])
    api_key = secrets.get(RENTCAST_KEY)
    if not api_key:
        raise RentCastNotConfiguredError("Add your RentCast API key in Connections first.")
    quota.reserve(db, quota.RENTCAST, key, now)  # raises before any request is sent
    client = conn.RentCastClient(api_key, transport)
    try:
        page = client.sale_listings(city.strip(), state.strip().upper(), filters=filters)
    except ApiError as exc:
        raise _plain(exc) from exc
    finally:
        client.close()
    fetched = now()
    with db.transaction():
        upsert_listings(db, page.listings, "rentcast", fetched)
        db.execute(
            "INSERT INTO listing_searches (provider, query_key, fetched_at, result_count, "
            "total_count) VALUES ('rentcast', ?, ?, ?, ?)",
            (key, ts(fetched), len(page.listings), page.total),
        )
    return TownSearch(city, state, list_listings(db, city, state), fetched, False, page.total)


def estimate_value(
    db: Database,
    secrets: SecretStore,
    address: str,
    transport: httpx.BaseTransport | None = None,
    now: Now = _now,
) -> conn.ValueEstimate:
    api_key = secrets.get(RENTCAST_KEY)
    if not api_key:
        raise RentCastNotConfiguredError("Add your RentCast API key in Connections first.")
    quota.reserve(db, quota.RENTCAST, f"avm:{address[:40]}", now)
    client = conn.RentCastClient(api_key, transport)
    try:
        return client.value_estimate(address)
    except ApiError as exc:
        raise _plain(exc) from exc
    finally:
        client.close()


@dataclass(frozen=True, slots=True)
class RentCastUsage:
    used: int
    cap: int
    next_free_at: datetime | None


def rentcast_usage(db: Database, now: Now = _now) -> RentCastUsage:
    cap = quota.rentcast_cap(db)
    limit = quota.Limit(quota.RENTCAST_WINDOW, cap, "in any 31 days")
    return RentCastUsage(
        quota.used(db, quota.RENTCAST, quota.RENTCAST_WINDOW, now()),
        cap,
        quota.next_free_at(db, quota.RENTCAST, limit, now()),
    )


# -- Zillow Research home values ----------------------------------------------------


def zhvi_url(db: Database) -> str:
    return str(planning.get_setting(db, ZHVI_URL_SETTING, conn.ZHVI_CITY_URL))


def store_home_values(db: Database, rows: list[conn.HomeValueRow], fetched: datetime) -> int:
    with db.transaction():
        db.executemany(
            "INSERT INTO home_values (source, region_type, region_name, state, county, month, "
            "value, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
            "value=excluded.value, fetched_at=excluded.fetched_at, county=excluded.county",
            [
                (
                    ZHVI_SOURCE,
                    r.region_type,
                    r.region_name,
                    r.state,
                    r.county,
                    r.month,
                    dec(r.value),
                    ts(fetched),
                )
                for r in rows
            ],
        )
    return len(rows)


def update_home_values(
    db: Database,
    states: set[str],
    transport: httpx.BaseTransport | None = None,
    now: Now = _now,
) -> int:
    rows = conn.download_zhvi(zhvi_url(db), {s.upper() for s in states}, ZHVI_SINCE, transport)
    return store_home_values(db, rows, now())


def import_home_values_file(db: Database, data: bytes, states: set[str], now: Now = _now) -> int:
    rows = conn.read_zhvi_file(data, {s.upper() for s in states}, ZHVI_SINCE)
    return store_home_values(db, rows, now())


@dataclass(frozen=True, slots=True)
class TownValue:
    city: str
    state: str
    county: str
    month: str
    value: Decimal
    fetched_at: datetime | None
    one_year_change: Decimal | None  # fraction, e.g. 0.042
    attribution: str = conn.ZILLOW_ATTRIBUTION


def town_value(db: Database, city: str, state: str) -> TownValue | None:
    rows = db.execute(
        "SELECT region_name, state, county, month, value, fetched_at FROM home_values "
        "WHERE source = ? AND region_type = 'city' AND lower(region_name) = ? AND state = ? "
        "ORDER BY month DESC LIMIT 13",
        (ZHVI_SOURCE, city.strip().lower(), state.strip().upper()),
    ).fetchall()
    if not rows:
        return None
    latest = Decimal(rows[0][4])
    change = None
    if len(rows) == 13 and Decimal(rows[12][4]) > 0:
        change = latest / Decimal(rows[12][4]) - 1
    return TownValue(
        rows[0][0], rows[0][1], rows[0][2], rows[0][3], latest, to_ts(rows[0][5]), change
    )
