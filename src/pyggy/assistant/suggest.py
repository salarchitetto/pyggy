"""Suggested questions for the empty state (canvas "Starting"): four to six, each made from
this person's own numbers, with the number under it. Any that don't apply are left out (no "one
company" without one, no home without Buy a home, no childcare without children), and every one
is a question Pyggy can answer with its lookups.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from finance_core.retirement import month_to_date
from pyggy.viewmodels import format as fmt

ZERO = Decimal(0)


@dataclass(frozen=True)
class Suggestion:
    question: str
    figure: str  # the number under it
    tab: str


def suggestions(snapshot: Any, hidden: bool = False, tabs: Sequence[str] = ()) -> list[Suggestion]:
    s = snapshot
    out: list[Suggestion] = []

    def money(v: Decimal) -> str:
        return fmt.money(v, hidden=hidden)

    f = s.finances
    if f is not None and f.budget > 0:
        left = f.budget - f.spent
        if left < 0:
            out.append(
                Suggestion(
                    "Why is Left to spend below zero?", f"{money(left)} this month", "Finances"
                )
            )
        over = f.over_categories
        if over:
            c = over[0]
            out.append(
                Suggestion(
                    f"Why is {c.category} over budget?",
                    f"{money(c.spent)} of {money(c.budget)}",
                    "This month",
                )
            )
    months = list(s.money.months) if s.money else []
    if len(months) >= 3:
        last, before = months[-2], months[-3]
        if last.spending > before.spending:
            out.append(
                Suggestion(
                    f"Why was spending higher in {_month(last.month)}?",
                    f"{money(last.spending)}, against {money(before.spending)} the month before",
                    "Where it went",
                )
            )
    r = s.retirement
    if r is not None and r.invested > 0:
        o = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
        if o.reach_mid is not None:
            when = month_to_date(r.today, o.reach_mid)
            out.append(
                Suggestion(
                    "What if we invested $500 more a month?",
                    f"When to quit today: {when:%b %Y}, est.",
                    "When to quit",
                )
            )
        out.append(
            Suggestion(
                "What happens if the market drops 20%?",
                f"{money(r.invested)} invested",
                "Retirement",
            )
        )
    company = _biggest_company(s)
    if company is not None:
        name, share = company
        out.append(
            Suggestion(
                f"How exposed am I to {name}?", f"{share:.0%} of your investments", "Investments"
            )
        )
    profile = s.profile or {}
    if profile.get("has_kids") == "Yes" and r is not None and r.freed_childcare:
        out.append(
            Suggestion(
                "What if we invested the childcare money once it ends?",
                f"{money(r.freed_childcare[0][1])} a month",
                "Retirement",
            )
        )
    if "home" in tabs and s.home is not None:
        out.append(Suggestion("How much home can we afford?", "From Buy a home", "Buy a home"))
    return out[:6]


def _month(m: Any) -> str:
    import calendar

    return str(calendar.month_name[m.month])


def _biggest_company(s: Any) -> tuple[str, Decimal] | None:
    positions = [p for p in (s.holdings.positions if s.holdings else ()) if p.value > 0]
    total = sum((p.value for p in positions), ZERO)
    companies = [p for p in positions if p.security.type == "equity"]
    if not companies or not total:
        return None
    top = max(companies, key=lambda p: p.value)
    return (top.security.ticker or top.name), top.value / total
