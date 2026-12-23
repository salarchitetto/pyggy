"""Where it went on a made-up household with two years of spending."""

from datetime import UTC, datetime

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QScrollArea

from pyggy.context import REAL, AppContext
from pyggy.storage.keys import new_key
from pyggy.storage.secrets import MemorySecretStore
from pyggy.ui.main_window import MainWindow
from tests.fixtures.sparse_household import load


@pytest.fixture
def page(qtbot, tmp_path):
    ctx = AppContext(REAL, tmp_path / "real.db", new_key(), MemorySecretStore(), "keychain")
    with ctx.open_db() as db:
        load(
            db, datetime.now(UTC).astimezone().date(), card=True, history_done=True, two_years=True
        )
    prefs = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    prefs.setValue("first_run_done", True)
    prefs.setValue("auto_sync", False)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.resize(1100, 700)
    win.show()
    win.refresh(sync=False)
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    win.go_to("where-it-went")
    yield win, win.hosts["where-it-went"].page
    win.background.wait()


def test_this_year_cards_facts_and_jump(page, qtbot):
    _win, p = page
    assert p.stack.currentIndex() == 0
    assert str(datetime.now(UTC).astimezone().date().year) in p.mix_card.title.text()
    names = [s.name for s in p.mix_bar.segments]
    assert names and names == list(p.cards)
    assert "Food & drink" in p.cards
    assert any(box.isVisibleTo(p) for box in p.fact_boxes)
    assert "before friends paid you back" in p.mix_note.text()
    scroll = p.findChild(QScrollArea, "pageScroll")
    p._jump_to(names[-1])
    assert scroll.verticalScrollBar().value() > 0
    # no sideways scrolling at the smallest window
    assert not scroll.horizontalScrollBar().isVisible()


def test_merchant_opens_its_purchases(page):
    _win, p = page
    card = p.cards["Food & drink"]
    merchant = card.places.rows[0].name
    card.places.picked.emit(merchant)
    assert p.stack.currentIndex() == 3
    assert p.search_box.text() == merchant
    assert p.tx.rowCount() > 0


def test_against_last_year_and_hidden_amounts(page):
    win, p = page
    p.switch.set_current(1)
    p._switch(1)
    assert "vs" in p.cmp_card.title.text()
    assert p.pairs.rows
    assert p.box_before.figure.text()
    win.hide_action.setChecked(True)
    assert "$" not in p.summary.text()
    assert "$" not in p.box_after.detail.text()
    p.switch.set_current(0)
    p._switch(0)
    assert "$" not in p.mix_total.text()
    assert all("$" not in c.total.text() for c in p.cards.values())
    win.hide_action.setChecked(False)
