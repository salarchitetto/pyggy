"""Connections: Plaid keys, linking banks (Hosted Link in the browser), sync settings."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from finance_core.models import Owner
from pyggy.connectors.plaid.client import Environment
from pyggy.services import account_types, housing, plaid, quota
from pyggy.storage.db import Database
from pyggy.storage.repos.accounts import Connection
from pyggy.storage.secrets import FRED_KEY, RENTCAST_KEY, TIINGO_KEY
from pyggy.ui import theme
from pyggy.ui.charts import Meter
from pyggy.ui.combo import enum_data
from pyggy.ui.pages.common import fill_table, make_table, selected_key
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot, ConnectionRow

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

POLL_MS = 3000
LINK_TIMEOUT_MS = 30 * 60 * 1000
STATUS_LABELS = {
    "ok": "OK",
    "needs_reauth": "Sign-in needed: click Reconnect",
    "error": "Last sync failed",
    "disconnected": "Link again on this computer",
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
        layout.addWidget(QLabel("Waiting for you to finish in your browser"))
        layout.addWidget(
            theme.caption(
                QLabel("Sign in on your bank’s page there. Pyggy updates when you’re done.")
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
        signed_in = QPushButton("I’ve signed in")
        signed_in.setProperty("kind", "primary")
        signed_in.clicked.connect(self.poll)  # check right away
        row.addWidget(signed_in)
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
                conn = plaid.complete_new_link(
                    db, ctx.secrets, make, status, env, self.start.person
                )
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


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    purpose: str
    tabs: str
    fields: tuple[tuple[str, str], ...]  # (label, keyring name; "" = Plaid secret for env)
    get_text: str
    get_url: str
    steps: tuple[str, ...]
    sends: str
    gets: str
    needs_key: bool = True


SERVICES = (
    Service(
        "plaid",
        "Plaid",
        "Bank balances, cards, loans and purchases",
        "Finances, This month, Where it went, Accounts",
        (("Client ID", "plaid-client-id"), ("Secret", "")),
        "Get free Plaid keys",
        "https://dashboard.plaid.com/signup",
        (
            "Create a Plaid account and ask for the free Trial plan.",
            "Copy the client ID and secret from the Keys page.",
            "Paste both here.",
        ),
        "A sign-in request when you link a bank.",
        "Balances and purchases, read only.",
    ),
    Service(
        "rentcast",
        "RentCast",
        "Homes for sale in the towns you watch",
        "Buy a home",
        (("API key", RENTCAST_KEY),),
        "Get a free RentCast key",
        "https://app.rentcast.io/app/api",
        (
            "Create a RentCast account.",
            "Turn on the free Developer plan. RentCast asks for a card even for the free "
            "plan, but Pyggy never goes past its 50 requests a month: it stops at 40 in any "
            "31 days, and the limit can’t be set above 50, so you’re never charged.",
            "Copy the key from the API page.",
            "Paste it here.",
        ),
        "The towns you search, and your home types, price range and fewest bedrooms.",
        "Addresses, prices and sizes of homes for sale.",
    ),
    Service(
        "zillow",
        "Zillow",
        "Typical home prices by town",
        "Buy a home",
        (),
        "About Zillow’s data",
        "https://www.zillow.com/research/data/",
        ("Nothing to do. Town prices work without a key.",),
        "Nothing about you.",
        "One price file for every town.",
        needs_key=False,
    ),
    Service(
        "tiingo",
        "Fund and stock prices",
        "Daily prices for what you hold (Tiingo)",
        "Investments, Retirement",
        (("API key", TIINGO_KEY),),
        "Get a free Tiingo key",
        "https://www.tiingo.com/account/api/token",
        ("Create a Tiingo account.", "Copy your API token.", "Paste it here."),
        "The tickers of the funds and stocks you hold.",
        "Prices, with the date of each.",
    ),
    Service(
        "fred",
        "Mortgage rates",
        "The weekly 30-year rate (FRED)",
        "Buy a home",
        (("API key", FRED_KEY),),
        "Get a free FRED key",
        "https://fredaccount.stlouisfed.org/apikeys",
        ("Create a FRED account.", "Request an API key.", "Paste it here."),
        "Nothing about you.",
        "The average 30-year mortgage rate, weekly.",
    ),
)
STATE_TEXT = {"ok": "working", "free": "no key needed", "none": "not set up", "bad": "needs you"}
STATE_TAG = {"ok": "good", "free": "quiet", "none": "quiet", "bad": "warn"}


class ConnectionsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.snapshot: AppSnapshot | None = None
        self.rows: dict[str, Connection] = {}
        self.selected = "plaid"
        self.editing = False
        self._syncing = False
        lay = scroll_body(self)
        self.demo_note = label(
            "Sample data: nothing is sent anywhere. Choose “Set up my own” at the top to connect "
            "real services.",
            muted=True,
            wrap=True,
        )
        lay.addWidget(self.demo_note)
        self.summary = Summary()
        lay.addWidget(self.summary)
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
        lay.addLayout(tiles)

        row = QHBoxLayout()
        row.setSpacing(8)
        services = Card("Services")
        self.service_list = QListWidget()
        self.service_list.setObjectName("serviceList")
        self.service_list.setFrameShape(QFrame.Shape.NoFrame)
        self.service_list.currentRowChanged.connect(self._select_row)
        services.body.addWidget(self.service_list)
        services.body.addWidget(
            label(
                "Everything works without connections too. You can import files and type in "
                "prices, balances and homes yourself.",
                muted=True,
                wrap=True,
            )
        )
        row.addWidget(services, 2)

        self.detail = Card("")
        d = self.detail.body
        self.d_purpose = label("", wrap=True)
        self.d_used = label("", muted=True, wrap=True)
        d.addWidget(self.d_purpose)
        d.addWidget(self.d_used)
        self.env = QComboBox()
        self.env.addItem("Sandbox (fake test banks)", Environment.SANDBOX.value)
        self.env.addItem("Production (real banks)", Environment.PRODUCTION.value)
        self.env.currentIndexChanged.connect(self._env_changed)
        self.env_row = QWidget()
        er = QHBoxLayout(self.env_row)
        er.setContentsMargins(0, 6, 0, 0)
        er.addWidget(label("Banks"))
        er.addWidget(self.env)
        er.addStretch()
        d.addWidget(self.env_row)
        # saved key
        self.key_row = QWidget()
        kr = QHBoxLayout(self.key_row)
        kr.setContentsMargins(0, 6, 0, 6)
        self.d_tail = label("")
        kr.addWidget(self.d_tail)
        kr.addStretch()
        kr.addWidget(button("Replace", self._replace))
        kr.addWidget(button("Remove", self._remove))
        d.addWidget(self.key_row)
        # entry form
        self.entry = QWidget()
        form = QFormLayout(self.entry)
        form.setContentsMargins(0, 6, 0, 6)
        self.fields: list[tuple[QLabel, QLineEdit]] = []
        for _ in range(2):
            lbl, edit = QLabel(), QLineEdit()
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(lbl, edit)
            self.fields.append((lbl, edit))
        self.d_error = label("", wrap=True)
        self.d_error.setProperty("tone", "warn")
        form.addRow(self.d_error)
        brow = QHBoxLayout()
        self.save_btn = button("Test and save", self._save, kind="primary")
        self.cancel_btn = button("Cancel", self._cancel)
        brow.addWidget(self.save_btn)
        brow.addWidget(self.cancel_btn)
        brow.addStretch()
        form.addRow(brow)
        d.addWidget(self.entry)
        self.d_get = QLabel()
        self.d_get.setOpenExternalLinks(True)
        self.d_get.setWordWrap(True)
        d.addWidget(self.d_get)
        # usage
        self.usage_title = label("")
        self.usage_meter = Meter()
        self.usage_meter.setFixedHeight(20)
        self.usage_meter.setMinimumWidth(200)
        self.usage_meter.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.usage_note = label("", muted=True, wrap=True)
        for w in (self.usage_title, self.usage_meter, self.usage_note):
            d.addWidget(w)
        # sends / gets / last used
        grid = QGridLayout()
        grid.setContentsMargins(0, 8, 0, 0)
        self.d_sends, self.d_gets, self.d_last = (
            label("", wrap=True),
            label("", wrap=True),
            label(""),
        )
        for c, (title, value) in enumerate(
            (("It sends", self.d_sends), ("It gets back", self.d_gets), ("Last used", self.d_last))
        ):
            grid.addWidget(label(title, muted=True), 0, c)
            grid.addWidget(value, 1, c, Qt.AlignmentFlag.AlignTop)
        d.addLayout(grid)
        # service-specific extras
        self.plaid_extra = QWidget()
        pe = QVBoxLayout(self.plaid_extra)
        pe.setContentsMargins(0, 10, 0, 0)
        pe.addWidget(label("People", muted=True))
        self.people_rows = QVBoxLayout()
        pe.addLayout(self.people_rows)
        people_bar = QHBoxLayout()
        self.add_person_button = button("Add another person…", self._add_person)
        self.remove_person_button = button("Remove the second person…", self._remove_person)
        people_bar.addWidget(self.add_person_button)
        people_bar.addWidget(self.remove_person_button)
        people_bar.addStretch()
        pe.addLayout(people_bar)
        pe.addWidget(label("Linked banks", muted=True))
        bar = QHBoxLayout()
        self.link_button = button("Link a bank…", self.link_bank, kind="primary")
        self.sandbox_button = button("Add Sandbox test bank", self.add_sandbox_bank)
        bar.addWidget(self.link_button)
        bar.addWidget(self.sandbox_button)
        bar.addWidget(button("Reconnect…", self.reconnect_bank))
        bar.addStretch()
        pe.addLayout(bar)
        self.whose_note = label(
            "Linked one of your partner’s banks with your keys? Choose whose it is under "
            "Whose. Every tab and each person’s view follow it.",
            muted=True,
            wrap=True,
        )
        pe.addWidget(self.whose_note)
        self.table = make_table(["Bank", "Whose", "Banks", "Accounts", "Status", "Last synced"])
        self.table.verticalHeader().setDefaultSectionSize(32)  # room for the Whose menus
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 150)  # menus don't size their column by themselves
        pe.addWidget(self.table)
        d.addWidget(self.plaid_extra)
        self.rent_extra = QWidget()
        re_ = QHBoxLayout(self.rent_extra)
        re_.setContentsMargins(0, 10, 0, 0)
        re_.addWidget(button("Change the limit…", self.change_cap))
        re_.addStretch()
        d.addWidget(self.rent_extra)
        self.zillow_extra = QWidget()
        ze = QHBoxLayout(self.zillow_extra)
        ze.setContentsMargins(0, 10, 0, 0)
        ze.addWidget(button("Download town prices", self.download_home_values))
        ze.addWidget(button("Import a file I downloaded…", self.import_home_values))
        ze.addStretch()
        d.addWidget(self.zillow_extra)
        row.addWidget(self.detail, 3)
        lay.addLayout(row)

        kept = Card("How keys are kept")
        krow = QHBoxLayout()
        for title, text in (
            (
                "In your computer’s own password store",
                "Secret Service on Linux, Keychain on a "
                "Mac, Credential Manager on Windows. Never in a plain file.",
            ),
            (
                "Out of backups, exports and logs",
                "They never leave this computer. On a new computer, you paste them again.",
            ),
            ("Hidden once saved", "You’ll only see the last four characters."),
        ):
            col = QVBoxLayout()
            col.addWidget(label(title))
            col.addWidget(label(text, muted=True, wrap=True))
            col.addStretch()
            krow.addLayout(col, 1)
        kept.body.addLayout(krow)
        kept.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay.addWidget(kept)
        lay.addStretch()
        for svc in SERVICES:
            self.service_list.addItem(QListWidgetItem(svc.name))
        self.service_list.setCurrentRow(0)
        self.service_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._fit_list()

    # -- state ------------------------------------------------------------------
    def current_env(self) -> Environment:
        return Environment(str(self.env.currentData()))

    def _secret(self, name: str) -> str:
        try:
            return self.window_ref.ctx.secrets.get(name) or ""
        except Exception:  # keychain trouble shouldn't break the page
            return ""

    def _key_name(self, field_name: str) -> str:
        return field_name or plaid.SECRET_NAMES[self.current_env()]

    def _state(self, svc: Service) -> str:
        if not svc.needs_key:
            return "free"
        if self.window_ref.ctx.is_demo:
            return "none"
        if not all(self._secret(self._key_name(f)) for _l, f in svc.fields):
            return "none"
        if (
            svc.id == "plaid"
            and self.snapshot
            and any(r.connection.status == "needs_reauth" for r in self.snapshot.connections)
        ):
            return "bad"
        return "ok"

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot = snapshot
        self.demo_note.setVisible(self.window_ref.ctx.is_demo)
        self._syncing = True
        self.env.setCurrentIndex(max(0, self.env.findData(snapshot.plaid_environment)))
        self._syncing = False
        self.rows = {r.connection.id: r.connection for r in snapshot.connections}
        seen = Counter(r.connection.institution for r in snapshot.connections)
        rows = [
            [
                r.bank_label(seen[r.connection.institution] > 1),
                "",
                (r.connection.environment or "").title(),
                str(r.account_count),
                STATUS_LABELS.get(r.connection.status, r.connection.status),
                fmt.when_short(r.connection.last_synced_at, snapshot.generated_at),
            ]
            for r in snapshot.connections
        ]
        fill_table(self.table, rows, keys=list(self.rows))
        self._fill_whose(snapshot)
        self.table.setVisible(bool(rows))
        self._overview(snapshot)
        self._render_list()
        self._render_detail()

    def _fill_whose(self, snapshot: AppSnapshot) -> None:
        """A "Whose" menu on each bank, and its accounts on hover (two sign-ins at the same
        bank look alike otherwise)."""
        two = snapshot.has_partner
        self.table.setColumnHidden(1, not two)
        self.whose_note.setVisible(two and bool(snapshot.connections))
        names = fmt.first_names(snapshot.profile)
        for r, row in enumerate(snapshot.connections):
            item = self.table.item(r, 0)
            if item is not None and row.account_names:
                item.setToolTip("\n".join(row.account_names))
            if not two:
                self.table.removeCellWidget(r, 1)
                continue
            self.table.setCellWidget(r, 1, self._whose_combo(row, names))

    def _whose_combo(self, row: ConnectionRow, names: dict[int, str]) -> QComboBox:
        combo = QComboBox()
        institution = row.connection.institution or "this bank"
        combo.setAccessibleName(f"Whose {institution} is")
        current = account_types.bank_owner(row.owners)
        if current is None and row.owners:
            combo.addItem("Mixed", None)
        for owner, text in (
            (Owner.PERSON_1, names[1]),
            (Owner.PERSON_2, names[2]),
            (Owner.JOINT, "Joint"),
        ):
            combo.addItem(text, owner)
        combo.setCurrentIndex(max(0, combo.findData(current)) if current else 0)
        combo.setEnabled(bool(row.owners))
        tip = "\n".join(row.account_names)
        if current is None and row.owners:
            tip += "\n\nThese accounts belong to different people. Set each one on Accounts."
        combo.setToolTip(tip)
        combo.currentIndexChanged.connect(
            lambda _i, c=combo, rw=row: self._set_whose(rw, enum_data(c, Owner))
        )
        return combo

    def _set_whose(self, row: ConnectionRow, owner: Owner | None) -> None:
        if owner is None or self.snapshot is None:
            return
        names = fmt.first_names(self.snapshot.profile)
        who = {Owner.PERSON_1: names[1], Owner.PERSON_2: names[2]}.get(owner)
        institution = row.connection.institution or "This bank"
        count = sum(1 for o in row.owners if o is not Owner.SOMEONE_ELSE)
        if account_types.bank_owner(row.owners) is None and len(set(row.owners)) > 1:
            box = QMessageBox(self)
            box.setWindowTitle("Set the whole bank?")
            box.setText(
                f"The accounts at {institution} belong to different people now. Make all "
                f"{count} {'joint' if who is None else who + '’s'}? To set them one at a "
                "time, use Accounts instead."
            )
            box.setStandardButtons(
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
            )
            if box.exec() != QMessageBox.StandardButton.Yes:
                self._fill_whose(self.snapshot)  # back to "Mixed"
                return
        cid = row.connection.id
        plural = "account" if count == 1 else "accounts"
        whose = "joint" if who is None else f"{who}’s"
        self.window_ref.write(
            lambda db: account_types.set_bank_owner(db, cid, owner),
            f"{institution} is now {whose} ({count} {plural}). Every tab follows it.",
        )

    def _render_list(self) -> None:
        for i, svc in enumerate(SERVICES):
            st = self._state(svc)
            self.service_list.item(i).setText(f"{svc.name}  ·  {STATE_TEXT[st]}\n{svc.purpose}")
        self._fit_list()

    def _fit_list(self) -> None:
        rows = sum(self.service_list.sizeHintForRow(i) for i in range(len(SERVICES)))
        self.service_list.setFixedHeight(rows + 4)

    def _select_row(self, row: int) -> None:
        if 0 <= row < len(SERVICES):
            self.selected = SERVICES[row].id
            self.editing = False
            self._render_detail()

    def _render_detail(self) -> None:
        svc = next(x for x in SERVICES if x.id == self.selected)
        st = self._state(svc)
        demo = self.window_ref.ctx.is_demo
        self.detail.set_title(f"{svc.name}  ·  {STATE_TEXT[st]}")
        self.d_purpose.setText(svc.purpose)
        self.d_used.setText(f"Used by {svc.tabs}.")
        show_entry = svc.needs_key and not demo and (st == "none" or self.editing)
        self.key_row.setVisible(svc.needs_key and st in ("ok", "bad") and not show_entry)
        if svc.needs_key and svc.fields:
            tails = [self._secret(self._key_name(f))[-4:] for _l, f in svc.fields]
            self.d_tail.setText(
                "   ".join(
                    f"{lbl}: •••• {t}" for (lbl, _f), t in zip(svc.fields, tails, strict=True)
                )
            )
        self.entry.setVisible(show_entry)
        is_plaid = svc.id == "plaid"
        self.env_row.setVisible(is_plaid and not demo)
        for i, (lbl, edit) in enumerate(self.fields):
            has = i < len(svc.fields)
            lbl.setVisible(has)
            edit.setVisible(has)
            if has:
                lbl.setText(svc.fields[i][0])
        self.save_btn.setText("Test and save" if is_plaid else "Save")
        self.cancel_btn.setVisible(self.editing)
        steps = "".join(f"<li>{x}</li>" for x in svc.steps)
        self.d_get.setText(
            f"<a href='{svc.get_url}'>{svc.get_text}</a><ol>{steps}</ol>"
            if show_entry or not svc.needs_key
            else ""
        )
        self.d_sends.setText(svc.sends)
        self.d_gets.setText(svc.gets)
        self.d_last.setText(self._last_used(svc))
        self._render_usage(svc)
        self.plaid_extra.setVisible(is_plaid and not demo)
        if is_plaid and not demo:
            self._render_people()
        self.sandbox_button.setVisible(self.current_env() is Environment.SANDBOX)
        self.link_button.setEnabled(st in ("ok", "bad"))
        self.rent_extra.setVisible(svc.id == "rentcast" and not demo)
        self.zillow_extra.setVisible(svc.id == "zillow" and not demo)

    def _last_used(self, svc: Service) -> str:
        s = self.snapshot
        if s is None:
            return "–"
        now, m = s.generated_at, s.market
        if svc.id == "plaid":
            last = max(
                (r.connection.last_synced_at for r in s.connections if r.connection.last_synced_at),
                default=None,
            )
            return fmt.when_short(last, now) if last else "–"
        if svc.id == "zillow" and m and m.home_values_fetched_at:
            return fmt.when_short(m.home_values_fetched_at, now)
        if svc.id == "tiingo" and m and m.prices_last_date:
            return f"{m.prices_last_date:%b %d} close"
        if svc.id == "fred" and m and m.mortgage_rate:
            return f"week of {m.mortgage_rate.week:%b %d}: {m.mortgage_rate.percent}%"
        if svc.id == "rentcast" and m and m.rentcast.used:
            return f"{m.rentcast.used} of {m.rentcast.cap} lookups in the last 31 days"
        if svc.needs_key and svc.fields and self._secret(svc.fields[0][1]):
            if svc.id == "rentcast":
                return "Not yet. Only when you look for homes on Buy a home."
            return "Not yet. Press Sync now to fetch it."
        return "–"

    def _render_usage(self, svc: Service) -> None:
        s = self.snapshot
        title, share, note = "", None, ""
        if svc.id == "plaid" and s is not None:
            used = s.plaid_items_used
            title = f"{used} of {plaid.TRIAL_ITEM_LIMIT} free bank links used"
            share = used / plaid.TRIAL_ITEM_LIMIT
            note = (
                "A link you remove still counts toward the 10. Reconnect fixes a broken one "
                "for free."
            )
        elif svc.id == "rentcast" and s is not None and s.market is not None:
            u = s.market.rentcast
            title = f"{u.used} of {u.cap} requests in the last 31 days"
            share = u.used / u.cap if u.cap else 1.0
            note = (
                "RentCast’s free plan allows 50 a month and charges the card on file past "
                "that. Pyggy counts before every request and stops at your limit, which can’t "
                "go above 50, so the free plan is never charged."
            )
            if u.next_free_at:
                note += f" Next one free after {fmt.when_short(u.next_free_at, s.generated_at)}."
        elif svc.id == "zillow" and s is not None and s.market is not None:
            n = s.market.home_value_towns
            title = f"Prices for {n} towns" if n else "No town prices downloaded yet"
            note = (
                "The town price file is free to download, once a month. Zillow is credited "
                "wherever it’s used."
            )
        self.usage_title.setText(title)
        self.usage_title.setVisible(bool(title))
        self.usage_meter.setVisible(share is not None)
        if share is not None:
            self.usage_meter.set_values(min(1.0, share), -1.0, share >= 1, False)
        self.usage_note.setText(note)
        self.usage_note.setVisible(bool(note))

    def _overview(self, snapshot: AppSnapshot) -> None:
        when = fmt.when_short(snapshot.generated_at, snapshot.generated_at, comma=True)
        states = {svc.id: self._state(svc) for svc in SERVICES}
        working = [svc for svc in SERVICES if states[svc.id] in ("ok", "free")]
        broken = [
            c.connection for c in snapshot.connections if c.connection.status == "needs_reauth"
        ]
        keys = sum(1 for svc in SERVICES if svc.needs_key and states[svc.id] in ("ok", "bad"))
        if broken:
            c = broken[0]
            last = fmt.when_short(c.last_synced_at, snapshot.generated_at)
            self.summary.setText(
                f"{c.institution} needs you to sign in again, so its balances "
                f"and purchases are from {last}. {len(working)} other services "
                "are working."
            )
        elif keys:
            self.summary.setText(
                f"All {len(working)} services you use are working. Your keys "
                "are stored only on this computer."
            )
        else:
            self.summary.setText(
                "Nothing connected yet. Every service is optional: files and "
                "typed-in balances work too."
            )
        self.t_work.set(str(len(working)), "service" if len(working) == 1 else "services", when)
        self.t_need.set(
            str(len(broken)), "need you to sign in" if broken else "nothing needed", when
        )
        left = plaid.TRIAL_ITEM_LIMIT - snapshot.plaid_items_used
        self.t_left.set(f"{left} of {plaid.TRIAL_ITEM_LIMIT}", "on Plaid’s free plan", when)
        self.t_keys.set(str(keys), "only on this computer", when)

    # -- keys -------------------------------------------------------------------
    def _replace(self) -> None:
        self.editing = True
        self._render_detail()

    def _cancel(self) -> None:
        self.editing = False
        for _l, e in self.fields:
            e.clear()
        self.d_error.setText("")
        self._render_detail()

    def _remove(self) -> None:
        svc = next(x for x in SERVICES if x.id == self.selected)
        if (
            QMessageBox.question(
                self,
                f"Remove {svc.name}",
                f"Remove the {svc.name} key from this computer? "
                f"{svc.tabs} will stop updating from it.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        for _l, f in svc.fields:
            if f != "plaid-client-id":
                self.window_ref.ctx.secrets.delete(self._key_name(f))
        self.window_ref.notify(f"Removed the {svc.name} key.")
        if self.snapshot:
            self.show_snapshot(self.snapshot, self.window_ref.ui_state)

    def _save(self) -> None:
        svc = next(x for x in SERVICES if x.id == self.selected)
        values = [e.text().strip() for _l, e in self.fields[: len(svc.fields)]]
        if not all(values):
            self.d_error.setText("Fill in every box first.")
            return
        if svc.id == "plaid":
            self._save_plaid(values[0], values[1])
            return
        self.window_ref.ctx.secrets.set(svc.fields[0][1], values[0])
        if svc.id == "rentcast":
            self._saved(
                "RentCast key saved. Pyggy uses it only when you look for homes on Buy a home."
            )
            return
        what = {"fred": "mortgage rates", "tiingo": "prices"}.get(svc.id, "its data")
        self._saved(f"{svc.name} key saved. Getting {what} now…")
        self.window_ref.refresh(sync=True)  # don't wait up to 6 hours for the next sync

    def _saved(self, message: str) -> None:
        for _l, e in self.fields:
            e.clear()
        self.editing = False
        self.d_error.setText("")
        self.window_ref.notify(message)
        if self.snapshot:
            self.show_snapshot(self.snapshot, self.window_ref.ui_state)

    def _save_plaid(self, client_id: str, secret: str) -> None:
        """Test the new keys first; if the test fails, the old keys stay (design rule)."""
        from pyggy.connectors.plaid.client import Credentials

        env, secrets = self.current_env(), self.window_ref.ctx.secrets

        def work(_db: Database) -> str:
            try:
                plaid.test_keys(plaid.default_client_factory(), Credentials(client_id, secret, env))
            except Exception:
                return ""
            plaid.save_keys(secrets, client_id, secret, env)
            return f"Plaid {env.value} keys work and are saved."

        def done(message: str) -> None:
            if not message:
                self.d_error.setText(
                    "▲ Plaid didn’t accept these keys. Check for missing "
                    "characters, then paste them again."
                )
                return
            self._saved(message)

        self.window_ref.read(work, done)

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

    def _people_names(self) -> dict[int, str]:
        s = self.snapshot
        names = fmt.first_names(s.profile if s else {})
        with_keys = plaid.people_with_keys(self.window_ref.ctx.secrets, self.current_env())
        return {p: names[p] for p in with_keys}

    def _render_people(self) -> None:
        while self.people_rows.count():
            item = self.people_rows.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.deleteLater()
        s = self.snapshot
        if s is None:
            return
        names = fmt.first_names(s.profile)
        secrets, env = self.window_ref.ctx.secrets, self.current_env()
        two = plaid.has_keys(secrets, env, 2)
        for p in (1, 2) if two else (1,):
            used = s.links_by_person.get(p, 0)
            keys = "keys saved" if plaid.has_keys(secrets, env, p) else "no keys yet"
            self.people_rows.addWidget(
                label(f"{names[p]} · {keys} · {used} of {plaid.TRIAL_ITEM_LIMIT} free links used")
            )
        if not two and s.household_two:
            self.people_rows.addWidget(
                label(
                    f"{names[2]} · uses {names[1]}’s keys · choose whose each bank is below",
                    muted=True,
                )
            )
        self.add_person_button.setVisible(not two)
        self.remove_person_button.setVisible(two)
        self.remove_person_button.setText(f"Remove {names[2]}…")

    def _add_person(self) -> None:
        from pyggy.ui.people_dialog import AddPersonDialog

        def added(_name: str) -> None:
            # someone who already finished setup: only keys, link, check, joint, partner page
            if self.window_ref.pref_bool("first_run_done", False):
                self.window_ref.show_setup("second")

        AddPersonDialog(self.window_ref, self.current_env(), added).exec()

    def _remove_person(self) -> None:
        from pyggy.services import people as people_service

        s = self.snapshot
        name = fmt.first_names(s.profile if s else {})[2]
        box = QMessageBox(self)
        box.setWindowTitle(f"Remove {name}")
        box.setText(
            f"{name}’s Plaid keys and bank sign-ins will be deleted from this computer. "
            f"Keep {name}’s history (balances and purchases so far), or delete it too?"
        )
        keep = box.addButton("Keep the history", QMessageBox.ButtonRole.AcceptRole)
        delete = box.addButton("Delete the history", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() not in (keep, delete):
            return
        keep_history = box.clickedButton() is keep
        secrets = self.window_ref.ctx.secrets
        self.window_ref.write(
            lambda db: people_service.remove_person(db, secrets, 2, keep_history),
            f"Removed {name}’s keys and sign-ins"
            + (", and kept the history." if keep_history else ", and deleted the history."),
        )

    def _start(self, reconnect: Connection | None, env: Environment) -> None:
        ctx, make = self.window_ref.ctx, plaid.default_client_factory()
        person = 1
        if reconnect is None:
            from pyggy.ui.people_dialog import pick_person

            picked = pick_person(self.window_ref, self._people_names())
            if picked is None:
                return
            person = picked
            conns = [r.connection for r in (self.snapshot.connections if self.snapshot else ())]
            warning = plaid.relink_warning(conns, person, env)
            if warning and (
                QMessageBox.question(self, "Link another bank?", warning + "\n\nLink a new bank?")
                != QMessageBox.StandardButton.Yes
            ):
                return

        def work(db: Database) -> plaid.LinkStart:
            return plaid.start_link(db, ctx.secrets, make, reconnect, person)

        self.window_ref.read(
            work, lambda start: LinkDialog(self.window_ref, start, env, reconnect).exec()
        )

    def add_sandbox_bank(self) -> None:
        from pyggy.ui.people_dialog import pick_person

        ctx, make = self.window_ref.ctx, plaid.default_client_factory()
        person = pick_person(self.window_ref, self._people_names())
        if person is None:
            return

        def work(db: Database) -> None:
            conn = plaid.link_sandbox_test_bank(db, ctx.secrets, make, person)
            plaid.sync_connection(db, ctx.secrets, make, conn)

        self.window_ref.write(work, "Linked Plaid's Sandbox test bank.")

    def change_cap(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        current = (
            self.snapshot.market.rentcast.cap
            if self.snapshot and self.snapshot.market
            else quota.RENTCAST_DEFAULT_CAP
        )
        value, ok = QInputDialog.getInt(
            self,
            "RentCast limit",
            f"Most requests allowed in any 31 days (up to {quota.RENTCAST_FREE}, RentCast’s free "
            "plan, so you’re never charged):",
            current,
            0,
            quota.RENTCAST_FREE,
        )
        if not ok or value == current:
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
