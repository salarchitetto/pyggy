"""Builds the one profile every tab, Suggestions and the assistant read (round 10)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from finance_core.cashflow import monthly_cash_flow
from finance_core.dates import Month
from finance_core.history import ImportedRow, build_history
from finance_core.invested import invested_by_month
from finance_core.models import Account, AccountType, BalanceSnapshot, Transaction, TxnKind
from finance_core.profile import Profile, build_profile
from pyggy.services import history as history_service
from pyggy.storage.db import Database
from pyggy.storage.repos import planning, snapshots

PROFILE_MONTHS = 24  # Plaid gives up to 24 months of history


def _dec(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def imported_rows(db: Database) -> list[ImportedRow]:
    """Every imported row still present (removed imports are gone)."""
    rows = db.execute(
        "SELECT date, actual, cash, investments, property, debts FROM networth_history "
        "WHERE actual IS NOT NULL ORDER BY date"
    ).fetchall()
    return [
        ImportedRow(
            date.fromisoformat(r[0][:10]),
            Decimal(r[1]),
            _dec(r[2]),
            _dec(r[3]),
            _dec(r[4]),
            _dec(r[5]),
        )
        for r in rows
    ]


def build_money_profile(
    db: Database,
    now: datetime,
    accounts: Sequence[Account],
    by_id: Mapping[str, Account],
    balances: Sequence[BalanceSnapshot],
    posted: Sequence[Transaction],
    matches: Mapping[str, str],
    investment_txns: Sequence[Any] | None = None,
    property_share: Decimal = Decimal(1),
    payroll: Sequence[Any] | None = None,
) -> Profile:
    """``payroll``: the paycheck settings the snapshot uses for this view, so the profile's
    401(k) and match are the same as Finances' and Retirement's."""
    today = now.astimezone().date()
    end = Month.of(today)
    months = [end.shift(-i) for i in range(PROFILE_MONTHS - 1, -1, -1)]
    from pyggy.viewmodels.pay import payroll_configs

    if payroll is None:
        payroll = payroll_configs(db, posted, today)
    flows = monthly_cash_flow(posted, by_id, months[0], end, payroll, payback_matches=matches)
    k401_acct = next(
        (
            a.id
            for a in accounts
            if a.type is AccountType.RETIREMENT and "ira" not in a.name.lower() and not a.archived
        ),
        None,
    )
    moved_in = sum(
        (-t.amount for t in posted if t.kind is TxnKind.INVESTMENT_CONTRIBUTION and t.amount < 0),
        Decimal(0),
    )
    invested = invested_by_month(
        months=months,
        accounts=by_id,
        investment_txns=(
            investment_txns
            if investment_txns is not None
            else snapshots.list_investment_transactions(db)
        ),
        payroll_employee={f.month: f.payroll_employee - f.payroll_hsa for f in flows},
        payroll_match={f.month: f.payroll_match for f in flows},
        payroll_account=k401_acct,
        moved_in_from_cash=moved_in,
    )

    def share(series: dict[str, list[tuple[date, Decimal]]]) -> dict[str, list[Any]]:
        if property_share == 1:
            return dict(series)
        return {k: [(d, v * property_share) for d, v in rows] for k, rows in series.items()}

    # Nothing recorded after ``now`` counts, as for net worth: so the chart's last point is the
    # net worth Finances and Today show, even when a balance is stamped later today.
    history = build_history(
        accounts,
        [b for b in balances if b.as_of <= now],
        posted,
        share(history_service.daily_records(db, history_service.PROPERTY_VALUE)),
        share(history_service.daily_records(db, history_service.LOAN_BALANCE)),
        imported_rows(db) if property_share == 1 else [],  # imports are household totals
    )
    typed_raw = planning.get_setting(db, "profile_typed", {}) or {}
    typed = {k: v for k, v in ((k, _dec(v)) for k, v in typed_raw.items()) if v is not None}
    rejected = planning.get_setting(db, "profile_rejected", []) or []
    return build_profile(
        today=today,
        flows=flows,
        invested=invested,
        history=history,
        typed=typed,
        rejected=rejected,
        complete_from=complete_from(posted, accounts),
    )


def complete_from(posted: Sequence[Transaction], accounts: Sequence[Account]) -> Month | None:
    """The first month every spending account (checking, savings, cards) has history for.
    Before it, a month only has some accounts in it, so it can't say what's usual."""
    spending = {
        a.id for a in accounts if not a.archived and not a.is_investment and a.include_in_net_worth
    }
    first: dict[str, date] = {}
    for t in posted:
        if t.account_id in spending and (
            t.account_id not in first or t.posted < first[t.account_id]
        ):
            first[t.account_id] = t.posted
    if not first:
        return None
    latest = max(first.values())
    m = Month.of(latest)
    return m if latest.day <= 3 else m.shift(1)
