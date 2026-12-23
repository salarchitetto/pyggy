"""Build and verify pyggy's reference data (run yearly; see docs/reference-data.md).

    uv run python scripts/update_reference_data.py verify-irs     # IRS figures vs. source PDFs
    uv run python scripts/update_reference_data.py nj --year 2025  # NJ town effective rates
    uv run python scripts/update_reference_data.py census --year 2024 --key KEY  # county rates
    uv run python scripts/update_reference_data.py scf --year 2025  # SCF net worth by age
    uv run python scripts/update_reference_data.py places --year 2024  # town names, for typing

Downloads go to a temporary folder and are treated as untrusted data: they are parsed,
never executed. Only derived JSON is written to src/pyggy/reference_data/.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "pyggy" / "reference_data"
TODAY = datetime.now(UTC).date().isoformat()
UA = {"User-Agent": "pyggy-reference-data-updater"}


def fetch(url: str, dest: Path) -> Path:
    with httpx.Client(timeout=120, follow_redirects=True, headers=UA) as client:
        response = client.get(url)
        response.raise_for_status()
        dest.write_bytes(response.content)
    return dest


def pdf_text(path: Path) -> str:
    """Text of a PDF, preserving layout: pdftotext if installed, else pypdf."""
    if shutil.which("pdftotext"):
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"], capture_output=True, check=True
        )
        return out.stdout.decode("utf-8", "replace")
    from pypdf import PdfReader

    return "\n".join(
        page.extract_text(extraction_mode="layout") or "" for page in PdfReader(path).pages
    )


def write_json(relative: str, body: dict[str, Any]) -> Path:
    path = DATA / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}")
    return path


# -- IRS: verify every figure against the official documents ---------------------------


def _money_strings(value: str) -> list[str]:
    n = int(Decimal(value))
    return [f"${n:,}", f"$ {n:,}", f"{n:,}"]


def irs_figures(body: dict[str, Any]) -> list[tuple[str, str]]:
    """(label, value) for every figure that must appear in the source documents."""
    figures: list[tuple[str, str]] = []
    for status, amount in body["standard_deduction"].items():
        figures.append((f"standard deduction {status}", amount))
    for status, rows in body["ordinary_brackets"].items():
        if status == "format":
            continue
        for rate, over in rows:
            if over != "0":
                figures.append((f"bracket {status} {rate}", over))
    for status, pair in body["ltcg_breakpoints"].items():
        if status != "format":
            figures += [(f"ltcg {status} 0%", pair[0]), (f"ltcg {status} 15%", pair[1])]
    for name, amount in body["retirement_401k"].items():
        figures.append((f"401k {name}", amount))
    figures += [("ira limit", body["ira"]["limit"]), ("ira catch-up", body["ira"]["catch_up_50"])]
    for group in ("roth_phaseout", "deduction_phaseout_covered"):
        for status, pair in body["ira"][group].items():
            figures += [(f"{group} {status}", v) for v in pair if v != "0"]
    figures += [("hsa self-only", body["hsa"]["self_only"]), ("hsa family", body["hsa"]["family"])]
    return figures


def verify_irs(_args: argparse.Namespace) -> int:
    failures = 0
    with tempfile.TemporaryDirectory(prefix="pyggy-irs-") as tmp:
        for path in sorted((DATA / "tax").glob("irs_*.json")):
            body = json.loads(path.read_text())
            text = ""
            for i, source in enumerate(body["sources"]):
                pdf = fetch(source["url"], Path(tmp) / f"{path.stem}-{i}.pdf")
                text += pdf_text(pdf)
            flat = re.sub(r"\s+", " ", text)
            missing = [
                (label, value)
                for label, value in irs_figures(body)
                if not any(s in flat for s in _money_strings(value))
            ]
            for label, value in missing:
                print(f"  {path.name}: {label} = {value} NOT FOUND in sources")
            failures += len(missing)
            print(f"{path.name}: {len(irs_figures(body)) - len(missing)} figures verified")
    return 1 if failures else 0


# -- New Jersey: town-level general and effective tax rates ----------------------------

NJ_URL = "https://www.nj.gov/treasury/taxation/pdf/lpt/gtr/{year}taxrates.pdf"
_COUNTY = re.compile(r"^\s*([A-Za-z .]+?) County\s*$")
_ROW = re.compile(r"^\s*(.+?)\s{2,}(\d+\.\d{3})\s+(\d+\.\d{3})\s*$")
_KINDS = {
    "TWP": "Township",
    "BORO": "Borough",
    "CITY": "City",
    "TOWN": "Town",
    "VILLAGE": "Village",
}


def parse_nj(text: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    county = ""
    for line in text.splitlines():
        if m := _COUNTY.match(line):
            county = m.group(1).strip()
            continue
        if county and (m := _ROW.match(line)) and "DISTRICT" not in line:
            district = re.sub(r"\s+", " ", m.group(1)).strip()
            words = district.split()
            kind = _KINDS.get(words[-1], "") if words else ""
            name = " ".join(words[:-1]) if kind else district
            rows.append(
                {
                    "county": county,
                    "district": district,
                    "name": name.title(),
                    "kind": kind,
                    "general_rate_pct": m.group(2),  # per $100 of assessed value
                    "effective_rate_pct": m.group(3),  # per $100 of true (market) value
                }
            )
    return rows


def nj(args: argparse.Namespace) -> int:
    url = NJ_URL.format(year=args.year)
    with tempfile.TemporaryDirectory(prefix="pyggy-nj-") as tmp:
        rows = parse_nj(pdf_text(fetch(url, Path(tmp) / "rates.pdf")))
    if len(rows) < 550:  # NJ has 564 municipalities
        print(f"only parsed {len(rows)} towns; check the PDF layout", file=sys.stderr)
        return 1
    write_json(
        f"property_tax/nj_{args.year}.json",
        {
            "dataset": "nj_effective_tax_rates",
            "schema": 1,
            "tax_year": args.year,
            "version": f"{args.year}.1",
            "retrieved": TODAY,
            "sources": [
                {
                    "name": f"NJ Division of Taxation, {args.year} General Tax Rates by "
                    "County and Municipality",
                    "url": url,
                }
            ],
            "notes": [
                "effective_rate_pct is tax per $100 of market value: use it to estimate "
                "a home's yearly tax (price x rate / 100). general_rate_pct applies to "
                "assessed value and must not be used with a purchase price.",
                "Winfield Township (Union) is a cooperatively owned mutual-housing "
                "community; its very high rate is genuine, not a parsing error.",
            ],
            "towns": rows,
        },
    )
    return 0


# -- Census ACS: county effective property tax rates -----------------------------------

ACS_URL = "https://api.census.gov/data/{year}/acs/acs5"


def census(args: argparse.Namespace) -> int:
    """Needs a free Census API key: https://api.census.gov/data/key_signup.html

    Pass it with --key or the CENSUS_API_KEY environment variable (never commit it).
    """
    import os

    key = args.key or os.environ.get("CENSUS_API_KEY")
    if not key:
        print(
            "A free Census API key is required: https://api.census.gov/data/key_signup.html"
            "\nRun with CENSUS_API_KEY=... or --key ...",
            file=sys.stderr,
        )
        return 2
    params = {"get": "NAME,B25103_001E,B25077_001E", "for": "county:*", "key": key}
    with httpx.Client(timeout=120, headers=UA) as client:
        response = client.get(ACS_URL.format(year=args.year), params=params)
        response.raise_for_status()
        table = response.json()
    header, *data = table
    i_name, i_tax, i_val = (
        header.index("NAME"),
        header.index("B25103_001E"),
        header.index("B25077_001E"),
    )
    i_state, i_county = header.index("state"), header.index("county")
    counties = []
    for row in data:
        try:
            tax, value = Decimal(row[i_tax]), Decimal(row[i_val])
        except (ArithmeticError, ValueError):
            continue
        if tax <= 0 or value <= 0:
            continue
        name, _, state_name = row[i_name].rpartition(", ")
        rate = (tax / value * 100).quantize(Decimal("0.001"), ROUND_HALF_UP)
        counties.append(
            {
                "fips": row[i_state] + row[i_county],
                "county": name,
                "state": state_name,
                "median_tax": str(tax),
                "median_value": str(value),
                "effective_rate_pct": str(rate),
            }
        )
    write_json(
        f"property_tax/counties_acs_{args.year}.json",
        {
            "dataset": "county_effective_tax_rates",
            "schema": 1,
            "acs_year": args.year,
            "version": f"{args.year}.1",
            "retrieved": TODAY,
            "sources": [
                {
                    "name": f"U.S. Census Bureau, American Community Survey 5-year "
                    f"estimates ending {args.year}: B25103 (median real estate taxes paid) "
                    "and B25077 (median value, owner-occupied)",
                    "url": f"{ACS_URL.format(year=args.year)}?get=NAME,B25103_001E,"
                    "B25077_001E&for=county:*",
                }
            ],
            "notes": [
                "Effective rate = median taxes paid / median home value. An estimate for "
                "the county as a whole; individual towns differ."
            ],
            "counties": sorted(counties, key=lambda c: c["fips"]),
        },
    )
    return 0


# -- Federal Reserve SCF: net worth percentiles by age ---------------------------------

SCF_URL = "https://www.federalreserve.gov/econres/files/scfp{year}excel.zip"
AGE_GROUPS = {1: "<35", 2: "35-44", 3: "45-54", 4: "55-64", 5: "65-74", 6: "75+"}
PERCENTILES = (10, 25, 50, 75, 90, 95)


def weighted_percentile(pairs: list[tuple[Decimal, Decimal]], p: int) -> Decimal:
    """``pairs`` = (value, weight), sorted by value. Lowest value reaching p% of weight."""
    total = sum((w for _, w in pairs), Decimal(0))
    target = total * Decimal(p) / 100
    running = Decimal(0)
    for value, weight in pairs:
        running += weight
        if running >= target:
            return value
    return pairs[-1][0]


def scf_table(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    groups: dict[int, list[tuple[Decimal, Decimal]]] = {k: [] for k in AGE_GROUPS}
    for row in rows:
        groups[int(row["AGECL"])].append((Decimal(row["NETWORTH"]), Decimal(row["WGT"])))
    result = {}
    for code, label in AGE_GROUPS.items():
        pairs = sorted(groups[code])
        total = sum((w for _, w in pairs), Decimal(0))
        mean = sum((v * w for v, w in pairs), Decimal(0)) / total
        entry = {
            f"p{p}": format(
                weighted_percentile(pairs, p).quantize(Decimal("1E2"), ROUND_HALF_UP), "f"
            )
            for p in PERCENTILES
        }
        entry["mean"] = format(mean.quantize(Decimal("1E2"), ROUND_HALF_UP), "f")
        result[label] = entry
    return result


BULLETIN_URL = "https://www.federalreserve.gov/publications/files/scf{yy:02d}.pdf"
BULLETIN_LABELS = {
    "Less than 35": "<35",
    "35–44": "35-44",
    "45–54": "45-54",
    "55–64": "55-64",
    "65–74": "65-74",
    "75 or more": "75+",
}
_THOUSANDS = r"(−?[\d,]+\.\d)"


def parse_bulletin_table2(text: str) -> dict[str, dict[str, str]]:
    """Published median and mean net worth by age (the latest survey's columns)."""
    start = text.index("Table 2. Family median and mean net worth")
    section = text[start : text.index("Education of reference person", start)]
    result = {}
    for label, key in BULLETIN_LABELS.items():
        line = next(ln for ln in section.splitlines() if ln.strip().startswith(label))
        numbers = re.findall(_THOUSANDS, line)  # med prev, med now, mean prev, mean now
        if len(numbers) < 4:
            raise ValueError(f"unexpected bulletin row: {line!r}")

        def dollars(text: str) -> str:
            return str(
                (Decimal(text.replace(",", "").replace("−", "-")) * 1000).quantize(Decimal(1))
            )

        result[key] = {"median": dollars(numbers[1]), "mean": dollars(numbers[3])}
    return result


def scf(args: argparse.Namespace) -> int:
    url = SCF_URL.format(year=args.year)
    bulletin = BULLETIN_URL.format(yy=(args.year + 1) % 100)
    with tempfile.TemporaryDirectory(prefix="pyggy-scf-") as tmp:
        archive = zipfile.ZipFile(fetch(url, Path(tmp) / "scf.zip"))
        name = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
        text = io.TextIOWrapper(archive.open(name), encoding="utf-8")
        rows = [{k.upper(): v for k, v in r.items()} for r in csv.DictReader(text)]
        published = parse_bulletin_table2(pdf_text(fetch(bulletin, Path(tmp) / "b.pdf")))
    computed = scf_table(rows)
    worst = max(
        abs(Decimal(computed[k]["p50"]) / Decimal(v["median"]) - 1) for k, v in published.items()
    )
    print(f"computed medians vs published: largest difference {worst:.2%}")
    if worst > Decimal("0.03"):
        print(
            "computed medians differ from the Fed's published medians by >3%; "
            "check the extract format",
            file=sys.stderr,
        )
        return 1
    write_json(
        f"peers/scf_{args.year}_networth_by_age.json",
        {
            "dataset": "scf_networth_by_age",
            "schema": 2,
            "survey_year": args.year,
            "version": f"{args.year}.1",
            "retrieved": TODAY,
            "dollars": f"{args.year} dollars",
            "sources": [
                {
                    "name": f"Federal Reserve Bulletin, Changes in U.S. Family Finances "
                    f"(SCF {args.year}), Table 2",
                    "url": bulletin,
                },
                {
                    "name": f"Federal Reserve Board, {args.year} SCF summary extract public data",
                    "url": url,
                },
            ],
            "published": published,
            "computed_percentiles": computed,
            "method": "published: median and mean net worth by age of reference person, as "
            "printed by the Fed. computed_percentiles: weighted percentiles of NETWORTH "
            "by AGECL over all five implicates using WGT, from the public extract "
            "(rounded to $100). Public data are slightly altered for privacy, so "
            f"computed medians differ from published ones by up to {worst:.1%}.",
            "age_groups": list(AGE_GROUPS.values()),
        },
    )
    return 0


# -- Census Gazetteer: every town's name, for the town box's suggestions ---------------

GAZ_URL = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/{year}_Gazetteer/{year}_Gaz_{kind}_national.zip"
# Endings the Census adds to a name ("Montclair township", "Abbeville city").
_PLACE_ENDINGS = re.compile(
    r"\s+(city and borough|consolidated government|unified government|metro government|"
    r"metropolitan government|urban county|charter township|township|borough|village|town|"
    r"city|CDP|municipality|plantation|comunidad|zona urbana|corporation)(\s*\(balance\))?$",
    re.IGNORECASE,
)


def gazetteer_names(text: str, kind: str) -> set[tuple[str, str]]:
    """(name, state) pairs from a Gazetteer file. Places: every one. County subdivisions:
    only working governments (townships in NJ, PA, NY, New England and the Midwest), which
    are towns people search for but aren't Census places."""
    rows = csv.DictReader(io.StringIO(text), delimiter="\t")
    out: set[tuple[str, str]] = set()
    for row in rows:
        r = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if kind == "cousubs" and r.get("FUNCSTAT") != "A":
            continue
        name = _PLACE_ENDINGS.sub("", r["NAME"]).strip()
        if name and not name.lower().startswith(("unorganized", "district ")):
            out.add((name, r["USPS"]))
    return out


def places(args: argparse.Namespace) -> int:
    names: set[tuple[str, str]] = set()
    with tempfile.TemporaryDirectory(prefix="pyggy-gaz-") as tmp:
        for kind in ("place", "cousubs"):
            url = GAZ_URL.format(year=args.year, kind=kind)
            with zipfile.ZipFile(fetch(url, Path(tmp) / f"{kind}.zip")) as z:
                text = z.read(z.namelist()[0]).decode("latin-1")
            names |= gazetteer_names(text, kind)
    if len(names) < 40000:
        print(f"only {len(names)} towns; check the Gazetteer layout", file=sys.stderr)
        return 1
    by_state: dict[str, list[str]] = {}
    for name, state in sorted(names):
        by_state.setdefault(state, []).append(name)
    body = {
        "dataset": "us_places",
        "schema": 1,
        "version": f"{args.year}.1",
        "retrieved": TODAY,
        "sources": [
            {
                "name": f"U.S. Census Bureau, {args.year} Gazetteer Files: places and "
                "county subdivisions (public domain)",
                "url": GAZ_URL.format(year=args.year, kind="place"),
            }
        ],
        "notes": [
            "Names only, for suggestions while typing a town. Census endings such as "
            "'township' or 'city' are dropped; a name may appear once per state.",
        ],
        "states": by_state,
    }
    # Gzipped: ~41,000 names would be the repo's biggest file as plain JSON.
    path = DATA / "places" / f"us_places_{args.year}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path.write_bytes(gzip.compress(raw, mtime=0))
    print(f"wrote {path.relative_to(ROOT)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify-irs").set_defaults(fn=verify_irs)
    for name, fn, default in (
        ("nj", nj, 2025),
        ("census", census, 2024),
        ("scf", scf, 2025),
        ("places", places, 2024),
    ):
        p = sub.add_parser(name)
        p.add_argument("--year", type=int, default=default)
        if name == "census":
            p.add_argument("--key", help="Census API key (or CENSUS_API_KEY)")
        p.set_defaults(fn=fn)
    args = parser.parse_args()
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
