"""What-ifs on investments: a market move, selling part of one fund, buying something with it,
investing more a month, over a number of years (canvas "Scenario card" and "Compare").

Pure Decimal maths, no I/O. The assistant picks the inputs; this works out every figure. The
retirement and When to quit dates are worked out by the caller with the same code those tabs
use (``RetirementData.outlook``), so the dates always match.

Rules from the design:
- A market move changes stocks, not bonds, stable value or cash.
- Selling after a fall means a smaller gain, so less tax. ``sell_after_move`` picks the order.
- Tax is due only on a gain in a taxable account; IRAs owe nothing now; a sale at a loss owes
  nothing. A fund inside a 401(k) is left out of the sale (the plan picks its own funds).
- Pyggy never guesses one company's growth: whatever is bought grows at the default rate unless
  the Compare slider says otherwise, and "if it fell by half" is always worked out too.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from finance_core.retirement import project

ZERO = Decimal(0)
CENT = Decimal("0.01")
FLAT_LTCG = Decimal("0.15")
CASH = "CASH"


@dataclass(frozen=True)
class Holding:
    symbol: str
    name: str
    value: Decimal
    cost: Decimal | None  # total paid; None when unknown
    kind: str  # "stock", "bond" (bonds and stable value) or "cash"
    account: str  # "taxable", "ira", "workplace" (401(k) and similar) or "other"
    company: bool = False  # one company's shares, not a fund


@dataclass(frozen=True)
class WhatIf:
    market_move: Decimal = ZERO  # -0.2 is a 20% fall
    sell: str = ""  # symbol to sell part of
    sell_share: Decimal = ZERO  # 0 to 1 of that holding (outside a 401(k))
    buy: str = ""  # symbol to buy with the money; "" keeps it as cash
    buy_is_company: bool = True  # an unknown symbol is taken to be one company's shares
    more_monthly: Decimal = ZERO
    years: int = 10
    sell_after_move: bool = True

    @property
    def changes_nothing(self) -> bool:
        return (
            self.market_move == 0
            and (not self.sell or self.sell_share == 0)
            and self.more_monthly == 0
        )


@dataclass(frozen=True)
class Position:
    symbol: str
    name: str
    value: Decimal
    kind: str
    company: bool


@dataclass(frozen=True)
class Result:
    whatif: WhatIf
    before: tuple[Position, ...]
    after: tuple[Position, ...]
    sold: Decimal
    gain: Decimal
    tax: Decimal
    tax_basis: str
    bought: Decimal
    kept_as_cash: Decimal
    left_in_workplace: Decimal  # the fund sold, inside a 401(k): left out of the sale
    total_before: Decimal
    total_after: Decimal  # straight after the move and the sale
    biggest_company_before: tuple[str, Decimal] | None  # (symbol, share of investments)
    biggest_company_after: tuple[str, Decimal] | None
    after_if_fell_by_half: Decimal  # total_after with what was bought worth half
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def change(self) -> Decimal:
        return self.total_after - self.total_before

    def value_of(self, symbol: str, after: bool = True) -> Decimal:
        rows = self.after if after else self.before
        return sum((p.value for p in rows if p.symbol == symbol.upper()), ZERO)


def title(w: WhatIf, buy_name: str = "") -> str:
    """Market {down or up} {n}%, VTI to {name}, {amount} more a month (unused parts left out)."""
    parts = []
    if w.market_move:
        parts.append(f"Market {'down' if w.market_move < 0 else 'up'} {abs(w.market_move):.0%}")
    if w.sell and w.sell_share:
        share = "" if w.sell_share >= 1 else f"{w.sell_share:.0%} of "
        parts.append(f"{share}{w.sell.upper()} to {buy_name or w.buy.upper() or 'cash'}")
    if w.more_monthly:
        parts.append(f"${w.more_monthly:,.0f} more a month")
    return ", ".join(parts) or "Today’s plan"


def _move(kind: str, move: Decimal) -> Decimal:
    return move if kind == "stock" else ZERO


def _biggest_company(rows: Sequence[Position]) -> tuple[str, Decimal] | None:
    total = sum((p.value for p in rows), ZERO)
    companies = [p for p in rows if p.company and p.value > 0]
    if not companies or not total:
        return None
    top = max(companies, key=lambda p: p.value)
    return top.symbol, top.value / total


def _merge(rows: list[Position]) -> tuple[Position, ...]:
    out: dict[str, Position] = {}
    for p in rows:
        old = out.get(p.symbol)
        out[p.symbol] = (
            p
            if old is None
            else Position(p.symbol, old.name, old.value + p.value, old.kind, old.company)
        )
    kept = [
        Position(p.symbol, p.name, p.value.quantize(CENT), p.kind, p.company) for p in out.values()
    ]
    return tuple(sorted((p for p in kept if p.value != 0), key=lambda p: p.value, reverse=True))


def run(
    holdings: Sequence[Holding],
    w: WhatIf,
    gains_tax: Callable[[Decimal], Decimal] | None = None,
    buy_kind: str = "",
) -> Result:
    """``gains_tax`` turns a long-term gain into tax (stacked on pay when it's known); without
    it a flat 15% is used. ``buy_kind`` is the kind of a fund already held ("stock" or
    "bond"); anything else bought is taken as a stock."""
    notes: list[str] = []
    sell = w.sell.upper()
    buy = w.buy.upper()
    before = _merge(
        [Position(h.symbol.upper(), h.name, h.value, h.kind, h.company) for h in holdings]
    )

    after: list[Position] = []
    sold = gain = left_in_workplace = ZERO
    taxable_gain = ZERO
    unknown_cost = False
    share = min(Decimal(1), max(ZERO, w.sell_share))
    for h in holdings:
        moved = h.value * (1 + _move(h.kind, w.market_move))
        if h.symbol.upper() != sell or not share:
            after.append(Position(h.symbol.upper(), h.name, moved, h.kind, h.company))
            continue
        if h.account == "workplace":
            left_in_workplace += moved
            after.append(Position(h.symbol.upper(), h.name, moved, h.kind, h.company))
            continue
        at = moved if w.sell_after_move else h.value  # the price the sale happens at
        out = at * share
        stays = h.value * (1 - share) * (1 + _move(h.kind, w.market_move))
        after.append(Position(h.symbol.upper(), h.name, stays, h.kind, h.company))
        sold += out
        if h.account == "taxable":
            if h.cost is None:
                unknown_cost = True
            else:
                g = out - h.cost * share
                gain += g
                taxable_gain += g
        elif h.cost is not None:
            gain += out - h.cost * share
    if sell and share and not sold and not left_in_workplace:
        notes.append(f"{sell} isn't held, so nothing was sold.")
    if left_in_workplace:
        notes.append(
            f"The {sell} in a 401(k) is left out: a workplace plan chooses its own funds, and "
            "selling inside it owes no tax now anyway."
        )
    tax = (
        (gains_tax(taxable_gain) if gains_tax else taxable_gain * FLAT_LTCG)
        if taxable_gain > 0
        else ZERO
    )
    tax = tax.quantize(CENT)
    basis = (
        "Long-term rate on top of your pay (purchase dates aren’t known), est."
        if gains_tax
        else "A flat 15% long-term rate (your pay isn’t known), est."
    )
    if sold and taxable_gain < 0:
        notes.append("The sale is at a loss, so there’s no tax on it.")
    if unknown_cost:
        notes.append("Some shares sold have no cost on record, so their gain isn’t taxed here.")

    money = sold - tax
    bought = kept = ZERO
    if money > 0:
        if buy and buy != CASH:
            kind = buy_kind or "stock"
            company = w.buy_is_company and not buy_kind
            # Bought before the move: it moves with the market too (if it's a stock).
            value = money if w.sell_after_move else money * (1 + _move(kind, w.market_move))
            after.append(Position(buy, buy, value, kind, company))
            bought = value
        else:
            after.append(Position(CASH, "Cash from the sale", money, "cash", False))
            kept = money
    after_rows = _merge(after)
    total_after = sum((p.value for p in after_rows), ZERO)
    half = total_after - (bought / 2 if bought and (w.buy_is_company and not buy_kind) else ZERO)
    return Result(
        whatif=w,
        before=before,
        after=after_rows,
        sold=sold.quantize(CENT),
        gain=gain.quantize(CENT),
        tax=tax,
        tax_basis=basis,
        bought=bought.quantize(CENT),
        kept_as_cash=kept.quantize(CENT),
        left_in_workplace=left_in_workplace.quantize(CENT),
        total_before=sum((p.value for p in before), ZERO).quantize(CENT),
        total_after=total_after.quantize(CENT),
        biggest_company_before=_biggest_company(before),
        biggest_company_after=_biggest_company(after_rows),
        after_if_fell_by_half=half.quantize(CENT),
        notes=tuple(notes),
    )


# -- over the years, and Compare ------------------------------------------------------------
@dataclass(frozen=True)
class Path:
    """Investments in today's money at the end of each year (index 0 = now)."""

    yearly: tuple[Decimal, ...]

    @property
    def end(self) -> Decimal:
        return self.yearly[-1]


def grow(
    res: Result,
    growth: Decimal,
    inflation: Decimal,
    monthly: Decimal,
    *,
    after: bool = True,
    bought_growth: Decimal | None = None,
) -> Path:
    """Investments over ``res.whatif.years``, in today's money, with ``monthly`` going in (plus
    the what-if's "more a month" on the after path). Everything grows at ``growth``; cash from
    a sale doesn't grow; what was bought grows at ``bought_growth`` (the Compare slider) or
    ``growth``. Same month-by-month maths as Retirement."""
    w = res.whatif
    months = max(1, w.years) * 12
    rows = res.after if after else res.before
    bought_sym = w.buy.upper() if after and res.bought else ""
    main = sum((p.value for p in rows if p.symbol not in (CASH, bought_sym)), ZERO)
    cash = sum((p.value for p in rows if p.symbol == CASH), ZERO)
    extra = w.more_monthly if after else ZERO
    parts = [project(main, monthly + extra, growth, inflation, months)]
    if bought_sym:
        parts.append(
            project(
                res.bought,
                ZERO,
                bought_growth if bought_growth is not None else growth,
                inflation,
                months,
            )
        )
    if cash:
        parts.append(project(cash, ZERO, ZERO, inflation, months))
    yearly = tuple(
        sum((p.real[m] for p in parts), ZERO).quantize(Decimal(1)) for m in range(0, months + 1, 12)
    )
    return Path(yearly)


@dataclass(frozen=True)
class Comparison:
    keep: Path
    switch: Path
    ahead: Decimal  # switch minus keep at the end (negative: behind)
    level_growth: Decimal | None  # the bought holding's growth where the two end level


def compare(
    holdings: Sequence[Holding],
    w: WhatIf,
    growth: Decimal,
    inflation: Decimal,
    monthly: Decimal,
    new_growth: Decimal,
    gains_tax: Callable[[Decimal], Decimal] | None = None,
) -> Comparison:
    """Keep the plan against the switch. Both start after the same market move; the new
    holding grows at ``new_growth`` (the slider), everything else at ``growth``."""
    keep_res = run(holdings, WhatIf(market_move=w.market_move, years=w.years), gains_tax)
    switch_res = run(holdings, w, gains_tax)
    keep = grow(keep_res, growth, inflation, monthly)
    switch = grow(switch_res, growth, inflation, monthly, bought_growth=new_growth)

    def gap(g: Decimal) -> Decimal:
        return grow(switch_res, growth, inflation, monthly, bought_growth=g).end - keep.end

    level: Decimal | None = None
    if switch_res.bought:
        lo, hi = Decimal("-0.5"), Decimal("0.6")
        if gap(lo) <= 0 <= gap(hi):
            for _ in range(40):
                mid = (lo + hi) / 2
                if gap(mid) < 0:
                    lo = mid
                else:
                    hi = mid
            level = ((lo + hi) / 2).quantize(Decimal("0.0001"))
    return Comparison(keep, switch, switch.end - keep.end, level)
