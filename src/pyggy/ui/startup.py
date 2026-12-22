"""Startup: choose demo or real data, unlock the database."""

from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pyggy import APP_NAME
from pyggy.context import DEMO, REAL, AppContext, open_demo_context, open_real_context
from pyggy.storage.db import WrongKeyError
from pyggy.ui import theme
from pyggy.ui.dialogs import ask_text

MAX_PASSPHRASE_TRIES = 3


class ModeDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.choice: str | None = None
        layout = QVBoxLayout(self)
        layout.addWidget(theme.headline(QLabel("Welcome to pyggy")))
        layout.addWidget(
            theme.caption(
                QLabel(
                    "Everything stays on this computer. Explore with a fictional household, "
                    "or start "
                    "with your own data (stored encrypted)."
                )
            )
        )
        demo = QPushButton("Explore the &demo household")
        real = QPushButton("Use &my own data")
        demo.clicked.connect(lambda: self._pick(DEMO))
        real.clicked.connect(lambda: self._pick(REAL))
        self.remember = QCheckBox("&Remember my choice (change it in Settings later)")
        layout.addWidget(demo)
        layout.addWidget(real)
        layout.addWidget(self.remember)
        demo.setDefault(True)

    def _pick(self, choice: str) -> None:
        self.choice = choice
        self.accept()


def choose_mode(prefs: QSettings, forced: str | None) -> str | None:
    if forced:
        return forced
    remembered = prefs.value("start_mode")
    if remembered in (DEMO, REAL):
        return str(remembered)
    dialog = ModeDialog()
    if not dialog.exec() or dialog.choice is None:
        return None
    if dialog.remember.isChecked():
        prefs.setValue("start_mode", dialog.choice)
    return dialog.choice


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
