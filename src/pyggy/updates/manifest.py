"""``latest.json``: what the newest release is, and where each system's download is.

Each release on GitHub carries two small files next to the downloads:

- ``latest.json``, for example::

    {"app": "pyggy", "schema": 1, "version": "1.0.0", "security": false,
     "notes": ["New: two people can each link their own banks", "Fixed: ..."],
     "page": "https://github.com/salarchitetto/pyggy/releases/tag/v1.0.0",
     "assets": {"windows": {"name": "Pyggy-Setup-1.0.0.exe", "url": "https://...",
                            "sha256": "<64 hex>", "size": 123456}, "macos": {...},
                "appimage": {...}}}

- ``latest.json.sig``: the Ed25519 signature of those exact bytes, in base64.

The signature is checked against the public keys built into the app, so a file from the
same server can't vouch for itself: the SHA-256 of each download is trusted only because
the signed manifest names it. CI builds the manifest unsigned; the maintainer checks the
checksums and signs it on their own computer (scripts/sign_release.py).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyggy.updates import versions

APP = "pyggy"
SCHEMA = 1
MANIFEST_NAME = "latest.json"
SIGNATURE_NAME = "latest.json.sig"
UNSIGNED_NAME = "latest.unsigned.json"
MAX_MANIFEST_BYTES = 64 * 1024
MAX_NOTES = 3
MAX_NOTE_CHARS = 140
ASSET_KINDS = ("windows", "macos", "appimage")
REPO_URL = "https://github.com/salarchitetto/pyggy"
DOWNLOAD_PAGE = f"{REPO_URL}/releases/latest"


class ManifestError(ValueError):
    """The manifest is malformed, or isn't for Pyggy."""


class UnverifiedError(ValueError):
    """The signature is missing, malformed, or not made by a trusted key."""


@dataclass(frozen=True, slots=True)
class Asset:
    kind: str
    name: str
    url: str
    sha256: str
    size: int


@dataclass(frozen=True, slots=True)
class Manifest:
    version: str
    notes: tuple[str, ...] = ()
    security: bool = False
    page: str = DOWNLOAD_PAGE
    assets: Mapping[str, Asset] = field(default_factory=dict)

    def asset(self, kind: str) -> Asset | None:
        return self.assets.get(kind)


def asset_names(version: str) -> dict[str, str]:
    """The file each build makes (packaging/ and .github/workflows/build.yml)."""
    return {
        "windows": f"Pyggy-Setup-{version}.exe",
        "macos": f"Pyggy-{version}-macos.zip",
        "appimage": f"pyggy-{version}-x86_64.AppImage",
    }


# -- reading ---------------------------------------------------------------------------------
def _https(url: object, what: str) -> str:
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ManifestError(f"{what} must be an https link")
    return url


def parse(data: bytes) -> Manifest:
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError("manifest is too large")
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ManifestError("manifest is not JSON") from exc
    if not isinstance(raw, dict) or raw.get("app") != APP:
        raise ManifestError("not a Pyggy manifest")
    if raw.get("schema") != SCHEMA:
        raise ManifestError(f"unknown manifest schema {raw.get('schema')!r}")
    version = raw.get("version")
    if not isinstance(version, str) or not versions.is_valid(version):
        raise ManifestError("manifest has no valid version")
    notes = raw.get("notes", [])
    if not isinstance(notes, list) or not all(isinstance(n, str) for n in notes):
        raise ManifestError("notes must be a list of lines")
    assets: dict[str, Asset] = {}
    raw_assets = raw.get("assets", {})
    if not isinstance(raw_assets, dict):
        raise ManifestError("assets must be an object")
    for kind, item in raw_assets.items():
        if kind not in ASSET_KINDS or not isinstance(item, dict):
            continue  # a newer manifest may list systems this version doesn't know
        digest = str(item.get("sha256", "")).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ManifestError(f"{kind}: sha256 must be 64 hex characters")
        size = item.get("size")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            raise ManifestError(f"{kind}: size must be a positive number of bytes")
        name = item.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            raise ManifestError(f"{kind}: bad file name")
        assets[kind] = Asset(kind, name, _https(item.get("url"), kind), digest, size)
    return Manifest(
        version=version,
        notes=tuple(n.strip()[:MAX_NOTE_CHARS] for n in notes if n.strip())[:MAX_NOTES],
        security=bool(raw.get("security", False)),
        page=_https(raw.get("page", DOWNLOAD_PAGE), "page"),
        assets=assets,
    )


def verify(data: bytes, signature: bytes | str, keys: Iterable[bytes]) -> None:
    """Raise UnverifiedError unless one of ``keys`` signed exactly ``data``."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    text = signature.decode("ascii", "replace") if isinstance(signature, bytes) else signature
    try:
        sig = base64.b64decode(text.strip(), validate=True)
    except ValueError as exc:
        raise UnverifiedError("signature is not base64") from exc
    if len(sig) != 64:
        raise UnverifiedError("signature has the wrong length")
    trusted = list(keys)
    if not trusted:
        raise UnverifiedError("no trusted key is built in yet (placeholder keys)")
    for raw in trusted:
        try:
            Ed25519PublicKey.from_public_bytes(raw).verify(sig, data)
        except (InvalidSignature, ValueError):
            continue
        return
    raise UnverifiedError("not signed by a trusted key")


def load_verified(data: bytes, signature: bytes | str, keys: Iterable[bytes]) -> Manifest:
    verify(data, signature, keys)  # before parsing anything
    return parse(data)


# -- writing (CI and the maintainer's signing script) ----------------------------------------
def notes_from_release(text: str, limit: int = MAX_NOTES) -> list[str]:
    """Up to three "What's new" lines from release notes: the ones starting with New or
    Fixed, as the design asks. With none, the first bullet lines."""
    bullets: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith(("-", "*", "•")):
            continue
        item = stripped.lstrip("-*• ").strip().replace("**", "")
        if item:
            bullets.append(item[:MAX_NOTE_CHARS])
    lead = [b for b in bullets if re.match(r"^(New|Fixed)\b", b)]
    return (lead or bullets)[:limit]


def read_sums(text: str) -> dict[str, str]:
    """``sha256sum`` output: "<hex>  <name>" per line."""
    sums: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            sums[parts[1].lstrip("*").strip()] = parts[0].lower()
    return sums


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(
    version: str,
    files: Mapping[str, tuple[str, int]],
    *,
    notes: Iterable[str] = (),
    security: bool = False,
    tag: str | None = None,
) -> dict[str, Any]:
    """The manifest as a dict. ``files`` maps file name to (sha256, size)."""
    if not versions.is_valid(version):
        raise ManifestError(f"not a version number: {version!r}")
    tag = tag or f"v{version}"
    assets: dict[str, Any] = {}
    for kind, name in asset_names(version).items():
        if name in files:
            digest, size = files[name]
            assets[kind] = {
                "name": name,
                "url": f"{REPO_URL}/releases/download/{tag}/{name}",
                "sha256": digest.lower(),
                "size": int(size),
            }
    return {
        "app": APP,
        "schema": SCHEMA,
        "version": version,
        "security": bool(security),
        "notes": list(notes)[:MAX_NOTES],
        "page": f"{REPO_URL}/releases/tag/{tag}",
        "assets": assets,
    }


def dump(manifest: Mapping[str, Any]) -> bytes:
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def sign(data: bytes, private_key: bytes) -> str:
    """Base64 Ed25519 signature. Used by the maintainer's script and by tests only."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    signature = Ed25519PrivateKey.from_private_bytes(private_key).sign(data)
    return base64.b64encode(signature).decode("ascii")


def public_key_of(private_key: bytes) -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    public = Ed25519PrivateKey.from_private_bytes(private_key).public_key()
    return base64.b64encode(public.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
