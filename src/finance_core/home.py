"""Home buying: monthly cost, affordability, cash to close, and the effect on retirement.

How buying is counted (canvas note): the home is an asset, the loan is a debt, and the
monthly cost is an outgoing just like rent. All results are estimates.
Defaults (decision 16): insurance 0.35% of price a year, PMI 0.5% of the loan a year below
20% down (dropping at 78% loan-to-value), upkeep 1% of price a year, closing costs 3%.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from finance_core.retirement import LumpSum, Projection, month_to_date, project

ZERO = Decimal(0)
TIERS = (Decimal("0.25"), Decimal("0.28"), Decimal("0.33"))


@dataclass(frozen=True)
class HomeAssumptions:
    insurance_rate: Decimal = Decimal("0.0035")
    pmi_rate: Decimal = Decimal("0.005")
    upkeep_rate: Decimal = Decimal("0.01")
    closing_rate: Decimal = Decimal("0.03")
    growth_rate: Decimal = Decimal("0.03")  # home price, rent and running costs
    years: int = 30
    emergency_months: int = 6


@dataclass(frozen=True)
class HomeInputs:
    price: Decimal
    down_pct: Decimal  # 0.10 = 10%
    rate: Decimal  # mortgage rate, 0.0631 = 6.31%
    tax_rate: Decimal  # effective property tax a year, 0.0216 = 2.16%
    hoa_monthly: Decimal = ZERO
    user_share: Decimal = Decimal(1)  # the user's share of housing costs
    assumptions: HomeAssumptions = field(default_factory=HomeAssumptions)

    @property
    def down(self) -> Decimal:
        return self.price * self.down_pct

    @property
    def loan(self) -> Decimal:
        return self.price - self.down


def monthly_payment(principal: Decimal, annual_rate: Decimal, years: int = 30) -> Decimal:
    """Principal and interest on a fixed-rate loan."""
    n = years * 12
    if principal <= 0:
        return ZERO
    if annual_rate == 0:
        return principal / n
    r = annual_rate / 12
    return principal * r / (1 - (1 + r) ** -n)


def first_year_split(
    principal: Decimal, annual_rate: Decimal, years: int = 30
) -> tuple[Decimal, Decimal]:
    """Average monthly (interest, principal) over the first 12 payments."""
    payment = monthly_payment(principal, annual_rate, years)
    balance, interest_total = principal, ZERO
    r = annual_rate / 12
    for _ in range(12):
        interest = balance * r
        interest_total += interest
        balance -= payment - interest
    interest_avg = interest_total / 12
    return interest_avg, payment - interest_avg


@dataclass(frozen=True)
class MonthlyCost:
    interest: Decimal
    principal: Decimal
    tax: Decimal
    insurance: Decimal
    pmi: Decimal
    hoa: Decimal
    upkeep: Decimal

    @property
    def total(self) -> Decimal:
        return (
            self.interest
            + self.principal
            + self.tax
            + self.insurance
            + self.pmi
            + self.hoa
            + self.upkeep
        )

    @property
    def loan_payment(self) -> Decimal:
        return self.interest + self.principal

    @property
    def everything_else(self) -> Decimal:
        return self.total - self.loan_payment


def monthly_cost(i: HomeInputs) -> MonthlyCost:
    a = i.assumptions
    interest, principal = first_year_split(i.loan, i.rate, a.years)
    pmi = i.loan * a.pmi_rate / 12 if i.down_pct < Decimal("0.2") else ZERO
    return MonthlyCost(
        interest=interest,
        principal=principal,
        tax=i.price * i.tax_rate / 12,
        insurance=i.price * a.insurance_rate / 12,
        pmi=pmi,
        hoa=i.hoa_monthly,
        upkeep=i.price * a.upkeep_rate / 12,
    )


def max_price(
    monthly_limit: Decimal,
    down_pct: Decimal,
    rate: Decimal,
    tax_rate: Decimal,
    hoa_monthly: Decimal = ZERO,
    assumptions: HomeAssumptions | None = None,
) -> Decimal:
    """Highest price whose first-year monthly cost fits ``monthly_limit`` (bisection)."""
    a = assumptions or HomeAssumptions()
    lo, hi = ZERO, Decimal(20_000_000)
    for _ in range(60):
        mid = (lo + hi) / 2
        cost = monthly_cost(
            HomeInputs(mid, down_pct, rate, tax_rate, hoa_monthly, assumptions=a)
        ).total
        if cost > monthly_limit:
            hi = mid
        else:
            lo = mid
    if lo <= 1000:
        return lo.quantize(Decimal(1))
    return (lo / 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP) * 1000


@dataclass(frozen=True)
class Affordability:
    share_of_gross: Decimal  # housing cost / gross monthly income
    tiers: tuple[tuple[Decimal, Decimal], ...]  # (share, max price)


def affordability(i: HomeInputs, gross_yearly: Decimal) -> Affordability:
    monthly_gross = gross_yearly / 12
    cost = monthly_cost(i).total * i.user_share
    tiers = tuple(
        (
            t,
            max_price(
                monthly_gross * t / i.user_share if i.user_share else ZERO,
                i.down_pct,
                i.rate,
                i.tax_rate,
                i.hoa_monthly,
                i.assumptions,
            ),
        )
        for t in TIERS
    )
    return Affordability(cost / monthly_gross if monthly_gross else ZERO, tiers)


@dataclass(frozen=True)
class CashToClose:
    down: Decimal
    closing: Decimal
    available: Decimal  # cash above the emergency fund
    emergency_fund: Decimal

    @property
    def needed(self) -> Decimal:
        return self.down + self.closing

    @property
    def gap(self) -> Decimal:
        return max(ZERO, self.needed - self.available)


def cash_to_close(i: HomeInputs, cash: Decimal, monthly_spending: Decimal) -> CashToClose:
    emergency = monthly_spending * i.assumptions.emergency_months
    return CashToClose(
        i.down, i.price * i.assumptions.closing_rate, max(ZERO, cash - emergency), emergency
    )


@dataclass(frozen=True)
class GapOptions:
    months_saving: Decimal | None  # months of saving to close the gap
    sell_amount: Decimal  # investments to sell, including the tax on gains
    tax_on_gains: Decimal


def close_gap(
    gap: Decimal, monthly_saving: Decimal, gain_share: Decimal, tax_rate: Decimal
) -> GapOptions:
    """Saving up vs selling taxable investments (gain_share = gain / value of what's sold)."""
    if gap <= 0:
        return GapOptions(ZERO, ZERO, ZERO)
    keep = 1 - gain_share * tax_rate
    sell = gap / keep if keep > 0 else gap
    months = gap / monthly_saving if monthly_saving > 0 else None
    return GapOptions(months, sell, sell - gap)


def likely_price(list_price: Decimal, over_asking: Decimal) -> Decimal:
    """Bidding adjustment: the price a home is likely to sell for in that town."""
    return list_price * (1 + over_asking)


# -- retirement impact -----------------------------------------------------------------


@dataclass(frozen=True)
class RetirementImpact:
    rent: Projection  # keep renting
    buy: Projection  # investments after buying
    equity_real: tuple[Decimal, ...]  # home equity by month, today's dollars
    rent_year: int | None
    buy_year: int | None  # counting equity
    buy_year_without_equity: int | None


def amortize(loan: Decimal, rate: Decimal, months: int, years: int = 30) -> list[Decimal]:
    payment = monthly_payment(loan, rate, years)
    balance, out = loan, [loan]
    r = rate / 12
    for _ in range(months):
        if balance > 0:
            balance = max(ZERO, balance - (payment - balance * r))
        out.append(balance)
    return out


def retirement_impact(
    i: HomeInputs,
    *,
    invested: Decimal,
    monthly_invest: Decimal,
    rent: Decimal,
    growth: Decimal,
    inflation: Decimal,
    enough: Decimal,
    start_year: int,
    purchase_month: int = 0,
    months: int = 360,
    lumps: Sequence[LumpSum] = (),
    extra: Sequence[tuple[int, Decimal]] = (),
    start: date | None = None,
) -> RetirementImpact:
    """Rent and invest vs buy: the down payment and closing leave investments at purchase,
    and any monthly cost above rent comes out of monthly investing. Equity grows with the
    home price and the loan paydown. ``lumps`` and ``extra``: Retirement's college draws and
    extra investing, and ``start`` today, so that "keep renting" reaches "enough" in the year
    Retirement shows."""
    rent_proj = project(invested, monthly_invest, growth, inflation, months, lumps, extra)
    cost = monthly_cost(i).total * i.user_share
    above_rent = max(ZERO, cost - rent * i.user_share)
    upfront = (i.down + i.price * i.assumptions.closing_rate) * i.user_share
    buy_proj = project(
        invested,
        max(ZERO, monthly_invest - above_rent),
        growth,
        inflation,
        months,
        [*lumps, LumpSum(max(1, purchase_month), -upfront)],
        extra,
    )
    balances = amortize(i.loan, i.rate, months, i.assumptions.years)
    infl = 1 + float(inflation)
    home_growth = 1 + float(i.assumptions.growth_rate)
    equity = []
    for m in range(months + 1):
        if m < purchase_month:
            equity.append(ZERO)
            continue
        held = m - purchase_month
        value = float(i.price) * home_growth ** (held / 12)
        loan_left = float(balances[held]) if held < len(balances) else 0.0
        equity.append(
            Decimal(str(round((value - loan_left) * float(i.user_share) / infl ** (m / 12), 2)))
        )

    def year(values: Sequence[Decimal]) -> int | None:
        for m, v in enumerate(values):
            if v >= enough:
                return month_to_date(start, m).year if start else start_year + m // 12
        return None

    with_equity = [b + e for b, e in zip(buy_proj.real, equity, strict=False)]
    return RetirementImpact(
        rent_proj,
        buy_proj,
        tuple(equity),
        year(rent_proj.real),
        year(with_equity),
        year(buy_proj.real),
    )
