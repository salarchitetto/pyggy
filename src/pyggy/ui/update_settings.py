"""Settings > App updates (canvas "Settings, update available")."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from pyggy import __version__
from pyggy.ui import theme
from pyggy.ui.widgets import ToggleSwitch, label

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

PRIVACY = (
    "Updates come from Pyggy’s page on GitHub. Like any website, GitHub sees your "
    "computer’s internet (IP) address. Nothing else about you or your money is sent."
)


def checked_text(when: datetime | None, now: datetime) -> str:
    if when is None:
        return "Not checked yet"
    local, today = when.astimezone(), now.astimezone()
    clock = f"{local:%I:%M}".lstrip("0") + (" am" if local.hour < 12 else " pm")
    if local.date() == today.date():
        return f"Checked today, {clock}"
    if (today.date() - local.date()).days == 1:
        return f"Checked yesterday, {clock}"
    return f"Checked {local:%b} {local.day}, {clock}"


def _switch_row(title: str, detail: str, switch: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    words = QVBoxLayout()
    words.setSpacing(0)
    head = QLabel(title)
    head.setStyleSheet("font-weight: 600;")
    words.addWidget(head)
    words.addWidget(label(detail, muted=True, wrap=True))
    row.addLayout(words, 1)
    row.addWidget(switch)
    return row


class UpdateSection(QGroupBox):
    def __init__(self, window: MainWindow) -> None:
        super().__init__("App updates")
        self.window_ref = window
        self.controller = window.updates
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"You have Pyggy {__version__}", muted=True))
        status = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(0)
        self.status_title = QLabel("")
        self.status_title.setStyleSheet("font-weight: 600;")
        self.status_detail = label("", muted=True, wrap=True)
        words.addWidget(self.status_title)
        words.addWidget(self.status_detail)
        status.addLayout(words, 1)
        self.check_button = QPushButton("Check now")
        self.check_button.clicked.connect(self._check_or_update)
        status.addWidget(self.check_button)
        lay.addLayout(status)
        self.enabled = ToggleSwitch(True, "Check for updates")
        self.enabled.toggled.connect(self.controller.set_enabled)
        lay.addLayout(
            _switch_row(
                "Check for updates",
                "Once a day. Sends only your Pyggy version and type of computer",
                self.enabled,
            )
        )
        self.ahead = ToggleSwitch(False, "Download updates ahead of time")
        self.ahead.toggled.connect(self.controller.set_ahead)
        self.ahead_row = QWidget()
        ahead_lay = _switch_row(
            "Download updates ahead of time", "Still asks before installing", self.ahead
        )
        ahead_lay.setContentsMargins(0, 0, 0, 0)
        self.ahead_row.setLayout(ahead_lay)
        lay.addWidget(self.ahead_row)
        lay.addWidget(theme.caption(QLabel(PRIVACY)))
        self.page_note = theme.caption(
            QLabel("This copy of Pyggy can’t update itself, so Update opens the download page.")
        )
        lay.addWidget(self.page_note)
        for caption in self.findChildren(QLabel):
            caption.setWordWrap(True)
        self.controller.changed.connect(self.refresh)
        self.refresh()

    def _check_or_update(self) -> None:
        c = self.controller
        if c.manifest is not None and not c.checking:
            c.want("ready" if c.staged is not None else "ask")
        else:
            c.check_now()

    def refresh(self) -> None:
        c = self.controller
        prefs = c.prefs()
        for switch, on in ((self.enabled, prefs.enabled), (self.ahead, prefs.ahead)):
            switch.blockSignals(True)
            switch.setChecked(on)
            switch._pos = 1.0 if on else 0.0
            switch.update()
            switch.blockSignals(False)
        self_update = c.self_update
        self.ahead_row.setVisible(self_update)
        self.page_note.setVisible(not self_update)
        demo = not c.enabled_here
        self.check_button.setProperty("kind", "")
        if demo:
            title, detail = "Updates are checked with your own data", "Not in the sample household"
            self.check_button.setText("Check now")
            self.check_button.setEnabled(False)
        elif c.checking:
            title, detail = "Checking", "One moment"
            self.check_button.setText("Check now")
            self.check_button.setEnabled(False)
        elif c.manifest is not None:
            m = c.manifest
            title = f"Pyggy {m.version} is available"
            detail = "Fixes a security problem" if m.security else "Takes about a minute"
            self.check_button.setText("Update")
            self.check_button.setProperty("kind", "primary")
            self.check_button.setEnabled(True)
        else:
            title = "You’re up to date"
            detail = c.check_error or checked_text(prefs.last_check, c.now())
            self.check_button.setText("Check now")
            self.check_button.setEnabled(True)
        self.status_title.setText(title)
        self.status_detail.setText(detail)
        style = self.check_button.style()
        style.unpolish(self.check_button)
        style.polish(self.check_button)
