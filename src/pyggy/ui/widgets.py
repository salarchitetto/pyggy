"""Reusable widgets from the design system (Design system page 4: components and states)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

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
    QVBoxLayout,
    QWidget,
)

from pyggy.ui import theme
from pyggy.ui.design import tokens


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


class Card(QFrame):
    """White card, 12 px corners, 1 px border; optional title row with right-side widgets."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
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

    def set_title(self, text: str) -> None:
        self.title.setText(text)
        if text and self.outer.indexOf(self.header) < 0:
            self.outer.insertLayout(0, self.header)

    def add_header_widget(self, widget: QWidget) -> None:
        if self.outer.indexOf(self.header) < 0:
            self.outer.insertLayout(0, self.header)
        self.header.addWidget(widget)


class Tile(QFrame):
    """Headline tile: title + time on top, big figure, a line underneath, optional chart."""

    def __init__(self, role: str, title: str, *, lead: bool = False) -> None:
        super().__init__()
        self.role = role
        self.lead = lead
        self.setProperty("tile", role)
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

    def set_empty(self, empty: bool, hint: str = "") -> None:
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
        self.figure.set_text(figure, hidden=hidden)
        self.detail.setText(detail)
        self.when.setText(when)
        self.est.setVisible(estimate)
        self.figure.setToolTip("" if hidden else tooltip)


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

    def current(self) -> int:
        return self.group.checkedId()

    def set_current(self, index: int) -> None:
        self.group.button(index).setChecked(True)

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
        theme.manager().changed.connect(self.update)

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
        x = track.left() + (19 if self.isChecked() else 3)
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


class Mascot(QWidget):
    """Monty, Pyggy's mascot: a pig-headed python coiled like a stack of coins.

    ``head=True`` draws just the head (the app icon); it reads better at small sizes.
    Decorative only, so screen readers skip it.
    """

    def __init__(self, size: int, head: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtSvg import QSvgRenderer

        name = "monty-head.svg" if head else "monty.svg"
        self._renderer = QSvgRenderer(str(Path(__file__).parent / "design" / "mascot" / name))
        self.setFixedSize(size, size)
        self.setAccessibleName("")
        self.setToolTip("Monty")

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._renderer.render(painter, QRectF(self.rect()))
        painter.end()
