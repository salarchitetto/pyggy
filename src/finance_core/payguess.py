"""Paycheck settings worked out from what's known, so 401(k) money counts without anyone
filling in a payroll form.

- How often you're paid comes from the paychecks landing in checking (the gaps between them).
  With fewer than two paychecks seen, every two weeks is assumed and said so.
- Your amount per paycheck and the employer match come from your setup answer.
- Contributions stop at the IRS limit for the year, as a real plan does. When the answer would
  reach the limit before the year ends, most plans spread it instead (a percentage set to last the
  year, so every paycheck keeps its match): the limit is spread over the year's paychecks, unless
  take-home visibly rose after the date the answer would have reached it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from statistics import median

from finance_core.dates import PayFrequency, pay_dates
from finance_core.models import Owner
from finance_core.payroll import PayrollConfig

ZERO = Decimal(0)
PER_YEAR = {
    PayFrequency.WEEKLY: 52,
    PayFrequency.BIWEEKLY: 26,
    PayFrequency.SEMIMONTHLY: 24,
    PayFrequency.MONTHLY: 12,
}


@dataclass(frozen=True)
class GuessedPay:
    config: PayrollConfig  # this year's
    frequency_seen: bool  # False: fewer than two paychecks, every two weeks assumed
    note: str
    configs: tuple[PayrollConfig, ...] = ()  # one a year, oldest first, the last open-ended


def paydays(deposits: Sequence[tuple[date, Decimal]]) -> list[date]:
    """Paychecks among money coming in: the larger regular deposits (at least half the biggest),
    one a day."""
    if not deposits:
        return []
    top = max(a for _d, a in deposits)
    days = sorted({d for d, a in deposits if a >= top / 2})
    return days


def frequency(days: Sequence[date]) -> PayFrequency | None:
    if len(days) < 2:
        return None
    gaps = [(b - a).days for a, b in pairwise(days) if (b - a).days > 2]
    if not gaps:
        return None
    g = median(gaps)
    if g <= 9:
        return PayFrequency.WEEKLY
    if g <= 14.5:
        return PayFrequency.BIWEEKLY
    if g <= 20:
        return PayFrequency.SEMIMONTHLY
    return PayFrequency.MONTHLY


def from_answers(
    *,
    gross_income: Decimal | None,
    per_paycheck: Decimal | None,
    match_pct: Decimal | None,
    days: Sequence[date],
    year_limit: Decimal | None,
    today: date,
    owner: Owner = Owner.PERSON_1,
    deposits: Sequence[tuple[date, Decimal]] = (),
    limits_by_year: Mapping[int, Decimal] | None = None,
    pct_of_pay: Decimal | None = None,
) -> GuessedPay | None:
    """Paycheck settings from the setup answer ("How much each paycheck, and what's the match?").
    ``match_pct`` is the employer's match as a share of pay (6 means up to 6% of pay).

    One setting per year from two years back: each year has its own limit, and whether an
    answer past the limit stops early or is spread is decided from that year's paychecks (a
    year with nothing to go on follows the latest year that has)."""
    freq = frequency(days)
    seen = freq is not None
    freq = freq or PayFrequency.BIWEEKLY
    n = PER_YEAR[freq]
    if pct_of_pay and pct_of_pay > 0 and gross_income:
        # "10% of each paycheck": a share of pay before tax, whatever the paycheck size.
        per_paycheck = (gross_income / n * pct_of_pay / 100).quantize(Decimal("0.01"))
    if not per_paycheck or per_paycheck <= 0:
        return None
    gross = (gross_income / n) if gross_income else per_paycheck * 10
    anchor = max(days) if days else today
    cap = (match_pct / 100) if match_pct else ZERO
    years = range(today.year - 2, today.year + 1)

    def limit_of(year: int) -> Decimal | None:
        return (limits_by_year or {}).get(year, year_limit)

    evidence = {}
    for y in years:
        lim = limit_of(y)
        if lim is not None and per_paycheck * n > lim:
            evidence[y] = stopped_early(freq, anchor, per_paycheck, lim, deposits, today, y)
    latest = next((evidence[y] for y in reversed(years) if evidence.get(y) is not None), False)

    configs = []
    spread_now = False
    for y in years:
        lim = limit_of(y)
        amount = per_paycheck
        spread = False
        if lim is not None and per_paycheck * n > lim:
            early = evidence.get(y)
            spread = not (latest if early is None else early)
            if spread:
                amount = (lim / n).quantize(Decimal("0.01"))
        spread_now = spread
        configs.append(
            PayrollConfig(
                owner=owner,
                frequency=freq,
                anchor_payday=anchor,
                gross_per_paycheck=gross.quantize(Decimal("0.01")),
                employee_pretax=amount,
                match_rate=Decimal(1) if cap else ZERO,
                match_cap_pct=cap,
                annual_employee_limit=lim,
                start=date(y, 1, 1),
                end=None if y == today.year else date(y, 12, 31),
            )
        )
    how = {
        PayFrequency.WEEKLY: "every week",
        PayFrequency.BIWEEKLY: "every two weeks",
        PayFrequency.SEMIMONTHLY: "twice a month",
        PayFrequency.MONTHLY: "once a month",
    }[freq]
    note = (
        f"401(k) from your setup answer, paid {how}"
        + ("" if seen else " (assumed until Pyggy sees two paychecks)")
        + (
            ". Your answer would pass the yearly limit, so the limit is spread over the year's"
            " paychecks, since your take-home hasn't gone up the way it would if it stopped early"
            if spread_now
            else ""
        )
        + "."
    )
    return GuessedPay(configs[-1], seen, note, tuple(configs))


def stopped_early(
    freq: PayFrequency,
    anchor: date,
    per_paycheck: Decimal,
    year_limit: Decimal,
    deposits: Sequence[tuple[date, Decimal]],
    today: date,
    year: int,
) -> bool | None:
    """Whether that year's paychecks show the 401(k) stopping once the answer reached the limit:
    take-home after that date at least a quarter of the contribution above take-home before it.
    None when there are no paychecks on both sides of that date."""
    pay_days = set(paydays(deposits))
    pay = [(d, a) for d, a in deposits if d in pay_days and d.year == year]
    k = math.ceil(year_limit / per_paycheck)  # paychecks needed to reach the limit
    days = pay_dates(freq, anchor, date(year, 1, 1), min(date(year, 12, 31), today))
    if len(days) <= k:
        return None
    stop = days[k - 1]
    before = [a for d, a in pay if stop - timedelta(days=120) <= d <= stop]
    after = [a for d, a in pay if d > stop]
    if not before or not after:
        return None
    return median(after) - median(before) >= per_paycheck / 4
