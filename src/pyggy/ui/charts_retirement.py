"""Retirement charts, drawn with QPainter in the shared chart style (see ``charts.py``).

- ``PlanActualChart``: invested so far, today's dot, the projection with its 5% to 9% band, the
  plan when there is one and a round milestone; under it, what went in each month, stacked.
- ``Legend``: a wrapping row of line and box keys.
- ``ShareBreakdown``: one horizontal stacked bar with a row per part (tax treatment, holdings).
- ``PeerBar``: a log-scale bar with percentile ticks and a marker for you.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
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
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QToolTip, QVBoxLayout, QWidget

from pyggy.ui import theme
from pyggy.ui.charts import (
    Reveal,
    axis_label,
    nice_step,
    smooth_path,
    tooltip_html,
)
from pyggy.ui.widgets import label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.retirement_outlook import PlanVsActual, log_position

# Colours of the stacked "money in" bars and their legend keys.
BANK, K401, MATCH = "inv", "k401", "a2"
PROJECTION, PLAN = "inv", "takeline"


def compact(value: Decimal | float) -> str:
    """$86k, $1.25M: short amounts for labels on charts."""
    v = float(value)
    if abs(v) >= 1_000_000:
        return f"${v / 1_000_000:.2f}M".replace(".00M", "M")
    if abs(v) >= 1000:
        return f"${round(v / 1000):,}k"
    return f"${round(v):,}"


def _font(bold: bool = False) -> QFont:
    mgr = theme.manager()
    font = theme.make_font("label", mgr.small, mgr.family)
    font.setBold(bold)
    return font


def _pen(color: QColor, width: float, style: str = "solid") -> QPen:
    pen = QPen(color, width)
    pen.setStyle(
        {"dashed": Qt.PenStyle.DashLine, "dotted": Qt.PenStyle.DotLine}.get(
            style, Qt.PenStyle.SolidLine
        )
    )
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen


class PlanActualChart(QWidget):
    """Plan vs actual, with "Invested each month" under it on the same months."""

    LINE_H = 250
    BARS_H = 70

    def __init__(self) -> None:
        super().__init__()
        self.data: PlanVsActual | None = None
        self.hidden = False
        self.hover = -1
        self.margins = (64, 14, 18, 22)
        self.reveal = Reveal(self, f"planactual:{id(self)}")
        self.setFixedHeight(self.LINE_H + self.BARS_H + 14 + 26 + 78)
        self.setMouseTracking(True)
        self.setMinimumWidth(320)
        theme.manager().changed.connect(self.update)

    def set_data(self, data: PlanVsActual, hidden: bool) -> None:
        self.data, self.hidden = data, hidden
        self.reveal.maybe_start()
        self.update()

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)  # type: ignore[arg-type]
        self.reveal.maybe_start()

    # geometry ---------------------------------------------------------------------------
    def line_rect(self) -> QRectF:
        left, top, right, _b = self.margins
        return QRectF(left, top, self.width() - left - right, self.LINE_H)

    def bars_rect(self) -> QRectF:
        line = self.line_rect()
        top = line.bottom() + 78  # heading and the yearly totals sit in between
        return QRectF(line.left(), top, line.width(), self.BARS_H)

    def _x(self, i: int) -> float:
        rect = self.line_rect()
        n = len(self.data.months) if self.data else 1
        return rect.left() + (i + 0.5) / max(1, n) * rect.width()

    def _line_range(self) -> float:
        d = self.data
        if d is None:
            return 1.0
        values = [float(v) for s in (d.actual, d.high, d.plan) for v in s if v is not None]
        values.append(float(d.milestone))
        top = max(values, default=1.0)
        step = nice_step(top)
        return step * max(1, -(-top // step))

    def _bars_range(self) -> float:
        d = self.data
        peak = max((float(m.total) for m in (d.money_in if d else ()) if m), default=0.0)
        if peak <= 0:
            return 1.0
        step = nice_step(peak, 2)
        return step * max(1, -(-peak // step))

    # painting ---------------------------------------------------------------------------
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        d = self.data
        if d is None:
            return
        c = theme.manager().colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_font())
        line, bars = self.line_rect(), self.bars_rect()
        hi = self._line_range()

        def y(v: float) -> float:
            return line.bottom() - v / hi * line.height()

        self._grid(painter, line, hi, 4)
        self._years_grid(painter, line, bars)
        if not self.hidden:
            painter.save()
            self.reveal.clip(painter, line)
            self._band(painter, d, y)
            self._series(painter, d.plan, y, QColor(c[PLAN]), 1.6, "dashed")
            self._series(painter, d.mid, y, QColor(c[PROJECTION]), 2.4, "dotted")
            self._series(painter, d.actual, y, QColor(c["inv"]), 2.6, "solid")
            painter.restore()
            # the milestone
            my = y(float(d.milestone))
            painter.setPen(_pen(QColor(c["muted"]), 1, "dashed"))
            painter.drawLine(QPointF(line.left(), my), QPointF(line.right(), my))
            painter.setPen(QColor(c["muted"]))
            painter.drawText(
                QRectF(line.left() + 6, my - 18, 120, 16),
                Qt.AlignmentFlag.AlignLeft,
                compact(d.milestone),
            )
            # today's dot
            today = d.actual[d.today_index]
            if today is not None:
                center = QPointF(self._x(d.today_index), y(float(today)))
                painter.setPen(QPen(QColor(c["card"]), 2))
                painter.setBrush(QColor(c["mark"]))
                painter.drawEllipse(center, 5.5, 5.5)
        self._money_in(painter, d, bars)
        self._x_labels(painter, d, bars)
        if 0 <= self.hover < len(d.months) and not self.hidden:
            x = self._x(self.hover)
            painter.setPen(QPen(QColor(c["ink"]), 1))
            painter.drawLine(QPointF(x, line.top()), QPointF(x, bars.bottom()))
        painter.end()

    def _grid(self, painter: QPainter, rect: QRectF, hi: float, steps: int) -> None:
        c = theme.manager().colors
        step = nice_step(hi, steps)
        v = 0.0
        while v <= hi + 0.001:
            yy = rect.bottom() - v / hi * rect.height()
            painter.setPen(QPen(QColor(c["rule"]), 1))
            painter.drawLine(QPointF(rect.left(), yy), QPointF(rect.right(), yy))
            if not self.hidden:
                painter.setPen(QColor(c["muted"]))
                painter.drawText(
                    QRectF(0, yy - 10, rect.left() - 8, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    axis_label(v),
                )
            v += step

    def _years_grid(self, painter: QPainter, line: QRectF, bars: QRectF) -> None:
        d = self.data
        if d is None:
            return
        c = theme.manager().colors
        pen = _pen(QColor(c["rule"]), 1, "dotted")
        painter.setPen(pen)
        for i, m in enumerate(d.months):
            if m.month == 1 and i:
                x = self._x(i) - (self._x(1) - self._x(0)) / 2
                painter.drawLine(QPointF(x, line.top()), QPointF(x, line.bottom()))
                painter.drawLine(QPointF(x, bars.top()), QPointF(x, bars.bottom()))

    def _band(self, painter: QPainter, d: PlanVsActual, y: Callable[[float], float]) -> None:
        c = theme.manager().colors
        top = [QPointF(self._x(i), y(float(v))) for i, v in enumerate(d.high) if v is not None]
        low = [QPointF(self._x(i), y(float(v))) for i, v in enumerate(d.low) if v is not None]
        if len(top) < 2:
            return
        path = smooth_path(top)
        smooth_path(list(reversed(low)), path)
        path.closeSubpath()
        color = QColor(c[K401])
        color.setAlphaF(0.75)
        painter.fillPath(path, color)

    def _series(
        self,
        painter: QPainter,
        values: Sequence[Decimal | None],
        y: Callable[[float], float],
        color: QColor,
        width: float,
        style: str,
    ) -> None:
        runs: list[list[QPointF]] = [[]]
        for i, v in enumerate(values):
            if v is None:
                if runs[-1]:
                    runs.append([])
                continue
            runs[-1].append(QPointF(self._x(i), y(float(v))))
        painter.setPen(_pen(color, width, style))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for run in runs:
            if len(run) > 1:
                painter.drawPath(smooth_path(run))

    def _money_in(self, painter: QPainter, d: PlanVsActual, bars: QRectF) -> None:
        c = theme.manager().colors
        painter.setPen(QColor(c["ink"]))
        painter.setFont(_font(bold=True))
        head_y = self.line_rect().bottom() + 12
        painter.drawText(
            QRectF(bars.left(), head_y, 240, 18), Qt.AlignmentFlag.AlignLeft, "Invested each month"
        )
        hi = self._bars_range()
        painter.setFont(_font())
        self._grid(painter, bars, hi, 2)
        if self.hidden:
            return
        n = len(d.months)
        col = bars.width() / max(1, n)
        width = max(2.0, min(14.0, col * 0.64))
        for i, m in enumerate(d.money_in):
            if m is None:
                continue
            x = self._x(i) - width / 2
            base = bars.bottom()
            for value, role in ((m.bank, BANK), (m.k401, K401), (m.match, MATCH)):
                if value <= 0:
                    continue
                h = float(value) / hi * bars.height() * self.reveal.progress
                rect = QRectF(x, base - h, width, h)
                painter.setPen(QPen(QColor(c["inv"]), 1) if role == K401 else Qt.PenStyle.NoPen)
                painter.setBrush(QColor(c[role]))
                painter.drawRect(rect)
                base -= h
        # yearly totals over their months
        small, bold = _font(), _font(bold=True)
        for yr in d.years:
            cx = (self._x(yr.first) + self._x(yr.last)) / 2
            painter.setFont(small)
            painter.setPen(QColor(c["muted"]))
            title = f"{yr.year} so far" if yr.so_far else str(yr.year)
            painter.drawText(
                QRectF(cx - 60, bars.top() - 36, 120, 16), Qt.AlignmentFlag.AlignCenter, title
            )
            painter.setFont(bold)
            painter.setPen(QColor(c["ink"]))
            painter.drawText(
                QRectF(cx - 60, bars.top() - 20, 120, 18),
                Qt.AlignmentFlag.AlignCenter,
                compact(yr.total),
            )
        # what the projection assumes, over the future months
        if d.today_index < n - 1 and d.yearly_in > 0:
            left = self._x(d.today_index + 1)
            painter.setFont(small)
            painter.setPen(QColor(c["muted"]))
            painter.drawText(
                QRectF(left, bars.top() - 28, bars.right() - left, 18),
                Qt.AlignmentFlag.AlignCenter,
                f"Projection assumes {compact(d.yearly_in)}/yr invested",
            )

    def _x_labels(self, painter: QPainter, d: PlanVsActual, bars: QRectF) -> None:
        c = theme.manager().colors
        painter.setFont(_font())
        painter.setPen(QColor(c["muted"]))
        jan = [i for i, m in enumerate(d.months) if m.month == 1]
        every = 1 if len(jan) <= 9 else 2
        half = (self._x(1) - self._x(0)) / 2
        for k, i in enumerate(jan):
            if k % every:
                continue
            x = self._x(i) - half
            painter.drawText(
                QRectF(x - 30, bars.bottom() + 6, 60, 16),
                Qt.AlignmentFlag.AlignCenter,
                str(d.months[i].year),
            )

    # hover ------------------------------------------------------------------------------
    def _index(self, x: float) -> int:
        d = self.data
        rect = self.line_rect()
        if d is None or not rect.left() <= x <= rect.right():
            return -1
        n = len(d.months)
        return min(n - 1, int((x - rect.left()) / rect.width() * n))

    def tip_rows(self, i: int) -> tuple[str, list[tuple[str, str]]]:
        d = self.data
        if d is None:
            return "", []
        m = d.months[i]
        rows: list[tuple[str, str]] = []

        def money(v: Decimal) -> str:
            return fmt.money(v, hidden=self.hidden)

        if (a := d.actual[i]) is not None:
            rows.append(("Invested" if i < d.today_index else "Invested today", money(a)))
        if i > d.today_index and (mid := d.mid[i]) is not None:
            rows.append((f"Projection at {d.rate:.0%}, est.", money(mid)))
            lo, hi = d.low[i], d.high[i]
            if lo is not None and hi is not None:
                rows.append(("At 5% to 9%", f"{money(lo)} to {money(hi)}"))
        if (p := d.plan[i]) is not None:
            rows.append(("Your original plan (net worth)", money(p)))
        if (mi := d.money_in[i]) is not None:
            rows.append(("Put in", money(mi.total)))
            if mi.bank:
                rows.append(("  From the bank", money(mi.bank)))
            if mi.k401:
                rows.append(("  401(k), est.", money(mi.k401)))
            if mi.match:
                rows.append(("  Employer match, est.", money(mi.match)))
        return f"{m.first_day:%b %Y}", rows

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        index = self._index(event.position().x())
        if index == self.hover:
            return
        self.hover = index
        self.update()
        if index < 0 or self.hidden or self.data is None:
            QToolTip.hideText()
            return
        title, rows = self.tip_rows(index)
        n = len(self.data.months)
        x = self._x(index) + (10 if index < n * 0.66 else -220)
        QToolTip.showText(
            self.mapToGlobal(QPoint(int(x), int(self.line_rect().top()))),
            tooltip_html(title, rows),
            self,
        )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self.hover = -1
        QToolTip.hideText()
        self.update()


@dataclass(frozen=True)
class Key:
    color: str  # theme role
    text: str
    kind: str = "line"  # line, dashed, dotted, box, outline (pale box with an inv edge)


class Legend(QWidget):
    """Keys in a row that wraps onto more lines when the card is narrow."""

    ROW = 20

    def __init__(self) -> None:
        super().__init__()
        self.keys: list[Key] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.ROW)
        theme.manager().changed.connect(self.update)

    def set_keys(self, keys: Sequence[Key]) -> None:
        self.keys = list(keys)
        self._fit()
        self.update()

    def _places(self, width: int) -> list[tuple[float, float, Key]]:
        fm = QFontMetrics(_font())
        x, row = 0.0, 0
        out: list[tuple[float, float, Key]] = []
        for key in self.keys:
            w = 26 + fm.horizontalAdvance(key.text) + 18
            if x and x + w > width:
                x, row = 0.0, row + 1
            out.append((x, row * self.ROW, key))
            x += w
        return out

    def _fit(self) -> None:
        places = self._places(max(1, self.width()))
        rows = 1 + int(max((p[1] for p in places), default=0) // self.ROW)
        if self.height() != rows * self.ROW:
            self.setFixedHeight(rows * self.ROW)

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self._fit()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(400, self.height())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        c = theme.manager().colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_font())
        for x, y, key in self._places(self.width()):
            mid = y + self.ROW / 2
            color = QColor(c[key.color])
            if key.kind in ("box", "outline"):
                painter.setPen(
                    QPen(QColor(c["inv"]), 1) if key.kind == "outline" else Qt.PenStyle.NoPen
                )
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(x + 4, mid - 5, 11, 11), 2, 2)
            else:
                painter.setPen(_pen(color, 2.4, {"line": "solid"}.get(key.kind, key.kind)))
                painter.drawLine(QPointF(x, mid), QPointF(x + 18, mid))
            painter.setPen(QColor(c["muted"]))
            painter.drawText(
                QRectF(x + 24, y, 1000, self.ROW),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                key.text,
            )
        painter.end()


class StackBar(QWidget):
    """One horizontal bar split into coloured parts."""

    def __init__(self, height: int = 14) -> None:
        super().__init__()
        self.parts: list[tuple[float, str]] = []
        self.hidden = False
        self.setFixedHeight(height)
        theme.manager().changed.connect(self.update)

    def set_parts(self, parts: Sequence[tuple[float, str]], hidden: bool) -> None:
        self.parts, self.hidden = [(v, r) for v, r in parts if v > 0], hidden
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        c = theme.manager().colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip)
        painter.fillRect(rect, QColor(c["soft"]))
        total = sum(v for v, _r in self.parts)
        if total > 0 and not self.hidden:
            x = rect.left()
            for i, (v, role) in enumerate(self.parts):
                w = v / total * rect.width()
                gap = 2 if i < len(self.parts) - 1 else 0
                painter.fillRect(
                    QRectF(x, rect.top(), max(0.0, w - gap), rect.height()), QColor(c[role])
                )
                x += w
        painter.end()


class Swatch(QWidget):
    def __init__(self, role: str) -> None:
        super().__init__()
        self.role = role
        self.setFixedSize(12, 12)
        theme.manager().changed.connect(self.update)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.manager().color(self.role))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 2, 2)
        painter.end()


class _Rule(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(1)
        theme.manager().changed.connect(self.update)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.fillRect(self.rect(), theme.manager().color("rule"))
        painter.end()


class ShareBreakdown(QWidget):
    """A stacked bar, then a row per part: swatch, name, amount and share."""

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.bar = StackBar()
        lay.addWidget(self.bar)
        self.rows = QGridLayout()
        self.rows.setHorizontalSpacing(8)
        self.rows.setVerticalSpacing(6)
        self.rows.setColumnStretch(1, 1)
        lay.addLayout(self.rows)

    def set_rows(self, rows: Sequence[tuple[str, str, Decimal]], hidden: bool) -> None:
        """rows: (colour role, name, amount)."""
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.setParent(None)
        total = sum((v for _r, _n, v in rows), Decimal(0))
        self.bar.set_parts([(float(v), role) for role, _n, v in rows], hidden)
        for i, (role, name, value) in enumerate(rows):
            r = i * 2
            if i:
                self.rows.addWidget(_Rule(), r - 1, 0, 1, 4)
            self.rows.addWidget(Swatch(role), r, 0, Qt.AlignmentFlag.AlignVCenter)
            self.rows.addWidget(label(name), r, 1)
            amount = label(fmt.money(value, hidden=hidden))
            amount.setStyleSheet("font-weight: 600;")
            self.rows.addWidget(amount, r, 2, Qt.AlignmentFlag.AlignRight)
            share = label("" if hidden or total <= 0 else f"{value / total:.0%}", muted=True)
            share.setMinimumWidth(34)
            share.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.rows.addWidget(share, r, 3)


class PeerBar(QWidget):
    """A log-scale track filled up to you, with ticks for the 25th percentile, median and so on,
    and a dot for you. Very different amounts fit on one line."""

    def __init__(self) -> None:
        super().__init__()
        self.ticks: list[tuple[str, float]] = []  # label, 0..1
        self.value = 0.0
        self.hidden = False
        self.setFixedHeight(38)
        self.setMinimumWidth(200)
        theme.manager().changed.connect(self.update)

    def set_data(
        self,
        ticks: Sequence[tuple[str, Decimal]],
        value: Decimal,
        scale: tuple[Decimal, Decimal],
        hidden: bool,
    ) -> None:
        lo, hi = scale
        self.ticks = [(name, log_position(v, lo, hi)) for name, v in ticks]
        self.value = log_position(value, lo, hi)
        self.hidden = hidden
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        c = theme.manager().colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pad = 8.0
        width = self.width() - 2 * pad
        track = QRectF(pad, 8, width, 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c["soft"]))
        painter.drawRoundedRect(track, 4, 4)
        if not self.hidden:
            fill = QColor(c["inv"])
            fill.setAlphaF(0.45)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(pad, 8, width * self.value, 8), 4, 4)
        painter.setFont(_font())
        fm = QFontMetrics(_font())
        last_right = -1e9
        for name, pos in self.ticks:
            x = pad + pos * width
            painter.fillRect(QRectF(x - 1, 4, 2, 16), QColor(c["muted"]))
            w = fm.horizontalAdvance(name)
            left = min(max(0.0, x - w / 2), self.width() - w)
            if left > last_right + 6:
                painter.setPen(QColor(c["muted"]))
                painter.drawText(QRectF(left, 21, w + 2, 16), Qt.AlignmentFlag.AlignLeft, name)
                last_right = left + w
            painter.setPen(Qt.PenStyle.NoPen)
        if not self.hidden:
            center = QPointF(pad + self.value * width, 12)
            painter.setPen(QPen(QColor(c["card"]), 2))
            painter.setBrush(QColor(c["inv"]))
            painter.drawEllipse(center, 7, 7)
        painter.end()


class OutlineBox(QWidget):
    """A small box with a thin rounded outline: a figure inside a card (scenario, peer facts)."""

    def __init__(self, title: str = "") -> None:
        super().__init__()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(12, 8, 12, 9)
        self.body.setSpacing(2)
        self.title = label(title, muted=True)
        self.figure = label("", "cardFigure")
        self.detail = label("", muted=True, wrap=True)
        for w in (self.title, self.figure, self.detail):
            self.body.addWidget(w)
        theme.manager().changed.connect(self.update)

    def set(self, title: str, figure: str, detail: str) -> None:
        self.title.setText(title)
        self.figure.setText(figure)
        self.detail.setText(detail)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(theme.manager().color("rule"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        painter.end()


class ProgressBar(QWidget):
    """A thin rounded bar: how far along something is (a limit, "enough")."""

    def __init__(self, height: int = 8) -> None:
        super().__init__()
        self.share = 0.0
        self.hidden = False
        self.role = "inv"
        self.setFixedHeight(height)
        theme.manager().changed.connect(self.update)

    def set_share(self, share: float, hidden: bool = False, role: str = "inv") -> None:
        self.share, self.hidden, self.role = max(0.0, min(1.0, share)), hidden, role
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        c = theme.manager().colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.rect())
        r = rect.height() / 2
        track = QColor(c["ink"])
        track.setAlphaF(0.1)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, r, r)
        if not self.hidden and self.share > 0:
            painter.setBrush(QColor(c[self.role]))
            painter.drawRoundedRect(
                QRectF(
                    rect.left(),
                    rect.top(),
                    max(rect.height(), rect.width() * self.share),
                    rect.height(),
                ),
                r,
                r,
            )
        painter.end()
