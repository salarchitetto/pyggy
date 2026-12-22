from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from pyggy.importers.networth_sheet import (
    SheetFormatError,
    parse_date,
    parse_file,
    parse_money,
    parse_rows,
)
from pyggy.storage.repos import planning

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "networth_history_sample.csv"


def test_csv_with_title_rows_and_formats():
    result = parse_file(FIXTURE)
    assert result.ok
    assert result.columns == {
        "date": "Month",
        "actual": "Actual Net Worth",
        "projected": "Projected",
    }
    assert [(p.date, p.actual, p.projected) for p in result.points] == [
        (date(2023, 1, 31), Decimal("61250"), Decimal("60000")),
        (date(2023, 2, 28), Decimal("63900.50"), None),
        (date(2023, 3, 31), Decimal("-1500"), Decimal("64000")),
        (date(2023, 4, 30), None, Decimal("66000")),
    ]
    assert any("Skipped 1" in w for w in result.warnings)


def test_xlsx(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Net worth", "Plan"])
    ws.append([datetime(2024, 12, 31), 150000.0, 140000])  # noqa: DTZ001 - Excel dates are naive
    ws.append(["2025", 171234.567, None])
    path = tmp_path / "nw.xlsx"
    wb.save(path)
    result = parse_file(path)
    assert result.ok
    assert result.points[0] == planning.NetWorthPoint(
        date(2024, 12, 31), Decimal("150000.0"), Decimal(140000)
    )
    assert result.points[1].actual == Decimal("171234.57")
    assert result.points[1].date == date(2025, 12, 31)


def test_errors_reported_with_row_numbers():
    rows = [
        ["Date", "Actual"],
        ["2024-01-31", "100"],
        ["2024-01-31", "200"],
        ["soon", "5"],
        ["2024-02-29", "abc"],
    ]
    result = parse_rows(rows)
    assert not result.ok
    assert [e.row for e in result.errors] == [3, 4, 5]
    assert any("No projected column" in w for w in result.warnings)


def test_no_header():
    with pytest.raises(SheetFormatError):
        parse_rows([["a", "b"], ["1", "2"]])


def test_unsupported_type(tmp_path):
    with pytest.raises(SheetFormatError):
        parse_file(tmp_path / "x.pdf")


def test_parsers():
    assert parse_date("Mar 2024") == date(2024, 3, 31)
    assert parse_date("2/29/24") == date(2024, 2, 29)
    assert parse_money("  ") is None and parse_money("—") is None
    assert parse_money("(2,000.10)") == Decimal("-2000.10")
    with pytest.raises(ValueError):
        parse_money("NaN")


def test_import_saved_and_replaced(db):
    result = parse_file(FIXTURE)
    planning.save_networth_import(db, FIXTURE.name, result.points)
    assert planning.current_networth_history(db) == list(result.points)
