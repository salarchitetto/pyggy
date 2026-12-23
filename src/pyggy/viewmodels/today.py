"""Today, the welcome tab (canvas "Today opens first"), as plain data.

- Greeting: Good {morning | afternoon | evening}, {names}.
- Sentence: Your investments {rose | fell} {amount} on {last trading day}, and {nothing is
  overdue | count bills are overdue}. {Count} things need you when you have a minute.
- What changed: at most four, since Pyggy was last opened, biggest effect first. When a fund
  falls because it paid a dividend, say so.
- Holdings and markets always show the time of the price. Markets lists a fact only when it
  touches the person's own plan. Never predict prices or suggest a trade.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from finance_core.investments.positions import Position
from finance_core.market_calendar import last_trading_day, market_note
from finance_core.recurring import Bill
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.greeting import date_line, hello, join_names

ZERO = Decimal(0)
NUMBER_WORDS = {
    0: "No",
    1: "One",
    2: "Two",
    3: "Three",
    4: "Four",
    5: "Five",
    6: "Six",
    7: "Seven",
    8: "Eight",
    9: "Nine",
}


@dataclass(frozen=True)
class HoldingRow:
    key: str  # ticker, or the security name when there is none
    name: str
    price: Decimal | None
    change_pct: Decimal | None  # on the last trading day
    change: Decimal | None  # in dollars, for what you hold
    value: Decimal
    cash_like: bool = False
    shares: Decimal | None = None  # across accounts; None for a balance with no holdings


@dataclass(frozen=True)
class Change:
    """One "what changed" line. ``kind``: rose, fell, dividend, over, purchases."""

    kind: str
    effect: Decimal  # size of the effect on the person, for ordering
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MarketRow:
    name: str
    value: str
    change: str  # e.g. "▲ 1.46%" or "▼ 0.08"
    up: bool | None
    note: str  # "Up 3.33% on the week", "Your Buy a home tab uses 6.4%"


@dataclass(frozen=True)
class DayPlan:
    day: date
    bills: tuple[tuple[str, Decimal], ...]
    money_in: tuple[tuple[str, Decimal], ...]
    market: str


@dataclass(frozen=True)
class NeedsYou:
    title: str
    detail: str
    tab: str  # where the button goes


@dataclass(frozen=True)
class TodayView:
    today: date
    names: tuple[str, ...]
    last_trading: date | None
    move: Decimal | None  # change in investments on the last trading day
    overdue: int
    needs: tuple[NeedsYou, ...]
    changes: tuple[Change, ...]
    since: str  # "since Friday"
    holdings: tuple[HoldingRow, ...]
    price_time: str
    chart_key: str
    chart: tuple[tuple[date, Decimal], ...]  # daily closes of the largest holding
    markets: tuple[MarketRow, ...]
    markets_time: str
    has_fred: bool
    week: tuple[DayPlan, ...]


def greeting_text(view: TodayView, hour: int) -> str:
    who = join_names(view.names)
    from datetime import UTC, datetime

    word = hello(datetime(2000, 1, 1, hour, tzinfo=UTC))
    return f"{word}, {who}" if who else word


def sentence(view: TodayView, hidden: bool = False) -> str:
    parts = []
    if view.move is not None and view.last_trading is not None:
        verb = "rose" if view.move >= 0 else "fell"
        parts.append(
            f"Your investments {verb} {fmt.money(abs(view.move), hidden=hidden)} "
            f"{_on_day(view.last_trading, view.today)}, and "
        )
    overdue = (
        "nothing is overdue"
        if view.overdue == 0
        else f"{view.overdue} bill{'s are' if view.overdue != 1 else ' is'} overdue"
    )
    first = "".join(parts) + overdue if parts else overdue[0].upper() + overdue[1:]
    n = len(view.needs)
    if n == 0:
        return f"{first}. Nothing needs you right now."
    word = NUMBER_WORDS.get(n, str(n))
    thing = "thing needs" if n == 1 else "things need"
    return f"{first}. {word} {thing} you when you have a minute."


def describe(change: Change, hidden: bool = False) -> tuple[str, str]:
    """(headline, detail) for a "what changed" line."""
    d = change.data

    def m(v: Any) -> str:
        return fmt.money(Decimal(str(v)), hidden=hidden)

    if change.kind in ("rose", "fell"):
        head = f"Investments {change.kind} {m(abs(change.effect))} {d['day']}"
        top = d.get("top")
        detail = (
            f"{top} did most of it, {'up' if d['top_change'] >= 0 else 'down'} "
            f"{m(abs(d['top_change']))}."
            if top
            else ""
        )
        return head, detail
    if change.kind == "dividend":
        return (
            f"{d['fund']} fell {d['pct']:.2f}%, mostly from paying a dividend",
            f"About {m(d['dividend'])} is on its way to you, against a "
            f"{m(d['drop'])} drop in price.",
        )
    if change.kind == "over":
        detail = f"{d['merchant']} on {d['day']}, {m(d['amount'])}." if d.get("merchant") else ""
        return f"{d['category']} went over budget by {m(change.effect)}", detail
    if change.kind == "purchases":
        pend = d.get("pending", 0)
        detail = (
            f"{NUMBER_WORDS.get(pend, str(pend))} {'is' if pend == 1 else 'are'} still pending."
            if pend
            else ""
        )
        return (
            f"{d['count']} new purchase{'s' if d['count'] != 1 else ''} {d['since']}, "
            f"{m(change.effect)} in all",
            detail,
        )
    return change.kind, ""


def _on_day(d: date, today: date) -> str:
    """ "on Friday" / "on Dec 18", but just "yesterday" or "today"."""
    name = _day_name(d, today)
    return name if name in ("today", "yesterday") else f"on {name}"


def _day_name(d: date, today: date) -> str:
    if d == today:
        return "today"
    if d == today - timedelta(days=1):
        return "yesterday"
    if (today - d).days < 7:
        return f"{d:%A}"
    return f"{d:%b} {d.day}"


def holding_rows(
    positions: Sequence[Position],
    closes: Mapping[str, Sequence[tuple[date, Decimal]]],
    last: date | None,
) -> list[HoldingRow]:
    """Holdings grouped by fund across accounts, largest first, with the day's move."""
    groups: dict[str, list[Position]] = {}
    for p in positions:
        groups.setdefault(p.security.id, []).append(p)
    rows: list[HoldingRow] = []
    cash_value = ZERO
    for sec_id, ps in groups.items():
        sec = ps[0].security
        value = sum((p.value for p in ps), ZERO)
        if sec.is_cash_equivalent or sec.type in ("cash", "stable_value"):
            cash_value += value
            continue
        shares = sum((p.shares for p in ps), ZERO)
        series = [c for c in closes.get(sec_id, ()) if last is None or c[0] <= last]
        pct = change = None
        price = ps[0].price
        if len(series) >= 2 and last is not None and series[-1][0] == last:
            prev, now = series[-2][1], series[-1][1]
            price = now
            if prev:
                pct = (now - prev) / prev * 100
                change = (now - prev) * shares
        is_balance = sec.type == "balance"
        rows.append(
            HoldingRow(
                sec.ticker or sec.name,
                sec.name,
                None if is_balance else price,
                pct,
                change,
                value,
                shares=None if is_balance else shares,
            )
        )
    rows.sort(key=lambda r: r.value, reverse=True)
    if cash_value:
        rows.append(
            HoldingRow(
                "Cash", "Stable value and cash", None, None, None, cash_value, cash_like=True
            )
        )
    return rows


def build_changes(
    *,
    today: date,
    last_seen: Mapping[str, Any] | None,
    holdings: Sequence[HoldingRow],
    positions: Sequence[Position],
    closes: Mapping[str, Sequence[tuple[date, Decimal]]],
    dividends: Mapping[str, Sequence[tuple[date, Decimal]]],
    last_trading: date | None,
    over: Sequence[tuple[str, Decimal]],
    biggest_in: Mapping[str, tuple[str, date, Decimal]],
    new_purchases: tuple[int, Decimal, int],
) -> tuple[list[Change], str]:
    """At most four changes since Pyggy was last opened, biggest effect first."""
    since_day = None
    if last_seen and last_seen.get("at"):
        try:
            since_day = date.fromisoformat(str(last_seen["at"])[:10])
        except ValueError:
            since_day = None
    since_text = f"since {_day_name(since_day, today)}" if since_day else "lately"
    changes: list[Change] = []
    moved = [h for h in holdings if h.change is not None]
    if moved and last_trading is not None:
        total = sum((h.change or ZERO for h in moved), ZERO)
        top = max(moved, key=lambda h: abs(h.change or ZERO))
        if total:
            changes.append(
                Change(
                    "rose" if total >= 0 else "fell",
                    total,
                    {
                        "day": _on_day(last_trading, today),
                        "top": top.key,
                        "top_change": top.change or ZERO,
                    },
                )
            )
    shares: dict[str, Decimal] = {}
    keys: dict[str, str] = {}
    for p in positions:
        shares[p.security.id] = shares.get(p.security.id, ZERO) + p.shares
        keys[p.security.id] = p.security.ticker or p.security.name
    for sec_id, divs in dividends.items():
        series = closes.get(sec_id, ())
        if last_trading is None or len(series) < 2 or series[-1][0] != last_trading:
            continue
        paid = sum((a for d, a in divs if series[-2][0] < d <= last_trading), ZERO)
        prev, now = series[-2][1], series[-1][1]
        if paid <= 0 or now >= prev or sec_id not in shares:
            continue
        drop = (prev - now) * shares[sec_id]
        cash = paid * shares[sec_id]
        if cash >= drop * Decimal("0.5"):
            changes.append(
                Change(
                    "dividend",
                    drop,
                    {
                        "fund": keys[sec_id],
                        "pct": (prev - now) / prev * 100,
                        "dividend": cash,
                        "drop": drop,
                    },
                )
            )
    for category, by in over:
        if category == "Uncategorized":
            continue  # money still to sort is never "over budget"
        if by < 1:
            continue  # "over by $0": no budget yet, or only cents over
        info = biggest_in.get(category)
        changes.append(
            Change(
                "over",
                by,
                {
                    "category": category,
                    "merchant": info[0] if info else "",
                    "day": _day_name(info[1], today) if info else "",
                    "amount": info[2] if info else 0,
                },
            )
        )
    count, total, pending = new_purchases
    if count:
        changes.append(
            Change("purchases", total, {"count": count, "since": since_text, "pending": pending})
        )
    changes.sort(key=lambda c: abs(c.effect), reverse=True)
    return changes[:4], since_text


def market_rows(
    points: Mapping[str, Sequence[tuple[date, Decimal]]], home_rate: Decimal | None
) -> list[MarketRow]:
    rows: list[MarketRow] = []
    names = {"SP500": "S&P 500", "NASDAQCOM": "Nasdaq"}
    for sid, name in names.items():
        pts = list(points.get(sid, ()))
        if len(pts) < 2:
            continue
        (_d0, prev), (d1, now) = pts[-2], pts[-1]
        pct = (now - prev) / prev * 100 if prev else ZERO
        week = next((v for d, v in reversed(pts) if (d1 - d).days >= 7), None)
        note = (
            f"{'Up' if now >= week else 'Down'} {abs((now - week) / week * 100):.2f}% on the week"
            if week
            else ""
        )
        rows.append(
            MarketRow(
                name, f"{now:,.2f}", f"{'▲' if pct >= 0 else '▼'} {abs(pct):.2f}%", pct >= 0, note
            )
        )
    ten = list(points.get("DGS10", ()))
    if len(ten) >= 2:
        (_d0, prev), (d1, now) = ten[-2], ten[-1]
        week = next((v for d, v in reversed(ten) if (d1 - d).days >= 7), None)
        rows.append(
            MarketRow(
                "10-year Treasury",
                f"{now:.2f}%",
                f"{'▲' if now >= prev else '▼'} {abs(now - prev):.2f}",
                now >= prev,
                f"{week:.2f}% a week earlier" if week is not None else "",
            )
        )
    mort = list(points.get("MORTGAGE30US", ()))
    if len(mort) >= 1:
        now = mort[-1][1]
        prev = mort[-2][1] if len(mort) >= 2 else now
        note = ""
        if home_rate is not None and abs(home_rate - now) >= Decimal("0.05"):
            note = f"Your Buy a home tab uses {home_rate:.2f}%".replace(".00%", "%")
        rows.append(
            MarketRow(
                "30-year mortgage",
                f"{now:.2f}%",
                f"{'▲' if now >= prev else '▼'} {abs(now - prev):.2f}",
                now >= prev,
                note,
            )
        )
    return rows


def week_plan(
    today: date, bills: Sequence[Bill], money_in: Sequence[tuple[date, str, Decimal]]
) -> list[DayPlan]:
    """Monday to Sunday of this week: bills, money coming in, and market hours."""
    monday = today - timedelta(days=today.weekday())
    out = []
    for i in range(7):
        d = monday + timedelta(days=i)
        due = tuple((b.name, b.amount) for b in bills if b.next_due == d and not b.stopped)
        inn = tuple((what, amount) for day, what, amount in money_in if day == d)
        note = market_note(d)
        if not note and d.weekday() < 5 and d == today:
            note = "Markets open 9:30"
        out.append(DayPlan(d, due, inn, note))
    return out


def build_today(
    *,
    today: date,
    names: Sequence[str],
    positions: Sequence[Position],
    closes: Mapping[str, Sequence[tuple[date, Decimal]]],
    dividends: Mapping[str, Sequence[tuple[date, Decimal]]],
    bills: Sequence[Bill],
    money_in: Sequence[tuple[date, str, Decimal]],
    review_count: int,
    review_questions: int | None = None,
    reauth_banks: Sequence[str],
    you_pay_soon: Sequence[tuple[str, date, Decimal]],
    over: Sequence[tuple[str, Decimal]],
    biggest_in: Mapping[str, tuple[str, date, Decimal]],
    new_purchases: tuple[int, Decimal, int],
    last_seen: Mapping[str, Any] | None,
    market: Mapping[str, Sequence[tuple[date, Decimal]]],
    has_fred: bool,
    home_rate: Decimal | None,
    price_time: str,
    markets_time: str,
    account_questions: Sequence[tuple[str, str]] = (),
) -> TodayView:
    last_close = max((c[-1][0] for c in closes.values() if c), default=None)
    last_trading = min(last_close, last_trading_day(today)) if last_close else None
    rows = holding_rows(positions, closes, last_trading)
    moved = [r.change for r in rows if r.change is not None]
    move = sum(moved, ZERO) if moved else None
    overdue = sum(1 for b in bills if b.next_due < today and not b.stopped)
    needs: list[NeedsYou] = []
    # What an account is, or whose: (title, detail) each, already in plain words.
    needs += [NeedsYou(title, detail, "accounts") for title, detail in account_questions]
    for bank in reauth_banks:
        needs.append(
            NeedsYou(f"Sign in to {bank} again", "Its balances are out of date.", "connections")
        )
    if review_count:
        questions = review_questions or review_count
        many = review_count != questions
        needs.append(
            NeedsYou(
                f"Answer {questions} question{'s' if questions != 1 else ''}",
                (
                    f"About {review_count} transactions Pyggy can’t place on its own."
                    " One answer covers everything from the same payee."
                    if many
                    else "Money Pyggy can’t place on its own."
                ),
                "review",
            )
        )
    for name, due, amount in you_pay_soon:
        needs.append(
            NeedsYou(f"Pay {name}", f"{fmt.money(amount)} due {due:%b} {due.day}", "this-month")
        )
    changes, since = build_changes(
        today=today,
        last_seen=last_seen,
        holdings=rows,
        positions=positions,
        closes=closes,
        dividends=dividends,
        last_trading=last_trading,
        over=over,
        biggest_in=biggest_in,
        new_purchases=new_purchases,
    )
    biggest = next((r for r in rows if not r.cash_like), None)
    chart: tuple[tuple[date, Decimal], ...] = ()
    if biggest is not None:
        sec_id = next(
            (
                p.security.id
                for p in positions
                if (p.security.ticker or p.security.name) == biggest.key
            ),
            None,
        )
        if sec_id:
            chart = tuple(closes.get(sec_id, ())[-23:])
    return TodayView(
        today,
        tuple(names),
        last_trading,
        move,
        overdue,
        tuple(needs),
        tuple(changes),
        since,
        tuple(rows),
        price_time,
        biggest.key if biggest else "",
        chart,
        tuple(market_rows(market, home_rate)),
        markets_time,
        has_fred,
        tuple(week_plan(today, bills, money_in)),
    )


def today_date_line(view: TodayView) -> str:
    from datetime import UTC, datetime

    d = view.today
    return date_line(datetime(d.year, d.month, d.day, tzinfo=UTC)).rsplit(",", 1)[0]
