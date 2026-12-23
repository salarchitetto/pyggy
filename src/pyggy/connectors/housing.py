"""Housing data: RentCast listings/valuations (user key, metered) and Zillow Research CSVs.

Nothing here scrapes a website. RentCast is an official API. Zillow Research publishes
its Home Value Index as downloadable CSV files, free to use with attribution.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import httpx

from pyggy.connectors.http import ApiError, get_json, make_client

RENTCAST_BASE = "https://api.rentcast.io/v1"
# Zillow occasionally moves these files; the URL is a user setting with this default.
ZHVI_CITY_URL = (
    "https://files.zillowstatic.com/research/public_csvs/zhvi/"
    "City_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
)
ZILLOW_ATTRIBUTION = "Zillow Home Value Index (ZHVI), Zillow Research"


@dataclass(frozen=True, slots=True)
class ListingRecord:
    provider_id: str
    address: str
    city: str
    state: str
    zip: str
    price: Decimal | None
    bedrooms: Decimal | None
    bathrooms: Decimal | None
    square_feet: int | None
    lot_size: int | None
    year_built: int | None
    property_type: str
    hoa_monthly: Decimal | None
    status: str
    listed_date: date | None
    days_on_market: int | None


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _int(value: Any) -> int | None:
    return None if value is None else int(value)


def map_listing(raw: dict[str, Any]) -> ListingRecord:
    hoa = raw.get("hoa") or {}
    listed = raw.get("listedDate")
    return ListingRecord(
        provider_id=str(raw["id"]),
        address=str(raw.get("formattedAddress") or raw.get("addressLine1") or ""),
        city=str(raw.get("city") or ""),
        state=str(raw.get("state") or ""),
        zip=str(raw.get("zipCode") or ""),
        price=_dec(raw.get("price")),
        bedrooms=_dec(raw.get("bedrooms")),
        bathrooms=_dec(raw.get("bathrooms")),
        square_feet=_int(raw.get("squareFootage")),
        lot_size=_int(raw.get("lotSize")),
        year_built=_int(raw.get("yearBuilt")),
        property_type=str(raw.get("propertyType") or ""),
        hoa_monthly=_dec(hoa.get("fee")) if isinstance(hoa, dict) else None,
        status=str(raw.get("status") or ""),
        listed_date=date.fromisoformat(str(listed)[:10]) if listed else None,
        days_on_market=_int(raw.get("daysOnMarket")),
    )


@dataclass(frozen=True, slots=True)
class ListingPage:
    listings: list[ListingRecord]
    total: int | None


@dataclass(frozen=True, slots=True)
class ValueEstimate:
    price: Decimal
    low: Decimal | None
    high: Decimal | None


class RentCastClient:
    """Each method call is exactly one billable request. Callers must reserve quota first."""

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._headers = {"X-Api-Key": api_key, "Accept": "application/json"}
        self._http = make_client(transport)

    def close(self) -> None:
        self._http.close()

    def sale_listings(
        self, city: str, state: str, limit: int = 500, filters: Mapping[str, str] | None = None
    ) -> ListingPage:
        """Active listings in a town. ``filters``: RentCast's range filters, e.g.
        {"price": "300000:650000", "bedrooms": "3:*", "propertyType": "Single Family|Condo"}."""
        data, headers = get_json(
            self._http,
            "RentCast",
            f"{RENTCAST_BASE}/listings/sale",
            params={
                **(filters or {}),
                "city": city,
                "state": state,
                "status": "Active",
                "limit": limit,
                "includeTotalCount": "true",
            },
            headers=self._headers,
        )
        total = headers.get("X-Total-Count")
        return ListingPage(
            [map_listing(r) for r in data or []], int(total) if total and total.isdigit() else None
        )

    def value_estimate(self, address: str) -> ValueEstimate:
        data, _ = get_json(
            self._http,
            "RentCast",
            f"{RENTCAST_BASE}/avm/value",
            params={"address": address},
            headers=self._headers,
        )
        price = _dec(data.get("price"))
        if price is None:
            raise ApiError("RentCast", 200, "no value estimate for this address")
        return ValueEstimate(
            price, _dec(data.get("priceRangeLow")), _dec(data.get("priceRangeHigh"))
        )


@dataclass(frozen=True, slots=True)
class HomeValueRow:
    region_type: str
    region_name: str
    state: str
    county: str
    month: str
    value: Decimal


def parse_zhvi(
    lines: Iterable[str],
    states: set[str],
    since: str,
    region_type: str = "city",
) -> Iterator[HomeValueRow]:
    """Stream rows of a ZHVI CSV, keeping only ``states`` and months from ``since`` on.

    Wide format: RegionName, State, CountyName, ... then one column per month (YYYY-MM-DD).
    """
    reader = csv.reader(lines)
    header = next(reader)
    try:
        name_i, state_i = header.index("RegionName"), header.index("State")
    except ValueError as exc:
        raise ApiError("Zillow Research", 200, "unexpected CSV layout") from exc
    county_i = header.index("CountyName") if "CountyName" in header else None
    months = [(i, h) for i, h in enumerate(header) if len(h) == 10 and h[4] == "-" and h >= since]
    for row in reader:
        if len(row) <= state_i or row[state_i] not in states:
            continue
        for i, month in months:
            if i < len(row) and row[i]:
                yield HomeValueRow(
                    region_type,
                    row[name_i],
                    row[state_i],
                    row[county_i] if county_i is not None else "",
                    month,
                    Decimal(row[i]).quantize(Decimal(1)),
                )


def download_zhvi(
    url: str,
    states: set[str],
    since: str,
    transport: httpx.BaseTransport | None = None,
) -> list[HomeValueRow]:
    with make_client(transport) as http:
        try:
            with http.stream("GET", url) as response:
                if response.status_code >= 400:
                    raise ApiError(
                        "Zillow Research",
                        response.status_code,
                        "download failed. The file may have moved; check the URL "
                        "in Connections or import a CSV you downloaded.",
                    )
                return list(parse_zhvi(response.iter_lines(), states, since))
        except httpx.HTTPError as exc:
            raise ApiError("Zillow Research", 0, f"download failed ({type(exc).__name__})") from exc


def read_zhvi_file(data: bytes, states: set[str], since: str) -> list[HomeValueRow]:
    text = io.StringIO(data.decode("utf-8-sig"))
    return list(parse_zhvi(text, states, since))
