"""Paycheck settings worked out from what's known, so 401(k) money counts without anyone
filling in a payroll form.

- How often you're paid comes from the paychecks landing in checking (the gaps between them).
  With fewer than two paychecks seen, every two weeks is assumed and said so.
- Your amount per paycheck and the employer match come from your setup answer.
- Contributions stop at the IRS limit for the year, as a real plan does.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise
from statistics import median

from finance_core.dates import PayFrequency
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
    config: PayrollConfig
    frequency_seen: bool  # False: fewer than two paychecks, every two weeks assumed
    note: str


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
) -> GuessedPay | None:
    """Paycheck settings from the setup answer ("How much each paycheck, and what's the match?").
    ``match_pct`` is the employer's match as a share of pay (6 means up to 6% of pay)."""
    if not per_paycheck or per_paycheck <= 0:
        return None
    freq = frequency(days)
    seen = freq is not None
    freq = freq or PayFrequency.BIWEEKLY
    n = PER_YEAR[freq]
    gross = (gross_income / n) if gross_income else per_paycheck * 10
    anchor = max(days) if days else today
    cap = (match_pct / 100) if match_pct else ZERO
    config = PayrollConfig(
        owner=owner,
        frequency=freq,
        anchor_payday=anchor,
        gross_per_paycheck=gross.quantize(Decimal("0.01")),
        employee_pretax=per_paycheck,
        match_rate=Decimal(1) if cap else ZERO,
        match_cap_pct=cap,
        annual_employee_limit=year_limit,
        start=date(today.year - 2, 1, 1),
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
        + "."
    )
    return GuessedPay(config, seen, note)
