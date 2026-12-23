"""Plain data for Goals and Suggestions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from finance_core.cashflow import MonthlyCashFlow
from finance_core.dates import Month, PayFrequency
from finance_core.goals import Goal
from finance_core.investments.positions import Position
from finance_core.ledger.real_spending import MonthlySpending
from finance_core.models import Account, AccountType, BalanceSnapshot, Transaction, TxnKind
from finance_core.networth import latest_snapshots
from finance_core.payroll import PayrollConfig
from finance_core.suggestions import Inputs, Suggestion, build, for_children
from finance_core.tax import TaxYear, choose_year, filing_status_for_year, k401_employee_limit
from finance_core.tax import marginal_rate as tax_marginal

ZERO = Decimal(0)
PAYCHECKS = {
    PayFrequency.WEEKLY: 52,
    PayFrequency.BIWEEKLY: 26,
    PayFrequency.SEMIMONTHLY: 24,
    PayFrequency.MONTHLY: 12,
}


@dataclass(frozen=True)
class LimitTracker:
    name: str
    used: Decimal
    planned: Decimal  # still to come this year
    limit: Decimal
    deadline: str


@dataclass(frozen=True)
class PlannerData:
    today: date
    goals: tuple[Goal, ...]
    set_aside: Decimal
    set_aside_accounts: tuple[str, ...]
    trackers: tuple[LimitTracker, ...]
    suggestions: tuple[Suggestion, ...]
    states: Mapping[str, Any] = field(default_factory=dict)  # id -> {"state", "date"}
    month_take_home: Decimal = ZERO
    enough_note: str = ""


def build_planner(
    *,
    today: date,
    accounts: Sequence[Account],
    balances: Sequence[BalanceSnapshot],
    posted: Sequence[Transaction],
    year_flows: Sequence[MonthlyCashFlow],
    flows: Sequence[MonthlyCashFlow],
    spending: Mapping[Month, MonthlySpending],
    payroll: Sequence[PayrollConfig],
    profile: Mapping[str, Any],
    tax_years: Mapping[int, TaxYear],
    positions: Sequence[Position],
    to_review: int,
    goals_raw: Sequence[Mapping[str, Any]],
    states: Mapping[str, Any],
    monthly_spending: Decimal,
    savings_apy: Decimal,
    now: Any,
    investment_txns: Sequence[Any] = (),
    ira_from_bank: Sequence[Any] = (),
    take_home_month: Decimal | None = None,
) -> PlannerData:
    """``take_home_month``: take-home pay a month as every tab shows it (the snapshot works it
    out once); without it, the average of the last 6 complete months."""
    month = Month.of(today)
    latest = latest_snapshots(balances, now)
    savings = [a for a in accounts if a.type is AccountType.SAVINGS and not a.archived]
    checking = [a for a in accounts if a.type is AccountType.CHECKING and not a.archived]
    set_aside = sum((latest[a.id].current for a in savings if a.id in latest), ZERO)
    checking_cash = sum((latest[a.id].current for a in checking if a.id in latest), ZERO)

    goals = tuple(
        Goal(
            str(g.get("id", g.get("name"))),
            str(g.get("name", "Goal")),
            Decimal(str(g.get("saved") or 0)),
            Decimal(str(g["target"])) if str(g.get("target", "")).strip() else None,
            Decimal(str(g.get("monthly") or 0)),
            date.fromisoformat(g["date"]) if g.get("date") else None,
            int(g["whose"]) if str(g.get("whose", "")) in ("1", "2") else None,
        )
        for g in goals_raw
    )

    done_flows = [f for f in year_flows if f.month <= month]
    rest_flows = [f for f in year_flows if f.month > month]
    k401_so_far = sum((f.payroll_employee - f.payroll_hsa for f in done_flows), ZERO)
    k401_rest = sum((f.payroll_employee - f.payroll_hsa for f in rest_flows), ZERO)
    hsa_so_far = sum((f.payroll_hsa for f in done_flows), ZERO)
    hsa_rest = sum((f.payroll_hsa for f in rest_flows), ZERO)
    by_id = {a.id: a for a in accounts}
    ira = sum(
        (
            t.amount
            for t in posted
            if t.posted.year == today.year
            and t.amount > 0
            and t.kind is TxnKind.INVESTMENT_CONTRIBUTION
            and by_id.get(t.account_id) is not None
            and by_id[t.account_id].type is AccountType.RETIREMENT
            and "401" not in by_id[t.account_id].name
        ),
        ZERO,
    )
    # IRA contributions as Plaid reports them: deposits inside the IRA account itself.
    from finance_core.invested import CONTRIBUTION_SUBTYPES
    from pyggy.viewmodels.whatif import account_of

    ira += sum(
        (
            abs(t.amount)
            for t in investment_txns
            if t.date.year == today.year
            and (t.subtype or "").lower() in CONTRIBUTION_SUBTYPES
            and by_id.get(t.account_id) is not None
            and by_id[t.account_id].type is AccountType.RETIREMENT
            and account_of(by_id[t.account_id]) == "ira"
            and by_id[t.account_id].tax_treatment.value in ("roth", "tax_deferred")
        ),
        ZERO,
    )
    # A transfer from the bank for exactly the IRA limit (finance_core.invested.ira_from_bank):
    # the IRA's own records often start later than that. The larger of the two, never both.
    ira = max(ira, sum((t.amount for t in ira_from_bank if t.for_year == today.year), ZERO))

    ty = choose_year(tax_years, today.year).tax_year if tax_years else None
    birth = profile.get("birth_year")
    age = today.year - int(birth) if birth else 40
    partner = profile.get("partner") if isinstance(profile.get("partner"), dict) else None
    married = (
        date.fromisoformat(partner["marriage_date"])
        if partner and partner.get("marriage_date")
        else None
    )
    status = filing_status_for_year(today.year, married_on=married)
    gross = Decimal(str(profile.get("gross_income") or 0))
    if partner and married and partner.get("gross_income"):
        gross += Decimal(str(partner["gross_income"]))
    marginal = Decimal("0.22")
    if ty is not None:
        taxable = max(ZERO, gross - ty.standard_deduction[status] - k401_so_far - k401_rest)
        marginal = tax_marginal(taxable, status, ty)

    mine = next((p for p in payroll if p.owner.value == "person1"), None)
    k401_limit = k401_employee_limit(ty, age) if ty else ZERO
    trackers = []
    if ty is not None:
        trackers.append(LimitTracker("401(k)", k401_so_far, k401_rest, k401_limit, "Dec 31"))
        trackers.append(
            LimitTracker(
                "IRA",
                ira,
                ZERO,
                ty.ira_limit + (ty.ira_catch_up_50 if age >= 50 else ZERO),
                f"Apr 15, {today.year + 1}",
            )
        )
        trackers.append(
            LimitTracker(
                "HSA, self-only",
                hsa_so_far,
                hsa_rest,
                ty.hsa_self_only + (ty.hsa_catch_up_55 if age >= 55 else ZERO),
                f"Apr 15, {today.year + 1}",
            )
        )

    recent = [f for f in flows if f.month < month][-6:]
    take_home = (sum((f.take_home for f in recent), ZERO) / len(recent)) if recent else ZERO
    if take_home_month is not None:
        take_home = take_home_month
    losses = sorted(
        (
            (p.name, -(p.gain or ZERO))
            for p in positions
            if p.account.tax_treatment.value == "taxable" and p.gain is not None and p.gain < 0
        ),
        key=lambda x: x[1],
        reverse=True,
    )
    history = [spending[m] for m in sorted(spending) if m < month]
    creep = []
    if len(history) >= 9:
        base, last3 = history[-9:-3], history[-3:]
        for name in {c for m in last3 for c in m.by_category}:
            typical = sorted(m.by_category.get(name, ZERO) for m in base)[len(base) // 2]
            overs = [m.by_category.get(name, ZERO) - typical for m in last3]
            if typical > 0 and all(o > typical * Decimal("0.1") for o in overs):
                creep.append((name, sum(overs, ZERO) / 3))
    inputs = Inputs(
        today=today,
        month_take_home=take_home,
        marginal_rate=marginal,
        employee_401k_year=k401_so_far,
        employee_401k_planned_rest=k401_rest,
        k401_limit=k401_limit,
        match_rate=mine.match_rate if mine else ZERO,
        match_cap_pct=mine.match_cap_pct if mine else ZERO,
        gross_per_paycheck=mine.gross_per_paycheck if mine else ZERO,
        employee_per_paycheck=(mine.employee_pretax + mine.employee_roth) if mine else ZERO,
        paychecks_per_year=PAYCHECKS.get(mine.frequency, 24) if mine else 24,
        ira_limit=ty.ira_limit if ty else ZERO,
        ira_contributed_year=ira,
        hsa_limit=ty.hsa_self_only if ty and (hsa_so_far or hsa_rest) else ZERO,
        hsa_year=hsa_so_far + hsa_rest,
        checking_cash=checking_cash,
        savings_cash=set_aside,
        monthly_spending=monthly_spending,
        savings_rate_assumed=savings_apy,
        losses=losses[:3],
        over_budget_3_months=creep,
        to_review=to_review,
    )
    return PlannerData(
        today,
        goals,
        set_aside,
        tuple(a.name for a in savings),
        tuple(trackers),
        tuple(build(inputs))
        + tuple(
            for_children(
                has_kids=profile.get("has_kids") == "Yes",
                college_share=profile.get("college_share"),
                plan=profile.get("plan_529") if isinstance(profile.get("plan_529"), dict) else None,
                emergency_months=profile.get("emergency_months"),
                state=str(profile.get("state") or ""),
                rules=_state_529_rules(),
            )
        ),
        dict(states),
        take_home,
    )


def _state_529_rules() -> dict[str, Any]:
    import json
    from importlib import resources

    path = resources.files("pyggy.reference_data") / "education" / "state_529.json"
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data
