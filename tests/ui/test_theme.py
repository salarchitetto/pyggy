from PySide6.QtCore import QSettings

from pyggy.ui import theme
from pyggy.ui.design import tokens
from pyggy.ui.widgets import MoneyLabel, SegmentedSwitch, ToggleSwitch


def test_every_theme_has_every_role():
    roles = set(tokens.raw()["roles"]) | {"heroink"}  # heroink is filled in by tokens.py
    assert tokens.size("sidebar_item_small") == 32
    assert tokens.default_theme() == "Harbor" and len(tokens.theme_names()) == 6
    for name in tokens.theme_names():
        for mode in tokens.MODES:
            assert set(tokens.palette(name, mode)) == roles, (name, mode)


def test_type_and_sizes_follow_tokens():
    assert tokens.type_style("lead_figure").size == 38
    assert tokens.type_style("lead_figure", small=True).size == 30
    assert tokens.radius("card") == 18 and tokens.radius("button") == 11
    assert tokens.motion_ms("count_up") == 900 and len(tokens.shadow("card")) == 2


def test_qss_builds_for_all_themes():
    for name in tokens.theme_names():
        for mode in tokens.MODES:
            qss = theme.build_qss(tokens.palette(name, mode), small=mode == "dark")
            assert "QListWidget#nav::item:selected" in qss
            assert tokens.palette(name, mode)["hero"] in qss


def test_manager_switches_theme_and_mode(qapp):
    mgr = theme.manager()
    mgr.install(qapp)
    mgr.set_theme("Plum", "dark")
    assert mgr.dark and mgr.colors["bg"] == tokens.palette("Plum", "dark")["bg"]
    mgr.set_theme("Nonexistent", "light")
    assert mgr.theme == "Harbor" and not mgr.dark
    assert qapp.font().family() in ("Figtree", "Segoe UI")


def test_hidden_money_has_fixed_width(qtbot):
    short, long = MoneyLabel(), MoneyLabel()
    qtbot.addWidget(short)
    qtbot.addWidget(long)
    short.set_text("$5", hidden=True)
    long.set_text("$5,000,000", hidden=True)
    assert short.sizeHint().width() == long.sizeHint().width()
    assert long.accessibleName() == "hidden amount"


def test_segmented_and_toggle(qtbot):
    seg = SegmentedSwitch(["Holdings", "What if"])
    toggle = ToggleSwitch(True, "Only within my limit")
    qtbot.addWidget(seg)
    qtbot.addWidget(toggle)
    seen = []
    seg.changed.connect(seen.append)
    seg.group.button(1).click()
    assert seg.current() == 1 and seen == [1]
    toggle.click()
    assert not toggle.isChecked()


def test_small_window_switch(qtbot, tmp_path):
    from datetime import date

    from pyggy.context import open_demo_context
    from pyggy.ui.main_window import MainWindow

    ctx = open_demo_context(date(2026, 12, 21))
    win = MainWindow(ctx, settings=QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat))
    qtbot.addWidget(win)
    win.show()
    win.resize(1100, 700)
    qtbot.waitUntil(lambda: theme.manager().small, timeout=3000)
    assert win.side_panel.width() == 156
    win.resize(1440, 900)
    qtbot.waitUntil(lambda: not theme.manager().small, timeout=3000)
    assert win.side_panel.width() == 184
    win.background.wait()


def test_monty_renders_in_full_and_as_a_head(qtbot):
    from PySide6.QtGui import QImage

    from pyggy.ui.monty import Monty

    for head, mood in ((False, "idle"), (False, "nap"), (False, "joy"), (True, "idle")):
        widget = Monty(120, head=head)
        widget.set_mood(mood)
        qtbot.addWidget(widget)
        img = QImage(120, 120, QImage.Format.Format_ARGB32)
        img.fill(0)
        widget.render(img)
        painted = sum(
            1
            for x in range(0, 120, 4)
            for y in range(0, 120, 4)
            if img.pixelColor(x, y).alpha() > 0
        )
        assert painted > 60, (head, mood)  # something real was drawn
