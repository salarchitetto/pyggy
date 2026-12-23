"""How this copy of Pyggy was installed, from the marker file each build writes.

The marker, ``pyggy-install.json``, sits inside the app's own folder (PyInstaller's
``_internal``, or next to the program) and says ``{"kind": "windows" | "macos" | "appimage" |
"deb"}``. Running from source has no marker. Anything Pyggy can't replace by itself (a .deb,
source, an unknown build, a folder it can't write to) gets "Open the download page" instead.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

MARKER = "pyggy-install.json"
SELF_UPDATING = frozenset({"windows", "macos", "appimage"})
KINDS = SELF_UPDATING | {"deb", "source", "unknown"}


@dataclass(frozen=True, slots=True)
class Install:
    kind: str
    target: Path | None = None  # what gets replaced: install folder, Pyggy.app or the AppImage
    executable: Path | None = None  # the program inside the target

    @property
    def asset_kind(self) -> str | None:
        return self.kind if self.kind in SELF_UPDATING else None


def read_marker(folders: list[Path]) -> str | None:
    for folder in folders:
        path = folder / MARKER
        with contextlib.suppress(OSError, ValueError):
            kind = json.loads(path.read_text("utf-8")).get("kind")
            if kind in KINDS:
                return str(kind)
    return None


def detect(
    *,
    frozen: bool | None = None,
    executable: Path | None = None,
    bundle_dir: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Install:
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if not frozen:
        return Install("source")
    exe = Path(executable or sys.executable)
    meipass = bundle_dir or Path(getattr(sys, "_MEIPASS", exe.parent))
    env = os.environ if environ is None else environ
    kind = read_marker([meipass, exe.parent, exe.parent / "_internal"])
    if kind == "windows":
        return Install(kind, exe.parent, exe)
    if kind == "macos":
        app = exe.parents[2] if len(exe.parents) > 2 else None
        if app is not None and app.suffix == ".app" and exe.parent.name == "MacOS":
            return Install(kind, app, exe)
        return Install("unknown")
    if kind == "appimage":
        image = env.get("APPIMAGE")
        return Install(kind, Path(image), Path(image)) if image else Install("unknown")
    return Install(kind or "unknown")


def _writable(folder: Path) -> bool:
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".pyggy-write-test-"):
            return True
    except OSError:
        return False


def can_update_itself(install: Install) -> bool:
    """True when Pyggy can replace this copy without help (and without an admin password)."""
    if install.kind not in SELF_UPDATING or install.target is None:
        return False
    if not install.target.exists():
        return False
    if install.kind == "windows":
        return _writable(install.target)
    # Pyggy.app and the AppImage are renamed in their folder, so the folder must be writable.
    return _writable(install.target.parent)
