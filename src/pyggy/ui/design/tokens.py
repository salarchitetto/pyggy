"""Design tokens from ``pyggy-tokens.json`` (the Claude Design export, kept unchanged).

Values the export doesn't carry are filled in here: ``heroink`` (text on the hero colour)
and ``sidebar_item_small``.

No Qt here, so the tokens can be tested and used anywhere.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

MODES = ("light", "dark")


@dataclass(frozen=True)
class TypeStyle:
    size: float
    line: float
    weight: int


@cache
def raw() -> dict[str, Any]:
    text = (resources.files("pyggy.ui.design") / "pyggy-tokens.json").read_text("utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def theme_names() -> list[str]:
    return list(raw()["themes"])


def default_theme() -> str:
    return str(raw()["default_theme"])


def palette(theme: str, mode: str) -> dict[str, str]:
    """Colour role -> hex for one theme and mode. Unknown names fall back to the default."""
    themes = raw()["themes"]
    chosen = themes.get(theme) or themes[default_theme()]
    colors = dict(chosen["dark" if mode == "dark" else "light"])
    colors.setdefault("heroink", "#FFFFFF")
    return colors


def type_style(name: str, small: bool = False) -> TypeStyle:
    t = raw()["type"][name]
    return TypeStyle(
        float(t["size_small" if small else "size"]),
        float(t["line_small" if small else "line"]),
        int(t["weight"]),
    )


def radius(name: str) -> int:
    return int(raw()["radius"][name])


DERIVED_SIZES = {"sidebar_item_small": 32}


def size(name: str) -> Any:
    sizes = raw()["size"]
    return sizes[name] if name in sizes else DERIVED_SIZES[name]


@dataclass(frozen=True)
class ShadowLayer:
    y: float
    blur: float
    color: str
    alpha: float


def shadow(name: str = "card") -> list[ShadowLayer]:
    return [
        ShadowLayer(float(s["y"]), float(s["blur"]), str(s["color"]), float(s["alpha"]))
        for s in raw().get("shadow", {}).get(name, [])
    ]


def motion_ms(name: str) -> int:
    """feedback, selector, chart_change, count_up or line_draw, in milliseconds."""
    return int(raw()["motion_ms"][name])


def gradient_angle() -> float:
    return float(raw().get("gradient", {}).get("angle", 160))


def space(index: int) -> int:
    """space(0..5) -> 2, 4, 8, 12, 16, 28."""
    return int(raw()["space"][index])
