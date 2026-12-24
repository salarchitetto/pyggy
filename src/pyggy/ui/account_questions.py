"""The two questions for every account, as one table (canvas "First run and states", "What
each account is, and whose"): Account, What it is, Whose it is, Balance, Count it.

The same table is used in setup's "What is each account?", for new accounts on the Accounts
tab, and in "What each account is" from Accounts, so the menus are always the same.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from finance_core.models import AccountKind, Owner
from pyggy.ui.combo import enum_data
from pyggy.ui.widgets import label, repolish
from pyggy.viewmodels import account_types as vm
from pyggy.viewmodels import format as fmt


class TypeMenu(QPushButton):
    """ "What it is": a button that opens the grouped menu, each choice with its example."""

    chosen = Signal(object)  # AccountKind

    def __init__(self, account_name: str, typed_in: bool = False) -> None:
        super().__init__()
        self.kind: AccountKind | None = None
        self.setObjectName("typeMenu")
        self.setAccessibleName(f"What {account_name} is")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.menu_ = QMenu(self)
        self.menu_.setObjectName("typeMenuList")
        self.menu_.setToolTipsVisible(True)
        self.actions_: dict[AccountKind, QAction] = {}
        bold = QFont()
        bold.setBold(True)
        for i, (group, items) in enumerate(vm.groups(typed_in)):
            if i:
                self.menu_.addSeparator()
            head = self.menu_.addAction(group)
            head.setEnabled(False)
            head.setFont(bold)
            for kind, name, example in items:
                act = self.menu_.addAction(f"{name}\t{example}")
                act.setCheckable(True)
                act.setToolTip(example)
                act.triggered.connect(lambda _c=False, k=kind: self._pick(k))
                self.actions_[kind] = act
        self.setMenu(self.menu_)
        self.set_kind(None)

    def set_kind(self, kind: AccountKind | None) -> None:
        self.kind = kind
        self.setText(vm.kind_name(kind))
        for k, act in self.actions_.items():
            act.setChecked(k is kind)
        self.setProperty("need", "true" if kind is None else "false")
        repolish(self)

    def _pick(self, kind: AccountKind) -> None:
        self.set_kind(kind)
        self.chosen.emit(kind)


def owner_combo(account_name: str, options: Sequence[tuple[Owner, str]], owner: Owner) -> QComboBox:
    combo = QComboBox()
    combo.setAccessibleName(f"Whose {account_name} is")
    for value, text in options:
        combo.addItem(text, value)
    values = [v for v, _t in options]
    combo.setCurrentIndex(values.index(owner) if owner in values else 0)
    return combo


class AnswerTable(QWidget):
    """Rows of accounts with both menus, the running total and the line under it."""

    changed = Signal()

    def __init__(self, *, show_total: bool = True, homes: bool = False) -> None:
        super().__init__()
        self.show_total = show_total
        self.with_homes = homes
        self.rows: list[vm.RowIn] = []
        self.choices: dict[str, vm.Choice] = {}
        self.touched: set[str] = set()  # rows changed on screen and not saved yet
        self.home_choice: dict[str, str | None] = {}
        self.profile: Mapping[str, object] | None = None
        self.two = False
        self.hidden = False
        self.homes: Sequence[tuple[str, str]] = ()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(6)
        lay.addLayout(self.grid)
        self.foot = label("", muted=True, wrap=True)
        lay.addWidget(self.foot)
        self._balances: dict[str, QLabel] = {}
        self._counts: dict[str, QCheckBox] = {}
        self._asks: dict[str, QLabel] = {}
        self._menus: dict[str, TypeMenu] = {}
        self.total_text = ""  # replaces "Net worth so far" when set
        self.total_value = QLabel("")
        self.total_name = QLabel("")

    # -- building ---------------------------------------------------------------------------
    def set_rows(
        self,
        rows: Sequence[vm.RowIn],
        profile: Mapping[str, object] | None,
        two: bool,
        *,
        hidden: bool = False,
        homes: Sequence[tuple[str, str]] = (),
        mortgage_homes: Mapping[str, str] | None = None,
        keep: bool = True,
    ) -> None:
        """Show these accounts. With ``keep``, choices already made on screen stay."""
        old = {k: v for k, v in self.choices.items() if k in self.touched} if keep else {}
        if not keep:
            self.touched = set()
        self.rows = list(rows)
        self.profile, self.two, self.hidden, self.homes = profile, two, hidden, homes
        self.choices = {r.account.id: old.get(r.account.id, r.choice) for r in rows}
        mh = mortgage_homes or {}
        self.home_choice = {
            r.account.id: self.home_choice.get(r.account.id, mh.get(r.account.id))
            if keep
            else mh.get(r.account.id)
            for r in rows
        }
        self._build()

    def _clear(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()  # type: ignore[union-attr]

    def _build(self) -> None:
        self._clear()
        self._balances, self._counts, self._asks, self._menus = {}, {}, {}, {}
        view = self.view()
        homes_col = self.with_homes and bool(self.homes)
        heads = ["Account", "What it is", "Whose it is", "Balance", "Count it"]
        if homes_col:
            heads.append("Which home")
        for c, text in enumerate(heads):
            h = label(text, "label")
            if text in ("Balance", "Count it"):
                h.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(h, 0, c)
        options = vm.owner_options(self.profile, self.two)
        by_id = {r.account.id: r for r in self.rows}
        for i, rv in enumerate(view.rows, start=1):
            r = by_id[rv.account_id]
            name_box = QWidget()
            nl = QVBoxLayout(name_box)
            nl.setContentsMargins(0, 0, 0, 0)
            nl.setSpacing(0)
            name = label(rv.name)
            name.setWordWrap(True)
            nl.addWidget(name)
            ask = label(rv.ask, "label", wrap=True)
            ask.setVisible(bool(rv.ask))
            nl.addWidget(ask)
            self._asks[rv.account_id] = ask
            self.grid.addWidget(name_box, i, 0)
            menu = TypeMenu(rv.name, typed_in=r.account.is_manual)
            menu.set_kind(rv.kind)
            self._menus[rv.account_id] = menu
            menu.chosen.connect(lambda k, aid=rv.account_id: self._set_kind(aid, k))
            self.grid.addWidget(menu, i, 1)
            combo = owner_combo(rv.name, options, rv.owner)
            combo.currentIndexChanged.connect(
                lambda _i, aid=rv.account_id, cb=combo: self._set_owner(aid, enum_data(cb, Owner))
            )
            self.grid.addWidget(combo, i, 2)
            bal = label("")
            bal.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._balances[rv.account_id] = bal
            self.grid.addWidget(bal, i, 3)
            box = QCheckBox()
            box.setAccessibleName(f"Count {rv.name}")
            box.toggled.connect(lambda on, aid=rv.account_id: self._set_counted(aid, on))
            self._counts[rv.account_id] = box
            self.grid.addWidget(box, i, 4, Qt.AlignmentFlag.AlignRight)
            if homes_col and rv.kind in (AccountKind.MORTGAGE, AccountKind.HOME_EQUITY):
                self.grid.addWidget(self._home_combo(rv), i, 5)
        n = len(view.rows) + 1
        self.total_name = label(view.total_label)
        self.total_name.setProperty("strong", True)
        self.total_value = label("")
        self.total_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self.show_total:
            self.grid.addWidget(self.total_name, n, 0)
            self.grid.addWidget(self.total_value, n, 3)
        self.grid.setColumnStretch(0, 3)
        self.grid.setColumnStretch(1, 3)
        self.grid.setColumnStretch(2, 2)
        self._refresh(view)

    def _home_combo(self, rv: vm.RowView) -> QComboBox:
        """A mortgage or home equity loan: which of their homes it's for."""
        hc = QComboBox()
        hc.setAccessibleName(f"Which home {rv.name} is for")
        hc.addItem("Not matched", None)
        for pid, pname in self.homes:
            hc.addItem(pname, pid)
        cur = self.home_choice.get(rv.account_id)
        ids = [None, *(p for p, _n in self.homes)]
        hc.setCurrentIndex(ids.index(cur) if cur in ids else 0)
        hc.currentIndexChanged.connect(
            lambda _i, aid=rv.account_id, cb=hc: self._set_home(aid, cb.currentData())
        )
        return hc

    # -- changes ----------------------------------------------------------------------------
    def view(self) -> vm.CheckView:
        return vm.build_check(self.rows, self.choices, self.profile, self.two)

    def _set_kind(self, account_id: str, kind: AccountKind) -> None:
        self.touched.add(account_id)
        c = self.choices[account_id]
        counted = c.counted if c.kind not in (None, AccountKind.UNSURE) else True
        if c.owner is Owner.SOMEONE_ELSE and c.kind is None:
            counted = False
        if kind is AccountKind.RSU and c.kind is not AccountKind.RSU:
            counted = False
        self.choices[account_id] = vm.Choice(kind, c.owner, counted)
        if self.with_homes and self.homes:
            self._build()  # a mortgage gains its "Which home" menu
        else:
            self._refresh(self.view())
        self.changed.emit()

    def _set_owner(self, account_id: str, owner: object) -> None:
        if not isinstance(owner, Owner):
            return
        self.touched.add(account_id)
        c = self.choices[account_id]
        counted = c.counted
        if owner is Owner.SOMEONE_ELSE and c.owner is not Owner.SOMEONE_ELSE:
            counted = False  # someone else's: not counted unless they turn it on
        elif c.owner is Owner.SOMEONE_ELSE and owner is not Owner.SOMEONE_ELSE:
            counted = True
        self.choices[account_id] = vm.Choice(c.kind, owner, counted)
        self._refresh(self.view())
        self.changed.emit()

    def _set_counted(self, account_id: str, on: bool) -> None:
        c = self.choices[account_id]
        if c.counted == on:
            return
        self.touched.add(account_id)
        self.choices[account_id] = vm.Choice(c.kind, c.owner, on)
        self._refresh(self.view())
        self.changed.emit()

    def _set_home(self, account_id: str, home: object) -> None:
        self.home_choice[account_id] = str(home) if home else None
        self.changed.emit()

    def _refresh(self, view: vm.CheckView) -> None:
        for rv in view.rows:
            bal = self._balances.get(rv.account_id)
            if bal is not None:
                bal.setText(
                    fmt.money(rv.balance, hidden=self.hidden, cents=True)
                    if rv.balance is not None
                    else "–"
                )
            box = self._counts.get(rv.account_id)
            if box is not None:
                box.blockSignals(True)
                box.setChecked(rv.counted)
                box.setEnabled(rv.count_enabled)
                box.blockSignals(False)
            menu = self._menus.get(rv.account_id)
            if menu is not None and menu.kind is not rv.kind:
                menu.set_kind(rv.kind)
            ask = self._asks.get(rv.account_id)
            if ask is not None:
                ask.setText(rv.ask)
                ask.setVisible(bool(rv.ask))
        self.total_name.setText(self.total_text or view.total_label)
        self.total_value.setText(fmt.money(view.total, hidden=self.hidden, cents=True))
        self.foot.setText(view.foot)
        self.foot.setVisible(bool(view.foot))

    def answers(self) -> dict[str, tuple[AccountKind, Owner, bool]]:
        """Every row that has a type: (kind, owner, counted)."""
        return {
            aid: (c.kind, c.owner, c.counted)
            for aid, c in self.choices.items()
            if c.kind is not None
        }

    def changed_answers(self) -> dict[str, tuple[AccountKind, Owner, bool]]:
        """Rows whose answers differ from what's saved (or were never answered)."""
        saved = {r.account.id: (r.choice, r.reason) for r in self.rows}
        return {
            aid: a
            for aid, a in self.answers().items()
            if saved[aid][1] or vm.Choice(*a) != saved[aid][0]
        }
