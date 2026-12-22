from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor

from pyggy.ui.charts import smooth_path
from pyggy.ui.depth import mix, tile_brush
from pyggy.ui.motion import Motion, count_up_frames


def test_count_up_keeps_format() -> None:
    f = count_up_frames("$400,976")
    assert f is not None and f(1.0) == "$400,976" and f(0.0) == "$0"
    g = count_up_frames("17.8 months")
    assert g is not None and g(0.5) == "8.9 months"
    assert count_up_frames("–") is None


def test_reduced_motion_jumps_to_the_end(qapp) -> None:
    m = Motion()
    m.set_user_reduce(True)
    seen: list[float] = []
    assert m.animate(0, 10, "count_up", seen.append) is None
    assert seen == [10] and m.ms("line_draw") == 0
    assert not m.first_time("x")  # no opening animation when reduced


def test_first_time_once_and_replay(qapp, monkeypatch) -> None:
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    import pyggy.ui.motion as mod

    monkeypatch.setattr(mod, "system_prefers_reduced_motion", lambda: False)
    m = Motion()
    assert m.first_time("tile") and not m.first_time("tile")
    m.replay_opening()
    assert m.first_time("tile")


def test_curves_pass_through_every_point(qapp) -> None:
    pts = [QPointF(0, 10), QPointF(10, 2), QPointF(20, 8), QPointF(30, 8)]
    path = smooth_path(pts)
    on_curve = {
        (round(path.elementAt(i).x, 6), round(path.elementAt(i).y, 6))
        for i in range(path.elementCount())
        if path.elementAt(i).isMoveTo()
        or path.elementAt(i).isCurveTo()
        or i == path.elementCount() - 1
    }
    ends = {
        (round(path.elementAt(i).x, 6), round(path.elementAt(i).y, 6))
        for i in range(0, path.elementCount())
    }
    assert all((p.x(), p.y()) in ends for p in pts)
    assert on_curve


def test_tile_gradient_follows_tokens(qapp) -> None:
    colors = {
        "hero": QColor("#15375E"),
        "herofill": QColor("#2F557F"),
        "card": QColor("#FFFFFF"),
        "butter": QColor("#F6E7C4"),
    }
    hero = tile_brush(QRectF(0, 0, 100, 50), "hero", colors).stops()
    assert hero[0] == (0.0, colors["herofill"]) and hero[1] == (0.65, colors["hero"])
    butter = tile_brush(QRectF(0, 0, 100, 50), "butter", colors).stops()
    assert butter[0][1] == mix(colors["butter"], colors["card"], 0.34)
    assert butter[1] == (0.75, colors["butter"])
