"""Plain data for the Property tab (canvas "Property")."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from finance_core.property import LIFESPANS, Loan, Property, Repair, rental_net_month
from pyggy.viewmodels import format as fmt

ZERO = Decimal(0)


def _dec(v: Any) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace(",", "").replace("$", ""))
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class PropertyItem:
    prop: Property
    raw: Mapping[str, Any]
    estimate: Mapping[str, Any] | None
    own_value: Decimal | None
    tax_assessment: Decimal | None
    upcoming: tuple[tuple[str, date, Decimal | None], ...]
    repair_saved: Decimal
    repair_target: Decimal
    example: bool
    history: tuple[tuple[date, Decimal], ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class PropertyData:
    today: date
    items: tuple[PropertyItem, ...]
    market_rate: Decimal | None  # newest 30-year rate (FRED), for the refinancing line
    market_rate_date: date | None

    @property
    def value(self) -> Decimal:
        return sum((i.prop.value for i in self.items), ZERO)

    @property
    def equity(self) -> Decimal:
        return sum((i.prop.equity for i in self.items), ZERO)

    @property
    def example(self) -> bool:
        return any(i.example for i in self.items)


def to_property(raw: Mapping[str, Any]) -> Property:
    est = raw.get("estimate") or {}
    value = _dec(raw.get("own_value")) or _dec(est.get("value")) or _dec(raw.get("value")) or ZERO
    loan_raw = raw.get("loan") or {}
    loan = None
    if _dec(loan_raw.get("balance")):
        loan = Loan(
            _dec(loan_raw.get("balance")) or ZERO,
            (_dec(loan_raw.get("rate")) or ZERO) / 100,
            _dec(loan_raw.get("payment")) or ZERO,
            str(loan_raw.get("lender") or ""),
        )
    repairs = []
    for r in raw.get("repairs") or []:
        item = str(r.get("item"))
        low, high = LIFESPANS.get(item, (int(r.get("low") or 15), int(r.get("high") or 20)))
        if r.get("installed"):
            repairs.append(Repair(item, int(r["installed"]), low, high))
    return Property(
        id=str(raw.get("id")),
        name=str(raw.get("name") or raw.get("address") or "Property"),
        kind=str(raw.get("kind") or "home"),
        value=value,
        loan=loan,
        tax_year=_dec(raw.get("tax_year")) or ZERO,
        insurance_year=_dec(raw.get("insurance_year")) or ZERO,
        hoa_month=_dec(raw.get("hoa_month")) or ZERO,
        rent_month=_dec(raw.get("rent_month")) or ZERO,
        other_costs_month=_dec(raw.get("other_costs_month")) or ZERO,
        bought_year=int(raw["bought_year"]) if raw.get("bought_year") else None,
        bought_price=_dec(raw.get("bought_price")),
        repairs=tuple(repairs),
    )


def build_property(
    raw_items: Sequence[Mapping[str, Any]],
    today: date,
    market: Sequence[tuple[date, Decimal]],
    history: Mapping[str, Sequence[tuple[date, Decimal]]] | None = None,
) -> PropertyData:
    items = []
    for raw in raw_items:
        upcoming = []
        for u in raw.get("upcoming") or []:
            try:
                upcoming.append(
                    (str(u["label"]), date.fromisoformat(str(u["date"])), _dec(u.get("amount")))
                )
            except (KeyError, ValueError):
                continue
        upcoming.sort(key=lambda x: x[1])
        savings = raw.get("repair_savings") or {}
        acct = raw.get("value_account_id")
        items.append(
            PropertyItem(
                to_property(raw),
                raw,
                raw.get("estimate"),
                _dec(raw.get("own_value")),
                _dec(raw.get("tax_assessment")),
                tuple(u for u in upcoming if u[1] >= today),
                _dec(savings.get("saved")) or ZERO,
                _dec(savings.get("target")) or ZERO,
                bool(raw.get("example")),
                tuple((history or {}).get(str(acct), ())) if acct else (),
            )
        )
    last = market[-1] if market else None
    return PropertyData(today, tuple(items), last[1] if last else None, last[0] if last else None)


def summary(data: PropertyData, hidden: bool = False) -> str:
    """Canvas template: Your {count} properties are worth about {value}, est., and you own
    {equity} of that. {A rental leaves about {amount} a month after its costs.}"""
    items = data.items
    if not items:
        return "Add a property to see what it’s worth, what you own of it and what it costs."
    rentals = [i for i in items if i.prop.kind == "rental"]
    rent_line = ""
    if rentals:
        net = sum((rental_net_month(i.prop) for i in rentals), ZERO)
        word = "The rental leaves" if len(rentals) == 1 else "The rentals leave"
        rent_line = (
            f" {word} about {fmt.money(net, hidden=hidden)} a month after "
            f"{'its' if len(rentals) == 1 else 'their'} costs."
        )
    if len(items) == 1:
        noun = {"rental": "rental", "land": "land"}.get(items[0].prop.kind, "home")
        return (
            f"Your {noun} is worth about {fmt.money(data.value, hidden=hidden)}, est., and "
            f"you own {fmt.money(data.equity, hidden=hidden)} of it.{rent_line}"
        )
    words = {2: "two", 3: "three", 4: "four", 5: "five"}
    count = words.get(len(items), str(len(items)))
    return (
        f"Your {count} properties are worth about {fmt.money(data.value, hidden=hidden)}, "
        f"est., and you own {fmt.money(data.equity, hidden=hidden)} of that.{rent_line}"
    )


def refinance_line(item: PropertyItem, data: PropertyData) -> str:
    """A fact, not advice: how today's new-loan rate compares with this loan's rate."""
    loan = item.prop.loan
    if loan is None or data.market_rate is None or data.market_rate_date is None:
        return ""
    when = f"{data.market_rate_date:%b} {data.market_rate_date.day}"
    mine = loan.rate * 100
    if data.market_rate >= mine:
        return (
            f"New loans were near {data.market_rate:.2f}% on {when}, above your "
            f"{mine:.2f}%, so refinancing wouldn’t lower the rate."
        )
    return (
        f"New loans were near {data.market_rate:.2f}% on {when}, below your {mine:.2f}%. "
        "Closing costs decide whether a refinance would pay off."
    )
