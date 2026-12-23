"""Plain data for Where it went's year views: where the money went this year, a card per
category, fun facts from the person's own purchases, and this year against last.

Everything is worked out from the stored transactions. Spending here is purchases and bills
on cards and cash accounts, after merchant refunds and **before** friends paid you back
(a payback rarely says which purchase it was for). Transfers, investing and card payments
are never spending. Categories are gathered into broad groups (Groceries, Dining and Coffee
are all "Food & drink"); a category Pyggy doesn't know is its own group.
"""

from __future__ import annotations

import calendar
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from finance_core.dates import Month
from finance_core.models import Account, Transaction, TxnKind
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.where_it_went import spend_amount

ZERO = Decimal(0)
DAYS_PER_MONTH = Decimal("30.44")
TOP_MERCHANTS = 8
ONE_OFF = Decimal(500)  # a purchase this big from a place seen once is a one-off

GROUPS: dict[str, str] = {
    "Groceries": "Food & drink",
    "Dining": "Food & drink",
    "Coffee": "Food & drink",
    "Alcohol": "Food & drink",
    "Rent": "Rent & utilities",
    "Utilities": "Rent & utilities",
    "Phone": "Rent & utilities",
    "Gas": "Transportation",
    "Transportation": "Transportation",
    "Shopping": "Shopping",
    "Gifts": "Shopping",
    "Fitness": "Personal care",
    "Personal care": "Personal care",
    "Subscriptions": "Entertainment",
    "Entertainment": "Entertainment",
    "Health": "Health",
    "Home": "Home",
    "Travel": "Travel",
    "Services": "Services",
}
# Bills and moves of money: never a "most-visited spot" or a "biggest purchase".
BILLS = frozenset({"Rent & utilities", "Loan payments", "Sent to people", "Cash"})
EATING_OUT = frozenset({"Dining", "Coffee", "Alcohol"})


def group_of(category: str) -> str:
    return GROUPS.get(category, category or "Uncategorized")


def merchant_of(t: Transaction) -> str:
    return t.merchant or t.description.strip().title() or "Unnamed"


def _short(d: date) -> str:
    return f"{calendar.month_abbr[d.month]} {d.day}"


def period_text(start: date, end: date) -> str:
    """'Jan 1–Dec 21'."""
    return f"{_short(start)}–{_short(end)}"


@dataclass(frozen=True)
class Purchase:
    """One transaction that counts as spending (negative for a refund)."""

    txn: Transaction
    amount: Decimal
    category: str
    group: str
    merchant: str


@dataclass(frozen=True)
class MerchantLine:
    name: str
    spent: Decimal
    count: int  # purchases, refunds not counted


@dataclass(frozen=True)
class GroupCard:
    name: str
    total: Decimal
    share: Decimal  # of the year's spending
    purchases: int
    per_month: Decimal | None  # None while the period is under a month
    months: tuple[Decimal, ...]  # January to December of the year
    insight: str
    merchants: tuple[MerchantLine, ...]
    rest: Decimal  # everything past the top merchants
    rest_count: int
    refunds: Decimal


@dataclass(frozen=True)
class FunFact:
    title: str
    figure: str
    detail: str


@dataclass(frozen=True)
class CompareLine:
    name: str
    last: Decimal
    this: Decimal

    @property
    def change(self) -> Decimal:
        return self.this - self.last

    @property
    def change_share(self) -> Decimal | None:
        return None if self.last <= 0 else self.this / self.last - 1


@dataclass(frozen=True)
class YearCompare:
    year: int
    last_year: int
    start: date  # this year's start; last year's is the same day a year earlier
    end: date
    lines: tuple[CompareLine, ...]
    before_last: Decimal
    before_this: Decimal
    paid_back_last: Decimal
    paid_back_this: Decimal
    everyday_last: Decimal
    everyday_this: Decimal

    @property
    def after_last(self) -> Decimal:
        return self.before_last - self.paid_back_last

    @property
    def after_this(self) -> Decimal:
        return self.before_this - self.paid_back_this

    @property
    def period(self) -> str:
        return period_text(self.start, self.end)


@dataclass(frozen=True)
class YearView:
    """A year so far, or one month of it (``month``) laid out the same way."""

    year: int
    start: date
    end: date
    records_start: date | None  # the first purchase Pyggy has, when after Jan 1
    total: Decimal
    groups: tuple[GroupCard, ...]
    facts: tuple[FunFact, ...]
    paid_back: Decimal  # friends paying you back this year, not taken off above
    refunds: Decimal
    accounts: tuple[str, ...]  # where the spending was, most first
    compare: YearCompare | None
    compare_note: str  # why there's no comparison, when there isn't one
    month: Month | None = None  # one month, rather than the year so far
    so_far: bool = True  # the period runs to today

    @property
    def period(self) -> str:
        return period_text(self.start, self.end)

    @property
    def name(self) -> str:
        """'2026', 'November 2026'."""
        if self.month is None:
            return str(self.year)
        return f"{calendar.month_name[self.month.month]} {self.month.year}"

    def group(self, name: str) -> GroupCard | None:
        return next((g for g in self.groups if g.name == name), None)


def purchases(
    posted: Iterable[Transaction], accounts: Mapping[str, Account], start: date, end: date
) -> list[Purchase]:
    out = []
    for t in posted:
        if not start <= t.posted <= end:
            continue
        amount = spend_amount(t, accounts)
        if not amount:
            continue
        category = "Rent" if t.kind is TxnKind.RENT_BY_CHECK else (t.category or "Uncategorized")
        out.append(Purchase(t, amount, category, group_of(category), merchant_of(t)))
    return out


def _paid_back(posted: Iterable[Transaction], start: date, end: date) -> Decimal:
    return sum(
        (
            t.amount
            for t in posted
            if t.kind is TxnKind.FRIEND_REPAYMENT and not t.pending and start <= t.posted <= end
        ),
        ZERO,
    )


def _and(names: Sequence[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _merchants(items: Sequence[Purchase]) -> list[MerchantLine]:
    spent: dict[str, Decimal] = defaultdict(lambda: ZERO)
    count: Counter[str] = Counter()
    for p in items:
        spent[p.merchant] += p.amount
        if p.amount > 0:
            count[p.merchant] += 1
    lines = [MerchantLine(name, spent[name], count[name]) for name in spent]
    lines.sort(key=lambda m: (-m.spent, m.name))
    return lines


def _insight(
    name: str,
    items: Sequence[Purchase],
    total: Decimal,
    merchants: Sequence[MerchantLine],
    months: Sequence[Decimal],
    period_days: int,
    hidden: bool,
) -> str:
    """One computed line about the group: the first rule that fits."""

    def m(v: Decimal) -> str:
        return fmt.money(v, hidden=hidden)

    refunds = -sum((p.amount for p in items if p.amount < 0), ZERO)
    tail = f" Includes {m(refunds)} back in refunds." if refunds >= 1 else ""
    if total <= 0:
        return "Refunds outweighed purchases here." if refunds else ""
    buys = [p for p in items if p.amount > 0]
    by_cat: dict[str, Decimal] = defaultdict(lambda: ZERO)
    cat_count: Counter[str] = Counter()
    for p in items:
        by_cat[p.category] += p.amount
        if p.amount > 0:
            cat_count[p.category] += 1
    shown = [(c, v) for c, v in sorted(by_cat.items(), key=lambda kv: -kv[1]) if v >= total / 40]
    if len(shown) >= 2:
        parts = []
        for c, v in shown[:3]:
            n = cat_count[c]
            parts.append(
                f"{c}: {m(v)} ({n} {'trip' if c == 'Groceries' else 'purchase'}"
                + f"{'s' if n != 1 else ''})"
            )
        return " · ".join(parts) + ("" if len(shown) <= 3 else " · and more")
    top = merchants[0] if merchants else None
    if top is not None and len(merchants) >= 3 and top.spent * 2 > total:
        return (
            f"{top.name} alone is over half of {name}: {top.count} "
            f"purchase{'s' if top.count != 1 else ''}, {m(top.spent)}.{tail}"
        )
    biggest = max(buys, key=lambda p: p.amount, default=None)
    if biggest is not None and len(merchants) >= 2 and biggest.amount * 10 >= total * 3:
        return (
            f"{biggest.merchant}’s {m(biggest.amount)} on {_short(biggest.txn.posted)} is the "
            f"biggest item here.{tail}"
        )
    active = [i for i, v in enumerate(months) if v > 0]
    peak = sorted(active, key=lambda i: -months[i])[:2]
    if (
        period_days >= 120
        and len(buys) >= 3
        and len(active) >= 2
        and sum(months[i] for i in peak) * 4 >= total * 3
    ):
        names = [calendar.month_name[i + 1] for i in sorted(peak)]
        return f"Almost all of it in {_and(names)}.{tail}"
    if tail:
        return tail.strip()
    if buys:
        each = total / len(buys)
        per_month = Decimal(len(buys)) / max(Decimal(1), Decimal(period_days) / DAYS_PER_MONTH)
        often = (
            f"about {per_month:.0f} a month"
            if per_month >= Decimal("0.8")
            else f"{len(buys)} so far"
        )
        return f"About {m(each)} a purchase, {often}."
    return ""


def _group_cards(
    items: Sequence[Purchase],
    total: Decimal,
    year: int,
    period_days: int,
    hidden: bool,
    year_items: Sequence[Purchase] | None = None,
) -> list[GroupCard]:
    """``year_items``: the whole year's purchases, for the twelve months beside a single
    month's card (the month in its year)."""
    by_group: dict[str, list[Purchase]] = defaultdict(list)
    for p in items:
        by_group[p.group].append(p)
    whole: dict[str, list[Purchase]] = defaultdict(list)
    for p in year_items if year_items is not None else items:
        whole[p.group].append(p)
    cards = []
    for name, group_items in by_group.items():
        g_total = sum((p.amount for p in group_items), ZERO)
        months = [ZERO] * 12
        for p in whole[name]:
            if p.txn.posted.year == year:
                months[p.txn.posted.month - 1] += p.amount
        merchants = _merchants(group_items)
        top = merchants[:TOP_MERCHANTS]
        rest = merchants[TOP_MERCHANTS:]
        count = sum(1 for p in group_items if p.amount > 0)
        cards.append(
            GroupCard(
                name=name,
                total=g_total,
                share=g_total / total if total > 0 else ZERO,
                purchases=count,
                per_month=(
                    g_total / (Decimal(period_days) / DAYS_PER_MONTH)
                    if period_days >= 28 and year_items is None
                    else None
                ),
                months=tuple(months),
                insight=_insight(
                    name, group_items, g_total, merchants, months, period_days, hidden
                ),
                merchants=tuple(top),
                rest=sum((r.spent for r in rest), ZERO),
                rest_count=sum(r.count for r in rest),
                refunds=-sum((p.amount for p in group_items if p.amount < 0), ZERO),
            )
        )
    cards = [c for c in cards if c.total > 0 or c.purchases]
    cards.sort(key=lambda c: (-c.total, c.name))
    return cards


def _often(days: int, count: int) -> str:
    gap = days / count if count else 0
    if gap <= 0:
        return ""
    if gap <= 9:
        return " — about one a week"
    if gap <= 20:
        return " — about one every two weeks"
    if gap <= 45:
        return " — about one a month"
    return ""


def fun_facts(
    items: Sequence[Purchase], period_days: int, hidden: bool, span: str = "so far this year"
) -> list[FunFact]:
    """Facts from the person's own purchases. Each shows only when the data holds it.
    ``span``: how the period reads after a total ("so far this year", "in October")."""

    def m(v: Decimal) -> str:
        return fmt.money(v, hidden=hidden)

    def each(spent: Decimal, n: int) -> str:
        return fmt.money(spent / n, hidden=hidden, cents=True)

    facts: list[FunFact] = []
    everyday = [p for p in items if p.group not in BILLS]
    visits = _merchants([p for p in everyday if p.group != "Transportation"])
    used: set[str] = set()
    place = max(visits, key=lambda x: (x.count, x.spent), default=None)
    if place is not None and place.count >= 6:
        used.add(place.name)
        facts.append(
            FunFact(
                f"{place.name} visits",
                str(place.count),
                f"{m(place.spent)} — your most-visited spot",
            )
        )
    shops = [x for x in _merchants([p for p in items if p.group == "Shopping"])]
    shop = max(
        (x for x in shops if x.name not in used), key=lambda x: (x.count, x.spent), default=None
    )
    if shop is not None and shop.count >= 5:
        used.add(shop.name)
        returns = any(p.merchant == shop.name and p.amount < 0 for p in items)
        facts.append(
            FunFact(
                f"{shop.name} orders",
                str(shop.count),
                f"{m(shop.spent)}{' after returns' if returns else ''}"
                f"{_often(period_days, shop.count)}",
            )
        )
    rides = [p for p in items if p.category == "Transportation" and p.amount > 0]
    if len(rides) >= 5:
        spent = sum((p.amount for p in rides), ZERO)
        transit = sum(1 for p in rides if "PUBLIC_TRANSIT" in p.txn.provider_category)
        cars = sum(1 for p in rides if "TAXIS_AND_RIDE_SHARES" in p.txn.provider_category)
        split = f"{transit} on transit, {cars} by car · " if transit and cars else ""
        facts.append(
            FunFact(
                "Rides and transit",
                str(len(rides)),
                f"{split}{m(spent)}, about {each(spent, len(rides))} each",
            )
        )
    for category, title, least in (("Coffee", "Coffee runs", 10), ("Dining", "Meals out", 10)):
        buys = [p for p in items if p.category == category and p.amount > 0]
        if len(buys) >= least and not all(p.merchant in used for p in buys):
            spent = sum((p.amount for p in buys), ZERO)
            facts.append(
                FunFact(
                    title,
                    str(len(buys)),
                    f"{m(spent)}, about {each(spent, len(buys))} each",
                )
            )
    fitness = [p for p in items if p.category == "Fitness"]
    if fitness and sum((p.amount for p in fitness), ZERO) > 0:
        names = [x.name for x in _merchants(fitness)][:3]
        facts.append(FunFact("Fitness", m(sum((p.amount for p in fitness), ZERO)), _and(names)))
    subs = _merchants([p for p in items if p.category == "Subscriptions"])
    if len(subs) >= 2:
        facts.append(
            FunFact(
                "Subscriptions",
                str(len(subs)),
                f"{m(sum((s.spent for s in subs), ZERO))} {span}",
            )
        )
    biggest = max((p for p in everyday if p.amount > 0), key=lambda p: p.amount, default=None)
    if biggest is not None:
        facts.append(
            FunFact(
                "Biggest purchase",
                m(biggest.amount),
                f"{biggest.merchant}, {_short(biggest.txn.posted)}",
            )
        )
    order = ("visits", "orders", "Rides", "Biggest", "Coffee", "Meals", "Fitness", "Subscr")
    facts.sort(key=lambda f: next((i for i, k in enumerate(order) if k in f.title), 9))
    return facts[:6]


def _everyday(items: Sequence[Purchase]) -> Decimal:
    """Spending without travel or one-offs: a purchase of $500 or more from a place seen
    only once in the period."""
    seen = Counter(p.merchant for p in items if p.amount > 0)
    return sum(
        (
            p.amount
            for p in items
            if p.group != "Travel"
            and not (p.amount >= ONE_OFF and seen[p.merchant] == 1 and p.group not in BILLS)
        ),
        ZERO,
    )


def _compare(
    posted: Sequence[Transaction],
    accounts: Mapping[str, Account],
    today: date,
    first: date | None,
) -> tuple[YearCompare | None, str]:
    year = today.year
    start = date(year, 1, 1)
    if first is None:
        return None, "No purchases yet."
    if first > date(year - 1, 1, 1):
        # Start a year after the first full month Pyggy has, so both years are complete.
        nxt = (first.replace(day=1) + timedelta(days=32)).replace(day=1)
        start = max(start, nxt.replace(year=nxt.year + 1))
    if start > today:
        return None, (
            f"Your records start {_short(first)}, {first.year}, so there’s no full stretch of "
            f"{year - 1} to compare with yet."
        )
    last_start = start.replace(year=year - 1)
    last_end = today.replace(year=year - 1, day=min(today.day, 28 if today.month == 2 else 31))
    this_items = purchases(posted, accounts, start, today)
    last_items = purchases(posted, accounts, last_start, last_end)
    totals: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for p in last_items:
        totals[p.group][0] += p.amount
    for p in this_items:
        totals[p.group][1] += p.amount
    lines = [
        CompareLine(name, last, this)
        for name, (last, this) in totals.items()
        if last > 0 or this > 0
    ]
    lines.sort(key=lambda c: (-max(c.last, c.this), c.name))
    return (
        YearCompare(
            year=year,
            last_year=year - 1,
            start=start,
            end=today,
            lines=tuple(lines),
            before_last=sum((p.amount for p in last_items), ZERO),
            before_this=sum((p.amount for p in this_items), ZERO),
            paid_back_last=_paid_back(posted, last_start, last_end),
            paid_back_this=_paid_back(posted, start, today),
            everyday_last=_everyday(last_items),
            everyday_this=_everyday(this_items),
        ),
        "",
    )


def build_year(
    *,
    today: date,
    posted: Sequence[Transaction],
    accounts: Mapping[str, Account],
    hidden: bool = False,
    month: Month | None = None,
) -> YearView:
    """The year so far, or with ``month`` one month of any year (to today, if it's this one)."""
    posted = [t for t in posted if not t.pending]
    year = month.year if month else today.year
    every = purchases(posted, accounts, date(1900, 1, 1), today)
    first = min((p.txn.posted for p in every), default=None)
    if month is None:
        start = max(date(year, 1, 1), first) if first else date(year, 1, 1)
        end = today
    else:
        start = max(month.first_day, first) if first else month.first_day
        end = min(month.last_day, today)
    items = [p for p in every if start <= p.txn.posted <= end]
    total = sum((p.amount for p in items), ZERO)
    days = max(1, (end - start).days + 1)
    by_account: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for p in items:
        account = accounts.get(p.txn.account_id)
        if account is not None and p.amount > 0:
            by_account[account.name] += p.amount
    if month is None:
        compare, note = _compare(posted, accounts, today, first)
        year_items = None
    else:
        compare, note = None, ""
        year_items = [p for p in every if p.txn.posted.year == year]
    period_start = month.first_day if month else date(year, 1, 1)
    return YearView(
        year=year,
        start=start,
        end=end,
        records_start=start if first and first > period_start else None,
        total=total,
        groups=tuple(_group_cards(items, total, year, days, hidden, year_items)),
        facts=tuple(
            fun_facts(
                items,
                days,
                hidden,
                f"in {calendar.month_name[month.month]}" if month else "so far this year",
            )
        ),
        paid_back=_paid_back(posted, start, end),
        refunds=-sum((p.amount for p in items if p.amount < 0), ZERO),
        accounts=tuple(sorted(by_account, key=lambda a: -by_account[a])),
        compare=compare,
        compare_note=note,
        month=month,
        so_far=end == today,
    )


def spending_months(
    posted: Sequence[Transaction], accounts: Mapping[str, Account], today: date
) -> list[Month]:
    """Months with spending this year and last, newest first: the choices beside the year."""
    seen = {
        Month.of(p.txn.posted)
        for p in purchases(
            [t for t in posted if not t.pending], accounts, date(today.year - 1, 1, 1), today
        )
        if p.amount > 0
    }
    return sorted(seen, reverse=True)


def basis_note(v: YearView, hidden: bool) -> str:
    """What the year's figures include, in plain words."""
    where = _and(list(v.accounts[:3])) + (" and others" if len(v.accounts) > 3 else "")
    since = f" (your records start {_short(v.records_start)})" if v.records_start else ""
    back = (
        f" Friends paid you back {fmt.money(v.paid_back, hidden=hidden)}, which isn’t taken "
        "off here."
        if v.paid_back > 0
        else ""
    )
    return (
        f"Purchases and bills on {where or 'your accounts'}, {v.period}{since}, after merchant "
        f"refunds but before friends paid you back.{back} Transfers, investing and card payments "
        "are never counted. Click a category to jump to it."
    )


def year_summary(v: YearView, hidden: bool) -> str:
    where = f"in {v.name}"
    if v.total <= 0 or not v.groups:
        return f"No spending recorded {where} yet." if v.so_far else f"No spending {where}."
    top = v.groups[0]
    # Finances and This month count spending after friends pay you back; say so when this
    # figure is before that, so the same words never carry two amounts.
    before = " before friends paid you back" if v.paid_back > 0 else ""
    text = (
        f"You’ve spent {fmt.money(v.total, hidden=hidden)} {where} so far{before}. "
        if v.so_far
        else f"You spent {fmt.money(v.total, hidden=hidden)} {where}{before}. "
    ) + f"{top.name} is the biggest share, at {top.share:.0%}"
    if len(v.groups) > 1:
        second = v.groups[1]
        text += f", then {second.name.lower()} at {second.share:.0%}"
    return text + "."


def compare_summary(v: YearView, hidden: bool) -> str:
    c = v.compare
    if c is None:
        return v.compare_note
    if c.before_last <= 0:
        return f"Nothing was spent in the same days of {c.last_year} to compare with."
    change = c.before_this / c.before_last - 1
    text = (
        f"From {c.period} you spent {abs(change):.0%} {'more' if change >= 0 else 'less'} "
        f"than in the same days of {c.last_year}, before friends paid you back."
    )
    rose = [line for line in c.lines if line.change > 0]
    if rose:
        top = max(rose, key=lambda line: line.change)
        text += f" {top.name} rose the most, by {fmt.money(top.change, hidden=hidden)}."
    return text


def signed_share(value: Decimal) -> str:
    """'+86%', '−9%', '0%'."""
    whole = round(value * 100)
    return "0%" if whole == 0 else f"{whole:+d}%".replace("-", "−")


def short_money(value: Decimal, hidden: bool, signed: bool = False) -> str:
    """'$8k', '+$247', '−$1.2k': for change labels."""
    if hidden:
        return fmt.HIDDEN
    sign = (
        ("+" if value > 0 else "−" if value < 0 else "") if signed else ("−" if value < 0 else "")
    )
    v = abs(value)
    if v >= 10000:
        body = f"${v / 1000:.0f}k"
    elif v >= 1000:
        body = f"${v / 1000:.1f}k".replace(".0k", "k")
    else:
        body = f"${v:,.0f}"
    return sign + body
