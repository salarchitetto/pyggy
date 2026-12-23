"""First-run Plaid keys and bank links, with a fake Plaid and made-up keys."""

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QLabel, QMessageBox

from pyggy.connectors.plaid.client import Environment, PlaidClient
from pyggy.context import REAL, AppContext
from pyggy.services import plaid
from pyggy.storage.keys import new_key
from pyggy.storage.secrets import MemorySecretStore
from pyggy.ui.main_window import MainWindow
from pyggy.ui.plaid_link import SIGNUP_URL, AddPersonForm, KeysCard
from tests.connectors.keyed_plaid import KeyedPlaid


@pytest.fixture
def setup(qtbot, tmp_path):
    fake = KeyedPlaid()
    store = MemorySecretStore()
    ctx = AppContext(REAL, tmp_path / "real.db", new_key(), store, "keychain")
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    win = MainWindow(ctx, settings=prefs)
    win.plaid_client_factory = lambda creds: PlaidClient(creds, fake.transport())
    opened = []
    win.open_url = opened.append
    qtbot.addWidget(win)
    win.show()
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    win.show_setup("link")
    view = win.setup_view
    yield win, view, fake, store, opened
    win.background.wait()


def _text(widget):
    return " ".join(w.text() for w in widget.findChildren(QLabel) if not w.isHidden())


def test_no_keys_three_steps_then_production_keys_saved_only_in_the_keychain(qtbot, setup):
    win, view, _fake, store, opened = setup
    panel = view.link_panel
    card = panel.findChildren(KeysCard)[0]
    assert "Link another" not in _text(panel) and "Linked so far" not in _text(panel)
    assert card.client_id.echoMode() == card.secret.echoMode()  # both masked
    from PySide6.QtWidgets import QLineEdit

    assert card.secret.echoMode() == QLineEdit.EchoMode.Password
    # "Open Plaid's site" opens the sign-up page in the browser.
    buttons = card.findChildren(type(card.save_button))
    next(b for b in buttons if b.text() == "Open Plaid’s site").click()
    assert opened == [SIGNUP_URL]
    card.client_id.setText("client-made-up")
    card.secret.setText("sbx-made-up")
    card.test_and_save()
    qtbot.waitUntil(lambda: "Sandbox secret" in card.message.text(), timeout=10000)
    assert not store.names()  # nothing saved
    card.secret.setText("prod-made-up")
    card.test_and_save()
    qtbot.waitUntil(lambda: plaid.has_keys(store, Environment.PRODUCTION, 1), timeout=10000)
    # The screen says so straight away: the bank list replaces the keys card.
    qtbot.waitUntil(lambda: "Plaid keys saved on this computer" in _text(panel), timeout=10000)
    assert not panel.findChildren(KeysCard) or all(
        c.isHidden() for c in panel.findChildren(KeysCard)
    )
    qtbot.waitUntil(lambda: win.snapshot.plaid_environment == "production", timeout=10000)
    with win.ctx.open_db() as db:
        dump = "\n".join(str(r) for r in db.execute("SELECT * FROM settings"))
    assert "prod-made-up" not in dump and "client-made-up" not in dump


def test_link_waits_in_the_browser_then_linked_so_far(qtbot, setup):
    win, view, fake, store, opened = setup
    with win.ctx.open_db() as db:
        plaid.save_production_keys(db, store, "client-made-up", "prod-made-up", 1)
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot.plaid_environment == "production", timeout=10000)
    view._show()
    person = view.link_panel.people[1]
    person.link()
    qtbot.waitUntil(lambda: person.session is not None and person.session.waiting, timeout=10000)
    assert opened and opened[-1].startswith("https://hosted.plaid.test")  # Hosted Link, browser
    assert "Waiting for you to finish in your browser" in _text(view.link_panel)
    fake.finish_link("Fernhollow Bank")
    person.session.check_now()  # "I've signed in" checks at once
    qtbot.waitUntil(lambda: person.session is None, timeout=10000)
    qtbot.waitUntil(
        lambda: any(
            r.connection.institution == "Fernhollow Bank" for r in win.snapshot.connections
        ),
        timeout=10000,
    )
    view._show()
    assert "Fernhollow Bank" in _text(view.link_panel) and "Link another" in " ".join(
        b.text() for b in view.link_panel.findChildren(type(view.next_btn))
    )
    assert store.get(
        next(n for n in store.names() if "token" in n or "access" in n)
    )  # token in keychain


def test_cancel_stops_waiting(qtbot, setup):
    win, view, _fake, store, _opened = setup
    with win.ctx.open_db() as db:
        plaid.save_production_keys(db, store, "client-made-up", "prod-made-up", 1)
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot.plaid_environment == "production", timeout=10000)
    view._show()
    person = view.link_panel.people[1]
    person.link()
    qtbot.waitUntil(lambda: person.session is not None and person.session.waiting, timeout=10000)
    person.session.cancel()
    assert person.session is None


def test_relinking_warns_and_two_people_keep_their_own_keys(qtbot, setup, monkeypatch):
    win, view, _fake, store, _opened = setup
    from pyggy.storage.repos import accounts as acc_repo
    from pyggy.storage.repos.accounts import Connection

    with win.ctx.open_db() as db:
        plaid.save_production_keys(db, store, "client-made-up", "prod-made-up", 1)
        acc_repo.upsert_connection(
            db, Connection("c1", "plaid", "Fernhollow Bank", environment="production")
        )
    win.refresh()
    qtbot.waitUntil(lambda: bool(win.snapshot.connections), timeout=10000)
    view._show()
    asked = []
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No
    )
    view.link_panel.people[1].link()
    assert asked and "Fernhollow Bank" in asked[0] and view.link_panel.people[1].session is None
    # Add the second person: their own keys, checked with Production.
    view.link_panel._start_adding()
    form = view.link_panel.findChildren(AddPersonForm)[0]
    form.theirs.setText("Idris")
    form.cid.setText("client-two")
    form.secret.setText("prod-two")
    form._save()
    qtbot.waitUntil(lambda: plaid.has_keys(store, Environment.PRODUCTION, 2), timeout=10000)
    assert plaid.credentials(store, Environment.PRODUCTION, 2).secret == "prod-two"
    assert plaid.credentials(store, Environment.PRODUCTION, 1).secret == "prod-made-up"
