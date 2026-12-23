"""When to check and when to ask (canvas note "App updates").

- Check once a day at most, after the morning sync, and whenever "Check now" is clicked.
- Later: ask again in 3 days. Skip this version: quiet until the next one.
- A security fix can't be skipped, only put off for a day.
- Never ask during a sync, an import, setup or a backup (the window decides "busy").
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from pyggy.updates import versions
from pyggy.updates.manifest import Manifest

LATER = timedelta(days=3)
SECURITY_LATER = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class UpdatePrefs:
    enabled: bool = True  # Settings > Check for updates
    ahead: bool = False  # Settings > Download updates ahead of time
    last_check: datetime | None = None
    later_until: datetime | None = None
    later_version: str | None = None
    skipped: str | None = None


def check_due(prefs: UpdatePrefs, now: datetime) -> bool:
    """The daily check: on, and not yet today (local calendar day)."""
    if not prefs.enabled:
        return False
    if prefs.last_check is None:
        return True
    return prefs.last_check.astimezone().date() < now.astimezone().date()


def should_ask(manifest: Manifest, current: str, prefs: UpdatePrefs, now: datetime) -> bool:
    """Show the card for ``manifest``? Only for a newer version that wasn't skipped or put off."""
    if not versions.is_newer(manifest.version, current):
        return False  # never an older or the same version
    if prefs.skipped == manifest.version and not manifest.security:
        return False
    put_off = prefs.later_until is not None and prefs.later_version == manifest.version
    return not (put_off and prefs.later_until is not None and now < prefs.later_until)


def can_skip(manifest: Manifest) -> bool:
    return not manifest.security


def later(prefs: UpdatePrefs, manifest: Manifest, now: datetime) -> UpdatePrefs:
    wait = SECURITY_LATER if manifest.security else LATER
    return replace(prefs, later_until=now + wait, later_version=manifest.version)


def skip(prefs: UpdatePrefs, manifest: Manifest) -> UpdatePrefs:
    if not can_skip(manifest):
        raise ValueError("a security fix can't be skipped")
    return replace(prefs, skipped=manifest.version, later_until=None, later_version=None)


def checked(prefs: UpdatePrefs, now: datetime) -> UpdatePrefs:
    return replace(prefs, last_check=now)
