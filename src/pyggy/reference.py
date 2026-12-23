"""Load the bundled reference data (JSON inside the package; works in the frozen app)."""

from __future__ import annotations

import gzip
import json
from datetime import date
from functools import cache
from importlib import resources
from typing import Any

from finance_core.reference import (
    CountyRate,
    ScfPeers,
    TownRate,
    parse_counties,
    parse_nj_towns,
    parse_scf,
)
from finance_core.tax import TaxYear, parse_tax_year

PACKAGE = "pyggy.reference_data"


def _files(folder: str, prefix: str) -> list[Any]:
    base = resources.files(PACKAGE) / folder
    if not base.is_dir():
        return []
    return sorted(
        (f for f in base.iterdir() if f.name.startswith(prefix) and f.name.endswith(".json")),
        key=lambda f: f.name,
    )


def _load(entry: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(entry.read_text(encoding="utf-8"))
    return data


@cache
def tax_years() -> dict[int, TaxYear]:
    return {ty.year: ty for ty in (parse_tax_year(_load(f)) for f in _files("tax", "irs_"))}


def no_wage_tax_states(today: date) -> dict[str, str]:
    """States with no state income tax on wages on ``today``: state -> source URL."""
    path = resources.files("pyggy.reference_data") / "tax" / "state_wage_tax.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    until = data.get("until", {})
    return {
        st: row["source"]
        for st, row in data["states"].items()
        if st not in until or today <= date.fromisoformat(until[st])
    }


@cache
def us_places() -> tuple[tuple[str, str], ...]:
    """Every US town's (name, state), from the Census Gazetteer: suggestions while typing."""
    base = resources.files(PACKAGE) / "places"
    if not base.is_dir():
        return ()
    files = sorted((f for f in base.iterdir() if f.name.endswith(".json.gz")), key=lambda f: f.name)
    if not files:
        return ()
    states: dict[str, list[str]] = json.loads(gzip.decompress(files[-1].read_bytes()))["states"]
    return tuple(sorted((n, st) for st, names in states.items() for n in names))


@cache
def nj_towns() -> tuple[TownRate, ...]:
    files = _files("property_tax", "nj_")
    return tuple(parse_nj_towns(_load(files[-1]))) if files else ()


@cache
def county_rates() -> tuple[CountyRate, ...]:
    files = _files("property_tax", "counties_acs_")
    return tuple(parse_counties(_load(files[-1]))) if files else ()


@cache
def scf_peers() -> ScfPeers | None:
    files = _files("peers", "scf_")
    return parse_scf(_load(files[-1])) if files else None


def datasets() -> list[dict[str, Any]]:
    """Every bundled dataset's header (name, version, sources, retrieved): for an About page."""
    result = []
    for folder in ("tax", "property_tax", "peers"):
        for f in _files(folder, ""):
            data = _load(f)
            result.append(
                {k: data.get(k) for k in ("dataset", "version", "retrieved", "sources")}
                | {"file": f"{folder}/{f.name}"}
            )
    return result
