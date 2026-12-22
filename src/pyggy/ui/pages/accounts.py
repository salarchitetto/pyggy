"""Accounts: balances with their as-of times, manual accounts, net-worth history import."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from finance_core.models import Account
from pyggy.importers.networth_sheet import SheetFormatError, parse_file
from pyggy.services.manual import create_manual_account, record_value
from pyggy.storage.db import Database
from pyggy.storage.repos import accounts as account_repo
from pyggy.storage.repos import planning
from pyggy.ui import theme
from pyggy.ui.dialogs import ManualAccountDialog, ask_text
from pyggy.ui.pages.common import fill_table, make_table, selected_key
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AccountRow, AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class AccountsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.rows: dict[str, AccountRow] = {}
        layout = QVBoxLayout(self)
        layout.addWidget(
            theme.caption(
                QLabel(
                    "Every balance shows when it was last updated. "
                    "Manual values are your own estimates."
                )
            )
        )
        bar = QHBoxLayout()
        for text, slot in [
            ("&Add manual account…", self.add_manual),
            ("&Update value…", self.update_value),
            ("Count / don't count in &net worth", self.toggle_net_worth),
            ("&Archive", self.archive),
            ("&Import net-worth history…", self.import_history),
        ]:
            button = QPushButton(text)
            button.clicked.connect(slot)
            bar.addWidget(button)
        bar.addStretch()
        layout.addLayout(bar)
        self.table = make_table(
            ["Account", "Type", "Institution", "Owner", "Balance", "Updated", "In net worth"]
        )
        layout.addWidget(self.table, 1)
        self.history_note = theme.caption(QLabel())
        layout.addWidget(self.history_note)

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.rows = {r.account.id: r for r in snapshot.accounts}
        now = snapshot.generated_at
        rows = [
            [
                r.account.name + (" (manual)" if r.account.is_manual else ""),
                r.type_label,
                r.account.institution,
                r.account.owner.value,
                fmt.money(r.balance, hidden=ui.hide_amounts, cents=True),
                fmt.as_of(r.balance_as_of, now),
                "yes" if r.counted_in_net_worth else "no",
            ]
            for r in snapshot.accounts
        ]
        fill_table(self.table, rows, keys=list(self.rows), right_align=[4])

    def _selected(self) -> Account | None:
        key = selected_key(self.table)
        if key is None:
            self.window_ref.notify("Select an account first.")
            return None
        return self.rows[key].account

    def add_manual(self) -> None:
        dialog = ManualAccountDialog(self)
        if not dialog.exec():
            return
        name, kind = dialog.name.text(), dialog.type.currentData()
        tax, owner = dialog.tax.currentData(), dialog.owner.currentData()
        value, include = dialog.amount(), dialog.include.isChecked()
        if value is None:
            return

        def work(db: Database) -> None:
            create_manual_account(
                db, name, kind, value, tax_treatment=tax, owner=owner, include_in_net_worth=include
            )

        self.window_ref.write(work, f"Added {name}.")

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
