"""Add a goal: a short form instead of one comma-separated line."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QWidget,
)

from pyggy.ui import theme
from pyggy.viewmodels import format as fmt

EXAMPLES = "A trip, a car, a wedding, an emergency fund, a down payment…"


def _money(text: str) -> Decimal | None:
    t = text.strip().replace("$", "").replace(",", "").lower()
    if not t:
        return None
    scale = Decimal(1000) if t.endswith("k") else Decimal(1)
    try:
        value = Decimal(t.rstrip("k")) * scale
    except InvalidOperation:
        return None
    return value if value >= 0 else None


def goal_entry(
    name: str,
    target: Decimal | None,
    saved: Decimal | None,
    monthly: Decimal | None,
    by: date | None,
    whose: int | None,
) -> dict[str, Any]:
    """The stored goal, as the Goals tab and the planner read it."""
    entry: dict[str, Any] = {
        "id": uuid.uuid4().hex[:8],
        "name": name.strip(),
        "saved": str(saved or 0),
        "target": str(target) if target is not None else "",
        "monthly": str(monthly or 0),
    }
    if by is not None:
        entry["date"] = by.isoformat()
    if whose in (1, 2):
        entry["whose"] = str(whose)
    return entry


class GoalDialog(QDialog):
    """Name, target, saved so far, each month, an optional date, and whose (two people)."""

    def __init__(
        self,
        parent: QWidget | None,
        today: date,
        names: Mapping[int, str] | None = None,
        person: int | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add a goal")
        form = QFormLayout(self)
        form.addRow(theme.caption(QLabel(f"What are you saving for? {EXAMPLES}")))
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Trip to Lisbon")
        self.target = QLineEdit()
        self.target.setPlaceholderText("e.g. 4,000")
        self.saved = QLineEdit()
        self.saved.setPlaceholderText("0")
        self.monthly = QLineEdit()
        self.monthly.setPlaceholderText("e.g. 300")
        self.has_date = QCheckBox("By a date")
        self.by = QDateEdit(QDate(today.year + 1, today.month, 1))
        self.by.setCalendarPopup(True)
        self.by.setDisplayFormat("MMM d, yyyy")
        self.by.setEnabled(False)
        self.has_date.toggled.connect(self.by.setEnabled)
        form.addRow("&Goal", self.name)
        form.addRow("&Target, $", self.target)
        form.addRow("&Saved so far, $", self.saved)
        form.addRow("Each &month, $", self.monthly)
        form.addRow(self.has_date, self.by)
        self.whose: QComboBox | None = None
        if names and len(names) > 1:
            self.whose = QComboBox()
            self.whose.addItem("Both", 0)
            for number, label in sorted(names.items()):
                self.whose.addItem(label, number)
            if person in names:
                self.whose.setCurrentIndex(self.whose.findData(person))
            form.addRow("&Whose", self.whose)
        self.error = theme.error_text(QLabel(""))
        form.addRow(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._check)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.name.setFocus()

    def _check(self) -> None:
        if not self.name.text().strip():
            self.error.setText("Give the goal a name.")
            return
        for box, what in (
            (self.target, "target"),
            (self.saved, "amount saved"),
            (self.monthly, "monthly amount"),
        ):
            if box.text().strip() and _money(box.text()) is None:
                self.error.setText(f"The {what} should be a dollar amount, like 4,000.")
                return
        if _money(self.target.text()) is None and _money(self.monthly.text()) is None:
            self.error.setText("Add a target, an amount each month, or both.")
            return
        self.accept()

    def entry(self) -> dict[str, Any]:
        d = self.by.date()
        whose = self.whose.currentData() if self.whose is not None else None
        return goal_entry(
            self.name.text(),
            _money(self.target.text()),
            _money(self.saved.text()),
            _money(self.monthly.text()),
            date(d.year(), d.month(), d.day()) if self.has_date.isChecked() else None,
            int(whose) if whose else None,
        )

    def summary(self) -> str:
        e = self.entry()
        target = f" toward {fmt.money(Decimal(e['target']))}" if e["target"] else ""
        return f"Added {e['name']}{target}."
