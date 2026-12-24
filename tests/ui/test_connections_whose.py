"""Connections: a "Whose" menu on each linked bank (made-up banks and people)."""

from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QComboBox

from finance_core.models import Owner
from pyggy.connectors.base import ConnectorResult
from pyggy.connectors.plaid import mapping
from pyggy.context import REAL, AppContext
from pyggy.services.sync import store_result
from pyggy.storage.keys import new_key
from pyggy.storage.repos import accounts as acc_repo
from pyggy.storage.repos import planning
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import MemorySecretStore
from pyggy.ui.main_window import MainWindow


def _acct(aid, name):
    return {
        "account_id": aid,
        "name": name,
        "mask": aid[-2:],
        "type": "depository",
        "subtype": "checking",
        "balances": {"current": 500.0, "iso_currency_code": "USD"},
    }


def _window(qtbot, tmp_path, partner: bool):
    ctx = AppContext(REAL, tmp_path / "real.db", new_key(), MemorySecretStore(), "keychain")
    now = datetime.now(UTC) - timedelta(minutes=5)
    with ctx.open_db() as db:
        profile = {"name": "Robin Example", "household": "Just me"}
        if partner:
            profile |= {"household": "Me and a partner", "partner": {"name": "Sky Example"}}
        planning.set_setting(db, "profile", profile)
        for cid, accounts in (
            ("bank-a", [_acct("a01", "Everyday"), _acct("a02", "Rainy day")]),
            ("bank-b", [_acct("b03", "Everyday")]),
        ):
            conn = Connection(cid, "plaid", "Same Bank", environment="production")
            acc_repo.upsert_connection(db, conn)
            records, balances, _w = mapping.map_accounts(accounts, "Same Bank", now)
            store_result(db, ConnectorResult(conn, now, tuple(records), tuple(balances)), "plaid")
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    prefs.setValue("first_run_done", True)
    prefs.setValue("auto_sync", False)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.show()
    win.refresh(sync=False)
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    page = win.page_for("connections")
    win.go_to("connections")
    qtbot.waitUntil(lambda: page.table.rowCount() == 2, timeout=10000)
    return win, page


def test_whose_menu_sets_a_bank_for_every_tab(qtbot, tmp_path):
    win, page = _window(qtbot, tmp_path, partner=True)
    assert not page.table.isColumnHidden(1)
    combo = page.table.cellWidget(0, 1)
    assert isinstance(combo, QComboBox)
    assert [combo.itemText(i) for i in range(combo.count())] == ["Robin", "Sky", "Joint"]
    # two sign-ins at the same bank: hovering shows which accounts each one has
    assert "Rainy day ••02" in page.table.item(0, 0).toolTip()
    assert page.table.item(0, 0).text() == "Same Bank ••01, ••02"  # endings: same name twice
    assert page.table.item(1, 0).text() == "Same Bank ••03"
    combo.setCurrentIndex(combo.findData(Owner.PERSON_2.value))

    def saved():
        with win.ctx.open_db() as db:
            return {o for _a, o in acc_repo.owners_at(db, "bank-a")} == {Owner.PERSON_2}

    qtbot.waitUntil(saved, timeout=10000)
    # the second bank is untouched, and the person switch now has someone to show
    with win.ctx.open_db() as db:
        assert [o for _a, o in acc_repo.owners_at(db, "bank-b")] == [Owner.PERSON_1]
    qtbot.waitUntil(lambda: win.snapshot.two_people, timeout=10000)
    win.background.wait()


def test_no_whose_menu_without_a_partner(qtbot, tmp_path):
    win, page = _window(qtbot, tmp_path, partner=False)
    assert page.table.isColumnHidden(1)
    assert not page.whose_note.isVisible()
    win.background.wait()
