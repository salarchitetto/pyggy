"""Connections: Plaid keys, linking banks (Hosted Link in the browser), sync settings."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from pyggy import autostart
from pyggy.connectors.plaid.client import Environment
from pyggy.services import plaid
from pyggy.storage.db import Database
from pyggy.storage.repos.accounts import Connection
from pyggy.ui import theme
from pyggy.ui.pages.common import fill_table, make_table, selected_key
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

POLL_MS = 3000
LINK_TIMEOUT_MS = 30 * 60 * 1000
STATUS_LABELS = {
    "ok": "OK",
    "needs_reauth": "Sign-in needed: click Reconnect",
    "error": "Last sync failed",
    "disconnected": "Disconnected",
}


class LinkDialog(QDialog):
    """Waits while the user signs in to their bank in the system browser."""

    def __init__(
        self,
        window: MainWindow,
        start: plaid.LinkStart,
        env: Environment,
        reconnect: Connection | None,
    ) -> None:
        super().__init__(window)
        self.window_ref = window
        self.start = start
        self.env = env
        self.reconnect = reconnect
        self._checking = False
        self.setWindowTitle("Reconnect bank" if reconnect else "Link a bank")
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Sign in to your bank in the browser window that just opened.\n"
                "This window updates by itself when you're done."
            )
        )
        layout.addWidget(
            theme.caption(
                QLabel(
                    "The sign-in happens on Plaid's website. pyggy never sees your bank password."
                )
            )
        )
        self.status = QLabel("Waiting for you to finish…")
        layout.addWidget(self.status)
        row = QHBoxLayout()
        reopen = QPushButton("&Open the browser again")
        reopen.clicked.connect(self.open_browser)
        cancel = QPushButton("&Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(reopen)
        row.addStretch()
        row.addWidget(cancel)
        layout.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        QTimer.singleShot(LINK_TIMEOUT_MS, self._timeout)
        self.open_browser()

    def open_browser(self) -> None:
        QDesktopServices.openUrl(QUrl(self.start.url))

    def poll(self) -> None:
        if self._checking:
            return
        self._checking = True
        ctx, make = self.window_ref.ctx, plaid.default_client_factory()
        start, env = self.start, self.env

        def check(db: Database) -> plaid.LinkStatus:
            return plaid.check_link(db, ctx.secrets, make, start, env)

        self.window_ref.read(check, self._on_status)

    def _on_status(self, status: plaid.LinkStatus) -> None:
        self._checking = False
        if status.state is plaid.LinkState.PENDING:
            return
        self.timer.stop()
        if status.state is plaid.LinkState.EXITED:
            QMessageBox.information(self, self.windowTitle(), status.message)
            self.reject()
            return
        self.status.setText("Connected. Downloading your accounts…")
        ctx, make, env, reconnect = (
            self.window_ref.ctx,
            plaid.default_client_factory(),
            self.env,
            self.reconnect,
        )

        def finish(db: Database) -> str:
            if reconnect is not None:
                plaid.mark_reconnected(db, reconnect.id)
                conn = reconnect
            else:
                conn = plaid.complete_new_link(db, ctx.secrets, make, status, env)
            outcome = plaid.sync_connection(db, ctx.secrets, make, conn)
            if outcome.error:
                return f"Linked {conn.institution}, but the first sync failed: {outcome.error}"
            return f"Linked {conn.institution}."

        def done(message: str) -> None:
            self.window_ref.notify(message)
            self.window_ref.refresh(sync=False)
            self.accept()

        self.window_ref.read(finish, done)

    def _timeout(self) -> None:
        if self.isVisible():
            self.timer.stop()
            QMessageBox.information(
                self, self.windowTitle(), "The sign-in link expired. Please try again."
            )
            self.reject()

    def reject(self) -> None:
        self.timer.stop()
        super().reject()


class ConnectionsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.rows: dict[str, Connection] = {}
        outer = QVBoxLayout(self)
        self.demo_note = theme.caption(
            QLabel(
                "Bank connections are turned off in demo mode. Restart pyggy and choose "
                "“Use my own data” to link real accounts."
            )
        )
        outer.addWidget(self.demo_note)
        self.body = QWidget()
        outer.addWidget(self.body, 1)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)

        keys = QGroupBox("Plaid keys (your own developer account)")
        form = QFormLayout(keys)
        form.addRow(
            theme.caption(
                QLabel(
                    "Create a free account at dashboard.plaid.com. Sandbox keys (fake banks) work "
                    "right away. For real banks, apply for the free Trial plan (10 bank logins, "
                    "lifetime). Keys are stored in your OS keychain."
                )
            )
        )
        self.env = QComboBox()
        self.env.addItem("Sandbox (fake test banks)", Environment.SANDBOX.value)
        self.env.addItem("Production (real banks)", Environment.PRODUCTION.value)
        self.env.currentIndexChanged.connect(self._env_changed)
        self.client_id = QLineEdit()
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.keys_state = theme.caption(QLabel())
        form.addRow("&Environment", self.env)
        form.addRow("&Client ID", self.client_id)
        form.addRow("&Secret", self.secret)
        form.addRow(self.keys_state)
        buttons = QHBoxLayout()
        save = QPushButton("Save &keys")
        save.clicked.connect(self.save_keys)
        test = QPushButton("&Test keys")
        test.clicked.connect(self.test_keys)
        buttons.addWidget(save)
        buttons.addWidget(test)
        buttons.addStretch()
        form.addRow(buttons)
        layout.addWidget(keys)

        banks = QGroupBox("Linked banks")
        blayout = QVBoxLayout(banks)
        self.slots = QLabel()
        blayout.addWidget(self.slots)
        bar = QHBoxLayout()
        self.link_button = QPushButton("&Link a bank…")
        self.link_button.clicked.connect(self.link_bank)
        self.sandbox_button = QPushButton("Add Sandbox &test bank")
        self.sandbox_button.clicked.connect(self.add_sandbox_bank)
        reconnect = QPushButton("&Reconnect…")
        reconnect.clicked.connect(self.reconnect_bank)
        sync = QPushButton("Sync &now")
        sync.clicked.connect(lambda: self.window_ref.refresh(sync=True))
        for b in (self.link_button, self.sandbox_button, reconnect, sync):
            bar.addWidget(b)
        bar.addStretch()
        blayout.addLayout(bar)
        self.table = make_table(["Bank", "Environment", "Accounts", "Status", "Last synced"])
        blayout.addWidget(self.table)
        layout.addWidget(banks, 1)

        auto = QGroupBox("Automatic sync")
        alayout = QVBoxLayout(auto)
        self.auto_sync = QCheckBox("Sync when pyggy starts and every &6 hours while it's open")
        self.auto_sync.toggled.connect(self._auto_changed)
        self.tray = QCheckBox("Keep running in the system &tray when the window is closed")
        self.tray.toggled.connect(self._tray_changed)
        self.login = QCheckBox("Start pyggy (in the tray) when I log &in")
        self.login.toggled.connect(self._login_changed)
        self.tray_note = theme.caption(QLabel())
        for w in (self.auto_sync, self.tray, self.login, self.tray_note):
            alayout.addWidget(w)
        layout.addWidget(auto)
        self._syncing = False

    # -- rendering --------------------------------------------------------------
    def current_env(self) -> Environment:
        return Environment(str(self.env.currentData()))

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot = snapshot
        demo = self.window_ref.ctx.is_demo
        self.demo_note.setVisible(demo)
        self.body.setEnabled(not demo)
        self._syncing = True
        self.env.setCurrentIndex(max(0, self.env.findData(snapshot.plaid_environment)))
        self.auto_sync.setChecked(self.window_ref.pref_bool("auto_sync", True))
        tray_ok = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray.setEnabled(tray_ok)
        self.tray.setChecked(tray_ok and self.window_ref.pref_bool("tray", False))
        self.login.setEnabled(tray_ok)
        self.login.setChecked(autostart.is_enabled())
        self.tray_note.setText(
            ""
            if tray_ok
            else "No system tray found. On GNOME, install the “AppIndicator "
            "and KStatusNotifierItem Support” extension to use tray mode."
        )
        self._syncing = False
        self._show_keys_state()

        used = snapshot.plaid_items_used
        self.slots.setText(
            f"Production logins used: {used} of {plaid.TRIAL_ITEM_LIMIT} free (Trial plan). "
            "Counted on this computer. Removing a bank never gives a login back; "
            "use Reconnect to fix a broken one (free)."
        )
        self.sandbox_button.setVisible(self.current_env() is Environment.SANDBOX)
        self.rows = {r.connection.id: r.connection for r in snapshot.connections}
        rows = [
            [
                r.connection.institution,
                r.connection.environment or "",
                str(r.account_count),
                STATUS_LABELS.get(r.connection.status, r.connection.status),
                fmt.as_of(r.connection.last_synced_at, snapshot.generated_at),
            ]
            for r in snapshot.connections
        ]
        fill_table(self.table, rows, keys=list(self.rows))

    def _show_keys_state(self) -> None:
        if self.window_ref.ctx.is_demo:
            return
        env = self.current_env()
        try:
            present = plaid.has_keys(self.window_ref.ctx.secrets, env)
        except Exception as exc:  # keychain trouble shouldn't break the page
            self.keys_state.setText(f"Couldn't read the keychain: {exc}")
            return
        self.keys_state.setText(
            f"{env.value.title()} keys saved in your keychain."
            if present
            else f"No {env.value} keys saved yet."
        )
        self.secret.setPlaceholderText("saved (type to replace)" if present else "")

    # -- keys -------------------------------------------------------------------
    def _env_changed(self) -> None:
        if self._syncing:
            return
        env = self.current_env()
        if (
            env is Environment.PRODUCTION
            and QMessageBox.question(
                self,
                "Use real banks?",
                "Production links real bank accounts. Each new bank login uses one of your 10 "
                "free Trial logins, for good. Switch to Production?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            self._syncing = True
            self.env.setCurrentIndex(0)
            self._syncing = False
            return
        self.window_ref.write(
            lambda db: plaid.set_environment(db, env), f"Plaid environment: {env.value}."
        )

    def save_keys(self) -> None:
        env, secrets = self.current_env(), self.window_ref.ctx.secrets
        client_id = self.client_id.text().strip() or (secrets.get("plaid-client-id") or "")
        try:
            plaid.save_keys(secrets, client_id, self.secret.text(), env)
        except Exception as exc:
            QMessageBox.warning(self, "Save keys", str(exc))
            return
        self.secret.clear()
        self.client_id.clear()
        self._show_keys_state()
        self.window_ref.notify("Keys saved in your keychain.")

    def test_keys(self) -> None:
        env, secrets = self.current_env(), self.window_ref.ctx.secrets

        def work(_db: Database) -> str:
            plaid.test_keys(plaid.default_client_factory(), plaid.credentials(secrets, env))
            return f"Your {env.value} keys work."

        self.window_ref.read(work, lambda msg: QMessageBox.information(self, "Test keys", msg))

    # -- banks ------------------------------------------------------------------
    def link_bank(self) -> None:
        if self.snapshot is None:
            return
        env = self.current_env()
        if env is Environment.PRODUCTION:
            used = self.snapshot.plaid_items_used
            linked = [
                r.connection.institution
                for r in self.snapshot.connections
                if r.connection.environment == env.value
            ]
            text = (
                f"This uses 1 of your {plaid.TRIAL_ITEM_LIMIT} free Plaid logins "
                f"({used} used so far), and the login can't be given back.\n\n"
            )
            if linked:
                text += (
                    "Already linked: " + ", ".join(linked) + ".\nTo fix one of these, "
                    "cancel and use Reconnect instead (free).\n\n"
                )
            if used >= plaid.TRIAL_ITEM_LIMIT:
                text = (
                    "You've used all 10 free Trial logins. Linking another bank needs a "
                    "paid Plaid plan, billed by Plaid to your developer account.\n\n" + text
                )
            if (
                QMessageBox.question(self, "Link a bank", text + "Continue?")
                != QMessageBox.StandardButton.Yes
            ):
                return
        self._start(None, env)

    def reconnect_bank(self) -> None:
        key = selected_key(self.table)
        if key is None:
            self.window_ref.notify("Select a bank first.")
            return
        conn = self.rows[key]
        self._start(conn, Environment(conn.environment or "sandbox"))

    def _start(self, reconnect: Connection | None, env: Environment) -> None:
        ctx, make = self.window_ref.ctx, plaid.default_client_factory()

        def work(db: Database) -> plaid.LinkStart:
            return plaid.start_link(db, ctx.secrets, make, reconnect)

        self.window_ref.read(
            work, lambda start: LinkDialog(self.window_ref, start, env, reconnect).exec()
        )

    def add_sandbox_bank(self) -> None:
        ctx, make = self.window_ref.ctx, plaid.default_client_factory()

        def work(db: Database) -> None:
            conn = plaid.link_sandbox_test_bank(db, ctx.secrets, make)
            plaid.sync_connection(db, ctx.secrets, make, conn)

        self.window_ref.write(work, "Linked Plaid's Sandbox test bank.")

    # -- automatic sync -------------------------------------------------------
    def _auto_changed(self, on: bool) -> None:
        if not self._syncing:
            self.window_ref.set_auto_sync(on)

    def _tray_changed(self, on: bool) -> None:
        if not self._syncing:
            self.window_ref.set_tray(on)

    def _login_changed(self, on: bool) -> None:
        if self._syncing:
            return
        try:
            autostart.set_enabled(on)
        except OSError as exc:
            QMessageBox.warning(self, "Start at login", str(exc))
            return
        if on and not self.tray.isChecked():
            self.tray.setChecked(True)
        self.window_ref.notify("pyggy will start at login." if on else "Start at login is off.")
