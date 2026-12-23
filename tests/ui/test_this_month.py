"""This month: the budget view's tiles, cash flow and pace; the recurring audit and the IOU form
(sample household, made up)."""

from datetime import date

import pytest
from PySide6.QtCore import QSettings

from pyggy.context import open_demo_context
from pyggy.ui.main_window import MainWindow
from pyggy.ui.tab_host import UiState


@pytest.fixture(scope="module")
def demo_ctx():
    ctx = open_demo_context(date(2026, 12, 21))
    yield ctx
    ctx.close()


@pytest.fixture
def page(qtbot, tmp_path, demo_ctx):
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    win = MainWindow(demo_ctx, settings=prefs)
    win.close = lambda: None  # keep the shared demo context alive
    qtbot.addWidget(win)
    win.show()
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    win.go_to("this-month")
    return win, win.hosts["this-month"].page


def test_budget_view_explains_the_pace(page):
    win, p = page
    snap = win.snapshot
    p.show_snapshot(snap, UiState(hide_amounts=False))
    tm = snap.this_month
    assert "December" in p.t_spent.title.text()
    assert p.t_pace.figure.text().replace(",", "") == f"${tm.projected:.0f}"
    titles = [r.title for r in p.how_rows.rows]
    assert titles[0] == "Spent so far" and titles[-1] == "Projected December total"
    assert len(p.flow_rows.rows) == len(tm.events)
    assert len(p.steps.balances) == 31
    p.show_snapshot(snap, UiState(hide_amounts=True))
    assert all("$" not in r.value for r in p.how_rows.rows)


def test_recurring_audit_and_iou_form(page, monkeypatch):
    win, p = page
    p.switch.set_current(1)
    p._switch(1)
    v = win.snapshot.recurring_owed
    audit = p.recurring.audit
    assert audit.table.rowCount() == len(v.recurring)
    assert "/mo active" in audit.badge.text()
    writes = []
    monkeypatch.setattr(win, "write", lambda work, message: writes.append(message))
    iou = p.recurring.iou
    iou.who.setText("Sam")
    iou.amount.setText("lots")
    iou._add()
    assert not writes and "amount" in iou.error.text()
    iou.amount.setText("$42.50")
    iou.what.setText("Dinner")
    iou._add()
    assert writes == ["Added Sam."] and iou.who.text() == ""
