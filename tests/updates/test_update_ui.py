"""The update card and Settings > App updates, with a fake GitHub and fake installs."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
import shiboken6
from PySide6.QtCore import QSettings
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QPushButton

from pyggy.context import REAL, AppContext
from pyggy.ui.main_window import MainWindow
from pyggy.ui.update_card import card_text
from pyggy.ui.updates import UpdateController
from pyggy.updates import apply
from pyggy.updates import manifest as mf
from pyggy.updates.install_kind import Install
from tests.updates.conftest import NEW, OLD, FakeGitHub, FakeRunner, appimage_bytes, signed

NOW = datetime(2026, 12, 23, 8, 4).astimezone()
NAME = mf.asset_names(NEW)["appimage"]


@pytest.fixture
def setup(qtbot, tmp_path, household, keys, layout):
    ctx = AppContext(REAL, household.db_path, household.key, household.store, "keychain")
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    prefs.setValue("first_run_done", True)
    prefs.setValue("auto_sync", False)
    win = MainWindow(ctx, settings=prefs)
    qtbot.addWidget(win)
    win.close = lambda: None
    win.resize(1440, 900)
    win.show()
    target = tmp_path / "Applications" / "pyggy.AppImage"
    target.parent.mkdir()
    target.write_bytes(appimage_bytes(OLD))
    body = appimage_bytes(NEW)
    data, sig = signed(keys, files={NAME: body})
    hub = FakeGitHub(data, sig, files={NAME: body})
    runner = FakeRunner(layout, household)
    clock = {"now": NOW}
    win.updates.timer.stop()
    win.updates = UpdateController(
        win,
        transport=hub.transport,
        install=Install("appimage", target, target),
        layout=layout,
        runner=runner,
        keys=(keys.public,),
        now=lambda: clock["now"],
        current=OLD,
    )
    return win, hub, runner, clock, keys


def _card(win):
    card = win.updates.card
    return card if card is not None and card.isVisible() else None


def _title(win):
    from PySide6.QtWidgets import QLabel

    card = _card(win)
    return card.findChild(QLabel, "updTitle").text() if card else None


def _buttons(win):
    return [b.text() for b in win.updates.card.findChildren(QPushButton) if b.isVisible()]


def _click(win, action):
    win.updates.card.findChild(QPushButton, f"upd_{action}").click()


def test_daily_check_after_sync_shows_the_card(setup, qtbot):
    win, hub, _runner, clock, _keys = setup
    win.updates.after_refresh()
    qtbot.waitUntil(lambda: _title(win) == "A new version is available", timeout=5000)
    assert "Update now" in _buttons(win) and "Later" in _buttons(win)
    assert len(hub.requests) == 2
    win.updates.after_refresh()  # once a day at most
    assert len(hub.requests) == 2
    clock["now"] = NOW + timedelta(days=1)
    win.updates.after_refresh()
    qtbot.waitUntil(lambda: len(hub.requests) == 4, timeout=5000)


def test_card_waits_while_pyggy_is_busy(setup, qtbot):
    win, _hub, _r, _c, _k = setup
    win._refreshing = True  # a sync is running
    win.updates.check_now()
    qtbot.waitUntil(lambda: win.updates.manifest is not None, timeout=5000)
    win.updates._tick()
    assert _card(win) is None
    win._refreshing = False
    win.updates._tick()
    assert _title(win) == "A new version is available"
    win._refreshing = True  # the next sync starts: the card steps aside
    win.updates._tick()
    assert _card(win) is None
    win._refreshing = False


def test_switch_off_means_no_daily_check(setup):
    win, hub, _r, _c, _k = setup
    win.updates.set_enabled(False)
    win.updates.after_refresh()
    assert hub.requests == []


def test_failed_check_is_quiet(setup, qtbot, caplog):
    win, hub, _r, _c, _k = setup
    hub.offline = True
    win.updates.after_refresh()
    qtbot.waitUntil(lambda: not win.updates.checking, timeout=5000)
    assert _card(win) is None
    assert "update check failed" in caplog.text
    assert win.updates.check_error == ""  # only Check now says anything, in Settings


def test_later_is_three_days_with_undo(setup, qtbot):
    win, _hub, _r, _c, _k = setup
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    _click(win, "later")
    assert _card(win) is None
    assert "3 days" in win.updates.toast.message.text()
    prefs = win.updates.prefs()
    assert prefs.later_until == NOW + timedelta(days=3) and prefs.later_version == NEW
    win.updates.undo()
    assert win.updates.prefs().later_until is None
    assert _title(win) == "A new version is available"


def test_skip_is_offered_under_whats_new(setup, qtbot):
    win, _hub, _r, _c, _k = setup
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    assert "Skip this version" not in _buttons(win)
    _click(win, "toggle_notes")
    assert "Skip this version" in _buttons(win)
    _click(win, "skip")
    assert win.updates.prefs().skipped == NEW
    assert "Skipped" in win.updates.toast.message.text()


def test_security_fix_card(setup, qtbot):
    win, hub, _r, _c, keys = setup
    body = hub.files[NAME]
    hub.manifest, hub.signature = signed(keys, files={NAME: body}, security=True)
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    assert _title(win) == "An important update is available"
    _click(win, "toggle_notes")
    assert "Skip this version" not in _buttons(win)
    _click(win, "later")
    assert win.updates.prefs().later_until == NOW + timedelta(days=1)
    assert "tomorrow" in win.updates.toast.message.text()


def test_install_that_cant_update_itself_opens_the_download_page(setup, qtbot, monkeypatch):
    win, _hub, _r, _c, _k = setup
    win.updates.install = Install("deb")
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    assert "Open the download page" in _buttons(win) and "Update now" not in _buttons(win)
    _click(win, "download_page")
    assert opened == [f"{mf.REPO_URL}/releases/tag/v{NEW}"]


@pytest.mark.parametrize(
    ("problem", "state"), [("offline", "offline"), ("cut", "offline"), ("tamper", "unsafe")]
)
def test_download_problems_say_so_and_change_nothing(setup, qtbot, problem, state):
    win, hub, _r, _c, _k = setup
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    hub.offline = problem == "offline"
    hub.cut_after = 50 if problem == "cut" else None
    hub.tamper = problem == "tamper"
    _click(win, "update")
    qtbot.waitUntil(lambda: win.updates.state == state, timeout=5000)
    target = win.updates.install.target
    assert target.read_bytes() == appimage_bytes(OLD)
    assert [p.name for p in target.parent.iterdir()] == [target.name]  # no leftovers
    expected = card_text(state, version=NEW, current=OLD).title
    assert _title(win) == expected


def test_full_disk_download(setup, qtbot):
    win, _hub, _r, _c, _k = setup
    win.updates.space = lambda _p: 10
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    _click(win, "update")
    qtbot.waitUntil(lambda: win.updates.state == "disk", timeout=5000)
    assert _title(win) == "There isn’t room for the update"


def test_restart_now_backs_up_and_hands_over(setup, qtbot, layout, household, monkeypatch):
    win, _hub, runner, _c, _k = setup
    quits = []
    monkeypatch.setattr(win, "quit_app", lambda: quits.append(True))
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    _click(win, "update")
    qtbot.waitUntil(lambda: win.updates.state == "ready", timeout=5000)
    assert _buttons(win)[:2] == ["Restart now", "When I close Pyggy"]
    _click(win, "restart")
    assert win.updates.screen is not None and win.updates.screen.isVisible()
    qtbot.waitUntil(lambda: bool(quits), timeout=10000)
    plan = apply.load_plan(layout)
    assert plan.status == apply.READY and plan.to_version == NEW and plan.reopen
    assert Path(plan.db_backup).exists()
    assert runner.started[-1][1:] == ["--apply-update", str(layout.plan)]
    assert Path(runner.started[-1][0]) == Path(plan.previous)  # the kept copy is the helper


def test_when_i_close_pyggy(setup, qtbot, layout):
    win, _hub, runner, _c, _k = setup
    win.updates.check_now()
    qtbot.waitUntil(lambda: _card(win) is not None, timeout=5000)
    _click(win, "update")
    qtbot.waitUntil(lambda: win.updates.state == "ready", timeout=5000)
    _click(win, "on_close")
    assert "when you close Pyggy" in win.updates.toast.message.text()
    win.updates.on_quit()
    plan = apply.load_plan(layout)
    assert plan is not None and not plan.reopen  # installs on closing, doesn't open again
    assert runner.started[-1][1] == "--apply-update"


def test_done_and_back_cards(setup):
    win, _h, _r, _c, _k = setup
    win.updates.show_note(apply.StartNote("done", NEW, OLD), ("New: a thing",))
    assert _title(win) == f"You’re on Pyggy {NEW}"
    win.updates.show_note(apply.StartNote("back", NEW, OLD))
    assert _title(win) == "The update didn’t work"
    from PySide6.QtWidgets import QLabel

    body = win.updates.card.findChild(QLabel, "updBody").text()
    assert f"went back to {OLD}" in body and "Nothing was lost" in body


def test_settings_section(setup, qtbot):
    win, _hub, _r, _c, _k = setup
    section = win.page_for("settings").updates_section
    assert section.status_title.text() == "You’re up to date"
    assert "Sends only your Pyggy version and type of computer" in " ".join(
        lbl.text() for lbl in section.findChildren(type(section.status_title))
    )
    section.check_button.click()
    qtbot.waitUntil(
        lambda: section.status_title.text() == f"Pyggy {NEW} is available", timeout=5000
    )
    assert section.check_button.text() == "Update"
    section.enabled.click()
    assert not win.updates.prefs().enabled


@pytest.mark.parametrize("answer", ["fails", "succeeds"])
def test_a_check_that_outlives_its_window_ends_quietly(setup, monkeypatch, answer):
    win, hub, _r, _c, _k = setup
    asked, reply, crashed = threading.Event(), threading.Event(), []
    monkeypatch.setattr(threading, "excepthook", crashed.append)

    def slow(request: httpx.Request) -> httpx.Response:
        asked.set()
        assert reply.wait(5)
        if answer == "fails":
            raise httpx.ConnectError("offline", request=request)
        return hub.transport.handle_request(request)

    win.updates.transport = httpx.MockTransport(slow)
    win.updates.check_now()
    assert asked.wait(5)
    thread = next(t for t in threading.enumerate() if t.name == "update-check")
    shiboken6.delete(win.updates.bridge)  # what closing the window does
    reply.set()
    thread.join(5)
    assert not thread.is_alive() and not crashed
