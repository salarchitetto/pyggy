from datetime import date

import pytest
from PySide6.QtCore import QSettings, Qt

from pyggy.context import open_demo_context
from pyggy.ui.main_window import MainWindow
from pyggy.ui.registry import TAB_SPECS
from pyggy.ui.tab_host import TabPage, TabSpec


class Boom(TabPage):
    def show_snapshot(self, snapshot, ui):
        raise RuntimeError("kaboom")


@pytest.fixture(scope="module")
def demo_ctx():
    ctx = open_demo_context(date(2026, 12, 21))
    yield ctx
    ctx.close()


@pytest.fixture
def window(qtbot, tmp_path, demo_ctx):
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    specs = (*TAB_SPECS, TabSpec("boom", "Broken tab", Boom))
    win = MainWindow(demo_ctx, specs=specs, settings=prefs)
    win.ctx = demo_ctx
    win.close = lambda: None  # keep the shared demo context alive across tests
    qtbot.addWidget(win)
    win.show()
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    return win


def _select(win, tab_id):
    for row in range(win.sidebar.count()):
        if win.sidebar.item(row).data(Qt.ItemDataRole.UserRole) == tab_id:
            win.sidebar.setCurrentRow(row)
            return win.hosts[tab_id]
    raise AssertionError(tab_id)


def test_every_tab_renders_and_errors_are_contained(window):
    for spec in window.visible_specs():
        host = _select(window, spec.id)
        if spec.id == "boom":
            assert host.currentWidget() is host.error_panel
            assert "kaboom" in host.error_title.text()
        else:
            assert host.currentWidget() is host.page, spec.id
    # the app still works after the broken tab
    assert _select(window, "finances").currentWidget() is window.hosts["finances"].page


def test_demo_title_and_review_badge(window):
    assert "DEMO" in window.windowTitle()
    titles = [window.sidebar.item(r).text() for r in range(window.sidebar.count())]
    assert "Where it went (2)" in titles


def test_hide_amounts(window):
    host = _select(window, "finances")
    window.hide_action.setChecked(True)
    assert (
        host.page.t_nw.figure.text() and host.page.t_nw.figure.accessibleName() == "hidden amount"
    )
    window.hide_action.setChecked(False)
    assert host.page.t_nw.figure.text().startswith("$")


def test_tabs_can_be_turned_off(window):
    window.set_enabled_tabs(["finances"])
    ids = [s.id for s in window.visible_specs()]
    assert "retirement" not in ids and "accounts" in ids and "finances" in ids


def test_real_mode_window_with_no_banks(qtbot, tmp_path):
    from pyggy.context import REAL, AppContext
    from pyggy.storage.keys import new_key
    from pyggy.storage.secrets import MemorySecretStore

    ctx = AppContext(REAL, tmp_path / "r.db", new_key(), MemorySecretStore(), "keychain")
    prefs = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.show()
    win.refresh(sync=True)
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    assert win.sync_timer.isActive()  # auto-sync on by default in real mode
    host = _select(win, "connections")
    assert host.currentWidget() is host.page
    page = host.page
    assert page.entry.isVisibleTo(page)  # no Plaid keys yet: the key form shows
    assert "not set up" in page.service_list.item(0).text()
    assert "0 of 10" in page.usage_title.text()
    win.background.wait()


def test_pdf_summary(window, tmp_path):
    from pyggy.ui.report import summary_html, write_pdf

    html = summary_html(window.snapshot)
    assert "Net worth" in html and "not financial advice" in html
    out = tmp_path / "summary.pdf"
    write_pdf(window.snapshot, out)
    assert out.read_bytes()[:5] == b"%PDF-"


def test_connections_save_and_remove_key(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from pyggy.context import REAL, AppContext
    from pyggy.storage.keys import new_key
    from pyggy.storage.secrets import TIINGO_KEY, MemorySecretStore

    store = MemorySecretStore()
    ctx = AppContext(REAL, tmp_path / "r.db", new_key(), store, "keychain")
    prefs = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    prefs.setValue("first_run_done", True)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.refresh(sync=False)
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    page = win.page_for("connections")
    page.show_snapshot(win.snapshot, win.ui_state)
    page.service_list.setCurrentRow(3)  # fund and stock prices
    assert page.entry.isVisibleTo(page) and not page.key_row.isVisibleTo(page)
    page.fields[0][1].setText("abcd1234wxyz")
    page._save()
    assert store.get(TIINGO_KEY) == "abcd1234wxyz"
    assert page.key_row.isVisibleTo(page) and "wxyz" in page.d_tail.text()
    assert "abcd" not in page.d_tail.text()  # only the last four show
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    page._remove()
    assert not store.get(TIINGO_KEY)
    assert page.entry.isVisibleTo(page)


def test_home_tabs_follow_the_household(window):
    ids = [s.id for s in window.visible_specs()]
    assert ids.index("retirement") < ids.index("quit") < ids.index("investments")
    assert "home" in ids and "property" not in ids  # demo household rents, thinking of buying
    title = next(s.title for s in window.specs if s.id == "home")
    assert title == "Buy a home"


def test_finances_arrange_review_and_views(window, qtbot):
    host = _select(window, "finances")
    page = host.page
    assert page.order == ["review", "checking", "accounts"]
    page._toggle_arrange()
    page._move("accounts", -1)
    page._toggle_arrange()
    assert page.order == ["review", "accounts", "checking"]
    assert "accounts,checking" in str(window.prefs.value("finances_order"))
    for i in (0, 1, 2):  # this year, last month, by month
        page.view_switch.set_current(i)
        page._render_pay()
    assert page.figs.isVisibleTo(page) and not page.flow.isVisibleTo(page)
    window.hide_action.setChecked(True)  # hidden amounts still render
    window.hide_action.setChecked(False)
    first = next(r for r in window.snapshot.review if not r.txn.pending)
    page._accept(first, "Everything else")
    qtbot.waitUntil(
        lambda: first.txn.id not in {r.txn.id for r in window.snapshot.review}, timeout=10000
    )


def test_start_window_states_and_no_overlap(qtbot, tmp_path):
    from pyggy.ui.startup import TEXT_LEFT, TEXT_WIDTH, StartWindow

    prefs = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    win = StartWindow(prefs)
    qtbot.addWidget(win)
    win.show_first()
    for size in ((1440, 900), (1100, 700)):
        win.resize(*size)
        if win.monty.isVisible():  # Monty never overlaps the text column
            assert win.monty.x() >= TEXT_LEFT + TEXT_WIDTH
    picked = []
    win.chosen.connect(picked.append)
    win.show_back()
    assert win.pages.currentIndex() == 1 and win.monty.mood == "nap"
    win.show_opening(["Sam"])
    assert win.open_title.text().endswith("Sam")


def test_wrong_password_is_refused(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("PYGGY_DATA_DIR", str(tmp_path))
    from pyggy import paths
    from pyggy.storage.db import connect
    from pyggy.storage.keys import derive_passphrase_key
    from pyggy.ui.startup import StartWindow, password_set

    connect(paths.database_path(), derive_passphrase_key("right password", paths.salt_path()))
    assert password_set()
    win = StartWindow(QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat))
    qtbot.addWidget(win)
    got = []
    win.unlocked.connect(got.append)
    win.show_back()
    win.password.setText("wrong password")
    win._try_unlock()
    assert not got and "didn’t open" in win.error.text()
    win.password.setText("right password")
    win._try_unlock()
    assert got


def test_setup_saves_each_page(window, qtbot):
    window.show_setup("questions")
    sv = window.setup_view
    assert sv.step == 2 and len(sv._pages()) == 5
    sv.length.set_current(1)
    sv._length_changed(1)
    assert len(sv._pages()) == 6
    sv._length_changed(0)
    sv.widgets["who"]._click("Just me")
    sv.widgets["kids"]._click("Yes")
    assert "kid_ages" not in sv.widgets  # children get their own page
    assert sv.length.group.button(0).text() == "Short, 12"  # 9 + 3 with children
    sv._next()  # saves page 1, then the children's page
    assert sv._pages()[sv.page_i][0] == "kids" and "kid_ages" in sv.widgets
    sv.widgets["kid_ages"]._add()
    sv._next()
    qtbot.waitUntil(lambda: bool((window.snapshot.profile or {}).get("kids")), timeout=10000)
    assert window.snapshot.profile["household"] == "Just me"
    assert [k["age"] for k in window.snapshot.profile["kids"]] == [5]
    qtbot.waitUntil(lambda: not window._refreshing and not window._pending_refresh, timeout=10000)
    window.background.wait()
    window.hide_setup()
    assert window.current_tab_id() == "today"


def test_town_list_paste_and_duplicates(qtbot):
    from pyggy.ui.question_widgets import ListAnswer
    from pyggy.viewmodels.questions import BY_ID

    w = ListAnswer(
        BY_ID["towns"],
        [],
        towns=True,
        suggestions=[("Springfield", "NJ"), ("Springfield", "IL"), ("Pinmere", "NJ")],
        default_state=lambda: "NJ",
        ask_state=lambda town, states: "IL",
    )
    qtbot.addWidget(w)
    w.add_many("Pinmere, Springfield, Pinmere, NJ, Newtown, PA")
    assert w.value() == [
        {"name": "Pinmere", "state": "NJ"},
        {"name": "Springfield", "state": "IL"},  # asked which state
        {"name": "Newtown", "state": "PA"},
    ]


def test_rent_and_own_cannot_both_be_picked(qtbot):
    from pyggy.ui.question_widgets import ChoiceAnswer
    from pyggy.viewmodels.questions import BY_ID, OWN_HOME, RENT

    w = ChoiceAnswer(BY_ID["own"], [RENT], multi=True)
    qtbot.addWidget(w)
    w._click(OWN_HOME)
    assert w.value() == [OWN_HOME]


def test_quit_numbers_shared_with_retirement(window):
    from decimal import Decimal

    quit_page = _select(window, "quit").page
    assert quit_page.polite.isChecked()  # Politely by default
    assert "That’s it." in quit_page.big.text() or "Not" in quit_page.big.text()
    quit_page.f_spend.setText("60,000")
    quit_page._numbers_changed()
    ret = _select(window, "retirement").page
    assert ret.s_spend.value() == 60  # shared with Retirement
    assert window.shared_plan["spending"] == Decimal("60000")
    quit_page._reset_numbers()
    assert window.shared_plan == {}
    quit_page.table.selectRow(0)
    assert quit_page.detail.isVisibleTo(quit_page)
