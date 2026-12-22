"""Sidebar icons: 16x16 line drawings taken from the design canvas, recoloured at runtime."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "finances": "M3 13V8M8 13V3M13 13V6",
    "this-month": "M3 4h10v9.5H3zM3 7h10M5.5 2.5V5M10.5 2.5V5",
    "where-it-went": "M3 5h10l-2.5-2.5M13 11H3l2.5 2.5",
    "retirement": "M2 12.5h12M4.5 12.5a3.5 3.5 0 0 1 7 0M8 4v2.5M3 6.7l1.5 1.5M13 6.7l-1.5 1.5",
    "investments": "M2.5 11.5l3.7-4 2.6 2.3 4.7-5.3M10.5 4.5h3v3",
    "goals": "M4 13.5v-11h8l-2 3 2 3H4",
    "home": "M2.5 7.5L8 3l5.5 4.5M4 6.5V13h8V6.5",
    "suggestions": (
        "M6 11.5h4M6.5 13.5h3M6 11.5c0-1.5-1.8-2.2-1.8-4.7a3.8 3.8 0 0 1 7.6 0"
        "c0 2.5-1.8 3.2-1.8 4.7"
    ),
    "assistant": "M3 3.5h10v7H8l-3 2.5v-2.5H3z",
    "accounts": "M2.5 6L8 2.8 13.5 6zM4 6.5v5M8 6.5v5M12 6.5v5M2.5 13h11",
    "connections": "M6 2.5v3M10 2.5v3M4.5 5.5h7V8a3.5 3.5 0 0 1-7 0zM8 11.5v2.5",
    "settings": "M2.5 5h6M11.5 5h2M2.5 11h2M7.5 11h6M10 3.5v3M6 9.5v3",
    "quit": "M9.5 3H3v10h6.5M6.5 8h7M11 5.5L13.5 8 11 10.5",
    "today": "M8 2.5v1.5M8 12v1.5M2.5 8H4M12 8h1.5M4.1 4.1l1 1M10.9 10.9l1 1M4.1 11.9l1-1"
    "M10.9 5.1l1-1M8 5.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5",
    "property": "M2.5 13.5V6l4-2.5 4 2.5v7.5zM10.5 8h3v5.5h-3M5 8h3M5 10.5h3",
    # Not in the design's sidebar: the interim Review tab (decision, round 5).
    "review": "M3 8.5l3 3 7-7",
}


def svg(name: str, color: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16" '
        f'fill="none" stroke="{color}" stroke-width="1.3" stroke-linecap="round" '
        f'stroke-linejoin="round"><path d="{PATHS[name]}"/></svg>'
    )


def pixmap(name: str, color: str, px: int = 17, ratio: float = 2.0) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg(name, color).encode()))
    image = QPixmap(int(px * ratio), int(px * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, px, px))
    painter.end()
    return image


def icon(name: str, normal: str, selected: str, px: int = 17) -> QIcon:
    """Icon with the muted colour normally and white when selected."""
    result = QIcon()
    result.addPixmap(pixmap(name, normal, px), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(pixmap(name, selected, px), QIcon.Mode.Selected, QIcon.State.Off)
    result.addPixmap(pixmap(name, selected, px), QIcon.Mode.Normal, QIcon.State.On)
    return result
