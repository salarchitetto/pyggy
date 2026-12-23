"""What-if scenarios for holdings: sell some, buy some, let the market move.

The assistant chooses a scenario; this module works out the result, so every figure comes
from Pyggy rather than from a model's arithmetic. Pure Decimal maths, no I/O.

- Sales in taxable accounts owe tax on the gain. Lot dates aren't known, so gains are taxed
  at the long-term rate (stacked on the person's other income when it's known, otherwise a
  flat 15%) and the result says so. Sales inside retirement accounts owe nothing now.
- Money from a sale pays its tax first; what's left buys whatever was asked, and anything not
  spent stays as cash in that account.
- Market moves apply after the trades: one figure for everything, and optional figures for
  single holdings (by symbol), which replace the overall figure for that holding.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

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
    taxable: bool  # in a taxable (brokerage) account
    account: str = ""


@dataclass(frozen=True)
class Trade:
    """Sell: ``fraction`` of every lot of ``symbol`` (1 = all), or a dollar ``amount``.
    Buy: ``amount`` dollars of ``symbol``, paid from the sales (after their tax)."""

    action: str  # "sell" or "buy"
    symbol: str
    amount: Decimal | None = None
    fraction: Decimal | None = None


@dataclass(frozen=True)
class Line:
    symbol: str
    name: str
    value: Decimal
    share: Decimal  # of the total


@dataclass(frozen=True)
class ScenarioResult:
    before_total: Decimal
    after_total: Decimal
    sold: Decimal
    bought: Decimal
    gain_realised: Decimal
    tax: Decimal
    tax_basis: str
    cash_left: Decimal
    before: tuple[Line, ...]
    after: tuple[Line, ...]
    largest_before: Line | None
    largest_after: Line | None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def change(self) -> Decimal:
        return self.after_total - self.before_total


@dataclass
class _Lot:
    symbol: str
    name: str
    value: Decimal
    cost: Decimal | None
    taxable: bool


def _lines(values: Mapping[tuple[str, str], Decimal]) -> tuple[Line, ...]:
    total = sum(values.values(), ZERO)
    merged: dict[str, tuple[str, Decimal]] = {}
    for (symbol, name), v in values.items():
        old = merged.get(symbol, (name, ZERO))
        merged[symbol] = (old[0], old[1] + v)
    rows = [
        Line(s, n, v.quantize(CENT), (v / total) if total else ZERO)
        for s, (n, v) in merged.items()
        if v.quantize(CENT) != 0
    ]
    return tuple(sorted(rows, key=lambda r: r.value, reverse=True))


def run_scenario(
    holdings: Sequence[Holding],
    trades: Sequence[Trade] = (),
    market_move: Decimal = ZERO,
    moves: Mapping[str, Decimal] | None = None,
    gains_tax: Callable[[Decimal], Decimal] | None = None,
) -> ScenarioResult:
    """``market_move`` and ``moves`` are fractions (-0.2 is a 20% fall). ``gains_tax`` turns
    a realised long-term gain into tax; without it a flat 15% is used."""
    moves = {k.upper(): v for k, v in (moves or {}).items()}
    notes: list[str] = []
    before = {(h.symbol.upper(), h.name): h.value for h in holdings}
    positions = [_Lot(h.symbol.upper(), h.name, h.value, h.cost, h.taxable) for h in holdings]
    proceeds_taxable = ZERO
    proceeds_other = ZERO
    gain = ZERO
    unknown_cost = False
    for t in trades:
        if t.action != "sell":
            continue
        lots = [p for p in positions if p.symbol == t.symbol.upper()]
        held = sum((p.value for p in lots), ZERO)
        if held <= 0:
            notes.append(f"{t.symbol.upper()} isn't held, so nothing was sold.")
            continue
        if t.amount is not None:
            fraction = min(Decimal(1), max(ZERO, t.amount / held))
            if t.amount > held:
                notes.append(f"Only {held.quantize(CENT)} of {t.symbol.upper()} is held.")
        else:
            fraction = min(
                Decimal(1), max(ZERO, t.fraction if t.fraction is not None else Decimal(1))
            )
        for p in lots:
            value = p.value * fraction
            cost = p.cost * fraction if p.cost is not None else None
            p.value -= value
            if p.cost is not None and cost is not None:
                p.cost -= cost
            if p.taxable:
                proceeds_taxable += value
                if cost is None:
                    unknown_cost = True
                else:
                    gain += value - cost
            else:
                proceeds_other += value
    tax = (gains_tax(gain) if gains_tax else gain * FLAT_LTCG) if gain > 0 else ZERO
    tax = tax.quantize(CENT)
    basis = (
        "Long-term gains rate on top of your other income (lot dates aren't known), est."
        if gains_tax
        else "A flat 15% long-term gains rate (your income isn't known), est."
    )
    if unknown_cost:
        notes.append("Some shares sold have no cost on record, so their gain isn't taxed here.")
    if gain < 0:
        notes.append("The sale is at a loss overall, so no tax is due on it.")
    available = proceeds_taxable + proceeds_other - tax
    bought = ZERO
    for t in trades:
        if t.action != "buy" or t.amount is None:
            continue
        spend = min(t.amount, max(ZERO, available - bought))
        if spend < t.amount:
            notes.append(
                f"Only {spend.quantize(CENT)} was left for {t.symbol.upper()} after the sales "
                "and their tax: a buy here is paid from sales, not new money."
            )
        if spend > 0:
            positions.append(_Lot(t.symbol.upper(), t.symbol.upper(), spend, spend, True))
            bought += spend
    cash_left = available - bought
    if cash_left.quantize(CENT) > 0:
        positions.append(_Lot(CASH, "Cash from the sale", cash_left, cash_left, True))
    after: dict[tuple[str, str], Decimal] = {}
    for lot in positions:
        move = ZERO if lot.symbol == CASH else moves.get(lot.symbol, market_move)
        key = (lot.symbol, lot.name)
        after[key] = after.get(key, ZERO) + lot.value * (1 + move)
    before_lines, after_lines = _lines(before), _lines(after)
    return ScenarioResult(
        before_total=sum(before.values(), ZERO).quantize(CENT),
        after_total=sum(after.values(), ZERO).quantize(CENT),
        sold=(proceeds_taxable + proceeds_other).quantize(CENT),
        bought=bought.quantize(CENT),
        gain_realised=gain.quantize(CENT),
        tax=tax,
        tax_basis=basis,
        cash_left=max(ZERO, cash_left).quantize(CENT),
        before=before_lines,
        after=after_lines,
        largest_before=next((x for x in before_lines if x.symbol != CASH), None),
        largest_after=next((x for x in after_lines if x.symbol != CASH), None),
        notes=tuple(notes),
    )
