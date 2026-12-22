"""Render the app icon: Monty's head (drawn by pyggy.ui.monty) on a rounded blue tile.

Writes the window icon (src/pyggy/resources/icon.png) and the Linux (.png), Windows (.ico)
and macOS (.icns) app icons under packaging/.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def render(size: int) -> QImage:
    """The design's app icon: Monty's head on a rounded Harbor-blue tile (canvas "Monty")."""
    from pyggy.ui.monty import draw_head

    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, 0, size)
    grad.setColorAt(0, QColor("#2F557F"))
    grad.setColorAt(1, QColor("#15375E"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.23, size * 0.23)
    draw_head(p, size * 0.5, size * 0.545, size / 200, 0, t=3)
    p.end()
    return img


def main() -> None:
    QGuiApplication(sys.argv)
    render(256).save(str(ROOT / "src/pyggy/resources/icon.png"))
    render(256).save(str(ROOT / "packaging/linux/pyggy.png"))
    render(256).save(str(ROOT / "packaging/windows/pyggy.ico"), "ICO")
    render(512).save(str(ROOT / "packaging/macos/pyggy.icns"), "ICNS")


if __name__ == "__main__":
    main()
