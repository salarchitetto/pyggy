"""This month's own charts and table pieces, drawn with QPainter.

- ``CashFlowSteps``: checking over the next 30 days as a step line (the balance only moves
  when money comes in or goes out), with a dot for each: green in, red out.
- ``MonthBars``: one bar a month (Paid back by friends).
- ``StatusDelegate`` and ``ChargeDelegate``: the recurring audit's status pill and the charge
  name with its type beside it, in muted text.

Money is only turned into floats here, for drawing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolTip, QWidget

from pyggy.ui import theme
from pyggy.ui.charts import Reveal, axis_label, nice_step, rounded_top_bar, tooltip_html
from pyggy.ui.design import tokens
from pyggy.viewmodels import format as fmt

# Money in and money out. The palette has no green or red, and these two read as in and out
# at a glance; each is tuned for contrast on its mode's card colour.
IN_OUT = {False: ("#1E8A5A", "#C73E3A"), True: ("#3DBE86", "#F0716B")}


def in_out() -> tuple[QColor, QColor]:
    good, bad = IN_OUT[theme.manager().dark]
    return QColor(good), QColor(bad)


@dataclass(frozen=True)
class FlowDot:
    day: int  # days from today
    amount: Decimal  # + in, - out
    label: str


class CashFlowSteps(QWidget):
    """Checking, today and the next 30 days, as steps. Hover a day for what happens on it."""

    def __init__(self, height: int = 210) -> None:
        super().__init__()
        self.balances: list[Decimal] = []
        self.dots: list[FlowDot] = []
        self.start = date(2000, 1, 1)  # set with the data
        self.hidden = False
        self.hover = -1
        self.margins = (52, 10, 14, 22)
        self.reveal = Reveal(self, f"steps:{id(self)}")
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        theme.manager().changed.connect(self.update)

    def set_data(
        self, start: date, balances: Sequence[Decimal], dots: Sequence[FlowDot], hidden: bool
    ) -> None:
        self.start, self.balances, self.dots = start, list(balances), list(dots)
        self.hidden = hidden
        self.reveal.maybe_start()
        self.update()

    # -- geometry ------------------------------------------------------------------
    def _plot(self) -> QRectF:
        left, top, right, bottom = self.margins
        return QRectF(left, top, self.width() - left - right, self.height() - top - bottom)

    def _range(self) -> tuple[float, float]:
        """The axis hugs the balance, so a $500 bill shows on a $40k balance; it starts at
        zero when the balance comes near it."""
        values = [float(v) for v in self.balances] or [0.0]
        top, bottom = max(values), min(values)
        if bottom > 0 and bottom < (top - bottom) * 2:
            bottom = 0.0
        step = nice_step((top - bottom) or abs(top) or 1.0)
        lo = step * (bottom // step)
        hi = step * -(-top // step)
        return lo, hi if hi > lo else lo + step

    def _x(self, day: float) -> float:
        plot = self._plot()
        return plot.left() + day / max(1, len(self.balances) - 1) * plot.width()

    def _y(self, v: float, lo: float, hi: float) -> float:
        plot = self._plot()
        return plot.bottom() - (v - lo) / ((hi - lo) or 1) * plot.height()

    # -- drawing -------------------------------------------------------------------
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        mgr = theme.manager()
        c = mgr.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(theme.make_font("label", mgr.small, mgr.family))
        plot = self._plot()
        lo, hi = self._range()
        step = nice_step(hi - lo)
        v = lo
        while v <= hi + 0.001:
            y = self._y(v, lo, hi)
            painter.setPen(QPen(QColor(c["rule"]), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            if not self.hidden:
                painter.setPen(QColor(c["muted"]))
                painter.drawText(
                    QRectF(0, y - 10, plot.left() - 8, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    axis_label(v),
                )
            v += step
        n = len(self.balances)
        painter.setPen(QColor(c["muted"]))
        for day in range(0, n, 5):
            d = self.start + timedelta(days=day)
            text = "Today" if day == 0 else f"{d:%b} {d.day}"
            align = Qt.AlignmentFlag.AlignLeft if day == 0 else Qt.AlignmentFlag.AlignCenter
            x = self._x(day)
            rect = (
                QRectF(x, plot.bottom() + 4, 60, 16)
                if day == 0
                else QRectF(x - 30, plot.bottom() + 4, 60, 16)
            )
            if x + 30 <= self.width():
                painter.drawText(rect, align, text)
        if n >= 2 and not self.hidden:
            painter.save()
            self.reveal.clip(painter, plot)
            path = QPainterPath(QPointF(self._x(0), self._y(float(self.balances[0]), lo, hi)))
            for i in range(1, n):
                path.lineTo(QPointF(self._x(i), self._y(float(self.balances[i - 1]), lo, hi)))
                path.lineTo(QPointF(self._x(i), self._y(float(self.balances[i]), lo, hi)))
            painter.setPen(QPen(QColor(c["inv"]), 2))
            painter.drawPath(path)
            good, bad = in_out()
            painter.setPen(QPen(QColor(c["card"]), 1.5))
            for dot in self.dots:
                if not 0 <= dot.day < n:
                    continue
                painter.setBrush(good if dot.amount > 0 else bad)
                y = self._y(float(self.balances[dot.day]), lo, hi)
                painter.drawEllipse(QPointF(self._x(dot.day), y), 5, 5)
            painter.restore()
        if 0 <= self.hover < n and not self.hidden:
            x = self._x(self.hover)
            painter.setPen(QPen(QColor(c["ink"]), 1))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        painter.end()

    def _index(self, x: float) -> int:
        plot = self._plot()
        n = len(self.balances)
        if n < 2 or not plot.left() - 4 <= x <= plot.right() + 4:
            return -1
        return max(0, min(n - 1, round((x - plot.left()) / plot.width() * (n - 1))))

    def tip(self, index: int) -> str:
        d = self.start + timedelta(days=index)
        rows: list[tuple[str, Decimal | str]] = [
            (dot.label, fmt.signed_money(dot.amount)) for dot in self.dots if dot.day == index
        ]
        rows.append(("Checking after, est.", fmt.money(self.balances[index])))
        return tooltip_html("Today" if index == 0 else f"{d:%a} {d:%b} {d.day}", rows)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        index = self._index(event.position().x())
        if index == self.hover:
            return
        self.hover = index
        self.update()
        if index < 0 or self.hidden:
            QToolTip.hideText()
            return
        x = self._x(index) + (10 if index < len(self.balances) * 0.66 else -200)
        QToolTip.showText(
            self.mapToGlobal(QPoint(int(x), int(self._plot().top()))), self.tip(index), self
        )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self.hover = -1
        QToolTip.hideText()
        self.update()


class MonthBars(QWidget):
    """One bar a month with a grid and month initials; hover for the exact figure."""

    def __init__(self, height: int = 180, value_label: str = "Paid back") -> None:
        super().__init__()
        self.values: list[Decimal] = []
        self.labels: list[str] = []
        self.titles: list[str] = []
        self.value_label = value_label
        self.hidden = False
        self.margins = (52, 10, 10, 22)
        self.reveal = Reveal(self, f"monthbars:{id(self)}")
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        theme.manager().changed.connect(self.update)

    def set_values(
        self,
        values: Sequence[Decimal],
        labels: Sequence[str],
        hidden: bool,
        titles: Sequence[str] = (),
    ) -> None:
        """``labels`` go under the bars; ``titles`` (default: the labels) head the hover."""
        self.values, self.labels, self.hidden = list(values), list(labels), hidden
        self.titles = list(titles) or list(labels)
        self.reveal.maybe_start()
        self.update()

    def _plot(self) -> QRectF:
        left, top, right, bottom = self.margins
        return QRectF(left, top, self.width() - left - right, self.height() - top - bottom)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        mgr = theme.manager()
        c = mgr.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(theme.make_font("label", mgr.small, mgr.family))
        plot = self._plot()
        top = max((float(v) for v in self.values), default=0.0) or 1.0
        step = nice_step(top)
        hi = step * max(1, -(-top // step))
        v = 0.0
        while v <= hi + 0.001:
            y = plot.bottom() - v / hi * plot.height()
            painter.setPen(QPen(QColor(c["rule"]), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            if not self.hidden:
                painter.setPen(QColor(c["muted"]))
                painter.drawText(
                    QRectF(0, y - 10, plot.left() - 8, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    axis_label(v),
                )
            v += step
        if not self.values:
            painter.end()
            return
        col = plot.width() / len(self.values)
        good, _bad = in_out()
        for i, value in enumerate(self.values):
            painter.setPen(QColor(c["muted"]))
            if i < len(self.labels):
                painter.drawText(
                    QRectF(plot.left() + i * col, plot.bottom() + 4, col, 16),
                    Qt.AlignmentFlag.AlignCenter,
                    self.labels[i],
                )
            if self.hidden or value <= 0:
                continue
            h = float(value) / hi * plot.height() * self.reveal.progress
            bar = QRectF(plot.left() + i * col + col * 0.2, plot.bottom() - h, col * 0.6, h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(good)
            painter.drawPath(rounded_top_bar(bar, tokens.radius("bar")))
        painter.end()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if self.hidden or not self.values:
            return
        plot = self._plot()
        col = plot.width() / len(self.values)
        i = int((event.position().x() - plot.left()) // col)
        if 0 <= i < len(self.values) and i < len(self.titles):
            QToolTip.showText(
                event.globalPosition().toPoint(),
                tooltip_html(self.titles[i], [(self.value_label, self.values[i])]),
                self,
            )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        QToolTip.hideText()


STATUS_ROLE = int(Qt.ItemDataRole.UserRole) + 11  # "active", "yearly", "stopped"
KIND_ROLE = int(Qt.ItemDataRole.UserRole) + 12  # the charge's type, drawn muted after its name


def _blank_cell(
    painter: QPainter,
    option: QStyleOptionViewItem,
    index: QModelIndex | QPersistentModelIndex,
    delegate: QStyledItemDelegate,
) -> None:
    """The cell's background and rule as the table draws them, without its text."""
    opt = QStyleOptionViewItem(option)
    delegate.initStyleOption(opt, index)
    opt.text = ""
    widget = opt.widget
    style = widget.style() if widget is not None else None
    if style is not None:
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)


class StatusDelegate(QStyledItemDelegate):
    """Active, Yearly or Stopped as a small rounded label at the start of the cell."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        _blank_cell(painter, option, index, self)
        status = index.data(STATUS_ROLE)
        if not status:
            return
        c = theme.manager().colors
        fill, ink = {
            "active": (c["mist"], c["ink"]),
            "yearly": (c["sky"], c["ink"]),
            "stopped": (c["soft"], c["muted"]),
        }.get(str(status), (c["soft"], c["ink"]))
        text = str(status).capitalize()
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold)
        width = QFontMetrics(font).horizontalAdvance(text) + 14
        rect = option.rect
        pill = QRectF(rect.left() + 4, rect.center().y() - 9, width, 18)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(pill, 6, 6)
        painter.setPen(QColor(ink))
        painter.setFont(font)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class ChargeDelegate(QStyledItemDelegate):
    """The charge's name in the table's text, then its type in muted text."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        kind = str(index.data(KIND_ROLE) or "")
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        c = theme.manager().colors
        _blank_cell(painter, option, index, self)
        painter.save()
        rect = option.rect.adjusted(4, 0, -4, 0)
        bold = QFont(option.font)
        bold.setWeight(QFont.Weight.DemiBold)
        painter.setFont(bold)
        painter.setPen(QColor(c["ink"]))
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(rect, flags, name)
        if kind:
            painter.setFont(option.font)
            painter.setPen(QColor(c["muted"]))
            offset = QFontMetrics(bold).horizontalAdvance(name) + 6
            painter.drawText(rect.adjusted(offset, 0, 0, 0), flags, kind)
        painter.restore()

    def sizeHint(  # noqa: N802 - Qt API
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        size = super().sizeHint(option, index)
        kind = str(index.data(KIND_ROLE) or "")
        if kind:
            size.setWidth(size.width() + option.fontMetrics.horizontalAdvance(kind) + 18)
        return size


@dataclass(frozen=True)
class Row:
    title: str
    value: str
    note: str = ""  # a muted second line (a date)
    tone: str = ""  # "in": money in, green; "" the text colour
    strong: bool = False


class RowList(QWidget):
    """Rows of title and figure with a rule between them (the event list under the cash-flow
    chart, and How the pace is worked out)."""

    def __init__(self, row_height: int = 38) -> None:
        super().__init__()
        self.rows: list[Row] = []
        self.row_height = row_height
        theme.manager().changed.connect(self.update)

    def set_rows(self, rows: Sequence[Row]) -> None:
        self.rows = list(rows)
        self.setFixedHeight(max(1, len(self.rows)) * self.row_height)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        mgr = theme.manager()
        c = mgr.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = theme.make_font("table", mgr.small, mgr.family)
        small = theme.make_font("label", mgr.small, mgr.family)
        bold = QFont(text)
        bold.setWeight(QFont.Weight.DemiBold)
        good, _bad = in_out()
        w, h = self.width(), self.row_height
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for i, row in enumerate(self.rows):
            top = i * h
            if i:
                painter.setPen(QPen(QColor(c["rule"]), 1))
                painter.drawLine(QPointF(0, top + 0.5), QPointF(w, top + 0.5))
            value_font = bold
            painter.setFont(value_font)
            value_w = QFontMetrics(value_font).horizontalAdvance(row.value) + 4
            painter.setPen(good if row.tone == "in" else QColor(c["ink"]))
            painter.drawText(QRectF(w - value_w - 2, top, value_w, h), right, row.value)
            title_rect = QRectF(0, top, w - value_w - 12, h)
            painter.setPen(QColor(c["ink"]))
            painter.setFont(bold if row.strong else text)
            if row.note:
                line = QFontMetrics(text).height()
                note_line = QFontMetrics(small).height()
                y0 = top + (h - line - note_line) / 2
                painter.drawText(QRectF(0, y0, title_rect.width(), line), left, row.title)
                painter.setFont(small)
                painter.setPen(QColor(c["muted"]))
                painter.drawText(
                    QRectF(0, y0 + line, title_rect.width(), note_line), left, row.note
                )
            else:
                painter.drawText(title_rect, left, row.title)
        painter.end()
