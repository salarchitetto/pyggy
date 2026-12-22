"""Design tokens from ``pyggy-tokens.json`` (the Claude Design export, plus two additions).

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
    return dict(chosen["dark" if mode == "dark" else "light"])


def type_style(name: str, small: bool = False) -> TypeStyle:
    t = raw()["type"][name]
    return TypeStyle(
        float(t["size_small" if small else "size"]),
        float(t["line_small" if small else "line"]),
        int(t["weight"]),
    )


def radius(name: str) -> int:
    return int(raw()["radius"][name])


def size(name: str) -> Any:
    return raw()["size"][name]


def space(index: int) -> int:
    """space(0..5) -> 2, 4, 8, 12, 16, 28."""
    return int(raw()["space"][index])
