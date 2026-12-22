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

from PySide6.QtCore import QElapsedTimer, QPoint, QPointF, QRectF, Qt, QTimer, Signal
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
from pyggy.ui.depth import area_brush
from pyggy.ui.design import tokens
from pyggy.ui.motion import motion

BAR_RADIUS = tokens.radius("bar")  # 3 px rounded tops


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
    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:g}M"
    if abs(value) >= 1000:
        return f"${value / 1000:g}k"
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


def smooth_path(points: Sequence[QPointF], path: QPainterPath | None = None) -> QPainterPath:
    """Curved line through every point (monotone cubic, so it never overshoots a real value:
    the points stay exact, as the design asks)."""
    path = path if path is not None else QPainterPath()
    n = len(points)
    if n == 0:
        return path
    if path.elementCount() == 0:
        path.moveTo(points[0])
    else:
        path.lineTo(points[0])
    if n < 3:
        for p in points[1:]:
            path.lineTo(p)
        return path
    xs = [p.x() for p in points]
    ys = [p.y() for p in points]
    d = [(ys[i + 1] - ys[i]) / ((xs[i + 1] - xs[i]) or 1e-9) for i in range(n - 1)]
    m = (
        [d[0]]
        + [0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, n - 1)]
        + [d[-1]]
    )
    for i in range(n - 1):  # Fritsch-Carlson limits keep the curve monotone
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        h = a * a + b * b
        if h > 9:
            k = 3 / h**0.5
            m[i], m[i + 1] = k * a * d[i], k * b * d[i]
    for i in range(n - 1):
        dx = (xs[i + 1] - xs[i]) / 3
        path.cubicTo(
            QPointF(xs[i] + dx, ys[i] + m[i] * dx),
            QPointF(xs[i + 1] - dx, ys[i + 1] - m[i + 1] * dx),
            points[i + 1],
        )
    return path


class Reveal:
    """Lines draw in once per launch (1.2 s); ``progress`` clips the plot from the left."""

    def __init__(self, widget: QWidget, key: str) -> None:
        self.widget, self.key, self.progress, self.started = widget, key, 1.0, False
        motion().replay.connect(self._replay)

    def _replay(self) -> None:
        self.started = False
        self.maybe_start()

    def maybe_start(self) -> None:
        if self.started or not self.widget.isVisible():
            return
        self.started = True
        if not motion().first_time(self.key):
            return
        self.progress = 0.0

        def step(v: float) -> None:
            self.progress = v
            self.widget.update()

        motion().animate(0.0, 1.0, "line_draw", step, parent=self.widget)

    def clip(self, painter: QPainter, rect: QRectF) -> None:
        if self.progress < 1.0:
            painter.setClipRect(
                QRectF(
                    rect.left(), rect.top() - 50, rect.width() * self.progress, rect.height() + 100
                )
            )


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
    """The net-worth line on the lead tile: a curved ``heroline`` over an area that fades to
    clear, drawn in once per launch, with a softly pulsing dot on today's value."""

    def __init__(self) -> None:
        super().__init__()
        self.values: list[float] = []
        self.hidden = False
        self.setFixedHeight(34)
        self.reveal = Reveal(self, f"spark:{id(self)}")
        self._pulse = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self._clock = QElapsedTimer()
        theme.manager().changed.connect(self.update)
        motion().changed.connect(lambda _r: self._sync_timer())

    def set_values(self, values: Sequence[Decimal], hidden: bool) -> None:
        self.values = [float(v) for v in values]
        self.hidden = hidden
        self.reveal.maybe_start()
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        """Idle motion only while on screen, and never with Reduce motion."""
        run = self.isVisible() and not motion().reduced and len(self.values) > 1
        if run and not self._timer.isActive():
            self._clock.start()
            self._timer.start()
        elif not run:
            self._timer.stop()
            self._pulse = 0.0

    def _tick(self) -> None:
        self._pulse = (self._clock.elapsed() % 2400) / 2400
        self.update()

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)  # type: ignore[arg-type]
        self.reveal.maybe_start()
        self._sync_timer()

    def hideEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)  # type: ignore[arg-type]
        self._sync_timer()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if self.hidden or len(self.values) < 2:
            return
        c = theme.manager().colors
        lo, hi = min(self.values), max(self.values)
        span = hi - lo or 1.0
        w, h = self.width() - 6, self.height() - 6
        points = [
            QPointF(i / (len(self.values) - 1) * w, 3 + h - (v - lo) / span * h)
            for i, v in enumerate(self.values)
        ]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.reveal.clip(painter, QRectF(0, 0, self.width(), self.height()))
        line = smooth_path(points)
        area = QPainterPath(line)
        area.lineTo(QPointF(points[-1].x(), self.height()))
        area.lineTo(QPointF(0, self.height()))
        area.closeSubpath()
        painter.fillPath(area, QBrush(area_brush(0, self.height(), QColor(c["heroline"]))))
        painter.setPen(QPen(QColor(c["heroline"]), 2))
        painter.drawPath(line)
        if self.reveal.progress >= 1.0:  # the dot on today's net worth
            last = points[-1]
            if self._pulse:
                halo = QColor(c["heroline"])
                halo.setAlphaF(0.45 * (1 - self._pulse))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(halo)
                r = 3 + 6 * self._pulse
                painter.drawEllipse(last, r, r)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c["heroline"]))
            painter.drawEllipse(last, 3, 3)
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
        if self.marker >= 0:  # a negative marker means "no marker"
            x = self.width() * min(1.0, self.marker)
            painter.fillRect(QRectF(x - 1.5, 0, 3, 20), QColor(c["ink"]))
        painter.end()


def connect_hover_tip(widget: QWidget, html: Callable[[], str]) -> None:
    """Show a design tooltip on hover and keyboard focus (QToolTip is styled by QSS)."""
    widget.setToolTip(html())


@dataclass(frozen=True)
class Series:
    values: Sequence[float | None]  # one per x index; None = no point
    color: str  # theme role
    style: str = "solid"  # solid (real), dashed (plan / last year), dotted (estimate)
    width: float = 2.0
    label: str = ""


@dataclass(frozen=True)
class Band:
    low: Sequence[float | None]
    high: Sequence[float | None]
    color: str  # theme role, drawn pale


class TimeChart(QWidget):
    """Lines and ranges over time (Retirement, Home). Hover shows rows for that point."""

    def __init__(self, height: int = 220) -> None:
        super().__init__()
        self.n = 0
        self.series: list[Series] = []
        self.bands: list[Band] = []
        self.now_index: int | None = None
        self.target: tuple[float, str] | None = None
        self.x_labels: dict[int, str] = {}
        self.tips: list[tuple[str, list[tuple[str, str]]]] = []
        self.hidden = False
        self.hover = -1
        self.y_format: Callable[[float], str] = axis_label
        self.margins = (64, 14, 18, 22)  # left, top, right, bottom
        self.reveal = Reveal(self, f"time:{id(self)}")
        self._from: list[list[float | None]] | None = None
        self._t = 1.0
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        theme.manager().changed.connect(self.update)

    def set_data(
        self,
        n: int,
        series: Sequence[Series],
        bands: Sequence[Band] = (),
        *,
        now_index: int | None = None,
        target: tuple[float, str] | None = None,
        x_labels: dict[int, str] | None = None,
        tips: Sequence[tuple[str, list[tuple[str, str]]]] = (),
        hidden: bool = False,
    ) -> None:
        old = [list(sr.values) for sr in self.series]
        same_shape = (
            self.isVisible()
            and self.n == n
            and len(old) == len(series)
            and all(len(a) == len(b.values) for a, b in zip(old, series, strict=False))
        )
        self.n, self.series, self.bands = n, list(series), list(bands)
        self.now_index, self.target = now_index, target
        self.x_labels, self.tips, self.hidden = dict(x_labels or {}), list(tips), hidden
        if same_shape and self.reveal.progress >= 1.0 and old != [list(sr.values) for sr in series]:
            self._reshape(old)  # charts changing shape: 0.55 s
        self.reveal.maybe_start()
        self.update()

    def _reshape(self, old: list[list[float | None]]) -> None:
        self._from, self._t = old, 0.0

        def step(v: float) -> None:
            self._t = v
            self.update()

        motion().animate(
            0.0, 1.0, "chart_change", step, parent=self, done=lambda: setattr(self, "_from", None)
        )

    def _values(self, k: int) -> list[float | None]:
        new = list(self.series[k].values)
        if self._from is None or self._t >= 1.0 or k >= len(self._from):
            return new
        out: list[float | None] = []
        for a, b in zip(self._from[k], new, strict=False):
            out.append(b if a is None or b is None else a + (b - a) * self._t)
        return out

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)  # type: ignore[arg-type]
        self.reveal.maybe_start()

    def _range(self) -> tuple[float, float]:
        values = [v for s in self.series for v in s.values if v is not None]
        values += [v for b in self.bands for v in b.high if v is not None]
        if self.target:
            values.append(self.target[0])
        top = max(values, default=1.0)
        bottom = min(0.0, min(values, default=0.0))
        step = nice_step(top - bottom)
        return bottom, step * max(1, -(-top // step))

    def _plot(self) -> QRectF:
        left, top, right, bottom = self.margins
        return QRectF(left, top, self.width() - left - right, self.height() - top - bottom)

    def _x(self, i: int) -> float:
        plot = self._plot()
        return plot.left() + (i + 0.5) / max(1, self.n) * plot.width()

    def _y(self, v: float, lo: float, hi: float) -> float:
        plot = self._plot()
        return plot.bottom() - (v - lo) / ((hi - lo) or 1) * plot.height()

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
                    self.y_format(v),
                )
            v += step
        painter.setPen(QColor(c["muted"]))
        for i, text in self.x_labels.items():
            painter.drawText(
                QRectF(self._x(i) - 40, plot.bottom() + 4, 80, 16),
                Qt.AlignmentFlag.AlignCenter,
                text,
            )
        if self.now_index is not None:
            x = self._x(self.now_index)
            painter.setPen(QPen(QColor(c["mark"]), 1, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        if not self.hidden:
            painter.save()
            self.reveal.clip(painter, plot)
            for band in self.bands:
                top_pts = [
                    QPointF(self._x(i), self._y(h, lo, hi))
                    for i, h in enumerate(band.high)
                    if h is not None
                ]
                low_pts = [
                    QPointF(self._x(i), self._y(lv, lo, hi))
                    for i, lv in enumerate(band.low)
                    if lv is not None
                ]
                if len(top_pts) < 2:
                    continue
                path = smooth_path(top_pts)
                smooth_path(list(reversed(low_pts)), path)
                path.closeSubpath()
                painter.fillPath(path, QColor(c[band.color]))
            for k, s in enumerate(self.series):
                pen = QPen(QColor(c[s.color]), s.width)
                pen.setStyle(
                    {"dashed": Qt.PenStyle.DashLine, "dotted": Qt.PenStyle.DotLine}.get(
                        s.style, Qt.PenStyle.SolidLine
                    )
                )
                painter.setPen(pen)
                runs: list[list[QPointF]] = [[]]
                for i, val in enumerate(self._values(k)):
                    if val is None:
                        if runs[-1]:
                            runs.append([])
                        continue
                    runs[-1].append(QPointF(self._x(i), self._y(val, lo, hi)))
                for run in runs:
                    if len(run) > 1:
                        painter.drawPath(smooth_path(run))
            painter.restore()
            if self.target is not None:
                y = self._y(self.target[0], lo, hi)
                painter.setPen(QPen(QColor(c["ink"]), 1, Qt.PenStyle.DashLine))
                painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
                painter.setPen(QColor(c["ink"]))
                painter.drawText(
                    QRectF(plot.left() + 4, y - 18, 300, 16),
                    Qt.AlignmentFlag.AlignLeft,
                    self.target[1],
                )
        if 0 <= self.hover < self.n and not self.hidden:
            x = self._x(self.hover)
            painter.setPen(QPen(QColor(c["ink"]), 1))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        painter.end()

    def _index(self, x: float) -> int:
        plot = self._plot()
        if not self.n or not plot.left() <= x <= plot.right():
            return -1
        return min(self.n - 1, int((x - plot.left()) / plot.width() * self.n))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        index = self._index(event.position().x())
        if index != self.hover:
            self.hover = index
            self.update()
            if index < 0 or self.hidden or index >= len(self.tips):
                QToolTip.hideText()
                return
            title, rows = self.tips[index]
            x = self._x(index) + (8 if index < self.n * 0.66 else -180)
            QToolTip.showText(
                self.mapToGlobal(QPoint(int(x), int(self._plot().top()))),
                tooltip_html(title, rows),
                self,
            )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self.hover = -1
        QToolTip.hideText()
        self.update()


class BarStrip(QWidget):
    """Monthly money in under a time chart: solid = actual, outlined = planned."""

    def __init__(self, height: int = 70) -> None:
        super().__init__()
        self.values: list[tuple[float, bool]] = []
        self.hidden = False
        self.margins = (64, 4, 18, 4)
        self.setFixedHeight(height)
        theme.manager().changed.connect(self.update)

    def set_values(self, values: Sequence[tuple[float, bool]], hidden: bool) -> None:
        self.values, self.hidden = list(values), hidden
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self.values or self.hidden:
            return
        c = theme.manager().colors
        left, top, right, bottom = self.margins
        width = self.width() - left - right
        height = self.height() - top - bottom
        peak = max((v for v, _f in self.values), default=1.0) or 1.0
        col = width / len(self.values)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, (v, planned) in enumerate(self.values):
            h = v / peak * height
            rect = QRectF(left + i * col + col * 0.18, top + height - h, col * 0.64, h)
            if planned:
                painter.setPen(QPen(QColor(c["inv"]), 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(c["inv"]))
            painter.drawPath(rounded_top_bar(rect, tokens.radius("bar")))
        painter.end()
