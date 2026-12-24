"""Fakes for app updates: a signing key made at test time, a fake GitHub, fake installs and a
fake new version. Everything lives in temporary folders, with a made-up database."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from pyggy import __version__
from pyggy.storage.db import connect
from pyggy.storage.keys import new_key
from pyggy.storage.migrations import table_counts
from pyggy.storage.secrets import DB_KEY, MemorySecretStore
from pyggy.updates import apply
from pyggy.updates import manifest as mf
from pyggy.updates.check import MANIFEST_URL, SIGNATURE_URL

# The running version and a made-up next one, so these tests keep working after a release.
OLD = __version__
_MAJOR, _MINOR = (int(x) for x in OLD.split(".")[:2])
NEW = f"{_MAJOR}.{_MINOR + 1}.0"
AFTER = f"{_MAJOR}.{_MINOR + 2}.0"  # the one after NEW


@dataclass
class Keys:
    private: bytes
    public: bytes


def make_keys() -> Keys:
    private = Ed25519PrivateKey.generate()
    return Keys(
        private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()),
        private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw),
    )


@pytest.fixture
def keys() -> Keys:
    return make_keys()


def signed(
    keys: Keys,
    version: str = NEW,
    files: dict[str, bytes] | None = None,
    *,
    security: bool = False,
    notes: tuple[str, ...] = ("New: two people can each link their own banks",),
) -> tuple[bytes, str]:
    files = files if files is not None else {}
    listing = {name: (hashlib.sha256(b).hexdigest(), len(b)) for name, b in files.items()}
    data = mf.dump(mf.build(version, listing, notes=notes, security=security))
    return data, mf.sign(data, keys.private)


@dataclass
class FakeGitHub:
    """Serves latest.json, its signature and the downloads. Records every request."""

    manifest: bytes = b""
    signature: str = ""
    files: dict[str, bytes] = field(default_factory=dict)
    offline: bool = False
    cut_after: int | None = None  # bytes of a download sent before the connection drops
    tamper: bool = False
    requests: list[httpx.Request] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.offline:
            raise httpx.ConnectError("no internet", request=request)
        url = str(request.url)
        if url == MANIFEST_URL:
            return httpx.Response(200, content=self.manifest)
        if url == SIGNATURE_URL:
            return httpx.Response(200, content=self.signature.encode())
        name = url.rsplit("/", 1)[-1]
        if name in self.files:
            body = self.files[name]
            if self.tamper:
                body = body[:-1] + bytes([body[-1] ^ 1])
            if self.cut_after is not None:
                return httpx.Response(200, stream=_Cut(body, self.cut_after, request))
            return httpx.Response(200, content=body)
        return httpx.Response(404)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


class _Cut(httpx.SyncByteStream):
    def __init__(self, body: bytes, after: int, request: httpx.Request) -> None:
        self.body, self.after, self.request = body, after, request

    def __iter__(self):
        yield self.body[: self.after]
        raise httpx.ReadError("connection dropped", request=self.request)


# -- a made-up household database ---------------------------------------------------------------
@dataclass
class Household:
    db_path: Path
    key: str
    store: MemorySecretStore

    def open(self):
        return connect(self.db_path, self.key)

    def counts(self) -> dict[str, int]:
        db = self.open()
        try:
            return table_counts(db.conn)
        finally:
            db.close()

    def note(self) -> str:
        db = self.open()
        try:
            row = db.execute("SELECT value FROM settings WHERE key = 'made_up_note'").fetchone()
        finally:
            db.close()
        return json.loads(row[0]) if row else ""

    def data(self) -> apply.Data:
        return apply.Data(self.db_path, self.key, self.store, "keychain", self.open)


@pytest.fixture
def household(tmp_path) -> Household:
    from pyggy.storage.repos import planning

    folder = tmp_path / "data"
    folder.mkdir()
    key = new_key()
    store = MemorySecretStore()
    store.set(DB_KEY, key)
    store.set("plaid-client-id", "made-up-client-id")
    store.set("token:conn-1", "access-sandbox-made-up")
    h = Household(folder / "pyggy.db", key, store)
    db = h.open()
    try:
        planning.set_setting(db, "made_up_note", "Sam and Alex, sample numbers only")
        planning.set_setting(db, "profile", {"name": "Sam"})
    finally:
        db.close()
    return h


# -- fake installs -------------------------------------------------------------------------------
def appimage_bytes(version: str) -> bytes:
    return f"#!/bin/sh\n# fake pyggy AppImage {version}\n".encode() * 50


def windows_installer(version: str) -> bytes:
    """A fake Inno Setup installer: the fake runner reads which version it installs."""
    return f"FAKE-INSTALLER {version}\n".encode() * 40


def mac_zip(version: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Pyggy.app/Contents/MacOS/Pyggy", f"pyggy {version}")
        z.writestr("Pyggy.app/Contents/Info.plist", f"<plist>{version}</plist>")
    return buf.getvalue()


def make_windows_app(folder: Path, version: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Pyggy.exe").write_text(f"pyggy {version}")
    (folder / "_internal").mkdir(exist_ok=True)
    (folder / "_internal" / "lib.dll").write_text(f"lib {version}")
    (folder / "_internal" / "pyggy-install.json").write_text('{"kind": "windows"}')
    return folder


def make_mac_app(folder: Path, version: str) -> Path:
    app = folder / "Pyggy.app"
    (app / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "MacOS" / "Pyggy").write_text(f"pyggy {version}")
    (app / "Contents" / "Info.plist").write_text(f"<plist>{version}</plist>")
    return app


def installed_version(kind: str, target: Path) -> str:
    if kind == "appimage":
        return target.read_bytes().split(b"AppImage ")[1].split(b"\n")[0].decode()
    if kind == "windows":
        return (target / "Pyggy.exe").read_text().split()[-1]
    return (target / "Contents" / "MacOS" / "Pyggy").read_text().split()[-1]


@dataclass
class FakeProc:
    pid: int
    code: int | None

    def poll(self) -> int | None:
        return self.code

    def kill(self) -> None:
        self.code = -9


class FakeRunner:
    """Runs fake installers and a fake new version.

    ``new_version(cmd)`` decides what the new version does when started with
    ``--verify-update``; it returns the exit code (None: it hangs).
    """

    def __init__(self, layout: apply.Layout, household: Household | None) -> None:
        self.layout = layout
        self.household = household
        self.started: list[list[str]] = []
        self.ran: list[list[str]] = []
        self.installer_code = 0
        self.installer_half_way = False
        self.new_version = self.good_new_version

    def run(self, cmd, timeout) -> int:
        cmd = list(cmd)
        self.ran.append(cmd)
        if cmd[0] == "ditto":
            with zipfile.ZipFile(cmd[3]) as z:
                z.extractall(cmd[4])
            return 0
        # the fake Windows installer
        staged = Path(cmd[0])
        version = staged.read_text().split()[1]
        target = Path(next(a for a in cmd if a.startswith("/DIR="))[5:])
        (target / "Pyggy.exe").write_text(f"pyggy {version}")
        if self.installer_half_way:  # the installer crashes part way through
            (target / "_internal" / "lib.dll").unlink()
            return 3
        (target / "_internal" / "lib.dll").write_text(f"lib {version}")
        return self.installer_code

    def start(self, cmd) -> FakeProc:
        cmd = list(cmd)
        self.started.append(cmd)
        if "--verify-update" in cmd:
            return FakeProc(4242, self.new_version(cmd))
        return FakeProc(4343, None)

    def good_new_version(self, cmd) -> int | None:
        h = self.household
        return apply.verify_new_version(
            self.layout,
            open_db=h.open if h else None,
            store=h.store if h else None,
            current=NEW,
        )


@pytest.fixture
def layout(tmp_path) -> apply.Layout:
    return apply.Layout(tmp_path / "data" / "updates")


class NoWait:
    """A clock that never really sleeps."""

    def __init__(self) -> None:
        self.t = 0.0

    def sleep(self, seconds: float) -> None:
        self.t += seconds

    def monotonic(self) -> float:
        return self.t


@pytest.fixture
def clock() -> apply.Clock:
    fake = NoWait()
    return apply.Clock(sleep=fake.sleep, monotonic=fake.monotonic)
