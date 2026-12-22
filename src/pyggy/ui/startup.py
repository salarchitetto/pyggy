"""Startup: choose demo or real data, unlock the database."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QEventLoop, QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from pyggy import APP_NAME, __version__
from pyggy.context import DEMO, REAL, AppContext, open_demo_context, open_real_context
from pyggy.storage.db import WrongKeyError
from pyggy.ui.dialogs import ask_text
from pyggy.ui.widgets import Mascot, button, label
from pyggy.viewmodels.greeting import date_line, hello, household_names

MAX_PASSPHRASE_TRIES = 3


class StartScreen(QDialog):
    """Shown on every launch: Monty, the name, the version and today's date.

    The first time, it asks whether to explore the sample household or use your own data.
    Once you're set up, it greets you by name while your numbers load, then hands over to
    the main window.
    """

    def __init__(self, now: datetime | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setModal(False)
        self.choice: str | None = None
        self.now = now or datetime.now().astimezone()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setProperty("card", True)
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(36, 28, 36, 24)
        lay.setSpacing(6)
        lay.addWidget(Mascot(150), 0, Qt.AlignmentFlag.AlignHCenter)
        name = QLabel(APP_NAME.title())
        name.setObjectName("startName")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(name)
        meta = label(f"Version {__version__}  ·  {date_line(self.now)}", muted=True)
        meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(meta)
        lay.addSpacing(14)
        self.title = QLabel("")
        self.title.setObjectName("tabTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.line = label("", wrap=True)
        self.line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.line)
        # the first-time choice
        self.choose = QWidget()
        cl = QVBoxLayout(self.choose)
        cl.setContentsMargins(0, 10, 0, 0)
        row = QHBoxLayout()
        self.real_btn = button("Use my own data", lambda: self._pick(REAL), kind="primary")
        self.demo_btn = button("Explore the sample household", lambda: self._pick(DEMO))
        row.addStretch()
        row.addWidget(self.real_btn)
        row.addWidget(self.demo_btn)
        row.addStretch()
        cl.addLayout(row)
        self.remember = QCheckBox("Remember my choice (you can change it in Settings)")
        cl.addWidget(self.remember, 0, Qt.AlignmentFlag.AlignHCenter)
        quit_row = QHBoxLayout()
        quit_row.addStretch()
        quit_row.addWidget(button("Quit", self.reject))
        quit_row.addStretch()
        cl.addLayout(quit_row)
        self.choose.hide()
        lay.addWidget(self.choose)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)  # indeterminate
        self.busy.setTextVisible(False)
        self.busy.setFixedSize(180, 4)
        self.busy.hide()
        lay.addSpacing(10)
        lay.addWidget(self.busy, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch()
        foot = label(
            "On this computer only  ·  encrypted  ·  no account  ·  not financial advice",
            muted=True,
        )
        foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(foot)
        self.setFixedSize(560, 470)

    def show_centered(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)
        self.show()
        self.raise_()
        QApplication.processEvents()

    def ask_mode(self, returning: bool) -> str | None:
        """Show the choice and wait for it. None if the user quits."""
        if returning:
            self.title.setText(f"{hello(self.now)}.")
            self.line.setText("Which data would you like to open?")
        else:
            self.title.setText("Welcome to Pyggy.")
            self.line.setText(
                "Your money in one place, kept on this computer. Start with your "
                "own data, or look around a made-up household first."
            )
        self.choose.show()
        self.real_btn.setFocus()
        self.show_centered()
        loop = QEventLoop()
        self.finished.connect(loop.quit)
        self._loop = loop
        loop.exec()
        return self.choice

    def _pick(self, choice: str) -> None:
        self.choice = choice
        if self._loop is not None:
            self._loop.quit()

    _loop: QEventLoop | None = None

    def status(self, title: str, line: str) -> None:
        self.choose.hide()
        self.busy.show()
        self.title.setText(title)
        self.line.setText(line)
        QApplication.processEvents()


def choose_mode(
    prefs: QSettings, forced: str | None, screen: StartScreen | None = None
) -> str | None:
    if forced:
        return forced
    remembered = prefs.value("start_mode")
    if remembered in (DEMO, REAL):
        return str(remembered)
    screen = screen or StartScreen()
    returning = str(prefs.value("first_run_done", "false")).lower() in ("true", "1")
    choice = screen.ask_mode(returning)
    if choice is not None and screen.remember.isChecked():
        prefs.setValue("start_mode", choice)
    return choice


def household(ctx: AppContext) -> tuple[list[str], bool]:
    """First names and whether setup is done, read from the (now unlocked) database."""
    from pyggy.storage.repos import planning

    try:
        db = ctx.open_db()
    except Exception:
        return [], False
    try:
        profile = planning.get_setting(db, "profile", {}) or {}
    finally:
        db.close()
    done = bool(profile.get("interview_done") or profile.get("name"))
    return household_names(profile), done


def open_context(mode: str) -> AppContext | None:
    if mode == DEMO:
        return open_demo_context()

    for attempt in range(MAX_PASSPHRASE_TRIES):

        def ask(creating: bool, attempt: int = attempt) -> str | None:
            if creating:
                return ask_text(
                    None,
                    "Create a passphrase",
                    "Your system keychain isn't available, so pyggy will protect your data "
                    "with a passphrase. It can't be recovered if you forget it.",
                    secret=True,
                    confirm=True,
                )
            retry = " (try again)" if attempt else ""
            return ask_text(None, "Unlock pyggy", f"Passphrase{retry}:", secret=True)

        try:
            return open_real_context(ask)
        except WrongKeyError:
            continue
    QMessageBox.critical(None, APP_NAME, "Couldn't unlock your data with that passphrase.")
    return None
