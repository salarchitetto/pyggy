"""The list of tabs. A new tab module is added here."""

from __future__ import annotations

from pyggy.ui.pages.accounts import AccountsPage
from pyggy.ui.pages.connections import ConnectionsPage
from pyggy.ui.pages.overview import OverviewPage
from pyggy.ui.pages.placeholder import PlaceholderPage
from pyggy.ui.pages.profile import ProfilePage
from pyggy.ui.pages.settings import SettingsPage
from pyggy.ui.pages.transactions import ReviewPage, TransactionsPage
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
    TabSpec("overview", "Finances", OverviewPage, icon="finances"),  # interim content
    TabSpec("review", "Review", ReviewPage, toggleable=False, icon="review"),
    TabSpec(
        "transactions", "Transactions", TransactionsPage, toggleable=False, icon="where-it-went"
    ),
    _placeholder("Retirement", "the next milestones", "retirement"),
    _placeholder("Investments", "the next milestones", "investments"),
    _placeholder("Home", "the next milestones", "home"),
    TabSpec("accounts", "Accounts", AccountsPage, toggleable=False, icon="accounts"),
    TabSpec("connections", "Connections", ConnectionsPage, toggleable=False, icon="connections"),
    TabSpec("profile", "Profile", ProfilePage, toggleable=False, icon="goals"),
    TabSpec("settings", "Settings", SettingsPage, toggleable=False, icon="settings"),
)
