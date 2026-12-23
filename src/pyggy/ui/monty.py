"""Monty, drawn as one QPainter widget (canvas "Monty", ported from its drawing code).

A pig-headed python coiled up like a stack of coins. Moods: idle (breathes, blinks, flicks an
ear and his tongue, wags his tail, eyes follow the pointer), "drop a coin" (a coin falls in
the slot and slides down his body), joy (hops, coins rain) and nap. With Reduce motion he is
drawn once, still. A timer redraws him only while he is on screen.

Where he may appear (canvas note): the sidebar mark, Today, first run, empty screens and
finished goals. Never on a warning, a loss or an overdue bill.
"""

from __future__ import annotations

import math
import random  # decorative coin confetti only, not security

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from pyggy.ui import theme
from pyggy.ui.motion import motion

TAU = math.pi * 2


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def _sm(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def _rgba(text: str) -> QColor:
    if text.startswith("rgba("):
        r, g, b, a = (float(v) for v in text[5:-1].split(","))
        c = QColor(int(r), int(g), int(b))
        c.setAlphaF(a)
        return c
    return QColor(text)


def _arc(path: QPainterPath, cx: float, cy: float, r: float, a0: float, a1: float) -> None:
    """Canvas ``arc`` (radians, clockwise on screen) as a Qt path segment."""
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    path.arcMoveTo(rect, -math.degrees(a0))
    path.arcTo(rect, -math.degrees(a0), -math.degrees(a1 - a0))


def _ellipse(p: QPainter, cx: float, cy: float, rx: float, ry: float, rot: float = 0.0) -> None:
    p.save()
    p.translate(cx, cy)
    if rot:
        p.rotate(math.degrees(rot))
    p.drawEllipse(QPointF(0, 0), rx, ry)
    p.restore()


def _pen(color: str | QColor, width: float) -> QPen:
    pen = QPen(_rgba(color) if isinstance(color, str) else color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def draw_coin(p: QPainter, cx: float, cy: float, r: float, sq: float = 1.0) -> None:
    p.save()
    p.translate(cx, cy)
    p.scale(sq or 1e-3, 1)
    g = QLinearGradient(-r, -r, r, r)
    g.setColorAt(0, QColor("#FBDD86"))
    g.setColorAt(1, QColor("#DE9F2F"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(QPointF(0, 0), r, r)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(_pen("rgba(150,96,16,.55)", r * 0.13))
    p.drawEllipse(QPointF(0, 0), r * 0.68, r * 0.68)
    path = QPainterPath()
    _arc(path, 0, 0, r * 0.83, 3.5, 4.5)
    p.setPen(_pen("rgba(255,255,255,.7)", r * 0.13))
    p.drawPath(path)
    p.restore()


def draw_head(
    p: QPainter,
    hx: float,
    hy: float,
    sc: float,
    rot: float,
    *,
    t: float = 0.0,
    gulp: float = 0.0,
    joy: bool = False,
    nap: bool = False,
    gz: tuple[float, float] = (0.0, 0.0),
) -> None:
    p.save()
    p.translate(hx, hy)
    p.rotate(math.degrees(rot))
    p.scale(sc * (1 + gulp * 0.07), sc * (1 - gulp * 0.08))
    p.setPen(Qt.PenStyle.NoPen)
    fl = math.sin((t % 4.1) / 0.3 * TAU) * 0.13 if (t % 4.1) < 0.3 else 0.0
    for k in (-1, 1):  # ears
        p.save()
        p.scale(k, 1)
        p.translate(46, -40)
        p.rotate(math.degrees((fl if k > 0 else 0) + (-0.12 if joy else 0.34 if nap else 0)))
        q = QLinearGradient(0, -46, 0, 16)
        q.setColorAt(0, QColor("#E98F8D"))
        q.setColorAt(1, QColor("#F3A39F"))
        ear = QPainterPath(QPointF(-26, 6))
        ear.cubicTo(-20, -20, -4, -44, 14, -48)
        ear.cubicTo(27, -50, 30, -14, 20, 18)
        ear.closeSubpath()
        p.fillPath(ear, q)
        inner = QPainterPath(QPointF(-10, 0))
        inner.cubicTo(-6, -16, 4, -30, 13, -34)
        inner.cubicTo(20, -34, 20, -10, 14, 10)
        inner.closeSubpath()
        p.fillPath(inner, _rgba("rgba(200,88,96,.5)"))
        p.restore()
    g = QRadialGradient(QPointF(0, 0), 92, QPointF(-24, -34), 8)
    g.setColorAt(0, QColor("#FDD0CA"))
    g.setColorAt(0.6, QColor("#F6AEA8"))
    g.setColorAt(1, QColor("#EC9592"))
    face = QPainterPath(QPointF(0, -60))
    face.cubicTo(44, -60, 68, -34, 74, 2)
    face.cubicTo(80, 42, 44, 62, 0, 62)
    face.cubicTo(-44, 62, -80, 42, -74, 2)
    face.cubicTo(-68, -34, -44, -60, 0, -60)
    p.fillPath(face, g)
    p.setBrush(_rgba("rgba(235,110,115,.3)"))  # cheeks
    _ellipse(p, -50, 20, 14, 9)
    _ellipse(p, 50, 20, 14, 9)
    p.setBrush(Qt.BrushStyle.NoBrush)
    slot = QPainterPath(QPointF(-24, -50))  # the coin slot
    slot.quadTo(0, -56, 24, -50)
    p.setPen(_pen("#7E3440", 8))
    p.drawPath(slot)
    shine = QPainterPath(QPointF(-24, -44))
    shine.quadTo(0, -50, 24, -44)
    p.setPen(_pen("rgba(255,255,255,.45)", 2.5))
    p.drawPath(shine)
    bl = t % 3.7
    lid = abs(bl - 0.1) / 0.1 if bl < 0.2 and t > 1 else 1.0
    for k in (-1, 1):  # eyes
        p.save()
        p.translate(k * 33, -9)
        if joy or nap or gulp > 0.3:
            path = QPainterPath()
            if nap:
                _arc(path, 0, -3, 9, 0.35, 2.8)
            else:
                _arc(path, 0, 5, 9, 3.5, 5.93)
            p.setPen(_pen("#2A2033", 5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        else:
            p.translate(gz[0] * 3.5, gz[1] * 3)
            p.scale(1, max(0.08, lid))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#2A2033"))
            p.drawEllipse(QPointF(0, 0), 9, 11.5)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QPointF(3, -4.5), 3.4, 3.4)
            p.drawEllipse(QPointF(-3, 4), 1.6, 1.6)
        p.restore()
    tg = t % 5.3
    if nap:
        tl = 0.0
    elif joy:
        tl = 0.6
    else:
        tl = math.sin(tg / 0.9 * math.pi) * (1 + 0.15 * math.sin(tg * 40)) if tg < 0.9 else 0.0
    if tl > 0.02:  # tongue
        tongue = QPainterPath(QPointF(0, 48))
        tongue.lineTo(0, 50 + 24 * tl)
        tongue.moveTo(0, 50 + 23 * tl)
        tongue.lineTo(-7, 50 + 34 * tl)
        tongue.moveTo(0, 50 + 23 * tl)
        tongue.lineTo(7, 50 + 34 * tl)
        p.setPen(_pen("#C9434C", 4.5))
        p.drawPath(tongue)
    mouth = QPainterPath(QPointF(-19, 43))
    mouth.quadTo(0, 60 if joy else 54, 19, 43)
    p.setPen(_pen("#B45A63", 3.4))
    p.drawPath(mouth)
    g2 = QLinearGradient(0, -2, 0, 42)  # snout
    g2.setColorAt(0, QColor("#FFE1DC"))
    g2.setColorAt(1, QColor("#F9BDB6"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g2)
    _ellipse(p, 0, 20, 31, 21)
    p.setBrush(QColor("#C56A70"))
    _ellipse(p, -10.5, 20, 4.4, 7, 0.12)
    _ellipse(p, 10.5, 20, 4.4, 7, -0.12)
    hl = QPainterPath()
    _arc(hl, 0, 30, 27, 4.2, 5.2)
    p.setPen(_pen("rgba(255,255,255,.75)", 3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(hl)
    p.restore()


L_FRONT = (
    ("#C96F72", 1, 0),
    ("#DE8482", 0.9, -0.05),
    ("#EC9793", 0.76, -0.12),
    ("#F4A9A4", 0.58, -0.2),
    ("#F9BDB7", 0.36, -0.3),
    ("#FDD3CD", 0.13, -0.42),
)
L_BACK = ("#B9666B", "#C67276", "#D07F80", "#D78988", "#DC9390", "#DC9390")


def draw_monty(
    p: QPainter,
    cx: float,
    by: float,
    k: float,
    *,
    t: float = 0.0,
    mood: str = "idle",
    drop: float = 99.0,
    coils: float = 3.0,
    ma: float = 99.0,
    gz: tuple[float, float] = (0.0, 0.0),
    calm: bool = False,
    shadow: str = "rgba(20,50,70,.14)",
    zc: str = "#15375E",
) -> None:
    joy, nap = mood == "joy", mood == "nap"
    sp = 0.8 if nap else 1.7
    big_r, sq, pt_h = 112, 0.27, 47
    hop = abs(math.sin(ma * 5.2)) * 18 * max(0, 1 - ma / 3.2) if joy and not calm else 0.0
    land = max(0, 1 - hop / 5) * 0.03 * max(0, 1 - ma / 3.2) if joy and not calm else 0.0
    p.save()
    p.translate(cx, by)
    p.scale(k, k)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_rgba(shadow))
    _ellipse(p, 14, 36, 168 * (1 - hop / 70), 19 * (1 - hop / 70))
    p.translate(0, -hop + 30)
    p.scale(1 + land, 1 - land)
    p.translate(0, -30)
    n_t = math.ceil(coils - 1e-6)
    f = coils - (n_t - 1)
    th0 = math.pi / 3
    th1 = math.pi * 1.5 + TAU * (n_t - 1)

    def lev(th: float) -> float:
        u = th / TAU
        return u * pt_h * (f if n_t > 1 else 1) if u < 1.25 else 1.25 * pt_h * f + (u - 1.25) * pt_h

    br = math.sin(t * sp)

    def wob(u: float) -> float:
        return math.sin(t * sp * 0.8 + u * 1.1) * 2.2

    def pt(th: float) -> tuple[float, float]:
        rr = big_r + br * 1.5 - max(0, th / TAU - n_t + 1) * 8
        return (
            math.cos(th) * rr + wob(th / TAU),
            math.sin(th) * rr * sq - lev(th) * (1 + br * 0.008),
        )

    pts: list[tuple[float, float, str, float]] = []
    j0 = pt(th0)
    wag = math.sin(t * sp * 1.3) * 9 + (math.sin(ma * 11) * 9 if joy else 0)
    b = [(196, -32 + wag), (226, 4 + wag * 0.6), (150, 44), j0]

    def bez(c: list[tuple[float, float]], q: float) -> tuple[float, float]:
        a = 1 - q
        return tuple(
            a**3 * c[0][d]
            + 3 * a * a * q * c[1][d]
            + 3 * a * q * q * c[2][d]  # type: ignore[return-value]
            + q**3 * c[3][d]
            for d in (0, 1)
        )

    for i in range(26):  # tail
        x, y = bez(b, i / 26)
        pts.append((x, y, "t", i / 26))
    n = round((th1 - th0) / 0.07)
    for i in range(n + 1):  # coils: front half drawn over the back half
        th = th0 + (th1 - th0) * i / n
        x, y = pt(th)
        pts.append((x, y, "f" if math.sin(th) >= -0.001 else "b", th))
    e = pts[-1]
    top = -lev(th1)
    hy = top - 82 + br * 2.5 + (12 if nap else 0)
    hx = math.sin(t * sp * 0.5) * 4
    nk = [(e[0], e[1]), (e[0] + 46, e[1] - 2), (hx + 34, hy + 52), (hx, hy + 14)]
    for i in range(1, 23):  # neck
        x, y = bez(nk, i / 22)
        pts.append((x, y, "n", i / 22))
    last = len(pts) - 1
    eat = 1 - 0.97 * _sm((drop - 0.85) / 3.35) if 0.85 < drop < 4.2 else None

    def rad(i: int) -> float:
        v = 6 + 26 * _sm(i / 46)
        if eat is not None:
            v += 12 * math.exp(-((((i / last) - eat) / 0.022) ** 2)) * _sm(eat / 0.16)
        return v + br * 0.4

    radii = [rad(i) for i in range(len(pts))]
    groups: list[dict[str, object]] = []
    for i, ptx in enumerate(pts):
        z = "f" if ptx[2] == "t" else ptx[2]
        if groups and groups[-1]["z"] == z:
            groups[-1]["i"].append(i)  # type: ignore[attr-defined]
        else:
            groups.append({"z": z, "i": ([i - 1] if groups else []) + [i], "done": None})

    def tube(g: dict[str, object]) -> None:
        idx: list[int] = g["i"]  # type: ignore[assignment]
        back = g["z"] == "b"
        if not back and g["z"] == "f":
            o0 = [i for i in idx if i > 40]
            if len(o0) > 1:
                under = QPainterPath(QPointF(pts[o0[0]][0], pts[o0[0]][1] + 4))
                for i in o0[1:]:
                    under.lineTo(pts[i][0], pts[i][1] + 4)
                p.setPen(_pen("rgba(120,44,56,.2)", radii[last] * 2 + 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(under)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for li, (color, w, dy) in enumerate(L_FRONT):
            col = L_BACK[li] if back else color
            lw = -1.0
            path: QPainterPath | None = None
            for a in range(1, len(idx)):
                i = idx[a]
                pa, qa = pts[idx[a - 1]], pts[i]
                r1 = round(radii[i] * 2) / 2
                if r1 != lw:
                    if path is not None:
                        p.drawPath(path)
                    lw = r1
                    p.setPen(_pen(col, max(1.0, r1 * 2 * w)))
                    path = QPainterPath(QPointF(pa[0], pa[1] + dy * r1))
                if path is not None:
                    path.lineTo(qa[0], qa[1] + dy * r1)
            if path is not None:
                p.drawPath(path)
        if not back:  # coin spots along the front of each coil
            for i in idx:
                ptx = pts[i]
                if ptx[2] != "f":
                    continue
                s, k0 = 0.62, round(ptx[3] / 0.62)
                if abs(ptx[3] - k0 * s) > 0.0351 or g["done"] == k0:
                    continue
                g["done"] = k0
                fr = abs(math.sin(ptx[3]))
                if fr < 0.25:
                    continue
                q = pts[min(last, i + 1)]
                an = math.atan2(q[1] - ptx[1], q[0] - ptx[0])
                r1 = rad(i)
                p.save()
                p.translate(ptx[0], ptx[1] - r1 * 0.12)
                p.rotate(math.degrees(an))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(_rgba("rgba(178,74,86,.62)"))
                p.drawEllipse(QPointF(0, 0), 15 * fr, r1 * 0.46)
                p.setBrush(_rgba("rgba(252,206,200,.75)"))
                p.drawEllipse(QPointF(0, 0), 6.5 * fr, r1 * 0.2)
                p.restore()
        if eat is not None and not back:
            i = round(eat * last)
            if i in idx:
                p.setOpacity(0.85 * _sm(eat / 0.12))
                draw_coin(p, pts[i][0], pts[i][1] - 2, min(21, rad(i) * 0.55))
                p.setOpacity(1.0)

    for g in groups:
        if g["z"] == "b":
            tube(g)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_rgba("rgba(110,36,50,.2)"))
    _ellipse(p, 0, top + 14, big_r - 26, 20)
    for z in ("n", "f"):
        for g in groups:
            if g["z"] == z:
                tube(g)
    gulp = math.sin((drop - 0.75) / 0.4 * math.pi) if 0.75 < drop < 1.15 else 0.0
    if drop < 0.85:  # the coin falling into the slot
        s = _ease(drop / 0.25)
        q = 0 if drop < 0.35 else ((drop - 0.35) / 0.42) ** 2
        p.save()
        p.setClipRect(QRectF(-300, hy - 400, 600, 400 - 57))
        draw_coin(p, hx, hy - 136 + 96 * q, 24 * s, math.cos(min(drop, 0.5) * 12.6))
        p.restore()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_rgba("rgba(130,44,58,.18)"))
    _ellipse(p, hx, hy + 66, 62, 12)
    draw_head(
        p,
        hx,
        hy,
        1.12,
        math.sin(t * sp * 0.7) * 0.04 + (0.1 if nap else 0),
        t=t,
        gulp=gulp,
        joy=joy,
        nap=nap,
        gz=gz,
    )
    if nap:
        for j in range(3):
            q = 0.3 + j * 0.25 if calm else (t * 0.32 + j / 3) % 1
            p.setOpacity(math.sin(q * math.pi) * 0.8)
            font = QFont(theme.manager().family, 1)
            font.setPixelSize(max(1, int(16 + q * 18)))
            font.setWeight(QFont.Weight.DemiBold)
            p.setFont(font)
            p.setPen(QColor(zc))
            p.drawText(QPointF(hx + 98 + q * 40 + math.sin(q * 7) * 5, hy - 34 - q * 78), "z")
            p.setOpacity(1.0)
    p.restore()


class Monty(QWidget):
    """The animated mascot. ``head=True`` draws just the head (sidebar mark, small sizes)."""

    DESIGN_W, DESIGN_H, ORIGIN = 640.0, 628.0, (306.0, 510.0, 1.18)

    def __init__(
        self, size: int, head: bool = False, coils: float = 3, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.head_only = head
        self.coils = coils
        self.mood = "idle"
        self._mood_at = 0.0
        self._drop_at: float | None = None
        self._gz = [0.0, 0.0]
        self._parts: list[list[float]] = []
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setToolTip("Monty")
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        motion().changed.connect(lambda _r: self._sync())
        theme.manager().changed.connect(self.update)

    # -- moods ---------------------------------------------------------------------------
    def now(self) -> float:
        return self._clock.elapsed() / 1000

    def drop_coin(self) -> None:
        self.mood, self._drop_at = "idle", self.now()

    def celebrate(self, seconds: float = 3.4) -> None:
        self.mood, self._mood_at = "joy", self.now()
        QTimer.singleShot(int(seconds * 1000), self, lambda: self.set_mood("idle"))  # dies with him

    def set_mood(self, mood: str) -> None:
        self.mood, self._mood_at = mood, self.now()
        self.update()

    # -- timer: only while visible, never with Reduce motion -----------------------------
    def _sync(self) -> None:
        run = self.isVisible() and not motion().reduced
        if run and not self._timer.isActive():
            self._timer.start()
        elif not run:
            self._timer.stop()
        self.update()

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)  # type: ignore[arg-type]
        self._sync()

    def hideEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)  # type: ignore[arg-type]
        self._sync()

    def _tick(self) -> None:
        center = self.mapToGlobal(self.rect().center())
        cur = QCursor.pos()
        w = max(1, self.width())
        target = (
            max(-1.0, min(1.0, (cur.x() - center.x()) / (w * 1.5))),
            max(-1.0, min(1.0, (cur.y() - center.y()) / (w * 1.5))),
        )
        self._gz[0] += (target[0] - self._gz[0]) * 0.1
        self._gz[1] += (target[1] - self._gz[1]) * 0.1
        if self.mood == "joy" and self.now() - self._mood_at < 2 and len(self._parts) < 40:
            self._parts.append(
                [
                    random.uniform(0.05, 0.95) * self.width(),
                    -10,
                    random.uniform(-0.6, 0.6),
                    random.uniform(1, 2.2),
                    random.uniform(3, 6) * self.width() / 200,
                    random.uniform(0, 6),
                ]
            )
        for part in self._parts:
            part[0] += part[2]
            part[1] += part[3]
            part[3] += 0.05
        self._parts = [part for part in self._parts if part[1] < self.height() + 10]
        self.update()

    def _pose(self) -> str:
        """Which image: coin just after a page is finished, happy when celebrating, asleep
        while locked or downloading, thinking while the assistant works, and now and then the
        tongue. Otherwise idle."""
        now = self.now()
        if self.mood == "nap":
            return "asleep"
        if self.mood == "thinking":  # the assistant at work
            return "thinking"
        if self.mood == "joy":
            return "happy"
        if self._drop_at is not None and now - self._drop_at < 1.4:
            return "coin"
        if not motion().reduced and int(now) % 9 == 0 and now % 1 < 0.6:
            return "tongue"
        return "idle"

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """The new python skin (canvas Monty-images): saddle markings, diamonds, scales and a
        ribbed belly. At small sizes only the head is shown, so scales and ribs drop out."""
        calm = motion().reduced
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        small = min(w, h) < SMALL_SIZE
        image = _image("head" if self.head_only or small else self._pose())
        bob = 0.0 if calm else math.sin(self.now() * 1.6) * h * 0.012  # a slow breath
        scaled = image.size().scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio)
        x = (w - scaled.width()) / 2
        y = (h - scaled.height()) / 2 + bob
        painter.drawImage(QRectF(x, y, scaled.width(), scaled.height()), image)
        for part in self._parts:
            draw_coin(painter, part[0], part[1], part[4], math.cos(part[5] + part[1] * 0.035))
        painter.end()


SMALL_SIZE = 72  # below this, only the head: the mockup leaves out scales and ribs
_IMAGES: dict[str, QImage] = {}


def _image(name: str) -> QImage:
    """Monty's poses, cropped from the canvas images and kept in pyggy/resources/monty."""
    if name not in _IMAGES:
        from pathlib import Path

        path = Path(__file__).resolve().parent.parent / "resources" / "monty" / f"{name}.png"
        _IMAGES[name] = QImage(str(path))
    return _IMAGES[name]
