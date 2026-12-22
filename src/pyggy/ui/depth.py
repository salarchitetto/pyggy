"""Depth from the design system: soft card shadows and light tile gradients.

The canvas rule: "cards have 18 px corners, no border and one soft shadow, drawn once as an
image. Tiles have a light gradient." Shadows are rendered once into a small nine-slice image
per radius (blurred with Qt, offline), then stretched behind each card by the page it sits on.
Nothing uses a live QGraphicsEffect.
"""

from __future__ import annotations

import math
from functools import cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QGraphicsBlurEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QStyle,
    QStyleOption,
    QWidget,
)

from pyggy.ui.design import tokens

PAD = 32  # room around the shape for the blur and the downward offset


@cache
def _shadow_tile(radius: int) -> tuple[QImage, int]:
    """A square shadow image for a (2r+2)-wide rounded rect, PAD on every side."""
    core = 2 * radius + 2
    side = core + 2 * PAD
    out = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    for layer in tokens.shadow("card"):
        shape = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
        shape.fill(Qt.GlobalColor.transparent)
        p = QPainter(shape)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(layer.color)
        color.setAlphaF(layer.alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(PAD, PAD + layer.y, core, core), radius, radius)
        p.end()
        blurred = _blur(shape, layer.blur)
        p = QPainter(out)
        p.drawImage(0, 0, blurred)
        p.end()
    return out, core


def _blur(image: QImage, blur: float) -> QImage:
    """Gaussian blur through a one-off scene render (CSS blur radius ~ 2 sigma)."""
    if blur <= 0:
        return image
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(QPixmap.fromImage(image))
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(blur)
    effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)
    out = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    scene.render(p, QRectF(out.rect()), QRectF(0, 0, image.width(), image.height()))
    p.end()
    return out


def paint_shadow(painter: QPainter, rect: QRectF, radius: int) -> None:
    """Stretch the nine-slice shadow around ``rect`` (the card's own rectangle)."""
    img, core = _shadow_tile(radius)
    c = PAD + radius + 1  # corner slice size in the image
    outer = rect.adjusted(-PAD, -PAD, PAD, PAD)
    src = [0.0, float(c), float(img.width() - c), float(img.width())]
    dx = [outer.left(), outer.left() + c, outer.right() - c, outer.right()]
    dy = [outer.top(), outer.top() + c, outer.bottom() - c, outer.bottom()]
    if dx[2] < dx[1] or dy[2] < dy[1]:  # too small to slice: draw it scaled
        painter.drawImage(outer, img)
        return
    for row in range(3):
        for col in range(3):
            target = QRectF(QPointF(dx[col], dy[row]), QPointF(dx[col + 1], dy[row + 1]))
            source = QRectF(QPointF(src[col], src[row]), QPointF(src[col + 1], src[row + 1]))
            painter.drawImage(target, img, source)
    del core


def mix(a: QColor, b: QColor, share_b: float) -> QColor:
    """``a`` mixed with ``share_b`` of ``b`` (0..1)."""
    k = max(0.0, min(1.0, share_b))
    return QColor(
        round(a.red() * (1 - k) + b.red() * k),
        round(a.green() * (1 - k) + b.green() * k),
        round(a.blue() * (1 - k) + b.blue() * k),
        round(a.alpha() * (1 - k) + b.alpha() * k),
    )


def css_gradient(rect: QRectF, angle_deg: float) -> QLinearGradient:
    """A QLinearGradient matching CSS ``linear-gradient(<angle>deg, ...)`` over ``rect``."""
    a = math.radians(angle_deg)
    dx, dy = math.sin(a), -math.cos(a)
    half = (abs(rect.width() * dx) + abs(rect.height() * dy)) / 2
    c = rect.center()
    return QLinearGradient(c - QPointF(dx * half, dy * half), c + QPointF(dx * half, dy * half))


def tile_brush(rect: QRectF, role: str, colors: dict[str, QColor]) -> QLinearGradient:
    """Hero: herofill 0% -> hero 65%. Others: tile mixed with 34% card 0% -> tile 75%."""
    grad = css_gradient(rect, tokens.gradient_angle())
    if role == "hero":
        grad.setColorAt(0.0, colors["herofill"])
        grad.setColorAt(0.65, colors["hero"])
        grad.setColorAt(1.0, colors["hero"])
    else:
        base = colors[role]
        grad.setColorAt(0.0, mix(base, colors["card"], 0.34))
        grad.setColorAt(0.75, base)
        grad.setColorAt(1.0, base)
    return grad


def area_brush(top: float, bottom: float, color: QColor) -> QLinearGradient:
    """Area under a line: the line colour at 33% fading to 2% (gradient.area_under_line)."""
    grad = QLinearGradient(0, top, 0, bottom)
    start, end = QColor(color), QColor(color)
    start.setAlphaF(0.33)
    end.setAlphaF(0.02)
    grad.setColorAt(0.0, start)
    grad.setColorAt(1.0, end)
    return grad


def rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


class ShadowSurface(QWidget):
    """A page background that paints the shadow of every card and tile on it.

    Parents paint before children, so the shadows sit underneath without the cards needing
    any margin. Cards ask the nearest surface to repaint when they move, resize or hide.
    """

    def paintEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        opt = QStyleOption()
        opt.initFrom(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, opt, painter, self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for child in self.findChildren(QWidget):
            depth = child.property("depth")
            if not depth or not child.isVisible() or nearest_surface(child) is not self:
                continue
            top_left = child.mapTo(self, child.rect().topLeft())
            rect = QRectF(top_left.x(), top_left.y(), child.width(), child.height())
            if rect.intersects(QRectF(event.rect()).adjusted(-PAD, -PAD, PAD, PAD)):  # type: ignore[attr-defined]
                paint_shadow(painter, rect, tokens.radius("card"))
        painter.end()


def nearest_surface(widget: QWidget) -> ShadowSurface | None:
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, ShadowSurface):
            return parent
        parent = parent.parentWidget()
    return None


def refresh_shadow(widget: QWidget) -> None:
    surface = nearest_surface(widget)
    if surface is not None:
        surface.update()
