"""Accounts: balances with their as-of times, manual accounts, net-worth history import."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from finance_core.models import Account, AccountType, Owner
from pyggy.importers.networth_sheet import SheetFormatError, parse_file
from pyggy.services.manual import create_manual_account, record_value
from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import planning
from pyggy.ui import theme
from pyggy.ui.combo import enum_data
from pyggy.ui.dialogs import ManualAccountDialog, ask_text
from pyggy.ui.pages.common import METER_ROLE, MeterDelegate, make_table, selected_key
from pyggy.ui.pages.investing import _fit, _item
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Card, Summary, Tile, button, label
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.account_types import type_label
from pyggy.viewmodels.snapshot import AccountRow, AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


NEW_ACCOUNT = "__new__"  # the import menu's "A new account…"

GROUPS = (
    ("Retirement", ("retirement", "hsa")),
    ("Taxable investments", ("brokerage",)),
    ("Savings", ("savings",)),
    ("Checking", ("checking",)),
    ("Home, car and other", ("property", "vehicle", "other_asset")),
)


class AccountsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.rows: dict[str, AccountRow] = {}
        self.snapshot_ref: AppSnapshot | None = None
        lay = scroll_body(self)
        self.summary = Summary()
        lay.addWidget(self.summary)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self.t_nw = Tile("hero", "Net worth", lead=True)
        self.t_own = Tile("butter", "You own")
        self.t_owe = Tile("sky", "You owe")
        self.t_sync = Tile("mist", "Last synced")
        for t, stretch in ((self.t_nw, 13), (self.t_own, 10), (self.t_owe, 10), (self.t_sync, 10)):
            tiles.addWidget(t, stretch)
        lay.addLayout(tiles)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.held = Card("Where it’s held")
        self.held_table = make_table(["", "Value", "Share"])
        self.held_table.setItemDelegateForColumn(2, MeterDelegate(self.held_table))
        self.held.body.addWidget(self.held_table)
        self.list_card = Card("Accounts")
        for text, slot in [
            ("What each one is…", self.edit_answers),
            ("Add by hand", self.add_manual),
            ("Import transactions…", self.import_transactions),
            ("Link an account", lambda: window.go_to("connections")),
        ]:
            self.list_card.add_header_widget(
                button(text, slot, kind="primary" if text == "Link an account" else None)
            )
        # less common actions for the selected account, so the header fits narrow windows
        from PySide6.QtWidgets import QMenu, QToolButton

        more = QToolButton()
        more.setText("More ▾")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        for text, slot in [
            ("Update value…", self.update_value),
            ("Add an older balance…", self.add_older_balance),
            ("Count in net worth (on or off)", self.toggle_net_worth),
            ("Archive", self.archive),
            ("Import net-worth history…", self.import_history),
        ]:
            menu.addAction(text, slot)
        more.setMenu(menu)
        self.list_card.add_header_widget(more)
        from pyggy.ui.account_questions import AnswerTable

        self.new_card = Card("What are these accounts, and whose?")
        self.new_lead = label("", muted=True, wrap=True)
        self.new_card.body.addWidget(self.new_lead)
        self.new_table = AnswerTable(show_total=False)
        self.new_card.body.addWidget(self.new_table)
        save_row = QHBoxLayout()
        save_row.addStretch()
        self.new_save = button("Save", self.save_new, kind="primary")
        save_row.addWidget(self.new_save)
        self.new_card.body.addLayout(save_row)
        self.new_table.changed.connect(self._new_changed)
        self.new_card.hide()
        self.joint_card = Card("Is this the same account?")
        self.joint_rows = QVBoxLayout()
        self.joint_card.body.addWidget(
            label(
                "Both of you linked what looks like the same account. Endings aren’t unique, "
                "so Pyggy asks. Until you answer, one copy counts and the other waits.",
                muted=True,
                wrap=True,
            )
        )
        self.joint_card.body.addLayout(self.joint_rows)
        self.joint_card.hide()
        self.table = make_table(
            ["Account", "Where", "Type", "Source", "Goes back to", "As of", "Status", "Balance"]
        )
        self.list_card.body.addWidget(self.table)
        row.addWidget(self.held, 2)
        row.addWidget(self.list_card, 5)
        lay.addWidget(self.new_card)
        lay.addWidget(self.joint_card)
        lay.addLayout(row)
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.syncs = Card("Recent syncs")
        self.sync_table = make_table(["When", "What came in", "Result"])
        self.syncs.body.addWidget(self.sync_table)
        self.data_card = Card("Your data")
        self.data_text = label("", wrap=True)
        self.data_card.body.addWidget(self.data_text)
        self.data_card.add_header_widget(button("Back up now", lambda: window.go_to("settings")))
        bottom.addWidget(self.syncs, 3)
        bottom.addWidget(self.data_card, 2)
        lay.addLayout(bottom)
        lay.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.snapshot_ref = snapshot
        self._render_joint(snapshot)
        self._render_new(snapshot, ui.hide_amounts)
        hide = ui.hide_amounts
        now = snapshot.generated_at
        nw = snapshot.net_worth
        self.rows = {r.account.id: r for r in snapshot.accounts}
        stale = [
            r
            for r in snapshot.accounts
            if r.balance_as_of is not None and (now - r.balance_as_of).days > 7
        ]
        problem = [
            c.connection.institution for c in snapshot.connections if c.connection.status != "ok"
        ]
        if problem:
            line = (
                f"{len(problem)} of {len(snapshot.connections)} connections need attention, "
                f"starting with {problem[0]}."
            )
        else:
            line = f"All {len(snapshot.accounts)} accounts are up to date."
        if stale:
            s0 = stale[0]
            line += (
                f" The {s0.account.name} balance is from {fmt.when_short(s0.balance_as_of, now)}."
            )
        self.summary.setText(line)
        newest = max((ln.snapshot.as_of for ln in nw.lines), default=None)
        self.t_nw.set(
            fmt.money(nw.total, hidden=hide),
            "what you own, less what you owe",
            fmt.date_range_text(nw.provenance.as_of, newest, now),
            hidden=hide,
        )
        owned = [ln for ln in nw.lines if not ln.account.is_liability]
        owed = [ln for ln in nw.lines if ln.account.is_liability]
        self.t_own.set(
            fmt.money(nw.assets, hidden=hide),
            f"{len(owned)} accounts",
            fmt.when_short(newest, now, comma=True),
            hidden=hide,
        )
        self.t_owe.set(
            fmt.money(nw.liabilities, hidden=hide),
            ", ".join(ln.account.name for ln in owed[:2]) or "nothing owed",
            fmt.when_short(newest, now, comma=True),
            hidden=hide,
        )
        last = snapshot.last_sync
        self.t_sync.set(
            fmt.clock(last) if last else "–",
            "sample data" if snapshot.mode == "demo" else "every 6 hours while Pyggy is open",
            fmt.when_short(last, now, comma=True) if last else "",
        )
        total = nw.assets or Decimal(1)
        held = []
        for name, types in GROUPS:
            value = sum(
                (ln.snapshot.current for ln in owned if ln.account.type.value in types), Decimal(0)
            )
            if value:
                held.append((name, value, value / total))
        held.sort(key=lambda h: h[1], reverse=True)
        held.append(("You owe", nw.liabilities, Decimal(0)))
        self.held_table.setRowCount(len(held))
        for r, (name, value, share) in enumerate(held):
            meter = QTableWidgetItem(f"{share:.0%}" if share else "")
            meter.setData(METER_ROLE, (float(share), hide)) if share else None
            for c, item in enumerate(
                [_item(name, False), _item(fmt.money(value, hidden=hide)), meter]
            ):
                self.held_table.setItem(r, c, item)
        _fit(self.held_table, len(held), fixed={2: 90})
        rows = list(snapshot.accounts)
        counted_ids = {r.account.id for r in rows}
        rows += [
            AccountRow(r.account, type_label(r.account), r.balance, None, False)
            for r in snapshot.answer_rows
            if r.account.id not in counted_ids
        ]
        self.rows = {r.account.id: r for r in rows}
        self.table.setRowCount(len(rows))
        statuses = {c.connection.id: c.connection.status for c in snapshot.connections}
        for r, a in enumerate(rows):
            acct = a.account
            source = (
                "by hand" if acct.is_manual else ("sample" if snapshot.mode == "demo" else "linked")
            )
            stale_row = a.balance_as_of is not None and (now - a.balance_as_of).days > 7
            status = "monthly" if stale_row else "up to date"
            if not acct.include_in_net_worth:
                status = "not in net worth"
            balance = a.balance if a.balance is not None else None
            if balance is not None and acct.is_liability:
                balance = -balance
            if acct.id in snapshot.left_out:
                status = {
                    "waiting": "waiting: is this joint?",
                    "joint": "joint, counted once",
                    "type": "not counted: say what it is",
                    "someone_else": "not counted: someone else’s",
                }.get(snapshot.left_out[acct.id], "not counted")
            cells = [
                _item(snapshot.mark(acct) + acct.name, False),
                _item(acct.institution, False, True),
                _item(a.type_label, False),
                _item(source, False, True),
                _goes_back(snapshot.goes_back_to.get(acct.id)),
                _item(fmt.when_short(a.balance_as_of, now), False, True),
                _item(status, False, True),
                _item(fmt.thousands_cents(balance, hidden=hide) if balance is not None else "–"),
            ]
            cells[0].setData(Qt.ItemDataRole.UserRole, acct.id)
            for c, item in enumerate(cells):
                self.table.setItem(r, c, item)
        _fit(self.table, len(rows))
        del statuses
        runs = list(snapshot.sync_runs)
        self.sync_table.setRowCount(len(runs))
        for r, run in enumerate(runs):
            from datetime import datetime as _dt

            when = fmt.when_short(_dt.fromisoformat(run.started_at), now, comma=True)
            for c, text in enumerate([when, run.message or run.connector, run.status]):
                self.sync_table.setItem(r, c, _item(text, False, c == 2))
        _fit(self.sync_table, len(runs), stretch=1)
        self.syncs.setVisible(bool(runs))
        backup = snapshot.last_backup or "never"
        self.data_text.setText(
            "Stored: on this computer only, encrypted\n"
            "Bank passwords: never seen by Pyggy\n"
            f"Last backup: {backup}"
        )

    def _selected(self) -> Account | None:
        key = selected_key(self.table)
        if key is None:
            self.window_ref.notify("Select an account first.")
            return None
        return self.rows[key].account

    def _new_account_dialog(self, for_import: bool = False) -> ManualAccountDialog:
        snap = self.snapshot_ref
        return ManualAccountDialog(
            self,
            profile=snap.profile if snap else {},
            two=bool(snap and snap.has_partner),
            for_import=for_import,
        )

    def add_manual(self) -> None:
        dialog = self._new_account_dialog()
        if not dialog.exec():
            return
        name, kind = dialog.name.text(), dialog.kind
        owner = enum_data(dialog.owner, Owner) or Owner.PERSON_1
        value, include = dialog.amount(), dialog.include.isChecked()
        if value is None or kind is None:
            return

        def work(db: Database) -> None:
            create_manual_account(
                db,
                name,
                AccountType.OTHER_ASSET,
                value,
                kind=kind,
                owner=owner,
                include_in_net_worth=include,
            )

        self.window_ref.write(work, f"Added {name}.")

    # -- what each account is, and whose ---------------------------------------------------
    def _render_new(self, snapshot: AppSnapshot, hide: bool) -> None:
        rows = list(snapshot.account_questions)
        self.new_card.setVisible(bool(rows))
        if not rows:
            return
        new = sum(1 for r in rows if r.reason == "new")
        parts = []
        if new:
            parts.append(
                f"{new} new account{'s' if new != 1 else ''} came in. Pyggy filled in what "
                "the bank said: choose the rest, and say whose each one is."
            )
        if any(r.reason == "unsure" for r in rows):
            parts.append("You weren’t sure about some: they aren’t counted until you choose.")
        if any(r.reason == "changed" for r in rows):
            parts.append(
                "A bank now calls one something else. Your choice stays until you change it."
            )
        self.new_lead.setText(" ".join(parts))
        self.new_table.set_rows(rows, snapshot.profile, snapshot.has_partner, hidden=hide)
        self._new_changed()

    def _new_changed(self) -> None:
        self.new_save.setEnabled(bool(self.new_table.answers()))

    def save_new(self) -> None:
        """Save the rows that have an answer; any still on "Choose a type" stay asked."""
        from pyggy.services import account_types

        answers = self.new_table.answers()
        if not answers:
            return
        self.new_table.touched.clear()  # saved: the next refresh shows what's stored
        self.window_ref.write(
            lambda db: account_types.answer_all(db, answers),
            f"Saved {len(answers)} account{'s' if len(answers) != 1 else ''}.",
        )

    def edit_answers(self) -> None:
        """Change what any account is, or whose, with the same menus as setup."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QScrollArea

        from pyggy.services import account_types
        from pyggy.services import property as property_service
        from pyggy.ui.account_questions import AnswerTable

        snap = self.snapshot_ref
        if snap is None or not snap.answer_rows:
            self.window_ref.notify("No accounts yet.")
            return
        dlg = QDialog(self)
        dlg.setObjectName("answersDialog")
        dlg.setWindowTitle("What each account is, and whose")
        dlg.resize(980, 620)
        outer = QVBoxLayout(dlg)
        outer.addWidget(
            label(
                "Your choice always wins: syncing never changes it. If a bank later calls an "
                "account something else, Pyggy asks.",
                muted=True,
                wrap=True,
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        table = AnswerTable(homes=True)
        table.total_text = "Net worth with these answers"
        table.set_rows(
            snap.answer_rows,
            snap.profile,
            snap.has_partner,
            hidden=self.window_ref.ui_state.hide_amounts,
            homes=snap.properties,
            mortgage_homes=snap.mortgage_homes,
        )
        scroll.setWidget(table)
        outer.addWidget(scroll, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        outer.addWidget(buttons)
        self.answers_dialog = dlg  # for screenshots and tests
        self.answers_table = table
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        changed = table.changed_answers()
        homes = {
            aid: home
            for aid, home in table.home_choice.items()
            if home != snap.mortgage_homes.get(aid)
        }

        def work(db: Database) -> None:
            with db.transaction():
                for aid, (kind, owner, counted) in changed.items():
                    account_types.answer(db, aid, kind, owner, counted)
            for aid, home in homes.items():
                property_service.match_mortgage(db, aid, home)

        self.window_ref.write(work, "Saved what each account is.")

    def add_older_balance(self) -> None:
        """Type in a balance from before Pyggy's records, for any account."""
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QDateEdit, QDialog, QDialogButtonBox, QFormLayout

        from pyggy.importers.networth_sheet import parse_money
        from pyggy.services.history import add_older_balance

        account = self._selected()
        if account is None:
            self.window_ref.notify("Pick an account first.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Older balance: {account.name}")
        form = QFormLayout(dlg)
        when = QDateEdit(QDate.currentDate().addMonths(-1))
        when.setCalendarPopup(True)
        when.setDisplayFormat("MMM d, yyyy")
        when.setMaximumDate(QDate.currentDate().addDays(-1))
        amount = QLineEdit()
        amount.setPlaceholderText("e.g. 12,500" + (" owed" if account.is_liability else ""))
        form.addRow("Day", when)
        form.addRow("Balance", amount)
        form.addRow(theme.caption(QLabel("Pyggy won’t replace a day it already saved.")))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            value = parse_money(amount.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Older balance", str(exc))
            return
        if value is None:
            return
        from datetime import date as _date

        qd = when.date()
        d = _date(qd.year(), qd.month(), qd.day())

        try:
            with self.window_ref.ctx.open_db() as db:
                add_older_balance(db, account.id, d, value)
        except ValueError as exc:
            QMessageBox.warning(self, "Older balance", str(exc))
            return
        self.window_ref.notify(f"Added {account.name}’s balance for {d:%b} {d.day}, {d.year}.")
        self.window_ref.refresh(sync=False)

    def _render_joint(self, snapshot: AppSnapshot) -> None:
        while self.joint_rows.count():
            item = self.joint_rows.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]
        pending = [p for p in snapshot.joint_pairs if p.answer is None]
        self.joint_card.setVisible(bool(pending))
        names = {r.account.id: r.account.name for r in snapshot.accounts}
        who = fmt.first_names(snapshot.profile)
        for p in pending:
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 2, 0, 2)
            lay.addWidget(
                label(
                    f"{names.get(p.a, p.a)} ({who[1]}) and {names.get(p.b, p.b)} ({who[2]})",
                    wrap=True,
                ),
                1,
            )
            lay.addWidget(button("Yes, it’s joint", self._joint_answer(p.a, p.b, True)))
            lay.addWidget(button("No, two accounts", self._joint_answer(p.a, p.b, False)))
            self.joint_rows.addWidget(row)

    def _joint_answer(self, a: str, b: str, yes: bool) -> Any:
        from pyggy.services import joint

        return lambda: self.window_ref.write(
            lambda db: joint.answer(db, a, b, yes),
            "Joint: both links kept, counted once." if yes else "Counted as two accounts.",
        )

    def update_value(self) -> None:
        account = self._selected()
        if account is None:
            return
        if not account.is_manual:
            self.window_ref.notify("Linked accounts update when they sync.")
            return
        from pyggy.importers.networth_sheet import parse_money

        text = ask_text(self, "Update value", f"New value for {account.name}:")
        if text is None:
            return
        try:
            value = parse_money(text)
        except ValueError as exc:
            QMessageBox.warning(self, "Update value", str(exc))
            return
        if value is None:
            return
        self.window_ref.write(
            lambda db: record_value(db, account.id, value),
            f"Recorded a new value for {account.name}.",
        )

    def toggle_net_worth(self) -> None:
        account = self._selected()
        if account is None:
            return
        from dataclasses import replace

        updated = replace(account, include_in_net_worth=not account.include_in_net_worth)
        self.window_ref.write(
            lambda db: account_repo.upsert_account(db, updated, keep_user_fields=False),
            f"{account.name} is {'now' if updated.include_in_net_worth else 'no longer'} "
            "counted in net worth.",
        )

    def archive(self) -> None:
        account = self._selected()
        if account is None:
            return
        if (
            QMessageBox.question(
                self,
                "Archive account",
                f"Hide {account.name}? Its history is kept and it stops counting in net worth.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.window_ref.write(
            lambda db: account_repo.set_archived(db, account.id, True), f"Archived {account.name}."
        )

    def import_transactions(self) -> None:
        """A bank's CSV or OFX/QFX download into one account (no keys needed)."""
        from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout

        from pyggy.importers.transactions_file import FileFormatError, parse_file
        from pyggy.storage.repos import ledger, snapshots

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import transactions",
            str(Path.home()),
            "Bank files (*.csv *.ofx *.qfx *.txt);;All files (*)",
        )
        if not path:
            return
        accounts = [r.account for r in self.rows.values() if not r.account.archived]
        dialog = QDialog(self)
        dialog.setWindowTitle("Import transactions")
        form = QFormLayout(dialog)
        combo = QComboBox()
        for acct in sorted(accounts, key=lambda a: a.name):
            combo.addItem(f"{acct.name} ({acct.institution})", acct.id)
        combo.addItem("A new account…", NEW_ACCOUNT)
        flip = QCheckBox("Purchases show as positive amounts in this file (common for cards)")
        form.addRow("Into account", combo)
        form.addRow(flip)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        account_id = str(combo.currentData())
        new: ManualAccountDialog | None = None
        if account_id == NEW_ACCOUNT:
            new = self._new_account_dialog(for_import=True)
            if not new.exec() or new.kind is None:
                return
            import uuid

            account_id = f"manual-{uuid.uuid4().hex[:12]}"
        try:
            parsed = parse_file(Path(path), account_id, flip=flip.isChecked())
        except (FileFormatError, OSError) as exc:
            QMessageBox.warning(self, "Import transactions", str(exc))
            return
        if not parsed.transactions:
            QMessageBox.information(self, "Import transactions", "No transactions found.")
            return
        count = len(parsed.transactions)
        skipped = f", {parsed.skipped} rows skipped" if parsed.skipped else ""

        def work(db: Database) -> None:
            with db.transaction():
                if new is not None and new.kind is not None:  # its two answers, first
                    create_manual_account(
                        db,
                        new.name.text(),
                        AccountType.OTHER_ASSET,
                        new.amount(),
                        kind=new.kind,
                        owner=enum_data(new.owner, Owner) or Owner.PERSON_1,
                        include_in_net_worth=new.include.isChecked(),
                        account_id=account_id,
                    )
                ledger.upsert_transactions(db, parsed.transactions, source="file")
                if parsed.balance is not None:
                    snapshots.append_balances(db, [parsed.balance])

        self.window_ref.write(
            work, f"Read {count} transactions{skipped}. Ones already imported aren’t added twice."
        )

    def import_history(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, "Import net-worth history", "", "Spreadsheets (*.csv *.xlsx)"
        )
        if not name:
            return
        path = Path(name)
        try:
            result = parse_file(path)
        except (SheetFormatError, OSError) as exc:
            QMessageBox.warning(self, "Import net-worth history", str(exc))
            return
        lines = [
            f"Found {len(result.points)} rows using columns: "
            + ", ".join(f"{role} = “{header}”" for role, header in result.columns.items()),
            *result.warnings,
        ]
        if result.errors:
            lines.append("Problems (fix these in the file and try again):")
            lines += [f"  row {e.row}: {e.message}" for e in result.errors[:15]]
            QMessageBox.warning(self, "Import net-worth history", "\n".join(lines))
            return
        if not result.points:
            QMessageBox.warning(self, "Import net-worth history", "No rows to import.")
            return
        first, last = result.points[0].date, result.points[-1].date
        lines.append(
            f"From {first} to {last}. This replaces any earlier import "
            "(earlier imports are kept in history)."
        )
        if (
            QMessageBox.question(self, "Import net-worth history", "\n".join(lines))
            != QMessageBox.StandardButton.Yes
        ):
            return
        points = result.points
        self.window_ref.write(
            lambda db: planning.save_networth_import(db, path.name, points),
            f"Imported {len(points)} rows of net-worth history.",
        )


def _goes_back(earliest: Any) -> QTableWidgetItem:
    """How far back this account's data really goes (some banks give less)."""
    if earliest is None:
        item = _item("no data yet", False, True)
        item.setToolTip("Nothing recorded for this account yet. It isn't counted as zero.")
        return item
    item = _item(f"{earliest:%b %Y}", False, True)
    item.setToolTip(
        f"The oldest transaction or balance Pyggy has for this account is from "
        f"{earliest:%B} {earliest.day}, {earliest.year}. Add older balances by hand or import them."
    )
    return item
