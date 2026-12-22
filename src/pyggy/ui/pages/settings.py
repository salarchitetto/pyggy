"""Settings: which tabs to show, theme, backups."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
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
from pyggy.storage.secrets import DB_KEY
from pyggy.ui import theme
from pyggy.ui.design import tokens
from pyggy.ui.dialogs import ask_text
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class SettingsPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._syncing = False
        layout = QVBoxLayout(self)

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
        self.theme = QComboBox()
        for label, value in [("Match computer", "system"), ("Light", "light"), ("Dark", "dark")]:
            self.theme.addItem(label, value)
        self.theme.currentIndexChanged.connect(
            lambda: None if self._syncing else window.set_theme(mode=str(self.theme.currentData()))
        )
        form.addRow("&Light or dark", self.theme)
        self.start_mode = QComboBox()
        for label, value in [
            ("Ask each time", ""),
            ("Demo household", "demo"),
            ("My data", "real"),
        ]:
            self.start_mode.addItem(label, value)
        self.start_mode.currentIndexChanged.connect(self._start_mode_changed)
        form.addRow("On &start", self.start_mode)
        form.addRow(
            theme.caption(
                QLabel(
                    "Hide all amounts (for screen sharing): Ctrl+Shift+H, or Hide amounts "
                    "at the top."
                )
            )
        )
        layout.addWidget(look)

        data = QGroupBox("Your data")
        dform = QVBoxLayout(data)
        self.data_info = theme.caption(QLabel())
        dform.addWidget(self.data_info)
        self.export_button = QPushButton("&Export encrypted backup…")
        self.export_button.clicked.connect(self.export)
        self.restore_button = QPushButton("&Restore from backup…")
        self.restore_button.clicked.connect(self.restore)
        dform.addWidget(self.export_button)
        dform.addWidget(self.restore_button)
        layout.addWidget(data)
        about = QGroupBox("About")
        about_lay = QVBoxLayout(about)
        about_lay.addWidget(theme.caption(QLabel(window.about_text())))
        layout.addWidget(about)
        layout.addStretch()
        self._syncing = False

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        ctx = self.window_ref.ctx
        self._syncing = True
        enabled = self.window_ref.enabled_tab_ids()
        for tab_id, box in self.tab_boxes.items():
            box.setChecked(tab_id in enabled)
        self.theme.setCurrentIndex(max(0, self.theme.findData(self.window_ref.theme_mode())))
        self.theme_name.setCurrentIndex(
            max(0, self.theme_name.findData(self.window_ref.theme_choice()))
        )
        mode = str(self.window_ref.prefs.value("start_mode", "") or "")
        self.start_mode.setCurrentIndex(max(0, self.start_mode.findData(mode)))
        self._syncing = False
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
        self.export_button.setEnabled(not ctx.is_demo)
        self.restore_button.setEnabled(not ctx.is_demo)

    def _start_mode_changed(self) -> None:
        if self._syncing:
            return
        value = str(self.start_mode.currentData() or "")
        if value:
            self.window_ref.prefs.setValue("start_mode", value)
        else:
            self.window_ref.prefs.remove("start_mode")

    def _tabs_changed(self) -> None:
        if self._syncing:
            return
        chosen = [tab_id for tab_id, box in self.tab_boxes.items() if box.isChecked()]
        self.window_ref.set_enabled_tabs(chosen)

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
        include_keys = (
            QMessageBox.question(
                self,
                "Include API keys?",
                "Also include your API keys (Plaid, Tiingo, FRED)? Plaid bank connections are "
                "always included, so you won't need to re-link banks.",
            )
            == QMessageBox.StandardButton.Yes
        )
        store = self.window_ref.ctx.secrets

        def work(db: Database) -> str:
            info = export_backup(db, dest, passphrase, store, include_api_keys=include_keys)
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
