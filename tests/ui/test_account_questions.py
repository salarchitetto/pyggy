"""Setup's "What is each account?" and the Accounts tab's questions, on made-up data."""

from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QComboBox

from finance_core.models import AccountKind, Owner
from pyggy.connectors.base import ConnectorResult
from pyggy.connectors.plaid import mapping
from pyggy.context import REAL, AppContext
from pyggy.services.sync import store_result
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import MemorySecretStore
from pyggy.ui.account_questions import AnswerTable
from pyggy.ui.main_window import MainWindow


def _acct(aid, name, ptype, sub, current):
    return {
        "account_id": aid,
        "name": name,
        "mask": aid[-2:],
        "type": ptype,
        "subtype": sub,
        "balances": {"current": current, "iso_currency_code": "USD"},
    }


ACCOUNTS = [
    _acct("chk01", "Everyday Checking", "depository", "checking", 3000.0),
    _acct("card02", "Store Card", "credit", None, 400.0),  # no subtype: choose
    _acct("pot03", "Money Pot", "other", None, 250.0),  # unknown: choose
]


def _sync(ctx, accounts):
    now = datetime.now(UTC) - timedelta(minutes=5)
    with ctx.open_db() as db:
        conn = Connection("plaid-b", "plaid", "Made-up Bank", environment="production")
        acc_repo.upsert_connection(db, conn)
        records, balances, _w = mapping.map_accounts(accounts, "Made-up Bank", now)
        store_result(db, ConnectorResult(conn, now, tuple(records), tuple(balances)), "plaid")


@pytest.fixture
def window(qtbot, tmp_path):
    ctx = AppContext(REAL, tmp_path / "real.db", new_key(), MemorySecretStore(), "keychain")
    _sync(ctx, ACCOUNTS)
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    prefs.setValue("first_run_done", True)
    prefs.setValue("auto_sync", False)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.show()
    win.refresh(sync=False)
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    return win


def _pick(table: AnswerTable, account_id: str, kind: AccountKind) -> None:
    table._menus[account_id].actions_[kind].trigger()


def test_setup_check_waits_for_every_answer_and_saves_them(window, qtbot):
    window.show_setup("link")
    sv = window.setup_view
    sv._go(1)
    table = sv.check_table
    assert sv.next_btn.text() == "Choose 2 more" and not sv.next_btn.isEnabled()
    assert not sv.skip_btn.isVisible()  # can't skip past the questions
    menus = table._menus
    assert menus["plaid-chk01"].text() == "Checking"  # filled in from the bank's subtype
    assert menus["plaid-pot03"].text() == "Choose a type"
    _pick(table, "plaid-card02", AccountKind.CREDIT_CARD)
    _pick(table, "plaid-pot03", AccountKind.UNSURE)  # an answer too
    assert sv.next_btn.text() == "Looks right" and sv.next_btn.isEnabled()
    assert not table._counts["plaid-pot03"].isEnabled()
    sv._next()
    assert sv.step == 2

    def saved():
        with window.ctx.open_db() as db:
            kinds = {a.id: a.kind for a in acc_repo.list_accounts(db)}
        return kinds == {
            "plaid-chk01": AccountKind.CHECKING,
            "plaid-card02": AccountKind.CREDIT_CARD,
            "plaid-pot03": AccountKind.UNSURE,
        }

    qtbot.waitUntil(saved, timeout=10000)


def test_accounts_tab_asks_about_new_accounts_and_needs_you_lists_them(window, qtbot):
    page = window.page_for("accounts")
    window.go_to("accounts")
    qtbot.waitUntil(lambda: page.new_card.isVisible(), timeout=10000)
    assert len(page.new_table.rows) == 3
    needs = [n.title for n in window.snapshot.today.needs]
    assert "Check 3 new accounts" in needs
    # the owner menu offers someone else; choosing it turns counting off
    table = page.new_table
    # through the menu itself, as a person would (Qt hands its data back as plain text)
    names = [c.accessibleName() for c in table.findChildren(QComboBox)]
    combo = next(
        (c for c in table.findChildren(QComboBox) if "Everyday Checking" in c.accessibleName()),
        None,
    )
    assert combo is not None, names
    combo.setCurrentIndex(combo.findData(Owner.SOMEONE_ELSE))
    assert not table.choices["plaid-chk01"].counted
    _pick(table, "plaid-card02", AccountKind.CREDIT_CARD)
    page.save_new()

    def saved():
        with window.ctx.open_db() as db:
            a = acc_repo.get_account(db, "plaid-card02")
            b = acc_repo.get_account(db, "plaid-chk01")
        return a.kind is AccountKind.CREDIT_CARD and b.owner is Owner.SOMEONE_ELSE

    qtbot.waitUntil(saved, timeout=10000)
    # the one still on "Choose a type" is still asked about
    qtbot.waitUntil(
        lambda: [r.account.id for r in window.snapshot.account_questions] == ["plaid-pot03"],
        timeout=10000,
    )
