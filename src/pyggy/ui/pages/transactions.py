"""Review queue and all transactions: tag, categorize, remember as rules."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from pyggy.services.review import apply_answer, undo_answer
from pyggy.ui import theme
from pyggy.ui.dialogs import AnswerDialog
from pyggy.ui.pages.common import fill_table, make_table, selected_key
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot, TxnRow

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

HEADERS = ["Date", "Account", "Description", "Amount", "Type", "Decided by", "Category"]
MAX_ROWS = 2000


class _TxnTablePage(TabPage):
    review_only = False

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.rows: dict[str, TxnRow] = {}
        self.categories: list[str] = []
        layout = QVBoxLayout(self)
        self.summary = theme.caption(QLabel())
        layout.addWidget(self.summary)
        bar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by description, account, type or category")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._refill)
        edit = QPushButton("&Tag / edit…")
        edit.clicked.connect(self.edit_selected)
        undo = QPushButton("&Undo my tag")
        undo.clicked.connect(self.undo_selected)
        bar.addWidget(self.filter, 1)
        bar.addWidget(edit)
        bar.addWidget(undo)
        layout.addLayout(bar)
        self.table = make_table(HEADERS if not self.review_only else [*HEADERS, "Question"])
        self.table.doubleClicked.connect(lambda _index: self.edit_selected())
        layout.addWidget(self.table, 1)
        self._snapshot: AppSnapshot | None = None
        self._ui = UiState()

    def source_rows(self, snapshot: AppSnapshot) -> tuple[TxnRow, ...]:
        return snapshot.review if self.review_only else snapshot.transactions

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self._snapshot, self._ui = snapshot, ui
        rows = self.source_rows(snapshot)
        self.rows = {r.txn.id: r for r in rows}
        self.categories = sorted({r.txn.category for r in snapshot.transactions if r.txn.category})
        if self.review_only:
            self.summary.setText(
                f"{len(rows)} transaction(s) need your answer. Your answers always win over "
                "rules and guesses. Tick “Remember” to apply one to similar transactions."
                if rows
                else "Nothing to review. 🎉"
            )
        else:
            self.summary.setText(
                f"{len(rows)} transactions · {fmt.as_of(snapshot.last_sync, snapshot.generated_at)}"
                " · pending charges are shown but never counted"
            )
        self._refill()

    def _refill(self) -> None:
        needle = self.filter.text().casefold().strip()
        hide = self._ui.hide_amounts
        shown = []
        for r in self.rows.values():
            haystack = f"{r.txn.description} {r.account_name} {r.kind_label} {r.txn.category}"
            if needle and needle not in haystack.casefold():
                continue
            shown.append(r)
            if len(shown) >= MAX_ROWS:
                break
        table_rows = []
        for r in shown:
            cells = [
                r.txn.posted.isoformat(),
                r.account_name,
                r.txn.description,
                fmt.money(r.txn.amount, hidden=hide, cents=True),
                ("⚠ " if r.needs_review else "") + r.kind_label,
                r.source_label,
                r.txn.category,
            ]
            if self.review_only:
                cells.append(r.review_reason)
            table_rows.append(cells)
        fill_table(self.table, table_rows, keys=[r.txn.id for r in shown], right_align=[3])

    def edit_selected(self) -> None:
        txn_id = selected_key(self.table)
        if txn_id is None or txn_id not in self.rows:
            return
        row = self.rows[txn_id]
        if row.txn.pending:
            self.window_ref.notify("Pending charges can be tagged once they post.")
            return
        dialog = AnswerDialog(
            row.txn, row.account_name, row.review_reason, row.suggestions, self.categories, self
        )
        if dialog.exec():
            answer = dialog.answer()
            self.window_ref.write(
                lambda db: apply_answer(db, answer, row.txn),
                "Saved. Rule remembered." if answer.remember else "Saved.",
            )

    def undo_selected(self) -> None:
        txn_id = selected_key(self.table)
        if txn_id:
            self.window_ref.write(lambda db: undo_answer(db, txn_id), "Your tag was removed.")


class ReviewPage(_TxnTablePage):
    review_only = True


class TransactionsPage(_TxnTablePage):
    review_only = False
