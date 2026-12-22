"""Property, for people who own (canvas "Property"). Built in the next step."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QVBoxLayout

from pyggy.ui.tab_host import TabPage, UiState
from pyggy.ui.widgets import Summary
from pyggy.viewmodels.snapshot import AppSnapshot

if TYPE_CHECKING:
    from pyggy.ui.main_window import MainWindow


class PropertyPage(TabPage):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        lay = QVBoxLayout(self)
        self.summary = Summary()
        self.summary.setText("Add a property to see what it’s worth and what you own of it.")
        lay.addWidget(self.summary)
        lay.addStretch()

    def show_snapshot(self, snapshot: AppSnapshot, ui: UiState) -> None:
        del snapshot, ui
