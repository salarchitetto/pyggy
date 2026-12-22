"""Render the placeholder app icon (packaging/linux and src/pyggy/resources)."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

ROOT = Path(__file__).resolve().parents[1]


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2E7D6B"))
    p.setPen(Qt.PenStyle.NoPen)
    m = size * 0.06
    p.drawRoundedRect(QRectF(m, m, size - 2 * m, size - 2 * m), size * 0.22, size * 0.22)
    p.setPen(QColor("#FFFFFF"))
    font = QFont("DejaVu Sans", int(size * 0.5))
    font.setBold(True)
    p.setFont(font)
    p.drawText(QRectF(0, -size * 0.04, size, size), Qt.AlignmentFlag.AlignCenter, "p")
    p.end()
    return img


def main() -> int:
    _app = QGuiApplication(sys.argv)
    render(256).save(str(ROOT / "src/pyggy/resources/icon.png"))
    render(256).save(str(ROOT / "packaging/linux/pyggy.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
