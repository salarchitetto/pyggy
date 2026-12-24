"""Tiingo, FRED, RentCast (capped) and Zillow Research, against fake servers."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from finance_core.models import Account, AccountType, Holding, Security, TaxTreatment
from pyggy.connectors.housing import parse_zhvi
from pyggy.connectors.http import ApiError
from pyggy.services import housing, market_data, quota
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import snapshots
from pyggy.storage.secrets import FRED_KEY, RENTCAST_KEY, TIINGO_KEY, MemorySecretStore

NOW = datetime(2026, 12, 21, 18, tzinfo=UTC)  # a Monday


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


def recorder(handler):
    calls = []

    def wrapped(request):
        calls.append(request)
        return handler(request)

    return httpx.MockTransport(wrapped), calls


@pytest.fixture
def secrets():
    s = MemorySecretStore()
    s.set(TIINGO_KEY, "tiingo-test-key")
    s.set(FRED_KEY, "fred-test-key")
    s.set(RENTCAST_KEY, "rentcast-test-key")
    return s


def _hold(db, *tickers):
    account_repo.upsert_account(
        db, Account("brk", "Brokerage", AccountType.BROKERAGE, TaxTreatment.TAXABLE)
    )
    secs = [Security(f"s-{t}", t, t, "etf") for t in tickers]
    secs.append(Security("s-cash", None, "Cash", "cash", is_cash_equivalent=True))
    snapshots.upsert_securities(db, secs)
    snapshots.append_holdings(
        db, [Holding("brk", s.id, Decimal(1), Decimal(1), NOW, None, NOW) for s in secs], "test"
    )


# -- quota --------------------------------------------------------------------------


def test_rentcast_cap_is_a_rolling_31_day_window(db):
    clock = Clock(NOW - timedelta(days=40))
    quota.set_rentcast_cap(db, 3)
    for _ in range(3):
        quota.reserve(db, quota.RENTCAST, "x", clock)
    with pytest.raises(quota.QuotaExceededError) as info:
        quota.reserve(db, quota.RENTCAST, "x", clock)
    assert info.value.available_at == clock.t + timedelta(days=31)
    clock.t = NOW - timedelta(days=40) + timedelta(days=31, seconds=1)
    quota.reserve(db, quota.RENTCAST, "x", clock)  # the oldest dropped out of the window


def test_default_cap_is_40(db):
    assert quota.rentcast_cap(db) == 40
    with pytest.raises(ValueError):
        quota.set_rentcast_cap(db, -1)


def test_refused_request_is_not_recorded(db):
    quota.set_rentcast_cap(db, 0)
    with pytest.raises(quota.QuotaExceededError):
        quota.reserve(db, quota.RENTCAST, "x", Clock())
    assert quota.used(db, quota.RENTCAST, timedelta(days=31), NOW) == 0


# -- RentCast ----------------------------------------------------------------------

LISTING = {
    "id": "123-Main-St",
    "formattedAddress": "123 Main St, Exampletown, NJ 07000",
    "city": "Exampletown",
    "state": "NJ",
    "zipCode": "07000",
    "price": 650000,
    "bedrooms": 3,
    "bathrooms": 2.5,
    "squareFootage": 1800,
    "lotSize": 5000,
    "yearBuilt": 1950,
    "propertyType": "Single Family",
    "hoa": {"fee": 0},
    "status": "Active",
    "listedDate": "2026-12-01T00:00:00.000Z",
    "daysOnMarket": 20,
}


def test_town_search_caches_for_a_week_and_never_exceeds_cap(db, secrets):
    transport, calls = recorder(
        lambda r: httpx.Response(200, json=[LISTING], headers={"X-Total-Count": "1"})
    )
    clock = Clock()
    first = housing.search_town(db, secrets, "Exampletown", "nj", transport=transport, now=clock)
    assert not first.from_cache and first.total == 1
    [stored] = first.listings
    assert stored.record.price == Decimal(650000) and stored.record.bathrooms == Decimal("2.5")
    req = calls[0]
    assert req.headers["X-Api-Key"] == "rentcast-test-key"
    assert req.url.params["limit"] == "500" and req.url.params["state"] == "NJ"

    clock.t = NOW + timedelta(days=6)
    again = housing.search_town(db, secrets, "exampletown", "NJ", transport=transport, now=clock)
    assert again.from_cache and len(calls) == 1  # no request spent

    quota.set_rentcast_cap(db, 1)
    clock.t = NOW + timedelta(days=8)
    with pytest.raises(quota.QuotaExceededError):
        housing.search_town(db, secrets, "Exampletown", "NJ", transport=transport, now=clock)
    assert len(calls) == 1  # refused before sending anything
    usage = housing.rentcast_usage(db, clock)
    assert usage.used == 1 and usage.cap == 1 and usage.next_free_at is not None


def test_search_sends_the_filters_and_other_filters_are_a_new_search(db, secrets):
    from finance_core.home_search import HomeSearch

    transport, calls = recorder(lambda r: httpx.Response(200, json=[LISTING]))
    search = HomeSearch(types=("Single Family", "Condo"), beds_min=Decimal(3))
    params = search.search_params(affordable=Decimal(700000), over_asking=Decimal("0.10"))
    clock = Clock()
    housing.search_town(
        db, secrets, "Exampletown", "NJ", filters=params, transport=transport, now=clock
    )
    sent = calls[0].url.params
    assert sent["propertyType"] == "Single Family|Condo" and sent["bedrooms"] == "3:*"
    assert sent["price"] == "*:700000"  # 700k offer / 1.10 over asking * 1.10 headroom
    assert sent["city"] == "Exampletown" and sent["status"] == "Active"
    housing.search_town(
        db, secrets, "Exampletown", "NJ", filters=params, transport=transport, now=clock
    )
    assert len(calls) == 1  # same filters: the saved results
    wider = HomeSearch(types=("Single Family",)).search_params()
    housing.search_town(
        db, secrets, "Exampletown", "NJ", filters=wider, transport=transport, now=clock
    )
    assert len(calls) == 2 and "price" not in calls[1].url.params


def test_failed_request_still_counts(db, secrets):
    transport, _ = recorder(lambda r: httpx.Response(500, text="oops"))
    with pytest.raises(ApiError):
        housing.search_town(db, secrets, "X", "NJ", transport=transport, now=Clock())
    assert housing.rentcast_usage(db, Clock()).used == 1


def test_value_estimate(db, secrets):
    transport, _ = recorder(
        lambda r: httpx.Response(
            200, json={"price": 720000, "priceRangeLow": 680000, "priceRangeHigh": 760000}
        )
    )
    est = housing.estimate_value(db, secrets, "1 Example Rd, Exampletown, NJ", transport, Clock())
    assert est.price == Decimal(720000) and est.low == Decimal(680000)


def test_no_key(db):
    with pytest.raises(housing.RentCastNotConfiguredError):
        housing.search_town(db, MemorySecretStore(), "X", "NJ", now=Clock())


# -- Zillow Research ------------------------------------------------------------

ZHVI = (
    "RegionID,SizeRank,RegionName,RegionType,StateName,State,Metro,CountyName,"
    "2014-12-31,2025-11-30,2026-11-30\n"
    "1,1,Exampletown,city,NJ,NJ,Metro,Essex County,300000,600000.4,624000.6\n"
    "2,2,Elsewhere,city,NY,NY,Metro,Kings County,1,2,3\n"
)


def test_parse_zhvi_filters_state_and_months():
    rows = list(parse_zhvi(ZHVI.splitlines(), {"NJ"}, "2015-01-01"))
    assert [(r.region_name, r.month, r.value) for r in rows] == [
        ("Exampletown", "2025-11-30", Decimal(600000)),
        ("Exampletown", "2026-11-30", Decimal(624001)),
    ]


def test_home_values_download_and_town_value(db):
    transport, _ = recorder(lambda r: httpx.Response(200, text=ZHVI))
    assert housing.update_home_values(db, {"nj"}, transport, Clock()) == 2
    tv = housing.town_value(db, "exampletown", "NJ")
    assert tv.value == Decimal(624001) and tv.county == "Essex County"
    assert tv.one_year_change is None  # needs 13 months of data
    assert "Zillow" in tv.attribution


def test_home_values_moved_file(db):
    transport, _ = recorder(lambda r: httpx.Response(404))
    with pytest.raises(Exception, match="moved"):
        housing.update_home_values(db, {"NJ"}, transport, Clock())


# -- Tiingo -------------------------------------------------------------------------


def test_prices_fetch_once_per_trading_day_and_skip_cash(db, secrets):
    _hold(db, "VTI", "BND")
    transport, calls = recorder(
        lambda r: httpx.Response(
            200,
            json=[
                {"date": "2026-12-17T00:00:00.000Z", "close": 310.5, "adjClose": 309.9},
                {"date": "2026-12-18T00:00:00.000Z", "close": 312.25, "adjClose": 311.6},
            ],
        )
    )
    report = market_data.update_prices(db, secrets, transport, Clock())
    assert sorted(report.updated) == ["BND", "VTI"] and len(calls) == 2
    assert calls[0].headers["Authorization"] == "Token tiingo-test-key"
    assert market_data.latest_close(db, "s-VTI") == (date(2026, 12, 18), Decimal("312.25"))
    # Up to the last trading day (Fri 18th) already: nothing more is requested.
    report = market_data.update_prices(db, secrets, transport, Clock())
    assert len(calls) == 2 and sorted(report.skipped) == ["BND", "VTI"]


def test_prices_bad_key_stops(db, secrets):
    _hold(db, "VTI", "BND")
    transport, calls = recorder(lambda r: httpx.Response(401, text="bad"))
    report = market_data.update_prices(db, secrets, transport, Clock())
    assert len(calls) == 1 and "rejected" in report.warnings[0]


def test_no_tiingo_key_does_nothing(db):
    _hold(db, "VTI")
    assert market_data.update_prices(db, MemorySecretStore(), None, Clock()).updated == []


# -- FRED -----------------------------------------------------------------------------


def test_mortgage_rate_daily(db, secrets):
    transport, calls = recorder(
        lambda r: httpx.Response(
            200,
            json={
                "observations": [
                    {"date": "2026-12-11", "value": "6.31"},
                    {"date": "2026-12-18", "value": "."},
                ]
            },
        )
    )
    clock = Clock()
    market_data.update_mortgage_rate(db, secrets, transport, clock)
    rate = market_data.latest_mortgage_rate(db)
    assert rate.percent == Decimal("6.31") and rate.week == date(2026, 12, 11)
    assert calls[0].url.params["series_id"] == "MORTGAGE30US"
    clock.t = NOW + timedelta(hours=3)
    assert market_data.update_mortgage_rate(db, secrets, transport, clock).skipped
    assert len(calls) == 1


def test_search_all_towns_keeps_fresh_ones_and_stops_at_the_limit(db, secrets):
    transport, calls = recorder(lambda r: httpx.Response(200, json=[LISTING]))
    clock = Clock()
    q = [
        housing.TownQuery("Exampletown", "NJ", {"price": "*:700000"}),
        housing.TownQuery("Sampleville", "NJ", {"price": "*:650000"}),
        housing.TownQuery("Testburg", "NJ", {"price": "*:600000"}),
    ]
    housing.search_town(
        db, secrets, "Exampletown", "NJ", filters=q[0].filters, transport=transport, now=clock
    )
    assert [housing.is_fresh(db, x, clock) for x in q] == [True, False, False]
    quota.set_rentcast_cap(db, 2)  # one used, one left
    result = housing.search_towns(db, secrets, q, transport=transport, now=clock)
    assert result.fresh == ("Exampletown",)  # same town and filters: no request
    assert result.searched == ("Sampleville",)
    assert result.skipped == ("Testburg",)  # out of requests: refused before sending
    assert len(calls) == 2 and result.requests == 1
    assert housing.rentcast_usage(db, clock).used == 2


def test_search_all_towns_carries_on_past_one_failure(db, secrets):
    def handler(request):
        if request.url.params["city"] == "Brokentown":
            return httpx.Response(500, text="oops")
        return httpx.Response(200, json=[LISTING])

    transport, calls = recorder(handler)
    q = [housing.TownQuery("Brokentown", "NJ", {}), housing.TownQuery("Sampleville", "NJ", {})]
    result = housing.search_towns(db, secrets, q, transport=transport, now=Clock())
    assert [t for t, _why in result.failed] == ["Brokentown"]
    assert result.searched == ("Sampleville",) and len(calls) == 2


def test_search_all_towns_stops_at_once_on_a_bad_key(db, secrets):
    transport, calls = recorder(lambda r: httpx.Response(401, text="no"))
    q = [housing.TownQuery("Exampletown", "NJ", {}), housing.TownQuery("Sampleville", "NJ", {})]
    with pytest.raises(housing.RentCastKeyError, match="didn’t accept your key"):
        housing.search_towns(db, secrets, q, transport=transport, now=Clock())
    assert len(calls) == 1  # not once per town


def test_a_key_without_an_active_plan_is_explained(db, secrets):
    body = {
        "status": 403,
        "error": "billing/subscription-inactive",
        "message": "The provided API key is not associated with an active API subscription.",
    }
    transport, _ = recorder(lambda r: httpx.Response(403, json=body))
    with pytest.raises(housing.RentCastKeyError) as err:
        housing.search_town(db, secrets, "Exampletown", "NJ", transport=transport, now=Clock())
    text = str(err.value)
    assert "active plan" in text and "app.rentcast.io" in text and "HTTP" not in text
    with pytest.raises(housing.RentCastKeyError):
        housing.estimate_value(db, secrets, "1 Example Rd", transport=transport, now=Clock())


def test_search_all_towns_needs_a_key(db):
    with pytest.raises(housing.RentCastNotConfiguredError):
        housing.search_towns(db, MemorySecretStore(), [housing.TownQuery("X", "NJ", {})])


def test_the_rentcast_limit_never_goes_past_the_free_50(db):
    with pytest.raises(ValueError):
        quota.set_rentcast_cap(db, 51)
    quota.set_rentcast_cap(db, 50)
    assert quota.rentcast_cap(db) == 50
    from pyggy.storage.repos import planning

    planning.set_setting(db, "rentcast_cap", 1000)  # saved by an older version
    assert quota.rentcast_cap(db) == 50


def test_every_sighting_is_kept_and_cant_be_changed(db, secrets):
    prices = iter([650000, 625000])
    transport, _ = recorder(
        lambda r: httpx.Response(200, json=[{**LISTING, "price": next(prices)}])
    )
    clock = Clock()
    housing.search_town(db, secrets, "Exampletown", "NJ", transport=transport, now=clock)
    clock.t = NOW + timedelta(days=8)
    housing.search_town(db, secrets, "Exampletown", "NJ", transport=transport, now=clock)
    [latest] = housing.list_listings(db, "Exampletown", "NJ")
    assert latest.record.price == Decimal(625000)  # listings: as last seen
    seen = db.execute("SELECT price, seen_at FROM listing_history ORDER BY seen_at").fetchall()
    assert [Decimal(p) for p, _ in seen] == [Decimal(650000), Decimal(625000)]  # the price cut
    with pytest.raises(Exception, match="append-only"):
        db.execute("UPDATE listing_history SET price = '1'")
    with pytest.raises(Exception, match="append-only"):
        db.execute("DELETE FROM listing_history")
