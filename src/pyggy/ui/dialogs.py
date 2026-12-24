"""Bare-bones dialogs: tag a transaction, add a manual account, enter a passphrase."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from finance_core.models import AccountKind, Owner, Transaction, TxnKind
from pyggy.importers.networth_sheet import parse_money
from pyggy.services.review import Answer, suggested_match_text
from pyggy.ui import theme
from pyggy.ui.combo import enum_data
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.labels import KIND_LABELS


class AnswerDialog(QDialog):
    """Set a transaction's type and category, optionally remembering it as a rule."""

    def __init__(
        self,
        txn: Transaction,
        account_name: str,
        reason: str,
        suggestions: Sequence[TxnKind],
        categories: Sequence[str],
        parent: QWidget | None = None,
        similar: int = 0,
    ) -> None:
        """``similar``: other flagged transactions from the same payee. With any, remembering
        is ticked, so one answer covers them all."""
        super().__init__(parent)
        self.txn = txn
        self.setWindowTitle("Tag transaction")
        layout = QVBoxLayout(self)
        layout.addWidget(
            theme.error_text(
                QLabel(
                    f"{txn.posted:%b %d, %Y} · {account_name} · {txn.description} · "
                    f"{fmt.money(txn.amount, cents=True)}"
                )
            )
        )
        if reason:
            layout.addWidget(theme.caption(QLabel(reason)))

        form = QFormLayout()
        self.kind = QComboBox()
        ordered = list(suggestions) + [k for k in TxnKind if k not in suggestions]
        for kind in ordered:
            self.kind.addItem(KIND_LABELS[kind], kind)
        if txn.kind in ordered:
            self.kind.setCurrentIndex(ordered.index(txn.kind))
        form.addRow("&Type", self.kind)

        self.category = QLineEdit(txn.category)
        self.category.setCompleter(QCompleter(sorted(set(categories))))
        self.category.setPlaceholderText("e.g. Groceries")
        form.addRow("&Category", self.category)

        self.remember = QCheckBox(
            f"&Remember, and answer the {similar} other{'s' if similar != 1 else ''} like it too"
            if similar
            else "&Remember for similar transactions (saves a rule)"
        )
        self.match_text = QLineEdit(suggested_match_text(txn))
        self.match_text.setEnabled(False)
        self.remember.toggled.connect(self.match_text.setEnabled)
        self.remember.setChecked(similar > 0)
        form.addRow(self.remember)
        form.addRow("Description contains", self.match_text)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def answer(self) -> Answer:
        return Answer(
            transaction_id=self.txn.id,
            kind=enum_data(self.kind, TxnKind),
            category=self.category.text().strip() or None,
            remember=self.remember.isChecked(),
            match_text=self.match_text.text().strip() or None,
        )


class ManualAccountDialog(QDialog):
    """A new account typed in by hand, or for a file import: the same two questions as every
    other new account (what it is, whose it is), with the same menus."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        profile: Mapping[str, object] | None = None,
        two: bool = False,
        for_import: bool = False,
    ) -> None:
        from pyggy.ui.account_questions import TypeMenu, owner_combo
        from pyggy.viewmodels import account_types as vm

        super().__init__(parent)
        self.for_import = for_import
        self.setWindowTitle("A new account" if for_import else "Add an account by hand")
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Home, Car, Old 401(k)")
        self.type_menu = TypeMenu("the new account", typed_in=True)
        self.type_menu.chosen.connect(self._kind_chosen)
        self.owner = owner_combo("the new account", vm.owner_options(profile, two), Owner.PERSON_1)
        self.owner.currentIndexChanged.connect(self._owner_changed)
        self.value = QLineEdit()
        self.value.setPlaceholderText(
            "Balance today, if you know it" if for_import else "Value today (amount owed for debts)"
        )
        self.include = QCheckBox("Count it")
        self.include.setChecked(True)
        form.addRow("&Name", self.name)
        form.addRow("&What it is", self.type_menu)
        form.addRow("W&hose it is", self.owner)
        form.addRow("&Balance" if for_import else "&Value", self.value)
        form.addRow(self.include)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    @property
    def kind(self) -> AccountKind | None:
        return self.type_menu.kind

    def _kind_chosen(self, kind: AccountKind) -> None:
        # Unvested RSUs and "I'm not sure" start uncounted; the rest count.
        self.include.setChecked(
            kind not in (AccountKind.RSU, AccountKind.UNSURE)
            and enum_data(self.owner, Owner) is not Owner.SOMEONE_ELSE
        )
        self.include.setEnabled(kind is not AccountKind.UNSURE)

    def _owner_changed(self) -> None:
        self.include.setChecked(enum_data(self.owner, Owner) is not Owner.SOMEONE_ELSE)

    def _validate(self) -> None:
        try:
            if not self.name.text().strip():
                raise ValueError("Enter a name.")
            if self.kind is None:
                raise ValueError("Choose what it is. “I’m not sure” is fine too.")
            if self.amount() is None and not self.for_import:
                raise ValueError("Enter a value.")
        except ValueError as exc:
            QMessageBox.warning(self, "Check the form", str(exc))
            return
        self.accept()

    def amount(self) -> Decimal | None:
        return parse_money(self.value.text())


def ask_text(
    parent: QWidget | None,
    title: str,
    prompt: str,
    *,
    secret: bool = False,
    confirm: bool = False,
    completer: Callable[[QWidget], QCompleter] | None = None,
    initial: str = "",
) -> str | None:
    """A small text/passphrase prompt. With ``confirm`` the user types it twice. ``completer``:
    a function making suggestions for the box, given the dialog (e.g. town_completer)."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    form = QFormLayout(dialog)
    form.addRow(theme.caption(QLabel(prompt)))
    first = QLineEdit()
    second = QLineEdit()
    for edit in (first, second):
        if secret:
            edit.setEchoMode(QLineEdit.EchoMode.Password)
    if initial:
        first.setText(initial)
        first.selectAll()
    if completer is not None:
        first.setCompleter(completer(dialog))
        first.setMinimumWidth(320)
    form.addRow("&Enter", first)
    if confirm:
        form.addRow("&Repeat", second)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )

    def check() -> None:
        if confirm and first.text() != second.text():
            QMessageBox.warning(dialog, title, "The two entries don't match.")
            return
        dialog.accept()

    buttons.accepted.connect(check)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return first.text()
