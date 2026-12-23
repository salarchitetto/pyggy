"""What you're looking for in a home, and how it is used.

RentCast's listing search takes ranges for price, bedrooms, bathrooms, size, lot, year built and
days on market, and a list of home types. One search returns up to 500 homes and costs one
request however many come back, so the broad filters go with the search (home type, price,
bedrooms: so a busy town's matches fit in the 500), and every filter is applied again on screen
to the saved homes, which costs nothing and can be changed freely.

RentCast's listings have no pool, air conditioning, garage or yard; lot size is the closest to a
yard. The highest price, left empty, follows what you can afford in each town, after its typical
% over asking, with 10% headroom so near misses still show (marked over your limit).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

# RentCast's home types, in the order shown.
HOME_TYPES = ("Single Family", "Townhouse", "Condo", "Multi-Family", "Manufactured", "Land")
SQFT_PER_ACRE = 43560
HEADROOM = Decimal("1.10")


class ListingLike(Protocol):
    price: Decimal | None
    bedrooms: Decimal | None
    bathrooms: Decimal | None
    square_feet: int | None
    lot_size: int | None  # square feet
    year_built: int | None
    property_type: str
    days_on_market: int | None


@dataclass(frozen=True)
class HomeSearch:
    types: tuple[str, ...] = ()  # empty: every type
    price_min: Decimal | None = None
    price_max: Decimal | None = None  # None: what you can afford in the town
    beds_min: Decimal | None = None
    baths_min: Decimal | None = None
    sqft_min: int | None = None
    lot_min_acres: Decimal | None = None
    year_min: int | None = None
    listed_within_days: int | None = None

    @classmethod
    def from_setting(cls, raw: Mapping[str, Any] | None) -> HomeSearch:
        r = raw or {}

        def dec(key: str) -> Decimal | None:
            v = r.get(key)
            return Decimal(str(v)) if v not in (None, "") else None

        def num(key: str) -> int | None:
            v = r.get(key)
            return int(v) if v not in (None, "") else None

        return cls(
            tuple(t for t in r.get("types", ()) if t in HOME_TYPES),
            dec("price_min"),
            dec("price_max"),
            dec("beds_min"),
            dec("baths_min"),
            num("sqft_min"),
            dec("lot_min_acres"),
            num("year_min"),
            num("listed_within_days"),
        )

    def to_setting(self) -> dict[str, Any]:
        def s(v: Any) -> Any:
            return str(v) if isinstance(v, Decimal) else v

        return {
            "types": list(self.types),
            "price_min": s(self.price_min),
            "price_max": s(self.price_max),
            "beds_min": s(self.beds_min),
            "baths_min": s(self.baths_min),
            "sqft_min": self.sqft_min,
            "lot_min_acres": s(self.lot_min_acres),
            "year_min": self.year_min,
            "listed_within_days": self.listed_within_days,
        }

    def top_price(self, affordable: Decimal | None, over_asking: Decimal) -> Decimal | None:
        """The highest asking price to search: yours, or what you can afford here (an offer
        price) taken back to an asking price, plus headroom."""
        if self.price_max is not None:
            return self.price_max
        if not affordable:
            return None
        return (affordable / (1 + over_asking) * HEADROOM / 1000).quantize(Decimal(1)) * 1000

    def search_params(
        self, affordable: Decimal | None = None, over_asking: Decimal = Decimal(0)
    ) -> dict[str, str]:
        """The filters sent with a RentCast search, in its "min:max" form."""
        params: dict[str, str] = {}
        if self.types:
            params["propertyType"] = "|".join(self.types)
        top = self.top_price(affordable, over_asking)
        if self.price_min is not None or top is not None:
            params["price"] = f"{_n(self.price_min)}:{_n(top)}"
        if self.beds_min is not None:
            params["bedrooms"] = f"{_n(self.beds_min)}:*"
        return params

    def matches(self, home: ListingLike, top: Decimal | None = None) -> bool:
        """Whether a saved home fits every filter. ``top``: the town's highest price."""
        checks: Sequence[tuple[Any, Any]] = (
            (self.price_min, home.price),
            (self.beds_min, home.bedrooms),
            (self.baths_min, home.bathrooms),
            (self.sqft_min, home.square_feet),
            (
                self.lot_min_acres * SQFT_PER_ACRE if self.lot_min_acres is not None else None,
                home.lot_size,
            ),
            (self.year_min, home.year_built),
        )
        # A home missing a figure isn't hidden for it: listings often leave things out.
        if any(low is not None and value is not None and value < low for low, value in checks):
            return False
        if top is not None and home.price is not None and home.price > top:
            return False
        if self.types and home.property_type and home.property_type not in self.types:
            return False
        days = self.listed_within_days
        return not (
            days is not None and home.days_on_market is not None and home.days_on_market > days
        )

    def signature(self, params: Mapping[str, str]) -> str:
        """A short key for the filters sent, so a search with other filters isn't mistaken
        for this one in the 7-day cache."""
        return ";".join(f"{k}={v}" for k, v in sorted(params.items()))


def _n(v: Decimal | int | None) -> str:
    if v is None:
        return "*"
    return f"{Decimal(v).normalize():f}"
