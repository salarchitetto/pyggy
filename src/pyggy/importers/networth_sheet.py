"""Import a historical net-worth spreadsheet (date, actual, projected) from CSV or .xlsx.

The header row is found automatically: it can sit below title rows, and column names are
matched loosely ("Net worth", "Actual", "Plan", "Target", ...). Dates given as a month only
("Jan 2024", "2024-01", "1/2024") mean the **end** of that month. A year alone means Dec 31.
"""

from __future__ import annotations

import calendar
import csv
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pyggy.storage.repos.planning import NetWorthPoint

DATE_NAMES = ("date", "month", "as of", "as-of", "period", "when")
ACTUAL_NAMES = ("actual", "net worth", "networth", "nw", "value", "balance", "total")
PROJECTED_NAMES = ("projected", "projection", "plan", "planned", "target", "goal", "expected")
HEADER_SCAN_ROWS = 15


@dataclass(frozen=True, slots=True)
class RowError:
    row: int  # 1-based row number as shown in a spreadsheet app
    message: str


@dataclass(frozen=True, slots=True)
class SheetParse:
    points: tuple[NetWorthPoint, ...]
    columns: dict[str, str]  # role -> header text found
    errors: tuple[RowError, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.points)


class SheetFormatError(ValueError):
    pass


def _norm(text: object) -> str:
    return re.sub(r"[^a-z0-9 -]", "", str(text or "").strip().lower())


def _role(header: str) -> str | None:
    h = _norm(header)
    if not h:
        return None
    # projected first: "projected net worth" must not be taken as "actual"
    for role, names in (
        ("projected", PROJECTED_NAMES),
        ("date", DATE_NAMES),
        ("actual", ACTUAL_NAMES),
    ):
        if any(
            h == n or h.startswith(n + " ") or h.endswith(" " + n) or f" {n} " in f" {h} "
            for n in names
        ):
            return role
    return None


def _find_header(rows: Sequence[Sequence[object]]) -> tuple[int, dict[str, int], dict[str, str]]:
    for index, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        mapping: dict[str, int] = {}
        names: dict[str, str] = {}
        for col, cell in enumerate(row):
            role = _role(str(cell)) if cell is not None else None
            if role and role not in mapping:
                mapping[role] = col
                names[role] = str(cell).strip()
        if "date" in mapping and ({"actual", "projected"} & mapping.keys()):
            return index, mapping, names
    raise SheetFormatError(
        "Couldn't find a header row with a date column and an actual or projected column. "
        "Expected headers like: Date, Actual, Projected."
    )


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


_FULL_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d %b %Y", "%b %d, %Y", "%B %d, %Y")
_MONTH_FORMATS = ("%Y-%m", "%m/%Y", "%b %Y", "%B %Y", "%b-%y", "%b-%Y", "%B-%Y", "%m-%Y")


def parse_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        raise ValueError("missing date")
    for fmt in _FULL_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()  # noqa: DTZ007 - a plain date
        except ValueError:
            pass
    for fmt in _MONTH_FORMATS:
        try:
            d = datetime.strptime(text, fmt)  # noqa: DTZ007 - a plain date
        except ValueError:
            continue
        return _month_end(d.year, d.month)
    if re.fullmatch(r"(19|20)\d\d", text):
        return date(int(text), 12, 31)
    raise ValueError(f"unrecognised date {text!r}")


def parse_money(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("not an amount")
    if isinstance(value, int | Decimal):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(round(value, 2)))  # spreadsheet cells arrive as floats
    text = str(value).strip()
    if text in {"", "-", "—", "n/a", "N/A"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    cleaned = re.sub(r"[,$\s()]", "", text)
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"not an amount: {text!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"not an amount: {text!r}")
    return -amount if negative else amount


def parse_rows(rows: Sequence[Sequence[object]]) -> SheetParse:
    header_index, mapping, names = _find_header(rows)
    points: list[NetWorthPoint] = []
    errors: list[RowError] = []
    warnings: list[str] = []
    seen: dict[date, int] = {}
    skipped = 0

    def cell(row: Sequence[object], role: str) -> object:
        col = mapping.get(role)
        return row[col] if col is not None and col < len(row) else None

    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if not any(c not in (None, "") for c in row):
            continue
        try:
            when = parse_date(cell(row, "date"))
            actual = parse_money(cell(row, "actual"))
            projected = parse_money(cell(row, "projected"))
        except ValueError as exc:
            errors.append(RowError(offset, str(exc)))
            continue
        if actual is None and projected is None:
            skipped += 1
            continue
        if when in seen:
            errors.append(RowError(offset, f"date {when} already appears on row {seen[when]}"))
            continue
        seen[when] = offset
        points.append(NetWorthPoint(when, actual, projected))

    if skipped:
        warnings.append(f"Skipped {skipped} row(s) with no actual or projected value.")
    if "projected" not in mapping:
        warnings.append("No projected column found: plan vs. actual will show actuals only.")
    if "actual" not in mapping:
        warnings.append("No actual column found: only the plan was imported.")
    return SheetParse(
        tuple(sorted(points, key=lambda p: p.date)), names, tuple(errors), tuple(warnings)
    )


def _read_csv(path: Path) -> list[list[object]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, ",;\t")
        except csv.Error:
            dialect = csv.excel
        return [list(r) for r in csv.reader(fh, dialect)]


def _read_xlsx(path: Path, sheet: str | None) -> list[list[object]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def parse_file(path: Path, sheet: str | None = None) -> SheetParse:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv", ".txt"}:
        rows = _read_csv(path)
    elif suffix in {".xlsx", ".xlsm"}:
        rows = _read_xlsx(path, sheet)
    else:
        raise SheetFormatError("Use a .csv or .xlsx file.")
    return parse_rows(rows)


def sheet_names(path: Path) -> list[str]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def to_rows(points: Iterable[NetWorthPoint]) -> list[list[str]]:
    """Back to a simple table, e.g. for export."""
    return [["date", "actual", "projected"]] + [
        [p.date.isoformat(), str(p.actual or ""), str(p.projected or "")] for p in points
    ]


# --- Round 10: match columns, preview, then import (canvas "NetWorthImport") ----------

BAND_ROLES = ("date", "cash", "investments", "property", "debts", "net worth")
_GUESS = {
    "date": ("date", "month", "day", "as of"),
    "cash": ("cash", "checking", "savings", "bank"),
    "investments": ("invest", "brokerage", "401", "ira", "retire", "stocks"),
    "property": ("property", "home", "house", "real estate"),
    "debts": ("debt", "loan", "owe", "liabilit", "mortgage", "credit"),
    "net worth": ("net worth", "networth", "total", "actual"),
}


def read_table(path: Path, sheet: str | None = None) -> tuple[list[str], list[list[object]]]:
    """The header row (found below any title rows) and the rows under it."""
    rows = _read_xlsx(path, sheet) if path.suffix.lower() in (".xlsx", ".xlsm") else _read_csv(path)
    for i, row in enumerate(rows[:20]):
        cells = [str(c or "").strip() for c in row]
        if sum(1 for c in cells if c) >= 2 and any(
            any(w in c.lower() for w in _GUESS["date"]) for c in cells
        ):
            return cells, [list(r) for r in rows[i + 1 :]]
    if not rows:
        raise SheetFormatError("The file is empty.")
    return [str(c or "") for c in rows[0]], [list(r) for r in rows[1:]]


def guess_columns(headers: Sequence[str]) -> dict[str, int | None]:
    """Each role's column, guessed from the header text (the person can change it)."""
    out: dict[str, int | None] = dict.fromkeys(BAND_ROLES)
    for role in ("net worth", "date", "cash", "investments", "property", "debts"):
        for i, h in enumerate(headers):
            low = h.lower()
            if i in out.values():
                continue
            if any(w in low for w in _GUESS[role]):
                out[role] = i
                break
    return out


@dataclass(frozen=True)
class BandRow:
    day: date
    total: Decimal
    cash: Decimal | None
    investments: Decimal | None
    property: Decimal | None
    debts: Decimal | None


def map_rows(
    rows: Sequence[Sequence[object]], columns: dict[str, int | None]
) -> tuple[list[BandRow], int]:
    """Rows with a date and a total (given, or worked out from the bands). Returns the rows
    and how many were left out (no date, or no figures)."""
    out: list[BandRow] = []
    skipped = 0

    def cell(row: Sequence[object], role: str) -> Decimal | None:
        i = columns.get(role)
        if i is None or i >= len(row):
            return None
        try:
            return parse_money(row[i])
        except ValueError:
            return None

    for row in rows:
        if not any(str(c or "").strip() for c in row):
            continue
        di = columns.get("date")
        try:
            day = parse_date(row[di]) if di is not None and di < len(row) else None
        except ValueError:
            day = None
        if day is None:
            skipped += 1
            continue
        cash, inv, prop, debts = (
            cell(row, r) for r in ("cash", "investments", "property", "debts")
        )
        total = cell(row, "net worth")
        if total is None and any(v is not None for v in (cash, inv, prop, debts)):
            total = (
                (cash or Decimal(0))
                + (inv or Decimal(0))
                + (prop or Decimal(0))
                - abs(debts or Decimal(0))
            )
        if total is None:
            skipped += 1
            continue
        out.append(BandRow(day, total, cash, inv, prop, abs(debts) if debts is not None else None))
    return out, skipped
