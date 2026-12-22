"""Placeholder for tabs not built yet."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QLabel, QVBoxLayout

from pyggy.ui import theme
from pyggy.ui.tab_host import TabPage, UiState
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class PlaceholderPage(TabPage):
    def __init__(self, window: MainWindow, title: str, note: str) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.addWidget(theme.headline(QLabel(title)))
        layout.addWidget(theme.caption(QLabel(note)))
        layout.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        pass
