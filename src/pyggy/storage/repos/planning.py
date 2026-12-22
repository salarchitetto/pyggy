"""Settings, paycheck setup, imported net-worth history, and sync runs."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from finance_core.dates import PayFrequency
from finance_core.models import Owner
from finance_core.payroll import PayrollConfig
from pyggy.storage.codec import day, dec, to_day, to_dec, to_dec0, ts
from pyggy.storage.db import Database, utcnow

# --- settings ---------------------------------------------------------------


def get_setting(db: Database, key: str, default: Any = None) -> Any:
    row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


# Saved "as they were": one dated row per change, so past months can use past budgets and
# goals, and each questionnaire answer keeps the date it changed.
HISTORY_KEYS = frozenset({"budgets", "goals", "profile", "properties", "home", "rsu"})


def set_setting(db: Database, key: str, value: Any) -> None:
    if key in HISTORY_KEYS:
        _record_history(db, key, value)
    db.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, json.dumps(value), ts(utcnow())),
    )


def _record_history(db: Database, key: str, value: Any) -> None:
    old = get_setting(db, key, None)
    if old == value:
        return
    when = ts(utcnow())
    db.execute(
        "INSERT INTO setting_history (key, value, changed_at) VALUES (?, ?, ?)",
        (key, json.dumps(value), when),
    )
    if key == "profile":
        before = (old or {}).get("answers") or {} if isinstance(old, dict) else {}
        after = value.get("answers") or {} if isinstance(value, dict) else {}
        for question, answer in after.items():
            if before.get(question) != answer:
                db.execute(
                    "INSERT INTO answer_history (question, value, changed_at) VALUES (?, ?, ?)",
                    (question, json.dumps(answer), when),
                )


def setting_as_of(db: Database, key: str, at: str, default: Any = None) -> Any:
    """The value a setting had at ``at`` (ISO time), or the current value when there's no
    history from before then (history starts when this version was installed)."""
    row = db.execute(
        "SELECT value FROM setting_history WHERE key = ? AND changed_at <= ? "
        "ORDER BY changed_at DESC, id DESC LIMIT 1",
        (key, at),
    ).fetchone()
    return json.loads(row[0]) if row else get_setting(db, key, default)


def answer_history(db: Database) -> list[tuple[str, Any, str]]:
    rows = db.execute(
        "SELECT question, value, changed_at FROM answer_history ORDER BY changed_at, id"
    ).fetchall()
    return [(q, json.loads(v), c) for q, v, c in rows]


# --- payroll ----------------------------------------------------------------


def save_payroll(db: Database, config_id: str, config: PayrollConfig, label: str = "") -> None:
    db.execute(
        "INSERT INTO payroll_configs (id, label, owner, frequency, anchor_payday, "
        "gross_per_paycheck, employee_pretax, employee_roth, hsa_payroll, match_rate, "
        'match_cap_pct, annual_employee_limit, start, "end") '
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
        "label=excluded.label, owner=excluded.owner, frequency=excluded.frequency, "
        "anchor_payday=excluded.anchor_payday, gross_per_paycheck=excluded.gross_per_paycheck, "
        "employee_pretax=excluded.employee_pretax, employee_roth=excluded.employee_roth, "
        "hsa_payroll=excluded.hsa_payroll, match_rate=excluded.match_rate, "
        "match_cap_pct=excluded.match_cap_pct, "
        "annual_employee_limit=excluded.annual_employee_limit, start=excluded.start, "
        '"end"=excluded."end"',
        (
            config_id,
            label,
            config.owner.value,
            config.frequency.value,
            day(config.anchor_payday),
            dec(config.gross_per_paycheck),
            dec(config.employee_pretax),
            dec(config.employee_roth),
            dec(config.hsa_payroll),
            dec(config.match_rate),
            dec(config.match_cap_pct),
            dec(config.annual_employee_limit),
            day(config.start),
            day(config.end),
        ),
    )


def list_payroll(db: Database) -> dict[str, PayrollConfig]:
    rows = db.execute(
        "SELECT id, owner, frequency, anchor_payday, gross_per_paycheck, employee_pretax, "
        "employee_roth, hsa_payroll, match_rate, match_cap_pct, annual_employee_limit, start, "
        '"end" FROM payroll_configs ORDER BY id'
    ).fetchall()
    return {
        r[0]: PayrollConfig(
            owner=Owner(r[1]),
            frequency=PayFrequency(r[2]),
            anchor_payday=to_day(r[3]) or date.min,
            gross_per_paycheck=to_dec0(r[4]),
            employee_pretax=to_dec0(r[5]),
            employee_roth=to_dec0(r[6]),
            hsa_payroll=to_dec0(r[7]),
            match_rate=to_dec0(r[8]),
            match_cap_pct=to_dec0(r[9]),
            annual_employee_limit=to_dec(r[10]),
            start=to_day(r[11]),
            end=to_day(r[12]),
        )
        for r in rows
    }


def delete_payroll(db: Database, config_id: str) -> None:
    db.execute("DELETE FROM payroll_configs WHERE id = ?", (config_id,))


# --- imported net-worth history ----------------------------------------------


@dataclass(frozen=True, slots=True)
class NetWorthPoint:
    date: date
    actual: Decimal | None
    projected: Decimal | None


def save_networth_import(db: Database, filename: str, points: Sequence[NetWorthPoint]) -> int:
    """Store a new import batch. Older batches are kept. The newest one is "current"."""
    with db.transaction():
        cur = db.execute(
            "INSERT INTO networth_imports (filename, imported_at, row_count) VALUES (?, ?, ?)",
            (filename, ts(utcnow()), len(points)),
        )
        import_id = int(cur.lastrowid)
        db.executemany(
            "INSERT INTO networth_history (import_id, date, actual, projected) VALUES (?, ?, ?, ?)",
            [(import_id, day(p.date), dec(p.actual), dec(p.projected)) for p in points],
        )
    return import_id


def current_networth_history(db: Database) -> list[NetWorthPoint]:
    row = db.execute("SELECT max(id) FROM networth_imports").fetchone()
    if not row or row[0] is None:
        return []
    rows = db.execute(
        "SELECT date, actual, projected FROM networth_history WHERE import_id = ? ORDER BY date",
        (row[0],),
    ).fetchall()
    return [NetWorthPoint(to_day(r[0]) or date.min, to_dec(r[1]), to_dec(r[2])) for r in rows]


# --- sync runs ---------------------------------------------------------------


def start_sync_run(db: Database, connector: str, connection_id: str | None) -> int:
    cur = db.execute(
        "INSERT INTO sync_runs (connector, connection_id, started_at) VALUES (?, ?, ?)",
        (connector, connection_id, ts(utcnow())),
    )
    return int(cur.lastrowid)


def finish_sync_run(db: Database, run_id: int, status: str, message: str = "") -> None:
    db.execute(
        "UPDATE sync_runs SET finished_at = ?, status = ?, message = ? WHERE id = ?",
        (ts(utcnow()), status, message, run_id),
    )


@dataclass(frozen=True, slots=True)
class SyncRun:
    connector: str
    started_at: str
    status: str
    message: str


def list_sync_runs(db: Database, limit: int = 5) -> list[SyncRun]:
    rows = db.execute(
        "SELECT connector, started_at, status, message FROM sync_runs ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [SyncRun(r[0], r[1], r[2], r[3]) for r in rows]
