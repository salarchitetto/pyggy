"""The assistant's lookups: read-only views of the same snapshot the tabs show.

Every lookup reads the ``AppSnapshot`` the window is showing, so the assistant follows the
Together / person switch and its figures match the tabs exactly. Nothing here writes, moves
money or reaches a broker; there is no tool that could.

Money is returned as ``Decimal`` (so the cloud redactor can round it); shares, percentages,
counts and years are plain numbers. Account numbers and masks are never returned.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from finance_core.dates import Month
from finance_core.scenario import Holding, Trade, run_scenario
from pyggy.assistant.clients import ToolSpec
from pyggy.viewmodels import format as fmt

ZERO = Decimal(0)
MAX_ROWS = 50


@dataclass(frozen=True)
class Context:
    snapshot: Any  # AppSnapshot
    gains_tax: Callable[[Decimal], Decimal] | None = None  # long-term gains -> tax


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    run: Callable[[Context, Mapping[str, Any]], dict[str, Any]]
    label: str  # "Looked at: …" under an answer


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


def _view(snap: Any) -> str:
    if snap.person is None:
        return "Together" if snap.two_people else "Everything"
    return fmt.first_names(snap.profile)[snap.person]


def _owner(snap: Any, account: Any) -> str:
    if not snap.two_people:
        return ""
    value = account.owner.value
    names = fmt.first_names(snap.profile)
    return "joint" if value == "joint" else names[2 if value == "person2" else 1]


# -- lookups --------------------------------------------------------------------------------
def overview(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    out: dict[str, Any] = {
        "view": _view(s),
        "as_of": s.generated_at.date().isoformat(),
        "net_worth": s.net_worth.total,
        "assets": s.net_worth.assets,
        "owed": s.net_worth.liabilities,
        "by_tax_treatment": {k.value: v for k, v in s.net_worth.by_tax_treatment.items()},
        "cash_available": s.runway.liquid_cash,
        "typical_monthly_spending": s.runway.monthly_spending,
    }
    f = s.finances
    if f is not None:
        out["this_month"] = {
            "month": str(Month.of(f.today)),
            "spent": f.spent,
            "budget": f.budget,
            "on_pace_for_est": f.pace.projected,
            "net_worth_change_since_last_month_end": f.net_worth_change,
        }
    if s.two_people and s.person is not None:
        out["share_of_joint_accounts"] = float(s.joint_share)
    return out


def spending(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    months = list(s.money.months) if s.money else []
    if not months:
        return {"error": "No spending recorded yet."}
    wanted = str(args.get("month") or "")
    m = next((x for x in months if str(x.month) == wanted), months[-1]) if wanted else months[-1]
    cats = sorted(m.by_category.items(), key=lambda kv: kv[1], reverse=True)
    return {
        "view": _view(s),
        "month": str(m.month),
        "partial_month": m is months[-1],
        "take_home": m.take_home,
        "spending": m.spending,
        "spending_before_paybacks": m.spending_before,
        "by_category": [{"category": k, "amount": v} for k, v in cats],
        "months_available": [str(x.month) for x in months],
    }


def cash_flow(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    n = int(args.get("months") or 12)
    months = list(s.money.months)[-max(1, min(n, 36)) :] if s.money else []
    return {
        "view": _view(s),
        "months": [
            {
                "month": str(m.month),
                "take_home": m.take_home,
                "spending": m.spending,
                "invested_with_match": m.invested,
                "left_over": m.take_home - m.spending,
            }
            for m in months
        ],
        "note": "The last month is still in progress." if months else "No months recorded yet.",
    }


def accounts(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    return {
        "view": _view(s),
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


def _positions(snap: Any) -> list[Any]:
    return list(snap.holdings.positions) if snap.holdings else []


def holdings(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    positions = _positions(s)
    total = sum((p.value for p in positions), ZERO)
    return {
        "view": _view(s),
        "total": total,
        "holdings": [
            {
                "symbol": p.security.ticker or "",
                "name": p.name,
                "account": p.account.name,
                "account_kind": p.account.tax_treatment.value,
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
        "note": "Prices are Pyggy's latest saved prices, with their dates.",
    }


def goals(ctx: Context, _args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    if s.planner is None:
        return {"goals": []}
    today = s.planner.today
    names = fmt.first_names(s.profile)
    return {
        "view": _view(s),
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
    return {"view": _view(s), "transactions": rows, "shown": len(rows), "limit": limit}


def _reach(snap: Any, months: int | None) -> dict[str, Any]:
    if months is None:
        return {"year": None, "age": None}
    from finance_core.retirement import month_to_date

    when = month_to_date(snap.retirement.today, months)
    age = snap.retirement.age
    return {"year": when.year, "age": (age + months // 12) if age is not None else None}


def _outlook(
    snap: Any, invested: Decimal, monthly: Decimal, spending: Decimal, growth: Decimal
) -> Any:
    r = replace(snap.retirement, invested=invested)
    return r.outlook(growth, monthly, spending)


def retirement(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    r = s.retirement
    if r is None:
        return {"error": "Retirement needs investments or answers first."}
    monthly = r.monthly_default + (_dec(args.get("extra_monthly")) or ZERO)
    spend = _dec(args.get("yearly_spending")) or r.spending_default
    growth_pct = _dec(args.get("growth_pct"))
    growth = growth_pct / 100 if growth_pct is not None else r.growth_default
    base = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
    what_if = _outlook(s, r.invested, monthly, spend, growth)
    return {
        "view": _view(s),
        "invested": r.invested,
        "enough": what_if.enough,
        "today_plan": {
            "monthly": r.monthly_default,
            "yearly_spending": r.spending_default,
            "growth_pct": float(r.growth_default * 100),
            "reach_est": _reach(s, base.reach_mid),
        },
        "with_changes": {
            "monthly": monthly,
            "yearly_spending": spend,
            "growth_pct": float(growth * 100),
            "reach_est": _reach(s, what_if.reach_mid),
            "reach_if_5pct_est": _reach(s, what_if.reach_low),
            "reach_if_9pct_est": _reach(s, what_if.reach_high),
        },
        "note": "Retirement tab's plan, before any ticks on that tab. Estimates.",
    }


def scenario(ctx: Context, args: Mapping[str, Any]) -> dict[str, Any]:
    s = ctx.snapshot
    positions = [
        p
        for p in _positions(s)
        if p.account.tax_treatment.value != "education" and p.account.include_in_net_worth
    ]
    if not positions:
        return {"error": "No investments to run a scenario on."}
    held = [
        Holding(
            (p.security.ticker or p.name).upper(),
            p.name,
            p.value,
            p.cost,
            p.account.tax_treatment.value == "taxable",
            p.account.name,
        )
        for p in positions
    ]
    trades = []
    for t in args.get("trades") or []:
        action = str(t.get("action") or "").lower()
        if action not in ("sell", "buy") or not t.get("symbol"):
            continue
        frac = _dec(t.get("fraction"))
        trades.append(Trade(action, str(t["symbol"]), _dec(t.get("amount")), frac))
    move = (_dec(args.get("market_move_pct")) or ZERO) / 100
    moves = {
        str(m["symbol"]): (_dec(m.get("pct")) or ZERO) / 100
        for m in args.get("moves") or []
        if m.get("symbol")
    }
    res = run_scenario(held, trades, move, moves, ctx.gains_tax)

    def lines(rows: Sequence[Any]) -> list[dict[str, Any]]:
        return [
            {
                "symbol": x.symbol,
                "name": x.name,
                "value": x.value,
                "share_pct": round(float(x.share * 100), 1),
            }
            for x in rows[:10]
        ]

    out: dict[str, Any] = {
        "view": _view(s),
        "before_total": res.before_total,
        "after_total": res.after_total,
        "change": res.change,
        "sold": res.sold,
        "bought": res.bought,
        "gain_realised": res.gain_realised,
        "tax_on_sale_est": res.tax,
        "tax_basis": res.tax_basis,
        "cash_left_from_sale": res.cash_left,
        "largest_before": lines([res.largest_before] if res.largest_before else []),
        "largest_after": lines([res.largest_after] if res.largest_after else []),
        "before": lines(res.before),
        "after": lines(res.after),
        "notes": list(res.notes),
        "prices": "Pyggy's latest saved prices; moves are the ones you gave, not forecasts.",
    }
    r = s.retirement
    if r is not None:
        base = r.outlook(r.growth_default, r.monthly_default, r.spending_default)
        after = _outlook(
            s, r.invested + res.change, r.monthly_default, r.spending_default, r.growth_default
        )
        out["retirement_reach_est"] = {
            "before": _reach(s, base.reach_mid),
            "after": _reach(s, after.reach_mid),
        }
    return out


# -- the tool list --------------------------------------------------------------------------
_TRADE = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["sell", "buy"]},
        "symbol": {"type": "string", "description": "Ticker, e.g. VTI or TSLA."},
        "amount": _opt("number", "Dollars. For a buy, required. For a sell, instead of fraction."),
        "fraction": _opt("number", "Sell only: share of the holding, 1 = all of it."),
    },
    "required": ["action", "symbol", "amount", "fraction"],
    "additionalProperties": False,
}
_MOVE = {
    "type": "object",
    "properties": {"symbol": {"type": "string"}, "pct": {"type": "number"}},
    "required": ["symbol", "pct"],
    "additionalProperties": False,
}

TOOLS: tuple[Tool, ...] = (
    Tool(
        ToolSpec(
            "overview",
            "Net worth, what's owed, cash, this month's spending against budget, and which view "
            "(Together or one person) is showing. Start here.",
            _schema({}),
        ),
        overview,
        "overview",
    ),
    Tool(
        ToolSpec(
            "spending",
            "Spending by category for one month (after paybacks), with take-home pay.",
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
        "cash flow",
    ),
    Tool(
        ToolSpec("accounts", "Every account with its balance, type and whose it is.", _schema({})),
        accounts,
        "accounts",
    ),
    Tool(
        ToolSpec(
            "holdings",
            "Investments: each holding with shares, latest saved price and its date, value, cost "
            "and gain, and its share of the total.",
            _schema({}),
        ),
        holdings,
        "holdings",
    ),
    Tool(
        ToolSpec("goals", "Savings goals and whether each is on track.", _schema({})),
        goals,
        "goals",
    ),
    Tool(
        ToolSpec(
            "find_transactions",
            "Find purchases and other transactions, newest first.",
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
        "transactions",
    ),
    Tool(
        ToolSpec(
            "retirement",
            "When investments reach 'enough' to retire, est., on today's plan and with changes: "
            "more or less invested each month, different yearly spending, different growth.",
            _schema(
                {
                    "extra_monthly": _opt("number", "Dollars more (or less, negative) each month."),
                    "yearly_spending": _opt(
                        "number", "Retirement spending a year, today's dollars."
                    ),
                    "growth_pct": _opt("number", "Yearly growth before inflation, e.g. 7."),
                }
            ),
        ),
        retirement,
        "retirement",
    ),
    Tool(
        ToolSpec(
            "scenario",
            "What-if on investments: sell and buy holdings, and let the market or single "
            "holdings move by given percentages. Returns holdings before and after, tax on the "
            "sale (est.), concentration, and the retirement date before and after. Buys are paid "
            "from the sales. Use this for any 'what if I sold X for Y' or 'if the market drops' "
            "question instead of doing the maths yourself.",
            _schema(
                {
                    "trades": {"type": "array", "items": _TRADE},
                    "market_move_pct": _opt("number", "Every holding moves this much, e.g. -20."),
                    "moves": {
                        "type": "array",
                        "items": _MOVE,
                        "description": "Single holdings that move differently, by symbol.",
                    },
                }
            ),
        ),
        scenario,
        "a scenario",
    ),
)
BY_NAME = {t.spec.name: t for t in TOOLS}


def gains_tax_for(
    profile: Mapping[str, Any], tax_years: Mapping[int, Any], year: int
) -> Callable[[Decimal], Decimal] | None:
    """Long-term gains tax stacked on the person's pay, when filing status and pay are known."""
    from finance_core.tax import FilingStatus, choose_year, ltcg_tax

    filing = {
        "Single": "single",
        "Married, filing jointly": "mfj",
        "Married, filing separately": "mfs",
        "Head of household": "hoh",
    }.get(str(profile.get("filing_status") or ""))
    gross = _dec(profile.get("gross_income"))
    if not filing or not gross or not tax_years:
        return None
    ty = choose_year(tax_years, year).tax_year
    status = FilingStatus(filing)
    ordinary = max(ZERO, gross - ty.standard_deduction[status])
    return lambda gain: ltcg_tax(ordinary, gain, status, ty)


def today_of(snapshot: Any) -> date:
    today: date = snapshot.generated_at.astimezone().date()
    return today
