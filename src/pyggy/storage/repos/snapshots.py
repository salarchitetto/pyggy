"""Append-only history: balances, holdings, prices. Plus securities and investment trades."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal

from finance_core.models import BalanceSnapshot, Holding, InvestmentTransaction, Security
from pyggy.storage.codec import day, dec, to_day, to_dec, to_dec0, to_ts, ts
from pyggy.storage.db import Database, utcnow


def append_balances(db: Database, snapshots: Iterable[BalanceSnapshot]) -> int:
    """Record balances. Re-recording the same (account, as_of, source) is a no-op."""
    now = ts(utcnow())
    cur = db.executemany(
        "INSERT OR IGNORE INTO balance_snapshots "
        "(account_id, as_of, current, available, source, recorded_at) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (s.account_id, ts(s.as_of), dec(s.current), dec(s.available), s.source, now)
            for s in snapshots
        ],
    )
    return int(cur.rowcount)


def list_balances(
    db: Database, account_id: str | None = None, until: datetime | None = None
) -> list[BalanceSnapshot]:
    sql = "SELECT account_id, as_of, current, available, source FROM balance_snapshots WHERE 1=1"
    params: list[object] = []
    if account_id:
        sql += " AND account_id = ?"
        params.append(account_id)
    if until:
        sql += " AND as_of <= ?"
        params.append(ts(until))
    rows = db.execute(sql + " ORDER BY as_of, id", tuple(params)).fetchall()
    return [
        BalanceSnapshot(r[0], to_ts(r[1]) or utcnow(), to_dec0(r[2]), to_dec(r[3]), r[4])
        for r in rows
    ]


def upsert_securities(db: Database, securities: Iterable[Security]) -> None:
    db.executemany(
        "INSERT INTO securities (id, ticker, name, type, is_cash_equivalent) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET ticker=excluded.ticker, "
        "name=excluded.name, type=excluded.type, is_cash_equivalent=excluded.is_cash_equivalent",
        [(s.id, s.ticker, s.name, s.type, int(s.is_cash_equivalent)) for s in securities],
    )


def list_securities(db: Database) -> dict[str, Security]:
    rows = db.execute(
        "SELECT id, ticker, name, type, is_cash_equivalent FROM securities"
    ).fetchall()
    return {r[0]: Security(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows}


def append_holdings(db: Database, holdings: Iterable[Holding], source: str) -> int:
    now = utcnow()
    cur = db.executemany(
        "INSERT OR IGNORE INTO holding_snapshots (account_id, security_id, as_of, quantity, "
        "price, price_as_of, cost_basis, source, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                h.account_id,
                h.security_id,
                ts(h.as_of or now),
                dec(h.quantity),
                dec(h.price),
                ts(h.price_as_of),
                dec(h.cost_basis),
                source,
                ts(now),
            )
            for h in holdings
        ],
    )
    return int(cur.rowcount)


def latest_holdings(db: Database, at: datetime | None = None) -> list[Holding]:
    """Each account's holdings from its most recent holdings snapshot (at or before ``at``)."""
    limit = ts(at) if at else "9999"
    rows = db.execute(
        "SELECT h.account_id, h.security_id, h.quantity, h.price, h.price_as_of, h.cost_basis, "
        "h.as_of FROM holding_snapshots h JOIN ("
        "  SELECT account_id, max(as_of) AS as_of FROM holding_snapshots WHERE as_of <= ? "
        "  GROUP BY account_id) last "
        "ON h.account_id = last.account_id AND h.as_of = last.as_of ORDER BY h.account_id",
        (limit,),
    ).fetchall()
    return [
        Holding(r[0], r[1], to_dec0(r[2]), to_dec0(r[3]), to_ts(r[4]), to_dec(r[5]), to_ts(r[6]))
        for r in rows
    ]


def upsert_investment_transactions(
    db: Database, items: Iterable[InvestmentTransaction], source: str
) -> None:
    db.executemany(
        "INSERT INTO investment_transactions (id, account_id, date, type, amount, security_id, "
        "quantity, price, description, source, subtype) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET date=excluded.date, type=excluded.type, "
        "amount=excluded.amount, security_id=excluded.security_id, quantity=excluded.quantity, "
        "price=excluded.price, description=excluded.description, subtype=excluded.subtype",
        [
            (
                t.id,
                t.account_id,
                day(t.date),
                t.type,
                dec(t.amount),
                t.security_id,
                dec(t.quantity),
                dec(t.price),
                t.description,
                source,
                t.subtype,
            )
            for t in items
        ],
    )


def list_investment_transactions(db: Database) -> list[InvestmentTransaction]:
    rows = db.execute(
        "SELECT id, account_id, date, type, amount, security_id, quantity, price, description, "
        "subtype FROM investment_transactions ORDER BY date, id"
    ).fetchall()
    return [
        InvestmentTransaction(
            r[0],
            r[1],
            to_day(r[2]) or date.min,
            r[3],
            to_dec0(r[4]),
            r[5],
            to_dec0(r[6]),
            to_dec(r[7]),
            r[8],
            r[9] or "",
        )
        for r in rows
    ]


def record_prices(
    db: Database, security_id: str, closes: Iterable[tuple[date, Decimal]], source: str
) -> int:
    """Cache daily closes. A close already stored for that day and source is kept."""
    now = ts(utcnow())
    cur = db.executemany(
        "INSERT OR IGNORE INTO prices (security_id, date, close, source, fetched_at) "
        "VALUES (?, ?, ?, ?, ?)",
        [(security_id, day(d), dec(c), source, now) for d, c in closes],
    )
    return int(cur.rowcount)


def price_history(db: Database, security_id: str) -> list[tuple[date, Decimal, str]]:
    rows = db.execute(
        "SELECT date, close, source FROM prices WHERE security_id = ? ORDER BY date",
        (security_id,),
    ).fetchall()
    return [(to_day(r[0]) or date.min, to_dec0(r[1]), r[2]) for r in rows]


def list_holdings_all(db: Database) -> list[Holding]:
    """Every holdings snapshot ever recorded (for history), oldest first."""
    rows = db.execute(
        "SELECT account_id, security_id, quantity, price, price_as_of, cost_basis, as_of "
        "FROM holding_snapshots ORDER BY as_of, id"
    ).fetchall()
    return [
        Holding(r[0], r[1], to_dec0(r[2]), to_dec0(r[3]), to_ts(r[4]), to_dec(r[5]), to_ts(r[6]))
        for r in rows
    ]


def latest_closes(db: Database) -> dict[str, tuple[date, Decimal]]:
    rows = db.execute(
        "SELECT p.security_id, p.date, p.close FROM prices p JOIN ("
        "  SELECT security_id, max(date) AS d FROM prices GROUP BY security_id) last "
        "ON p.security_id = last.security_id AND p.date = last.d"
    ).fetchall()
    return {r[0]: (date.fromisoformat(r[1]), Decimal(r[2])) for r in rows}


def record_dividends(
    db: Database, security_id: str, rows: Iterable[tuple[date, Decimal]], source: str
) -> int:
    now = ts(utcnow())
    cur = db.executemany(
        "INSERT OR IGNORE INTO dividends (security_id, date, amount, source, fetched_at) "
        "VALUES (?, ?, ?, ?, ?)",
        [(security_id, day(d), dec(a), source, now) for d, a in rows if a > 0],
    )
    return int(cur.rowcount)


def recent_closes(db: Database, since: date) -> dict[str, list[tuple[date, Decimal]]]:
    """Daily closes since ``since`` per security, oldest first (one per day)."""
    rows = db.execute(
        "SELECT security_id, date, close FROM prices WHERE date >= ? ORDER BY date",
        (day(since),),
    ).fetchall()
    out: dict[str, dict[date, Decimal]] = {}
    for sec, d, c in rows:
        out.setdefault(sec, {})[date.fromisoformat(d)] = Decimal(c)
    return {k: sorted(v.items()) for k, v in out.items()}


def recent_dividends(db: Database, since: date) -> dict[str, list[tuple[date, Decimal]]]:
    rows = db.execute(
        "SELECT security_id, date, amount FROM dividends WHERE date >= ? ORDER BY date",
        (day(since),),
    ).fetchall()
    out: dict[str, list[tuple[date, Decimal]]] = {}
    for sec, d, a in rows:
        out.setdefault(sec, []).append((date.fromisoformat(d), Decimal(a)))
    return out
