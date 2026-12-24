"""Plain data for the Buy a home tab: inputs, defaults from linked data, towns and listings."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from finance_core.home import (
    HomeAssumptions,
    HomeInputs,
    RetirementImpact,
    max_price,
    monthly_cost,
    retirement_impact,
)
from finance_core.home_search import HomeSearch
from finance_core.reference import CountyRate, TownRate, property_tax_rate
from finance_core.retirement import enough_target
from finance_core.tax import FilingStatus, TaxYear, choose_year, filing_status_for_year

ZERO = Decimal(0)
DEFAULT_RATE = Decimal("0.065")
DEFAULT_TAX = Decimal("0.02")
OUTLOOK_MONTHS = 720  # as far ahead as Retirement looks


@dataclass(frozen=True)
class TownRow:
    name: str
    state: str
    county: str
    typical_price: Decimal | None
    price_source: str  # "Zillow, Nov 2026" or "you"
    one_year: Decimal | None
    tax_rate: Decimal
    tax_source: str
    over_asking: Decimal
    commute: int | None
    notes: str
    monthly: Decimal | None = None  # typical home, at the calculator's settings
    limit_price: Decimal | None = None  # most you could pay here within your limit
    in_limit: int = 0  # listings within your limit
    listings: int = 0


@dataclass(frozen=True)
class ListingRow:
    id: str
    address: str
    town: str
    price: Decimal | None
    likely: Decimal | None  # after the town's typical % over asking
    beds: Decimal | None
    baths: Decimal | None
    square_feet: int | None
    days: int | None
    url: str
    monthly: Decimal | None = None
    within: bool = False
    against_typical: Decimal | None = None


@dataclass(frozen=True)
class HomeData:
    today: date
    settings: Mapping[str, Any]
    rate_default: Decimal
    rate_source: str
    rent: Decimal  # household rent a month (typical month)
    user_share: Decimal
    cash: Decimal
    monthly_spending: Decimal
    invested: Decimal
    monthly_invest: Decimal
    retirement_spending: Decimal
    gross_household: Decimal
    taxable_gain_share: Decimal
    ltcg_rate: Decimal
    towns: tuple[TownRow, ...]
    listings: tuple[ListingRow, ...]
    assumptions: HomeAssumptions = field(default_factory=HomeAssumptions)
    zillow_month: str = ""
    filtered_out: int = 0  # saved homes hidden by what you're looking for
    # Rent before a partner's share comes off (Finances shows the share you pay)
    rent_is_household: bool = False
    # Retirement's settings, so "keep renting" reaches "enough" the year Retirement says
    growth: Decimal = Decimal("0.07")
    inflation: Decimal = Decimal("0.025")
    enough_multiple: Decimal = Decimal(25)
    lumps: tuple[Any, ...] = ()  # college draws, as on Retirement
    freed_childcare: tuple[tuple[int, Decimal], ...] = ()  # invested only when ticked

    @property
    def enough(self) -> Decimal:
        """Retirement's "enough": its multiple of yearly spending in retirement."""
        return enough_target(self.retirement_spending, self.enough_multiple)

    def impact(
        self,
        inputs: HomeInputs,
        *,
        invest_freed: bool = False,
        partner_monthly: Decimal = ZERO,
    ) -> RetirementImpact:
        """Keep renting vs buy, from the same start as Retirement (invested, investing a
        month, growth, inflation, college draws and the two ticks), so "keep renting" reaches
        "enough" in the year Retirement and Today show."""
        extra = list(self.freed_childcare) if invest_freed else []
        if partner_monthly:
            extra.append((1, partner_monthly))
        return retirement_impact(
            inputs,
            invested=self.invested,
            monthly_invest=self.monthly_invest,
            rent=self.rent,
            growth=self.growth,
            inflation=self.inflation,
            enough=self.enough,
            start_year=self.today.year,
            months=OUTLOOK_MONTHS,
            lumps=self.lumps,
            extra=extra,
            start=self.today,
        )

    @property
    def rent_label(self) -> str:
        """What the rent figure is: the whole rent when a partner pays part of it."""
        return "household rent" if self.rent_is_household else "rent"

    @property
    def emergency_fund(self) -> Decimal:
        """Cash kept back for emergencies: the months the household chose in setup, or 6,
        of spending in a usual month."""
        return self.monthly_spending * self.assumptions.emergency_months

    @property
    def search(self) -> HomeSearch:
        return HomeSearch.from_setting(self.settings.get("search"))

    def inputs(
        self,
        price: Decimal,
        down_pct: Decimal,
        rate: Decimal,
        tax_rate: Decimal,
        hoa: Decimal = ZERO,
    ) -> HomeInputs:
        return HomeInputs(price, down_pct, rate, tax_rate, hoa, self.user_share, self.assumptions)

    def monthly_limit(self) -> Decimal:
        """What a home may cost a month: the limit you set; else 1.4 x today's rent; else,
        with rent unknown, the lenders' usual 28% of gross monthly income. Never a silent $0
        while income is known."""
        saved = self.settings.get("monthly_limit")
        if saved:
            return Decimal(str(saved))
        if self.rent > 0:
            return (self.rent * Decimal("1.4")).quantize(Decimal(100))
        return (self.gross_household / 12 * Decimal("0.28")).quantize(Decimal(100))


def _emergency_months(profile: Mapping[str, Any]) -> int:
    """The emergency cushion the household chose in setup, else 6 months."""
    default = HomeAssumptions().emergency_months
    try:
        months = int(str(profile.get("emergency_months") or "").split()[0])
    except (ValueError, IndexError):
        return default
    return months if months > 0 else default


def _gross(profile: Mapping[str, Any]) -> Decimal:
    total = Decimal(str(profile.get("gross_income") or 0))
    partner = profile.get("partner")
    if isinstance(partner, dict) and partner.get("gross_income"):
        total += Decimal(str(partner["gross_income"]))
    return total


def _ltcg_rate(profile: Mapping[str, Any], years: Mapping[int, TaxYear], today: date) -> Decimal:
    """Federal long-term gains rate at the household's income (0%, 15% or 20%)."""
    if not years:
        return Decimal("0.15")
    ty = choose_year(years, today.year).tax_year
    partner = profile.get("partner") if isinstance(profile.get("partner"), dict) else None
    married = (
        date.fromisoformat(partner["marriage_date"])
        if partner and partner.get("marriage_date")
        else None
    )
    status = filing_status_for_year(today.year, married_on=married)
    income = (
        _gross(profile)
        if status is FilingStatus.MFJ
        else Decimal(str(profile.get("gross_income") or 0))
    )
    taxable = max(ZERO, income - ty.standard_deduction[status])
    if taxable <= ty.ltcg_zero_max[status]:
        return ZERO
    return Decimal("0.15") if taxable <= ty.ltcg_fifteen_max[status] else Decimal("0.20")


def build_home(
    *,
    today: date,
    settings: Mapping[str, Any],
    profile: Mapping[str, Any],
    fred_rate: tuple[Decimal, date] | None,
    rent: Decimal,
    cash: Decimal,
    monthly_spending: Decimal,
    invested: Decimal,
    monthly_invest: Decimal,
    retirement_spending: Decimal,
    taxable_gain_share: Decimal,
    tax_years: Mapping[int, TaxYear],
    towns_raw: Sequence[Mapping[str, Any]],
    town_values: Mapping[str, Any],
    listings_raw: Sequence[Any],
    nj_towns: Sequence[TownRate],
    counties: Sequence[CountyRate],
    rent_is_household: bool = False,
    retirement: Any = None,
) -> HomeData:
    """``rent``: rent in a usual month, the household's whole rent (``rent_is_household``)
    when a partner pays part. ``retirement``: Retirement's data, for its growth, inflation,
    "enough" multiple and college draws."""
    partner = profile.get("partner") if isinstance(profile.get("partner"), dict) else None
    share = Decimal(1)
    if partner and partner.get("rent_share_pct"):
        share = 1 - Decimal(str(partner["rent_share_pct"])) / 100
    elif partner and partner.get("split"):  # starts from the split they chose
        split = partner["split"]
        own = Decimal(str(profile.get("gross_income") or 0))
        theirs = Decimal(str(partner.get("gross_income") or 0))
        if split == "Half each":
            share = Decimal("0.5")
        elif split == "By income" and own + theirs > 0:
            share = (own / (own + theirs)).quantize(Decimal("0.01"))
    rate, source = (
        (fred_rate[0] / 100, f"{fred_rate[1]:%b} {fred_rate[1].day} rates")
        if fred_rate
        else (DEFAULT_RATE, "a typical rate; add a FRED key for today's")
    )
    data = HomeData(
        today=today,
        settings=dict(settings),
        rate_default=rate,
        rate_source=source,
        rent=rent,
        user_share=share,
        cash=cash,
        monthly_spending=monthly_spending,
        invested=invested,
        monthly_invest=monthly_invest,
        retirement_spending=retirement_spending,
        gross_household=_gross(profile),
        taxable_gain_share=taxable_gain_share,
        ltcg_rate=_ltcg_rate(profile, tax_years, today),
        towns=(),
        listings=(),
        assumptions=HomeAssumptions(emergency_months=_emergency_months(profile)),
        rent_is_household=rent_is_household,
        **(
            {
                "growth": retirement.growth_default,
                "inflation": retirement.inflation,
                "enough_multiple": retirement.enough_multiple,
                "lumps": tuple(retirement.college_lumps),
                "freed_childcare": tuple(retirement.freed_childcare),
            }
            if retirement is not None
            else {}
        ),
    )
    down = Decimal(str(settings.get("down_pct", "0.10")))
    chosen_rate = Decimal(str(settings["rate"])) if settings.get("rate") else rate
    limit = data.monthly_limit()

    towns: list[TownRow] = []
    zillow_month = ""
    for t in towns_raw:
        name, state = str(t.get("name", "")), str(t.get("state", "")).upper()
        county = str(t.get("county", ""))
        value = town_values.get(f"{name.lower()}|{state}")
        price, price_source, one_year = None, "", None
        if t.get("price"):
            price, price_source = Decimal(str(t["price"])), "you"
        elif value is not None:
            price, one_year = value.value, value.one_year_change
            zillow_month = date.fromisoformat(value.month).strftime("%b %Y")
            price_source = f"Zillow, {zillow_month}"
            county = county or value.county
        if t.get("tax_rate"):
            tax, tax_source = Decimal(str(t["tax_rate"])) / 100, "you"
        else:
            hit = property_tax_rate(name, state, county or None, nj_towns, counties)
            tax, tax_source = (
                (hit.rate_pct / 100, hit.label)
                if hit
                else (DEFAULT_TAX, "a typical rate; enter this town's")
            )
        over = Decimal(str(t.get("over_asking", 0))) / 100
        monthly = None
        limit_price = None
        if price:
            monthly = monthly_cost(
                data.inputs(offer_price(price, over), down, chosen_rate, tax)
            ).total
        if limit > 0:  # needs no typical price: only the limit, down payment, rate and tax
            limit_price = max_price(limit, down, chosen_rate, tax, assumptions=data.assumptions)
        towns.append(
            TownRow(
                name,
                state,
                county,
                price,
                price_source,
                one_year,
                tax,
                tax_source,
                over,
                int(t["commute"]) if t.get("commute") else None,
                str(t.get("notes", "")),
                monthly,
                limit_price,
            )
        )

    by_town = {tr.name.lower(): tr for tr in towns}
    listings: list[ListingRow] = []
    search = HomeSearch.from_setting(data.settings.get("search"))
    filtered_out = 0
    for raw in listings_raw:
        rec = raw.record
        if not search.matches(rec, search.price_max):
            filtered_out += 1
            continue
        town = by_town.get(rec.city.lower())
        over = town.over_asking if town else ZERO
        tax = town.tax_rate if town else DEFAULT_TAX
        likely = offer_price(rec.price, over) if rec.price else None
        monthly = (
            monthly_cost(data.inputs(likely, down, chosen_rate, tax, rec.hoa_monthly or ZERO)).total
            if likely
            else None
        )
        against = (
            (rec.price / town.typical_price - 1)
            if (town and town.typical_price and rec.price)
            else None
        )
        listings.append(
            ListingRow(
                raw.id,
                rec.address,
                rec.city,
                rec.price,
                likely,
                rec.bedrooms,
                rec.bathrooms,
                rec.square_feet,
                rec.days_on_market,
                getattr(raw, "url", "") or "",
                monthly,
                monthly is not None and monthly <= limit,
                against,
            )
        )
    counted = []
    for tr in towns:
        mine = [ln for ln in listings if ln.town.lower() == tr.name.lower()]
        counted.append(
            TownRow(
                **{
                    **tr.__dict__,
                    "in_limit": sum(1 for m in mine if m.within),
                    "listings": len(mine),
                }
            )
        )
    return HomeData(
        **{
            **data.__dict__,
            "towns": tuple(counted),
            "listings": tuple(listings),
            "zillow_month": zillow_month,
            "filtered_out": filtered_out,
        }
    )


def home_summary(
    price: Decimal, monthly: Decimal, rent: Decimal, years: tuple[int | None, ...], money: Any
) -> str:
    """Home summary template (canvas note "sh").

    1. A {price} home would cost about {monthly cost} a month, est., {difference} {more | less}
       than rent.
    2. You'd reach "enough" in {year} counting equity, {year} without it, or {year} renting.
       Not reached in 30 years: after 2056.
    """
    diff = monthly - rent
    first = (
        f"A {money(price)} home would cost about {money(monthly)} a month, est., "
        f"{money(abs(diff))} {'more' if diff >= 0 else 'less'} than rent."
    )
    equity, without, renting = (str(y) if y else "after 2056" for y in years)
    return (
        f"{first} You’d reach “enough” in {equity} counting equity, {without} without it, "
        f"or {renting} renting."
    )


def town_summary(data: HomeData) -> str:
    """By-town summary template (canvas note "sh2")."""
    total = len(data.listings)
    fit = [ln for ln in data.listings if ln.within]
    if not total:
        return "No homes for sale saved yet. Search a town, paste a listing link, or import a file."
    if not fit:
        return f"None of the {total} homes for sale fit your limit at these settings."
    most = max(data.towns, key=lambda t: t.in_limit, default=None)
    trip = min(
        (t for t in data.towns if t.commute is not None), key=lambda t: t.commute or 0, default=None
    )
    text = f"{len(fit)} of {total} homes for sale fit your limit."
    if most and most.in_limit:
        text += f" {most.name} has the most, with {most.in_limit}"
        if trip:
            text += f", and {trip.name} has the shortest trip to work, {trip.commute} minutes."
        else:
            text += "."
    return text


def offer_price(listing: Decimal, over: Decimal) -> Decimal:
    """The listing price plus the town's typical % over asking, rounded to $100. Every
    monthly cost, limit check and count uses it; the listing price stays as published."""
    return (listing * (1 + over) / 100).quantize(Decimal(1)) * 100
