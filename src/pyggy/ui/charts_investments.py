"""Widgets for the Investments tab: a stacked area chart (money in vs. growth), figure boxes,
label-and-figure row lists, a slider with its value, and a row that stacks when narrow.

Follows the shared chart rules in ``charts.py``: horizontal grid lines only, axis text muted,
a one-pixel ink line and a tooltip with exact figures on hover. Money becomes floats only
for drawing.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSlider,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui import theme
from pyggy.ui.charts import Reveal, axis_label, nice_step, tooltip_html
from pyggy.ui.widgets import MoneyLabel, label


@dataclass(frozen=True)
class Layer:
    values: Sequence[float]
    color: str  # theme role
    label: str


class StackedArea(QWidget):
    """Layers stacked from the bottom, straight segments between yearly points, edge to
    edge. A legend sits under the year labels."""

    def __init__(self, height: int = 260) -> None:
        super().__init__()
        self.layers: list[Layer] = []
        self.x_labels: list[str] = []
        self.label_every = 5
        self.tips: list[tuple[str, list[tuple[str, str]]]] = []
        self.hidden = False
        self.hover = -1
        self.reveal = Reveal(self, f"stacked:{id(self)}")
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Projection chart")
        theme.manager().changed.connect(self.update)

    def set_data(
        self,
        layers: Sequence[Layer],
        x_labels: Sequence[str],
        tips: Sequence[tuple[str, list[tuple[str, str]]]],
        *,
        hidden: bool = False,
    ) -> None:
        self.layers, self.x_labels, self.tips = list(layers), list(x_labels), list(tips)
        self.hidden = hidden
        n = len(self.x_labels)
        self.label_every = max(1, round((n - 1) / 4)) if n > 1 else 1
        self.reveal.maybe_start()
        self.update()

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)  # type: ignore[arg-type]
        self.reveal.maybe_start()

    def _n(self) -> int:
        return len(self.x_labels)

    def _plot(self) -> QRectF:
        return QRectF(64, 10, self.width() - 64 - 14, self.height() - 10 - 50)

    def _x(self, i: int) -> float:
        plot = self._plot()
        return plot.left() + i / max(1, self._n() - 1) * plot.width()

    def _tops(self) -> list[list[float]]:
        """Running totals, bottom layer first."""
        tops: list[list[float]] = []
        running = [0.0] * self._n()
        for layer in self.layers:
            running = [a + max(0.0, b) for a, b in zip(running, layer.values, strict=False)]
            tops.append(running)
        return tops

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        mgr = theme.manager()
        c = mgr.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(theme.make_font("label", mgr.small, mgr.family))
        plot = self._plot()
        n = self._n()
        tops = self._tops()
        top = max(tops[-1], default=1.0) if tops else 1.0
        step = nice_step(top or 1.0)
        hi = step * max(1, -(-top // step))

        def y(v: float) -> float:
            return plot.bottom() - v / (hi or 1) * plot.height()

        v = 0.0
        while v <= hi + 0.001:
            painter.setPen(QPen(QColor(c["rule"]), 1))
            painter.drawLine(QPointF(plot.left(), y(v)), QPointF(plot.right(), y(v)))
            if not self.hidden:
                painter.setPen(QColor(c["muted"]))
                painter.drawText(
                    QRectF(0, y(v) - 10, plot.left() - 8, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    axis_label(v),
                )
            v += step
        painter.setPen(QColor(c["muted"]))
        for i, text in enumerate(self.x_labels):
            if i % self.label_every and i != n - 1:
                continue
            if i != n - 1 and n - 1 - i < self.label_every / 2:
                continue  # too close to the last label
            x = self._x(i)
            if i == 0:
                rect, align = QRectF(x, plot.bottom() + 4, 60, 16), Qt.AlignmentFlag.AlignLeft
            elif i == n - 1:
                rect, align = QRectF(x - 60, plot.bottom() + 4, 60, 16), Qt.AlignmentFlag.AlignRight
            else:
                rect, align = (
                    QRectF(x - 30, plot.bottom() + 4, 60, 16),
                    Qt.AlignmentFlag.AlignCenter,
                )
            painter.drawText(rect, align, text)
        # legend
        lx = plot.left()
        ly = plot.bottom() + 28
        fm = painter.fontMetrics()
        for layer in self.layers:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c[layer.color]))
            painter.drawRoundedRect(QRectF(lx, ly + 3, 10, 10), 2, 2)
            painter.setPen(QColor(c["muted"]))
            painter.drawText(QPointF(lx + 15, ly + 12), layer.label)
            lx += 15 + fm.horizontalAdvance(layer.label) + 18
        if not self.hidden and n > 1:
            painter.save()
            self.reveal.clip(painter, plot)
            below = [plot.bottom()] * n
            for layer, tvals in zip(self.layers, tops, strict=False):
                above = [y(t) for t in tvals]
                path = QPainterPath(QPointF(self._x(0), above[0]))
                for i in range(1, n):
                    path.lineTo(self._x(i), above[i])
                for i in range(n - 1, -1, -1):
                    path.lineTo(self._x(i), below[i])
                path.closeSubpath()
                painter.fillPath(path, QColor(c[layer.color]))
                below = above
            painter.restore()
        if 0 <= self.hover < n and not self.hidden:
            x = self._x(self.hover)
            painter.setPen(QPen(QColor(c["ink"]), 1))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        painter.end()

    def _index(self, x: float) -> int:
        plot = self._plot()
        n = self._n()
        if n < 2 or not plot.left() - 6 <= x <= plot.right() + 6:
            return -1
        return max(0, min(n - 1, round((x - plot.left()) / plot.width() * (n - 1))))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        index = self._index(event.position().x())
        if index == self.hover:
            return
        self.hover = index
        self.update()
        if index < 0 or self.hidden or index >= len(self.tips):
            QToolTip.hideText()
            return
        title, rows = self.tips[index]
        x = self._x(index) + (10 if index < self._n() * 0.6 else -200)
        QToolTip.showText(
            self.mapToGlobal(QPoint(int(x), int(self._plot().top()))),
            tooltip_html(title, rows),
            self,
        )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self.hover = -1
        QToolTip.hideText()
        self.update()


class FigureBox(QFrame):
    """A small outlined box: a title, a figure, and a line under it."""

    def __init__(self, title: str) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 9)
        lay.setSpacing(1)
        self.title = label(title, "label")
        self.figure = MoneyLabel(style="card_figure")
        self.detail = label("", "label", wrap=True)
        lay.addWidget(self.title)
        lay.addWidget(self.figure)
        lay.addWidget(self.detail)
        lay.addStretch()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        theme.manager().changed.connect(self.update)

    def set(self, figure: str, detail: str, *, hidden: bool = False, title: str = "") -> None:
        if title:
            self.title.setText(title)
        self.figure.set_text(figure, hidden=hidden)
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(theme.manager().color("rule"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        painter.end()


def figure_boxes(titles: Sequence[str]) -> tuple[QHBoxLayout, list[FigureBox]]:
    row = QHBoxLayout()
    row.setSpacing(8)
    boxes = [FigureBox(t) for t in titles]
    for box in boxes:
        row.addWidget(box, 1)
    return row, boxes


class RowList(QWidget):
    """Rows of a label (with an optional quiet line under it) and a figure on the right,
    with thin rules between them."""

    def __init__(self) -> None:
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(0)
        self.grid.setColumnStretch(0, 1)
        self._rows: list[tuple[QWidget, QLabel]] = []
        theme.manager().changed.connect(self.update)

    def set_rows(
        self,
        rows: Sequence[tuple[str, str, str]],
        *,
        colors: Sequence[str | None] = (),
        bold: bool = True,
    ) -> None:
        """``rows``: (title, quiet line, figure). ``colors``: a theme role per figure."""
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        self._rows = []
        for r, (title, sub, figure) in enumerate(rows):
            left = QWidget()
            box = QVBoxLayout(left)
            box.setContentsMargins(0, 7, 0, 7)
            box.setSpacing(0)
            box.addWidget(label(title))
            if sub:
                box.addWidget(label(sub, "label", wrap=True))
            value = label(figure)
            if bold:
                value.setStyleSheet("font-weight: 600;")
            role = colors[r] if r < len(colors) else None
            if role:
                value.setStyleSheet(
                    f"font-weight: 600; color: {theme.manager().colors[role]};"
                    if bold
                    else f"color: {theme.manager().colors[role]};"
                )
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            value.setContentsMargins(0, 7, 0, 0)
            self.grid.addWidget(left, r, 0)
            self.grid.addWidget(value, r, 1)
            self._rows.append((left, value))
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setPen(QPen(theme.manager().color("rule"), 1))
        for left, _value in self._rows[:-1]:
            y = left.geometry().bottom() + 0.5
            painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
        painter.end()


class SliderField(QWidget):
    """A title above, then the slider with its value on the right."""

    changed = Signal(int)

    def __init__(
        self, title: str, lo: int, hi: int, value: int, text: Callable[[int], str]
    ) -> None:
        super().__init__()
        self.text = text
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.title = label(title, "label")
        lay.addWidget(self.title)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setValue(value)
        self.slider.setAccessibleName(title)
        self.value = label(text(value))
        self.value.setStyleSheet("font-weight: 600;")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value.setMinimumWidth(64)
        row.addWidget(self.slider, 1)
        row.addWidget(self.value)
        lay.addLayout(row)
        self.slider.valueChanged.connect(self._moved)

    def _moved(self, v: int) -> None:
        self.value.setText(self.text(v))
        self.changed.emit(v)

    def get(self) -> int:
        return self.slider.value()

    def set_quietly(self, value: int, lo: int | None = None, hi: int | None = None) -> None:
        self.slider.blockSignals(True)
        if lo is not None and hi is not None:
            self.slider.setRange(lo, hi)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.value.setText(self.text(self.slider.value()))


class AdaptiveRow(QWidget):
    """Widgets side by side, stacked one above the other when narrower than ``min_width``."""

    def __init__(self, min_width: int, spacing: int = 8) -> None:
        super().__init__()
        self.min_width = min_width
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(spacing)

    def add(self, widget: QWidget, stretch: int = 1) -> None:
        self.box.addWidget(widget, stretch)

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        wanted = (
            QBoxLayout.Direction.TopToBottom
            if self.width() < self.min_width
            else QBoxLayout.Direction.LeftToRight
        )
        if self.box.direction() != wanted:
            self.box.setDirection(wanted)


def money_f(value: float) -> str:
    """Tooltip figure from a float used for drawing."""
    return f"${Decimal(str(round(value))):,.0f}"
