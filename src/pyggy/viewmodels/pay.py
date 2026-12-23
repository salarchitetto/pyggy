"""The paycheck settings every tab uses: the ones saved in Household, or, when there are none,
settings worked out from the setup answer and the paychecks seen in checking. Either way 401(k)
money counts as investing without filling in a form."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from finance_core.models import TxnKind
from finance_core.payguess import from_answers, paydays
from finance_core.payroll import PayrollConfig
from pyggy.storage.repos import planning


def _dec(v: Any) -> Decimal | None:
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except (InvalidOperation, ValueError):
        return None


def payroll_configs(db: Any, posted: Sequence[Any], today: date) -> list[PayrollConfig]:
    saved = list(planning.list_payroll(db).values())
    if saved:
        return saved
    guessed = guessed_pay(db, posted, today)
    return list(guessed.configs or (guessed.config,)) if guessed else []


def guessed_pay(db: Any, posted: Sequence[Any], today: date) -> Any:
    profile = planning.get_setting(db, "profile", {}) or {}
    match = profile.get("match") if isinstance(profile.get("match"), dict) else {}
    if not match or str(match.get("answer")) != "Yes":
        return None
    deposits = [(t.posted, t.amount) for t in posted if t.kind is TxnKind.INCOME and t.amount > 0]
    limit = None
    limits: dict[int, Decimal] = {}
    try:
        from finance_core.tax import choose_year, k401_employee_limit
        from pyggy import reference

        years = reference.tax_years()
        if years:
            ty = choose_year(years, today.year).tax_year
            birth = profile.get("birth_year")
            age = today.year - int(birth) if birth else 40
            limit = k401_employee_limit(ty, age)
            for y in range(today.year - 2, today.year + 1):
                ty_y = choose_year(years, y).tax_year
                limits[y] = k401_employee_limit(ty_y, age - (today.year - y))
    except (ValueError, KeyError):
        limit = None
    return from_answers(
        gross_income=_dec(profile.get("gross_income")),
        per_paycheck=_dec(match.get("per_paycheck")),
        pct_of_pay=_dec(match.get("pct_of_pay")),
        match_pct=_dec(match.get("pct")),
        days=paydays(deposits),
        year_limit=limit,
        today=today,
        deposits=deposits,
        limits_by_year=limits,
    )
