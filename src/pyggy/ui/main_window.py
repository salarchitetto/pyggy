"""Main window (hello-world shell for M0/M1)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMainWindow, QVBoxLayout, QWidget

from pyggy import APP_NAME, __version__


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1100, 720)

        greeting = QLabel(f"Hello from {APP_NAME} {__version__}")
        greeting.setObjectName("greeting")
        greeting.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note = QLabel("Your data stays on this computer.")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addStretch(1)
        layout.addWidget(greeting)
        layout.addWidget(note)
        layout.addStretch(1)
        self.setCentralWidget(central)
