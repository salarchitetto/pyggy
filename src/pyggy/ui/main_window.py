"""Main window: sidebar navigation, one isolated host per tab, refresh, privacy toggle."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QToolBar,
    QWidget,
)

from pyggy import APP_NAME, __version__
from pyggy.context import AppContext
from pyggy.storage.db import Database, utcnow
from pyggy.ui import theme
from pyggy.ui.tab_host import TabHost, TabSpec, UiState
from pyggy.ui.workers import Background
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.refresh import RefreshResult, run_refresh
from pyggy.viewmodels.snapshot import AppSnapshot

log = logging.getLogger(__name__)
T = TypeVar("T")
SYNC_INTERVAL_MS = 6 * 60 * 60 * 1000  # decision 1: every 6 hours while open


class MainWindow(QMainWindow):
    def __init__(
        self,
        ctx: AppContext,
        specs: Sequence[TabSpec] | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__()
        from pyggy.ui.registry import TAB_SPECS

        self.ctx = ctx
        self.specs = tuple(specs if specs is not None else TAB_SPECS)
        self.prefs = settings or QSettings(APP_NAME, APP_NAME)
        self.background = Background(self)
        self.snapshot: AppSnapshot | None = None
        self.ui_state = UiState()
        self.hosts: dict[str, TabHost] = {}
        self._refreshing = False
        self._pending_refresh = False
        self._quitting = False
        self.last_sync_message = ""
        self.tray_icon: QSystemTrayIcon | None = None
        self.sync_timer = QTimer(self)
        self.sync_timer.setInterval(SYNC_INTERVAL_MS)
        self.sync_timer.timeout.connect(lambda: self.refresh(sync=True))

        title = f"{APP_NAME} {__version__}" + (" — DEMO (fictional data)" if ctx.is_demo else "")
        self.setWindowTitle(title)
        self.resize(1200, 780)

        self.sidebar = QListWidget()
        self.sidebar.setAccessibleName("Tabs")
        self.sidebar.setMaximumWidth(220)
        self.stack = QStackedWidget()
        self.loading = QLabel("Loading…")
        self.loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.loading)
        self.sidebar.currentRowChanged.connect(self._show_row)
        splitter = QSplitter()
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self.stack)
        splitter.setStretchFactor(1, 1)
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)
        self.setCentralWidget(central)

        self._build_actions()
        self.status = QLabel()
        self.statusBar().addPermanentWidget(self.status)
        self.set_theme(self.theme_name())
        self._rebuild_sidebar()
        self.set_auto_sync(self.pref_bool("auto_sync", True))
        self.set_tray(self.pref_bool("tray", False))

    # -- actions --------------------------------------------------------------
    def _build_actions(self) -> None:
        toolbar = QToolBar("Main")
        toolbar.setObjectName("main-toolbar")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        self.refresh_action = QAction("&Refresh", self)
        self.refresh_action.setShortcuts(
            [QKeySequence(QKeySequence.StandardKey.Refresh), QKeySequence("Ctrl+R")]
        )
        self.refresh_action.setToolTip("Reload data and recalculate (F5)")
        self.refresh_action.triggered.connect(self.refresh)
        toolbar.addAction(self.refresh_action)
        self.hide_action = QAction("&Hide amounts", self)
        self.hide_action.setCheckable(True)
        self.hide_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        self.hide_action.toggled.connect(self._set_hidden)
        toolbar.addAction(self.hide_action)

        view = self.menuBar().addMenu("&View")
        view.addAction(self.refresh_action)
        view.addAction(self.hide_action)
        help_menu = self.menuBar().addMenu("&Help")
        about = QAction("&About pyggy", self)
        about.triggered.connect(self._about)
        help_menu.addAction(about)
        for n in range(1, 10):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{n}"), self)
            shortcut.activated.connect(lambda n=n: self.sidebar.setCurrentRow(n - 1))

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About pyggy",
            f"pyggy {__version__} — local-first personal finance.\n\n"
            "Not financial advice: figures are facts and labelled estimates.\n\n"
            "MIT licensed. Uses Qt for Python (PySide6) under the LGPL v3; Qt libraries are "
            "dynamically linked and replaceable. Third-party licences are in the 'licenses' "
            "folder next to the program.",
        )

    # -- tabs -----------------------------------------------------------------
    def enabled_tab_ids(self) -> set[str]:
        saved = self.prefs.value("enabled_tabs")
        if saved is None:
            return {s.id for s in self.specs if s.default_on}
        ids = set(saved if isinstance(saved, list) else [saved]) if saved else set()
        return ids | {s.id for s in self.specs if not s.toggleable}

    def set_enabled_tabs(self, ids: Sequence[str]) -> None:
        self.prefs.setValue("enabled_tabs", list(ids))
        self._rebuild_sidebar()

    def visible_specs(self) -> list[TabSpec]:
        enabled = self.enabled_tab_ids()
        return [s for s in self.specs if s.id in enabled or not s.toggleable]

    def _rebuild_sidebar(self) -> None:
        current = self.current_tab_id()
        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        for spec in self.visible_specs():
            item = QListWidgetItem(spec.title)
            item.setData(Qt.ItemDataRole.UserRole, spec.id)
            self.sidebar.addItem(item)
        self.sidebar.blockSignals(False)
        ids = [s.id for s in self.visible_specs()]
        self.sidebar.setCurrentRow(ids.index(current) if current in ids else 0)
        self._update_review_badge()

    def current_tab_id(self) -> str | None:
        item = self.sidebar.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _show_row(self, row: int) -> None:
        item = self.sidebar.item(row)
        if item is None:
            return
        tab_id = str(item.data(Qt.ItemDataRole.UserRole))
        host = self.hosts.get(tab_id)
        if host is None:
            spec = next(s for s in self.specs if s.id == tab_id)
            host = TabHost(spec, self)
            self.hosts[tab_id] = host
            self.stack.addWidget(host)
        if self.snapshot is not None:
            host.show_snapshot(self.snapshot, self.ui_state)
            self.stack.setCurrentWidget(host)
        else:
            self.stack.setCurrentWidget(self.loading)

    def _render_all(self) -> None:
        if self.snapshot is None:
            return
        for tab_id, host in self.hosts.items():
            if tab_id in {s.id for s in self.visible_specs()}:
                host.show_snapshot(self.snapshot, self.ui_state)
        current = self.current_tab_id()
        if current in self.hosts:
            self.stack.setCurrentWidget(self.hosts[current])
        self._update_review_badge()

    def _update_review_badge(self) -> None:
        count = len(self.snapshot.review) if self.snapshot else 0
        for row in range(self.sidebar.count()):
            item = self.sidebar.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == "review":
                item.setText(f"Review ({count})" if count else "Review")

    # -- data -----------------------------------------------------------------
    def refresh(self, sync: bool = True) -> None:
        """Recalculate. With ``sync`` (the default, e.g. F5), sync linked banks first."""
        if self._refreshing:
            self._pending_refresh = True
            return
        self._refreshing = True
        self.refresh_action.setEnabled(False)
        self.status.setText(
            "Syncing and refreshing…" if sync and not self.ctx.is_demo else "Refreshing…"
        )
        ctx = self.ctx

        def task() -> RefreshResult:
            return run_refresh(ctx, sync=sync)

        self.background.run(task, self._on_refresh, self._on_refresh_error)

    def _on_refresh(self, result: RefreshResult) -> None:
        self._refreshing = False
        self.snapshot = result.snapshot
        self.refresh_action.setEnabled(True)
        self._update_status()
        self._render_all()
        if result.synced:
            self.last_sync_message = result.summary()
            self.notify(self.last_sync_message)
            self._update_status()
            reauth = [o.connection.institution for o in result.outcomes if o.needs_reauth]
            if reauth and self.isVisible():
                QMessageBox.information(
                    self,
                    "Reconnect needed",
                    "Sign in again for: " + ", ".join(reauth) + ".\nGo to Connections and "
                    "click Reconnect. This reuses the same Plaid login (free).",
                )
        if self._pending_refresh:
            self._pending_refresh = False
            QTimer.singleShot(0, lambda: self.refresh(sync=False))

    def _on_refresh_error(self, message: str, details: str) -> None:
        self._refreshing = False
        self.refresh_action.setEnabled(True)
        self.status.setText("Refresh failed")
        log.error("refresh failed: %s", details)
        QMessageBox.warning(self, "Refresh failed", message)

    def _update_status(self) -> None:
        if self.snapshot is None:
            return
        mode = "Demo (fictional data)" if self.ctx.is_demo else "My data"
        parts = [mode, f"recalculated {fmt.as_of(self.snapshot.generated_at, utcnow())}"]
        if not self.ctx.is_demo:
            last = self.snapshot.last_sync
            parts.append(
                f"banks synced {fmt.as_of(last, utcnow())}" if last else "no banks synced yet"
            )
        self.status.setText(" · ".join(parts))

    def read(self, fn: Callable[[Database], T], on_done: Callable[[T], Any]) -> None:
        """Run ``fn`` with its own database connection off the UI thread."""
        ctx = self.ctx

        def task() -> T:
            with ctx.open_db() as db:
                return fn(db)

        self.background.run(task, on_done, lambda msg, _d: self._error("Something failed", msg))

    def write(self, fn: Callable[[Database], Any], message: str = "Saved.") -> None:
        """Change data off the UI thread, then refresh everything."""

        def done(_result: Any) -> None:
            self.notify(message)
            QTimer.singleShot(0, lambda: self.refresh(sync=False))

        self.read(fn, done)

    def notify(self, message: str) -> None:
        self.statusBar().showMessage(message, 8000)

    def _error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    # -- preferences --------------------------------------------------------
    def pref_bool(self, key: str, default: bool) -> bool:
        return bool(self.prefs.value(key, default, type=bool))

    def theme_name(self) -> str:
        return str(self.prefs.value("theme", "system"))

    def set_theme(self, name: str) -> None:
        self.prefs.setValue("theme", name)
        theme.set_theme(name)

    def _set_hidden(self, hidden: bool) -> None:
        self.ui_state = UiState(hide_amounts=hidden)
        self._render_all()

    def set_auto_sync(self, on: bool) -> None:
        self.prefs.setValue("auto_sync", on)
        if on and not self.ctx.is_demo:
            self.sync_timer.start()
        else:
            self.sync_timer.stop()

    def set_tray(self, on: bool) -> None:
        self.prefs.setValue("tray", on)
        available = QSystemTrayIcon.isSystemTrayAvailable()
        if on and available and self.tray_icon is None:
            icon = QSystemTrayIcon(QApplication.windowIcon() or QIcon(), self)
            icon.setToolTip("pyggy")
            menu = QMenu(self)
            menu.addAction("Open pyggy", self.show_from_tray)
            menu.addAction("Sync now", lambda: self.refresh(sync=True))
            menu.addSeparator()
            menu.addAction("Quit pyggy", self.quit_app)
            icon.setContextMenu(menu)
            icon.activated.connect(
                lambda reason: (
                    self.show_from_tray()
                    if reason == QSystemTrayIcon.ActivationReason.Trigger
                    else None
                )
            )
            icon.show()
            self.tray_icon = icon
        elif not on and self.tray_icon is not None:
            self.tray_icon.hide()
            self.tray_icon.deleteLater()
            self.tray_icon = None
        QApplication.setQuitOnLastWindowClosed(self.tray_icon is None)

    def show_from_tray(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._quitting = True
        self.close()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        if self.tray_icon is not None and not self._quitting:
            event.ignore()
            self.hide()
            self.tray_icon.showMessage(
                "pyggy is still running",
                "It keeps syncing in the tray. Right-click the icon to quit.",
            )
            return
        self.sync_timer.stop()
        self.background.wait(10_000)
        self.ctx.close()
        super().closeEvent(event)
