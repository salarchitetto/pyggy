"""Reusable widgets from the design system (Design system page 4: components and states)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui import theme
from pyggy.ui.depth import refresh_shadow, tile_brush
from pyggy.ui.design import tokens
from pyggy.ui.motion import count_up_frames, motion


def label(
    text: str = "",
    style: str | None = None,
    *,
    muted: bool = False,
    wrap: bool = False,
    name: str | None = None,
) -> QLabel:
    widget = QLabel(text)
    if style:
        widget.setProperty("styleName", style)
    if muted:
        widget.setProperty("muted", True)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def tag(text: str, kind: str = "quiet") -> QLabel:
    """Small rounded label: quiet (time/note), warn (needs attention), good, est."""
    widget = QLabel(text)
    widget.setProperty("tag", kind)
    widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return widget


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


class DepthMixin:
    """Cards and tiles tell the page behind them to redraw their shadow when they change."""

    def _shadow_changed(self) -> None:
        refresh_shadow(self)  # type: ignore[arg-type]

    def moveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().moveEvent(event)  # type: ignore[misc]
        self._shadow_changed()

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[misc]
        self._shadow_changed()

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)  # type: ignore[misc]
        self._shadow_changed()

    def hideEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)  # type: ignore[misc]
        self._shadow_changed()


class Card(DepthMixin, QFrame):
    """Card: 18 px corners, no border, one soft shadow drawn by the page behind it."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.setProperty("depth", True)
        self.outer = QVBoxLayout(self)
        self._pad()
        self.outer.setSpacing(tokens.space(2))
        self.header = QHBoxLayout()
        self.header.setSpacing(10)
        self.title = label(title, name="cardTitle")
        self.header.addWidget(self.title, 1)
        if title:
            self.outer.addLayout(self.header)
        self.body = QVBoxLayout()
        self.body.setSpacing(tokens.space(2))
        self.outer.addLayout(self.body)
        self.outer.addStretch(1)  # content sits at the top when the card is taller
        theme.manager().changed.connect(self._pad)

    def _pad(self) -> None:
        pad = tokens.space(3 if theme.manager().small else 4) - 2
        self.outer.setContentsMargins(pad, 8, pad, 8)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.manager().color("card"))
        r = tokens.radius("card")
        painter.drawRoundedRect(QRectF(self.rect()), r, r)
        painter.end()

    def set_title(self, text: str) -> None:
        self.title.setText(text)
        if text and self.outer.indexOf(self.header) < 0:
            self.outer.insertLayout(0, self.header)

    def add_header_widget(self, widget: QWidget) -> None:
        if self.outer.indexOf(self.header) < 0:
            self.outer.insertLayout(0, self.header)
        self.header.addWidget(widget)


class Tile(DepthMixin, QFrame):
    """Headline tile: title + time on top, big figure, a line underneath, optional chart.

    Painted with the design's light gradient; the figure counts up the first time a tab opens.
    """

    def __init__(self, role: str, title: str, *, lead: bool = False) -> None:
        super().__init__()
        self.role = role
        self.lead = lead
        self._empty = False
        self.setProperty("tile", role)
        self.setProperty("depth", True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 9, 14, 10)
        lay.setSpacing(2)
        top = QHBoxLayout()
        self.title = label(title)
        self.title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.when = label("", "label")
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(self.when)
        lay.addLayout(top)
        self.top = top
        fig_row = QHBoxLayout()
        fig_row.setSpacing(6)
        self.figure = MoneyLabel(style="lead_figure" if lead else "tile_figure")
        self.est = tag("est.", "est")
        self.est.hide()
        fig_row.addWidget(self.figure)
        fig_row.addWidget(self.est, 0, Qt.AlignmentFlag.AlignVCenter)
        fig_row.addStretch()
        lay.addLayout(fig_row)
        self.detail = label("", wrap=True)
        lay.addWidget(self.detail)
        self.extra = QVBoxLayout()
        self.extra.setSpacing(2)
        lay.addLayout(self.extra)
        lay.addStretch()
        self.set_empty(False)

    def add_header_widget(self, widget: QWidget) -> None:
        """A small control in the tile's top row (e.g. the net-worth range switch)."""
        self.top.insertWidget(self.top.indexOf(self.when), widget)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if self._empty:
            super().paintEvent(event)  # dashed outline from the stylesheet
            return
        mgr = theme.manager()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.rect())
        names = ("hero", "herofill", "card", self.role)
        colors = {n: mgr.color(n) for n in names}
        painter.setBrush(tile_brush(rect, self.role, colors))
        r = tokens.radius("tile")
        painter.drawRoundedRect(rect, r, r)
        painter.end()

    def set_empty(self, empty: bool, hint: str = "") -> None:
        if empty != self._empty:
            self._empty = empty
            self.setProperty("depth", not empty)
            self._shadow_changed()
        self.setProperty("tile", "empty" if empty else self.role)
        repolish(self)
        if empty:
            self.figure.set_text("–")
            self.detail.setText(hint)
            self.est.hide()

    def set(
        self,
        figure: str,
        detail: str,
        when: str,
        *,
        estimate: bool = False,
        hidden: bool = False,
        tooltip: str = "",
    ) -> None:
        self.set_empty(False)
        self._count_up(figure, hidden)
        self.detail.setText(detail)
        self.when.setText(when)
        self.est.setVisible(estimate)
        self.figure.setToolTip("" if hidden else tooltip)

    def _count_up(self, figure: str, hidden: bool) -> None:
        """Numbers count up in 0.9 s the first time a tab opens (once per launch)."""
        frames = None if hidden else count_up_frames(figure)
        page = self.window().objectName() if self.window() else ""
        key = f"tile:{page}:{self.title.text()}:{id(self)}"
        if frames is None or not motion().first_time(key):
            self.figure.set_text(figure, hidden=hidden)
            return
        self.figure.set_text(frames(0.0))
        motion().animate(
            0.0,
            1.0,
            "count_up",
            lambda v: self.figure.set_text(frames(v)),
            parent=self,
            done=lambda: self.figure.set_text(figure),
        )


class MoneyLabel(QLabel):
    """A figure that can be hidden behind a fixed-width mask, so its length gives nothing away."""

    MASK_CHARS = 5.4

    def __init__(self, text: str = "", style: str = "table") -> None:
        super().__init__(text)
        self.style_name = style
        self._hidden = False
        self._apply_font()
        theme.manager().changed.connect(self._apply_font)

    def _apply_font(self) -> None:
        mgr = theme.manager()
        self.setFont(theme.make_font(self.style_name, mgr.small, mgr.family))

    def set_text(self, text: str, *, hidden: bool = False) -> None:
        self._hidden = hidden
        self.setText(text)
        self.setAccessibleName("hidden amount" if hidden else text)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        hint = super().sizeHint()
        if self._hidden:
            width = int(self.fontMetrics().horizontalAdvance("0") * self.MASK_CHARS)
            return QSize(width, hint.height())
        return hint

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        if not self._hidden:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        height = self.height() * 0.62
        width = self.fontMetrics().horizontalAdvance("0") * self.MASK_CHARS
        painter.fillRect(
            QRectF(0, (self.height() - height) / 2, width, height), theme.manager().color("mask")
        )
        painter.end()


class Summary(QLabel):
    """The sentence at the top of each tab (canvas notes give the exact wording)."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("summary")
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)


class SegmentedSwitch(QFrame):
    """Exclusive options as one control; arrow keys move between them."""

    changed = Signal(int)

    def __init__(self, options: Sequence[str], current: int = 0) -> None:
        super().__init__()
        self.setProperty("segmented", True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for i, text in enumerate(options):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setProperty("segment", True)
            self.group.addButton(button, i)
            lay.addWidget(button)
        self.group.button(current).setChecked(True)
        self.group.idClicked.connect(self.changed.emit)
        self.group.idToggled.connect(lambda _i, on: self._slide() if on else None)
        self._hl: QRectF | None = None
        theme.manager().changed.connect(self.update)

    def current(self) -> int:
        return self.group.checkedId()

    def set_current(self, index: int) -> None:
        self.group.button(index).setChecked(True)

    def set_items(self, options: Sequence[str]) -> None:
        """Replace the options (e.g. the years with data)."""
        lay = self.layout()
        for b in list(self.group.buttons()):
            self.group.removeButton(b)
            if lay is not None:
                lay.removeWidget(b)
            b.setParent(None)
            b.deleteLater()
        for i, text in enumerate(options):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setProperty("segment", True)
            self.group.addButton(button, i)
            if lay is not None:
                lay.addWidget(button)
        if options:
            self.group.button(0).setChecked(True)

    def _target(self) -> QRectF:
        b = self.group.button(max(0, self.current()))
        return QRectF(b.geometry()).adjusted(2, 2, -2, -2)

    def _slide(self) -> None:
        """Sliding highlight, 0.35 s (selector timing)."""
        start, end = self._hl, self._target()
        if start is None or not self.isVisible():
            self._hl = end
            self.update()
            return

        def step(t: float, a: QRectF = start, b: QRectF = end) -> None:
            self._hl = QRectF(
                a.x() + (b.x() - a.x()) * t,
                b.y(),
                a.width() + (b.width() - a.width()) * t,
                b.height(),
            )
            self.update()

        motion().animate(0.0, 1.0, "selector", step, parent=self)

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._hl = self._target()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        if self._hl is None:
            self._hl = self._target()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        on_hero = bool(self.property("onHero"))
        hl = QColor(255, 255, 255, 46) if on_hero else theme.manager().color("mist")
        painter.setBrush(hl)
        r = max(2, tokens.radius("selector") - 3)
        painter.drawRoundedRect(self._hl, r, r)
        painter.end()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(Qt.Key(event.key()), 0)
        if step:
            count = len(self.group.buttons())
            index = (self.current() + step) % count
            self.set_current(index)
            self.group.button(index).setFocus()
            self.changed.emit(index)
            return
        super().keyPressEvent(event)


class ToggleSwitch(QAbstractButton):
    """On/off switch with a moving dot (plain QSS can't draw it)."""

    def __init__(self, checked: bool = False, accessible_name: str = "") -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(accessible_name)
        self._pos = 1.0 if checked else 0.0
        self.toggled.connect(self._glide)
        theme.manager().changed.connect(self.update)

    def _glide(self, on: bool) -> None:
        def step(v: float) -> None:
            self._pos = v
            self.update()

        motion().animate(self._pos, 1.0 if on else 0.0, "selector", step, parent=self)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(42, 26)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        mgr = theme.manager()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(2, 2, 38, 22)
        if self.hasFocus():
            painter.setPen(mgr.color("inv"))
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 13, 13)
        painter.setPen(Qt.PenStyle.NoPen)
        on_color = mgr.color("inv") if self.isChecked() else mgr.color("takeline")
        if not self.isEnabled():
            on_color = mgr.color("mask")
        painter.setBrush(on_color)
        painter.drawRoundedRect(track, 11, 11)
        painter.setBrush(QColor("#FFFFFF"))
        x = track.left() + 3 + 16 * self._pos
        painter.drawEllipse(QRectF(x, track.top() + 3, 16, 16))
        painter.end()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        super().mouseReleaseEvent(event)


def button(
    text: str, on_click: Callable[[], object] | None = None, *, kind: str | None = None
) -> QPushButton:
    widget = QPushButton(text)
    if kind:
        widget.setProperty("kind", kind)
    if on_click is not None:
        widget.clicked.connect(lambda _checked=False: on_click())
    return widget


def Mascot(size: int, head: bool = False, parent: QWidget | None = None) -> QWidget:  # noqa: N802
    """Monty (see pyggy.ui.monty): the animated QPainter widget from the design."""
    from pyggy.ui.monty import Monty

    return Monty(size, head=head, parent=parent)


class FitStack(QStackedWidget):
    """Views on top of each other, as tall as the one showing. A plain stack is as tall as its
    tallest view, so a short view stretches (tiles and cards grow to fill the gap)."""

    def __init__(self) -> None:
        super().__init__()
        self.currentChanged.connect(self._fit)

    def addWidget(self, widget: QWidget) -> int:  # noqa: N802 - Qt API
        index = super().addWidget(widget)
        self._fit()
        return index

    def _fit(self, *_args: object) -> None:
        for i in range(self.count()):
            view = self.widget(i)
            if view is not None:
                vertical = (
                    QSizePolicy.Policy.Preferred
                    if i == self.currentIndex()
                    else QSizePolicy.Policy.Ignored
                )
                view.setSizePolicy(QSizePolicy.Policy.Preferred, vertical)
        self.updateGeometry()
