"""Property-tax and peer-comparison reference data, parsed from plain dicts. No I/O."""

from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

# -- property tax ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TownRate:
    name: str
    county: str
    state: str
    kind: str
    effective_rate_pct: Decimal  # tax per $100 of market value
    source: str
    year: int


@dataclass(frozen=True, slots=True)
class CountyRate:
    county: str
    state: str
    effective_rate_pct: Decimal
    source: str
    year: int


def parse_nj_towns(data: Mapping[str, Any]) -> list[TownRate]:
    source = data["sources"][0]["name"]
    year = int(data["tax_year"])
    return [
        TownRate(
            t["name"], t["county"], "NJ", t["kind"], Decimal(t["effective_rate_pct"]), source, year
        )
        for t in data["towns"]
    ]


STATE_ABBR = {
    "Alabama": "AL",
    "Alaska": "AK",
    "Arizona": "AZ",
    "Arkansas": "AR",
    "California": "CA",
    "Colorado": "CO",
    "Connecticut": "CT",
    "Delaware": "DE",
    "District of Columbia": "DC",
    "Florida": "FL",
    "Georgia": "GA",
    "Hawaii": "HI",
    "Idaho": "ID",
    "Illinois": "IL",
    "Indiana": "IN",
    "Iowa": "IA",
    "Kansas": "KS",
    "Kentucky": "KY",
    "Louisiana": "LA",
    "Maine": "ME",
    "Maryland": "MD",
    "Massachusetts": "MA",
    "Michigan": "MI",
    "Minnesota": "MN",
    "Mississippi": "MS",
    "Missouri": "MO",
    "Montana": "MT",
    "Nebraska": "NE",
    "Nevada": "NV",
    "New Hampshire": "NH",
    "New Jersey": "NJ",
    "New Mexico": "NM",
    "New York": "NY",
    "North Carolina": "NC",
    "North Dakota": "ND",
    "Ohio": "OH",
    "Oklahoma": "OK",
    "Oregon": "OR",
    "Pennsylvania": "PA",
    "Rhode Island": "RI",
    "South Carolina": "SC",
    "South Dakota": "SD",
    "Tennessee": "TN",
    "Texas": "TX",
    "Utah": "UT",
    "Vermont": "VT",
    "Virginia": "VA",
    "Washington": "WA",
    "West Virginia": "WV",
    "Wisconsin": "WI",
    "Wyoming": "WY",
    "Puerto Rico": "PR",
}


def parse_counties(data: Mapping[str, Any]) -> list[CountyRate]:
    source = data["sources"][0]["name"]
    year = int(data["acs_year"])
    return [
        CountyRate(
            c["county"],
            STATE_ABBR.get(c["state"], c["state"]),
            Decimal(c["effective_rate_pct"]),
            source,
            year,
        )
        for c in data["counties"]
    ]


def _norm(text: str) -> str:
    words = text.lower().replace(".", "").split()
    drop = {"township", "twp", "borough", "boro", "city", "town", "village", "county"}
    return " ".join(w for w in words if w not in drop)


_KIND_WORDS = {
    "township": "Township",
    "twp": "Township",
    "borough": "Borough",
    "boro": "Borough",
    "city": "City",
    "town": "Town",
    "village": "Village",
}


def _kind_word(text: str) -> str | None:
    words = text.lower().replace(".", "").split()
    return _KIND_WORDS.get(words[-1]) if words else None


@dataclass(frozen=True, slots=True)
class RateLookup:
    rate_pct: Decimal
    label: str  # e.g. "Montclair Township, Essex County (NJ 2025 effective rate)"
    source: str
    level: str  # "town" or "county"


def property_tax_rate(
    town: str,
    state: str,
    county: str | None,
    towns: Sequence[TownRate],
    counties: Sequence[CountyRate],
) -> RateLookup | None:
    """Town-level rate where available (NJ), else the county's ACS effective rate."""
    state = state.upper()
    wanted = _norm(town)
    matches = [t for t in towns if t.state == state and _norm(t.name) == wanted]
    if county:
        in_county = [t for t in matches if _norm(t.county) == _norm(county)]
        matches = in_county or matches
    if len(matches) > 1:  # e.g. Egg Harbor City vs Egg Harbor Township: use the type word
        kind = _kind_word(town)
        if kind:
            matches = [t for t in matches if t.kind == kind]
    if len(matches) == 1:
        t = matches[0]
        kind = f" {t.kind}" if t.kind else ""
        return RateLookup(
            t.effective_rate_pct,
            f"{t.name}{kind}, {t.county} County ({t.state} {t.year} effective rate)",
            t.source,
            "town",
        )
    if county:
        for c in counties:
            if c.state == state and _norm(c.county) == _norm(county):
                return RateLookup(
                    c.effective_rate_pct,
                    f"{c.county} ({c.state}) county median, ACS {c.year}",
                    c.source,
                    "county",
                )
    return None


# -- peers (SCF net worth by age) ---------------------------------------------------

AGE_BANDS = (
    (0, 34, "<35"),
    (35, 44, "35-44"),
    (45, 54, "45-54"),
    (55, 64, "55-64"),
    (65, 74, "65-74"),
    (75, 200, "75+"),
)
PERCENTILE_KEYS = (10, 25, 50, 75, 90, 95)


@dataclass(frozen=True, slots=True)
class PeerGroup:
    label: str
    median: Decimal
    mean: Decimal
    percentiles: Mapping[int, Decimal]  # computed from public data


@dataclass(frozen=True, slots=True)
class ScfPeers:
    survey_year: int
    dollars: str
    groups: Mapping[str, PeerGroup]
    sources: tuple[str, ...]
    method: str


def parse_scf(data: Mapping[str, Any]) -> ScfPeers:
    groups = {}
    for label in data["age_groups"]:
        pub, comp = data["published"][label], data["computed_percentiles"][label]
        groups[label] = PeerGroup(
            label,
            Decimal(pub["median"]),
            Decimal(pub["mean"]),
            {p: Decimal(comp[f"p{p}"]) for p in PERCENTILE_KEYS},
        )
    return ScfPeers(
        int(data["survey_year"]),
        str(data["dollars"]),
        groups,
        tuple(s["name"] for s in data["sources"]),
        str(data["method"]),
    )


def age_band(age: int) -> str:
    return next(label for lo, hi, label in AGE_BANDS if lo <= age <= hi)


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def percentile_rank(net_worth: Decimal, group: PeerGroup) -> tuple[int, str]:
    """Approximate percentile within the age group, by straight-line interpolation.

    Returns (percentile, text) such as (68, "about the 68th percentile"). Below the 10th
    or above the 95th it says so rather than extrapolating.
    """
    points = sorted(group.percentiles.items())
    if net_worth < points[0][1]:
        return points[0][0], f"below the {ordinal(points[0][0])} percentile"
    if net_worth >= points[-1][1]:
        return points[-1][0], f"above the {ordinal(points[-1][0])} percentile"
    for (p_lo, v_lo), (p_hi, v_hi) in itertools.pairwise(points):
        if v_lo <= net_worth < v_hi:
            share = (net_worth - v_lo) / (v_hi - v_lo) if v_hi != v_lo else Decimal(0)
            pct = int(p_lo + share * (p_hi - p_lo))
            return pct, f"about the {ordinal(pct)} percentile"
    return 50, "about the median"  # pragma: no cover
