"""Settings: which tabs to show, theme, backups."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pyggy.storage.backup import (
    BACKUP_SUFFIX,
    MIN_PASSPHRASE_LENGTH,
    export_backup,
    read_backup_info,
    restore_backup,
)
from pyggy.storage.db import Database
from pyggy.storage.keys import new_key
from pyggy.storage.repos import planning
from pyggy.storage.secrets import DB_KEY
from pyggy.ui import theme
from pyggy.ui.design import tokens
from pyggy.ui.dialogs import ask_text
from pyggy.ui.pages.investments import scroll_body
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Summary, ToggleSwitch, button
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.snapshot import AppSnapshot

ASSUMPTIONS = (
    ("growth", "Growth a year (investments, before inflation), %", "7"),
    ("inflation", "Inflation (prices, rent and home values), %", "2.5"),
    ("enough_multiple", "“Enough”, times your yearly spending", "25"),
    ("large_share", "Large for your pay, % of a month’s take-home", "5"),
    ("ltcg_rate", "Tax on long-term gains, %", "15"),
    ("short_rate", "Tax on short-term gains and RSUs, %", "35"),
)
PERCENT_KEYS = {"growth", "inflation", "large_share", "ltcg_rate", "short_rate"}

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class SettingsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._syncing = False
        layout = scroll_body(self)
        self.summary = Summary()
        layout.addWidget(self.summary)

        tabs = QGroupBox("Tabs to show")
        self.tab_boxes: dict[str, QCheckBox] = {}
        tabs_layout = QVBoxLayout(tabs)
        for spec in window.specs:
            if spec.toggleable:
                box = QCheckBox(spec.title)
                box.toggled.connect(self._tabs_changed)
                self.tab_boxes[spec.id] = box
                tabs_layout.addWidget(box)
        layout.addWidget(tabs)

        look = QGroupBox("Appearance and privacy")
        form = QFormLayout(look)
        self.theme_name = QComboBox()
        for name in tokens.theme_names():
            self.theme_name.addItem(
                name + (" (default)" if name == tokens.default_theme() else ""), name
            )
        self.theme_name.currentIndexChanged.connect(
            lambda: (
                None if self._syncing else window.set_theme(name=str(self.theme_name.currentData()))
            )
        )
        form.addRow("&Theme", self.theme_name)
        self.hide_on_open = QCheckBox("Hide amounts when Pyggy opens")
        self.hide_on_open.toggled.connect(
            lambda on: None if self._syncing else window.prefs.setValue("hide_on_open", on)
        )
        form.addRow(self.hide_on_open)
        motion_row = QHBoxLayout()
        self.reduce_motion = QCheckBox("Reduce motion")
        self.reduce_motion.setToolTip(
            "Turns off counting numbers, drawing lines, sliding switches and Monty's moves. "
            "Also on automatically when your computer is set to reduce motion."
        )
        self.reduce_motion.toggled.connect(self._reduce_motion_changed)
        motion_row.addWidget(self.reduce_motion)
        motion_row.addWidget(button("Replay opening", self._replay_opening))
        motion_row.addStretch()
        form.addRow(motion_row)
        self.theme = QComboBox()
        for label, value in [("Match computer", "system"), ("Light", "light"), ("Dark", "dark")]:
            self.theme.addItem(label, value)
        self.theme.currentIndexChanged.connect(
            lambda: None if self._syncing else window.set_theme(mode=str(self.theme.currentData()))
        )
        form.addRow("&Light or dark", self.theme)
        form.addRow(
            theme.caption(
                QLabel(
                    "Hide all amounts (for screen sharing): Ctrl+Shift+H, or Hide amounts "
                    "at the top."
                )
            )
        )
        layout.addWidget(look)
        from pyggy.ui.update_settings import UpdateSection

        self.updates_section = UpdateSection(window)  # App updates
        layout.addWidget(self.updates_section)

        data = QGroupBox("Your data")
        dform = QVBoxLayout(data)
        self.data_info = theme.caption(QLabel())
        dform.addWidget(self.data_info)
        self.plain_csv = QPushButton("Export everything as CSV files…")
        self.plain_csv.clicked.connect(self.export_csv)
        self.plain_pdf = QPushButton("Export a PDF summary…")
        self.plain_pdf.clicked.connect(self.export_pdf)
        self.export_button = QPushButton("&Save a backup to a file…")
        self.export_button.clicked.connect(self.export)
        self.restore_button = QPushButton("&Restore from backup…")
        self.restore_button.clicked.connect(self.restore)
        backup_row = QHBoxLayout()
        self.backup_now_button = QPushButton("Back up now")
        self.backup_now_button.setProperty("kind", "primary")
        self.backup_now_button.clicked.connect(self.backup_now)
        self.backup_time = theme.caption(QLabel("Last backup: never"))
        backup_row.addWidget(self.backup_now_button)
        backup_row.addWidget(self.backup_time)
        backup_row.addStretch()
        dform.addLayout(backup_row)
        self.weekly = QCheckBox("Back up automatically once a week")
        self.weekly.toggled.connect(self._weekly_changed)
        dform.addWidget(self.weekly)
        dform.addWidget(
            theme.caption(
                QLabel(
                    "Backups are encrypted with a passphrase you choose, so they can be "
                    "restored on a new computer. If you lose the passphrase, the backups can’t "
                    "be opened: it can’t be recovered. Keys and bank logins are never in them."
                )
            )
        )
        dform.addWidget(self.export_button)
        dform.addWidget(self.restore_button)
        dform.addWidget(theme.caption(QLabel("Exports are readable files, not encrypted.")))
        dform.addWidget(self.plain_csv)
        dform.addWidget(self.plain_pdf)
        self.lock = QCheckBox("Lock with a password: Pyggy asks for it when it opens")
        self.lock.toggled.connect(self._lock_changed)
        dform.addWidget(self.lock)
        self.delete_all = QPushButton("Delete all data…")
        self.delete_all.setProperty("kind", "danger")
        self.delete_all.clicked.connect(self.delete_everything)
        dform.addWidget(self.delete_all)
        layout.addWidget(data)
        sync = QGroupBox("Syncing")
        sl = QVBoxLayout(sync)
        self.auto_sync = QCheckBox("Sync when Pyggy starts and every 6 hours while it’s open")
        self.auto_sync.toggled.connect(self._auto_changed)
        self.tray = QCheckBox("Keep running in the system tray when the window is closed")
        self.tray.toggled.connect(self._tray_changed)
        self.login = QCheckBox("Start Pyggy (in the tray) when I log in")
        self.login.toggled.connect(self._login_changed)
        self.tray_note = theme.caption(QLabel())
        for w in (self.auto_sync, self.tray, self.login, self.tray_note):
            sl.addWidget(w)
        layout.addWidget(sync)

        homes = QGroupBox("Homes")
        hl2 = QVBoxLayout(homes)
        self.buy_tab = QCheckBox("Buy a home tab: for when you’re looking")
        self.property_tab = QCheckBox("Property tab: for homes and land you already own")
        for box, key in ((self.buy_tab, "buy"), (self.property_tab, "property")):
            box.toggled.connect(lambda on, k=key: self._homes_changed(k, on))
            hl2.addWidget(box)
        hl2.addWidget(QLabel("Towns to watch (the same list as Buy a home, By town)"))
        self.towns_holder = QVBoxLayout()
        hl2.addLayout(self.towns_holder)
        self.towns_widget: Any = None
        layout.addWidget(homes)

        self.assume = QGroupBox("Assumptions (every tab marked “est.” uses these)")
        aform = QFormLayout(self.assume)
        self.assume_fields: dict[str, QLineEdit] = {}
        for key, title, default in ASSUMPTIONS:
            edit = QLineEdit()
            edit.setPlaceholderText(default)
            self.assume_fields[key] = edit
            aform.addRow(title, edit)
        arow = QHBoxLayout()
        arow.addWidget(button("Save assumptions", self._save_assumptions, kind="primary"))
        arow.addWidget(button("Reset to defaults", self._reset_assumptions))
        arow.addStretch()
        aform.addRow(arow)
        layout.addWidget(self.assume)

        self.household = QGroupBox("Household")
        hl = QVBoxLayout(self.household)
        self.household_text = QLabel()
        self.household_text.setWordWrap(True)
        hl.addWidget(self.household_text)
        self.care_row = QWidget()
        cr = QHBoxLayout(self.care_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.addWidget(QLabel("Childcare ends"))
        from PySide6.QtWidgets import QDateEdit

        self.care_end = QDateEdit()
        self.care_end.setCalendarPopup(True)
        self.care_end.setDisplayFormat("MMMM yyyy")
        self.care_end.dateChanged.connect(self._care_end_changed)
        cr.addWidget(self.care_end)
        cr.addWidget(QLabel("After this, it’s left out of later years."))
        cr.addStretch()
        hl.addWidget(self.care_row)
        self.share_row = QWidget()
        sr = QHBoxLayout(self.share_row)
        sr.setContentsMargins(0, 0, 0, 0)
        self.share_label = QLabel("Your share of joint accounts")
        sr.addWidget(self.share_label)
        from PySide6.QtWidgets import QSpinBox

        self.share_spin = QSpinBox()
        self.share_spin.setRange(0, 100)
        self.share_spin.setSuffix("%")
        self.share_spin.editingFinished.connect(self._share_changed)
        sr.addWidget(self.share_spin)
        self.share_note = QLabel("")
        sr.addWidget(self.share_note)
        sr.addStretch()
        hl.addWidget(self.share_row)
        hl.addWidget(button("Redo the interview", self._interview))
        hl.addWidget(
            button("Your profile: what Pyggy has worked out", lambda: window.go_to("your-profile"))
        )
        hl.addWidget(button("Paychecks and other details", lambda: window.go_to("profile")))
        layout.addWidget(self.household)

        self.rsu = QGroupBox("RSU grant (for the What if view; never counted in net worth)")
        rform = QFormLayout(self.rsu)
        self.rsu_fields: dict[str, QLineEdit] = {}
        for key, title in (
            ("total_shares", "Shares granted"),
            ("years", "Vesting years"),
            ("first_year", "First vesting year"),
            ("vested_years", "Years already vested"),
            ("price", "Share price today"),
            ("shares_outstanding", "Company shares outstanding (optional)"),
            ("state_rate", "State income tax rate on pay, % (optional)"),
        ):
            edit = QLineEdit()
            self.rsu_fields[key] = edit
            rform.addRow(title, edit)
        rform.addRow(button("Save grant", self._save_rsu))
        layout.addWidget(self.rsu)

        ai = QGroupBox("Assistant")
        al = QHBoxLayout(ai)
        self.assistant_switch = ToggleSwitch(False, "Assistant")
        self.assistant_switch.toggled.connect(self._assistant_toggled)
        al.addWidget(self.assistant_switch)
        al.addWidget(
            theme.caption(
                QLabel(
                    "Adds the Assistant tab and an “Ask about this” button on your money tabs. "
                    "It runs on this computer only."
                )
            ),
            1,
        )
        al.addWidget(
            button("Assistant settings \u203a", lambda: window.open_sub("assistant-settings"))
        )
        layout.addWidget(ai)

        about = QGroupBox("About")
        about_lay = QHBoxLayout(about)
        about_text = theme.caption(QLabel(window.about_text()))
        about_text.setWordWrap(True)
        about_lay.addWidget(about_text, 1)
        layout.addWidget(about)
        layout.addStretch()
        self._syncing = False

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        """Buttons and drop-downs at their natural width, left-aligned, not stretched."""
        super().showEvent(event)
        if getattr(self, "_sized", False):
            return
        self._sized = True
        for w in self.findChildren(QPushButton) + self.findChildren(QComboBox):
            parent = w.parentWidget()
            lay = parent.layout() if parent is not None else None
            if isinstance(lay, QVBoxLayout) and lay.indexOf(w) >= 0:
                lay.setAlignment(w, Qt.AlignmentFlag.AlignLeft)
            if isinstance(w, QComboBox):
                w.setMaximumWidth(320)

    def _assistant_toggled(self, on: bool) -> None:
        if getattr(self, "_syncing", False):
            return
        from pyggy.assistant import session

        def work(db: Any) -> None:
            s = session.load_settings(db)
            session.save_settings(
                db,
                session.AssistantSettings(
                    on, s.provider, s.model, s.single_purchases, s.keep_chats
                ),
            )

        self.window_ref.write(
            work, "Assistant on." if on else "Assistant off. Past chats are kept."
        )

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self.assistant_switch.blockSignals(True)
        self.assistant_switch.setChecked(bool((snapshot.assistant or {}).get("enabled")))
        self.assistant_switch.blockSignals(False)
        ctx = self.window_ref.ctx
        self._syncing = True
        enabled = self.window_ref.enabled_tab_ids()
        for tab_id, box in self.tab_boxes.items():
            box.setChecked(tab_id in enabled)
        self.theme.setCurrentIndex(max(0, self.theme.findData(self.window_ref.theme_mode())))
        self.theme_name.setCurrentIndex(
            max(0, self.theme_name.findData(self.window_ref.theme_choice()))
        )
        self._syncing = False
        self._syncing = True
        from PySide6.QtWidgets import QSystemTrayIcon

        from pyggy import autostart

        self.auto_sync.setChecked(self.window_ref.pref_bool("auto_sync", True))
        tray_ok = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray.setEnabled(tray_ok)
        self.tray.setChecked(tray_ok and self.window_ref.pref_bool("tray", False))
        self.login.setEnabled(tray_ok)
        self.login.setChecked(autostart.is_enabled())
        self.tray_note.setText(
            ""
            if tray_ok
            else "No system tray found. On GNOME, install the "
            "“AppIndicator and KStatusNotifierItem Support” extension to "
            "use tray mode."
        )
        self.hide_on_open.setChecked(self.window_ref.pref_bool("hide_on_open", False))
        from pyggy.services import lock as lock_service

        self.lock.setChecked(lock_service.is_locked() and not ctx.is_demo)
        self.lock.setEnabled(not ctx.is_demo)
        homes = self.window_ref.homes()
        self._show_towns(snapshot)
        firsts = fmt.first_names(snapshot.profile)
        two = snapshot.two_people
        self.share_row.setVisible(two)
        if two:
            self.share_label.setText(f"{firsts[1]}’s share of joint accounts")
            self.share_note.setText(
                f"{firsts[2]} has the rest. The two views always add up to Together."
            )

            def show_share(value: Any) -> None:
                self.share_spin.blockSignals(True)
                self.share_spin.setValue(round(float(value) * 100))
                self.share_spin.blockSignals(False)

            from pyggy.services import people as people_service

            self.window_ref.read(lambda db: people_service.joint_share(db, 1), show_share)
        care = (snapshot.profile or {}).get("childcare") or {}
        has_care = (snapshot.profile or {}).get("has_kids") == "Yes" and bool(care.get("monthly"))
        self.care_row.setVisible(has_care)
        if has_care and care.get("ends"):
            from PySide6.QtCore import QDate

            y, m, d = (int(x) for x in str(care["ends"]).split("-"))
            self.care_end.setDate(QDate(y, m, d))
        self.buy_tab.setChecked(homes["buy"])
        self.property_tab.setChecked(homes["property"])
        from pyggy.ui.motion import system_prefers_reduced_motion

        self.reduce_motion.setChecked(self.window_ref.pref_bool("reduce_motion", False))
        if system_prefers_reduced_motion():
            self.reduce_motion.setText("Reduce motion (your computer asks for this already)")
        saved = snapshot.assumptions or {}
        for key, _title, _default in ASSUMPTIONS:
            value = saved.get(key)
            if value is None:
                self.assume_fields[key].clear()
            else:
                number = Decimal(str(value))
                self.assume_fields[key].setText(
                    f"{number * 100:g}" if key in PERCENT_KEYS else f"{number:g}"
                )
        self._syncing = False
        changed = len(saved)
        self.window_ref.tab_title.setToolTip("")
        line = "Your data stays on this computer. " + (
            "Every assumption is at its default, and local AI is off."
            if not changed
            else f"You’ve changed {changed} assumption{'s' if changed != 1 else ''} from the "
            "default, so estimates on other tabs will move."
        )
        self.summary.setText(line)
        p = snapshot.profile or {}
        partner = p.get("partner") if isinstance(p.get("partner"), dict) else None
        names = " and ".join(
            n
            for n in (str(p.get("name", "")), str(partner.get("name", "")) if partner else "")
            if n
        )
        self.household_text.setText(
            f"Names: {names or '–'}\nState: {p.get('state', '–')}\n"
            f"Retirement spending goal: ${p.get('retirement_spending_goal', '–')} a year"
        )
        rsu = snapshot.holdings.rsu_settings if snapshot.holdings else {}
        for key, edit in self.rsu_fields.items():
            edit.setText(str(rsu.get(key, "")))
        if ctx.is_demo:
            self.data_info.setText(
                "Demo mode: fictional data in a throwaway database, deleted when you quit. "
                "Backups are turned off."
            )
        else:
            self.data_info.setText(
                f"Encrypted database: {ctx.db_path}\nKey stored in: "
                f"{'your OS keychain' if ctx.key_source == 'keychain' else 'your passphrase'}"
            )
        for b in (
            self.export_button,
            self.restore_button,
            self.backup_now_button,
            self.weekly,
            self.delete_all,
        ):
            b.setEnabled(not ctx.is_demo)
        if not ctx.is_demo:

            def show_weekly(on: Any) -> None:
                self._syncing = True
                self.weekly.setChecked(bool(on))
                self._syncing = False

            self.window_ref.read(
                lambda db: planning.get_setting(db, "weekly_backup", False), show_weekly
            )
        self._show_backup_time()

    def _share_changed(self) -> None:
        from pyggy.services import people as people_service

        value = str(self.share_spin.value() / 100)
        self.window_ref.write(
            lambda db: planning.set_setting(db, people_service.SHARE_SETTING, value),
            f"Joint accounts: {self.share_spin.value()}% and {100 - self.share_spin.value()}%.",
        )

    def _care_end_changed(self) -> None:
        if self._syncing:
            return
        d = self.care_end.date()
        ends = f"{d.year():04d}-{d.month():02d}-01"

        def work(db: Database) -> None:
            profile = planning.get_setting(db, "profile", {}) or {}
            care = dict(profile.get("childcare") or {})
            care["ends"] = ends
            profile["childcare"] = care
            planning.set_setting(db, "profile", profile)

        self.window_ref.write(work, f"Childcare ends {d.toString('MMMM yyyy')}.")

    def _show_towns(self, snapshot: AppSnapshot) -> None:
        from pyggy.ui.question_widgets import ListAnswer
        from pyggy.ui.setup import _town_suggestions
        from pyggy.viewmodels.questions import BY_ID, STATE_CODES

        if self.towns_widget is not None:
            return
        towns = [
            {"name": t.name, "state": t.state}
            for t in (snapshot.home.towns if snapshot.home else ())
        ]
        profile_state = str((snapshot.profile or {}).get("state") or "")
        self.towns_widget = ListAnswer(
            BY_ID["towns"],
            towns,
            towns=True,
            suggestions=_town_suggestions(snapshot),
            default_state=lambda: (
                profile_state if profile_state else next(iter(STATE_CODES.values()), "")
            ),
        )
        self.towns_widget.changed.connect(self._save_towns)
        self.towns_holder.addWidget(self.towns_widget)

    def _save_towns(self) -> None:
        towns = self.towns_widget.value() if self.towns_widget else []

        def work(db: Database) -> None:
            old = {
                f"{t.get('name', '').lower()}|{t.get('state', '').upper()}": t
                for t in (planning.get_setting(db, "towns", []) or [])
            }
            merged = [
                {**old.get(f"{t['name'].lower()}|{t['state'].upper()}", {}), **t} for t in towns
            ]  # keeps commute times and other details
            planning.set_setting(db, "towns", merged)

        self.window_ref.write(work, f"Towns to watch: {len(towns)}.")

    def _homes_changed(self, key: str, on: bool) -> None:
        if self._syncing:
            return
        homes = dict(self.window_ref.homes())
        homes[key] = on

        def work(db: Database) -> None:
            profile = planning.get_setting(db, "profile", {}) or {}
            profile["homes"] = homes
            planning.set_setting(db, "profile", profile)

        name = "Buy a home" if key == "buy" else "Property"
        self.window_ref.write(work, f"{name} tab {'on' if on else 'off'}.")

    def _reduce_motion_changed(self, on: bool) -> None:
        if self._syncing:
            return
        from pyggy.ui.motion import motion

        self.window_ref.prefs.setValue("reduce_motion", on)
        motion().set_user_reduce(on)
        self.window_ref.notify("Motion is off." if on else "Motion is on.")

    def _replay_opening(self) -> None:
        from pyggy.ui.motion import motion

        if motion().reduced:
            self.window_ref.notify("Reduce motion is on, so there's nothing to replay.")
            return
        self.window_ref.go_to("finances")
        motion().replay_opening()

    def _auto_changed(self, on: bool) -> None:
        if not self._syncing:
            self.window_ref.set_auto_sync(on)

    def _tray_changed(self, on: bool) -> None:
        if not self._syncing:
            self.window_ref.set_tray(on)

    def _login_changed(self, on: bool) -> None:
        if self._syncing:
            return
        from pyggy import autostart

        try:
            autostart.set_enabled(on)
        except OSError as exc:
            QMessageBox.warning(self, "Start at login", str(exc))
            return
        if on and not self.tray.isChecked():
            self.tray.setChecked(True)
        self.window_ref.notify("Pyggy will start at login." if on else "Start at login is off.")

    def _interview(self) -> None:
        self.window_ref.show_setup("questions")

    def _save_assumptions(self) -> None:
        values = {}
        for key, _title, _default in ASSUMPTIONS:
            text = self.assume_fields[key].text().strip().replace("%", "").replace("$", "")
            if text:
                try:
                    number = Decimal(text.replace(",", ""))
                except ArithmeticError:
                    QMessageBox.warning(self, "Assumptions", f"Not a number: {text}")
                    return
                values[key] = str(number / 100 if key in PERCENT_KEYS else number)
        self.window_ref.write(
            lambda db: planning.set_setting(db, "assumptions", values),
            "Assumptions saved. Estimates on other tabs will move.",
        )

    def _reset_assumptions(self) -> None:
        self.window_ref.write(
            lambda db: planning.set_setting(db, "assumptions", {}),
            "Assumptions are back to their defaults.",
        )

    def _save_rsu(self) -> None:
        values = {
            k: e.text().strip().replace(",", "")
            for k, e in self.rsu_fields.items()
            if e.text().strip()
        }
        self.window_ref.write(
            lambda db: planning.set_setting(db, "rsu", values),
            "RSU grant saved. See Investments, What if.",
        )

    def _lock_changed(self, on: bool) -> None:
        if self._syncing:
            return
        from pyggy.services import lock as lock_service

        ctx = self.window_ref.ctx
        if on == lock_service.is_locked():
            return
        try:
            if on:
                password = ask_text(
                    self,
                    "Lock with a password",
                    f"Choose a password of at least {lock_service.MIN_PASSWORD} characters. "
                    "Pyggy will ask for it every time it opens.\n\nNobody can reset it, not "
                    "even Pyggy. If you forget it, the only way back is a backup.",
                    secret=True,
                    confirm=True,
                )
                if not password:
                    raise _CancelledError
                self.window_ref.background.wait(10_000)
                lock_service.set_password(ctx, password)
                self.window_ref.notify("Locked. Pyggy will ask for the password when it opens.")
            else:
                if (
                    QMessageBox.question(
                        self,
                        "Remove the password",
                        "Pyggy will open without asking. The data stays encrypted, with the key "
                        "kept in your computer’s password store.",
                    )
                    != QMessageBox.StandardButton.Yes
                ):
                    raise _CancelledError
                self.window_ref.background.wait(10_000)
                lock_service.remove_password(ctx)
                self.window_ref.notify("Password removed.")
        except _CancelledError:
            pass
        except Exception as exc:
            QMessageBox.warning(self, "Lock with a password", str(exc))
        self._syncing = True
        self.lock.setChecked(lock_service.is_locked())
        self._syncing = False

    def _tabs_changed(self) -> None:
        if self._syncing:
            return
        chosen = [tab_id for tab_id, box in self.tab_boxes.items() if box.isChecked()]
        self.window_ref.set_enabled_tabs(chosen)

    def export_csv(self) -> None:
        from datetime import date as _date

        from pyggy.exporting.csv_export import export_csv

        if (
            QMessageBox.question(
                self,
                "Export CSV files",
                "CSV files are not encrypted: anyone who opens the folder can read them. "
                "API keys are never included. Continue?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        base = QFileDialog.getExistingDirectory(
            self, "Choose a folder for the export", str(Path.home())
        )
        if not base:
            return
        folder = Path(base) / f"pyggy-export-{_date.today():%Y-%m-%d}"  # noqa: DTZ011

        def work(db: Database) -> dict[str, int]:
            return export_csv(db, folder)

        self.window_ref.read(
            work,
            lambda counts: self.window_ref.notify(
                f"Exported {counts['transactions.csv']} transactions and "
                f"{counts['accounts.csv']} accounts to {folder}."
            ),
        )

    def export_pdf(self) -> None:
        from pyggy.ui.report import write_pdf

        snap = self.window_ref.snapshot
        if snap is None:
            return
        if (
            QMessageBox.question(
                self,
                "Export a PDF summary",
                "The PDF is not encrypted: anyone who opens it can read your figures. Continue?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export a PDF summary", str(Path.home() / "pyggy-summary.pdf"), "PDF (*.pdf)"
        )
        if not path:
            return
        write_pdf(snap, Path(path))
        self.window_ref.notify(f"Saved the summary to {path}. It isn't encrypted.")

    def export(self) -> None:
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Export encrypted backup",
            f"pyggy{BACKUP_SUFFIX}",
            f"pyggy backup (*{BACKUP_SUFFIX})",
        )
        if not name:
            return
        dest = Path(name if name.endswith(BACKUP_SUFFIX) else name + BACKUP_SUFFIX)
        passphrase = ask_text(
            self,
            "Backup passphrase",
            f"Choose a passphrase of at least {MIN_PASSPHRASE_LENGTH} characters. "
            "Without it the backup cannot be opened, and it cannot be recovered.",
            secret=True,
            confirm=True,
        )
        if not passphrase:
            return
        store = self.window_ref.ctx.secrets

        def work(db: Database) -> str:
            info = export_backup(db, dest, passphrase, store)
            from pyggy.storage.repos import planning as _planning

            _planning.set_setting(
                db,
                "last_backup",
                info.created_at.astimezone().strftime("%b %d, %I:%M %p").replace(" 0", " "),
            )
            return f"Backup saved to {dest} ({info.secret_count} secret(s) included)."

        self.window_ref.read(work, self.window_ref.notify)

    def restore(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, "Restore from backup", "", f"pyggy backup (*{BACKUP_SUFFIX})"
        )
        if not name:
            return
        source = Path(name)
        passphrase = ask_text(self, "Backup passphrase", "Passphrase for this backup:", secret=True)
        if not passphrase:
            return
        try:
            info = read_backup_info(source, passphrase)
        except Exception as exc:
            QMessageBox.warning(self, "Restore", str(exc))
            return
        if (
            QMessageBox.question(
                self,
                "Restore",
                f"Restore the backup made on {info.created_at:%b %d, %Y}? Your current database "
                "is kept beside it as a “before-restore” copy. pyggy will close when done.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        ctx = self.window_ref.ctx
        if ctx.key_source != "keychain":
            QMessageBox.information(
                self,
                "Restore",
                "Restoring with a passphrase-protected database isn't supported yet.",
            )
            return
        key = new_key()
        self.window_ref.background.wait()
        try:
            restore_backup(source, passphrase, ctx.db_path, key, ctx.secrets)
        except Exception as exc:
            QMessageBox.warning(self, "Restore failed", f"Nothing was changed. {exc}")
            return
        try:
            ctx.secrets.set(DB_KEY, key)
        except Exception as exc:  # the old database and its key are still intact
            QMessageBox.critical(
                self,
                "Restore",
                f"The backup was restored but its key couldn't be saved to the keychain ({exc})."
                f" Your previous database is beside it as “{ctx.db_path.name}.before-restore-…”;"
                " rename it back to recover.",
            )
            self.window_ref.close()
            return
        QMessageBox.information(self, "Restore", "Restored. Please start pyggy again.")
        self.window_ref.close()

    # --- Back up now, weekly backups, Delete all data -----------------------------------

    def _show_backup_time(self) -> None:
        from pyggy.services.data_admin import last_backup

        def done(when: Any) -> None:
            self.backup_time.setText(
                "Last backup: never"
                if when is None
                else f"Last backup: {fmt.when_short(when, utcnow_aware())}"
            )

        if not self.window_ref.ctx.is_demo:
            self.window_ref.read(last_backup, done)

    def _ensure_backup_passphrase(self) -> bool:
        from pyggy.storage.secrets import BACKUP_PASSPHRASE

        store = self.window_ref.ctx.secrets
        if store.get(BACKUP_PASSPHRASE):
            return True
        passphrase = ask_text(
            self,
            "Backup passphrase",
            f"Choose a passphrase of at least {MIN_PASSPHRASE_LENGTH} characters. Pyggy keeps "
            "it in this computer’s password store so it can back up without asking. Write it "
            "down somewhere safe: you need it to restore on a new computer, and if it’s lost "
            "it can’t be recovered.",
            secret=True,
            confirm=True,
        )
        if not passphrase or len(passphrase) < MIN_PASSPHRASE_LENGTH:
            return False
        store.set(BACKUP_PASSPHRASE, passphrase)
        return True

    def _backup_folder(self) -> Path:
        saved = self.window_ref.prefs.value("backup_folder", "")
        return Path(str(saved)) if saved else Path.home() / "Pyggy backups"

    def backup_now(self) -> None:
        from pyggy.services.data_admin import backup_now

        if not self._ensure_backup_passphrase():
            return
        folder = self._backup_folder()
        if not self.window_ref.prefs.value("backup_folder", ""):
            chosen = QFileDialog.getExistingDirectory(
                self, "Where should backups go?", str(folder.parent)
            )
            if not chosen:
                return
            folder = Path(chosen) / "Pyggy backups"
            self.window_ref.prefs.setValue("backup_folder", str(folder))
        store = self.window_ref.ctx.secrets
        self.backup_now_button.setEnabled(False)
        self.backup_time.setText("Backing up…")

        def done(result: Any) -> None:
            self.backup_now_button.setEnabled(True)
            dest, when = result
            self.backup_time.setText(f"Last backup: {fmt.when_short(when, utcnow_aware())}")
            self.window_ref.notify(f"Backed up to {dest}.")

        self.window_ref.read(lambda db: backup_now(db, store, folder), done)

    def _weekly_changed(self, on: bool) -> None:
        if self._syncing:
            return
        if on and not self._ensure_backup_passphrase():
            self._syncing = True
            self.weekly.setChecked(False)
            self._syncing = False
            return
        self.window_ref.write(
            lambda db: planning.set_setting(db, "weekly_backup", on),
            "Weekly backups on." if on else "Weekly backups off.",
        )

    def delete_everything(self) -> None:
        from pyggy.paths import salt_path
        from pyggy.services.data_admin import delete_everything

        typed = ask_text(
            self,
            "Delete all data",
            "This removes Pyggy’s database from this computer, its key, and every saved key "
            "and bank token. Backups and exports you saved elsewhere are not deleted: remove "
            "those yourself if you want them gone.\n\nType DELETE to confirm.",
        )
        if (typed or "").strip() != "DELETE":
            return
        ctx = self.window_ref.ctx
        self.window_ref.background.wait()
        try:
            removed = delete_everything(ctx.db_path, salt_path(), ctx.secrets)
        except Exception as exc:
            QMessageBox.warning(self, "Delete all data", f"Something couldn’t be removed: {exc}")
            return
        QMessageBox.information(
            self,
            "Delete all data",
            f"Removed {len(removed)} item(s). Backups and exports saved elsewhere are still "
            "there. Pyggy will close now.",
        )
        self.window_ref.close()


def utcnow_aware() -> Any:
    from datetime import UTC, datetime

    return datetime.now(UTC)


class _CancelledError(Exception):
    """The person backed out of a dialog."""
