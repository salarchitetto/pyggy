"""Charts for Where it went's year views, drawn with QPainter.

- ``StackedBar``: one bar of categories with a wrapping legend; a click picks a category.
- ``MonthBars``: a category's twelve months, the current one dimmer.
- ``MerchantRows``: top places with counts, a small bar and the amount.
- ``PairedBars``: this year against last, per category, with the change on the right.

Categories wear a fixed order of eight hues (stepped for light and dark); a ninth and later
fold into a neutral grey. Text always wears the text colours, never a category hue. Money
is only turned into floats here, for drawing.
"""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui import theme
from pyggy.ui.charts import Reveal, rounded_top_bar, tooltip_html
from pyggy.ui.design import tokens
from pyggy.ui.widgets import Card

# Validated categorical order (adjacent pairs clear colour-blind separation in both modes).
SLOTS_LIGHT = (
    "#257DE0",
    "#F47230",
    "#00B894",
    "#F2A600",
    "#EE7FAC",
    "#008A17",
    "#6A4CE2",
    "#EC4647",
)
SLOTS_DARK = (
    "#338CED",
    "#E76624",
    "#00A888",
    "#D28E05",
    "#E24D8B",
    "#0AAC23",
    "#9887EF",
    "#EB6263",
)
INITIALS = "JFMAMJJASOND"


def slot_color(slot: int) -> QColor:
    """The colour for a category's place in the order; past eight, neutral grey."""
    mgr = theme.manager()
    if slot < 0 or slot >= len(SLOTS_LIGHT):
        return mgr.color("takeline")
    return QColor((SLOTS_DARK if mgr.dark else SLOTS_LIGHT)[slot])


def _font(style: str) -> QFont:
    mgr = theme.manager()
    return theme.make_font(style, mgr.small, mgr.family)


def _money(value: float, hidden: bool) -> str:
    if hidden:
        return "•••••"
    sign = "−" if value < 0 else ""
    return f"{sign}${abs(value):,.0f}"


def _pill(painter: QPainter, rect: QRectF, color: QColor) -> None:
    r = min(rect.height(), rect.width()) / 2
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(rect, r, r)


class Dot(QWidget):
    """A small rounded square in a category's colour, beside its name."""

    def __init__(self, slot: int, size: int = 11) -> None:
        super().__init__()
        self.slot = slot
        self.setFixedSize(size, size)
        theme.manager().changed.connect(self.update)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(slot_color(self.slot))
        painter.drawRoundedRect(QRectF(self.rect()), 3, 3)
        painter.end()


class SoftLabel(QLabel):
    """A line of text on the soft shaded strip (a card's computed insight)."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.setWordWrap(True)
        self.setContentsMargins(10, 6, 10, 6)
        theme.manager().changed.connect(self.update)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.manager().color("soft"))
        r = tokens.radius("label") + 4
        painter.drawRoundedRect(QRectF(self.rect()), r, r)
        painter.end()
        super().paintEvent(event)


class FactBox(QFrame):
    """A small outlined box: a title, a big figure and a line underneath."""

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 10)
        lay.setSpacing(2)
        self.title = QLabel()
        self.title.setProperty("muted", True)
        self.figure = QLabel()
        self.figure.setProperty("styleName", "cardFigure")
        self.detail = QLabel()
        self.detail.setProperty("styleName", "label")
        self.detail.setWordWrap(True)
        for w in (self.title, self.figure, self.detail):
            lay.addWidget(w)
        lay.addStretch()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        theme.manager().changed.connect(self.update)

    def set(self, title: str, figure: str, detail: str, figure_role: str = "") -> None:
        self.title.setText(title)
        self.figure.setText(figure)
        self.detail.setText(detail)
        self.figure.setStyleSheet(
            f"color: {theme.manager().colors[figure_role]};" if figure_role else ""
        )

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(theme.manager().color("rule"))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        r = tokens.radius("tile") - 4
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), r, r)
        painter.end()


@dataclass(frozen=True)
class Segment:
    name: str
    value: Decimal
    slot: int


class StackedBar(QWidget):
    """Where the money went: one bar, then a legend of name and share. Click either to pick
    a category."""

    picked = Signal(str)
    BAR = 30
    ROW = 22

    def __init__(self) -> None:
        super().__init__()
        self.segments: list[Segment] = []
        self.hidden = False
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.reveal = Reveal(self, f"stack:{id(self)}")
        theme.manager().changed.connect(self.update)

    def set_segments(self, segments: Sequence[Segment], hidden: bool) -> None:
        self.segments = [s for s in segments if s.value > 0]
        self.hidden = hidden
        self.reveal.maybe_start()
        self.updateGeometry()
        self.update()

    @property
    def total(self) -> float:
        return float(sum((s.value for s in self.segments), Decimal(0))) or 1.0

    def _bar_rects(self) -> list[QRectF]:
        width = float(self.width())
        gap = 2.0
        usable = width - gap * max(0, len(self.segments) - 1)
        x = 0.0
        out = []
        for s in self.segments:
            w = max(1.0, float(s.value) / self.total * usable)
            out.append(QRectF(x, 0, w, self.BAR))
            x += w + gap
        return out

    def _legend_rects(self, width: float) -> list[QRectF]:
        fm = QFontMetrics(_font("label"))
        x, y = 0.0, float(self.BAR + 12)
        out = []
        for s in self.segments:
            w = 16 + fm.horizontalAdvance(self._legend_text(s)) + 18
            if x > 0 and x + w > width:
                x, y = 0.0, y + self.ROW
            out.append(QRectF(x, y, w, self.ROW))
            x += w
        return out

    def _legend_text(self, s: Segment) -> str:
        share = float(s.value) / self.total
        return f"{s.name} {'under 1%' if share < 0.005 else f'{share:.0%}'}"

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        rects = self._legend_rects(float(width))
        return int(rects[-1].bottom()) + 2 if rects else self.BAR

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(600, self.heightForWidth(max(self.width(), 600)))

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        want = self.heightForWidth(self.width())
        if self.minimumHeight() != want:
            self.setMinimumHeight(want)

    def _hit(self, pos: QPointF) -> int:
        for i, r in enumerate(self._bar_rects()):
            if r.contains(pos):
                return i
        for i, r in enumerate(self._legend_rects(float(self.width()))):
            if r.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        i = self._hit(event.position())
        if i < 0:
            QToolTip.hideText()
            return
        s = self.segments[i]
        share = f"{float(s.value) / self.total:.1%} of spending"
        rows: list[tuple[str, Decimal | str]] = [("Spent", "•••••" if self.hidden else s.value)]
        rows.append(("Share", share))
        QToolTip.showText(
            event.globalPosition().toPoint(), tooltip_html(s.name, rows) + "Click to see it", self
        )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        QToolTip.hideText()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        i = self._hit(event.position())
        if i >= 0:
            self.picked.emit(self.segments[i].name)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self.segments:
            return
        mgr = theme.manager()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bars = self._bar_rects()
        whole = QPainterPath()
        whole.addRoundedRect(QRectF(0, 0, self.width(), self.BAR), 8, 8)
        painter.setClipPath(whole)
        painter.setClipRect(
            QRectF(0, 0, self.width() * self.reveal.progress, self.BAR),
            Qt.ClipOperation.IntersectClip,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        for s, r in zip(self.segments, bars, strict=True):
            painter.setBrush(slot_color(s.slot))
            painter.drawRect(r)
        painter.setClipping(False)
        painter.setFont(_font("label"))
        for s, r in zip(self.segments, self._legend_rects(float(self.width())), strict=True):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(slot_color(s.slot))
            painter.drawRoundedRect(QRectF(r.left(), r.center().y() - 5, 10, 10), 2.5, 2.5)
            painter.setPen(mgr.color("muted"))
            painter.drawText(
                r.adjusted(16, 0, 0, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._legend_text(s),
            )
        painter.end()


class MonthBars(QWidget):
    """A category's spending in each month of the year; the month in progress is dimmer and
    months still to come are left empty."""

    def __init__(self, slot: int, height: int = 84) -> None:
        super().__init__()
        self.slot = slot
        self.values: list[float] = []
        self.current = 11
        self.year = 0
        self.focus: int | None = None  # one month picked: it stands out, the rest fade
        self.hidden = False
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.reveal = Reveal(self, f"monthbars:{id(self)}")
        theme.manager().changed.connect(self.update)

    def set_values(
        self,
        values: Sequence[Decimal],
        current: int,
        year: int,
        hidden: bool,
        focus: int | None = None,
    ) -> None:
        self.values = [max(0.0, float(v)) for v in values]
        self.current, self.year, self.hidden, self.focus = current, year, hidden, focus
        self.reveal.maybe_start()
        self.update()

    def _col(self) -> float:
        return self.width() / max(1, len(self.values))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if not self.values:
            return
        i = int(event.position().x() // self._col())
        if not 0 <= i < len(self.values) or i > self.current:
            QToolTip.hideText()
            return
        value: Decimal | str = "•••••" if self.hidden else Decimal(str(round(self.values[i])))
        note = " (so far)" if i == self.current else ""
        QToolTip.showText(
            event.globalPosition().toPoint(),
            tooltip_html(f"{calendar.month_name[i + 1]} {self.year}{note}", [("Spent", value)]),
            self,
        )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        QToolTip.hideText()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self.values:
            return
        mgr = theme.manager()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        label_h = 16
        height = self.height() - label_h - 2
        peak = max(self.values) or 1.0
        col = self._col()
        color = slot_color(self.slot)
        painter.setFont(_font("label"))
        for i, v in enumerate(self.values):
            x = i * col + col * 0.16
            w = col * 0.68
            if not self.hidden and i <= self.current:
                h = v / peak * (height - 2) * self.reveal.progress
                if v > 0:
                    h = max(h, 2.0)
                bar = QColor(color)
                if self.focus is not None:
                    bar.setAlphaF(1.0 if i == self.focus else 0.28)
                elif i == self.current:
                    bar.setAlphaF(0.5)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(bar)
                painter.drawPath(rounded_top_bar(QRectF(x, height - h, w, h), 4))
            painter.setPen(mgr.color("rule"))
            painter.drawLine(QPointF(x, height + 0.5), QPointF(x + w, height + 0.5))
            painter.setPen(mgr.color("muted"))
            painter.drawText(
                QRectF(i * col, height + 2, col, label_h), Qt.AlignmentFlag.AlignCenter, INITIALS[i]
            )
        painter.end()


@dataclass(frozen=True)
class MerchantRow:
    name: str
    count: int
    spent: Decimal
    rest: bool = False  # "Everything else"


class MerchantRows(QWidget):
    """Top places for a category: name and ×count, a small bar, the amount. Click one to see
    its purchases."""

    picked = Signal(str)
    ROW = 30

    def __init__(self, slot: int) -> None:
        super().__init__()
        self.slot = slot
        self.rows: list[MerchantRow] = []
        self.hidden = False
        self.hover = -1
        self.setMouseTracking(True)
        theme.manager().changed.connect(self.update)

    def set_rows(self, rows: Sequence[MerchantRow], hidden: bool) -> None:
        self.rows, self.hidden = list(rows), hidden
        self.setFixedHeight(self.ROW * len(self.rows))
        self.update()

    def _index(self, pos: QPointF) -> int:
        i = int(pos.y() // self.ROW)
        return i if 0 <= i < len(self.rows) else -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        i = self._index(event.position())
        if i != self.hover:
            self.hover = i
            self.update()
        if i < 0:
            QToolTip.hideText()
            return
        r = self.rows[i]
        self.setCursor(Qt.CursorShape.ArrowCursor if r.rest else Qt.CursorShape.PointingHandCursor)
        rows: list[tuple[str, Decimal | str]] = [("Spent", "•••••" if self.hidden else r.spent)]
        if r.count:
            rows.append(("Purchases", str(r.count)))
            if not self.hidden and r.count > 1:
                rows.append(("Average", (r.spent / r.count).quantize(Decimal("0.01"))))
        tail = "" if r.rest else "Click to see these purchases"
        QToolTip.showText(event.globalPosition().toPoint(), tooltip_html(r.name, rows) + tail, self)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self.hover = -1
        self.update()
        QToolTip.hideText()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        i = self._index(event.position())
        if i >= 0 and not self.rows[i].rest:
            self.picked.emit(self.rows[i].name)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self.rows:
            return
        mgr = theme.manager()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = float(self.width())
        amount_w = 76.0
        bar_w = min(110.0, width * 0.2)
        bar_x = width - amount_w - bar_w - 10
        peak = max((float(r.spent) for r in self.rows), default=1.0) or 1.0
        body = _font("table")
        small = _font("label")
        fm = QFontMetrics(body)
        for i, r in enumerate(self.rows):
            top = i * self.ROW
            if i == self.hover and not r.rest:
                soft = mgr.color("soft")
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(soft)
                painter.drawRoundedRect(QRectF(-4, top + 1, width + 8, self.ROW - 2), 6, 6)
            if i:
                painter.setPen(mgr.color("rule"))
                painter.drawLine(QPointF(0, top + 0.5), QPointF(width, top + 0.5))
            text_rect = QRectF(0, top, bar_x - 12, self.ROW)
            painter.setFont(body)
            painter.setPen(mgr.color("muted" if r.rest else "ink"))
            count = f"×{r.count}" if r.count > 1 and not r.rest else ""
            room = text_rect.width() - (QFontMetrics(small).horizontalAdvance(count) + 6)
            name = fm.elidedText(r.name, Qt.TextElideMode.ElideRight, int(max(20.0, room)))
            painter.drawText(
                text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name
            )
            if count:
                painter.setFont(small)
                painter.setPen(mgr.color("muted"))
                x = fm.horizontalAdvance(name) + 6
                painter.drawText(
                    QRectF(x, top, 60, self.ROW),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    count,
                )
            track = QRectF(bar_x, top + self.ROW / 2 - 3, bar_w, 6)
            _pill(painter, track, mgr.color("soft"))
            if not self.hidden and r.spent > 0:
                fill = QRectF(track.left(), track.top(), max(6.0, bar_w * float(r.spent) / peak), 6)
                _pill(painter, fill, mgr.color("takeline") if r.rest else slot_color(self.slot))
            painter.setFont(body)
            painter.setPen(mgr.color("ink"))
            painter.drawText(
                QRectF(width - amount_w, top, amount_w, self.ROW),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                _money(float(r.spent), self.hidden),
            )
        painter.end()


@dataclass(frozen=True)
class PairRow:
    name: str
    last: Decimal
    this: Decimal
    change: str  # "+$8k"
    share: str  # "+86%" or "new"
    up: bool


class PairedBars(QWidget):
    """This year against last, per category: last year's bar above in grey, this year's
    below in the spending colour, and the change on the right. Hover for exact figures."""

    ROW = 46
    HEAD = 24

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[PairRow] = []
        self.years = ("", "")
        self.hidden = False
        self.hover = -1
        self.note = ""
        self.setMouseTracking(True)
        self.reveal = Reveal(self, f"pairs:{id(self)}")
        theme.manager().changed.connect(self.update)

    def set_rows(
        self, rows: Sequence[PairRow], years: tuple[str, str], hidden: bool, note: str = ""
    ) -> None:
        self.rows, self.years, self.hidden, self.note = list(rows), years, hidden, note
        self.setFixedHeight(self.HEAD + self.ROW * len(self.rows))
        self.reveal.maybe_start()
        self.update()

    def _geometry(self) -> tuple[float, float, float]:
        width = float(self.width())
        name_w = min(190.0, max(120.0, width * 0.2))
        change_w = 80.0
        return name_w, width - name_w - change_w - 24, change_w

    def _index(self, pos: QPointF) -> int:
        i = int((pos.y() - self.HEAD) // self.ROW)
        return i if pos.y() >= self.HEAD and 0 <= i < len(self.rows) else -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        i = self._index(event.position())
        if i != self.hover:
            self.hover = i
            self.update()
        if i < 0:
            QToolTip.hideText()
            return
        r = self.rows[i]
        hide = self.hidden
        rows: list[tuple[str, Decimal | str]] = [
            (self.years[0], "•••••" if hide else r.last),
            (self.years[1], "•••••" if hide else r.this),
            ("Change", "•••••" if hide else f"{'+' if r.up else '−'}${abs(r.this - r.last):,.2f}"),
        ]
        tip = tooltip_html(r.name, rows) + (self.note and f"<br>{self.note}")
        QToolTip.showText(event.globalPosition().toPoint(), tip, self)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self.hover = -1
        self.update()
        QToolTip.hideText()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self.rows:
            return
        mgr = theme.manager()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = float(self.width())
        name_w, plot_w, change_w = self._geometry()
        last_c, this_c = mgr.color("takeline"), mgr.color("spend")
        small, body = _font("label"), _font("table")
        painter.setFont(small)
        x = name_w
        for text, color in ((self.years[0], last_c), (self.years[1], this_c)):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(x, 7, 10, 10), 2.5, 2.5)
            painter.setPen(mgr.color("muted"))
            painter.drawText(QRectF(x + 15, 0, 60, 24), Qt.AlignmentFlag.AlignVCenter, text)
            x += 70
        painter.drawText(
            QRectF(width - change_w, 0, change_w, 24),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            "Change",
        )
        peak = max((float(max(r.last, r.this)) for r in self.rows), default=1.0) or 1.0
        for i, r in enumerate(self.rows):
            top = self.HEAD + i * self.ROW
            if i == self.hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(mgr.color("soft"))
                painter.drawRoundedRect(QRectF(-4, top + 1, width + 8, self.ROW - 2), 6, 6)
            painter.setPen(mgr.color("rule"))
            painter.drawLine(QPointF(0, top + self.ROW - 0.5), QPointF(width, top + self.ROW - 0.5))
            painter.setFont(body)
            painter.setPen(mgr.color("ink"))
            fm = QFontMetrics(body)
            painter.drawText(
                QRectF(0, top, name_w - 10, self.ROW),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                fm.elidedText(r.name, Qt.TextElideMode.ElideRight, int(name_w - 12)),
            )
            if not self.hidden:
                grow = self.reveal.progress
                for k, (value, color) in enumerate(((r.last, last_c), (r.this, this_c))):
                    v = float(value)
                    if v <= 0:
                        continue
                    w = max(6.0, v / peak * plot_w * grow)
                    _pill(painter, QRectF(name_w, top + 14 + k * 11, w, 7), color)
            painter.setFont(body)
            painter.setPen(mgr.color("warn") if r.up else mgr.color("ink"))
            bold = QFont(body)
            bold.setWeight(QFont.Weight.DemiBold)
            painter.setFont(bold)
            painter.drawText(
                QRectF(width - change_w - 20, top + 5, change_w + 20, 18),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                r.change,
            )
            painter.setFont(small)
            painter.setPen(mgr.color("muted"))
            painter.drawText(
                QRectF(width - change_w - 20, top + 23, change_w + 20, 16),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                r.share,
            )
        painter.end()


class CategoryCard(Card):
    """One category's year: name and total, share and pace, twelve months, a computed
    insight, then the top places and everything else."""

    picked = Signal(str)  # a merchant name

    def __init__(self, name: str, slot: int) -> None:
        super().__init__("")
        self.name = name
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(Dot(slot), 0, Qt.AlignmentFlag.AlignVCenter)
        title = QLabel(name)
        title.setObjectName("cardTitle")
        head.addWidget(title, 1)
        self.total = QLabel()
        self.total.setProperty("styleName", "cardFigure")
        head.addWidget(self.total)
        self.body.addLayout(head)
        self.sub = QLabel()
        self.sub.setProperty("styleName", "label")
        self.body.addWidget(self.sub)
        self.months = MonthBars(slot)
        self.body.addWidget(self.months)
        self.insight = SoftLabel()
        self.body.addWidget(self.insight)
        self.places = MerchantRows(slot)
        self.places.picked.connect(self.picked.emit)
        self.body.addWidget(self.places)

    def set_data(
        self,
        total: str,
        sub: str,
        months: Sequence[Decimal],
        current: int,
        year: int,
        insight: str,
        rows: Sequence[MerchantRow],
        hidden: bool,
        focus: int | None = None,
    ) -> None:
        self.total.setText(total)
        self.sub.setText(sub)
        self.months.set_values(months, current, year, hidden, focus)
        self.insight.setText(insight)
        self.insight.setVisible(bool(insight))
        self.places.set_rows(rows, hidden)
