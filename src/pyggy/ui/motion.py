"""Motion from the design system (canvas note "Motion and depth").

- Feedback (hover, press) 0.2 s; switches and sliding highlights 0.35 s; charts changing shape
  0.55 s; opening a tab: numbers count up in 0.9 s, lines draw in 1.2 s, once per launch.
- Ease out for everything; a slight overshoot only on buttons and tiles.
- Nothing moves on its own except Monty, the sync mark and the dot on today's net worth.
- Reduce motion, in Settings or in the computer's own settings, turns all of it off.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from functools import cache

from PySide6.QtCore import QEasingCurve, QObject, QVariantAnimation, Signal

from pyggy.ui.design import tokens

EASE = QEasingCurve.Type.OutCubic
OVERSHOOT = QEasingCurve.Type.OutBack


@cache
def system_prefers_reduced_motion() -> bool:
    """The computer's own "reduce motion / no animations" setting, read once."""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(  # noqa: S603 - fixed command and arguments
                [
                    shutil.which("defaults") or "/usr/bin/defaults",
                    "read",
                    "com.apple.universalaccess",
                    "reduceMotion",
                ],
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
            return out == "1"
        if sys.platform == "win32":
            import ctypes

            enabled = ctypes.c_int(1)
            spi_get_client_area_animation = 0x1042
            ctypes.windll.user32.SystemParametersInfoW(  # type: ignore[attr-defined,unused-ignore]
                spi_get_client_area_animation, 0, ctypes.byref(enabled), 0
            )
            return not enabled.value
        # Linux: GNOME (and most GTK desktops), then KDE.
        out = subprocess.run(  # noqa: S603 - fixed command and arguments
            [
                shutil.which("gsettings") or "gsettings",
                "get",
                "org.gnome.desktop.interface",
                "enable-animations",
            ],
            capture_output=True,
            text=True,
            timeout=2,
        ).stdout.strip()
        if out == "false":
            return True
        kde = os.path.expanduser("~/.config/kdeglobals")
        if os.path.exists(kde):
            with open(kde, encoding="utf-8", errors="ignore") as f:
                m = re.search(r"AnimationDurationFactor\s*=\s*([0-9.]+)", f.read())
            if m and float(m.group(1)) == 0:
                return True
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return False


class Motion(QObject):
    """App-wide motion state. ``changed`` fires when Reduce motion flips; ``replay`` asks the
    current tab to run its opening again (Settings > Replay opening)."""

    changed = Signal(bool)
    replay = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._user_reduce = False
        self._seen: set[str] = set()

    @property
    def reduced(self) -> bool:
        return (
            self._user_reduce
            or system_prefers_reduced_motion()
            or _in_tests()
            or os.environ.get("PYGGY_REDUCE_MOTION") == "1"
        )

    def set_user_reduce(self, on: bool) -> None:
        before = self.reduced
        self._user_reduce = on
        if self.reduced != before:
            self.changed.emit(self.reduced)

    def ms(self, name: str) -> int:
        """Duration for feedback, selector, chart_change, count_up or line_draw (0 if reduced)."""
        return 0 if self.reduced else tokens.motion_ms(name)

    def first_time(self, key: str) -> bool:
        """True once per launch for ``key`` (the opening count-up and line draw)."""
        if self.reduced or key in self._seen:
            self._seen.add(key)
            return False
        self._seen.add(key)
        return True

    def replay_opening(self) -> None:
        self._seen.clear()
        self.replay.emit()

    def animate(
        self,
        start: float,
        end: float,
        name: str,
        step: Callable[[float], None],
        *,
        easing: QEasingCurve.Type = EASE,
        parent: QObject | None = None,
        done: Callable[[], None] | None = None,
    ) -> QVariantAnimation | None:
        """Run ``step(value)`` from start to end; with no motion, jump straight to the end."""
        duration = self.ms(name)
        if duration <= 0:
            step(end)
            if done:
                done()
            return None
        anim = QVariantAnimation(parent or self)
        anim.setStartValue(float(start))
        anim.setEndValue(float(end))
        anim.setDuration(duration)
        anim.setEasingCurve(easing)
        anim.valueChanged.connect(lambda v: step(float(v)))
        if done:
            anim.finished.connect(done)
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)
        return anim


def _in_tests() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ


_MOTION: Motion | None = None


def motion() -> Motion:
    global _MOTION
    if _MOTION is None:
        _MOTION = Motion()
    return _MOTION


_NUMBER = re.compile(r"[-−]?\d[\d,]*(?:\.\d+)?")


def count_up_frames(text: str) -> Callable[[float], str] | None:
    """For "$400,976" or "17.8 months": a function from progress (0..1) to the text with the
    first number scaled, keeping its prefix, suffix, separators and decimals."""
    m = _NUMBER.search(text)
    if not m:
        return None
    token = m.group(0)
    negative = token[0] in "-−"
    digits = token.lstrip("-−")
    decimals = len(digits.split(".")[1]) if "." in digits else 0
    try:
        value = float(digits.replace(",", ""))
    except ValueError:
        return None
    grouped = "," in digits
    head, tail = text[: m.start()], text[m.end() :]

    def frame(progress: float) -> str:
        v = value * max(0.0, min(1.0, progress))
        body = f"{v:,.{decimals}f}" if grouped else f"{v:.{decimals}f}"
        return f"{head}{'−' if negative and v else ''}{body}{tail}"

    return frame
