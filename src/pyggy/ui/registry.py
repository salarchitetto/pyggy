"""The list of tabs. A new tab module is added here."""

from __future__ import annotations

from pyggy.ui.pages.accounts import AccountsPage
from pyggy.ui.pages.connections import ConnectionsPage
from pyggy.ui.pages.finances import FinancesPage
from pyggy.ui.pages.goals import GoalsPage
from pyggy.ui.pages.home import HomePage
from pyggy.ui.pages.investments import InvestmentsPage
from pyggy.ui.pages.placeholder import PlaceholderPage
from pyggy.ui.pages.profile import ProfilePage
from pyggy.ui.pages.quit import QuitPage
from pyggy.ui.pages.retirement import RetirementPage
from pyggy.ui.pages.settings import SettingsPage
from pyggy.ui.pages.suggestions import SuggestionsPage
from pyggy.ui.pages.this_month import ThisMonthPage
from pyggy.ui.pages.where_it_went import WhereItWentPage
from pyggy.ui.tab_host import TabSpec


def _placeholder(title: str, milestone: str, icon: str) -> TabSpec:
    note = (
        f"Coming in {milestone}. Before it's built, Claude will check the layout with you. "
        "The final look will come from your design."
    )
    return TabSpec(
        title.lower().replace(" ", "-"),
        title,
        lambda w: PlaceholderPage(w, title, note),
        icon=icon,
    )


# Order follows the design's sidebar. Review, Transactions and Profile are interim tabs:
# Review/Transactions move into "Where it went", Profile into first run (decisions, round 5).
TAB_SPECS: tuple[TabSpec, ...] = (
    TabSpec("finances", "Finances", FinancesPage, icon="finances"),
    TabSpec("this-month", "This month", ThisMonthPage, icon="this-month"),
    TabSpec("where-it-went", "Where it went", WhereItWentPage, icon="where-it-went"),
    TabSpec("retirement", "Retirement", RetirementPage, icon="retirement"),
    TabSpec("investments", "Investments", InvestmentsPage, icon="investments"),
    TabSpec("quit", "When to quit", QuitPage, icon="quit"),
    TabSpec("goals", "Goals", GoalsPage, icon="goals"),
    TabSpec("home", "Home", HomePage, icon="home"),
    TabSpec("suggestions", "Suggestions", SuggestionsPage, icon="suggestions"),
    TabSpec("accounts", "Accounts", AccountsPage, toggleable=False, icon="accounts"),
    TabSpec("connections", "Connections", ConnectionsPage, toggleable=False, icon="connections"),
    TabSpec("profile", "Household", ProfilePage, toggleable=False, icon="review"),
    TabSpec("settings", "Settings", SettingsPage, toggleable=False, icon="settings"),
)
