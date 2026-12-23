"""The update card, its toast, and the "Updating Pyggy" screen (canvas "Update 1–6").

The card sits in the bottom-right corner of whatever tab is open. It never blocks the page
or takes the keyboard focus. The words follow the design; versions are filled in.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui import theme

MONTY = Path(__file__).resolve().parent.parent / "resources" / "monty"
CARD_WIDTH = 420
MARGIN = 20


@dataclass(frozen=True, slots=True)
class Button:
    text: str
    action: str  # what the controller does: update, later, download_page, cancel, restart...
    primary: bool = False


@dataclass(frozen=True, slots=True)
class CardText:
    title: str
    body: str
    mood: str
    buttons: tuple[Button, ...]
    more: bool = False  # "What's new" link
    skip: bool = False  # "Skip this version", once What's new is open
    bar: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


def card_text(
    state: str,
    *,
    version: str,
    current: str,
    notes: Sequence[str] = (),
    security: bool = False,
    self_update: bool = True,
    space: str = "",
) -> CardText:
    """The design's words for each state. ``self_update`` False swaps Update now for
    Open the download page (a .deb, running from source, or a folder Pyggy can't write)."""
    first = (
        Button("Update now", "update", True)
        if self_update
        else Button("Open the download page", "download_page", True)
    )
    later = Button("Later", "later")
    retry = Button("Try again", "update", True)
    still = f"You’re still on {current}, and nothing has changed."
    texts = {
        "ask": CardText(
            "A new version is available",
            f"Would you like to update to Pyggy {version}? It takes about a minute, and your "
            "data stays on this computer.",
            "happy",
            (first, later),
            more=True,
            skip=True,
        ),
        "urgent": CardText(
            "An important update is available",
            f"Pyggy {version} fixes a security problem. Please install it before you sync again.",
            "thinking",
            (first, Button("Remind me tomorrow", "later")),
            more=True,
        ),
        "down": CardText(
            f"Downloading Pyggy {version}",
            "You can keep using Pyggy.",
            "coin",
            (Button("Cancel", "cancel"),),
            bar=True,
        ),
        "ready": CardText(
            "Ready to restart",
            f"Pyggy will back up your data, close, and open again on {version}.",
            "happy",
            (Button("Restart now", "restart", True), Button("When I close Pyggy", "on_close")),
        ),
        "done": CardText(
            f"You’re on Pyggy {version}",
            "Your data was backed up first, and everything is where you left it.",
            "happy",
            (Button("Got it", "dismiss", True),),
            more=bool(notes),
        ),
        "offline": CardText(
            "The download stopped",
            f"Check your internet connection. {still}",
            "thinking",
            (retry, later),
        ),
        "unsafe": CardText(
            "Pyggy didn’t install this update",
            "It couldn’t confirm the download is the real Pyggy, so it deleted the file. "
            f"You’re still on {current}, and your data is safe.",
            "thinking",
            (retry, Button("Close", "dismiss")),
        ),
        "disk": CardText(
            "There isn’t room for the update",
            f"Free up {space or 'some space'} on this computer, then try again. {still}",
            "thinking",
            (retry, later),
        ),
        "backup": CardText(
            "Pyggy didn’t install this update",
            f"It couldn’t back up your data first, so it stopped. {still}",
            "thinking",
            (retry, later),
        ),
        "back": CardText(
            "The update didn’t work",
            f"Pyggy went back to {current} and put your data back as it was. Nothing was lost.",
            "thinking",
            (retry, later),
        ),
    }
    text = texts[state]
    if state == "ask" and security:
        text = texts["urgent"]
    if text.more or state == "done":
        text = CardText(
            text.title,
            text.body,
            text.mood,
            text.buttons,
            more=text.more,
            skip=text.skip and not security,
            bar=text.bar,
            notes=tuple(notes),
        )
    return text


def toast_text(kind: str, *, version: str, security: bool = False) -> str:
    if kind == "later":
        return (
            "Okay. Pyggy will ask again tomorrow. You can also update from Settings."
            if security
            else "Okay. Pyggy will ask again in 3 days. You can also update from Settings."
        )
    if kind == "close":
        return f"Pyggy {version} will install when you close Pyggy."
    return f"Skipped {version}. Pyggy will tell you about the next one."


def _monty(mood: str, size: int) -> QLabel:
    pic = QLabel()
    pix = QPixmap(str(MONTY / f"{mood}.png"))
    if not pix.isNull():
        ratio = pic.devicePixelRatioF() or 1.0
        pix = pix.scaled(
            int(size * ratio),
            int(size * ratio),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pix.setDevicePixelRatio(ratio)
        pic.setPixmap(pix)
    pic.setFixedSize(size, size)
    pic.setAccessibleName("Monty")
    return pic


def _style(widget: QWidget) -> None:
    c = theme.manager().colors
    widget.setStyleSheet(
        f"""
        QLabel#updTitle {{ font-size: 18px; font-weight: 700; color: {c["ink"]}; }}
        QLabel#updBody {{ font-size: 14px; color: {c["ink"]}; }}
        QLabel#updMeta {{ font-size: 13px; color: {c["muted"]}; }}
        QLabel#updNotes {{ font-size: 14px; color: {c["ink"]}; border-top: 1px solid {c["rule"]};
            padding-top: 8px; }}
        QPushButton[upd="sec"] {{ background: {c["soft"]}; border: none; min-height: 32px;
            padding: 0 15px; }}
        QPushButton[upd="pri"] {{ min-height: 32px; padding: 0 15px; }}
        QPushButton[upd="link"] {{ border: none; background: transparent; color: {c["ink"]};
            text-decoration: underline; padding: 6px 8px; font-weight: 600; }}
        QPushButton[upd="link"]:hover {{ color: {c["inv"]}; }}
        QPushButton[upd="skip"] {{ border: none; background: transparent; color: {c["ink"]};
            text-decoration: underline; padding: 4px 0; font-weight: 500; text-align: left; }}
        QProgressBar {{ background: {c["take"]}; border: none; border-radius: 4px; }}
        QProgressBar::chunk {{ background: {c["inv"]}; border-radius: 4px; }}
        """
    )


class _Floating(QFrame):
    """A solid card with a soft shadow, floating over the page."""

    radius = 20

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(46)
        shadow.setOffset(0, 14)
        shadow.setColor(QColor(15, 35, 60, 70))
        self.setGraphicsEffect(shadow)
        theme.manager().changed.connect(self._restyle)
        _style(self)

    def _restyle(self) -> None:
        _style(self)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        m = theme.manager()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(m.color("rule"))
        p.setBrush(m.color("card"))
        p.drawRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius
        )
        p.end()


class UpdateCard(_Floating):
    """The corner card. ``on_action(action)`` is called for each button."""

    def __init__(self, on_action: Callable[[str], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("updateCard")
        self.setAccessibleName("App update")
        self.on_action = on_action
        self.text: CardText | None = None
        self.notes_open = False
        self.setFixedWidth(CARD_WIDTH)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(20, 18, 20, 16)
        self.lay.setSpacing(0)
        self.hide()

    def show_text(self, text: CardText, *, keep_open: bool = False) -> None:
        self.text = text
        if not keep_open:
            self.notes_open = False
        self._build()
        for child in self.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            child.show()  # widgets added to a card that's already showing
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()

    def set_progress(self, received: int, total: int) -> None:
        bar = self.findChild(QProgressBar)
        meta = self.findChild(QLabel, "updMeta")
        if bar is not None:
            bar.setValue(int(received * 100 / total) if total else 0)
        if meta is not None:
            meta.setText(f"{received / 1e6:.0f} of {total / 1e6:.0f} MB")

    def _clear(self) -> None:
        while self.lay.count():
            item = self.lay.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                _drop(w)
            elif item.layout() is not None:
                _drop_layout(item.layout())

    def _build(self) -> None:
        self._clear()
        text = self.text
        if text is None:
            return
        head = QHBoxLayout()
        head.setSpacing(14)
        pic = _monty(text.mood, 64)
        head.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(4)
        title = QLabel(text.title)
        title.setObjectName("updTitle")
        title.setWordWrap(True)
        body = QLabel(text.body)
        body.setObjectName("updBody")
        body.setWordWrap(True)
        words.addWidget(title)
        words.addWidget(body)
        head.addLayout(words, 1)
        self.lay.addLayout(head)
        if text.bar:
            self.lay.addSpacing(14)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            bar.setAccessibleName("Download")
            self.lay.addWidget(bar)
            meta = QLabel("")
            meta.setObjectName("updMeta")
            self.lay.addSpacing(6)
            self.lay.addWidget(meta)
        if text.more and self.notes_open and text.notes:
            self.lay.addSpacing(12)
            notes = QLabel("\n".join(f"•  {n}" for n in text.notes))
            notes.setObjectName("updNotes")
            notes.setWordWrap(True)
            self.lay.addWidget(notes)
        row = QHBoxLayout()
        row.setSpacing(8)
        for b in text.buttons:
            row.addWidget(self._button(b.text, "pri" if b.primary else "sec", b.action))
        row.addStretch(1)
        if text.more and text.notes:
            row.addWidget(
                self._button(
                    "Hide details" if self.notes_open else "What’s new", "link", "toggle_notes"
                )
            )
        self.lay.addSpacing(14)
        self.lay.addLayout(row)
        if text.skip and self.notes_open:
            self.lay.addSpacing(6)
            self.lay.addWidget(self._button("Skip this version", "skip", "skip"))

    def _button(self, text: str, kind: str, action: str) -> QPushButton:
        b = QPushButton(text)
        b.setProperty("upd", kind)
        if kind == "pri":
            b.setProperty("kind", "primary")
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # never takes the keyboard by itself
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        b.setObjectName(f"upd_{action}")
        b.clicked.connect(lambda _c=False, a=action: self._clicked(a))
        return b

    def _clicked(self, action: str) -> None:
        if action == "toggle_notes":
            self.notes_open = not self.notes_open
            if self.text is not None:
                self.show_text(self.text, keep_open=True)
            return
        self.on_action(action)

    def place(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        self.move(parent.width() - self.width() - MARGIN, parent.height() - self.height() - MARGIN)


def _drop_layout(layout: object) -> None:
    from PySide6.QtWidgets import QLayout

    if not isinstance(layout, QLayout):
        return
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        widget = item.widget()
        if widget is not None:
            _drop(widget)
        elif item.layout() is not None:
            _drop_layout(item.layout())


def _drop(widget: QWidget) -> None:
    widget.hide()
    widget.setParent(None)
    widget.deleteLater()


class UpdateToast(_Floating):
    """ "Okay. Pyggy will ask again in 3 days." with Undo."""

    radius = 14

    def __init__(self, on_undo: Callable[[], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("updateToast")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 10, 10)
        lay.setSpacing(10)
        self.message = QLabel("")
        self.message.setObjectName("updBody")
        lay.addWidget(self.message)
        undo = QPushButton("Undo")
        undo.setProperty("upd", "link")
        undo.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        undo.clicked.connect(lambda: on_undo())
        lay.addWidget(undo)
        self.hide()

    def show_message(self, text: str) -> None:
        self.message.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            self.move(
                parent.width() - self.width() - MARGIN, parent.height() - self.height() - MARGIN
            )
        self.show()
        self.raise_()


class UpdatingScreen(QWidget):
    """ "Updating Pyggy": fills the window while the backup is made, then in the helper."""

    def __init__(self, version: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("updatingScreen")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)  # fills the window
        self.version = version
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        pic = _monty("thinking", 190)
        lay.addWidget(pic, 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel("Updating Pyggy")
        title.setObjectName("updatingTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(title)
        lead = QLabel("This takes less than a minute. Pyggy opens again by itself.")
        lead.setObjectName("updatingLead")
        lead.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.lead = lead
        lay.addWidget(lead)
        lay.addSpacing(18)
        steps = QVBoxLayout()
        steps.setSpacing(12)
        self.rows: list[tuple[QLabel, QLabel]] = []
        for i, name in enumerate(
            s.format(v=version) for s in ("Back up your data", "Install Pyggy {v}", "Open Pyggy")
        ):
            row = QHBoxLayout()
            row.setSpacing(12)
            dot = QLabel(str(i + 1))
            dot.setFixedSize(26, 26)
            dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
            text = QLabel(name)
            row.addWidget(dot)
            row.addWidget(text)
            row.addStretch(1)
            steps.addLayout(row)
            self.rows.append((dot, text))
        holder = QHBoxLayout()
        holder.addStretch(1)
        holder.addLayout(steps)
        holder.addStretch(1)
        lay.addLayout(holder)
        lay.addStretch(1)
        self.step: int = 0
        theme.manager().changed.connect(self._retheme)
        self.set_step(0)

    def _retheme(self) -> None:
        self.set_step(self.step)

    def set_closing(self) -> None:
        """When I close Pyggy: it doesn't open again by itself."""
        self.lead.setText("This takes less than a minute.")

    def set_step(self, step: int) -> None:
        self.step = step
        c = theme.manager().colors
        self.setStyleSheet(
            f"""
            QWidget#updatingScreen {{ background: {c["bg"]}; }}
            QLabel#updatingTitle {{ font-size: 32px; font-weight: 700; color: {c["ink"]}; }}
            QLabel#updatingLead {{ font-size: 16px; color: {c["muted"]}; }}
            """
        )
        for i, (dot, text) in enumerate(self.rows):
            done, now = i < step, i == step
            dot.setText("✓" if done else str(i + 1))
            bg, fg = (c["hero"], "#FFFFFF") if now else (c["mist"], c["ink"])
            dot.setStyleSheet(
                f"background: {bg}; color: {fg}; border-radius: 13px; font-weight: 600;"
                " font-size: 14px;"
            )
            text.setStyleSheet(
                f"font-size: 16px; color: {c['ink']}; font-weight: {600 if now else 400};"
            )
