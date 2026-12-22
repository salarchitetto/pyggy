"""Application bootstrap."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import QApplication

from pyggy import APP_NAME, __version__
from pyggy.ui.main_window import MainWindow


def create_app(argv: Sequence[str]) -> QApplication:
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(list(argv))
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    return app


def run(argv: Sequence[str]) -> int:
    app = create_app(argv)
    window = MainWindow()
    window.show()
    return app.exec()
