"""Tabs, and the boundary that keeps an error in one tab from taking down the app."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pyggy.ui import theme
from pyggy.ui.depth import ShadowSurface
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class UiState:
    hide_amounts: bool = False


class TabPage(ShadowSurface):
    """Base for every tab.

    Subclasses build widgets in ``__init__`` and fill them in ``show_snapshot``.
    """

    def __init__(self, window: MainWindow) -> None:
        super().__init__()
        self.window_ref = window

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:  # pragma: no cover
        raise NotImplementedError

    def header_widget(self) -> QWidget | None:
        """An optional widget shown next to the tab title (e.g. a view switch)."""
        return None


@dataclass(frozen=True)
class TabSpec:
    id: str
    title: str
    factory: Callable[[MainWindow], TabPage]
    toggleable: bool = True  # can the user hide it?
    default_on: bool = True
    icon: str = "finances"  # key in pyggy.ui.design.icons.PATHS
    empty: str = ""  # what will appear here once there's data (canvas "States": no data yet)
    homes: str = ""  # "buy" or "property": shown only when the household says so
    parent: str = ""  # a sub-page: opened from this tab, never in the sidebar


# Sidebar groups (canvas "Sidebar groups"): plain-text labels that don't fold.
SIDEBAR_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("", ("today", "finances")),
    ("Spending", ("this-month", "where-it-went", "suggestions", "assistant")),
    ("Future", ("goals", "retirement", "quit", "home")),
    ("What you own", ("investments", "property")),
    ("Setup", ("accounts", "connections", "profile", "settings")),
)


class TabHost(QStackedWidget):
    """Holds one tab. Shows an error panel in its place if building or rendering fails."""

    def __init__(self, spec: TabSpec, window: MainWindow) -> None:
        super().__init__()
        self.spec = spec
        self.window_ref = window
        self.page: TabPage | None = None
        self._last: tuple[AppSnapshot, UiState] | None = None

        self.error_panel = QWidget()
        layout = QVBoxLayout(self.error_panel)
        self.error_title = theme.error_text(QLabel())
        self.error_details = QPlainTextEdit()
        self.error_details.setReadOnly(True)
        self.error_details.setVisible(False)
        toggle = QPushButton("Show details")
        toggle.clicked.connect(
            lambda: self.error_details.setVisible(not self.error_details.isVisible())
        )
        retry = QPushButton("Try again")
        retry.clicked.connect(self.retry)
        layout.addWidget(self.error_title)
        layout.addWidget(
            theme.caption(QLabel("The other tabs keep working. Your data was not changed."))
        )
        layout.addWidget(toggle)
        layout.addWidget(retry)
        layout.addWidget(self.error_details, 1)
        layout.addStretch()
        self.addWidget(self.error_panel)

    def _ensure_page(self) -> TabPage:
        if self.page is None:
            self.page = self.spec.factory(self.window_ref)
            layout = self.page.layout()
            if layout is not None:
                layout.setContentsMargins(0, 0, 0, 0)
            self.addWidget(self.page)
        return self.page

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        self._last = (snapshot, ui)
        if self.spec.empty and not snapshot.accounts:
            self._show_empty()
            return
        try:
            page = self._ensure_page()
            page.show_snapshot(snapshot, ui)
        except Exception as exc:
            self.show_error(exc)
        else:
            self.setCurrentWidget(page)

    def _show_empty(self) -> None:
        if getattr(self, "empty_panel", None) is None:
            from pyggy.ui.widgets import button, label

            panel = QWidget()
            lay = QVBoxLayout(panel)
            lay.addStretch()
            from pyggy.ui.widgets import Mascot

            lay.addWidget(Mascot(140), 0, Qt.AlignmentFlag.AlignHCenter)
            title = QLabel("Nothing here yet")
            title.setObjectName("tabTitle")
            lay.addWidget(title, 0, Qt.AlignmentFlag.AlignHCenter)
            text = label(self.spec.empty, wrap=True)
            text.setMaximumWidth(560)
            text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(text, 0, Qt.AlignmentFlag.AlignHCenter)
            row = QHBoxLayout()
            row.addStretch()
            row.addWidget(
                button(
                    "Link an account", lambda: self.window_ref.go_to("connections"), kind="primary"
                )
            )
            row.addWidget(button("Add one by hand", lambda: self.window_ref.go_to("accounts")))
            row.addStretch()
            lay.addLayout(row)
            lay.addStretch()
            self.empty_panel = panel
            self.addWidget(panel)
        self.setCurrentWidget(self.empty_panel)

    def show_error(self, exc: BaseException) -> None:
        import traceback

        log.exception("tab %s failed", self.spec.id, exc_info=exc)
        self.error_title.setText(f"Something went wrong in “{self.spec.title}”: {exc}")
        self.error_details.setPlainText(
            "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        )
        self.setCurrentWidget(self.error_panel)

    def retry(self) -> None:
        if self.page is not None:
            self.removeWidget(self.page)
            self.page.deleteLater()
            self.page = None
        if self._last is not None:
            self.show_snapshot(*self._last)

    def guarded(self, fn: Callable[[], Any]) -> None:
        """Run a tab's own action (button handler) inside the same error boundary."""
        try:
            fn()
        except Exception as exc:
            self.show_error(exc)
