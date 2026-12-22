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
from pyggy.services import housing, plaid, quota
from pyggy.storage.db import Database
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import FRED_KEY, RENTCAST_KEY, TIINGO_KEY
from pyggy.ui import theme
from pyggy.ui.pages.common import fill_table, make_table, selected_key
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, label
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
        self.summary = Summary()
        outer.addWidget(self.summary)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_work = Tile("hero", "Working", lead=True)
        self.t_need = Tile("butter", "Need you")
        self.t_left = Tile("sky", "Bank links left")
        self.t_keys = Tile("mist", "Keys saved")
        for t, stretch in (
            (self.t_work, 13),
            (self.t_need, 10),
            (self.t_left, 10),
            (self.t_keys, 10),
        ):
            tiles.addWidget(t, stretch)
        outer.addLayout(tiles)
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

        market = QGroupBox("Market and housing data (your own keys)")
        mform = QFormLayout(market)
        mform.addRow(
            theme.caption(
                QLabel(
                    "Tiingo (free account): daily prices for your holdings. FRED (free key): the "
                    "weekly 30-year mortgage rate. Both update when you sync. RentCast: home "
                    "listings for the Home tab, used only when you search a town."
                )
            )
        )
        self.tiingo_key = QLineEdit()
        self.fred_key = QLineEdit()
        self.rentcast_key = QLineEdit()
        for edit in (self.tiingo_key, self.fred_key, self.rentcast_key):
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        mform.addRow("T&iingo key", self.tiingo_key)
        mform.addRow("&FRED key", self.fred_key)
        mform.addRow("Rent&Cast key", self.rentcast_key)
        save_market = QPushButton("Save these keys")
        save_market.clicked.connect(self.save_market_keys)
        mform.addRow(save_market)
        self.market_state = theme.caption(QLabel())
        mform.addRow(self.market_state)
        self.rentcast_usage = QLabel()
        self.rentcast_usage.setWordWrap(True)
        mform.addRow(self.rentcast_usage)
        cap_row = QHBoxLayout()
        cap_button = QPushButton("Change RentCast &limit…")
        cap_button.clicked.connect(self.change_cap)
        values_button = QPushButton("&Download home values (Zillow Research)")
        values_button.clicked.connect(self.download_home_values)
        import_values = QPushButton("Import a ZHVI CSV I downloaded…")
        import_values.clicked.connect(self.import_home_values)
        for b in (cap_button, values_button, import_values):
            cap_row.addWidget(b)
        cap_row.addStretch()
        mform.addRow(cap_row)
        self.home_values_state = theme.caption(QLabel())
        mform.addRow(self.home_values_state)
        layout.addWidget(market)

        kept = Card("How keys are kept")
        kept.body.addWidget(
            label(
                "In your computer’s own password store: Keychain on a Mac, Credential Manager on "
                "Windows, Secret Service on Linux. Never in a plain file.\n"
                "Out of exports and logs. Backups include them only if you tick the box.\n"
                "Hidden once saved: you’ll only see the last four characters.",
                wrap=True,
            )
        )
        layout.addWidget(kept)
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
        self._show_market(snapshot)
        self._overview(snapshot)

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

    def _overview(self, snapshot: AppSnapshot) -> None:
        when = fmt.when_short(snapshot.generated_at, snapshot.generated_at, comma=True)
        banks = [r.connection for r in snapshot.connections]
        broken = [c for c in banks if c.status != "ok"]
        names = {
            "Plaid": "plaid-client-id",
            "Tiingo": TIINGO_KEY,
            "FRED": FRED_KEY,
            "RentCast": RENTCAST_KEY,
        }
        try:
            saved = [n for n, k in names.items() if self.window_ref.ctx.secrets.get(k)]
        except Exception:
            saved = []
        working = len(saved) + len(banks) - len(broken)
        if broken:
            c = broken[0]
            last = fmt.when_short(c.last_synced_at, snapshot.generated_at)
            self.summary.setText(
                f"{c.institution} needs you to sign in again, so its balances "
                f"and transactions are from {last}. {working} other "
                "connections are working."
            )
        elif working:
            self.summary.setText(
                f"All {working} connections you use are working. Your keys "
                "are stored only on this computer."
            )
        else:
            self.summary.setText(
                "Nothing connected yet. Every service is optional: files and "
                "typed-in balances work too."
            )
        self.t_work.set(str(working), "services and banks", when)
        self.t_need.set(
            str(len(broken)), "need you to sign in" if broken else "nothing needed", when
        )
        left = plaid.TRIAL_ITEM_LIMIT - snapshot.plaid_items_used
        self.t_left.set(f"{left} of {plaid.TRIAL_ITEM_LIMIT}", "on Plaid’s free plan", when)
        self.t_keys.set(str(len(saved)), "only on this computer", when)

    def _show_keys_state(self) -> None:
        if self.window_ref.ctx.is_demo:
            return
        env = self.current_env()
        try:
            present = plaid.has_keys(self.window_ref.ctx.secrets, env)
        except Exception as exc:  # keychain trouble shouldn't break the page
            self.keys_state.setText(f"Couldn't read the keychain: {exc}")
            return
        secrets = self.window_ref.ctx.secrets
        secret = secrets.get(plaid.SECRET_NAMES[env]) or ""
        client = secrets.get("plaid-client-id") or ""
        self.keys_state.setText(
            f"{env.value.title()} keys saved: client ID •••• {client[-4:]}, secret •••• "
            f"{secret[-4:]}."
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
        """Test the new keys first; if the test fails, the old keys stay (design rule)."""
        env, secrets = self.current_env(), self.window_ref.ctx.secrets
        client_id = self.client_id.text().strip() or (secrets.get("plaid-client-id") or "")
        secret = self.secret.text().strip()
        if not client_id or not secret:
            QMessageBox.warning(self, "Save keys", "Enter both the client ID and the secret.")
            return
        from pyggy.connectors.plaid.client import Credentials

        def work(_db: Database) -> str:
            plaid.test_keys(plaid.default_client_factory(), Credentials(client_id, secret, env))
            plaid.save_keys(secrets, client_id, secret, env)
            return f"Plaid {env.value} keys work and are saved."

        def done(message: str) -> None:
            self.secret.clear()
            self.client_id.clear()
            self._show_keys_state()
            self.window_ref.notify(message)

        self.window_ref.read(work, done)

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

    # -- market and housing data ---------------------------------------------
    def _show_market(self, snapshot: AppSnapshot) -> None:
        market = snapshot.market
        if market is None or self.window_ref.ctx.is_demo:
            return
        secrets = self.window_ref.ctx.secrets
        names = {"Tiingo": TIINGO_KEY, "FRED": FRED_KEY, "RentCast": RENTCAST_KEY}
        try:
            saved = [label for label, key in names.items() if secrets.get(key)]
        except Exception as exc:
            saved = []
            self.market_state.setText(f"Couldn't read the keychain: {exc}")
        now = snapshot.generated_at
        parts = [("Saved keys: " + ", ".join(saved)) if saved else "No keys saved yet."]
        if market.prices_last_date:
            parts.append(f"Latest price: {market.prices_last_date:%b %d, %Y} close")
        if market.mortgage_rate:
            rate = market.mortgage_rate
            parts.append(
                f"30-year rate {rate.percent}% (week of {rate.week:%b %d, %Y}; {rate.source})"
            )
        self.market_state.setText(" · ".join(parts))
        usage = market.rentcast
        text = (
            f"RentCast requests: {usage.used} of {usage.cap} used in the last 31 days "
            "(the free plan allows 50/month; RentCast bills above that, so pyggy stops at "
            "your limit)."
        )
        if usage.next_free_at:
            text += f" Next request available after {fmt.as_of(usage.next_free_at, now)[6:]}."
        self.rentcast_usage.setText(text)
        self.home_values_state.setText(
            f"Home values for {market.home_value_towns} towns · "
            f"{fmt.as_of(market.home_values_fetched_at, now)} · Source: Zillow Research (ZHVI)"
            if market.home_value_towns
            else "No home values downloaded yet."
        )

    def save_market_keys(self) -> None:
        secrets = self.window_ref.ctx.secrets
        changed = []
        for edit, key, service in [
            (self.tiingo_key, TIINGO_KEY, "Tiingo"),
            (self.fred_key, FRED_KEY, "FRED"),
            (self.rentcast_key, RENTCAST_KEY, "RentCast"),
        ]:
            value = edit.text().strip()
            if value:
                secrets.set(key, value)
                edit.clear()
                changed.append(service)
        self.window_ref.notify(
            ("Saved: " + ", ".join(changed) + ".") if changed else "Nothing to save."
        )
        if self.snapshot:
            self._show_market(self.snapshot)

    def change_cap(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        current = (
            self.snapshot.market.rentcast.cap
            if self.snapshot and self.snapshot.market
            else quota.RENTCAST_DEFAULT_CAP
        )
        value, ok = QInputDialog.getInt(
            self, "RentCast limit", "Most requests allowed in any 31 days:", current, 0, 1000
        )
        if not ok or value == current:
            return
        if (
            value > 50
            and QMessageBox.question(
                self,
                "RentCast limit",
                f"{value} is above RentCast's free 50 requests a month. Requests past 50 are "
                "billed by RentCast to your account. Allow up to "
                f"{value} anyway?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.window_ref.write(
            lambda db: quota.set_rentcast_cap(db, value),
            f"RentCast limit set to {value} per 31 days.",
        )

    def _states(self) -> set[str]:
        state = str((self.snapshot.profile if self.snapshot else {}).get("state") or "").upper()
        return {state} if len(state) == 2 else {"NJ"}

    def download_home_values(self) -> None:
        states = self._states()

        def work(db: Database) -> None:
            housing.update_home_values(db, states)

        self.window_ref.write(work, f"Home values downloaded for {', '.join(sorted(states))}.")

    def import_home_values(self) -> None:
        from pathlib import Path

        from PySide6.QtWidgets import QFileDialog

        name, _ = QFileDialog.getOpenFileName(self, "Import Zillow ZHVI CSV", "", "CSV (*.csv)")
        if not name:
            return
        data, states = Path(name).read_bytes(), self._states()
        self.window_ref.write(
            lambda db: housing.import_home_values_file(db, data, states), "Home values imported."
        )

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
