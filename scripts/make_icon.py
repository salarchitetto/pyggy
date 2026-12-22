"""Render the app icon from Monty's head (src/pyggy/ui/design/mascot/monty-head.svg).

Writes the window icon (src/pyggy/resources/icon.png) and the Linux (.png), Windows (.ico)
and macOS (.icns) app icons under packaging/.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
HEAD = ROOT / "src/pyggy/ui/design/mascot/monty-head.svg"


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(HEAD)).render(p, QRectF(0, 0, size, size))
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
