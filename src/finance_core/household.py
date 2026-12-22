"""Children in the plan (canvas "Questions": what each answer changes).

- Childcare is a cost now. It drops out of later years once it's expected to end (the
  person can change that date).
- College: one goal per child, starting the year they turn 18, for the share they chose. No
  cost is built in: a goal counts only once it has an amount.
- A 529's balance and monthly amount count toward the college goals; a linked 529 is used
  instead of the typed balance, so the same money is never counted twice.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

ZERO = Decimal(0)


def _dec(v: Any) -> Decimal:
    try:
        return Decimal(str(v).replace(",", "").replace("$", "")) if v not in (None, "") else ZERO
    except InvalidOperation:
        return ZERO


def months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


@dataclass(frozen=True)
class CollegeDraw:
    goal_id: str
    name: str
    month: int  # months from today
    amount: Decimal  # what investments pay, after the 529's share


@dataclass(frozen=True)
class Plan529:
    balance: Decimal
    monthly: Decimal
    linked: bool  # the balance comes from a linked account


def plan_529(profile: Mapping[str, Any], linked_balance: Decimal | None) -> Plan529 | None:
    raw = profile.get("plan_529") or {}
    if linked_balance is not None and linked_balance > 0:
        return Plan529(linked_balance, _dec(raw.get("monthly")), True)
    if raw.get("has") != "Yes":
        return None
    return Plan529(_dec(raw.get("balance")), _dec(raw.get("monthly")), False)


def college_goals(goals: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [g for g in goals if g.get("kind") == "college"]


def with_529(goals: Sequence[Mapping[str, Any]], plan: Plan529 | None) -> list[dict[str, Any]]:
    """Spread the 529's balance and monthly amount evenly over the college goals."""
    out = [dict(g) for g in goals]
    colleges = [g for g in out if g.get("kind") == "college"]
    if plan is None or not colleges:
        return out
    n = len(colleges)
    for g in colleges:
        g["saved"] = str(_dec(g.get("saved")) + plan.balance / n)
        g["monthly"] = str(_dec(g.get("monthly")) + plan.monthly / n)
        g["funded_by_529"] = True
    return out


COLLEGE_YEARS = 4  # the years a child is 18 to 21


def college_draws(
    goals: Sequence[Mapping[str, Any]], plan: Plan529 | None, today: date
) -> tuple[list[CollegeDraw], list[str]]:
    """College comes out of investments in the years each child is 18 to 21, at the yearly
    amount the person set (canvas "With children"). The 529 pays first: its balance plus
    what's added each month until then (no growth assumed), split evenly across children.
    Returns (draws, names of college goals with no amount yet)."""
    colleges = college_goals(goals)
    draws: list[CollegeDraw] = []
    missing: list[str] = []
    n = len(colleges) or 1
    for g in colleges:
        yearly = _dec(g.get("yearly")) or _dec(g.get("target")) / COLLEGE_YEARS
        if yearly <= 0:
            missing.append(str(g.get("name") or "College"))
            continue
        try:
            start = date.fromisoformat(str(g.get("date")))
        except ValueError:
            continue
        first = max(0, months_between(today, start))
        pot = (plan.balance + plan.monthly * first) / n if plan is not None else ZERO
        for year in range(COLLEGE_YEARS):
            from_529 = min(pot, yearly)
            pot -= from_529
            if yearly - from_529 > 0:
                draws.append(
                    CollegeDraw(
                        str(g.get("id")),
                        str(g.get("name") or "College"),
                        first + 12 * year,
                        yearly - from_529,
                    )
                )
    return draws, missing


def childcare(profile: Mapping[str, Any]) -> tuple[Decimal, date | None]:
    raw = profile.get("childcare") or {}
    monthly = _dec(raw.get("monthly"))
    try:
        ends = date.fromisoformat(str(raw.get("ends"))) if raw.get("ends") else None
    except ValueError:
        ends = None
    return monthly, ends


def spending_off_for_childcare(
    profile: Mapping[str, Any], spending_from_actuals: bool, reach_year: int | None
) -> Decimal:
    """Yearly childcare to leave out of retirement spending: when spending comes from what is
    spent now (which includes it) and childcare ends by the year "enough" is reached."""
    monthly, ends = childcare(profile)
    if not spending_from_actuals or monthly <= 0 or ends is None or reach_year is None:
        return ZERO
    return monthly * 12 if ends.year <= reach_year else ZERO


def freed_childcare(
    profile: Mapping[str, Any], today: date, invest_it: bool
) -> list[tuple[int, Decimal]]:
    """Childcare money invested once it ends: only when the person ticks "Invest what
    childcare frees up". Never assume freed money gets saved."""
    monthly, ends = childcare(profile)
    if not invest_it or monthly <= 0 or ends is None or ends <= today:
        return []
    return [(months_between(today, ends) + 1, monthly)]
