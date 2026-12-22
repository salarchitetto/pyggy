"""All visual styling lives here, so a new design can replace this one file (bare bones for now)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel

THEMES = {
    "system": Qt.ColorScheme.Unknown,
    "light": Qt.ColorScheme.Light,
    "dark": Qt.ColorScheme.Dark,
}


def apply_base_style(app: QApplication) -> None:
    app.setStyle("Fusion")


def set_theme(name: str) -> None:
    """'system' follows the OS light/dark setting. 'light' and 'dark' override it."""
    QGuiApplication.styleHints().setColorScheme(THEMES.get(name, Qt.ColorScheme.Unknown))


def headline(label: QLabel) -> QLabel:
    font = QFont(label.font())
    font.setPointSizeF(font.pointSizeF() * 1.8)
    font.setBold(True)
    label.setFont(font)
    return label


def caption(label: QLabel) -> QLabel:
    label.setEnabled(False)  # the palette's muted text colour; keeps contrast rules in one place
    label.setWordWrap(True)
    return label


def error_text(label: QLabel) -> QLabel:
    font = QFont(label.font())
    font.setBold(True)
    label.setFont(font)
    label.setWordWrap(True)
    return label
