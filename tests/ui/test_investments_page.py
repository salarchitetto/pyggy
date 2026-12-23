"""The Investments tab's three views render from the sample household and react to their
sliders (made-up data only)."""

from datetime import date

import pytest
from PySide6.QtCore import QSettings

from pyggy.context import open_demo_context
from pyggy.storage.repos import planning
from pyggy.ui.main_window import MainWindow
from pyggy.ui.pages.investments_views import BuysHoldingsView, GrowthView, IncomeTrackingView


@pytest.fixture(scope="module")
def demo_ctx():
    ctx = open_demo_context(date(2026, 12, 21))
    with ctx.open_db() as db:  # a made-up grant, so the RSU section shows
        planning.set_setting(
            db,
            "rsu",
            {"total_shares": "4000", "years": "4", "first_year": "2026", "price": "10"},
        )
    yield ctx
    ctx.close()


@pytest.fixture
def page(qtbot, tmp_path, demo_ctx):
    prefs = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    win = MainWindow(demo_ctx, settings=prefs)
    win.close = lambda: None  # keep the shared demo context alive
    qtbot.addWidget(win)
    win.resize(1100, 700)
    win.show()
    win.refresh()
    qtbot.waitUntil(lambda: win.snapshot is not None, timeout=20000)
    win.go_to("investments")
    return win.hosts["investments"].page


def _show(page, index):
    page.switch.set_current(index)
    page._switch(index)


def test_holdings_view_has_recent_buys_and_a_market_test(page):
    view = page.holdings
    assert isinstance(view, BuysHoldingsView)
    _show(page, 0)
    buys = page.snapshot.holdings.buy_history
    assert buys
    table = view.recent_table
    assert table.rowCount() == len(buys) + 1
    assert table.item(len(buys), 0).text().startswith(f"All {len(buys)} buy")
    first = view.market_rows.grid.itemAtPosition(0, 1).widget().text()
    view.move_slider.slider.setValue(-20)
    after = view.market_rows.grid.itemAtPosition(0, 1).widget().text()
    assert first != after


def test_what_if_projection_and_rsu(page):
    _show(page, 1)
    view = page.whatif
    assert isinstance(view, GrowthView)
    assert len(view.chart.layers) == 3 and len(view.chart.x_labels) == 21
    view.years.slider.setValue(10)
    assert len(view.chart.x_labels) == 11
    assert view.b_end.title.text().startswith("In 10 years")
    assert not view.rsu_body.isHidden()
    assert view.rsu_table.rowCount() == 4
    assert len(view.scenarios.buttons()) == 7
    view.scenarios.button(2).click()  # 2× today's price
    assert view.price.get() == 2000
    assert "$20.00" in view.price.title.text()
    assert view.r_full.figure.text() == "$80,000"


def test_income_and_tracking(page):
    _show(page, 2)
    view = page.income
    assert isinstance(view, IncomeTrackingView)
    assert view.track_table.rowCount() == len(page.snapshot.holdings.tracking) >= 1
    assert view.d_year.figure.text().startswith("$")
    # the view's height follows its own content, not the taller Holdings view
    assert page.stack.height() < page.holdings.sizeHint().height()
