"""The list of tabs. A new tab module is added here."""

from __future__ import annotations

from pyggy.ui.pages.accounts import AccountsPage
from pyggy.ui.pages.assistant import AssistantPage
from pyggy.ui.pages.assistant_settings import AssistantSettingsPage
from pyggy.ui.pages.connections import ConnectionsPage
from pyggy.ui.pages.finances import FinancesPage
from pyggy.ui.pages.goals import GoalsPage
from pyggy.ui.pages.home import HomePage
from pyggy.ui.pages.invested import InvestedPage
from pyggy.ui.pages.investments import InvestmentsPage
from pyggy.ui.pages.net_worth import NetWorthPage
from pyggy.ui.pages.placeholder import PlaceholderPage
from pyggy.ui.pages.profile import ProfilePage
from pyggy.ui.pages.property import PropertyPage
from pyggy.ui.pages.quit import QuitPage
from pyggy.ui.pages.retirement import RetirementPage
from pyggy.ui.pages.settings import SettingsPage
from pyggy.ui.pages.suggestions import SuggestionsPage
from pyggy.ui.pages.this_month import ThisMonthPage
from pyggy.ui.pages.today import TodayPage
from pyggy.ui.pages.where_it_went import WhereItWentPage
from pyggy.ui.pages.your_profile import YourProfilePage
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
    TabSpec(
        "today",
        "Today",
        TodayPage,
        icon="today",
        empty=(
            "Your morning summary appears here: what changed, your holdings, this week’s "
            "bills and what needs you. Link an account or add one by hand to start."
        ),
    ),
    TabSpec(
        "finances",
        "Finances",
        FinancesPage,
        icon="finances",
        empty=(
            "Your net worth, cash runway, budget and upcoming bills appear here "
            "once an account is linked or added."
        ),
    ),
    TabSpec(
        "this-month",
        "This month",
        ThisMonthPage,
        icon="this-month",
        empty=(
            "This month’s spending against a budget drafted from your history "
            "appears here once purchases come in."
        ),
    ),
    TabSpec(
        "where-it-went",
        "Where it went",
        WhereItWentPage,
        icon="where-it-went",
        empty=(
            "Spending by category and merchant, and purchases to check, appear here "
            "once purchases come in."
        ),
    ),
    TabSpec(
        "retirement",
        "Retirement",
        RetirementPage,
        icon="retirement",
        empty=(
            "Your progress to “enough” and the year you could reach it appear here "
            "once investment accounts are added."
        ),
    ),
    TabSpec(
        "quit",
        "When to quit",
        QuitPage,
        icon="quit",
        empty=("The date you could quit appears here once your investments and spending are in."),
    ),
    TabSpec(
        "investments",
        "Investments",
        InvestmentsPage,
        icon="investments",
        empty=(
            "Holdings, gains and income appear here once a brokerage or retirement "
            "account is linked or imported."
        ),
    ),
    TabSpec("goals", "Goals", GoalsPage, icon="goals"),
    TabSpec("home", "Buy a home", HomePage, icon="home", homes="buy"),
    TabSpec("property", "Property", PropertyPage, icon="property", homes="property"),
    TabSpec("suggestions", "Suggestions", SuggestionsPage, icon="suggestions"),
    # Shown only when the assistant is on (Settings): see MainWindow.visible_specs.
    TabSpec("assistant", "Assistant", AssistantPage, toggleable=False, icon="assistant"),
    TabSpec("accounts", "Accounts", AccountsPage, toggleable=False, icon="accounts"),
    TabSpec("connections", "Connections", ConnectionsPage, toggleable=False, icon="connections"),
    TabSpec("profile", "Household", ProfilePage, toggleable=False, icon="review"),
    TabSpec("settings", "Settings", SettingsPage, toggleable=False, icon="settings"),
)


# Sub-pages: opened from a tab (with a link back), never listed in the sidebar.
SUB_SPECS: tuple[TabSpec, ...] = (
    TabSpec("your-profile", "Your profile", YourProfilePage, parent="settings", icon="profile"),
    TabSpec(
        "assistant-settings",
        "Settings, Assistant",
        AssistantSettingsPage,
        parent="settings",
        icon="assistant",
    ),
    TabSpec("net-worth", "Net worth", NetWorthPage, parent="finances", icon="finances"),
    TabSpec("invested", "Money invested", InvestedPage, parent="investments", icon="investments"),
)
