"""Add another person: their name and their own Plaid keys (canvas "Onboarding for two").

The privacy line shows before the keys are saved. The keys are tested first; if the test
fails nothing is saved. Two people at most.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from pyggy.connectors.plaid.client import Credentials, Environment
from pyggy.services import people as people_service
from pyggy.services import plaid
from pyggy.storage.db import Database

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

PRIVACY = (
    "Their keys are kept in this computer’s password store, like yours, and are only ever "
    "sent to Plaid. Each person signs in to their own banks with their own keys, and each "
    "has their own 10 free links."
)


class AddPersonDialog(QDialog):
    def __init__(self, window: MainWindow, env: Environment, on_done: Any = None) -> None:
        super().__init__(window)
        self.window_ref, self.env, self.on_done = window, env, on_done
        self.setWindowTitle("Add another person")
        lay = QVBoxLayout(self)
        lay.addWidget(
            QLabel("Their name, and the client ID and secret from their own Plaid account.")
        )
        form = QFormLayout()
        self.name, self.client_id, self.secret = QLineEdit(), QLineEdit(), QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.name.setPlaceholderText("Their name")
        form.addRow("Name", self.name)
        form.addRow("Client ID", self.client_id)
        form.addRow(f"Secret ({env.value})", self.secret)
        lay.addLayout(form)
        privacy = QLabel(PRIVACY)
        privacy.setWordWrap(True)
        privacy.setProperty("muted", True)
        lay.addWidget(privacy)
        self.error = QLabel("")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("Test and save")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

    def _save(self) -> None:
        name, cid, secret = self.name.text().strip(), self.client_id.text(), self.secret.text()
        if not name or not cid.strip() or not secret.strip():
            self.error.setText("▲ Add their name, client ID and secret.")
            return
        env, secrets = self.env, self.window_ref.ctx.secrets
        self.error.setText("Checking the keys with Plaid…")

        def work(db: Database) -> str:
            try:
                plaid.test_keys(plaid.default_client_factory(), Credentials(cid, secret, env))
            except Exception:
                return ""
            plaid.save_keys(secrets, cid, secret, env, person=2)
            people_service.set_name(db, 2, name)
            return name

        def done(saved: str) -> None:
            if not saved:
                self.error.setText(
                    "▲ Plaid didn’t accept these keys. Nothing was saved. Check for missing "
                    "characters, then paste them again."
                )
                return
            self.window_ref.notify(f"{saved}’s keys work and are saved. Link {saved}’s banks next.")
            self.window_ref.refresh(sync=False)
            if self.on_done is not None:
                self.on_done(saved)
            self.accept()

        self.window_ref.read(work, done)


def pick_person(window: MainWindow, names: dict[int, str]) -> int | None:
    """With two people, pick a name first, so the sign-in is saved against their keys."""
    from PySide6.QtWidgets import QInputDialog

    if len(names) < 2:
        return 1
    labels = [names[1], names[2]]
    chosen, ok = QInputDialog.getItem(
        window,
        "Whose bank is this?",
        "Each bank sign-in uses that person’s Plaid keys:",
        labels,
        0,
        False,
    )
    if not ok:
        return None
    return 1 if chosen == labels[0] else 2


def pick_whose(
    parent: QWidget, names: dict[int, str], title: str, prompt: str, shared: str, current: int = 0
) -> int | None:
    """Pick whose something is: 1 or 2, or 0 for ``shared`` (both people). None: cancelled."""
    from PySide6.QtWidgets import QInputDialog

    labels = [shared, names[1], names[2]]
    chosen, ok = QInputDialog.getItem(parent, title, prompt, labels, current, False)
    if not ok:
        return None
    return labels.index(chosen)
