"""Ask GitHub whether there's a newer Pyggy.

The request carries only the app version and the operating system, in the User-Agent
("Pyggy/0.5.1 (Linux)"). No account, no identifier, no cookies, nothing about your data.
GitHub, like any website, sees the computer's IP address; Settings says so.
"""

from __future__ import annotations

import logging
import platform
from collections.abc import Iterable
from dataclasses import dataclass

import httpx

from pyggy import __version__
from pyggy.updates import keys as builtin_keys
from pyggy.updates import manifest as mf
from pyggy.updates import versions

log = logging.getLogger(__name__)
MANIFEST_URL = f"{mf.REPO_URL}/releases/latest/download/{mf.MANIFEST_NAME}"
SIGNATURE_URL = f"{mf.REPO_URL}/releases/latest/download/{mf.SIGNATURE_NAME}"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
# Tests set this to a fake that refuses every request, so no test ever reaches GitHub.
DEFAULT_TRANSPORT: httpx.BaseTransport | None = None


class CheckError(RuntimeError):
    """The check couldn't finish. ``reason``: offline, unverified or bad."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class CheckResult:
    manifest: mf.Manifest
    newer: bool


def system_name() -> str:
    return {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(
        platform.system(), "Other"
    )


def user_agent(version: str = __version__) -> str:
    return f"Pyggy/{version} ({system_name()})"


def make_client(
    transport: httpx.BaseTransport | None = None, version: str = __version__
) -> httpx.Client:
    """A fresh client each time: no cookies carried between checks."""
    return httpx.Client(
        timeout=TIMEOUT,
        transport=transport or DEFAULT_TRANSPORT,
        headers={"User-Agent": user_agent(version)},
        follow_redirects=True,
    )


def _get(client: httpx.Client, url: str) -> bytes:
    try:
        with client.stream("GET", url) as response:
            if response.status_code >= 400:
                raise CheckError("offline", f"GitHub returned HTTP {response.status_code}")
            body = b""
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > mf.MAX_MANIFEST_BYTES:
                    raise CheckError("bad", "the update information is too large")
            return body
    except httpx.HTTPError as exc:
        raise CheckError("offline", f"couldn't reach GitHub ({type(exc).__name__})") from exc


def check(
    client: httpx.Client,
    current: str = __version__,
    keys: Iterable[bytes] | None = None,
) -> CheckResult:
    """Fetch and verify ``latest.json``. ``newer`` is False for the same or an older version
    (an older one is never offered)."""
    data = _get(client, MANIFEST_URL)
    signature = _get(client, SIGNATURE_URL)
    trusted = builtin_keys.trusted_keys() if keys is None else tuple(keys)
    try:
        manifest = mf.load_verified(data, signature, trusted)
    except mf.UnverifiedError as exc:
        raise CheckError("unverified", str(exc)) from exc
    except mf.ManifestError as exc:
        raise CheckError("bad", str(exc)) from exc
    return CheckResult(manifest, versions.is_newer(manifest.version, current))
