"""Profile, partner and paychecks (decisions 24 and 26)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QDate
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from finance_core.dates import PayFrequency
from finance_core.models import Owner
from finance_core.payroll import PayrollConfig
from pyggy.importers.networth_sheet import parse_money
from pyggy.services import people as people_service
from pyggy.storage.db import Database
from pyggy.storage.repos import planning
from pyggy.ui import theme
from pyggy.ui.combo import enum_data
from pyggy.ui.completers import add_state_completer, state_code
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

PAYROLL_IDS = {Owner.PERSON_1: "self-job", Owner.PERSON_2: "partner-job"}


def _money_edit(placeholder: str = "") -> QLineEdit:
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    return edit


def _money(edit: QLineEdit, label: str, *, required: bool = False) -> Decimal | None:
    try:
        value = parse_money(edit.text())
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc
    if required and value is None:
        raise ValueError(f"{label} is required")
    return value


class PaycheckBox(QGroupBox):
    def __init__(self, title: str, owner: Owner) -> None:
        super().__init__(title)
        self.owner = owner
        self.setCheckable(True)
        self.setChecked(False)
        form = QFormLayout(self)
        self.frequency = QComboBox()
        for label, value in [
            ("Every two weeks", PayFrequency.BIWEEKLY),
            ("Twice a month (15th and last day)", PayFrequency.SEMIMONTHLY),
            ("Weekly", PayFrequency.WEEKLY),
            ("Monthly", PayFrequency.MONTHLY),
        ]:
            self.frequency.addItem(label, value)
        self.anchor = QDateEdit(QDate.currentDate())
        self.anchor.setDisplayFormat("MMM d, yyyy")
        self.anchor.setCalendarPopup(True)
        self.anchor.setCalendarPopup(True)
        self.gross = _money_edit("before taxes")
        self.pretax = _money_edit("pre-tax 401(k)")
        self.roth = _money_edit("Roth 401(k)")
        self.hsa = _money_edit("HSA from pay")
        self.match_rate = QLineEdit()
        self.match_rate.setPlaceholderText("e.g. 50 for 50%")
        self.match_cap = QLineEdit()
        self.match_cap.setPlaceholderText("e.g. 6 for up to 6% of pay")
        self.limit = _money_edit("IRS limit for the year, e.g. 23500")
        form.addRow("Pay frequency", self.frequency)
        form.addRow("A recent payday", self.anchor)
        form.addRow("Gross pay per paycheck", self.gross)
        form.addRow("Pre-tax 401(k) per paycheck", self.pretax)
        form.addRow("Roth 401(k) per paycheck", self.roth)
        form.addRow("HSA per paycheck", self.hsa)
        form.addRow("Employer match (% of what you put in)", self.match_rate)
        form.addRow("…up to (% of gross pay)", self.match_cap)
        form.addRow("Annual 401(k) limit", self.limit)

    def load(self, config: PayrollConfig | None) -> None:
        self.setChecked(config is not None)
        if config is None:
            return
        self.frequency.setCurrentIndex(max(0, self.frequency.findData(config.frequency)))
        self.anchor.setDate(
            QDate(config.anchor_payday.year, config.anchor_payday.month, config.anchor_payday.day)
        )
        for edit, value in [
            (self.gross, config.gross_per_paycheck),
            (self.pretax, config.employee_pretax),
            (self.roth, config.employee_roth),
            (self.hsa, config.hsa_payroll),
            (self.limit, config.annual_employee_limit),
        ]:
            edit.setText("" if value is None else str(value))
        self.match_rate.setText(str(config.match_rate * 100))
        self.match_cap.setText(str(config.match_cap_pct * 100))

    def config(self) -> PayrollConfig | None:
        if not self.isChecked():
            return None
        zero = Decimal(0)
        anchor = self.anchor.date()
        return PayrollConfig(
            owner=self.owner,
            frequency=enum_data(self.frequency, PayFrequency) or PayFrequency.BIWEEKLY,
            anchor_payday=date(anchor.year(), anchor.month(), anchor.day()),
            gross_per_paycheck=_money(self.gross, "Gross pay", required=True) or zero,
            employee_pretax=_money(self.pretax, "Pre-tax 401(k)") or zero,
            employee_roth=_money(self.roth, "Roth 401(k)") or zero,
            hsa_payroll=_money(self.hsa, "HSA") or zero,
            match_rate=(_money(self.match_rate, "Match") or zero) / 100,
            match_cap_pct=(_money(self.match_cap, "Match limit") or zero) / 100,
            annual_employee_limit=_money(self.limit, "Annual limit"),
        )


class ProfilePage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.addWidget(
            theme.caption(
                QLabel("Used for projections and the savings rate. It stays on this computer.")
            )
        )

        me = QGroupBox("You")
        form = QFormLayout(me)
        self.name = QLineEdit()
        self.birth_year = QSpinBox()
        self.birth_year.setRange(1920, 2015)
        self.birth_year.setValue(1994)
        self.income = _money_edit("yearly, before taxes")
        self.state = QLineEdit()
        self.state.setPlaceholderText("e.g. NJ or New Jersey")
        add_state_completer(self.state)
        self.goal = _money_edit("yearly, in today's dollars")
        self.retire_age = QSpinBox()
        self.retire_age.setRange(30, 80)
        self.retire_age.setValue(60)
        form.addRow("&Name", self.name)
        form.addRow("&Birth year", self.birth_year)
        form.addRow("Gross &income", self.income)
        form.addRow("&State", self.state)
        form.addRow("Retirement &spending goal", self.goal)
        form.addRow("Retire at &age", self.retire_age)
        layout.addWidget(me)

        self.partner = QGroupBox("Partner")
        self.partner.setCheckable(True)
        self.partner.setChecked(False)
        pform = QFormLayout(self.partner)
        self.p_name = QLineEdit()
        self.p_birth = QSpinBox()
        self.p_birth.setRange(1920, 2015)
        self.p_birth.setValue(1994)
        self.p_income = _money_edit("yearly, before taxes")
        self.rent_share = QLineEdit()
        self.rent_share.setPlaceholderText("partner's share of rent/housing, % (e.g. 40)")
        self.married = QCheckBox("Married (or planning to be)")
        self.marriage_date = QDateEdit(QDate.currentDate())
        self.marriage_date.setDisplayFormat("MMM d, yyyy")
        self.marriage_date.setCalendarPopup(True)
        self.marriage_date.setCalendarPopup(True)
        self.marriage_date.setEnabled(False)
        self.married.toggled.connect(self.marriage_date.setEnabled)
        pform.addRow("Name", self.p_name)
        pform.addRow("Birth year", self.p_birth)
        pform.addRow("Gross income", self.p_income)
        pform.addRow("Partner's share of costs (%)", self.rent_share)
        pform.addRow(self.married)
        pform.addRow("Marriage date", self.marriage_date)
        pform.addRow(
            theme.caption(
                QLabel("Tax filing status for a year follows your status on Dec 31 of that year.")
            )
        )
        layout.addWidget(self.partner)

        self.pay_self = PaycheckBox(
            "Your paycheck (401(k) and match never show in checking)", Owner.PERSON_1
        )
        self.pay_partner = PaycheckBox("Partner's paycheck", Owner.PERSON_2)
        layout.addWidget(self.pay_self)
        layout.addWidget(self.pay_partner)

        row = QHBoxLayout()
        save = QPushButton("&Save profile")
        save.clicked.connect(self.save)
        self.saved_note = theme.caption(QLabel(""))  # beside the button, where the eye is
        row.addStretch()
        row.addWidget(self.saved_note)
        row.addWidget(save)
        layout.addLayout(row)
        layout.addStretch()
        self._loaded = False
        self._payroll_ids: dict[Owner, str] = dict(PAYROLL_IDS)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        """Inputs at a readable width rather than stretched across the page."""
        super().showEvent(event)
        for w in self.findChildren(QWidget):
            if isinstance(w, QLineEdit | QAbstractSpinBox | QComboBox):
                w.setMaximumWidth(360)

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        if self._loaded:
            return  # don't overwrite edits in progress on each refresh
        self._loaded = True
        p: dict[str, Any] = snapshot.profile
        self.name.setText(str(p.get("name", "")))
        self.birth_year.setValue(int(p.get("birth_year", 1994)))
        self.income.setText(str(p.get("gross_income", "")))
        self.state.setText(str(p.get("state", "")))
        self.goal.setText(str(p.get("retirement_spending_goal", "")))
        self.retire_age.setValue(int(p.get("retire_at_age", 60)))
        partner = p.get("partner")
        self.partner.setChecked(bool(partner))
        if isinstance(partner, dict):
            self.p_name.setText(str(partner.get("name", "")))
            self.p_birth.setValue(int(partner.get("birth_year", 1994)))
            self.p_income.setText(str(partner.get("gross_income", "")))
            self.rent_share.setText(str(partner.get("rent_share_pct", "")))
            md = partner.get("marriage_date")
            self.married.setChecked(bool(md))
            if md:
                d = date.fromisoformat(str(md))
                self.marriage_date.setDate(QDate(d.year, d.month, d.day))

        def load(db: Database) -> dict[str, PayrollConfig]:
            return planning.list_payroll(db)

        self.window_ref.read(load, self._load_payroll)

    def _load_payroll(self, configs: dict[str, PayrollConfig]) -> None:
        for owner, box in [(Owner.PERSON_1, self.pay_self), (Owner.PERSON_2, self.pay_partner)]:
            match = next(((cid, c) for cid, c in configs.items() if c.owner is owner), None)
            if match:
                self._payroll_ids[owner] = match[0]
            box.load(match[1] if match else None)

    def save(self) -> None:
        try:
            profile: dict[str, Any] = {
                "name": self.name.text().strip(),
                "birth_year": self.birth_year.value(),
                "gross_income": str(_money(self.income, "Income") or ""),
                "state": state_code(self.state.text()),
                "retirement_spending_goal": str(_money(self.goal, "Spending goal") or ""),
                "retire_at_age": self.retire_age.value(),
                "partner": None,
            }
            if self.partner.isChecked():
                d = self.marriage_date.date()
                profile["partner"] = {
                    "name": self.p_name.text().strip(),
                    "birth_year": self.p_birth.value(),
                    "gross_income": str(_money(self.p_income, "Partner income") or ""),
                    "rent_share_pct": str(_money(self.rent_share, "Partner share") or ""),
                    "marriage_date": date(d.year(), d.month(), d.day()).isoformat()
                    if self.married.isChecked()
                    else None,
                }
            paychecks = [
                (owner, box.config())
                for owner, box in [
                    (Owner.PERSON_1, self.pay_self),
                    (Owner.PERSON_2, self.pay_partner),
                ]
            ]
        except ValueError as exc:
            QMessageBox.warning(self, "Check the form", str(exc))
            return
        old = self.window_ref.snapshot.profile if self.window_ref.snapshot else {}
        if old.get("demo"):
            profile["demo"] = True
        ids = dict(self._payroll_ids)

        def work(db: Database) -> None:
            with db.transaction():
                # Only the fields on this screen change; setup's other answers stay.
                people_service.save_household_form(db, profile)
                for owner, config in paychecks:
                    if config is None:
                        planning.delete_payroll(db, ids[owner])
                    else:
                        planning.save_payroll(db, ids[owner], config)

        def done(_result: Any) -> None:
            self.saved_note.setText(f"✓ Saved at {fmt.clock(datetime.now().astimezone())}")
            self.window_ref.notify("Profile saved.")
            self.window_ref.refresh(sync=False)

        self.saved_note.setText("Saving…")
        self.window_ref.read(work, done)
