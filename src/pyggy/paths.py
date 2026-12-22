"""Where pyggy keeps its files. Set ``PYGGY_DATA_DIR`` to override (tests, portable use)."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from platformdirs import user_data_path

from pyggy import APP_NAME


def data_dir() -> Path:
    override = os.environ.get("PYGGY_DATA_DIR")
    path = Path(override) if override else user_data_path(APP_NAME, appauthor=False)
    path.mkdir(parents=True, exist_ok=True)
    make_private(path)
    return path


def make_private(path: Path) -> None:
    """Owner-only permissions (folder 700, files 600) on Linux and macOS.

    The database is encrypted anyway; this also keeps the log, the salt and backups away from
    other accounts on the same computer. Windows keeps per-user app data private by default.
    """
    if os.name != "posix" or not path.exists():
        return
    with contextlib.suppress(OSError):
        path.chmod(0o700 if path.is_dir() else 0o600)


def database_path() -> Path:
    return data_dir() / "pyggy.db"


def salt_path() -> Path:
    return data_dir() / "pyggy.salt"
