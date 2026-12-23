"""The what-if card: Pyggy's figures for a scenario, ready to show (canvas "Scenario card").

Feeds ``finance_core.whatif`` from the snapshot the window shows, and works out net worth,
"enough" and the When to quit date with ``RetirementData.outlook`` (the code Retirement and
When to quit use), with the same plan values and ticks, so with nothing changed every figure is
today's and the dates are the tabs' dates.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any

from finance_core import whatif as wi
from finance_core.retirement import month_to_date

ZERO = Decimal(0)
BOND_WORDS = re.compile(r"bond|treasur|stable value|money market|fixed income", re.IGNORECASE)


@dataclass(frozen=True)
class Plan:
    """The plan Retirement and When to quit are showing (sliders and ticks)."""

    growth: Decimal
    monthly: Decimal
    spending: Decimal
    invest_freed: bool = False
    partner_monthly: Decimal = ZERO

    @classmethod
    def default(cls, r: Any) -> Plan:
        return cls(r.growth_default, r.monthly_default, r.spending_default)

    def outlook(self, r: Any, invested: Decimal | None = None, more: Decimal = ZERO) -> Any:
        rr = r if invested is None else replace(r, invested=invested)
        return rr.outlook(
            self.growth,
            self.monthly + more,
            self.spending,
            invest_freed=self.invest_freed,
            partner_monthly=self.partner_monthly,
        )


@dataclass(frozen=True)
class Row:
    label: str
    now: Any  # Decimal (money), a share, a date or None
    after: Any
    kind: str = "money"  # money, share, date, text


@dataclass(frozen=True)
class Card:
    title: str
    whatif: wi.WhatIf
    result: wi.Result
    rows: tuple[Row, ...]
    quit_now: date | None
    quit_after: date | None
    quit_if_fell_by_half: date | None
    keep_path: wi.Path
    after_path: wi.Path
    growth: Decimal
    notes: tuple[str, ...]
    footer: str


def kind_of(security: Any) -> str:
    if security.is_cash_equivalent or security.type == "cash":
        return "cash"
    if security.type == "fixed_income" or BOND_WORDS.search(security.name or ""):
        return "bond"
    return "stock"


def account_of(account: Any) -> str:
    from pyggy.viewmodels.investing import _workplace_plan

    t = account.tax_treatment.value
    if t == "taxable":
        return "taxable"
    if _workplace_plan(account):
        return "workplace"
    if t in ("tax_deferred", "roth", "hsa"):
        return "ira"
    return "other"


def holdings_for(snapshot: Any) -> list[wi.Holding]:
    """The investments Retirement counts (529s and things left out of net worth aren't)."""
    positions = snapshot.holdings.positions if snapshot.holdings else ()
    return [
        wi.Holding(
            (p.security.ticker or p.security.id).upper(),
            p.name,
            p.value,
            p.cost,
            kind_of(p.security),
            account_of(p.account),
            p.security.type == "equity",
        )
        for p in positions
        if p.account.tax_treatment.value != "education" and p.account.include_in_net_worth
    ]


def build_card(
    snapshot: Any,
    w: wi.WhatIf,
    plan: Plan | None = None,
    gains_tax: Callable[[Decimal], Decimal] | None = None,
    names: Mapping[str, str] | None = None,
) -> Card | None:
    r = snapshot.retirement
    holdings = holdings_for(snapshot)
    if r is None or not holdings:
        return None
    plan = plan or Plan.default(r)
    held = {h.symbol: h for h in holdings}
    bought = held.get(w.buy.upper())
    w = replace(w, buy_is_company=bought.company if bought else w.buy_is_company)
    res = wi.run(holdings, w, gains_tax, buy_kind=bought.kind if bought else "")
    names = dict(names or {})
    buy_name = names.get(w.buy.upper()) or (bought.name if bought else w.buy.upper())

    base = plan.outlook(r)
    after = plan.outlook(r, r.invested + res.change, w.more_monthly)
    half = plan.outlook(
        r, r.invested + res.after_if_fell_by_half - res.total_before, w.more_monthly
    )

    def when(o: Any) -> date | None:
        return month_to_date(r.today, o.reach_mid) if o.reach_mid is not None else None

    nw = snapshot.net_worth.total
    rows = [Row("Investments", res.total_before, res.total_after)]
    if w.sell and w.sell_share:
        rows.append(Row(w.sell.upper(), res.value_of(w.sell, False), res.value_of(w.sell)))
        if res.bought:
            rows.append(Row(buy_name, res.value_of(w.buy, False), res.value_of(w.buy)))
        if res.kept_as_cash:
            rows.append(Row("Cash from the sale", ZERO, res.kept_as_cash))
        rows.append(Row("Tax on the sale", None, res.tax))
    b0, b1 = res.biggest_company_before, res.biggest_company_after
    if b0 or b1:
        rows.append(
            Row(
                "Most in one company",
                (b0[0], b0[1]) if b0 else None,
                (b1[0], b1[1]) if b1 else None,
                "share",
            )
        )
    rows += [
        Row("Net worth", nw, nw + res.change),
        Row("“Enough”", base.enough, after.enough),
        Row("When to quit", when(base), when(after), "date"),
    ]
    keep = wi.grow(res, plan.growth, r.inflation, plan.monthly, after=False)
    after_path = wi.grow(res, plan.growth, r.inflation, plan.monthly)
    footer = (
        f"Everything grows {plan.growth:.0%} a year, from Settings"
        + (f", {buy_name} included: Pyggy never guesses one company’s growth" if res.bought else "")
        + ". Nothing in Pyggy changes."
    )
    return Card(
        title=wi.title(w, buy_name),
        whatif=w,
        result=res,
        rows=tuple(rows),
        quit_now=when(base),
        quit_after=when(after),
        quit_if_fell_by_half=when(half) if res.bought else None,
        keep_path=keep,
        after_path=after_path,
        growth=plan.growth,
        notes=res.notes,
        footer=footer,
    )


@dataclass(frozen=True)
class CompareCard:
    title: str
    comparison: wi.Comparison
    new_growth: Decimal
    years: int
    market_move: Decimal
    buy_name: str
    keep_label: str


def build_compare(
    snapshot: Any,
    w: wi.WhatIf,
    new_growth: Decimal | None = None,
    plan: Plan | None = None,
    gains_tax: Callable[[Decimal], Decimal] | None = None,
) -> CompareCard | None:
    r = snapshot.retirement
    holdings = holdings_for(snapshot)
    if r is None or not holdings or not w.sell or not w.sell_share:
        return None
    plan = plan or Plan.default(r)
    g = plan.growth if new_growth is None else new_growth
    comp = wi.compare(holdings, w, plan.growth, r.inflation, plan.monthly, g, gains_tax)
    buy = w.buy.upper() or "cash"
    return CompareCard(
        title=f"Keep {w.sell.upper()} or switch to {buy}",
        comparison=comp,
        new_growth=g,
        years=w.years,
        market_move=w.market_move,
        buy_name=buy,
        keep_label=f"Keep {w.sell.upper()}",
    )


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
    try:
        gross = Decimal(str(profile.get("gross_income") or ""))
    except ArithmeticError:
        return None
    if not filing or not tax_years:
        return None
    ty = choose_year(tax_years, year).tax_year
    status = FilingStatus(filing)
    ordinary = max(ZERO, gross - ty.standard_deduction[status])
    return lambda gain: ltcg_tax(ordinary, gain, status, ty)
