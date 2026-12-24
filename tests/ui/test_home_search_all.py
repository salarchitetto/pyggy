"""Buy a home: one click searches every watched town (sample household, fake RentCast)."""

from datetime import date

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from pyggy.context import open_demo_context
from pyggy.services import housing
from pyggy.storage.secrets import RENTCAST_KEY
from pyggy.ui.main_window import MainWindow


@pytest.fixture
def window(qtbot, tmp_path):
    ctx = open_demo_context(date(2026, 12, 21))
    ctx.secrets.set(RENTCAST_KEY, "rentcast-test-key")
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.show()
    win.refresh(sync=False)
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    yield win
    win.close()  # waits for background work, then deletes the sample data


def _open_home(window, qtbot):
    page = window.page_for("home")
    window.go_to("home")
    qtbot.waitUntil(lambda: page.snapshot is not None, timeout=10000)
    return page


def test_one_click_searches_every_town_without_picking_one(window, qtbot, monkeypatch):
    asked: list[str] = []
    sent: list[list[housing.TownQuery]] = []

    def question(_parent, _title, text, *_a, **_k):
        asked.append(text)
        return QMessageBox.StandardButton.Yes

    def fake_search(_db, _secrets, queries, **_k):
        qs = list(queries)
        sent.append(qs)
        return housing.AllTowns(tuple(q.city for q in qs), (), (), ())

    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(housing, "search_towns", fake_search)
    page = _open_home(window, qtbot)
    towns = [t.name for t in window.snapshot.home.towns]
    assert len(towns) >= 2 and page.picked_town is None
    page._search()
    qtbot.waitUntil(lambda: bool(sent), timeout=10000)
    assert [q.city for q in sent[0]] == towns  # every town, in one go
    # each town carries its own top price (what's affordable there)
    assert len({q.filters.get("price") for q in sent[0]}) > 1
    assert f"{len(towns)} RentCast requests" in asked[0]
    qtbot.waitUntil(lambda: window.status.text().startswith("Searched"), timeout=10000)


def test_nothing_is_sent_when_every_town_is_fresh(window, qtbot, monkeypatch):
    monkeypatch.setattr(housing, "is_fresh", lambda *_a, **_k: True)
    called = []
    monkeypatch.setattr(housing, "search_towns", lambda *a, **k: called.append(1))
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: called.append("asked") or QMessageBox.No
    )
    _open_home(window, qtbot)._search()
    qtbot.waitUntil(lambda: "Nothing to send" in window.status.text(), timeout=10000)
    assert called == []


def test_the_limit_can_be_set_from_by_town_and_cleared(window, qtbot, monkeypatch):
    from pyggy.ui.pages import home as home_page

    page = _open_home(window, qtbot)
    page.switch.set_current(1)  # By town
    page._switch(1)
    qtbot.waitUntil(lambda: page.limit_button.text().startswith("Your limit"), timeout=10000)
    monkeypatch.setattr(home_page, "ask_text", lambda *a, **k: "$9,000")
    page._edit_limit()
    qtbot.waitUntil(lambda: window.snapshot.home.monthly_limit() == 9000, timeout=10000)
    qtbot.waitUntil(lambda: page.limit_button.text().startswith("Your limit"), timeout=10000)
    assert any(ln.within for ln in window.snapshot.home.listings)  # a high limit: homes show
    monkeypatch.setattr(home_page, "ask_text", lambda *a, **k: "")  # empty: the suggestion
    page._edit_limit()
    qtbot.waitUntil(lambda: window.snapshot.home.monthly_limit() != 9000, timeout=10000)
    assert not window.snapshot.home.settings.get("monthly_limit")
    qtbot.waitUntil(lambda: page.limit_button.text().startswith("Suggested"), timeout=10000)
