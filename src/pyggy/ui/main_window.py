"""Main window: sidebar navigation, one isolated host per tab, refresh, privacy toggle."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStackedWidget,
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
from pyggy.viewmodels.snapshot import AppSnapshot, build_app_snapshot

log = logging.getLogger(__name__)
T = TypeVar("T")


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
    def refresh(self) -> None:
        if self.background.busy:
            return
        self.refresh_action.setEnabled(False)
        self.status.setText("Refreshing…")
        ctx = self.ctx

        def build() -> AppSnapshot:
            with ctx.open_db() as db:
                return build_app_snapshot(db, utcnow(), ctx.mode)

        self.background.run(build, self._on_snapshot, self._on_refresh_error)

    def _on_snapshot(self, snapshot: AppSnapshot) -> None:
        self.snapshot = snapshot
        self.refresh_action.setEnabled(True)
        self._update_status()
        self._render_all()

    def _on_refresh_error(self, message: str, details: str) -> None:
        self.refresh_action.setEnabled(True)
        self.status.setText("Refresh failed")
        log.error("refresh failed: %s", details)
        QMessageBox.warning(self, "Refresh failed", message)

    def _update_status(self) -> None:
        if self.snapshot is None:
            return
        mode = "Demo (fictional data)" if self.ctx.is_demo else "My data"
        self.status.setText(
            f"{mode} · recalculated {fmt.as_of(self.snapshot.generated_at, utcnow())}"
        )

    def read(self, fn: Callable[[Database], T], on_done: Callable[[T], None]) -> None:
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
            QTimer.singleShot(0, self.refresh)

        self.read(fn, done)

    def notify(self, message: str) -> None:
        self.statusBar().showMessage(message, 8000)

    def _error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    # -- preferences --------------------------------------------------------
    def theme_name(self) -> str:
        return str(self.prefs.value("theme", "system"))

    def set_theme(self, name: str) -> None:
        self.prefs.setValue("theme", name)
        theme.set_theme(name)

    def _set_hidden(self, hidden: bool) -> None:
        self.ui_state = UiState(hide_amounts=hidden)
        self._render_all()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        self.background.wait(10_000)
        self.ctx.close()
        super().closeEvent(event)
