from datetime import date
from decimal import Decimal as Dec

from pyggy.viewmodels.today import (
    Change,
    TodayView,
    describe,
    market_rows,
    sentence,
    week_plan,
)


def _view(**kw: object) -> TodayView:
    base = dict(
        today=date(2026, 12, 22),
        names=("Wren", "Idris"),
        last_trading=date(2026, 12, 18),
        move=Dec(877),
        overdue=0,
        needs=(),
        changes=(),
        since="since Friday",
        holdings=(),
        price_time="",
        chart_key="",
        chart=(),
        markets=(),
        markets_time="",
        has_fred=False,
        week=(),
    )
    base.update(kw)
    return TodayView(**base)  # type: ignore[arg-type]


def test_sentence_template() -> None:
    from pyggy.viewmodels.today import NeedsYou

    needs = (NeedsYou("a", "b", "x"), NeedsYou("c", "d", "y"))
    text = sentence(_view(needs=needs))
    assert text == (
        "Your investments rose $877 on Friday, and nothing is overdue. "
        "Two things need you when you have a minute."
    )
    assert "fell $5 yesterday, and 1 bill is overdue" in sentence(
        _view(move=Dec(-5), last_trading=date(2026, 12, 21), overdue=1)
    )
    assert sentence(_view(move=None)).startswith("Nothing is overdue.")


def test_dividend_line() -> None:
    head, detail = describe(
        Change(
            "dividend",
            Dec(998),
            {"fund": "VXUS", "pct": Dec("2.05"), "dividend": Dec(948), "drop": Dec(998)},
        )
    )
    assert head == "VXUS fell 2.05%, mostly from paying a dividend"
    assert detail == "About $948 is on its way to you, against a $998 drop in price."


def test_markets_only_what_touches_the_plan() -> None:
    pts = {"MORTGAGE30US": [(date(2026, 12, 10), Dec("7.23")), (date(2026, 12, 17), Dec("7.15"))]}
    rows = market_rows(pts, Dec("6.4"))
    assert rows[0].name == "30-year mortgage" and rows[0].change == "▼ 0.08"
    assert rows[0].note == "Your Buy a home tab uses 6.40%"
    assert market_rows(pts, Dec("7.15"))[0].note == ""  # same rate: nothing to say


def test_week_plan_has_market_hours() -> None:
    plan = week_plan(date(2026, 12, 22), [], [])
    assert plan[0].day.isoformat() == "2026-12-21"
    notes = {p.day.day: p.market for p in plan}
    assert notes[24] == "Markets close 1 pm" and notes[25].startswith("Markets closed")
    assert notes[22] == "Markets open 9:30"
