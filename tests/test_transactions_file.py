from datetime import date
from decimal import Decimal

import pytest

from pyggy.importers.transactions_file import (
    FileFormatError,
    parse_amount,
    parse_csv,
    parse_date,
    parse_ofx,
)

CSV = """Date,Description,Amount,Category
12/01/2026,GROCER  #12,-54.20,Groceries
12/02/2026,PAYROLL,"2,400.00",
12/02/2026,COFFEE,-4.50,
12/02/2026,COFFEE,-4.50,
bad,row,1,
"""

DEBIT_CREDIT = """Account history
Posting Date;Payee;Debit;Credit;Check Number
2026-12-03;RENT;1200.00;;1043
2026-12-04;REFUND;;15.00;
"""

OFX = """OFXHEADER:100
DATA:OFXSGML
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261205<TRNAMT>-23.45<FITID>abc1<NAME>HARDWARE
<MEMO>store 9
</STMTTRN>
<STMTTRN><TRNTYPE>CHECK<DTPOSTED>20261206<TRNAMT>-800.00<FITID>abc2<NAME>CHECK<CHECKNUM>1044
</STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>1234.56<DTASOF>20261207</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""


def test_amounts_and_dates() -> None:
    assert parse_amount("(12.50)") == Decimal("-12.50")
    assert parse_amount("$1,200.00") == Decimal("1200.00")
    assert parse_amount("7.00-") == Decimal("-7.00")
    assert parse_amount("") is None
    assert parse_date("12/31/2026") == date(2026, 12, 31)
    assert parse_date("2026-12-31T00:00:00") == date(2026, 12, 31)


def test_csv_signed_amount_and_duplicates() -> None:
    out = parse_csv(CSV, "acct")
    assert [t.amount for t in out.transactions] == [
        Decimal("-54.20"),
        Decimal("2400.00"),
        Decimal("-4.50"),
        Decimal("-4.50"),
    ]
    assert out.transactions[0].description == "GROCER #12"
    assert out.transactions[0].category == "Groceries"
    assert out.skipped == 1
    ids = [t.id for t in out.transactions]
    assert len(set(ids)) == 4  # two identical coffees stay two
    assert ids == [t.id for t in parse_csv(CSV, "acct").transactions]  # stable on re-import


def test_csv_debit_credit_with_preamble() -> None:
    out = parse_csv(DEBIT_CREDIT, "acct")
    assert [t.amount for t in out.transactions] == [Decimal("-1200.00"), Decimal("15.00")]
    assert out.transactions[0].check_number == "1043"


def test_csv_flip() -> None:
    out = parse_csv(CSV, "card", flip=True)
    assert out.transactions[0].amount == Decimal("54.20")


def test_csv_without_columns() -> None:
    with pytest.raises(FileFormatError):
        parse_csv("a,b\n1,2\n", "acct")


def test_ofx() -> None:
    out = parse_ofx(OFX, "acct")
    assert len(out.transactions) == 2
    t = out.transactions[0]
    assert (t.posted, t.amount, t.description) == (
        date(2026, 12, 5),
        Decimal("-23.45"),
        "HARDWARE store 9",
    )
    assert out.transactions[1].check_number == "1044"
    assert out.balance is not None and out.balance.current == Decimal("1234.56")
