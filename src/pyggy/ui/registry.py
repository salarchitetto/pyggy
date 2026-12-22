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


def _placeholder(title: str, milestone: str) -> TabSpec:
    note = (
        f"Coming in {milestone}. Before it's built, Claude will check the layout with you. "
        "The final look will come from your design."
    )
    return TabSpec(
        title.lower().replace(" ", "-"),
        title,
        lambda w: PlaceholderPage(w, title, note),
    )


TAB_SPECS: tuple[TabSpec, ...] = (
    TabSpec("overview", "Overview (temporary)", OverviewPage),
    _placeholder("Finances", "M7"),
    _placeholder("Retirement", "M8"),
    _placeholder("Investments", "M9"),
    _placeholder("Home", "M10"),
    TabSpec("review", "Review", ReviewPage, toggleable=False),
    TabSpec("transactions", "Transactions", TransactionsPage, toggleable=False),
    TabSpec("accounts", "Accounts", AccountsPage, toggleable=False),
    TabSpec("connections", "Connections", ConnectionsPage, toggleable=False),
    TabSpec("profile", "Profile", ProfilePage, toggleable=False),
    TabSpec("settings", "Settings", SettingsPage, toggleable=False),
)
