"""Version numbers: "1.2.3", optionally with a pre-release ("1.0rc1", "1.0.0-beta.2")."""

from __future__ import annotations

import re

_PATTERN = re.compile(r"^v?(\d+(?:\.\d+){0,3})(?:[-.]?(a|alpha|b|beta|rc)\.?(\d+))?$")
_PRE_ORDER = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "rc": 2}

Key = tuple[tuple[int, ...], tuple[int, int]]


class BadVersionError(ValueError):
    pass


def parse(text: str) -> Key:
    """A sortable key. A final release sorts after its own pre-releases."""
    match = _PATTERN.match(text.strip().lower())
    if match is None:
        raise BadVersionError(f"not a version number: {text!r}")
    parts = [int(p) for p in match.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()  # 1.0.0 == 1.0 == 1
    pre = (_PRE_ORDER[match.group(2)], int(match.group(3))) if match.group(2) else (9, 0)
    return tuple(parts), pre


def is_newer(candidate: str, current: str) -> bool:
    """True only when ``candidate`` is strictly newer than ``current``."""
    return parse(candidate) > parse(current)


def is_valid(text: str) -> bool:
    try:
        parse(text)
    except BadVersionError:
        return False
    return True
