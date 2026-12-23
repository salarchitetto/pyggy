"""The assistant's lookups: a fixed set of read-only views of the snapshot the tabs show, and one
what-if tool. No free database access, and nothing that changes anything.

Every lookup reads the ``AppSnapshot`` the window is showing, so the assistant follows the
Together / person switch and its figures match the tabs. ``propose_budget`` only describes a
change; the window shows it with "Change it" and "Not now", and nothing changes before that.

Money is returned as ``Decimal``; shares, percentages, counts and years are plain numbers.
Account numbers and masks are never returned. Each result names its tab ("tab": "Finances") so
the answer can link back to it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from decimal import Decimal, InvalidOperation
from typing import Any

from finance_core.dates import Month
from finance_core.retirement import month_to_date
from finance_core.whatif import WhatIf
from pyggy.assistant.clients import ToolSpec
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.whatif import Card, CompareCard, Plan, build_card, build_compare

ZERO = Decimal(0)
MAX_ROWS = 50


@dataclass(frozen=True)
class Context:
    snapshot: Any  # AppSnapshot
    plan: Plan | None = None  # what Retirement and When to quit are showing
    gains_tax: Callable[[Decimal], Decimal] | None = None

    @property
    def view(self) -> str:
        s = self.snapshot
        if s.person is None:
            return "Together" if s.two_people else ""
        return fmt.first_names(s.profile)[s.person]


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    run: Callable[[Context, Mapping[str, Any]], dict[str, Any]]
    label: str  # "Looked at your holdings"
    reads_purchases: bool = False


def _schema(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def _opt(kind: str, description: str) -> dict[str, Any]:
    return {"type": [kind, "null"], "description": description}


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _owner(snap: Any, account: Any) -> str:
    if not snap.two_people:
        return ""
    value = account.owner.value
    names = fmt.first_names(snap.profile)
    if value in ("joint", "other"):
        return {"joint": "joint", "other": "someone else"}[value]
    return names[2 if value == "person2" else 1]


# -- lookups --------------------------------------------------------------------------------
def overview(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    out: dict[str, Any] = {
        "tab": "Finances",
        "as_of": s.generated_at.date().isoformat(),
        "net_worth": s.net_worth.total,
        "assets": s.net_worth.assets,
        "owed": s.net_worth.liabilities,
        "cash_available": s.runway.liquid_cash,
        "typical_monthly_spending": s.runway.monthly_spending,
    }
    f = s.finances
    if f is not None:
        out["this_month"] = {
            "month": str(Month.of(f.today)),
            "spent": f.spent,
            "budget": f.budget,
            "left_to_spend": f.budget - f.spent,
            "on_pace_for_est": f.pace.projected,
            "net_worth_change_since_last_month_end": f.net_worth_change,
        }
    if s.two_people and s.person is not None:
        out["share_of_joint_accounts_pct"] = float(s.joint_share * 100)
    return out


def spending(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    months = list(s.money.months) if s.money else []
    if not months:
        return {"tab": "Where it went", "error": "No spending recorded yet."}
    wanted = str(args.get("month") or "")
    m = next((x for x in months if str(x.month) == wanted), months[-1]) if wanted else months[-1]
    cats = sorted(m.by_category.items(), key=lambda kv: kv[1], reverse=True)
    budgets = {c.category: c.budget for c in (s.finances.categories if s.finances else ())}
    return {
        "tab": "Where it went",
        "month": str(m.month),
        "partial_month": m is months[-1],
        "take_home": m.take_home,
        "spending": m.spending,
        "spending_before_paybacks": m.spending_before,
        "by_category": [{"category": k, "amount": v, "budget": budgets.get(k)} for k, v in cats],
        "months_available": [str(x.month) for x in months],
    }


def cash_flow(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    n = int(args.get("months") or 12)
    months = list(s.money.months)[-max(1, min(n, 36)) :] if s.money else []
    # Money in by month, as Finances and Retirement show it; left over as on Finances' table:
    # take-home less spending and what was invested from the bank (the 401(k) comes from pay).
    money_in = s.money_in or {}

    def kinds(m: Any) -> Mapping[str, Decimal]:
        return dict(money_in.get(m.month, {}))

    def from_bank(m: Any) -> Decimal:
        return sum((v for k, v in kinds(m).items() if k not in ("401(k)", "Employer match")), ZERO)

    return {
        "tab": "Finances",
        "months": [
            {
                "month": str(m.month),
                "take_home": m.take_home,
                "spending": m.spending,
                "invested_with_match": sum(kinds(m).values(), ZERO),
                "invested_from_the_bank": from_bank(m),
                "left_over": m.take_home - m.spending - from_bank(m),
            }
            for m in months
        ],
        "note": "The last month is still in progress." if months else "No months recorded yet.",
    }


def accounts(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    return {
        "tab": "Accounts",
        "accounts": [
            {
                "name": r.account.name,
                "type": r.type_label,
                "whose": _owner(s, r.account),
                "balance": r.balance,
                "as_of": r.balance_as_of.date().isoformat() if r.balance_as_of else None,
                "counted_in_net_worth": r.counted_in_net_worth,
            }
            for r in s.accounts
            if not r.account.archived
        ],
    }


def holdings(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    positions = list(s.holdings.positions) if s.holdings else []
    total = sum((p.value for p in positions), ZERO)
    return {
        "tab": "Investments",
        "total": total,
        "holdings": [
            {
                "symbol": p.security.ticker or "",
                "name": p.name,
                "account": p.account.name,
                "whose": _owner(s, p.account),
                "shares": float(p.shares),
                "price": p.price,
                "price_date": p.price_as_of.date().isoformat() if p.price_as_of else None,
                "value": p.value,
                "cost": p.cost,
                "gain": p.gain,
                "share_of_total_pct": round(float(p.value / total * 100), 1) if total else 0.0,
            }
            for p in sorted(positions, key=lambda p: p.value, reverse=True)
        ],
    }


def goals(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    if s.planner is None:
        return {"tab": "Goals", "goals": []}
    today = s.planner.today
    names = fmt.first_names(s.profile)
    return {
        "tab": "Goals",
        "goals": [
            {
                "name": g.name,
                "whose": names.get(g.whose, "") if g.whose else ("both" if s.two_people else ""),
                "saved": g.saved,
                "target": g.target,
                "monthly": g.monthly,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "done": g.done,
                "on_track": g.on_track(today),
                "finish_est": f.isoformat() if (f := g.finish(today)) else None,
            }
            for g in s.planner.goals
        ],
    }


def find_transactions(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    text = str(args.get("text") or "").casefold()
    month = str(args.get("month") or "")
    category = str(args.get("category") or "").casefold()
    limit = max(1, min(int(args.get("limit") or 20), MAX_ROWS))
    rows = []
    for r in s.transactions:
        t = r.txn
        if month and str(Month.of(t.posted)) != month:
            continue
        if category and (t.category or "").casefold() != category:
            continue
        if text and text not in f"{t.merchant} {t.description}".casefold():
            continue
        rows.append(
            {
                "date": t.posted.isoformat(),
                "merchant": t.merchant or t.description.title(),
                "amount": t.amount,
                "category": t.category or r.kind_label,
                "account": r.account_name,
                "pending": t.pending,
            }
        )
        if len(rows) >= limit:
            break
    return {"tab": "Where it went", "transactions": rows, "shown": len(rows)}


def retirement(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    r = s.retirement
    if r is None:
        return {"tab": "Retirement", "error": "Retirement needs investments or answers first."}
    plan = ctx.plan or Plan.default(r)
    g = _dec(args.get("growth_pct"))
    changed = dc_replace(
        plan,
        spending=_dec(args.get("yearly_spending")) or plan.spending,
        growth=g / 100 if g is not None else plan.growth,
    )
    more = _dec(args.get("extra_monthly")) or ZERO
    base, what = plan.outlook(r), changed.outlook(r, more=more)

    def when(o: Any) -> str | None:
        return month_to_date(r.today, o.reach_mid).isoformat() if o.reach_mid is not None else None

    return {
        "tab": "Retirement",
        "invested": r.invested,
        "today_plan": {
            "monthly": plan.monthly,
            "yearly_spending": plan.spending,
            "growth_pct": float(plan.growth * 100),
            "enough": base.enough,
            "when_to_quit_est": when(base),
        },
        "with_changes": {
            "monthly": plan.monthly + more,
            "yearly_spending": changed.spending,
            "growth_pct": float(changed.growth * 100),
            "enough": what.enough,
            "when_to_quit_est": when(what),
        },
    }


def whatif_from(args: Mapping[str, Any]) -> WhatIf:
    share = _dec(args.get("sell_share_pct"))
    sell = str(args.get("sell") or "").upper()
    share_frac = (Decimal(1) if sell else ZERO) if share is None else share / 100
    return WhatIf(
        market_move=(_dec(args.get("market_move_pct")) or ZERO) / 100,
        sell=sell,
        sell_share=share_frac,
        buy=str(args.get("buy") or "").upper(),
        more_monthly=_dec(args.get("more_monthly")) or ZERO,
        years=max(1, min(int(args.get("years") or 10), 40)),
        sell_after_move=str(args.get("sell_when") or "after") != "before",
    )


def card_data(card: Card) -> dict[str, Any]:
    def cell(kind: str, v: Any) -> Any:
        if v is None:
            return None
        if kind == "share":
            return {"company": v[0], "share_pct": round(float(v[1] * 100), 1)}
        if kind == "date":
            return v.isoformat()
        return v

    res = card.result
    return {
        "title": card.title,
        "rows": [
            {"row": r.label, "now": cell(r.kind, r.now), "after": cell(r.kind, r.after)}
            for r in card.rows
        ],
        "tax_basis": res.tax_basis if res.sold else None,
        "when_to_quit_if_bought_fell_by_half": (
            card.quit_if_fell_by_half.isoformat() if card.quit_if_fell_by_half else None
        ),
        "investments_if_bought_fell_by_half": res.after_if_fell_by_half if res.bought else None,
        "years": card.whatif.years,
        "investments_at_the_end_todays_money": {
            "keep": card.keep_path.end,
            "after": card.after_path.end,
        },
        "notes": list(card.notes),
        "growth_used_pct": float(card.growth * 100),
        "footer": card.footer,
    }


def compare_data(c: CompareCard) -> dict[str, Any]:
    level = c.comparison.level_growth
    return {
        "keep_end": c.comparison.keep.end,
        "switch_end": c.comparison.switch.end,
        "switch_ahead_by": c.comparison.ahead,
        "years": c.years,
        "new_holding_growth_pct": float(c.new_growth * 100),
        "growth_where_level_pct": float(level * 100) if level is not None else None,
    }


def what_if(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    w = whatif_from(args)
    card = build_card(s, w, ctx.plan, ctx.gains_tax)
    if card is None:
        return {"tab": "Retirement", "error": "There are no investments to run a what-if on."}
    out: dict[str, Any] = {"tab": "Retirement", **card_data(card)}
    comp = build_compare(s, w, None, ctx.plan, ctx.gains_tax)
    if comp is not None:
        out["compare"] = compare_data(comp)
    return out


def propose_budget(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    """Describe a budget change for the person to accept; nothing changes here."""
    s = ctx.snapshot
    category = str(args.get("category") or "")
    new = _dec(args.get("monthly_budget"))
    current = {c.category: c for c in (s.finances.categories if s.finances else ())}
    if category not in current or new is None or new < 0:
        return {"tab": "This month", "error": "That isn't a category with a budget, or an amount."}
    return {
        "tab": "This month",
        "proposal": {
            "kind": "budget",
            "category": category,
            "old": current[category].budget,
            "new": new,
        },
        "note": "Shown with Change it and Not now. Nothing changes until the person says so.",
    }


# -- the tool list --------------------------------------------------------------------------
TOOLS: tuple[Tool, ...] = (
    Tool(
        ToolSpec(
            "overview",
            "Net worth, what's owed, cash, and this month's spending against budget. Start here.",
            _schema({}),
        ),
        overview,
        "your overview",
    ),
    Tool(
        ToolSpec(
            "spending",
            "Spending by category for one month (after paybacks), with budgets and take-home.",
            _schema({"month": _opt("string", "YYYY-MM; null for this month.")}),
        ),
        spending,
        "spending by category",
    ),
    Tool(
        ToolSpec(
            "cash_flow",
            "Take-home, spending, investing and what was left, month by month.",
            _schema({"months": _opt("integer", "How many recent months (default 12, max 36).")}),
        ),
        cash_flow,
        "month by month",
    ),
    Tool(
        ToolSpec("accounts", "Every account with its balance, type and whose it is.", _schema({})),
        accounts,
        "your accounts",
    ),
    Tool(
        ToolSpec(
            "holdings",
            "Investments: each holding with shares, latest saved price and its date, value, "
            "cost and gain, and its share of the total.",
            _schema({}),
        ),
        holdings,
        "your holdings",
    ),
    Tool(
        ToolSpec("goals", "Savings goals and whether each is on track.", _schema({})),
        goals,
        "your goals",
    ),
    Tool(
        ToolSpec(
            "find_transactions",
            "Find single purchases and other transactions, newest first.",
            _schema(
                {
                    "text": _opt("string", "Merchant or description contains this."),
                    "month": _opt("string", "YYYY-MM."),
                    "category": _opt("string", "Exact category name."),
                    "limit": _opt("integer", "At most 50; default 20."),
                }
            ),
        ),
        find_transactions,
        "single purchases",
        reads_purchases=True,
    ),
    Tool(
        ToolSpec(
            "retirement",
            "Retirement and When to quit, est.: 'enough' and the date it's reached, on today's "
            "plan and with changes to monthly investing, yearly spending or growth.",
            _schema(
                {
                    "extra_monthly": _opt("number", "Dollars more (or less, negative) a month."),
                    "yearly_spending": _opt("number", "Retirement spending a year."),
                    "growth_pct": _opt("number", "Yearly growth before inflation, e.g. 7."),
                }
            ),
        ),
        retirement,
        "Retirement",
    ),
    Tool(
        ToolSpec(
            "what_if",
            "The what-if for anything about markets, selling, buying or investing more. Pyggy "
            "works out investments, the fund sold, the one bought, tax on the sale, most in one "
            "company, net worth, 'enough' and the When to quit date, before and after, plus "
            "keep-or-switch over the years. Whatever is bought grows at the default rate, and "
            "the result also gives 'if it fell by half'. If the question doesn't say whether "
            "the sale is before or after a market move, ask once; use 'after' until told.",
            _schema(
                {
                    "market_move_pct": _opt(
                        "number",
                        "Stocks move this much: negative for a fall (-20), positive for a rise.",
                    ),
                    "sell": _opt("string", "Ticker of the fund to sell, e.g. VTI."),
                    "sell_share_pct": _opt("number", "How much of it to sell, 0 to 100."),
                    "buy": _opt("string", "Ticker to buy with the money; null keeps it as cash."),
                    "more_monthly": _opt("number", "Dollars more invested each month."),
                    "years": _opt("integer", "Years to look ahead (default 10)."),
                    "sell_when": {
                        "type": ["string", "null"],
                        "enum": ["before", "after", None],
                        "description": "Sell before or after the market move.",
                    },
                }
            ),
        ),
        what_if,
        "a what-if",
    ),
    Tool(
        ToolSpec(
            "propose_budget",
            "Suggest a new monthly budget for one category. The person sees the old and new "
            "value and decides; nothing changes until they do.",
            _schema({"category": {"type": "string"}, "monthly_budget": {"type": "number"}}),
        ),
        propose_budget,
        "a budget change",
    ),
)
BY_NAME = {t.spec.name: t for t in TOOLS}


def tools_for_settings(single_purchases: bool) -> Sequence[Tool]:
    """'What it can read': single purchases can be turned off in Settings."""
    return tuple(t for t in TOOLS if single_purchases or not t.reads_purchases)
