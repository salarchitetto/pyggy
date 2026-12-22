"""Integrity of the bundled reference data."""

import json
from decimal import Decimal
from importlib import resources

from finance_core.reference import age_band, percentile_rank, property_tax_rate
from pyggy import reference


def test_every_dataset_has_source_version_and_date():
    sets = reference.datasets()
    assert len(sets) >= 5
    for d in sets:
        assert d["version"] and d["retrieved"] and d["sources"], d["file"]
        assert all(s["url"].startswith("https://") for s in d["sources"]), d["file"]


def test_nj_towns_complete_and_sane():
    towns = reference.nj_towns()
    assert len(towns) == 564
    # Winfield Township (mutual housing, ~23%) is a genuine outlier in the official data.
    outliers = [t.name for t in towns if not Decimal("0.2") < t.effective_rate_pct < Decimal("8")]
    assert outliers == ["Winfield"]
    hit = property_tax_rate("Montclair", "nj", "Essex", towns, ())
    assert hit and hit.level == "town" and hit.rate_pct == Decimal("2.160")
    assert "Montclair Township, Essex County" in hit.label


def test_ambiguous_town_needs_county():
    towns = reference.nj_towns()
    names = [t.name for t in towns]
    dup = next(n for n in names if names.count(n) > 1)  # e.g. "Washington"
    assert property_tax_rate(dup, "NJ", None, towns, ()) is None
    county = next(t.county for t in towns if t.name == dup)
    kind = next(t.kind for t in towns if t.name == dup and t.county == county)
    assert property_tax_rate(f"{dup} {kind}", "NJ", county, towns, ()) is not None
    egg = property_tax_rate("Egg Harbor Township", "NJ", "Atlantic", towns, ())
    assert egg and egg.rate_pct == Decimal("2.284")


def test_scf_peers():
    peers = reference.scf_peers()
    assert peers and peers.survey_year == 2025
    group = peers.groups[age_band(32)]
    assert group.label == "<35" and group.median == Decimal(33000)
    pct, text = percentile_rank(group.percentiles[50], group)
    assert pct == 50 and "50th" in text
    assert "above" in percentile_rank(Decimal(10**9), group)[1]
    assert "below" in percentile_rank(Decimal(-(10**6)), group)[1]


def test_json_files_parse():
    base = resources.files("pyggy.reference_data")
    for folder in ("tax", "property_tax", "peers"):
        for f in (base / folder).iterdir():
            if f.name.endswith(".json"):
                json.loads(f.read_text())
