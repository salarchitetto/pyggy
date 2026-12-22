"""Import transactions from a bank's CSV or OFX/QFX download (no keys needed).

- OFX/QFX (SGML 1.x or XML 2.x): every <STMTTRN>; amounts are already signed + in, - out.
  The statement's <LEDGERBAL> becomes a balance snapshot.
- CSV: the header row is matched against common column names. Either one signed amount
  column, or separate debit/credit (withdrawal/deposit) columns. Some card exports show
  purchases as positive; ``flip`` turns the signs around.

IDs are stable so importing the same file twice adds nothing: the bank's FITID when there
is one, otherwise a hash of account, date, amount, description and how many identical rows
came before it in the file.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from finance_core.models import BalanceSnapshot, Transaction


class FileFormatError(ValueError):
    """The file isn't a CSV or OFX we can read; the message says why, in plain words."""


@dataclass
class ParsedFile:
    transactions: list[Transaction] = field(default_factory=list)
    balance: BalanceSnapshot | None = None
    skipped: int = 0
    kind: str = "csv"


DATE_COLS = (
    "date",
    "posted date",
    "posting date",
    "transaction date",
    "trans. date",
    "post date",
    "booking date",
)
DESC_COLS = ("description", "payee", "name", "merchant", "details", "memo", "transaction")
AMOUNT_COLS = ("amount", "amount (usd)", "transaction amount", "value")
DEBIT_COLS = ("debit", "withdrawal", "withdrawals", "money out", "debit amount", "outflow")
CREDIT_COLS = ("credit", "deposit", "deposits", "money in", "credit amount", "inflow")
CATEGORY_COLS = ("category",)
CHECK_COLS = ("check number", "check no", "check #", "check", "cheque number")
DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%b %d, %Y",
    "%d %b %Y",
    "%m-%d-%Y",
)


def parse_amount(text: str) -> Decimal | None:
    t = text.strip().replace("$", "").replace(",", "").replace("−", "-")
    if not t:
        return None
    negative = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    if t.endswith("-"):  # "12.00-"
        negative, t = True, t[:-1]
    try:
        value = Decimal(t)
    except InvalidOperation:
        return None
    return -value if negative else value


def parse_date(text: str, day_first: bool = False) -> date | None:
    t = text.strip()[:10] if re.match(r"\d{4}-\d{2}-\d{2}", text.strip()) else text.strip()
    formats = DATE_FORMATS if not day_first else ("%d/%m/%Y", *DATE_FORMATS)
    for f in formats:
        try:
            return datetime.strptime(t, f).date()  # noqa: DTZ007 - a calendar date
        except ValueError:
            continue
    return None


def _id(account_id: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join((account_id, *parts)).encode()).hexdigest()[:24]
    return f"file-{digest}"


def _find(header: list[str], names: tuple[str, ...]) -> int | None:
    lowered = [h.strip().lower() for h in header]
    for n in names:
        if n in lowered:
            return lowered.index(n)
    return None


def parse_csv(text: str, account_id: str, flip: bool = False) -> ParsedFile:
    rows: list[list[str]] = []
    start = None
    for delimiter in (",", ";", "\t", "|"):
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        start = next(
            (k for k, r in enumerate(rows[:15]) if len(r) > 1 and _find(r, DATE_COLS) is not None),
            None,
        )
        if start is not None:
            break
    if start is None:
        raise FileFormatError(
            "Couldn't find a date column. The first row should name the "
            "columns, for example Date, Description, Amount."
        )
    header = rows[start]
    c_date = _find(header, DATE_COLS)
    c_desc = _find(header, DESC_COLS)
    c_amt = _find(header, AMOUNT_COLS)
    c_debit, c_credit = _find(header, DEBIT_COLS), _find(header, CREDIT_COLS)
    c_cat, c_check = _find(header, CATEGORY_COLS), _find(header, CHECK_COLS)
    if c_amt is None and (c_debit is None or c_credit is None):
        raise FileFormatError(
            "Couldn't find an amount column, or a pair of debit and credit columns."
        )
    if c_date is None:  # pragma: no cover - start was chosen because it has one
        raise FileFormatError("Couldn't find a date column.")
    out = ParsedFile(kind="csv")
    seen: Counter[tuple[str, str, str]] = Counter()
    for r in rows[start + 1 :]:
        if not any(cell.strip() for cell in r):
            continue

        def cell(i: int | None, r: list[str] = r) -> str:
            return r[i] if i is not None and i < len(r) else ""

        posted = parse_date(cell(c_date))
        if c_amt is not None:
            amount = parse_amount(cell(c_amt))
        else:
            debit, credit = parse_amount(cell(c_debit)), parse_amount(cell(c_credit))
            amount = (
                None
                if debit is None and credit is None
                else (credit or Decimal(0)) - abs(debit or Decimal(0))
            )
        if posted is None or amount is None:
            out.skipped += 1
            continue
        if flip:
            amount = -amount
        desc = " ".join(cell(c_desc).split()) or "(no description)"
        key = (posted.isoformat(), str(amount), desc)
        seen[key] += 1
        out.transactions.append(
            Transaction(
                id=_id(account_id, *key, str(seen[key])),
                account_id=account_id,
                posted=posted,
                amount=amount,
                description=desc,
                merchant="",
                category=cell(c_cat).strip(),
                provider_category="",
                check_number=cell(c_check).strip() or None,
            )
        )
    return out


def _ofx_value(block: str, tag: str) -> str:
    m = re.search(rf"<{tag}>([^<\r\n]*)", block, re.I)
    return m.group(1).strip() if m else ""


def _ofx_date(text: str) -> date | None:
    m = re.match(r"(\d{4})(\d{2})(\d{2})", text)
    return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def parse_ofx(text: str, account_id: str) -> ParsedFile:
    if "<OFX>" not in text.upper():
        raise FileFormatError("This doesn't look like an OFX or QFX file.")
    out = ParsedFile(kind="ofx")
    blocks = re.findall(
        r"<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>)", text, re.I | re.S
    )
    for b in blocks:
        posted = _ofx_date(_ofx_value(b, "DTPOSTED"))
        amount = parse_amount(_ofx_value(b, "TRNAMT"))
        if posted is None or amount is None:
            out.skipped += 1
            continue
        name = _ofx_value(b, "NAME")
        memo = _ofx_value(b, "MEMO")
        desc = " ".join(" ".join(p for p in (name, memo) if p).split()) or "(no description)"
        fitid = _ofx_value(b, "FITID")
        tid = (
            _id(account_id, "fitid", fitid)
            if fitid
            else _id(account_id, posted.isoformat(), str(amount), desc)
        )
        out.transactions.append(
            Transaction(
                id=tid,
                account_id=account_id,
                posted=posted,
                amount=amount,
                description=desc,
                merchant=name,
                provider_category=_ofx_value(b, "TRNTYPE"),
                check_number=_ofx_value(b, "CHECKNUM") or None,
            )
        )
    ledger = re.search(r"<LEDGERBAL>(.*?)(?:</LEDGERBAL>|<AVAILBAL>|$)", text, re.I | re.S)
    if ledger:
        amount = parse_amount(_ofx_value(ledger.group(1), "BALAMT"))
        when = _ofx_date(_ofx_value(ledger.group(1), "DTASOF"))
        if amount is not None and when is not None:
            out.balance = BalanceSnapshot(
                account_id,
                datetime(when.year, when.month, when.day, tzinfo=UTC),
                amount,
                None,
                "file",
            )
    return out


def parse_file(path: Path, account_id: str, flip: bool = False) -> ParsedFile:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if path.suffix.lower() in (".ofx", ".qfx") or "<OFX>" in text[:2000].upper():
        return parse_ofx(text, account_id)
    return parse_csv(text, account_id, flip)
