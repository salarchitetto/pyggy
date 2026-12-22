"""Words for the start screen: the date, and a greeting once setup is done."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class Greeting:
    title: str
    line: str


def date_line(now: datetime) -> str:
    return f"{now:%A, %B} {now.day}, {now.year}"


def hello(now: datetime) -> str:
    if 5 <= now.hour < 12:
        return "Good morning"
    if 12 <= now.hour < 17:
        return "Good afternoon"
    if 17 <= now.hour < 22:
        return "Good evening"
    return "Hello"


def household_names(profile: Mapping[str, Any] | None) -> list[str]:
    p = profile or {}
    names = [str(p.get("name") or "").strip()]
    partner = p.get("partner")
    if isinstance(partner, Mapping):
        names.append(str(partner.get("name") or "").strip())
    return [n.split()[0] for n in names if n]  # first names only


def join_names(names: Sequence[str]) -> str:
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def greeting(now: datetime, names: Sequence[str], *, setup_done: bool, demo: bool) -> Greeting:
    who = join_names(names)
    opener = f"{hello(now)}, {who}." if who else f"{hello(now)}."
    if demo:
        return Greeting(opener, "This is the sample household. Nothing here is real.")
    if not setup_done:
        return Greeting(
            "Welcome to Pyggy.",
            "Let’s get you set up. It takes about ten minutes, and you can stop at any point.",
        )
    if now.month == 1 and now.day == 1:
        return Greeting(
            f"Happy new year{', ' + who if who else ''}.", "Getting your numbers ready…"
        )
    return Greeting(opener, "Getting your numbers ready…")
