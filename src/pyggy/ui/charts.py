"""Charts drawn with QPainter, following the Design system "Charts" page.

Rules: horizontal grid lines only, in ``rule``; axis text in Label style, ``muted``.
Real spending is always ``spend``; invested is always ``inv``; 401(k) sits on invested, pale
(``k401``) with an ``inv`` outline. Bars start at zero, 3 px apart, with 3 px rounded tops.
Hover: a one-pixel ink line and a tooltip with exact figures beside the point. Money is only
turned into floats here, for drawing.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from pyggy.ui import theme

BAR_RADIUS = 3.0


def nice_step(top: float, steps: int = 4) -> float:
    """A round grid step (1, 2, 2.5, 5 x 10^n) giving about ``steps`` lines."""
    if top <= 0:
        return 1.0
    raw = top / steps
    magnitude = 10 ** len(str(int(raw))) / 10 if raw >= 1 else 1
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * magnitude:
            return float(factor * magnitude)
    return float(10 * magnitude)


def axis_label(value: float) -> str:
    if value == 0:
        return "$0"
    if value >= 1000:
        k = value / 1000
        return f"${k:g}k"
    return f"${value:g}"


def rounded_top_bar(rect: QRectF, radius: float = BAR_RADIUS) -> QPainterPath:
    path = QPainterPath()
    r = min(radius, rect.width() / 2, rect.height())
    path.moveTo(rect.left(), rect.bottom())
    path.lineTo(rect.left(), rect.top() + r)
    path.quadTo(rect.left(), rect.top(), rect.left() + r, rect.top())
    path.lineTo(rect.right() - r, rect.top())
    path.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + r)
    path.lineTo(rect.right(), rect.bottom())
    path.closeSubpath()
    return path


@dataclass(frozen=True)
class FlowColumn:
    label: str  # full month name for the tooltip, e.g. "September" or "December so far"
    take_home: Decimal
    spending: Decimal
    invested: Decimal
    k401: Decimal
    empty: bool = False  # a future month


class CashFlowChart(QWidget):
    """Twelve month columns lined up with the table below (shared column geometry)."""

    picked = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.columns: list[FlowColumn] = []
        self.selected = -1
        self.hover = -1
        self.hidden = False
        self.left_frac, self.right_frac = 0.11, 0.098
        self.setMouseTracking(True)
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(182)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Monthly cash flow chart")
        theme.manager().changed.connect(self.update)

    def set_data(self, columns: Sequence[FlowColumn], selected: int, hidden: bool) -> None:
        self.columns = list(columns)
        self.selected = selected
        self.hidden = hidden
        self.update()

    # geometry shared with the table
    def plot_rect(self) -> QRectF:
        w = self.width()
        return QRectF(
            w * self.left_frac, 12, w * (1 - self.left_frac - self.right_frac), self.height() - 22
        )

    def column_rect(self, i: int) -> QRectF:
        plot = self.plot_rect()
        width = plot.width() / max(1, len(self.columns))
        return QRectF(plot.left() + i * width, plot.top(), width, plot.height())

    def _top(self) -> float:
        values = [float(max(c.take_home, c.spending, c.invested + c.k401)) for c in self.columns]
        top = max(values, default=0.0)
        step = nice_step(top)
        return step * max(1, -(-top // step))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        mgr = theme.manager()
        c = mgr.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        plot = self.plot_rect()
        top = self._top()
        step = nice_step(top)

        if 0 <= self.selected < len(self.columns):
            band = self.column_rect(self.selected).adjusted(2, -10, -2, 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c["sel"]))
            painter.drawRoundedRect(band, 4, 4)

        label_font = theme.make_font("label", mgr.small, mgr.family)
        painter.setFont(label_font)
        value = 0.0
        while value <= top + 0.001:
            y = plot.bottom() - (value / top) * plot.height() if top else plot.bottom()
            painter.setPen(QPen(QColor(c["rule"]), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            if not self.hidden:
                painter.setPen(QColor(c["muted"]))
                painter.drawText(
                    QRectF(0, y - 10, plot.left() - 10, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    axis_label(value),
                )
            value += step

        if not self.hidden and top > 0:
            for i, col in enumerate(self.columns):
                if col.empty:
                    continue
                rect = self.column_rect(i)
                scale = plot.height() / top

                def h(v: Decimal, scale: float = scale) -> float:
                    return max(0.0, float(v) * scale)

                # take-home: wide pale bar with a 2 px top line
                tk = QRectF(
                    rect.left() + rect.width() * 0.14,
                    plot.bottom() - h(col.take_home),
                    rect.width() * 0.72,
                    h(col.take_home),
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(c["take"]))
                painter.drawRect(tk)
                painter.setPen(QPen(QColor(c["takeline"]), 2))
                painter.drawLine(tk.topLeft(), tk.topRight())

                bar_w = rect.width() * 0.25
                gap = 3.0
                center = rect.center().x()
                spend = QRectF(
                    center - gap / 2 - bar_w,
                    plot.bottom() - h(col.spending),
                    bar_w,
                    h(col.spending),
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(c["spend"]))
                painter.drawPath(rounded_top_bar(spend))

                inv_h, k_h = h(col.invested), h(col.k401)
                x = center + gap / 2
                inv = QRectF(x, plot.bottom() - inv_h, bar_w, inv_h)
                painter.setBrush(QColor(c["inv"]))
                painter.drawPath(rounded_top_bar(inv) if k_h == 0 else self._rect_path(inv))
                if k_h > 0:
                    k = QRectF(x + 0.5, plot.bottom() - inv_h - k_h, bar_w - 1, k_h)
                    painter.setBrush(QColor(c["k401"]))
                    painter.setPen(QPen(QColor(c["inv"]), 1))
                    painter.drawPath(rounded_top_bar(k))

        if 0 <= self.hover < len(self.columns) and not self.hidden:
            rect = self.column_rect(self.hover)
            painter.setPen(QPen(QColor(c["ink"]), 1))
            painter.drawLine(
                QPointF(rect.center().x(), plot.top()), QPointF(rect.center().x(), plot.bottom())
            )
        painter.end()

    @staticmethod
    def _rect_path(rect: QRectF) -> QPainterPath:
        path = QPainterPath()
        path.addRect(rect)
        return path

    def _index_at(self, pos: QPointF) -> int:
        for i in range(len(self.columns)):
            if self.column_rect(i).contains(QPointF(pos.x(), self.plot_rect().center().y())):
                return i
        return -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        index = self._index_at(event.position())
        if index != self.hover:
            self.hover = index
            self.update()
            self._show_tip(index)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self.hover = -1
        QToolTip.hideText()
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        index = self._index_at(event.position())
        if index >= 0:
            self.picked.emit(index)

    def keyPressEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        key = event.key()  # type: ignore[attr-defined]
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.columns:
            step = -1 if key == Qt.Key.Key_Left else 1
            index = max(0, min(len(self.columns) - 1, max(self.selected, 0) + step))
            self.picked.emit(index)
            self.hover = index
            self._show_tip(index)
            return
        super().keyPressEvent(event)  # type: ignore[arg-type]

    def _show_tip(self, index: int) -> None:
        if index < 0 or self.hidden or self.columns[index].empty:
            QToolTip.hideText()
            return
        col = self.columns[index]
        rows = [
            ("Take-home", col.take_home),
            ("Real spending", col.spending),
            ("Invested", col.invested),
            ("401(k)", col.k401),
        ]
        html = tooltip_html(col.label, rows)
        rect = self.column_rect(index)
        x = rect.right() if index < 8 else rect.left() - 170
        QToolTip.showText(self.mapToGlobal(QPoint(int(x) + 6, int(rect.top()))), html, self)


def tooltip_html(title: str, rows: Sequence[tuple[str, Decimal | str]]) -> str:
    """Title first, then label and exact figure in two columns."""

    def fig(v: Decimal | str) -> str:
        if isinstance(v, Decimal):
            sign = "−" if v < 0 else ""
            return f"{sign}${abs(v):,.2f}"
        return v

    body = "".join(
        f"<tr><td style='padding-right:20px'>{label}</td>"
        f"<td align='right'><b>{fig(value)}</b></td></tr>"
        for label, value in rows
    )
    head = f"<b>{title}</b>" if title else ""
    return f"{head}<table cellspacing='0' cellpadding='0'>{body}</table>"


class Sparkline(QWidget):
    """The net-worth line on the lead tile: ``heroline`` over a ``herofill`` area."""

    def __init__(self) -> None:
        super().__init__()
        self.values: list[float] = []
        self.hidden = False
        self.setFixedHeight(34)
        theme.manager().changed.connect(self.update)

    def set_values(self, values: Sequence[Decimal], hidden: bool) -> None:
        self.values = [float(v) for v in values]
        self.hidden = hidden
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if self.hidden or len(self.values) < 2:
            return
        c = theme.manager().colors
        lo, hi = min(self.values), max(self.values)
        span = hi - lo or 1.0
        w, h = self.width(), self.height() - 2
        points = [
            QPointF(i / (len(self.values) - 1) * w, 1 + h - (v - lo) / span * h)
            for i, v in enumerate(self.values)
        ]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QPainterPath(QPointF(0, h + 1))
        for p in points:
            area.lineTo(p)
        area.lineTo(QPointF(w, h + 1))
        area.closeSubpath()
        painter.fillPath(area, QBrush(QColor(c["herofill"])))
        line = QPainterPath(points[0])
        for p in points[1:]:
            line.lineTo(p)
        painter.setPen(QPen(QColor(c["heroline"]), 2))
        painter.drawPath(line)
        painter.end()


class SegmentBar(QWidget):
    """Cash runway: one cell per month on the tile's ``slot`` track, filled with ``on``."""

    def __init__(self) -> None:
        super().__init__()
        self.cells: list[tuple[float, bool]] = []
        self.hidden = False
        self.setFixedHeight(12)
        theme.manager().changed.connect(self.update)

    def set_cells(self, cells: Sequence[tuple[float, bool]], hidden: bool) -> None:
        self.cells = list(cells)
        self.hidden = hidden
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self.cells:
            return
        c = theme.manager().colors
        painter = QPainter(self)
        gap = 2.0
        width = (self.width() - gap * (len(self.cells) - 1)) / len(self.cells)
        for i, (filled, right) in enumerate(self.cells):
            x = i * (width + gap)
            painter.fillRect(QRectF(x, 0, width, self.height()), QColor(c["slot"]))
            if self.hidden:
                continue
            fw = width * filled
            fx = x + (width - fw if right else 0)
            painter.fillRect(QRectF(fx, 0, fw, self.height()), QColor(c["on"]))
        painter.end()


class Meter(QWidget):
    """Budget meter: the bar is spending, the tick is today; stripes when over budget."""

    def __init__(self) -> None:
        super().__init__()
        self.share = 0.0
        self.marker = 0.0
        self.over = False
        self.hidden = False
        self.setFixedHeight(20)
        theme.manager().changed.connect(self.update)

    def set_values(self, share: float, marker: float, over: bool, hidden: bool) -> None:
        self.share, self.marker, self.over, self.hidden = share, marker, over, hidden
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        c = theme.manager().colors
        painter = QPainter(self)
        track = QRectF(0, 4, self.width(), 12)
        painter.fillRect(track, QColor(c["slot"]))
        if not self.hidden:
            fill = QRectF(0, 4, self.width() * min(1.0, self.share), 12)
            brush = QBrush(
                QColor(c["on"]),
                Qt.BrushStyle.BDiagPattern if self.over else Qt.BrushStyle.SolidPattern,
            )
            painter.fillRect(fill, brush)
        x = self.width() * min(1.0, self.marker)
        painter.fillRect(QRectF(x - 1.5, 0, 3, 20), QColor(c["ink"]))
        painter.end()


def connect_hover_tip(widget: QWidget, html: Callable[[], str]) -> None:
    """Show a design tooltip on hover and keyboard focus (QToolTip is styled by QSS)."""
    widget.setToolTip(html())
