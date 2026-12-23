"""What you're looking for: what goes with a search, and what filters the saved homes."""

from dataclasses import dataclass
from decimal import Decimal

from finance_core.home_search import HomeSearch


@dataclass
class Home:
    price: Decimal | None = Decimal(500000)
    bedrooms: Decimal | None = Decimal(3)
    bathrooms: Decimal | None = Decimal(2)
    square_feet: int | None = 1800
    lot_size: int | None = 8000
    year_built: int | None = 1985
    property_type: str = "Single Family"
    days_on_market: int | None = 12


def test_nothing_chosen_sends_nothing_and_hides_nothing():
    s = HomeSearch()
    assert s.search_params() == {}
    assert s.matches(Home())


def test_sent_filters_use_rentcasts_range_form():
    s = HomeSearch(types=("Townhouse",), price_min=Decimal(300000), price_max=Decimal(650000))
    assert s.search_params(Decimal(900000)) == {
        "propertyType": "Townhouse",
        "price": "300000:650000",  # your highest price wins over what you can afford
    }
    assert HomeSearch(beds_min=Decimal("2")).search_params() == {"bedrooms": "2:*"}


def test_highest_price_follows_what_you_can_afford_after_over_asking():
    s = HomeSearch()
    assert s.top_price(Decimal(550000), Decimal(0)) == Decimal(605000)  # +10% headroom
    assert s.top_price(None, Decimal(0)) is None


def test_saved_homes_are_filtered_but_missing_figures_never_hide_a_home():
    s = HomeSearch(
        baths_min=Decimal("2.5"),
        lot_min_acres=Decimal("0.25"),
        year_min=1990,
        listed_within_days=7,
    )
    assert not s.matches(Home())
    blank = Home(bathrooms=None, lot_size=None, year_built=None, days_on_market=None)
    assert s.matches(blank)
    assert not HomeSearch(types=("Condo",)).matches(Home())
    assert not HomeSearch().matches(Home(), top=Decimal(400000))


def test_round_trips_through_the_saved_setting():
    s = HomeSearch(
        ("Condo",), Decimal(1), None, Decimal(2), Decimal("1.5"), 900, Decimal("0.1"), 2000, 30
    )
    assert HomeSearch.from_setting(s.to_setting()) == s
    assert HomeSearch.from_setting({"types": ["Castle"]}).types == ()
