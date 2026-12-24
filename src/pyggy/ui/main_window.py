"""Main window: sidebar navigation, one isolated host per tab, refresh, privacy toggle."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QIcon,
    QKeySequence,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from pyggy import APP_NAME, __version__
from pyggy.context import AppContext
from pyggy.storage.db import Database, utcnow
from pyggy.ui import theme
from pyggy.ui.design import icons, tokens
from pyggy.ui.tab_host import TabHost, TabPage, TabSpec, UiState
from pyggy.ui.workers import Background
from pyggy.viewmodels import format as fmt
from pyggy.viewmodels.refresh import RefreshResult, run_refresh
from pyggy.viewmodels.snapshot import AppSnapshot

log = logging.getLogger(__name__)
T = TypeVar("T")
SYNC_INTERVAL_MS = 6 * 60 * 60 * 1000  # decision 1: every 6 hours while open
HISTORY_CHECK_MS = 5 * 60 * 1000  # while Plaid is still sending a bank's history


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
        from pyggy.ui.motion import motion

        motion().set_user_reduce(self.pref_bool("reduce_motion", False))
        motion().replay.connect(self._replay_opening)
        self.background = Background(self)
        self.snapshot: AppSnapshot | None = None
        self.ui_state = UiState()
        self.hosts: dict[str, TabHost] = {}
        self.sub_current: str | None = None  # a sub-page (Net worth, Invested, Your profile)
        self.by_person: dict[int, AppSnapshot] = {}  # two people: each person's view
        self.person_names: dict[int, str] = {}
        self.snapshot_listeners: list[Callable[[AppSnapshot], None]] = []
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
        min_w, min_h = tokens.size("min_window")
        self.setMinimumSize(min_w, min_h)
        self.resize(1440, 900)

        # Sidebar: wordmark, tabs with icons, household name at the bottom.
        self.side_panel = QWidget()
        self.side_panel.setObjectName("sidebar")
        side = QVBoxLayout(self.side_panel)
        side.setContentsMargins(8, 14, 8, 14)
        side.setSpacing(0)
        from pyggy.ui.widgets import Mascot

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(10, 0, 0, 10)
        brand_row.setSpacing(6)
        brand_row.addWidget(Mascot(30, head=True))
        brand = QLabel("Pyggy")
        brand.setObjectName("brand")
        brand_row.addWidget(brand)
        brand_row.addStretch()
        side.addLayout(brand_row)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("nav")
        self.sidebar.setAccessibleName("Tabs")
        self.sidebar.setIconSize(QSize(17, 17))
        self.sidebar.setSpacing(0)
        self.sidebar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sidebar.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.sidebar.currentRowChanged.connect(self._show_row)
        side.addWidget(self.sidebar, 1)
        self.household = QPushButton()
        self.household.setObjectName("householdLink")
        self.household.setFlat(True)
        self.household.setCursor(Qt.CursorShape.PointingHandCursor)
        self.household.setToolTip("Your profile: what Pyggy has worked out about your money")
        self.household.clicked.connect(lambda: self.open_sub("your-profile"))
        side.addWidget(self.household)

        # Title bar of the current tab: title, sync time, Hide amounts, Sync now.
        self.header = QWidget()
        bar = QHBoxLayout(self.header)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(tokens.space(2))
        self.tab_title = QLabel("")
        self.tab_title.setObjectName("tabTitle")
        self.status = QLabel()
        self.status.setProperty("muted", True)
        self.hide_button = QPushButton("Hide amounts")
        self.sync_button = QPushButton("Sync now")
        bar.addWidget(self.tab_title)
        from pyggy.ui.widgets import SegmentedSwitch

        self.people_switch = SegmentedSwitch(["Together"])  # Together / each person
        self.people_switch.changed.connect(self._person_changed)
        self.people_switch.hide()
        bar.addWidget(self.people_switch)
        self.header_slot = QHBoxLayout()  # a tab's own switch (e.g. Holdings / What if)
        self.header_slot.setContentsMargins(14, 0, 0, 0)
        bar.addLayout(self.header_slot)
        bar.addStretch(1)
        bar.addWidget(self.status)
        self.ask_button = QPushButton("Ask about this")
        self.ask_button.setToolTip("Ask the assistant about this tab. It runs on this computer.")
        self.ask_button.clicked.connect(self.toggle_ask)
        self.ask_button.hide()
        bar.addWidget(self.ask_button)
        bar.addWidget(self.hide_button)
        bar.addWidget(self.sync_button)

        self.stack = QStackedWidget()
        self.stack.setObjectName("pages")
        self.loading = QLabel("Loading…")
        self.loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.loading)

        main = QWidget()
        main.setObjectName("page")
        main_lay = QVBoxLayout(main)
        main_lay.setContentsMargins(8, 12, 16, 12)
        main_lay.setSpacing(tokens.space(2))
        main_lay.addWidget(self.header)
        from pyggy.ui.pages.finances import Banner

        self.signin_banner = Banner(self)
        self.signin_banner.hide()
        main_lay.addWidget(self.signin_banner)
        self.demo_banner = QFrame()
        self.demo_banner.setObjectName("demoBanner")
        db_lay = QHBoxLayout(self.demo_banner)
        db_lay.setContentsMargins(16, 6, 8, 6)
        db_lay.addWidget(
            QLabel(
                "You’re looking at sample data: a made-up household. Nothing here is real or saved."
            ),
            1,
        )
        own = QPushButton("Set up my own")
        own.setProperty("kind", "primary")
        own.clicked.connect(self._set_up_own)
        db_lay.addWidget(own)
        self.demo_banner.setVisible(ctx.is_demo)
        main_lay.addWidget(self.demo_banner)
        self.sync_banner = QLabel(
            "Updating balances and purchases. You’re seeing the last figures until it’s done."
        )
        self.sync_banner.setProperty("banner", "info")
        self.sync_banner.setContentsMargins(16, 6, 16, 6)
        self.sync_banner.hide()
        main_lay.addWidget(self.sync_banner)
        self.history_banner = QLabel("")
        self.history_banner.setProperty("banner", "info")
        self.history_banner.setWordWrap(True)
        self.history_banner.setContentsMargins(16, 6, 16, 6)
        self.history_banner.hide()
        main_lay.addWidget(self.history_banner)
        self.history_timer = QTimer(self)
        self.history_timer.setSingleShot(True)
        self.history_timer.timeout.connect(lambda: self.refresh(sync=True))
        from pyggy.ui.ask_panel import AskPanel

        self.content_row = QHBoxLayout()
        self.content_row.setSpacing(tokens.space(2))
        self.content_row.addWidget(self.stack, 1)
        self.ask_panel = AskPanel(self)
        self.content_row.addWidget(self.ask_panel)
        main_lay.addLayout(self.content_row, 1)
        self.main_area = main

        central = QWidget()
        central.setObjectName("page")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.side_panel)
        layout.addWidget(main, 1)
        self.root_stack = QStackedWidget()  # the app, or Setup filling the whole window
        self.root_stack.addWidget(central)
        self._app_view = central
        self.setup_view: QWidget | None = None
        self.setCentralWidget(self.root_stack)

        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._update_status)
        self._build_actions()
        theme.manager().changed.connect(self._theme_changed)
        theme.manager().set_theme(self.theme_choice(), self.theme_mode())
        self._apply_sidebar_size()
        self._rebuild_sidebar()
        self.set_auto_sync(self.pref_bool("auto_sync", True))
        self.set_tray(self.pref_bool("tray", False))
        from pyggy.ui.updates import UpdateController

        self.updates = UpdateController(self)  # app updates: the corner card and Settings

    # -- actions --------------------------------------------------------------
    def _build_actions(self) -> None:
        self.refresh_action = QAction("Sync now", self)
        self.refresh_action.setShortcuts(
            [QKeySequence(QKeySequence.StandardKey.Refresh), QKeySequence("Ctrl+R")]
        )
        self.refresh_action.triggered.connect(lambda: self.refresh(sync=True))
        self.refresh_action.changed.connect(
            lambda: self.sync_button.setEnabled(self.refresh_action.isEnabled())
        )
        self.addAction(self.refresh_action)
        self.sync_button.setToolTip("Sync linked banks and recalculate (F5)")
        self.sync_button.clicked.connect(self.refresh_action.trigger)

        self.hide_action = QAction("Hide amounts", self)
        self.hide_action.setCheckable(True)
        self.hide_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        self.hide_action.toggled.connect(self._set_hidden)
        self.addAction(self.hide_action)
        self.hide_button.setToolTip("Hide every amount, e.g. for screen sharing (Ctrl+Shift+H)")
        self.hide_button.clicked.connect(self.hide_action.toggle)

        for n in range(1, 10):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{n}"), self)
            shortcut.activated.connect(lambda n=n: self.sidebar.setCurrentRow(n - 1))

    def about_text(self) -> str:
        return (
            f"pyggy {__version__}, local-first personal finance.\n\n"
            "Not financial advice: figures are facts and labelled estimates.\n\n"
            "MIT licensed. Uses Qt for Python (PySide6) under the LGPL v3; Qt libraries are "
            "dynamically linked and replaceable. Figtree font under the SIL Open Font "
            "License 1.1. Third-party licences are in the 'licenses' folder next to the "
            "program."
        )

    def _about(self) -> None:
        QMessageBox.about(self, "About pyggy", self.about_text())

    # -- look -------------------------------------------------------------------
    def _theme_changed(self) -> None:
        self._apply_sidebar_size()
        self._rebuild_icons()

    def _apply_sidebar_size(self) -> None:
        small = theme.manager().small
        self.side_panel.setFixedWidth(tokens.size("sidebar_small" if small else "sidebar"))

    def _rebuild_icons(self) -> None:
        colors = theme.manager().colors
        for row in range(self.sidebar.count()):
            item = self.sidebar.item(row)
            spec = next(
                (s for s in self.specs if s.id == item.data(Qt.ItemDataRole.UserRole)), None
            )
            if spec is not None and spec.icon in icons.PATHS:
                item.setIcon(icons.icon(spec.icon, colors["muted"], colors["heroink"]))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        theme.manager().set_small(self.width() < tokens.size("small_below_width"))
        if hasattr(self, "ask_panel"):
            self.place_ask_panel()
        if hasattr(self, "updates"):
            self.updates.place()

    # -- Ask about this ----------------------------------------------------------
    def assistant_on(self) -> bool:
        return bool(self.snapshot and (self.snapshot.assistant or {}).get("enabled"))

    def update_ask(self) -> None:
        """The button shows on tabs with money on it when the assistant is on; an open panel
        follows the tab you move to."""
        from pyggy.ui.ask_panel import MONEY_TABS

        tab = self.current_tab_id() or ""
        money = self.assistant_on() and tab in MONEY_TABS
        self.ask_button.setVisible(money)
        if self.ask_panel.isVisible():
            if money and self.snapshot is not None:
                self.ask_panel.look_at(tab)
                self.ask_panel.chat.show_snapshot(
                    self.snapshot_for(tab), self.ui_state.hide_amounts
                )
            else:
                self.ask_panel.hide()
        self.place_ask_panel()

    def toggle_ask(self) -> None:
        if self.ask_panel.isVisible():
            self.ask_panel.close_panel()
            return
        self.ask_panel.open_for(self.current_tab_id() or "finances")
        self.place_ask_panel()

    def place_ask_panel(self) -> None:
        """Beside the tab from 1250 wide (the tab reflows); over it below that."""
        from pyggy.ui.ask_panel import OVERLAY_BELOW

        panel = self.ask_panel
        docked = self.content_row.indexOf(panel) >= 0
        if self.width() >= OVERLAY_BELOW:
            if not docked:
                panel.setParent(None)
                self.content_row.addWidget(panel)
                panel.setVisible(self._ask_open)
        else:
            if docked:
                self.content_row.removeWidget(panel)
                panel.setParent(self.main_area)
            area = self.main_area
            top = self.stack.y()
            panel.setGeometry(
                area.width() - panel.width() - 16, top, panel.width(), self.stack.height()
            )
            panel.setVisible(self._ask_open)
            if self._ask_open:
                panel.raise_()

    @property
    def _ask_open(self) -> bool:
        return not self.ask_panel.isHidden()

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
        homes = self.homes()
        assistant_on = bool(self.snapshot and (self.snapshot.assistant or {}).get("enabled"))
        return [
            s
            for s in self.specs
            if (s.id in enabled or not s.toggleable)
            and (not s.homes or homes.get(s.homes, False))
            and (s.id != "assistant" or assistant_on)
        ]

    def homes(self) -> dict[str, bool]:
        """Buy a home / Property visibility, from the profile (first run or Settings).
        Before any answer: Buy a home on, Property off."""
        saved = (self.snapshot.profile or {}).get("homes") if self.snapshot else None
        base = {"buy": True, "property": False}
        if isinstance(saved, dict):
            base.update({k: bool(v) for k, v in saved.items() if k in base})
        return base

    def _rebuild_sidebar(self) -> None:
        from pyggy.ui.tab_host import SIDEBAR_GROUPS

        current = self.current_tab_id()
        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        visible = {s.id: s for s in self.visible_specs()}
        placed: set[str] = set()
        for group, ids in SIDEBAR_GROUPS:
            specs = [visible[i] for i in ids if i in visible]
            if not specs:
                continue
            if group:
                head = QListWidgetItem(group)
                head.setFlags(Qt.ItemFlag.NoItemFlags)  # a plain label, not a button
                head.setData(Qt.ItemDataRole.UserRole + 1, "group")
                font = head.font()
                font.setPointSizeF(max(7.0, font.pointSizeF() * 0.85))
                head.setFont(font)
                head.setForeground(QColor(theme.manager().colors["muted"]))
                self.sidebar.addItem(head)
            for spec in specs:
                self._add_tab_item(spec)
                placed.add(spec.id)
        for spec in visible.values():  # anything not in a group goes at the end
            if spec.id not in placed:
                self._add_tab_item(spec)
        self.sidebar.blockSignals(False)
        self._rebuild_icons()
        row = self._row_of(current) if current else None
        self.sidebar.setCurrentRow(row if row is not None else (self._row_of("today") or 0))
        self._update_review_badge()

    def _add_tab_item(self, spec: TabSpec) -> None:
        item = QListWidgetItem(spec.title)
        item.setData(Qt.ItemDataRole.UserRole, spec.id)
        self.sidebar.addItem(item)

    def _row_of(self, tab_id: str) -> int | None:
        for row in range(self.sidebar.count()):
            if self.sidebar.item(row).data(Qt.ItemDataRole.UserRole) == tab_id:
                return row
        return None

    def go_to(self, tab_id: str) -> None:
        from pyggy.ui.registry import SUB_SPECS

        if any(s.id == tab_id for s in SUB_SPECS):
            self.open_sub(tab_id)
            return
        for row in range(self.sidebar.count()):
            if self.sidebar.item(row).data(Qt.ItemDataRole.UserRole) == tab_id:
                self.sidebar.setCurrentRow(row)
                return

    def _show_signin(self, snap: AppSnapshot) -> None:
        broken = [c.connection for c in snap.connections if c.connection.status == "needs_reauth"]
        if not broken:
            self.signin_banner.hide()
            return
        oldest = min((c.last_synced_at for c in broken if c.last_synced_at), default=None)
        since = fmt.when_short(oldest, snap.generated_at) if oldest else "the last sync"
        self.signin_banner.show_banks(tuple(c.institution for c in broken), since)
        self.signin_banner.setVisible(self.current_tab_id() != "connections")

    def _maybe_weekly_backup(self) -> None:
        """Weekly encrypted backup, quietly in the background, when it's switched on."""
        if self.ctx.is_demo:
            return
        from pathlib import Path

        from pyggy.services import data_admin

        secrets = self.ctx.secrets
        saved = self.prefs.value("backup_folder", "")
        if not saved:
            return
        folder = Path(str(saved))

        def work(db: Any) -> Any:
            if not data_admin.weekly_due(db, secrets):
                return None
            return data_admin.backup_now(db, secrets, folder)

        def done(result: Any) -> None:
            if result is not None:
                self.notify(f"Weekly backup saved to {result[0]}.")

        self.read(work, done)

    def _maybe_first_run(self) -> None:
        snap = self.snapshot
        if (
            snap is None
            or self.ctx.is_demo
            or self.pref_bool("first_run_done", False)
            or (snap.profile or {}).get("interview_done")
            or not self.isVisible()
        ):
            return
        self.show_setup("link")

    def show_setup(self, at: str = "link") -> None:
        """Setup fills the window (canvas): link accounts, check them, questions, finished."""
        from pyggy.ui.setup import SetupView

        if self.setup_view is None:
            self.setup_view = SetupView(self, self.hide_setup)
            self.root_stack.addWidget(self.setup_view)
        self.setup_view.start(at)  # type: ignore[attr-defined]
        self.root_stack.setCurrentWidget(self.setup_view)

    def hide_setup(self) -> None:
        self.root_stack.setCurrentWidget(self._app_view)
        self.go_to("today")

    def page_for(self, tab_id: str) -> TabPage:
        """The page for a tab, built if needed (used by First run to reuse page actions)."""
        host = self.hosts.get(tab_id)
        if host is None:
            spec = next(s for s in self.specs if s.id == tab_id)
            host = TabHost(spec, self)
            self.hosts[tab_id] = host
            self.stack.addWidget(host)
        return host._ensure_page()

    def current_tab_id(self) -> str | None:
        if self.sub_current is not None:
            return self.sub_current
        item = self.sidebar.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def open_sub(self, sub_id: str) -> None:
        """Open a sub-page in place of the current tab, with a link back to its parent."""
        from pyggy.ui.registry import SUB_SPECS

        spec = next(s for s in SUB_SPECS if s.id == sub_id)
        host = self.hosts.get(sub_id)
        if host is None:
            host = TabHost(spec, self)
            self.hosts[sub_id] = host
            self.stack.addWidget(host)
        self.sub_current = sub_id
        self.tab_title.setText(spec.title)
        self.people_switch.setVisible(bool(self.by_person) and sub_id not in self.SETUP_TABS)
        while self.header_slot.count():
            slot_item = self.header_slot.takeAt(0)
            slot_widget = slot_item.widget() if slot_item is not None else None
            if slot_widget is not None:
                slot_widget.setParent(None)
        parent = next((s for s in self.specs if s.id == spec.parent), None)
        back = QPushButton(f"\u2039 {parent.title if parent else 'Back'}")
        back.setObjectName("backLink")
        back.setFlat(True)
        back.clicked.connect(self.close_sub)
        self.header_slot.addWidget(back)
        if self.snapshot is not None:
            host.show_snapshot(self.snapshot_for(host.spec.id), self.ui_state)
            self.stack.setCurrentWidget(host)
        else:
            self.stack.setCurrentWidget(self.loading)
        self.update_ask()

    def close_sub(self) -> None:
        from pyggy.ui.registry import SUB_SPECS

        sub = self.sub_current
        self.sub_current = None
        parent = next((s.parent for s in SUB_SPECS if s.id == sub), None)
        if parent and parent != self.current_tab_id():
            self.go_to(parent)
        else:
            self._show_row(self.sidebar.currentRow())

    # -- two people: Together / one person --------------------------------------------------
    SETUP_TABS = frozenset({"accounts", "connections", "profile", "settings", "your-profile"})

    def view_person(self) -> int | None:
        """The chosen view: None for Together (the default), or 1 / 2."""
        saved = str(self.prefs.value("view_person", "") or "")
        number = int(saved) if saved.isdigit() else None
        return number if number in self.by_person else None

    def snapshot_for(self, tab_id: str | None) -> AppSnapshot:
        """Money tabs follow the switch; setup tabs always show Together."""
        if self.snapshot is None:
            raise RuntimeError("no snapshot yet")
        person = self.view_person()
        if person is None or tab_id in self.SETUP_TABS:
            return self.snapshot
        return self.by_person.get(person, self.snapshot)

    def _update_people_switch(self) -> None:
        """Shown only when a second person has linked accounts or owns one; keeps its
        choice from tab to tab."""
        if not self.by_person:
            self.people_switch.hide()
            return
        names = ["Together"] + [
            (self.person_names.get(n) or f"Person {n}").split()[0] for n in (1, 2)
        ]
        current = [b.text() for b in self.people_switch.group.buttons()]
        if current != names:
            self.people_switch.blockSignals(True)
            self.people_switch.set_items(names)
            self.people_switch.blockSignals(False)
        person = self.view_person()
        self.people_switch.blockSignals(True)
        self.people_switch.set_current(0 if person is None else person)
        self.people_switch.blockSignals(False)
        self.people_switch.setVisible(self.current_tab_id() not in self.SETUP_TABS)

    def _person_changed(self, index: int) -> None:
        self.prefs.setValue("view_person", "" if index == 0 else str(index))
        self._render_all()

    def _show_row(self, row: int) -> None:
        self.sub_current = None
        item = self.sidebar.item(row)
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:
            return  # a group label
        tab_id = str(item.data(Qt.ItemDataRole.UserRole))
        host = self.hosts.get(tab_id)
        if host is None:
            spec = next(s for s in self.specs if s.id == tab_id)
            host = TabHost(spec, self)
            self.hosts[tab_id] = host
            self.stack.addWidget(host)
        self.tab_title.setText(host.spec.title.replace(" (temporary)", ""))
        self.people_switch.setVisible(bool(self.by_person) and tab_id not in self.SETUP_TABS)
        if self.snapshot is not None:
            self._show_signin(self.snapshot)
        while self.header_slot.count():
            slot_item = self.header_slot.takeAt(0)
            slot_widget = slot_item.widget() if slot_item is not None else None
            if slot_widget is not None:
                slot_widget.setParent(None)
        if self.snapshot is not None:
            host.show_snapshot(self.snapshot_for(host.spec.id), self.ui_state)
            self.stack.setCurrentWidget(host)
        else:
            self.stack.setCurrentWidget(self.loading)
        extra = host.page.header_widget() if host.page is not None else None
        if extra is not None:
            self.header_slot.addWidget(extra)
            extra.show()
        self.update_ask()

    def _replay_opening(self) -> None:
        """Settings > Replay opening: run the current tab's count-up and line draw again."""
        current = self.current_tab_id()
        if self.snapshot is not None and current in self.hosts:
            self.hosts[current].show_snapshot(self.snapshot_for(current), self.ui_state)

    def _render_all(self) -> None:
        if self.snapshot is None:
            return
        for tab_id, host in self.hosts.items():
            if tab_id in {s.id for s in self.visible_specs()}:
                host.show_snapshot(self.snapshot_for(host.spec.id), self.ui_state)
        if self.sub_current in self.hosts:
            self.hosts[self.sub_current].show_snapshot(
                self.snapshot_for(self.sub_current), self.ui_state
            )
        current = self.current_tab_id()
        if current in self.hosts:
            self.stack.setCurrentWidget(self.hosts[current])
        self._update_review_badge()

    def _update_review_badge(self) -> None:
        count = len(self.snapshot.review) if self.snapshot else 0
        for row in range(self.sidebar.count()):
            item = self.sidebar.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == "where-it-went":
                item.setText(f"Where it went ({count})" if count else "Where it went")

    # -- data -----------------------------------------------------------------
    def refresh(self, sync: bool = True) -> None:
        """Recalculate. With ``sync`` (the default, e.g. F5), sync linked banks first."""
        if self._refreshing:
            self._pending_refresh = True
            return
        if self.updates.installing:
            return  # an update is backing up and closing Pyggy: no new sync now
        self._refreshing = True
        self.refresh_action.setEnabled(False)
        if sync and not self.ctx.is_demo:
            self.status.setText("Syncing…")
            if self.snapshot is not None and self.snapshot.connections:
                self.sync_banner.show()
        ctx = self.ctx

        def task() -> RefreshResult:
            return run_refresh(ctx, sync=sync)

        self.background.run(task, self._on_refresh, self._on_refresh_error)

    def _on_refresh(self, result: RefreshResult) -> None:
        import shiboken6

        if self._quitting or not shiboken6.isValid(self.sync_banner):
            return  # the window closed while the refresh was running
        self._refreshing = False
        first = self.snapshot is None
        homes_before = self.homes()
        assistant_before = bool(self.snapshot and (self.snapshot.assistant or {}).get("enabled"))
        self.snapshot = result.snapshot
        self.by_person, self.person_names = dict(result.by_person), dict(result.names)
        self._update_people_switch()
        assistant_now = bool((result.snapshot.assistant or {}).get("enabled"))
        if self.homes() != homes_before or assistant_now != assistant_before:
            self._rebuild_sidebar()
        self.sync_banner.hide()
        self._show_history(result.snapshot)
        self._show_signin(result.snapshot)
        if first:
            QTimer.singleShot(0, self._maybe_first_run)
            QTimer.singleShot(3000, self._tidy_chats)
            QTimer.singleShot(2000, self._maybe_weekly_backup)
        for listener in list(self.snapshot_listeners):
            listener(result.snapshot)
        self.refresh_action.setEnabled(True)
        self._update_status()
        self._render_all()
        self.update_ask()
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
        else:
            self.updates.after_refresh()  # once a day at most, after the morning sync

    def _show_history(self, snapshot: AppSnapshot) -> None:
        """Plaid sends older history over minutes to hours after a bank is linked. Until it's
        in, say so plainly (the figures are thin) and check again every few minutes."""
        banks = list(snapshot.history_loading)
        if not banks or self.ctx.is_demo:
            self.history_banner.hide()
            self.history_timer.stop()
            return
        who = banks[0] if len(banks) == 1 else ", ".join(banks[:-1]) + " and " + banks[-1]
        self.history_banner.setText(
            f"Plaid is still sending your history from {who}. Until it arrives, budgets, bills "
            "and Where it went only cover recent weeks. Pyggy checks again every few minutes, "
            "so you don’t need to do anything."
        )
        self.history_banner.show()
        if not self.history_timer.isActive():
            self.history_timer.start(HISTORY_CHECK_MS)

    def _on_refresh_error(self, message: str, details: str) -> None:
        self._refreshing = False
        self.sync_banner.hide()
        self.refresh_action.setEnabled(True)
        self.status.setText("Refresh failed")
        log.error("refresh failed: %s", details)
        QMessageBox.warning(self, "Refresh failed", message)

    def _update_status(self) -> None:
        if self.snapshot is None or self._notice_timer.isActive():
            return
        profile = self.snapshot.profile or {}
        partner = profile.get("partner") if isinstance(profile.get("partner"), dict) else None
        names = [str(profile.get("name", "")).split(" ")[0]]
        if partner:
            names.append(str(partner.get("name", "")).split(" ")[0])
        self.household.setText(" and ".join(n for n in names if n))
        if self.ctx.is_demo:
            self.status.setText("Sample data")
            return
        last = self.snapshot.last_sync
        self.status.setText(fmt.synced_text(last, utcnow()) if last else "Nothing linked yet")

    def read(
        self,
        fn: Callable[[Database], T],
        on_done: Callable[[T], Any],
        error_title: str = "Something failed",
    ) -> None:
        """Run ``fn`` with its own database connection off the UI thread."""
        ctx = self.ctx

        def task() -> T:
            with ctx.open_db() as db:
                return fn(db)

        self.background.run(task, on_done, lambda msg, _d: self._error(error_title, msg))

    def write(self, fn: Callable[[Database], Any], message: str = "Saved.") -> None:
        """Change data off the UI thread, then refresh everything."""

        def done(_result: Any) -> None:
            self.notify(message)
            QTimer.singleShot(0, lambda: self.refresh(sync=False))

        self.read(fn, done)

    def notify(self, message: str) -> None:
        """Show a short message in the title bar for a few seconds."""
        self.status.setText(message)
        self._notice_timer.start(6000)

    def _error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    # -- preferences --------------------------------------------------------
    def pref_bool(self, key: str, default: bool) -> bool:
        return bool(self.prefs.value(key, default, type=bool))

    def theme_choice(self) -> str:
        return str(self.prefs.value("theme_name", tokens.default_theme()))

    def theme_mode(self) -> str:
        legacy = self.prefs.value("theme")  # M5 stored the mode under "theme"
        return str(self.prefs.value("theme_mode", legacy or "system"))

    def theme_name(self) -> str:  # kept for the Settings page
        return self.theme_mode()

    def set_theme(self, mode: str | None = None, name: str | None = None) -> None:
        if mode is not None:
            self.prefs.setValue("theme_mode", mode)
        if name is not None:
            self.prefs.setValue("theme_name", name)
        theme.manager().set_theme(name, mode)

    def _set_hidden(self, hidden: bool) -> None:
        self.ui_state = UiState(hide_amounts=hidden)
        self.hide_button.setText("Show amounts" if hidden else "Hide amounts")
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
        self.updates.on_quit()  # "When I close Pyggy": back up and hand over to the helper
        self._remember_last_seen()
        self._tidy_chats(quitting=True)
        self.ctx.close()
        super().closeEvent(event)

    def _set_up_own(self) -> None:
        """Leave the sample household and start Pyggy again with your own data."""
        import sys

        from PySide6.QtCore import QProcess

        args = ["--real"] if getattr(sys, "frozen", False) else ["-m", "pyggy", "--real"]
        QProcess.startDetached(sys.executable, args)
        self._quitting = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _tidy_chats(self, quitting: bool = False) -> None:
        """Past chats: "Until I quit Pyggy" deletes them on quit; deleted chats and ones past
        "For 30 days" are purged at launch."""
        keep = (
            str((self.snapshot.assistant or {}).get("keep_chats", "forever"))
            if self.snapshot
            else "forever"
        )
        try:
            from pyggy.storage.repos import chats

            with self.ctx.open_db() as db:
                if quitting and keep == "until quit":
                    chats.delete_all(db)
                elif not quitting:
                    chats.purge(db, keep)
        except Exception:  # tidying must never stop Pyggy closing or opening
            log.exception("couldn't tidy the assistant's chats")

    def _remember_last_seen(self) -> None:
        """Today's "what changed" counts from here next time (stored in the encrypted DB)."""
        if self.ctx.is_demo:
            return
        self.prefs.setValue("last_opened", utcnow().astimezone().isoformat())  # a date only
        try:
            db = self.ctx.open_db()
        except Exception:  # never block quitting
            return
        try:
            from pyggy.storage.repos import planning

            planning.set_setting(db, "last_seen", {"at": utcnow().isoformat()})
        finally:
            db.close()
