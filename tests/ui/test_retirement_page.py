"""Retirement's Outlook: tiles, Plan vs actual, peers, the outlook and its sliders, tax
treatment, holdings mix and limits, on the sample household."""

from datetime import date
from decimal import Decimal

import pytest
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QFontInfo, QMouseEvent
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QScrollArea, QWidget

from pyggy.context import open_demo_context
from pyggy.ui import theme
from pyggy.ui.main_window import MainWindow
from pyggy.ui.tab_host import UiState


@pytest.fixture(scope="module")
def demo_ctx():
    ctx = open_demo_context(date(2026, 12, 21))
    yield ctx
    ctx.close()


@pytest.fixture
def page(qtbot, qapp, tmp_path, demo_ctx):
    # The app's own font and style, as people see it. Windows test machines have no fonts
    # without it: every letter is a 12px box, and any page is too wide.
    theme.manager().install(qapp)
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    win = MainWindow(demo_ctx, settings=prefs)
    win.close = lambda: None  # keep the shared demo context alive across tests
    qtbot.addWidget(win)
    win.resize(1100, 700)
    win.show()
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    win.go_to("retirement")
    QApplication.processEvents()
    return win.hosts["retirement"].page


def test_outlook_shows_every_part(page):
    r = page.snapshot.retirement
    assert page.t_invested.figure.text().startswith("$")
    assert page.t_rate.title.text().endswith("savings rate")
    assert page.t_plan.title.text() in ("Ahead of your plan", "Behind your plan")
    assert page.t_progress.figure.text().endswith("%")
    data = page.plan_chart.data
    assert data is not None and data.actual[data.today_index] == r.invested
    assert page.peer_rows.count() == 2
    assert [b.title.text() for b in page.scenario_boxes] == [
        "Cautious · 3%",
        "Middle · 5%",
        "Strong · 7%",
    ]
    assert "25× your spending" in page.scenario_text.text()
    assert page.tax_view.bar.parts and page.mix_view.bar.parts
    assert page.limits.isVisible() and page.limits_grid.count() >= 8
    assert page.years_table.rowCount() >= 6  # this year and the next five, at least


def _widest(scroll):
    """What a failure says: the font, the room there is, and what needs more of it."""
    font = QFontInfo(QApplication.font())
    lines = [f"font {font.family()} {font.pixelSize()}px, room {scroll.viewport().width()}"]
    todo = [(scroll.widget(), 0)]
    while todo:
        widget, depth = todo.pop()
        text = widget.text()[:50] if isinstance(widget, QLabel | QAbstractButton) else ""
        name = widget.objectName()
        lines.append(
            f"{'  ' * depth}{type(widget).__name__} {name} needs {widget.minimumSizeHint().width()}"
            f", least {widget.minimumWidth()}, has {widget.width()} {text!r}"
        )
        kids = [k for k in widget.children() if isinstance(k, QWidget)]
        kids.sort(key=lambda k: max(k.minimumSizeHint().width(), k.minimumWidth()))
        todo += [(k, depth + 1) for k in kids[-2:]]
    return "\n".join(lines[:60])


def test_it_fits_at_1100_without_scrolling_sideways(page):
    QApplication.processEvents()
    assert QFontInfo(QApplication.font()).family() == "Figtree"
    scroll = page.findChild(QScrollArea, "pageScroll")
    assert scroll.horizontalScrollBar().maximum() == 0, _widest(scroll)


def test_sliders_start_at_this_years_pace_and_move_the_outlook(page):
    r = page.snapshot.retirement
    assert page._monthly() == r.monthly_default  # untouched sliders: the exact pace
    assert page.s_k401.maximum() * 100 == page.k401_limit
    before = page.scenario_boxes[1].figure.text()
    page.s_savings.setValue(page.s_savings.value() + 100)  # $10,000 a year more
    assert page.scenario_boxes[1].figure.text() != before
    assert page.window_ref.shared_plan["monthly"] > r.monthly_default
    page._reset()
    assert page.window_ref.shared_plan == {}
    assert page._monthly() == r.monthly_default


def test_when_to_quit_monthly_moves_the_brokerage_savings(page):
    want = page._monthly() + Decimal(500)
    page.window_ref.shared_plan = {"monthly": want}
    page.apply_shared()
    assert abs(page._monthly() - want) <= 10


def test_years_slider_shows_the_age(page):
    page.s_years.setValue(20)
    r = page.snapshot.retirement
    assert page.s_years.property("figure").text() == f"20 yrs · age {r.age + 20}"
    assert page.scenario_chart.n == 21


def test_hidden_amounts_hide_figures(page):
    page.show_snapshot(page.snapshot, UiState(hide_amounts=True))
    assert "$" not in page.scenario_boxes[0].figure.text()
    assert "$" not in page.t_invested.figure.text()
    assert page.plan_chart.hidden


def test_plan_chart_hover_explains_the_month(page):
    chart = page.plan_chart
    _title, rows = chart.tip_rows(chart.data.today_index)
    names = [n for n, _v in rows]
    assert "Invested today" in names and "Put in" in names
    x = chart._x(chart.data.today_index + 12)
    event = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPointF(x, 50),
        QPointF(chart.mapToGlobal(QPoint(int(x), 50))),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    chart.mouseMoveEvent(event)
    assert chart.hover == chart.data.today_index + 12
    future = dict(chart.tip_rows(chart.hover)[1])
    assert any(k.startswith("Projection at") for k in future)


def test_without_a_birth_year_or_a_plan_it_says_so(page):
    from dataclasses import replace

    snap = page.snapshot
    r = replace(snap.retirement, age=None, plan_now=None, plan_points=())
    page.show_snapshot(replace(snap, retirement=r), page.ui)
    assert page.t_plan.title.text() == "Reach “enough”"
    assert "Add your birth year" in page.peer_note.text()
    assert page.peer_rows.count() == 0
    assert "age" not in page.s_years.property("figure").text()
    assert all(v is None for v in page.plan_chart.data.plan)
