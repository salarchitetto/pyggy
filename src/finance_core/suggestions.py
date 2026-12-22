"""Rule-based suggestions: facts and trade-offs from the user's own figures, never advice.

Each suggestion carries its value a year (estimate), an optional deadline, a tag
(Biggest lever, Time-sensitive, Trade-off) and "the math" behind it.
The pay rule (canvas note): ideas worth less than 5% of a month's take-home a year are
"Small for your pay" and are left out of the total.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

ZERO = Decimal(0)
SMALL_SHARE = Decimal("0.05")


@dataclass(frozen=True)
class Suggestion:
    id: str
    tag: str  # "Biggest lever", "Time-sensitive", "Trade-off", "Done"
    title: str
    detail: str
    math: str
    value_year: Decimal  # estimate; 0 when it isn't about money
    deadline: date | None = None


@dataclass(frozen=True)
class Inputs:
    today: date
    month_take_home: Decimal
    marginal_rate: Decimal
    employee_401k_year: Decimal  # contributions so far this year
    employee_401k_planned_rest: Decimal  # still to come this year from paychecks
    k401_limit: Decimal
    match_rate: Decimal
    match_cap_pct: Decimal
    gross_per_paycheck: Decimal
    employee_per_paycheck: Decimal
    paychecks_per_year: int
    ira_limit: Decimal
    ira_contributed_year: Decimal
    hsa_limit: Decimal
    hsa_year: Decimal
    checking_cash: Decimal
    savings_cash: Decimal
    monthly_spending: Decimal
    savings_rate_assumed: Decimal  # e.g. 0.04 APY for a high-yield account
    losses: Sequence[tuple[str, Decimal]]  # taxable holdings below cost: (name, loss)
    over_budget_3_months: Sequence[tuple[str, Decimal]]  # (category, average overspend)
    to_review: int


def build(i: Inputs) -> list[Suggestion]:
    out: list[Suggestion] = []
    year_end = date(i.today.year, 12, 31)

    # Employer match left on the table
    if i.match_rate > 0 and i.gross_per_paycheck > 0:
        cap = i.gross_per_paycheck * i.match_cap_pct
        missing = max(ZERO, cap - i.employee_per_paycheck) * i.match_rate * i.paychecks_per_year
        if missing > 0:
            out.append(
                Suggestion(
                    "match",
                    "Biggest lever",
                    "Get the full employer match",
                    f"Contributing {cap:,.0f} a paycheck instead of {i.employee_per_paycheck:,.0f} "
                    "would get the whole match.",
                    f"Match {i.match_rate:.0%} of contributions up to {i.match_cap_pct:.0%} of "
                    f"{i.gross_per_paycheck:,.0f} pay × {i.paychecks_per_year} paychecks.",
                    missing.quantize(Decimal(1)),
                )
            )

    # 401(k) room this year (pre-tax: saves tax at the marginal rate)
    room = i.k401_limit - i.employee_401k_year - i.employee_401k_planned_rest
    if room > 0:
        out.append(
            Suggestion(
                "k401-room",
                "Time-sensitive",
                f"${room:,.0f} of 401(k) room left this year",
                "Raising contributions before year end would use it. Trade-off: less take-home now.",  # noqa: E501
                f"Limit {i.k401_limit:,.0f} − so far {i.employee_401k_year:,.0f} − still to come "
                f"{i.employee_401k_planned_rest:,.0f}; pre-tax saves about {i.marginal_rate:.0%}.",
                (room * i.marginal_rate).quantize(Decimal(1)),
                year_end,
            )
        )

    # IRA room (deadline: April 15 of next year)
    ira_room = i.ira_limit - i.ira_contributed_year
    if ira_room > 0:
        out.append(
            Suggestion(
                "ira-room",
                "Time-sensitive",
                f"${ira_room:,.0f} of IRA room for {i.today.year}",
                "Contributions for this year can be made until the tax deadline.",
                f"Limit {i.ira_limit:,.0f} − contributed {i.ira_contributed_year:,.0f}.",
                ZERO,
                date(i.today.year + 1, 4, 15),
            )
        )

    # HSA room
    if i.hsa_limit > 0 and i.hsa_year < i.hsa_limit:
        hsa_room = i.hsa_limit - i.hsa_year
        out.append(
            Suggestion(
                "hsa-room",
                "Trade-off",
                f"${hsa_room:,.0f} of HSA room this year",
                "HSA money goes in pre-tax and can be used for medical costs tax-free.",
                f"Limit {i.hsa_limit:,.0f} − so far {i.hsa_year:,.0f}; saves about "
                f"{i.marginal_rate:.0%} in tax.",
                (hsa_room * i.marginal_rate).quantize(Decimal(1)),
                date(i.today.year + 1, 4, 15),
            )
        )

    # Cash in checking beyond a month of spending, while savings could earn more
    spare = i.checking_cash - i.monthly_spending * 2
    if spare > 0 and i.savings_rate_assumed > 0:
        out.append(
            Suggestion(
                "idle-cash",
                "Trade-off",
                f"${spare:,.0f} sitting in checking",
                "Moving it to savings could earn interest. Trade-off: one more transfer when you "
                "need it.",
                f"Checking {i.checking_cash:,.0f} − 2 months of spending "
                f"{i.monthly_spending * 2:,.0f}; at {i.savings_rate_assumed:.1%} a year.",
                (spare * i.savings_rate_assumed).quantize(Decimal(1)),
            )
        )

    # Taxable holdings below cost (year-end)
    for name, loss in i.losses:
        out.append(
            Suggestion(
                f"loss-{name}",
                "Time-sensitive",
                f"{name} is ${loss:,.0f} below what you paid",
                "Selling before year end would realize a loss that can offset gains. Trade-off: "
                "wash-sale rules if you buy it back within 30 days.",
                f"Loss {loss:,.0f} × about {i.marginal_rate:.0%}.",
                (loss * i.marginal_rate).quantize(Decimal(1)),
                year_end,
            )
        )

    for category, over in i.over_budget_3_months:
        out.append(
            Suggestion(
                f"over-{category}",
                "Trade-off",
                f"{category} has been over budget 3 months running",
                "Either the budget is too low for how you live, or spending crept up.",
                f"Average {over:,.0f} over a month × 12.",
                (over * 12).quantize(Decimal(1)),
            )
        )

    if i.to_review:
        out.append(
            Suggestion(
                "review",
                "Trade-off",
                f"Sort {i.to_review} transaction{'s' if i.to_review != 1 else ''}",
                "Answers make real spending and budgets accurate. See Where it went.",
                "Unsorted money in or checks.",
                ZERO,
            )
        )
    return sorted(out, key=lambda s: s.value_year, reverse=True)


def is_small(s: Suggestion, month_take_home: Decimal) -> bool:
    return 0 < s.value_year < month_take_home * SMALL_SHARE


def summary(
    open_items: Sequence[Suggestion], month_take_home: Decimal, money: Callable[[Decimal], str]
) -> str:
    """Suggestions summary template (canvas note "ssg")."""
    big = [s for s in open_items if not is_small(s, month_take_home) and s.value_year > 0]
    if not open_items:
        return "Nothing to suggest right now. Pyggy checks again after each sync."
    if not big:
        return f"{len(open_items)} suggestions to look at, none worth money."
    total = sum((s.value_year for s in big), ZERO)
    largest = max(big, key=lambda s: s.value_year)
    text = (
        f"{len(big)} suggestion{'s' if len(big) != 1 else ''} could be worth about "
        f"{money(total)} a year, est. The largest is “{largest.title}”."
    )
    dated = sorted((s for s in open_items if s.deadline), key=lambda s: s.deadline or date.max)
    if dated:
        d = dated[0].deadline or date.max
        text += f" One has a deadline, {d:%b} {d.day}."
    return text


CHILDREN_TAG = "For your children"


def state_529_line(state: str, rules: dict[str, Any] | None) -> str:
    """What to say about a state tax break. "No break" only for a row checked against the
    state's own source; otherwise "may" (canvas note)."""
    row = ((rules or {}).get("states") or {}).get(state.upper()) if state else None
    if row and row.get("break") == "none" and row.get("verified"):
        return (
            f"{state.upper()} doesn’t give a state tax break for these, so any state’s plan "
            f"is worth comparing (checked {row.get('checked')})."
        )
    if state:
        return "Your state may give a tax break for saving in a 529."
    return "Your state may give a tax break too."


def for_children(
    *,
    has_kids: bool,
    college_share: str | None,
    plan: dict[str, Any] | None,
    emergency_months: int | None,
    state: str,
    rules: dict[str, Any] | None,
) -> list[Suggestion]:
    """Suggestions under "For your children": no yearly worth (it depends on tax and growth),
    no dollar figure, and never a named plan or fund. None at all without children."""
    if not has_kids:
        return []
    out: list[Suggestion] = []
    p = plan or {}
    helping = college_share not in (None, "", "no")
    if helping and p.get("has") == "No":
        out.append(
            Suggestion(
                "kids-529-look",
                CHILDREN_TAG,
                "Look into a 529 plan",
                "A savings account for education: growth isn’t taxed when it’s spent on school "
                "costs. " + state_529_line(state, rules),
                "No dollar figure here: what it’s worth depends on your taxes and how it grows.",
                ZERO,
            )
        )
    if helping and p.get("has") == "Not sure":
        out.append(
            Suggestion(
                "kids-529-find",
                CHILDREN_TAG,
                "Find out whether you have a 529",
                "Check with whoever set up college savings, or look for statements from a state "
                "plan. If there’s one, add it here so it counts toward college.",
                "It changes how much the college goals still need.",
                ZERO,
            )
        )
    if p.get("has") == "Yes" and p.get("invested") == "No, it’s in cash":
        out.append(
            Suggestion(
                "kids-529-invest",
                CHILDREN_TAG,
                "Choose an investment for the 529",
                "The money is sitting in cash inside the plan. Plans offer their own investment "
                "options, often ones that get more careful as college gets closer.",
                "Cash doesn’t grow toward college costs.",
                ZERO,
            )
        )
    if p.get("has") == "Yes" and p.get("invested") == "Not sure":
        out.append(
            Suggestion(
                "kids-529-check",
                CHILDREN_TAG,
                "Check how the 529 is invested",
                "It’s on the plan’s website. If it’s in cash, choosing an investment may help it "
                "grow toward college.",
                "",
                ZERO,
            )
        )
    if emergency_months is not None and emergency_months < 6:
        out.append(
            Suggestion(
                "kids-cushion",
                CHILDREN_TAG,
                "Think about a 6 month cushion",
                f"You chose {emergency_months} month{'s' if emergency_months != 1 else ''}. With "
                "children, many people keep about six months of spending set aside. Your answer "
                "stays as it is unless you change it.",
                "",
                ZERO,
            )
        )
    return out
