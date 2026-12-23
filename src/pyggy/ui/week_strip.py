"""Today's "This week": Monday to Sunday as seven cells. Money in and bills sit in each day as
short pills that never wrap (the whole name and amount are in the hover), and a market note
shows only on a day that isn't ordinary (closed, or closing early)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal

from PySide6.QtCore import QRectF, Qt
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
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from pyggy.ui import theme
from pyggy.ui.charts import tooltip_html
from pyggy.ui.charts_month import in_out

HEAD = 40.0  # the day name and date
PILL = 34.0
GAP = 4.0
NOTE = 16.0


DayRow = tuple[date, Sequence[tuple[str, Decimal]], Sequence[tuple[str, Decimal]], str]


class WeekStrip(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.days: list[tuple[date, list[tuple[str, Decimal, bool]], str]] = []
        self.today: date | None = None
        self.hidden = False
        self.money: Callable[[Decimal], str] = lambda v: f"${v:,.0f}"
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        theme.manager().changed.connect(self.update)

    def set_days(
        self,
        days: Sequence[DayRow],
        today: date,
        hidden: bool,
    ) -> None:
        """Each day: (date, money in, bills, market note)."""
        self.days = []
        for d, money_in, bills, market in days:
            events = [(n, a, True) for n, a in money_in] + [(n, a, False) for n, a in bills]
            note = market if ("closed" in market.lower() or "close " in market.lower()) else ""
            self.days.append((d, events, note))
        self.today, self.hidden = today, hidden
        most = max((len(e) for _d, e, _n in self.days), default=0)
        notes = any(n for _d, _e, n in self.days)
        height = HEAD + most * (PILL + GAP) + (NOTE + GAP if notes else 0) + 10
        self.setFixedHeight(int(max(height, HEAD + PILL + 14)))
        self.update()

    def _col(self) -> float:
        return self.width() / max(1, len(self.days))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if not self.days:
            return
        i = int(event.position().x() // self._col())
        if not 0 <= i < len(self.days):
            return
        d, events, note = self.days[i]
        rows: list[tuple[str, Decimal | str]] = []
        for name, amount, money_in in events:
            shown = "••••" if self.hidden else ("+" if money_in else "−") + self.money(amount)
            rows.append((name, shown))
        if note:
            rows.append(("Markets", note))
        if not rows:
            rows.append(("Nothing due", ""))
        QToolTip.showText(
            event.globalPosition().toPoint(), tooltip_html(f"{d:%A, %b} {d.day}", rows), self
        )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        QToolTip.hideText()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self.days:
            return
        mgr = theme.manager()
        c = mgr.colors
        good, bad = in_out()
        col = self._col()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        small = theme.make_font("label", mgr.small, mgr.family)
        for i, (d, events, note) in enumerate(self.days):
            x = i * col + 3
            w = col - 6
            cell = QRectF(x, 0, w, self.height() - 2)
            is_today = d == self.today
            path = QPainterPath()
            path.addRoundedRect(cell, 10, 10)
            p.fillPath(path, QColor(c["soft"]))
            if is_today:
                tint = QColor(c["inv"])
                tint.setAlpha(28)
                p.fillPath(path, tint)
                p.setPen(QPen(QColor(c["inv"]), 1.5))
                p.drawPath(path)
            p.setFont(small)
            p.setPen(QColor(c["muted"]))
            p.drawText(QRectF(x, 6, w, 14), Qt.AlignmentFlag.AlignHCenter, f"{d:%a}")
            big = theme.make_font("table", mgr.small, mgr.family)
            big.setBold(is_today)
            p.setFont(big)
            p.setPen(QColor(c["ink"]))
            p.drawText(QRectF(x, 19, w, 18), Qt.AlignmentFlag.AlignHCenter, str(d.day))
            y = HEAD
            p.setFont(small)
            fm = QFontMetrics(small)
            for name, amount, money_in in events:
                tone = good if money_in else bad
                pill = QRectF(x + 5, y, w - 10, PILL)
                fill = QColor(tone)
                fill.setAlpha(34)
                pp = QPainterPath()
                pp.addRoundedRect(pill, 6, 6)
                p.fillPath(pp, fill)
                sign = "+" if money_in else "−"
                figure = "••••" if self.hidden else sign + self.money(amount).replace(".00", "")
                room = int(pill.width() - 8)
                bold = QFont(small)
                bold.setBold(True)
                p.setFont(bold)
                p.setPen(tone)
                p.drawText(
                    QRectF(pill.left() + 4, pill.top() + 2, pill.width() - 8, 15),
                    Qt.AlignmentFlag.AlignHCenter,
                    QFontMetrics(bold).elidedText(figure, Qt.TextElideMode.ElideRight, room),
                )
                p.setFont(small)
                p.setPen(QColor(c["ink"]))
                p.drawText(
                    QRectF(pill.left() + 4, pill.top() + 17, pill.width() - 8, 15),
                    Qt.AlignmentFlag.AlignHCenter,
                    fm.elidedText(name, Qt.TextElideMode.ElideRight, room),
                )
                y += PILL + GAP
            if note:
                p.setFont(small)
                p.setPen(QColor(c["muted"]))
                low = note.lower()
                short = (
                    "Markets closed"
                    if "closed" in low
                    else "Closes " + low.split("close", 1)[1].strip(" ,")
                    if "close " in low
                    else note
                )
                text = fm.elidedText(short, Qt.TextElideMode.ElideRight, int(w - 8))
                p.drawText(
                    QRectF(x + 4, self.height() - NOTE - 8, w - 8, NOTE),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                    text,
                )
        p.end()
