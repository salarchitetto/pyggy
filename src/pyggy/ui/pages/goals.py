"""Goals tab (canvas "Goals") plus contribution-limit trackers (spec 8)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from finance_core.goals import Goal, summary
from pyggy.storage.repos import planning
from pyggy.ui import theme
from pyggy.ui.goal_dialog import EXAMPLES, GoalDialog
from pyggy.ui.pages.common import METER_ROLE, MeterDelegate, make_table
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.storage.db import Database
    from pyggy.ui.main_window import MainWindow

SPAN_MONTHS = 60


class Timeline(QWidget):
    """One bar per goal from today to its finish; the tick marks the target date."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, int | None, int | None, bool]] = []
        self.start = date(2000, 1, 1)
        theme.manager().changed.connect(self.update)

    def set_rows(self, rows: list[tuple[str, int | None, int | None, bool]], start: date) -> None:
        self.rows, self.start = rows, start
        self.setFixedHeight(28 * len(rows) + 26)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        c = theme.manager().colors
        mgr = theme.manager()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(theme.make_font("label", mgr.small, mgr.family))
        left, right = 160, self.width() - 30  # room for the last year label
        width = right - left
        for year in range(0, SPAN_MONTHS + 1, 12):
            x = left + year / SPAN_MONTHS * width
            p.setPen(QPen(QColor(c["rule"]), 1))
            p.drawLine(int(x), 0, int(x), self.height() - 18)
            p.setPen(QColor(c["muted"]))
            p.drawText(
                QRectF(x - 30, self.height() - 16, 60, 16),
                Qt.AlignmentFlag.AlignCenter,
                str(self.start.year + year // 12),
            )
        for i, (name, finish, target, late) in enumerate(self.rows):
            y = 4 + i * 28
            p.setPen(QColor(c["ink"]))
            p.drawText(QRectF(0, y, left - 8, 20), Qt.AlignmentFlag.AlignVCenter, name)
            if finish is not None:
                w = min(finish, SPAN_MONTHS) / SPAN_MONTHS * width
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c["spend"] if late else c["inv"]))
                p.drawRoundedRect(QRectF(left, y + 5, max(3.0, w), 10), 3, 3)
            if target is not None and target <= SPAN_MONTHS:
                x = left + target / SPAN_MONTHS * width
                p.fillRect(QRectF(x - 1, y, 2, 20), QColor(c["ink"]))
        p.end()


class GoalsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self._loading = False
        self.add_button = button("Add a goal…", self._add, kind="primary")
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_aside = Tile("hero", "Set aside", lead=True)
        self.t_track = Tile("butter", "On track")
        self.t_month = Tile("sky", "Each month")
        self.t_next = Tile("mist", "Next to finish")
        for t, stretch in (
            (self.t_aside, 13),
            (self.t_track, 10),
            (self.t_month, 10),
            (self.t_next, 10),
        ):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        self.when = Card("When you’ll get there")
        self.when.add_header_widget(label("At this pace, est. · tick = target date", muted=True))
        self.timeline = Timeline()
        self.when.body.addWidget(self.timeline)
        lay.addWidget(self.when)
        row = QHBoxLayout()
        row.setSpacing(8)
        # Nothing yet: say what goals are for, with the way to add one right there.
        self.empty = Card("No goals yet")
        self.empty.body.addWidget(
            label(
                f"Save toward something with a target and a date. {EXAMPLES} Pyggy shows "
                "when you’ll get there at the pace you set, and what’s set aside for it.",
                muted=True,
                wrap=True,
            )
        )
        empty_row = QHBoxLayout()
        empty_row.addWidget(button("Add your first goal…", self._add, kind="primary"))
        empty_row.addStretch(1)
        self.empty.body.addLayout(empty_row)
        self.empty.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay.addWidget(self.empty)
        self.list_card = Card("Your goals")
        self.list_card.add_header_widget(button("Add a goal…", self._add, kind="primary"))
        self.whose_button = button("Whose is it…", self._whose)
        self.list_card.add_header_widget(self.whose_button)
        self.list_card.add_header_widget(button("Remove", self._remove))
        self.table = make_table(["Goal", "Progress", "Saved", "Target", "Each month", "Status"])
        self.table.setItemDelegateForColumn(1, MeterDelegate(self.table))
        self.table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked)
        self.table.itemChanged.connect(self._edited)
        self.list_card.body.addWidget(self.table)
        self.list_card.body.addWidget(
            label("Double-click Saved, Target or Each month to change it.", muted=True)
        )
        self.enough = label("", muted=True, wrap=True)
        self.list_card.body.addWidget(self.enough)
        self.limits = Card("Contribution limits this year")
        self.limit_table = make_table(["Account", "Used", "Limit", "Room", "Deadline"])
        self.limit_table.setItemDelegateForColumn(1, MeterDelegate(self.limit_table))
        self.limits.body.addWidget(self.limit_table)
        self.limits.body.addWidget(
            label(
                "Includes paychecks still to come this year. Limits from the IRS for your age.",
                muted=True,
                wrap=True,
            )
        )
        row.addWidget(self.list_card, 3)
        row.addWidget(self.limits, 2)
        lay.addLayout(row)
        lay.addStretch()

    def header_widget(self) -> QWidget | None:
        return self.add_button

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot = snapshot
        p = snapshot.planner
        if p is None:
            return
        self.empty.setVisible(not p.goals)
        self.when.setVisible(bool(p.goals))
        hide = ui.hide_amounts
        today = p.today
        self.summary.setText(summary(p.goals, today, lambda v: fmt.money(v, hidden=hide)))
        when = fmt.when_short(snapshot.generated_at, snapshot.generated_at, comma=True)
        where = ", ".join(p.set_aside_accounts) or "your savings"
        allocated = sum((g.saved for g in p.goals), Decimal(0))
        self.t_aside.set(
            fmt.money(p.set_aside, hidden=hide),
            f"in {where}"
            + (f"; goals count {fmt.money(allocated, hidden=hide)}" if allocated else ""),
            when,
            hidden=hide,
        )
        open_goals = [g for g in p.goals if not g.done]
        on = [g for g in open_goals if g.on_track(today)]
        self.t_track.set(f"{len(on)} of {len(open_goals)}", "goals still to finish", when)
        monthly = sum((g.monthly for g in open_goals), Decimal(0))
        self.t_month.set(fmt.money(monthly, hidden=hide), "going into goals", when, hidden=hide)
        nxt = min(
            (g for g in open_goals if g.finish(today)),
            key=lambda g: g.finish(today) or date.max,
            default=None,
        )
        f = nxt.finish(today) if nxt else None
        self.t_next.set(
            f"{f:%b %Y}" if f else "–",
            nxt.name if nxt else "nothing is going in",
            when,
            estimate=bool(nxt),
        )

        def months_to(d: date | None) -> int | None:
            return None if d is None else (d.year - today.year) * 12 + d.month - today.month

        self.timeline.set_rows(
            [
                (g.name, g.months_left(), months_to(g.target_date), not g.on_track(today))
                for g in p.goals
                if not g.done
            ],
            today,
        )
        self._loading = True
        self.goals = list(p.goals)
        two = snapshot.two_people
        self.whose_button.setVisible(two)
        names = fmt.first_names(snapshot.profile)
        self.table.setRowCount(len(p.goals))
        for r, g in enumerate(p.goals):
            meter = QTableWidgetItem()
            meter.setData(METER_ROLE, (float(g.saved / g.target) if g.target else 0.0, hide))
            meter.setFlags(meter.flags() & ~Qt.ItemFlag.ItemIsEditable)
            status = (
                "Done"
                if g.done
                else "On track"
                if g.on_track(today)
                else f"Needs {fmt.money((g.needed_monthly(today) or 0) - g.monthly)} more a month"
            )
            cells = [
                _item(self._named(g, names) if two else g.name, False),
                meter,
                self._edit_item(g.saved, hide),
                self._edit_item(g.target, hide),
                self._edit_item(g.monthly, hide),
                _item(status, False),
            ]
            if not g.on_track(today):
                cells[5].setForeground(self.window_ref.palette().brightText())
            for c, item in enumerate(cells):
                self.table.setItem(r, c, item)
        _fit(self.table, len(p.goals), fixed={1: 110})
        self._loading = False
        ret = snapshot.retirement
        if ret is not None:
            from pyggy.ui.pages.common import plan_extras

            o = ret.outlook(
                ret.growth_default,
                ret.monthly_default,
                ret.spending_default,
                **plan_extras(self.window_ref),
            )
            self.enough.setText(
                f"Your long-term goal, “enough”, is on the Retirement tab: "
                f"{fmt.money(ret.invested, hidden=hide)} of "
                f"{fmt.money(o.enough, hidden=hide)}."
            )
        self.limit_table.setRowCount(len(p.trackers))
        for i, t in enumerate(p.trackers):
            used = t.used + t.planned
            meter = QTableWidgetItem()
            meter.setData(METER_ROLE, (float(used / t.limit) if t.limit else 0.0, hide))
            cells = [
                _item(t.name, False),
                meter,
                _item(fmt.money(t.limit)),
                _item(fmt.money(max(Decimal(0), t.limit - used), hidden=hide)),
                _item(t.deadline, muted=True),
            ]
            for c, item in enumerate(cells):
                self.limit_table.setItem(i, c, item)
        _fit(self.limit_table, len(p.trackers), fixed={1: 110})

    @staticmethod
    def _edit_item(value: Decimal | None, hide: bool) -> QTableWidgetItem:
        item = _item("" if value is None else fmt.money(value, hidden=hide))
        if value is None:
            item.setToolTip("No amount yet: type one in")
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        return item

    @staticmethod
    def _named(goal: Goal, names: dict[int, str]) -> str:
        return f"{fmt.person_mark(goal.whose, names)}  {goal.name}"

    def _change(self, change: Callable[[list[dict[str, Any]]], None], message: str) -> None:
        """Change the stored goals, not the ones shown: those have the 529 spread in, and
        a person's view shows only some of them."""

        def work(db: Database) -> None:
            goals = [dict(g) for g in planning.get_setting(db, "goals", []) or []]
            change(goals)
            planning.set_setting(db, "goals", goals)

        self.window_ref.write(work, message)

    def _edited(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() not in (2, 3, 4):
            return
        try:
            value = Decimal(item.text().replace("$", "").replace(",", ""))
        except InvalidOperation:
            return
        shown = self.goals[item.row()]
        key = {2: "saved", 3: "target", 4: "monthly"}[item.column()]
        before = {"saved": shown.saved, "target": shown.target, "monthly": shown.monthly}[key]

        def change(goals: list[dict[str, Any]]) -> None:
            for g in goals:
                if str(g.get("id", g.get("name"))) != shown.id:
                    continue
                if key == "target" or before is None:
                    g[key] = str(value)
                else:  # saved and monthly may include the 529: move the stored part by as much
                    g[key] = str(Decimal(str(g.get(key) or 0)) + value - before)

        self._change(change, "Goal updated.")

    def _whose(self) -> None:
        from pyggy.ui.people_dialog import pick_whose

        row = self.table.currentRow()
        if self.snapshot is None or not 0 <= row < len(getattr(self, "goals", [])):
            self.window_ref.notify("Pick a goal first.")
            return
        goal = self.goals[row]
        picked = pick_whose(
            self,
            fmt.first_names(self.snapshot.profile),
            "Whose goal is it?",
            f"{goal.name} belongs to:",
            "Both",
            goal.whose or 0,
        )
        if picked is None:
            return

        def change(goals: list[dict[str, Any]]) -> None:
            for g in goals:
                if str(g.get("id", g.get("name"))) == goal.id:
                    if picked:
                        g["whose"] = str(picked)
                    else:
                        g.pop("whose", None)

        self._change(change, "Saved.")

    def _add(self) -> None:
        snap = self.snapshot
        today = snap.planner.today if snap and snap.planner else datetime.now().astimezone().date()
        names = fmt.first_names(snap.profile) if snap is not None and snap.two_people else None
        dialog = GoalDialog(self, today, names, snap.person if snap else None)
        if not dialog.exec():
            return
        entry = dialog.entry()
        self._change(lambda goals: goals.append(entry), dialog.summary())

    def _remove(self) -> None:
        row = self.table.currentRow()
        if not 0 <= row < len(getattr(self, "goals", [])):
            self.window_ref.notify("Pick a goal first.")
            return
        goal = self.goals[row]

        def change(goals: list[dict[str, Any]]) -> None:
            goals[:] = [g for g in goals if str(g.get("id", g.get("name"))) != goal.id]

        self._change(change, f"Removed {goal.name}.")
